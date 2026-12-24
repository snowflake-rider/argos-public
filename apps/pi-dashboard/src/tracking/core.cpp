#include "core.h"
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLockFile>
#include <QSaveFile>
#include <QTimeZone>
#include <QUuid>
#include <QXmlStreamReader>
#include <QXmlStreamWriter>
#include <algorithm>
#include <cmath>
#include <sqlite3.h>
#include <stdexcept>

namespace argos {
namespace {
void require(bool ok, const char *message) {
    if (!ok)
        throw std::runtime_error(message);
}
bool coord(double lat, double lon) {
    return std::isfinite(lat) && std::isfinite(lon) && std::abs(lat) <= 90 && std::abs(lon) <= 180;
}
QString iso(qint64 ms) {
    return QDateTime::fromMSecsSinceEpoch(ms, QTimeZone::UTC).toString(Qt::ISODateWithMs);
}
struct Statement {
    sqlite3_stmt *s = nullptr;
    Statement(sqlite3 *db, const char *sql) {
        require(sqlite3_prepare_v2(db, sql, -1, &s, nullptr) == SQLITE_OK, "Track database query failed");
    }
    ~Statement() { sqlite3_finalize(s); }
    void text(int i, const QString &v) {
        const auto bytes = v.toUtf8();
        sqlite3_bind_text(s, i, bytes.constData(), bytes.size(), SQLITE_TRANSIENT);
    }
    void number(int i, double v) { sqlite3_bind_double(s, i, v); }
    void integer(int i, qint64 v) { sqlite3_bind_int64(s, i, v); }
    void optional(int i, const std::optional<double> &v) {
        if (v)
            number(i, *v);
        else
            sqlite3_bind_null(s, i);
    }
    void done() { require(sqlite3_step(s) == SQLITE_DONE, "Track database write failed (check free space)"); }
};
void sql(sqlite3 *db, const char *query) {
    require(sqlite3_exec(db, query, nullptr, nullptr, nullptr) == SQLITE_OK,
            "Track database unavailable or full");
}
} // namespace
std::optional<Fix> parseFix(const QByteArray &line) {
    if (line.size() > 4096)
        return {};
    QJsonParseError error;
    auto doc = QJsonDocument::fromJson(line, &error);
    if (error.error != QJsonParseError::NoError || !doc.isObject())
        return {};
    const auto o = doc.object();
    if (!o["timestamp"].isString() || !o["valid"].isBool())
        return {};
    const auto timeText = o["timestamp"].toString();
    // An explicit UTC designator or numeric offset is mandatory.
    if (!timeText.endsWith('Z') && !timeText.mid(10).contains('+') && !timeText.mid(10).contains('-'))
        return {};
    const auto time = QDateTime::fromString(timeText, Qt::ISODateWithMs);
    if (!time.isValid())
        return {};
    Fix f;
    f.timestamp = time.toMSecsSinceEpoch();
    f.valid = o["valid"].toBool();
    if (f.valid) {
        if (!o["latitude"].isDouble() || !o["longitude"].isDouble())
            return {};
        f.latitude = o["latitude"].toDouble();
        f.longitude = o["longitude"].toDouble();
        if (!coord(f.latitude, f.longitude))
            return {};
    }
    auto optional = [&](const char *name, double max, std::optional<double> &out) {
        if (!o.contains(name) || o[name].isNull())
            return true;
        if (!o[name].isDouble())
            return false;
        const double n = o[name].toDouble();
        if (!std::isfinite(n) || n < 0 || n > max)
            return false;
        out = n;
        return true;
    };
    if (!optional("accuracy_m", 100000, f.accuracy) || !optional("speed_mps", 1000, f.speed) ||
        !optional("heading_deg", 360, f.heading))
        return {};
    return f;
}
bool GpsState::accept(const Fix &fix, qint64 wallMs, qint64 monotonicMs) {
    connected_ = true;
    if (fix.timestamp <= latestTimestamp_ || wallMs - fix.timestamp >= StaleMs ||
        fix.timestamp - wallMs > 2000) {
        fresh_ = false;
        status_ = "Stale / out-of-order GPS";
        return false;
    }
    latestTimestamp_ = fix.timestamp;
    if (!fix.valid) {
        fresh_ = false;
        status_ = "No GPS fix";
        return false;
    }
    position_ = fix;
    fresh_ = true;
    // Transit consumes the fix's lifetime. A slightly fast receiver cannot
    // extend it beyond five seconds from arrival.
    freshUntil_ = monotonicMs + StaleMs - std::max<qint64>(0, wallMs - fix.timestamp);
    status_ = "GPS fix";
    return true;
}
bool GpsState::fresh(qint64 now) const {
    return connected_ && fresh_ && now < freshUntil_;
}
QString GpsState::status(qint64 now) const {
    if (!connected_)
        return "GPS disconnected";
    if (fresh_ && !fresh(now))
        return "GPS stale";
    return status_;
}
Fix demoFix(qint64 index, bool stationary) {
    constexpr qint64 epoch = 1791374400000LL; // Fixed epoch; replay clock, not wall time.
    constexpr double pi = 3.14159265358979323846;
    double phase = (stationary ? 0 : index % 360) * 2 * pi / 360;
    Fix f;
    f.timestamp = epoch + index * 1000;
    f.valid = true;
    f.latitude = 37.5665 + .0017 * std::sin(phase);
    f.longitude = 126.9780 + .0022 * std::cos(phase);
    f.accuracy = 4;
    f.speed = stationary ? 0 : 3.35;
    f.heading = std::fmod(360.0 - phase * 180 / pi, 360.0);
    return f;
}
double metres(const Fix &a, const Fix &b) {
    constexpr double rad = 3.14159265358979323846 / 180;
    const double dy = (b.latitude - a.latitude) * rad, dx = (b.longitude - a.longitude) * rad;
    const double h = std::sin(dy / 2) * std::sin(dy / 2) + std::cos(a.latitude * rad) *
                                                               std::cos(b.latitude * rad) * std::sin(dx / 2) *
                                                               std::sin(dx / 2);
    return 12742000 * std::asin(std::sqrt(std::clamp(h, 0.0, 1.0)));
}
int DisplayTrail::size() const {
    int n = 0;
    for (const auto &s : segments_)
        n += s.size();
    return n;
}
void DisplayTrail::append(const Fix &f, bool newSegment) {
    if (segments_.isEmpty() || newSegment)
        segments_.append(Segment{});
    auto &s = segments_.last();
    QPointF point(f.longitude, f.latitude);
    if (s.isEmpty() || s.last() != point)
        s.append(point);
    bound();
}
void DisplayTrail::bound() {
    while (segments_.size() > MaxDisplaySegments)
        segments_.removeFirst();
    if (size() <= MaxDisplayPoints)
        return;
    // Endpoint-preserving decimation on each segment. Never merge across gaps.
    for (auto &s : segments_) {
        if (s.size() < 4)
            continue;
        Segment reduced{s.first()};
        for (qsizetype i = 2; i < s.size() - 1; i += 2)
            reduced.append(s[i]);
        reduced.append(s.last());
        s = std::move(reduced);
    }
    while (size() > MaxDisplayPoints && segments_.size() > 1)
        segments_.removeFirst();
}
QVariantMap geoJson(const Segments &segments) {
    QVariantList lines;
    for (const auto &s : segments) {
        if (s.size() < 2)
            continue;
        QVariantList line;
        for (const auto &p : s)
            line.append(QVariant(QVariantList{p.x(), p.y()}));
        lines.append(QVariant(line));
    }
    return {{"type", "Feature"},
            {"properties", QVariantMap{}},
            {"geometry", QVariantMap{{"type", "MultiLineString"}, {"coordinates", lines}}}};
}
Segments importGpx(const QString &path) {
    QFile file(path);
    require(file.size() <= 10 * 1024 * 1024 && file.open(QIODevice::ReadOnly),
            "GPX unreadable or exceeds 10 MiB");
    QXmlStreamReader xml(&file);
    DisplayTrail display;
    int count = 0, segments = 0, depth = 0;
    bool root = false, inTrack = false, inSegment = false, inRoute = false, split = true;
    while (!xml.atEnd()) {
        const auto token = xml.readNext();
        require(token != QXmlStreamReader::DTD && token != QXmlStreamReader::EntityReference,
                "GPX DTD/entities are not supported");
        if (xml.isStartElement()) {
            ++depth;
            require(depth <= 32, "GPX nesting exceeds limit");
            const auto n = xml.name();
            if (depth == 1) {
                require(n == u"gpx", "Expected GPX root");
                root = true;
                require(xml.namespaceUri().isEmpty() ||
                            xml.namespaceUri() == u"http://www.topografix.com/GPX/1/1" ||
                            xml.namespaceUri() == u"http://www.topografix.com/GPX/1/0",
                        "Unsupported GPX namespace");
            }
            if (n == u"trk" && depth == 2)
                inTrack = true;
            else if ((n == u"trkseg" && inTrack && depth == 3) || (n == u"rte" && depth == 2)) {
                if (n == u"rte")
                    inRoute = true;
                else
                    inSegment = true;
                split = true;
                require(++segments <= MaxDisplaySegments, "GPX exceeds 64 segments");
            } else if ((n == u"trkpt" && inSegment && depth == 4) ||
                       (n == u"rtept" && inRoute && depth == 3)) {
                bool a = false, b = false;
                Fix f;
                f.valid = true;
                f.latitude = xml.attributes().value("lat").toDouble(&a);
                f.longitude = xml.attributes().value("lon").toDouble(&b);
                require(a && b && coord(f.latitude, f.longitude), "Invalid GPX coordinate");
                require(++count <= 100000, "GPX exceeds 100000 points");
                display.append(f, split);
                split = false;
            } else if (n == u"trkpt" || n == u"rtept" || n == u"trkseg") {
                throw std::runtime_error("Invalid GPX segment structure");
            }
        } else if (xml.isEndElement()) {
            if (xml.name() == u"trk")
                inTrack = false;
            if (xml.name() == u"trkseg")
                inSegment = false;
            if (xml.name() == u"rte")
                inRoute = false;
            --depth;
        }
        require(file.pos() <= 10 * 1024 * 1024, "GPX exceeds 10 MiB");
    }
    require(root && !xml.hasError() && count > 0, "Malformed or empty GPX");
    return display.segments();
}
struct TrackStore::Private {
    sqlite3 *db = nullptr;
    std::unique_ptr<QLockFile> lock;
    ~Private() {
        if (db)
            sqlite3_close(db);
    }
};
TrackStore::TrackStore(const QString &directory, bool writer) : d(std::make_unique<Private>()) {
    if (writer) {
        require(QDir().mkpath(directory), "Cannot create recording directory");
        QFile::setPermissions(directory, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
        d->lock = std::make_unique<QLockFile>(directory + "/writer.lock");
        d->lock->setStaleLockTime(0);
        require(d->lock->tryLock(), "Another dashboard recorder owns this directory");
    }
    auto path = QFile::encodeName(directory + "/tracks.sqlite3");
    require(sqlite3_open_v2(path.constData(), &d->db,
                            writer ? SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE : SQLITE_OPEN_READONLY,
                            nullptr) == SQLITE_OK,
            "Cannot open track database");
    sqlite3_busy_timeout(d->db, 1000);
    if (!writer)
        return;
    sql(d->db, "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA wal_autocheckpoint=128; PRAGMA "
               "journal_size_limit=8388608;");
    sql(d->db,
        "CREATE TABLE IF NOT EXISTS tracks(id TEXT PRIMARY KEY,state TEXT NOT NULL,started_ms INTEGER NOT "
        "NULL,ended_ms INTEGER,distance_m REAL NOT NULL DEFAULT 0,elapsed_ms INTEGER NOT NULL DEFAULT 0);"
        "CREATE TABLE IF NOT EXISTS points(seq INTEGER PRIMARY KEY,track_id TEXT NOT NULL REFERENCES "
        "tracks(id),segment INTEGER NOT NULL,timestamp_ms INTEGER NOT NULL,lat REAL NOT NULL,lon REAL NOT "
        "NULL,accuracy REAL,speed REAL,heading REAL,distance_accepted INTEGER NOT NULL);"
        "CREATE INDEX IF NOT EXISTS points_track ON points(track_id,seq);"
        "UPDATE tracks SET state='interrupted' WHERE state IN ('recording','paused');");
    Statement last(d->db, "SELECT id,state,distance_m,elapsed_ms FROM tracks ORDER BY rowid DESC LIMIT 1");
    if (sqlite3_step(last.s) == SQLITE_ROW) {
        id_ = QString::fromUtf8(reinterpret_cast<const char *>(sqlite3_column_text(last.s, 0)));
        state_ = QString::fromUtf8(reinterpret_cast<const char *>(sqlite3_column_text(last.s, 1)));
        distance_ = sqlite3_column_double(last.s, 2);
        elapsed_ = sqlite3_column_int64(last.s, 3);
        Statement count(d->db, "SELECT count(*) FROM points WHERE track_id=?");
        count.text(1, id_);
        require(sqlite3_step(count.s) == SQLITE_ROW, "Cannot read sample count");
        samples_ = sqlite3_column_int64(count.s, 0);
        Statement points(d->db,
                         "SELECT segment,timestamp_ms,lat,lon FROM (SELECT seq,segment,timestamp_ms,lat,lon "
                         "FROM points WHERE track_id=? ORDER BY seq DESC LIMIT 8192) ORDER BY seq");
        points.text(1, id_);
        int previousSegment = -1;
        while (sqlite3_step(points.s) == SQLITE_ROW) {
            Fix f;
            f.timestamp = sqlite3_column_int64(points.s, 1);
            f.latitude = sqlite3_column_double(points.s, 2);
            f.longitude = sqlite3_column_double(points.s, 3);
            const int segment = sqlite3_column_int(points.s, 0);
            trail_.append(f, segment != previousSegment);
            previousSegment = segment;
        }
    }
}
TrackStore::~TrackStore() = default;
void TrackStore::setState(const QString &state) {
    Statement q(d->db, "UPDATE tracks SET state=? WHERE id=?");
    q.text(1, state);
    q.text(2, id_);
    q.done();
    state_ = state;
}
void TrackStore::start(qint64 wallMs) {
    if (state_ == "recording" || state_ == "paused")
        return;
    const auto id = QUuid::createUuid().toString(QUuid::WithoutBraces);
    Statement q(d->db, "INSERT INTO tracks(id,state,started_ms) VALUES(?,'recording',?)");
    q.text(1, id);
    q.integer(2, wallMs);
    q.done();
    id_ = id;
    state_ = "recording";
    elapsed_ = samples_ = 0;
    distance_ = 0;
    segment_ = -1;
    split_ = true;
    anchor_.reset();
    previous_.reset();
    trail_.clear();
}
void TrackStore::pause() {
    if (state_ == "recording") {
        setState("paused");
        gap();
    }
}
void TrackStore::resume() {
    if (state_ == "paused") {
        setState("recording");
        gap();
    }
}
void TrackStore::stop(qint64 wallMs) {
    if (state_ != "recording" && state_ != "paused")
        return;
    Statement q(d->db, "UPDATE tracks SET state='stopped',ended_ms=? WHERE id=?");
    q.integer(1, wallMs);
    q.text(2, id_);
    q.done();
    state_ = "stopped";
    gap();
}
void TrackStore::advance(qint64 elapsedMs) {
    if (state_ != "recording" || elapsedMs <= 0)
        return;
    Statement q(d->db, "UPDATE tracks SET elapsed_ms=? WHERE id=?");
    q.integer(1, elapsed_ + elapsedMs);
    q.text(2, id_);
    q.done();
    elapsed_ += elapsedMs;
}
void TrackStore::record(const Fix &f) {
    if (state_ != "recording")
        return;
    if (!f.valid || !coord(f.latitude, f.longitude)) {
        gap();
        return;
    }
    if (previous_ && f.timestamp <= previous_->timestamp) {
        gap();
        return;
    }
    bool split = split_ || !previous_ || f.timestamp - previous_->timestamp >= StaleMs;
    bool accepted = (!f.accuracy || *f.accuracy <= 100);
    double added = 0;
    if (!split && anchor_ && previous_) {
        const double delta = metres(*previous_, f), seconds = (f.timestamp - previous_->timestamp) / 1000.0;
        if (delta > 55 * seconds + std::min(50.0, f.accuracy.value_or(0) + previous_->accuracy.value_or(0)))
            accepted = false;
        const double fromAnchor = metres(*anchor_, f);
        const double noise = std::max(3.0, .5 * (anchor_->accuracy.value_or(0) + f.accuracy.value_or(0)));
        if (accepted && fromAnchor >= noise)
            added = fromAnchor;
    }
    if (!accepted)
        split = true;
    const int segment = segment_ + (split ? 1 : 0);
    sql(d->db, "BEGIN IMMEDIATE");
    try {
        Statement q(d->db, "INSERT INTO "
                           "points(track_id,segment,timestamp_ms,lat,lon,accuracy,speed,heading,distance_"
                           "accepted) VALUES(?,?,?,?,?,?,?,?,?)");
        q.text(1, id_);
        q.integer(2, segment);
        q.integer(3, f.timestamp);
        q.number(4, f.latitude);
        q.number(5, f.longitude);
        q.optional(6, f.accuracy);
        q.optional(7, f.speed);
        q.optional(8, f.heading);
        q.integer(9, accepted);
        q.done();
        Statement u(d->db, "UPDATE tracks SET distance_m=? WHERE id=?");
        u.number(1, distance_ + added);
        u.text(2, id_);
        u.done();
        sql(d->db, "COMMIT");
    } catch (...) {
        sqlite3_exec(d->db, "ROLLBACK", nullptr, nullptr, nullptr);
        throw;
    }
    segment_ = segment;
    distance_ += added;
    ++samples_;
    trail_.append(f, split);
    if (accepted && (split || added > 0 || !anchor_))
        anchor_ = f;
    previous_ = f;
    split_ = !accepted;
}
void TrackStore::exportGpx(const QString &id, const QString &path) {
    Statement check(d->db, "SELECT id FROM tracks WHERE id=?");
    check.text(1, id);
    require(sqlite3_step(check.s) == SQLITE_ROW, "Track ID not found");
    // SQLite and Qt can use different paths to the same directory (including
    // /var and /private/var on macOS). Check and write the same resolved file.
    const QFileInfo destination(path);
    QString target = destination.canonicalFilePath();
    if (target.isEmpty()) {
        const auto directory = destination.dir().canonicalPath();
        require(!directory.isEmpty() && !destination.fileName().isEmpty() &&
                    !destination.exists() && !destination.isSymbolicLink(),
                "Cannot resolve GPX export destination");
        target = QDir(directory).filePath(destination.fileName());
    }
    const QString database =
        QFileInfo(QString::fromUtf8(sqlite3_db_filename(d->db, "main"))).canonicalFilePath();
    require(!database.isEmpty() && target.compare(database, Qt::CaseInsensitive) != 0 &&
                !target.startsWith(database + "-", Qt::CaseInsensitive) &&
                QFileInfo(target).fileName().compare("writer.lock", Qt::CaseInsensitive) != 0,
            "Unsafe GPX export destination");
    QSaveFile file(target);
    require(file.open(QIODevice::WriteOnly), "Cannot write GPX destination");
    QXmlStreamWriter xml(&file);
    xml.setAutoFormatting(true);
    xml.writeStartDocument();
    xml.writeStartElement("gpx");
    xml.writeDefaultNamespace("http://www.topografix.com/GPX/1/1");
    xml.writeNamespace("https://argos.example/track/1", "argos");
    xml.writeAttribute("version", "1.1");
    xml.writeAttribute("creator", "Argos Pi Dashboard");
    xml.writeStartElement("trk");
    xml.writeTextElement("name", id);
    Statement q(d->db, "SELECT segment,timestamp_ms,lat,lon,accuracy,speed,heading,distance_accepted FROM "
                       "points WHERE track_id=? ORDER BY seq");
    q.text(1, id);
    int segment = -1, result = SQLITE_OK;
    while ((result = sqlite3_step(q.s)) == SQLITE_ROW) {
        const int next = sqlite3_column_int(q.s, 0);
        if (next != segment) {
            if (segment != -1)
                xml.writeEndElement();
            xml.writeStartElement("trkseg");
            segment = next;
        }
        xml.writeStartElement("trkpt");
        xml.writeAttribute("lat", QString::number(sqlite3_column_double(q.s, 2), 'g', 17));
        xml.writeAttribute("lon", QString::number(sqlite3_column_double(q.s, 3), 'g', 17));
        xml.writeTextElement("time", iso(sqlite3_column_int64(q.s, 1)));
        xml.writeStartElement("extensions");
        const char *names[] = {"accuracy_m", "speed_mps", "heading_deg"};
        for (int i = 4; i <= 6; ++i)
            if (sqlite3_column_type(q.s, i) != SQLITE_NULL)
                xml.writeTextElement(QString("argos:") + names[i - 4],
                                     QString::number(sqlite3_column_double(q.s, i), 'g', 17));
        xml.writeTextElement("argos:distance_accepted", sqlite3_column_int(q.s, 7) ? "true" : "false");
        xml.writeEndElement();
        xml.writeEndElement();
    }
    require(result == SQLITE_DONE, "GPX database read failed");
    if (segment != -1)
        xml.writeEndElement();
    xml.writeEndElement();
    xml.writeEndElement();
    xml.writeEndDocument();
    require(!xml.hasError() && file.commit(), "GPX export could not be committed");
}
} // namespace argos
