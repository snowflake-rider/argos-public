#pragma once
#include <QByteArray>
#include <QPointF>
#include <QString>
#include <QVariantMap>
#include <QVector>
#include <memory>
#include <optional>

namespace argos {
constexpr qint64 StaleMs = 5000;
constexpr int MaxDisplayPoints = 2048;
constexpr int MaxDisplaySegments = 64;
struct Fix {
    qint64 timestamp = 0;
    double latitude = 0, longitude = 0;
    bool valid = false;
    std::optional<double> accuracy, speed, heading;
};
std::optional<Fix> parseFix(const QByteArray &line);
Fix demoFix(qint64 index, bool stationary = false);
double metres(const Fix &a, const Fix &b);
class GpsState {
  public:
    bool accept(const Fix &fix, qint64 wallMs, qint64 monotonicMs);
    void disconnected() {
        connected_ = false;
        fresh_ = false;
    }
    void connected() {
        connected_ = true;
        if (!fresh_)
            status_ = "Waiting for GPS";
    }
    void invalid() {
        fresh_ = false;
        status_ = "Invalid GPS data";
    }
    QString status(qint64 monotonicMs) const;
    bool fresh(qint64 monotonicMs) const;
    const std::optional<Fix> &position() const { return position_; }

  private:
    bool connected_ = false, fresh_ = false;
    qint64 freshUntil_ = 0, latestTimestamp_ = 0;
    QString status_ = "Waiting for GPS";
    std::optional<Fix> position_;
};
using Segment = QVector<QPointF>; // x=longitude, y=latitude
using Segments = QVector<Segment>;
QVariantMap geoJson(const Segments &segments);
class DisplayTrail {
  public:
    void append(const Fix &fix, bool newSegment);
    void clear() { segments_.clear(); }
    const Segments &segments() const { return segments_; }
    int size() const;

  private:
    void bound();
    Segments segments_;
};
Segments importGpx(const QString &path);

class TrackStore {
  public:
    explicit TrackStore(const QString &directory, bool writer = true);
    ~TrackStore();
    void start(qint64 wallMs);
    void pause();
    void resume();
    void stop(qint64 wallMs);
    void advance(qint64 elapsedMs);
    void gap() { split_ = true; }
    void record(const Fix &fix);
    void exportGpx(const QString &id, const QString &path);
    QString id() const { return id_; }
    QString state() const { return state_; }
    double distance() const { return distance_; }
    qint64 elapsed() const { return elapsed_; }
    qint64 samples() const { return samples_; }
    const DisplayTrail &trail() const { return trail_; }

  private:
    struct Private;
    std::unique_ptr<Private> d;
    QString id_, state_ = "idle";
    qint64 elapsed_ = 0, samples_ = 0;
    double distance_ = 0;
    int segment_ = -1;
    bool split_ = true;
    std::optional<Fix> anchor_, previous_;
    DisplayTrail trail_;
    void setState(const QString &state);
};
} // namespace argos
