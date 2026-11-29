#pragma once
#include <QObject>
#include <QThread>
#include <QTimer>
#include <QQuickItem>
#include <QQuickWindow>
#include <gst/gst.h>
#include <atomic>

// All pipeline ownership and state transitions live on this worker, except
// sink READY, which acquires Qt's GL context in a render-thread job.
class VideoWorker : public QObject {
    Q_OBJECT
public:
    VideoWorker(bool demo, QString uri) : demo_(demo), uri_(std::move(uri)) {}
    void start(QQuickItem *item);
    void ready(bool ok);
    void stop();
signals:
    void prepare(quintptr sink);
    void status(QString text, bool active);
    void sample(qulonglong rendered, qulonglong dropped, qulonglong received);
    void released();
private:
    void release(bool notify = true);
    void poll();
    void fail(const QString &text);
    static gint selectDecoder(GstElement *, GstPad *, GstCaps *, GstElementFactory *, gpointer);
    static void elementAdded(GstBin *, GstBin *, GstElement *, gpointer);
    static GstPadProbeReturn bufferProbe(GstPad *, GstPadProbeInfo *, gpointer);
    bool demo_, pending_ = false, cancel_ = false, softwareFallback_ = false;
    QQuickItem *item_ = nullptr;
    std::atomic_bool hardwareSelected_{false};
    QString uri_;
    GstElement *pipeline_ = nullptr, *sink_ = nullptr, *queue_ = nullptr;
    GstBus *bus_ = nullptr;
    QTimer *timer_ = nullptr;
    std::atomic<qulonglong> received_{0};
    qint64 lastFrameMs_ = 0;
    qulonglong previousReceived_ = 0;
};

class VideoController : public QObject {
    Q_OBJECT
    Q_PROPERTY(QString status READ status NOTIFY changed)
    Q_PROPERTY(bool active READ active NOTIFY changed)
    Q_PROPERTY(bool requested READ requested NOTIFY changed)
public:
    VideoController(bool demo, const QString &uri);
    ~VideoController() override;
    void attach(QQuickWindow *window, QQuickItem *item);
    QString status() const { return status_; }
    bool active() const { return active_; }
    bool requested() const { return wanted_; }
    Q_INVOKABLE void open();
    Q_INVOKABLE void close();
    void shutdown();
    qulonglong rendered = 0, dropped = 0, received = 0;
    bool pipelinePresent = false;
signals:
    void changed();
    void stopped();
private:
    QThread thread_;
    VideoWorker *worker_;
    QQuickWindow *window_ = nullptr;
    QQuickItem *item_ = nullptr;
    QString status_ = "Preview off";
    bool active_ = false, wanted_ = false, shuttingDown_ = false, restartPending_ = false;
};
