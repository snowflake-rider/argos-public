#pragma once
#include "core.h"
#include <QElapsedTimer>
#include <QLocalSocket>
#include <QObject>
#include <QThread>
#include <QThreadPool>
#include <QTimer>
#include <QVariantMap>

namespace argos {
struct Options {
    bool demo = false, stationary = false, record = false;
    int history = 0;
    QString directory, socketPath, replayPath, routePath, configPath, mapMode;
};
class TrackingWorker : public QObject {
    Q_OBJECT
  public:
    explicit TrackingWorker(Options options) : options_(std::move(options)) {}
    void initialize();
    void snapshot();
    void command(const QString &command);
    void shutdown();
  signals:
    void result(QVariantMap telemetry, QVariantMap trail);
    void configured(QVariantMap config);

  private:
    Options options_;
    std::unique_ptr<TrackStore> store_;
    QLocalSocket *socket_ = nullptr;
    QTimer *timer_ = nullptr;
    QElapsedTimer clock_;
    QVector<Fix> replay_;
    GpsState gps_;
    qint64 index_ = 0, nextDemo_ = 0, lastElapsed_ = 0, reconnectAt_ = 0;
    qsizetype replayIndex_ = 0;
    int historyPoints_ = 0;
    QString error_;
    bool wasFresh_ = false, drainPending_ = false;
    void tick();
    void drain();
    void ingest(const Fix &fix, qint64 sourceNow);
    void accountTime();
    void fail(const QString &message);
};
class TrackingController : public QObject {
    Q_OBJECT
    Q_PROPERTY(QVariantMap telemetry READ telemetry NOTIFY changed)
    Q_PROPERTY(QVariantMap trail READ trail NOTIFY trailChanged)
    Q_PROPERTY(QVariantMap route READ route NOTIFY routeChanged)
    Q_PROPERTY(QVariantMap mapConfig READ mapConfig NOTIFY mapConfigChanged)
    Q_PROPERTY(bool busy READ busy NOTIFY busyChanged)
    Q_PROPERTY(QString message READ message NOTIFY messageChanged)
  public:
    explicit TrackingController(Options options, QObject *parent = nullptr);
    ~TrackingController() override;
    QVariantMap telemetry() const { return telemetry_; }
    QVariantMap trail() const { return trail_; }
    QVariantMap route() const { return route_; }
    QVariantMap mapConfig() const { return config_; }
    bool busy() const { return busy_; }
    QString message() const { return message_; }
    Q_INVOKABLE void command(const QString &command);
    Q_INVOKABLE void importRoute(const QString &path);
    Q_INVOKABLE void exportTrack(const QString &path);
    void shutdown();
  signals:
    void changed();
    void trailChanged();
    void routeChanged();
    void mapConfigChanged();
    void busyChanged();
    void messageChanged();

  private:
    QThread thread_;
    QThreadPool jobs_;
    TrackingWorker *worker_;
    Options options_;
    QTimer poll_;
    bool pending_ = false, busy_ = false, stopped_ = false, commandPending_ = false;
    QVariantMap telemetry_{{"state", "idle"}, {"status", "Starting GPS"},
                           {"distance_m", 0}, {"elapsed_ms", 0},
                           {"samples", 0},    {"fresh", false}};
    QVariantMap trail_, route_, config_;
    QString message_;
};
} // namespace argos
