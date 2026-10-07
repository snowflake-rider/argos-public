#include "map.h"
#include "metrics.h"
#include "tracking/controller.h"
#include "video.h"
#include <QCommandLineParser>
#include <QElapsedTimer>
#include <QFile>
#include <QFuture>
#include <QGuiApplication>
#include <QImage>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMutex>
#include <QMutexLocker>
#include <QOpenGLContext>
#include <QOpenGLFunctions>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QStandardPaths>
#include <QtConcurrentRun>
#include <algorithm>
#include <csignal>
#include <cstdio>
#include <vector>

static volatile std::sig_atomic_t interrupted = 0;
static void signalHandler(int) { interrupted = 1; }

int main(int argc, char **argv) {
    // GStreamer diagnostics may contain RTSP credentials. This executable uses
    // sanitized status messages instead. Never enable GST_DEBUG in production.
    qunsetenv("GST_DEBUG");
    qunsetenv("GST_DEBUG_FILE");
    // MapLibre Qt logs provider errors via Qt, including URLs. Its private native
    // Log observer is not exported by QMapLibre. Consume those records here.
    qInstallMessageHandler([](QtMsgType type, const QMessageLogContext &, const QString &message) {
        const QString safe = message.startsWith("[ ")
                                 ? QString("MapLibre resource/render diagnostic (details suppressed)")
                                 : message;
        const auto bytes = safe.toLocal8Bit();
        std::fprintf(stderr, "%s\n", bytes.constData());
        if (type == QtFatalMsg)
            std::abort();
    });
    gst_init(nullptr, nullptr);
    gst_debug_set_active(FALSE);
    QQuickWindow::setGraphicsApi(QSGRendererInterface::OpenGL);
    QGuiApplication app(argc, argv);
    app.setQuitOnLastWindowClosed(false);
    app.setApplicationName("argos-dashboard");
    QCommandLineParser parser;
    parser.addHelpOption();
    parser.addOption({"demo", "Use offline deterministic GPS replay, local map, and test video"});
    parser.addOption({"map", "Basemap: online (OpenStreetMap) or offline (fictional). Overrides map-config; --demo defaults to offline", "mode"});
    parser.addOption({"camera", "Open camera after scene initialization"});
    parser.addOption({"run-seconds", "Exit after N seconds", "N", "0"});
    parser.addOption({"cycles", "Exercise N preview open/close cycles", "N", "0"});
    parser.addOption({"metrics", "Write per-second JSONL metrics", "path"});
    parser.addOption({"screenshot", "Save a window capture after 3 seconds", "path"});
    parser.addOption({"expect-video", "Fail unless at least four frames arrive"});
    parser.addOption({"expect-error", "Fail unless preview reports an error"});
    parser.addOption({"expect-recovery", "Retry after stream failure and require recovery"});
    parser.addOption(
        {"gps-socket", "Read-only NDJSON Unix socket", "path", qEnvironmentVariable("ARGOS_GPS_SOCKET")});
    parser.addOption({"replay", "Ordered NDJSON replay file using a virtual clock", "path"});
    parser.addOption({"map-config", "Custom map configuration JSON (ignored by --demo or --map)", "path",
                      qEnvironmentVariable("ARGOS_MAP_CONFIG")});
    parser.addOption({"route", "Import a planned GPX route", "path"});
    parser.addOption(
        {"recordings-dir", "Private local dashboard tracks", "path",
         QStandardPaths::writableLocation(QStandardPaths::AppLocalDataLocation) + "/recordings"});
    parser.addOption({"record", "Start recording on launch"});
    parser.addOption({"stationary", "Use stationary GPS in demo"});
    parser.addOption(
        {"history-points", "Preload N demo display points for benchmark (max 1000000)", "N", "0"});
    parser.process(app);
    if (parser.isSet("map") && parser.value("map") != "online" && parser.value("map") != "offline") {
        qCritical("--map must be online or offline");
        return 2;
    }
    bool secondsOk = false, cyclesOk = false;
    const int seconds = parser.value("run-seconds").toInt(&secondsOk);
    const int cycles = parser.value("cycles").toInt(&cyclesOk);
    if (!secondsOk || !cyclesOk || seconds < 0 || cycles < 0)
        return 2;
    bool historyOk = false;
    const int history = parser.value("history-points").toInt(&historyOk);
    if (!historyOk || history < 0 || history > 1000000 || (history && !parser.isSet("demo")))
        return 2;
    argos::Options options;
    options.demo = parser.isSet("demo");
    options.stationary = parser.isSet("stationary");
    options.record = parser.isSet("record");
    options.history = history;
    options.directory = parser.value("recordings-dir");
    options.socketPath = parser.value("gps-socket");
    options.replayPath = parser.value("replay");
    options.routePath = parser.value("route");
    options.configPath = parser.value("map-config");
    options.mapMode = parser.value("map");
    argos::TrackingController tracking(options);
    qmlRegisterType<NativeMap>("Argos", 1, 0, "NativeMap");
    GstElement *registration = gst_element_factory_make("qml6glsink", nullptr);
    if (!registration) {
        qCritical("qml6glsink is missing; run scripts/setup.sh");
        return 2;
    }
    gst_object_unref(registration);
    VideoController video(parser.isSet("demo"), qEnvironmentVariable("ARGOS_VIDEO_URI"));
    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty("video", &video);
    engine.rootContext()->setContextProperty("tracking", &tracking);
    engine.rootContext()->setContextProperty("syntheticVideo", parser.isSet("demo"));
    engine.load(QUrl("qrc:/qml/Main.qml"));
    if (engine.rootObjects().isEmpty())
        return 2;
    auto *window = qobject_cast<QQuickWindow *>(engine.rootObjects().first());
    auto *item = window->findChild<QQuickItem *>("videoItem");
    if (!item)
        return 2;
    video.attach(window, item);
    auto *nativeMap = window->findChild<NativeMap *>("nativeMap");
    if (!nativeMap)
        return 2;

    std::unique_ptr<MetricsWriter> metrics;
    if (parser.isSet("metrics")) {
        metrics = std::make_unique<MetricsWriter>(parser.value("metrics"));
        metrics->start();
    }
    QFuture<bool> screenshot;
    bool screenshotStarted = false;
    QElapsedTimer clock;
    clock.start();
    QMutex mutex;
    std::vector<double> drawTimes, frameIntervals;
    qint64 drawStart = 0, lastSwap = 0;
    QString renderer = "uninitialized";
    QObject::connect(
        window, &QQuickWindow::sceneGraphInitialized, window,
        [&] {
            auto *context = QOpenGLContext::currentContext();
            if (context) {
                const auto *name = context->functions()->glGetString(GL_RENDERER);
                QMutexLocker lock(&mutex);
                renderer = QString::fromLatin1(reinterpret_cast<const char *>(name));
                qInfo().noquote() << "graphics_api=OpenGL renderer=" << renderer;
            }
        },
        Qt::DirectConnection);
    QObject::connect(
        window, &QQuickWindow::beforeRendering, window, [&] { drawStart = clock.nsecsElapsed(); },
        Qt::DirectConnection);
    QObject::connect(
        window, &QQuickWindow::afterRendering, window,
        [&] {
            QMutexLocker lock(&mutex);
            if (drawTimes.size() < 1000)
                drawTimes.push_back((clock.nsecsElapsed() - drawStart) / 1e6);
        },
        Qt::DirectConnection);
    QObject::connect(
        window, &QQuickWindow::frameSwapped, window,
        [&] {
            const auto now = clock.nsecsElapsed();
            QMutexLocker lock(&mutex);
            if (lastSwap && frameIntervals.size() < 1000)
                frameIntervals.push_back((now - lastSwap) / 1e6);
            lastSwap = now;
        },
        Qt::DirectConnection);
    bool quitting = false, sawVideo = false, sawError = false, sawRecovery = false;
    bool hadVideoBeforeError = false, retryScheduled = false;
    int completed = 0, exitCode = 0;
    qint64 hiddenSince = -1, previousTick = 0;
    double maxEventDelayMs = 0;
    const auto finish = [&] {
        if (quitting)
            return;
        quitting = true;
        tracking.shutdown();
        if (cycles && completed != cycles)
            exitCode = 1;
        if (parser.isSet("expect-video") && !sawVideo)
            exitCode = 1;
        if (parser.isSet("expect-error") && !sawError)
            exitCode = 1;
        if (parser.isSet("expect-recovery") && !sawRecovery)
            exitCode = 1;
        QObject::connect(&video, &VideoController::stopped, &app, [&] { app.exit(exitCode); });
        video.shutdown();
    };
    QObject::connect(window, &QWindow::visibleChanged, &app, [&](bool visible) {
        if (!visible)
            finish();
    });
    std::signal(SIGINT, signalHandler);
    std::signal(SIGTERM, signalHandler);
    QObject::connect(&video, &VideoController::changed, &app, [&] {
        if (video.status().contains("unavailable") || video.status().contains("timed out") ||
            video.status().contains("No stream") || video.status().contains("Invalid") ||
            video.status().contains("ended") || video.status().contains("failed")) {
            if (!sawError)
                qInfo() << "preview_error_observed";
            sawError = true;
            if (sawVideo)
                hadVideoBeforeError = true;
        }
    });
    QObject::connect(&video, &VideoController::stopped, &app, [&] {
        if (cycles && !quitting && !video.requested()) {
            hiddenSince = clock.elapsed();
            ++completed;
            qInfo() << "cycle_released=" << completed << "pipeline_present=" << video.pipelinePresent;
        }
    });
    QTimer tick;
    tick.setInterval(20);
    QObject::connect(&tick, &QTimer::timeout, &app, [&] {
        const auto now = clock.elapsed();
        if (previousTick)
            maxEventDelayMs = std::max(maxEventDelayMs, double(std::max<qint64>(0, now - previousTick - 20)));
        previousTick = now;
        if (video.rendered >= 4 && video.active()) {
            sawVideo = true;
            if (hadVideoBeforeError)
                sawRecovery = true;
            if (cycles && video.requested())
                video.close();
        }
        if (cycles && hiddenSince >= 0 && now - hiddenSince >= 1000) {
            hiddenSince = -1;
            if (completed >= cycles)
                finish();
            else
                video.open();
        }
        if (parser.isSet("expect-recovery") && sawError && !video.pipelinePresent && !quitting &&
            !retryScheduled) {
            retryScheduled = true;
            video.close();
            QTimer::singleShot(1000, &video, [&] {
                retryScheduled = false;
                if (!quitting)
                    video.open();
            });
        }
        if (metrics && metrics->failed()) {
            qWarning("Metrics output failed");
            exitCode = 1;
            finish();
        }
        if (interrupted || (seconds && now >= seconds * 1000LL))
            finish();
    });
    tick.start();
    QTimer reporter;
    reporter.setInterval(1000);
    QObject::connect(&reporter, &QTimer::timeout, &app, [&] {
        QMutexLocker lock(&mutex);
        const auto percentile = [](std::vector<double> v, double p) {
            if (v.empty())
                return 0.0;
            std::sort(v.begin(), v.end());
            return v[std::min(v.size() - 1, size_t((v.size() - 1) * p))];
        };
        QJsonObject row{{"elapsed_s", clock.elapsed() / 1000.0},
                        {"renderer", renderer},
                        {"render_cpu_p95_ms", percentile(drawTimes, .95)},
                        {"present_interval_p95_ms", percentile(frameIntervals, .95)},
                        {"present_count", int(frameIntervals.size())},
                        {"event_loop_max_delay_ms", maxEventDelayMs},
                        {"preview_requested", video.requested()},
                        {"preview_active", video.active()},
                        {"pipeline_present", video.pipelinePresent},
                        {"video_rendered", qint64(video.rendered)},
                        {"video_dropped", qint64(video.dropped)},
                        {"video_received", qint64(video.received)},
                        {"cycles_completed", completed},
                        {"status", video.status()},
                        {"map_status", nativeMap->status()},
                        {"map_following", nativeMap->following()},
                        {"map_center_lat", nativeMap->centerLatitude()},
                        {"map_center_lon", nativeMap->centerLongitude()},
                        {"map_zoom", nativeMap->zoom()},
                        {"recording_state", tracking.telemetry().value("state").toString()},
                        {"recorded_samples", tracking.telemetry().value("samples").toLongLong()},
                        {"display_points", tracking.telemetry().value("display_points").toInt()},
                        {"gps_status", tracking.telemetry().value("status").toString()}};
        if (metrics && !metrics->append(QJsonDocument(row).toJson(QJsonDocument::Compact) + '\n')) {
            exitCode = 1;
        }
        drawTimes.clear();
        frameIntervals.clear();
        maxEventDelayMs = 0;
    });
    reporter.start();
    if (parser.isSet("camera") || cycles)
        QTimer::singleShot(1000, &video, &VideoController::open);
    if (parser.isSet("screenshot"))
        QTimer::singleShot(3000, window, [&] {
            const auto capture = window->grabWindow();
            const auto destination = parser.value("screenshot");
            screenshotStarted = true;
            screenshot = QtConcurrent::run([capture, destination] { return capture.save(destination); });
        });
    int result = app.exec();
    if (metrics) {
        metrics->finish();
        if (metrics->failed())
            result = 1;
    }
    if (parser.isSet("screenshot")) {
        if (!screenshotStarted)
            result = 1;
        else {
            screenshot.waitForFinished();
            if (!screenshot.result())
                result = 1;
        }
    }
    qInfo() << "validation_exit=" << result << "video_seen=" << sawVideo << "error_seen=" << sawError
            << "recovery_seen=" << sawRecovery << "cycles=" << completed;
    // Stop render callbacks while their stack-owned metrics remain alive.
    window->hide();
    window->releaseResources();
    QObject::disconnect(window, nullptr, window, nullptr);
    // Video shutdown is acknowledged before the engine destroys its QQuickItem.
    return result;
}
