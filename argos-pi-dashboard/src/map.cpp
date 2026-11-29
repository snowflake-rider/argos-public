#include "map.h"
#include <QJsonDocument>
#include <QMapLibre/Map>
#include <QMapLibre/Settings>
#include <QOpenGLFramebufferObject>
#include <QQuickOpenGLUtils>
#include <QQuickWindow>
#include <QTextDocument>
#include <QUrl>
#include <algorithm>
#include <cmath>

namespace {
class MapRenderer final : public QQuickFramebufferObject::Renderer {
  public:
    explicit MapRenderer(std::shared_ptr<QMapLibre::Map> map) : map_(std::move(map)) {}
    ~MapRenderer() override { map_->destroyRenderer(); }
    void render() override {
        QQuickOpenGLUtils::resetOpenGLState();
        map_->setOpenGLFramebufferObject(framebufferObject()->handle(), framebufferObject()->size());
        map_->render();
        QQuickOpenGLUtils::resetOpenGLState();
        // No update(): MapLibre requests frames only when its scene changes.
    }
    QOpenGLFramebufferObject *createFramebufferObject(const QSize &size) override {
        QOpenGLFramebufferObjectFormat format;
        format.setAttachment(QOpenGLFramebufferObject::CombinedDepthStencil);
        return new QOpenGLFramebufferObject(size, format);
    }

  private:
    std::shared_ptr<QMapLibre::Map> map_;
};
QByteArray json(const QVariantMap &value) {
    return QJsonDocument::fromVariant(value).toJson(QJsonDocument::Compact);
}
QVariantMap emptyData() { return {{"type", "FeatureCollection"}, {"features", QVariantList{}}}; }
} // namespace
NativeMap::NativeMap() {
    setMirrorVertically(true);
    QMapLibre::Settings settings;
    settings.setContextMode(QMapLibre::Settings::SharedGLContext);
    settings.setCacheDatabasePath(":memory:");
    settings.setCacheDatabaseMaximumSize(32 * 1024 * 1024);
    settings.setLocalFontFamily("DejaVu Sans");
    settings.setClientName("Argos Pi Dashboard");
    settings.setClientVersion("0.2.0");
    map_ = std::shared_ptr<QMapLibre::Map>(new QMapLibre::Map(nullptr, settings, QSize(800, 480), 1),
                                           [](QMapLibre::Map *map) { map->deleteLater(); });
    map_->setCoordinateZoom({37.5665, 126.978}, 15);
    map_->setTransitionOptions(0);
    connect(map_.get(), &QMapLibre::Map::needsRendering, this, [this] {
        if (isVisible())
            update();
    });
    connect(this, &QQuickItem::visibleChanged, this, [this] {
        if (isVisible()) {
            // Keep only the latest snapshots while Camera is open. Recording
            // continues independently; avoid map tile/geometry work under video.
            overlays();
            positionSource();
            follow();
            update();
        }
    });
    connect(map_.get(), &QMapLibre::Map::mapLoadingFailed, this, [this] {
        watchdog_.stop();
        notifyStatus("Map data unavailable · recording is independent");
    });
    connect(map_.get(), &QMapLibre::Map::mapChanged, this, [this](QMapLibre::Map::MapChange change) {
        if (change == QMapLibre::Map::MapChangeDidFinishLoadingStyle) {
            loaded_ = true;
            // Loading a style resets its transition defaults. Disable fades after
            // each load as well as at construction, including provider styles.
            map_->setTransitionOptions(0);
            if (isVisible()) {
                overlays();
                positionSource();
            }
        }
        if (change == QMapLibre::Map::MapChangeDidFinishRenderingMapFullyRendered ||
            change == QMapLibre::Map::MapChangeDidFinishLoadingMap) {
            watchdog_.stop();
            notifyStatus(config_.value("demo").toBool() ? "Offline demo · fictional streets"
                                                        : config_.value("label", "Map ready").toString());
        }
    });
    connect(map_.get(), &QMapLibre::Map::copyrightsChanged, this, [this](const QString &html) {
        QTextDocument document;
        document.setHtml(html);
        const QString provider = document.toPlainText();
        attribution_ = config_.value("attribution").toString();
        // The built-in provider's credits are already complete. Avoid repeating
        // the same credits when TileJSON returns different punctuation/markup.
        if (config_.value("provider").toString() != "openfreemap" && !provider.isEmpty() &&
            !attribution_.contains(provider))
            attribution_ += " · " + provider;
        emit statusChanged();
    });
    watchdog_.setSingleShot(true);
    watchdog_.setInterval(15000);
    connect(&watchdog_, &QTimer::timeout, this,
            [this] { notifyStatus("Map data unavailable · Retry when connected"); });
}
QQuickFramebufferObject::Renderer *NativeMap::createRenderer() const { return new MapRenderer(map_); }
QString NativeMap::attributionHtml() const {
    // Escape provider text; only these known HTTPS links become interactive.
    auto text = attribution_.toHtmlEscaped();
    text.replace("OpenFreeMap", "<a href=\"https://openfreemap.org/\">OpenFreeMap</a>");
    text.replace("OpenMapTiles", "<a href=\"https://www.openmaptiles.org/\">OpenMapTiles</a>");
    text.replace("OpenStreetMap", "<a href=\"https://www.openstreetmap.org/copyright\">OpenStreetMap</a>");
    return text;
}
void NativeMap::geometryChange(const QRectF &next, const QRectF &previous) {
    QQuickFramebufferObject::geometryChange(next, previous);
    if (map_)
        map_->resize(next.size().toSize().expandedTo(QSize(64, 64)));
}
void NativeMap::notifyStatus(const QString &status) {
    if (status_ != status) {
        status_ = status;
        emit statusChanged();
    }
}
void NativeMap::setConfig(const QVariantMap &config) {
    if (config_ == config)
        return;
    config_ = config;
    emit configChanged();
    retry();
}
void NativeMap::retry() {
    if (config_.isEmpty())
        return;
    attribution_ = config_.value("attribution").toString();
    emit statusChanged();
    if (config_.contains("error")) {
        notifyStatus(config_.value("error").toString());
        return;
    }
    loaded_ = false;
    watchdog_.start();
    notifyStatus("Loading map…");
    if (config_.contains("style_json"))
        map_->setStyleJson(config_.value("style_json").toString());
    else
        map_->setStyleUrl(config_.value("style_url").toString());
}
void NativeMap::overlays() {
    if (!loaded_)
        return;
    auto source = [this](const QString &id, const QVariantMap &data) {
        const QVariantMap params{{"type", "geojson"}, {"data", json(data.isEmpty() ? emptyData() : data)}};
        if (map_->sourceExists(id))
            map_->updateSource(id, params);
        else
            map_->addSource(id, params);
    };
    source("argos-trail", trail_);
    source("argos-route", route_);
    source("argos-position", emptyData());
    if (!map_->layerExists("argos-route")) {
        map_->addLayer("argos-route", {{"type", "line"},
                                       {"source", "argos-route"},
                                       {"paint", QVariantMap{{"line-color", "#2964cc"},
                                                             {"line-width", 5},
                                                             {"line-dasharray", QVariantList{2, 2}}}}});
        map_->addLayer("argos-trail", {{"type", "line"},
                                       {"source", "argos-trail"},
                                       {"paint", QVariantMap{{"line-color", "#168566"}, {"line-width", 5}}}});
        map_->addLayer("argos-position", {{"type", "circle"},
                                          {"source", "argos-position"},
                                          {"paint", QVariantMap{{"circle-radius", 8},
                                                                {"circle-color", "#146b50"},
                                                                {"circle-stroke-width", 3},
                                                                {"circle-stroke-color", "#ffffff"}}}});
    }
}
void NativeMap::positionSource() {
    if (!loaded_)
        return;
    QVariantMap data = emptyData();
    if (position_.contains("latitude"))
        data = {{"type", "Feature"},
                {"properties", QVariantMap{}},
                {"geometry",
                 QVariantMap{{"type", "Point"},
                             {"coordinates", QVariantList{position_["longitude"], position_["latitude"]}}}}};
    map_->updateSource("argos-position", {{"type", "geojson"}, {"data", json(data)}});
    map_->setPaintProperty("argos-position", "circle-color",
                           position_.value("fresh").toBool() ? "#146b50" : "#7b8288");
}
void NativeMap::follow() {
    if (following_ && position_.value("fresh").toBool() && position_.contains("latitude"))
        map_->setCoordinate(
            {std::clamp(position_["latitude"].toDouble(), -85.0, 85.0), position_["longitude"].toDouble()});
}
void NativeMap::setPosition(const QVariantMap &position) {
    // Recording time/status may change at 2 Hz; stationary coordinates do not redraw.
    QVariantMap next;
    for (const char *key : {"latitude", "longitude", "fresh"})
        if (position.contains(key))
            next[key] = position[key];
    if (position_ == next)
        return;
    position_ = next;
    emit positionChanged();
    if (isVisible()) {
        positionSource();
        follow();
    }
}
void NativeMap::setTrail(const QVariantMap &trail) {
    if (trail_ == trail)
        return;
    trail_ = trail;
    emit trailChanged();
    if (loaded_ && isVisible())
        map_->updateSource("argos-trail",
                           {{"type", "geojson"}, {"data", json(trail_.isEmpty() ? emptyData() : trail_)}});
}
void NativeMap::setRoute(const QVariantMap &route) {
    if (route_ == route)
        return;
    route_ = route;
    emit routeChanged();
    if (loaded_ && isVisible())
        map_->updateSource("argos-route",
                           {{"type", "geojson"}, {"data", json(route_.isEmpty() ? emptyData() : route_)}});
}
void NativeMap::pan(double x, double y) {
    if (!std::isfinite(x) || !std::isfinite(y))
        return;
    if (following_) {
        following_ = false;
        emit followingChanged();
    }
    map_->moveBy({x, y});
}
void NativeMap::zoomBy(double factor, double x, double y) {
    if (!std::isfinite(factor) || factor <= 0)
        return;
    const double target = std::clamp(map_->zoom() + std::log2(factor), 2.0, 19.0);
    map_->scaleBy(std::pow(2.0, target - map_->zoom()), {x, y});
}
void NativeMap::recenter() {
    following_ = true;
    emit followingChanged();
    follow();
}

double NativeMap::centerLatitude() const { return map_->latitude(); }
double NativeMap::centerLongitude() const { return map_->longitude(); }
double NativeMap::zoom() const { return map_->zoom(); }
