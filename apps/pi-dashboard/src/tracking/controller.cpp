#include "controller.h"
#include <QCoreApplication>
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QFutureWatcher>
#include <QJsonDocument>
#include <QJsonObject>
#include <QUrl>
#include <QtConcurrentRun>
#include <stdexcept>

namespace argos {
namespace {
QByteArray readSmall(const QString &path, qint64 max) {
    QFile f(path);
    if (f.size() > max || !f.open(QIODevice::ReadOnly))
        throw std::runtime_error("Configuration/replay file unreadable or too large");
    auto bytes = f.read(max + 1);
    if (bytes.size() > max)
        throw std::runtime_error("File exceeds size limit");
    return bytes;
}
QVariantMap configuration(const Options &options) {
    QVariantMap result{{"attribution", "Argos fictional demo map · CC0"}, {"demo", true}};
    if (!options.mapMode.isEmpty() && options.mapMode != "online" && options.mapMode != "offline")
        throw std::runtime_error("Unknown map mode");
    if (options.mapMode.isEmpty() && !options.demo && !options.configPath.isEmpty()) {
        QJsonParseError error;
        const auto doc = QJsonDocument::fromJson(readSmall(options.configPath, 65536), &error);
        if (error.error != QJsonParseError::NoError || !doc.isObject())
            throw std::runtime_error("Invalid map configuration");
        result = doc.object().toVariantMap();
        result["demo"] = false;
        const QUrl url(result.value("style_url").toString());
        if (!url.isValid() ||
            (url.scheme() != "https" && url.scheme() != "file" &&
             !(url.scheme() == "http" && (url.host() == "127.0.0.1" || url.host() == "localhost"))))
            throw std::runtime_error("Style requires HTTPS, local file, or loopback HTTP");
        if (result.value("attribution").toString().isEmpty())
            throw std::runtime_error("Map provider attribution is required");
        if (url.isLocalFile()) {
            auto json = readSmall(url.toLocalFile(), 1024 * 1024);
            if (!QJsonDocument::fromJson(json).isObject())
                throw std::runtime_error("Invalid local style JSON");
            // Keep file URL: MapLibre's I/O worker resolves file resources.
        }
    } else if (options.mapMode == "offline" || (options.mapMode.isEmpty() && options.demo)) {
        result["style_json"] = QString::fromUtf8(readSmall(":/assets/demo/style.json", 1024 * 1024));
    } else {
        result = {{"style_url", "https://tiles.openfreemap.org/styles/liberty"},
                  {"attribution", "OpenFreeMap · © OpenMapTiles · © OpenStreetMap contributors"},
                  {"provider", "openfreemap"},
                  {"label", "OpenStreetMap · OpenFreeMap"},
                  {"demo", false}};
    }
    return result;
}
} // namespace
void TrackingWorker::initialize() {
    clock_.start();
    try {
        emit configured(configuration(options_));
    } catch (const std::exception &) {
        emit configured({{"error", "Map configuration unavailable"}});
    }
    try {
        store_ = std::make_unique<TrackStore>(options_.directory);
    } catch (const std::exception &e) {
        error_ = QString::fromUtf8(e.what());
    }
    if (!options_.replayPath.isEmpty()) {
        try {
            auto bytes = readSmall(options_.replayPath, 10 * 1024 * 1024);
            for (const auto &line : bytes.split('\n')) {
                if (line.trimmed().isEmpty())
                    continue;
                const auto f = parseFix(line);
                if (!f || (!replay_.isEmpty() && f->timestamp <= replay_.last().timestamp) ||
                    replay_.size() >= 100000)
                    throw std::runtime_error("Replay requires ordered valid JSON frames (max 100000)");
                replay_.append(*f);
            }
            if (replay_.isEmpty())
                throw std::runtime_error("Empty replay");
        } catch (const std::exception &e) {
            replay_.clear(); // Reject the whole replay, not just its malformed tail.
            error_ = QString::fromUtf8(e.what());
        }
    }
    if (!options_.demo && options_.replayPath.isEmpty()) {
        socket_ = new QLocalSocket(this);
        socket_->setReadBufferSize(65536);
        connect(socket_, &QLocalSocket::connected, this, [this] { gps_.connected(); });
        connect(socket_, &QLocalSocket::disconnected, this, [this] {
            gps_.disconnected();
            if (store_)
                store_->gap();
        });
        connect(socket_, &QLocalSocket::readyRead, this, &TrackingWorker::drain);
        connect(socket_, &QLocalSocket::errorOccurred, this, [this] {
            gps_.disconnected();
            if (store_)
                store_->gap();
        });
    }
    if (options_.record && store_)
        command("start");
    if (options_.history > 0 && store_) {
        // Benchmark-only preloaded DISPLAY geometry. Never inserts fake recorded samples.
        DisplayTrail history;
        for (int i = 0; i < options_.history; ++i)
            history.append(demoFix(i), i % 10000 == 0);
        historyPoints_ = history.size();
        emit result({{"benchmark_history", true}}, geoJson(history.segments()));
    }
    timer_ = new QTimer(this);
    timer_->setInterval(100);
    connect(timer_, &QTimer::timeout, this, &TrackingWorker::tick);
    timer_->start();
    tick();
}
void TrackingWorker::fail(const QString &message) {
    error_ = message;
    // Stop accepting writes after a failure; the last durable state recovers as interrupted.
    store_.reset();
}
void TrackingWorker::accountTime() {
    const qint64 now = clock_.elapsed();
    if (store_)
        store_->advance(now - lastElapsed_);
    lastElapsed_ = now;
}
void TrackingWorker::ingest(const Fix &fix, qint64 sourceNow) {
    const bool accepted = gps_.accept(fix, sourceNow, clock_.elapsed());
    if (store_) {
        if (accepted)
            store_->record(fix);
        else
            store_->gap();
    }
}
void TrackingWorker::tick() {
    try {
        const auto now = clock_.elapsed();
        if (now - lastElapsed_ >= 1000)
            accountTime();
        if (options_.demo && now >= nextDemo_ && options_.replayPath.isEmpty()) {
            const auto f = demoFix(index_++, options_.stationary);
            ingest(f, f.timestamp);
            nextDemo_ = now + 1000;
        } else if (!replay_.isEmpty()) {
            int budget = 32;
            while (replayIndex_ < replay_.size() && budget-- &&
                   replay_[replayIndex_].timestamp - replay_.first().timestamp <= now) {
                ingest(replay_[replayIndex_], replay_[replayIndex_].timestamp);
                ++replayIndex_;
            }
            if (replayIndex_ == replay_.size() &&
                now - replay_.last().timestamp + replay_.first().timestamp >= StaleMs)
                gps_.disconnected();
        } else if (socket_ && !options_.socketPath.isEmpty() &&
                   socket_->state() == QLocalSocket::UnconnectedState && now >= reconnectAt_) {
            reconnectAt_ = now + 2000;
            socket_->connectToServer(options_.socketPath, QIODevice::ReadOnly);
        }
        if (wasFresh_ && !gps_.fresh(now) && store_)
            store_->gap();
        wasFresh_ = gps_.fresh(now);
    } catch (const std::exception &e) {
        fail(QString::fromUtf8(e.what()));
    }
}
void TrackingWorker::drain() {
    if (drainPending_)
        return;
    try {
        int budget = 32;
        while (socket_->canReadLine() && budget--) {
            const auto line = socket_->readLine(4097);
            if (line.size() > 4096 || !line.endsWith('\n')) {
                socket_->abort();
                gps_.invalid();
                if (store_)
                    store_->gap();
                return;
            }
            const auto f = parseFix(line);
            if (f)
                ingest(*f, QDateTime::currentMSecsSinceEpoch());
            else {
                gps_.invalid();
                if (store_)
                    store_->gap();
            }
        }
        if (!socket_->canReadLine() && socket_->bytesAvailable() > 4096) {
            socket_->abort();
            gps_.invalid();
            if (store_)
                store_->gap();
        }
        if (socket_->canReadLine()) {
            drainPending_ = true;
            QTimer::singleShot(0, this, [this] {
                drainPending_ = false;
                drain();
            });
        }
    } catch (const std::exception &e) {
        fail(QString::fromUtf8(e.what()));
    }
}
void TrackingWorker::command(const QString &command) {
    // A rejected replay has no data source. Preserve the last stored track.
    if (command == "start" && !options_.replayPath.isEmpty() && replay_.isEmpty())
        return;
    try {
        if (store_) {
            accountTime();
            if (command == "start")
                store_->start(QDateTime::currentMSecsSinceEpoch());
            else if (command == "pause")
                store_->pause();
            else if (command == "resume")
                store_->resume();
            else if (command == "stop")
                store_->stop(QDateTime::currentMSecsSinceEpoch());
        }
    } catch (const std::exception &e) {
        fail(QString::fromUtf8(e.what()));
    }
}
void TrackingWorker::snapshot() {
    const qint64 now = clock_.elapsed();
    QVariantMap value{
        {"status", gps_.status(now)},
        {"fresh", gps_.fresh(now)},
        {"demo", options_.demo || !options_.replayPath.isEmpty()},
        {"state", store_ ? store_->state() : "error"},
        {"track_id", store_ ? store_->id() : QString()},
        {"distance_m", store_ ? store_->distance() : 0},
        {"elapsed_ms", store_ ? store_->elapsed() : 0},
        {"samples", store_ ? store_->samples() : 0},
        {"error", error_},
        {"display_points", options_.history ? historyPoints_ : (store_ ? store_->trail().size() : 0)}};
    if (const auto &f = gps_.position()) {
        value["latitude"] = f->latitude;
        value["longitude"] = f->longitude;
        value["timestamp"] = f->timestamp;
        if (f->accuracy)
            value["accuracy_m"] = *f->accuracy;
        if (gps_.fresh(now) && f->speed)
            value["speed_mps"] = *f->speed;
        if (f->heading)
            value["heading_deg"] = *f->heading;
    }
    emit result(value, store_ ? geoJson(store_->trail().segments()) : QVariantMap{});
}
void TrackingWorker::shutdown() {
    if (timer_)
        timer_->stop();
    if (socket_)
        socket_->abort();
    try {
        accountTime();
        if (store_)
            store_->stop(QDateTime::currentMSecsSinceEpoch());
    } catch (const std::exception &) { /* Durable rows remain recoverable. */
    }
    store_.reset();
}
TrackingController::TrackingController(Options options, QObject *parent)
    : QObject(parent), worker_(new TrackingWorker(options)), options_(std::move(options)) {
    jobs_.setMaxThreadCount(1);
    worker_->moveToThread(&thread_);
    connect(&thread_, &QThread::finished, worker_, &QObject::deleteLater);
    connect(&thread_, &QThread::started, worker_, &TrackingWorker::initialize);
    connect(worker_, &TrackingWorker::configured, this, [this](QVariantMap config) {
        config_ = std::move(config);
        emit mapConfigChanged();
    });
    connect(worker_, &TrackingWorker::result, this, [this](QVariantMap telemetry, QVariantMap trail) {
        if (telemetry.contains("benchmark_history")) {
            trail_ = std::move(trail);
            emit trailChanged();
            return;
        }
        pending_ = false;
        telemetry_ = std::move(telemetry);
        emit changed();
        if (options_.history == 0 && trail_ != trail) {
            trail_ = std::move(trail);
            emit trailChanged();
        }
    });
    poll_.setInterval(500);
    connect(&poll_, &QTimer::timeout, this, [this] {
        if (pending_ || stopped_)
            return;
        pending_ = true;
        QMetaObject::invokeMethod(worker_, &TrackingWorker::snapshot, Qt::QueuedConnection);
    });
    thread_.start();
    poll_.start();
    if (!options_.routePath.isEmpty())
        importRoute(options_.routePath);
}
TrackingController::~TrackingController() {
    shutdown();
    jobs_.waitForDone();
}
void TrackingController::shutdown() {
    if (stopped_)
        return;
    stopped_ = true;
    poll_.stop();
    QMetaObject::invokeMethod(worker_, &TrackingWorker::shutdown, Qt::BlockingQueuedConnection);
    thread_.quit();
    thread_.wait();
}
void TrackingController::command(const QString &command) {
    if (stopped_ || commandPending_)
        return;
    commandPending_ = true;
    QMetaObject::invokeMethod(
        worker_,
        [this, command] {
            worker_->command(command);
            QMetaObject::invokeMethod(this, [this] { commandPending_ = false; }, Qt::QueuedConnection);
        },
        Qt::QueuedConnection);
}
void TrackingController::importRoute(const QString &path) {
    if (busy_ || stopped_)
        return;
    busy_ = true;
    emit busyChanged();
    auto *watch = new QFutureWatcher<QVariantMap>(this);
    connect(watch, &QFutureWatcher<QVariantMap>::finished, this, [this, watch] {
        const auto result = watch->result();
        if (result.contains("error"))
            message_ = result["error"].toString();
        else {
            route_ = result;
            emit routeChanged();
            message_ = "Route imported · blue dashed line";
        }
        busy_ = false;
        emit busyChanged();
        emit messageChanged();
        watch->deleteLater();
    });
    watch->setFuture(QtConcurrent::run(&jobs_, [path] {
        try {
            return geoJson(importGpx(QUrl(path).isLocalFile() ? QUrl(path).toLocalFile() : path));
        } catch (const std::exception &e) {
            return QVariantMap{{"error", QString::fromUtf8(e.what())}};
        }
    }));
}
void TrackingController::exportTrack(const QString &path) {
    if (busy_ || stopped_ || telemetry_["track_id"].toString().isEmpty())
        return;
    busy_ = true;
    emit busyChanged();
    const auto id = telemetry_["track_id"].toString(), directory = options_.directory;
    auto *watch = new QFutureWatcher<QString>(this);
    connect(watch, &QFutureWatcher<QString>::finished, this, [this, watch] {
        message_ = watch->result();
        busy_ = false;
        emit busyChanged();
        emit messageChanged();
        watch->deleteLater();
    });
    watch->setFuture(QtConcurrent::run(&jobs_, [path, id, directory] {
        try {
            TrackStore store(directory, false);
            store.exportGpx(id, path);
            return QString("GPX export saved");
        } catch (const std::exception &e) {
            return QString::fromUtf8(e.what());
        }
    }));
}
} // namespace argos
