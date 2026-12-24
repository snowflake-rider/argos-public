#include "tracking/controller.h"
#include "tracking/core.h"
#include <QCoreApplication>
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocalServer>
#include <QProcess>
#include <QSignalSpy>
#include <QTemporaryDir>
#include <QTest>
#include <QTimeZone>
#include <QXmlStreamReader>
#include <cstdlib>
using namespace argos;
namespace {
void write(const QString &path, const QByteArray &data) {
    QFile f(path);
    if (!f.open(QIODevice::WriteOnly))
        qFatal("fixture write");
    f.write(data);
}
QByteArray frame(qint64 timestamp, bool valid = true) {
    return QJsonDocument(QJsonObject{{"timestamp", QDateTime::fromMSecsSinceEpoch(timestamp, QTimeZone::UTC)
                                                       .toString(Qt::ISODateWithMs)},
                                     {"latitude", 37.5665},
                                     {"longitude", 126.978},
                                     {"valid", valid},
                                     {"accuracy_m", 4.0},
                                     {"speed_mps", 3.0}})
               .toJson(QJsonDocument::Compact) +
           '\n';
}
struct GpxCounts {
    int points = 0, segments = 0;
};
GpxCounts counts(const QString &path) {
    QFile f(path);
    f.open(QIODevice::ReadOnly);
    QXmlStreamReader x(&f);
    GpxCounts n;
    while (!x.atEnd()) {
        x.readNext();
        if (x.isStartElement()) {
            n.points += x.name() == u"trkpt";
            n.segments += x.name() == u"trkseg";
        }
    }
    if (x.hasError())
        qFatal("bad exported GPX");
    return n;
}
} // namespace
class TrackingTest : public QObject {
    Q_OBJECT
  private slots:
    void strictTelemetry() {
        auto f = parseFix(frame(1791374400000));
        QVERIFY(f);
        QVERIFY(f->valid);
        QCOMPARE(f->accuracy.value(), 4.0);
        QVERIFY(!parseFix("{}"));
        QVERIFY(!parseFix(QByteArray(4097, 'x')));
        auto bad = frame(1791374400000);
        bad.replace("37.5665", "91");
        QVERIFY(!parseFix(bad));
        bad = frame(1791374400000);
        bad.replace("true", "\"true\"");
        QVERIFY(!parseFix(bad));
        bad = frame(1791374400000);
        bad.replace(".000Z", "");
        QVERIFY(!parseFix(bad));
        QVERIFY(parseFix("{\"timestamp\":\"2026-10-07T12:00:00Z\",\"valid\":false}"));
    }
    void deterministicReplay() {
        for (int i = 0; i < 1000; ++i) {
            const auto a = demoFix(i), b = demoFix(i);
            QCOMPARE(a.timestamp, b.timestamp);
            QCOMPARE(a.latitude, b.latitude);
            QCOMPARE(a.longitude, b.longitude);
        }
        QCOMPARE(demoFix(1, true).latitude, demoFix(999, true).latitude);
        QCOMPARE(demoFix(360).longitude, demoFix(0).longitude);
    }
    void staleInvalidReconnect() {
        GpsState gps;
        auto f = demoFix(0);
        QVERIFY(!gps.fresh(0));
        QVERIFY(gps.accept(f, f.timestamp, 0));
        QVERIFY(gps.fresh(4999));
        QVERIFY(!gps.fresh(5000));
        QCOMPARE(gps.status(5000), "GPS stale");
        f = demoFix(1);
        f.valid = false;
        QVERIFY(!gps.accept(f, f.timestamp, 5001));
        QCOMPARE(gps.status(5001), "No GPS fix");
        QCOMPARE(gps.position()->timestamp, demoFix(0).timestamp);
        gps.disconnected();
        QCOMPARE(gps.status(5001), "GPS disconnected");
        gps.connected();
        QCOMPARE(gps.status(5001), "Waiting for GPS");
        f = demoFix(2);
        QVERIFY(gps.accept(f, f.timestamp, 6000));
        QVERIFY(gps.fresh(6000));
        QVERIFY(!gps.accept(f, f.timestamp, 6001));
        QVERIFY(!gps.fresh(6001));
        f = demoFix(3);
        QVERIFY(!gps.accept(f, f.timestamp + 5000, 6002));
        QVERIFY(!gps.accept(f, f.timestamp - 2001, 6003));
    }
    void freshnessIncludesTheTimeBeforeDelivery() {
        GpsState gps;
        auto f = demoFix(0);
        QVERIFY(gps.accept(f, f.timestamp + 4900, 10));
        QVERIFY(gps.fresh(109));
        QVERIFY(!gps.fresh(110));
        QCOMPARE(gps.status(110), "GPS stale");
        f = demoFix(10);
        QVERIFY(gps.accept(f, f.timestamp - 1000, 200));
        QVERIFY(gps.fresh(5199));
        QVERIFY(!gps.fresh(5200));
    }
    void statesSamplesAndExport() {
        QTemporaryDir dir;
        TrackStore s(dir.path());
        s.start(1);
        QString id = s.id();
        s.record(demoFix(0));
        s.advance(1000);
        s.pause();
        s.record(demoFix(1));
        s.advance(9000);
        QCOMPARE(s.elapsed(), 1000);
        QCOMPARE(s.samples(), 1);
        QCOMPARE(s.state(), "paused");
        s.resume();
        s.record(demoFix(2));
        s.record(demoFix(4));
        s.gap();
        s.record(demoFix(6));
        s.stop(2);
        s.record(demoFix(7));
        QCOMPARE(s.samples(), 4);
        QCOMPARE(s.state(), "stopped");
        QVERIFY(s.distance() > 0);
        QVERIFY(s.distance() < 10);
        s.exportGpx(id, dir.path() + "/ride.gpx");
        auto n = counts(dir.path() + "/ride.gpx");
        QCOMPARE(n.points, 4);
        QCOMPARE(n.segments, 3);
        auto imported = importGpx(dir.path() + "/ride.gpx");
        QCOMPARE(imported.size(), 3);
        s.start(3);
        QVERIFY(s.id() != id);
        QCOMPARE(s.samples(), 0);
        QCOMPARE(s.elapsed(), 0);
        QCOMPARE(s.distance(), 0.0);
    }
    void stationaryNoiseJumpAndGap() {
        QTemporaryDir dir;
        TrackStore s(dir.path());
        s.start(1);
        auto f = demoFix(0, true);
        s.record(f);
        for (int i = 1; i <= 10; ++i) {
            f.timestamp += 1000;
            f.latitude += i % 2 ? .000001 : -.000001;
            s.record(f);
        }
        QCOMPARE(s.distance(), 0.0);
        QCOMPARE(s.samples(), 11);
        f.timestamp += 1000;
        f.latitude += 1;
        s.record(f);
        QCOMPARE(s.distance(), 0.0);
        f.timestamp += 1000;
        f.latitude -= 1;
        s.record(f);
        QCOMPARE(s.distance(), 0.0);
        f.timestamp += 5000;
        f.longitude += .1;
        s.record(f);
        QCOMPARE(s.distance(), 0.0);
        f.timestamp += 1000;
        f.accuracy = 200;
        s.record(f);
        QCOMPARE(s.distance(), 0.0);
        QCOMPARE(s.samples(), 15);
        QVERIFY(s.trail().segments().size() >= 5);
        s.exportGpx(s.id(), dir.path() + "/full.gpx");
        QCOMPARE(counts(dir.path() + "/full.gpx").points, 15);
    }
    void crashRecovery() {
        QTemporaryDir dir;
        QProcess child;
        child.start(QCoreApplication::applicationFilePath(), {"--crash-writer", dir.path()});
        QVERIFY(child.waitForFinished(10000));
        QCOMPARE(child.exitCode(), 17);
        TrackStore recovered(dir.path());
        QCOMPARE(recovered.state(), "interrupted");
        QCOMPARE(recovered.samples(), 50);
        recovered.exportGpx(recovered.id(), dir.path() + "/recovered.gpx");
        QCOMPARE(counts(dir.path() + "/recovered.gpx").points, 50);
        QCOMPARE(recovered.elapsed(), 1000);
        QVERIFY(recovered.distance() > 100);
    }
    void writerLockAndReadOnlyExport() {
        QTemporaryDir dir;
        TrackStore writer(dir.path());
        writer.start(1);
        writer.record(demoFix(0));
        QVERIFY_EXCEPTION_THROWN(TrackStore second(dir.path()), std::runtime_error);
        TrackStore reader(dir.path(), false);
        reader.exportGpx(writer.id(), dir.path() + "/read.gpx");
        QCOMPARE(counts(dir.path() + "/read.gpx").points, 1);
        QCOMPARE(writer.state(), "recording");
        QVERIFY_EXCEPTION_THROWN(reader.exportGpx(writer.id(), dir.path() + "/tracks.sqlite3"),
                                 std::runtime_error);
        QVERIFY_EXCEPTION_THROWN(reader.exportGpx("missing", dir.path() + "/missing.gpx"),
                                 std::runtime_error);
    }
    void exportProtectsRecordingFilesThroughAliases() {
        QTemporaryDir dir;
        const auto records = dir.filePath("recordings");
        const auto alias = dir.filePath("alias");
        QString id;
        {
            TrackStore writer(records);
            writer.start(1);
            writer.record(demoFix(0));
            id = writer.id();
            QVERIFY(QFile::link(records, alias));
            TrackStore reader(alias, false);
            for (const auto &name : {"tracks.sqlite3", "tracks.sqlite3-wal", "tracks.sqlite3-shm",
                                     "tracks.sqlite3-journal", "writer.lock"}) {
                const auto indirect = alias + "/" + name;
                const auto link = dir.filePath(QString(name) + ".gpx");
                QVERIFY(QFile::link(indirect, link));
                QVERIFY_EXCEPTION_THROWN(reader.exportGpx(id, indirect), std::runtime_error);
                QVERIFY_EXCEPTION_THROWN(reader.exportGpx(id, link), std::runtime_error);
            }
            QVERIFY(QDir().mkdir(records + "/subdir"));
            QVERIFY_EXCEPTION_THROWN(reader.exportGpx(id, records + "/subdir/../tracks.sqlite3"),
                                     std::runtime_error);
            writer.record(demoFix(1));
            writer.stop(2);
        }
        TrackStore reopened(records, false);
        const auto output = alias + "/ride.gpx";
        reopened.exportGpx(id, output);
        QCOMPARE(counts(output).points, 2);
        QVERIFY(QFile::link(output, dir.filePath("current.gpx")));
        reopened.exportGpx(id, dir.filePath("current.gpx"));
        QCOMPARE(counts(output).points, 2);
    }
    void boundedLongDisplay() {
        DisplayTrail trail;
        for (int i = 0; i < 1000000; ++i) {
            trail.append(demoFix(i), i % 10000 == 0);
            if (i % 1000 == 0)
                QVERIFY(trail.size() <= MaxDisplayPoints);
        }
        QVERIFY(trail.size() <= MaxDisplayPoints);
        QVERIFY(trail.segments().size() <= MaxDisplaySegments);
        QCOMPARE(trail.segments().last().last(),
                 QPointF(demoFix(999999).longitude, demoFix(999999).latitude));
        for (int i = 0; i < 200; ++i)
            trail.append(demoFix(i), true);
        QCOMPARE(trail.segments().size(), 64);
    }
    void gpxValidationAndSegments() {
        QTemporaryDir dir;
        const auto path = dir.path() + "/route.gpx";
        write(path, "<gpx><rte><rtept lat='1' lon='2'/><rtept lat='1.1' lon='2.1'/></rte><trk><trkseg><trkpt "
                    "lat='3' lon='4'/></trkseg><trkseg><trkpt lat='5' lon='6'/></trkseg></trk></gpx>");
        auto segments = importGpx(path);
        QCOMPARE(segments.size(), 3);
        QCOMPARE(segments[0].size(), 2);
        QCOMPARE(segments[2][0], QPointF(6, 5));
        for (const auto &bad : {"<gpx>", "<html/>", "<gpx><trkpt lat='1' lon='2'/></gpx>",
                                "<gpx><rte><rtept lat='91' lon='0'/></rte></gpx>",
                                "<!DOCTYPE gpx [<!ENTITY x 'test'>]><gpx>&x;</gpx>"}) {
            write(path, bad);
            QVERIFY_EXCEPTION_THROWN(importGpx(path), std::runtime_error);
        }
        QByteArray many = "<gpx><trk>";
        for (int i = 0; i < 65; ++i)
            many += "<trkseg><trkpt lat='1' lon='2'/></trkseg>";
        many += "</trk></gpx>";
        write(path, many);
        QVERIFY_EXCEPTION_THROWN(importGpx(path), std::runtime_error);
        many = "<gpx><rte>";
        for (int i = 0; i < 100001; ++i)
            many += "<rtept lat='1' lon='2'/>";
        many += "</rte></gpx>";
        write(path, many);
        QVERIFY_EXCEPTION_THROWN(importGpx(path), std::runtime_error);
        write(path, QByteArray(10 * 1024 * 1024 + 1, ' '));
        QVERIFY_EXCEPTION_THROWN(importGpx(path), std::runtime_error);
    }
    void onlineMapWithSimulatedGpsAndOfflineIsolation() {
        QTemporaryDir dir;
        Options options;
        options.demo = true;
        options.record = true;
        options.directory = dir.path() + "/offline";
        // An inherited provider must not make a plain --demo access the network.
        options.configPath = dir.path() + "/absent.local.json";
        {
            TrackingController controller(options);
            QTRY_VERIFY(controller.mapConfig().contains("style_json"));
            QVERIFY(controller.mapConfig().value("demo").toBool());
            QVERIFY(!controller.mapConfig().contains("style_url"));
            controller.shutdown();
        }
        options.mapMode = "online";
        options.directory = dir.path() + "/online";
        {
            TrackingController controller(options);
            QTRY_COMPARE(controller.mapConfig().value("style_url").toString(),
                         QString("https://tiles.openfreemap.org/styles/liberty"));
            QVERIFY(!controller.mapConfig().value("demo").toBool());
            QTRY_VERIFY(controller.telemetry().value("samples").toInt() > 0);
            QVERIFY(controller.telemetry().value("demo").toBool());
            QVERIFY(controller.telemetry().value("fresh").toBool());
            controller.shutdown();
        }
        options.demo = false;
        options.mapMode.clear();
        options.configPath.clear();
        options.directory = dir.path() + "/default";
        TrackingController controller(options);
        QTRY_COMPARE(controller.mapConfig().value("provider").toString(), QString("openfreemap"));
        QVERIFY(!controller.telemetry().value("demo").toBool());
        controller.shutdown();
    }
    void malformedReplayDoesNotPlayPrefix() {
        QTemporaryDir dir;
        const auto path = dir.path() + "/bad.ndjson";
        write(path, frame(1791374400000) + "not-json\n");
        Options options;
        options.demo = true;
        options.record = true;
        options.replayPath = path;
        options.directory = dir.path() + "/tracks";
        TrackingController controller(options);
        QTRY_VERIFY(!controller.telemetry().value("error").toString().isEmpty());
        QCOMPARE(controller.telemetry().value("samples").toInt(), 0);
        QVERIFY(!controller.telemetry().value("fresh").toBool());
        QCOMPARE(controller.telemetry().value("state").toString(), "idle");
        controller.shutdown();
        TrackStore recovered(options.directory);
        QVERIFY(recovered.id().isEmpty());
    }
    void socketReconnectAndRecording() {
        QTemporaryDir dir;
        QLocalServer server;
        const auto socketPath = dir.path() + "/gps.sock";
        QVERIFY(server.listen(socketPath));
        Options opts;
        opts.directory = dir.path() + "/tracks";
        opts.socketPath = socketPath;
        opts.record = true;
        TrackingController controller(opts);
        QTRY_VERIFY_WITH_TIMEOUT(server.hasPendingConnections(), 4000);
        auto *peer = server.nextPendingConnection();
        QVERIFY(peer);
        qint64 stamp = QDateTime::currentMSecsSinceEpoch();
        peer->write(frame(stamp));
        peer->flush();
        QTRY_COMPARE_WITH_TIMEOUT(controller.telemetry().value("samples").toInt(), 1, 3000);
        peer->disconnectFromServer();
        peer->deleteLater();
        QTRY_COMPARE_WITH_TIMEOUT(controller.telemetry().value("status").toString(), "GPS disconnected",
                                  1500);
        QTRY_VERIFY_WITH_TIMEOUT(server.hasPendingConnections(), 4000);
        peer = server.nextPendingConnection();
        stamp = QDateTime::currentMSecsSinceEpoch();
        peer->write(frame(stamp));
        peer->flush();
        QTRY_COMPARE_WITH_TIMEOUT(controller.telemetry().value("samples").toInt(), 2, 3000);
        peer->write("invalid\n");
        peer->flush();
        QTRY_VERIFY(!controller.telemetry().value("fresh").toBool());
        QCOMPARE(peer->bytesAvailable(), 0); // Subscriber sends no commands/acks.
        controller.shutdown();
        TrackStore recovered(opts.directory);
        QCOMPARE(recovered.samples(), 2);
        QCOMPARE(recovered.trail().segments().size(), 2);
        peer->deleteLater();
    }
};
int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    if (app.arguments().contains("--crash-writer")) {
        TrackStore store(app.arguments().last());
        store.start(1);
        for (int i = 0; i < 50; ++i)
            store.record(demoFix(i));
        store.advance(1000);
        std::_Exit(17);
    }
    TrackingTest test;
    return QTest::qExec(&test, argc, argv);
}
#include "tracking.moc"
