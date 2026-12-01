#include "tracking/core.h"
#include <QCommandLineParser>
#include <QCoreApplication>
#include <QStandardPaths>
#include <QTextStream>
#include <exception>
int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    app.setApplicationName("argos-dashboard");
    QCommandLineParser parser;
    parser.addHelpOption();
    parser.addOption(
        {"recordings-dir", "Dashboard recording directory", "path",
         QStandardPaths::writableLocation(QStandardPaths::AppLocalDataLocation) + "/recordings"});
    parser.addOption({"export", "Track UUID to export", "uuid"});
    parser.addOption({"output", "GPX destination", "path"});
    parser.process(app);
    if (!parser.isSet("export") || !parser.isSet("output"))
        parser.showHelp(2);
    try {
        argos::TrackStore store(parser.value("recordings-dir"), false);
        store.exportGpx(parser.value("export"), parser.value("output"));
    } catch (const std::exception &e) {
        QTextStream(stderr) << e.what() << '\n';
        return 1;
    }
    QTextStream(stdout) << "GPX export saved\n";
    return 0;
}
