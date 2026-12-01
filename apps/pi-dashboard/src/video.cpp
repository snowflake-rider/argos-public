#include "video.h"
#include <QDateTime>
#include <QUrl>
#include <QRunnable>
#include <QDebug>

namespace {
class ReadyJob final : public QRunnable {
public:
    ReadyJob(GstElement *sink, VideoWorker *worker) : sink_(sink), worker_(worker) {
        gst_object_ref(sink_);
    }
    ~ReadyJob() override { gst_object_unref(sink_); }
    void run() override {
        const bool ok = gst_element_set_state(sink_, GST_STATE_READY) != GST_STATE_CHANGE_FAILURE;
        QMetaObject::invokeMethod(worker_, [w = worker_, ok] { w->ready(ok); }, Qt::QueuedConnection);
    }
private:
    GstElement *sink_;
    VideoWorker *worker_;
};
}

void VideoWorker::start(QQuickItem *item) {
    if (pipeline_) return;
    cancel_ = false;
    item_ = item;
    hardwareSelected_ = false;
    received_ = 0;
    emit sample(0, 0, 0);
    previousReceived_ = 0;
    if (!demo_) {
        const QUrl url(uri_);
        if (uri_.isEmpty()) { emit status("No stream configured", false); emit released(); return; }
        if (!url.isValid() || (url.scheme() != "rtsp" && url.scheme() != "rtsps") || url.host().isEmpty()) {
            emit status("Invalid RTSP configuration", false); emit released(); return;
        }
    }
    // No untrusted text is interpolated into pipeline syntax. Set the URI as a
    // property and never include GStreamer error/debug strings in application logs.
    const char *description = demo_
        ? "videotestsrc is-live=true pattern=ball ! video/x-raw,width=640,height=360,framerate=15/1,format=I420 ! queue name=preview_queue max-size-buffers=2 max-size-bytes=0 max-size-time=0 leaky=downstream ! glupload ! glcolorconvert ! qml6glsink name=preview_sink sync=true qos=true max-lateness=100000000"
        : "uridecodebin name=source caps=video/x-raw(ANY) ! video/x-raw(ANY) ! queue name=preview_queue max-size-buffers=2 max-size-bytes=0 max-size-time=0 leaky=downstream ! glupload ! glcolorconvert ! qml6glsink name=preview_sink sync=true qos=true max-lateness=100000000";
    GError *error = nullptr;
    pipeline_ = gst_parse_launch(description, &error);
    if (error || !pipeline_) {
        if (error) g_error_free(error);
        fail("Video plugins unavailable"); return;
    }
    sink_ = gst_bin_get_by_name(GST_BIN(pipeline_), "preview_sink");
    queue_ = gst_bin_get_by_name(GST_BIN(pipeline_), "preview_queue");
    g_object_set(sink_, "widget", item, nullptr);
    GstPad *pad = gst_element_get_static_pad(queue_, "src");
    gst_pad_add_probe(pad, GST_PAD_PROBE_TYPE_BUFFER, bufferProbe, this, nullptr);
    gst_object_unref(pad);
    g_signal_connect(pipeline_, "deep-element-added", G_CALLBACK(elementAdded), this);
    if (!demo_) {
        GstElement *source = gst_bin_get_by_name(GST_BIN(pipeline_), "source");
        g_signal_connect(source, "autoplug-select", G_CALLBACK(selectDecoder), this);
        g_object_set(source, "uri", uri_.toUtf8().constData(), nullptr);
        // uridecodebin's delayed link from gst_parse_launch selects video/x-raw.
        gst_object_unref(source);
    }
    bus_ = gst_element_get_bus(pipeline_);
    pending_ = true;
    emit status("Connecting preview…", false);
    emit prepare(reinterpret_cast<quintptr>(sink_));
}

void VideoWorker::ready(bool ok) {
    pending_ = false;
    if (cancel_) { release(); return; }
    if (!ok) { fail("OpenGL video initialization failed"); return; }
    // READY sink propagates the Qt-owned GstGLDisplay before glupload starts.
    if (gst_element_set_state(pipeline_, GST_STATE_PLAYING) == GST_STATE_CHANGE_FAILURE) {
        fail("Video could not start"); return;
    }
    lastFrameMs_ = QDateTime::currentMSecsSinceEpoch();
    if (!timer_) {
        timer_ = new QTimer(this);
        timer_->setInterval(100);
        connect(timer_, &QTimer::timeout, this, &VideoWorker::poll);
    }
    timer_->start();
}

GstPadProbeReturn VideoWorker::bufferProbe(GstPad *, GstPadProbeInfo *, gpointer data) {
    static_cast<VideoWorker *>(data)->received_.fetch_add(1, std::memory_order_relaxed);
    return GST_PAD_PROBE_OK;
}

gint VideoWorker::selectDecoder(GstElement *, GstPad *, GstCaps *, GstElementFactory *factory, gpointer data) {
    auto *self = static_cast<VideoWorker *>(data);
    const gchar *klass = gst_element_factory_get_metadata(factory, GST_ELEMENT_METADATA_KLASS);
    const gchar *name = gst_plugin_feature_get_name(GST_PLUGIN_FEATURE(factory));
    // GstAutoplugSelectResult: TRY=0, SKIP=2. Keep software fallback local to this decodebin.
    if (self->softwareFallback_ && klass && g_strrstr(klass, "Decoder") && g_strrstr(klass, "Video") && !g_str_has_prefix(name, "avdec_")) return 2;
    return 0;
}

void VideoWorker::elementAdded(GstBin *, GstBin *, GstElement *element, gpointer data) {
    GstElementFactory *factory = gst_element_get_factory(element);
    if (!factory) return;
    const gchar *klass = gst_element_factory_get_metadata(factory, GST_ELEMENT_METADATA_KLASS);
    const gchar *name = gst_plugin_feature_get_name(GST_PLUGIN_FEATURE(factory));
    if (g_strcmp0(name, "v4l2slh265dec") == 0) static_cast<VideoWorker *>(data)->hardwareSelected_ = true;
    if (klass && g_strrstr(klass, "Decoder") && g_strrstr(klass, "Video"))
        qInfo().noquote() << "decoder=" << name;
    if (g_strcmp0(name, "rtspsrc") == 0) {
        // TCP avoids UDP firewall assumptions; timeout/retry belongs to preview.
        g_object_set(element, "latency", guint(150), "drop-on-latency", TRUE,
                     "protocols", guint(4), "tcp-timeout", guint64(3000000),
                     "teardown-timeout", guint64(100000000), nullptr);
    }
}

void VideoWorker::poll() {
    while (auto *message = gst_bus_pop(bus_)) {
        const auto type = GST_MESSAGE_TYPE(message);
        if (type == GST_MESSAGE_ERROR || type == GST_MESSAGE_EOS) {
            if (type == GST_MESSAGE_ERROR) {
                GError *error = nullptr;
                gst_message_parse_error(message, &error, nullptr);
                if (error) {
                    qWarning() << "video_error_domain=" << g_quark_to_string(error->domain) << "code=" << error->code;
                    g_error_free(error);
                }
            }
            gst_message_unref(message);
            if (type == GST_MESSAGE_ERROR && hardwareSelected_ && !softwareFallback_ && received_ < 4) {
                release(false);
                softwareFallback_ = true;
                qWarning("hardware_preview_failed; retrying with software decoder");
                start(item_);
                return;
            }
            fail(type == GST_MESSAGE_EOS ? "Stream ended · Back then Camera to retry" : "Stream unavailable · Back then Camera to retry");
            return;
        }
        gst_message_unref(message);
    }
    const auto count = received_.load(std::memory_order_relaxed);
    const auto now = QDateTime::currentMSecsSinceEpoch();
    if (count != previousReceived_) {
        if (previousReceived_ == 0) emit status(demo_ ? "Synthetic video · 640×360 / 15 fps" : "Jetson preview connected", true);
        previousReceived_ = count;
        lastFrameMs_ = now;
    }
    if (now - lastFrameMs_ > 8000) { fail("Stream timed out · Back then Camera to retry"); return; }
    GstStructure *stats = nullptr;
    g_object_get(sink_, "stats", &stats, nullptr);
    guint64 rendered = 0, dropped = 0;
    if (stats) {
        gst_structure_get_uint64(stats, "rendered", &rendered);
        gst_structure_get_uint64(stats, "dropped", &dropped);
        gst_structure_free(stats);
    }
    emit sample(rendered, dropped, count);
}

void VideoWorker::stop() {
    cancel_ = true;
    if (pending_) return; // Render job holds sink; release after its acknowledgement.
    release();
}

void VideoWorker::fail(const QString &text) {
    release();
    emit status(text, false);
}

void VideoWorker::release(bool notify) {
    if (timer_) timer_->stop();
    if (pipeline_) {
        gst_element_set_state(pipeline_, GST_STATE_NULL);
        if (sink_) g_object_set(sink_, "widget", nullptr, nullptr);
        if (bus_) gst_object_unref(bus_);
        if (queue_) gst_object_unref(queue_);
        if (sink_) gst_object_unref(sink_);
        gst_object_unref(pipeline_);
    }
    pipeline_ = sink_ = queue_ = nullptr;
    bus_ = nullptr;
    if (notify) { emit status("Preview off", false); emit released(); }
}

VideoController::VideoController(bool demo, const QString &uri) : worker_(new VideoWorker(demo, uri)) {
    worker_->moveToThread(&thread_);
    connect(&thread_, &QThread::finished, worker_, &QObject::deleteLater);
    connect(worker_, &VideoWorker::prepare, this, [this](quintptr pointer) {
        window_->scheduleRenderJob(new ReadyJob(reinterpret_cast<GstElement *>(pointer), worker_), QQuickWindow::BeforeSynchronizingStage);
        window_->update();
    });
    connect(worker_, &VideoWorker::status, this, [this](const QString &text, bool active) {
        status_ = text; active_ = active; emit changed();
    });
    connect(worker_, &VideoWorker::sample, this, [this](qulonglong r, qulonglong d, qulonglong n) {
        rendered = r; dropped = d; received = n;
    });
    connect(worker_, &VideoWorker::released, this, [this] {
        pipelinePresent = false;
        emit stopped();
        // A close/open during teardown is serialized here.
        if (wanted_ && restartPending_ && !shuttingDown_) {
            restartPending_ = false; status_ = "Preview off"; open();
        }
    });
    thread_.start();
}

VideoController::~VideoController() { thread_.quit(); thread_.wait(); }
void VideoController::attach(QQuickWindow *window, QQuickItem *item) { window_ = window; item_ = item; }
void VideoController::open() {
    if (shuttingDown_) return;
    const bool previouslyWanted = wanted_;
    wanted_ = true;
    emit changed();
    if (pipelinePresent) { if (!previouslyWanted) restartPending_ = true; return; }
    // Error release should not cause an automatic reconnect loop.
    if (previouslyWanted && status_ != "Preview off") return;
    rendered = dropped = received = 0;
    pipelinePresent = true;
    QMetaObject::invokeMethod(worker_, [this] { worker_->start(item_); }, Qt::QueuedConnection);
}
void VideoController::close() {
    wanted_ = false;
    restartPending_ = false;
    emit changed();
    QMetaObject::invokeMethod(worker_, [this] { worker_->stop(); }, Qt::QueuedConnection);
}
void VideoController::shutdown() { shuttingDown_ = true; close(); }
