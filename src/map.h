#pragma once
#include <QQuickFramebufferObject>
#include <QTimer>
#include <QVariantMap>
#include <memory>
namespace QMapLibre {
class Map;
}
class NativeMap : public QQuickFramebufferObject {
    Q_OBJECT
    Q_PROPERTY(QVariantMap config READ config WRITE setConfig NOTIFY configChanged)
    Q_PROPERTY(QVariantMap position READ position WRITE setPosition NOTIFY positionChanged)
    Q_PROPERTY(QVariantMap trail READ trail WRITE setTrail NOTIFY trailChanged)
    Q_PROPERTY(QVariantMap route READ route WRITE setRoute NOTIFY routeChanged)
    Q_PROPERTY(bool following READ following NOTIFY followingChanged)
    Q_PROPERTY(QString status READ status NOTIFY statusChanged)
    Q_PROPERTY(QString attribution READ attribution NOTIFY statusChanged)
    Q_PROPERTY(QString attributionHtml READ attributionHtml NOTIFY statusChanged)
  public:
    NativeMap();
    Renderer *createRenderer() const override;
    QVariantMap config() const { return config_; }
    QVariantMap position() const { return position_; }
    QVariantMap trail() const { return trail_; }
    QVariantMap route() const { return route_; }
    bool following() const { return following_; }
    QString status() const { return status_; }
    QString attribution() const { return attribution_; }
    QString attributionHtml() const;
    double centerLatitude() const;
    double centerLongitude() const;
    double zoom() const;
    void setConfig(const QVariantMap &config);
    void setPosition(const QVariantMap &position);
    void setTrail(const QVariantMap &trail);
    void setRoute(const QVariantMap &route);
    Q_INVOKABLE void pan(double x, double y);
    Q_INVOKABLE void zoomBy(double factor, double x, double y);
    Q_INVOKABLE void recenter();
    Q_INVOKABLE void retry();
  signals:
    void configChanged();
    void positionChanged();
    void trailChanged();
    void routeChanged();
    void followingChanged();
    void statusChanged();

  protected:
    void geometryChange(const QRectF &next, const QRectF &previous) override;

  private:
    mutable std::shared_ptr<QMapLibre::Map> map_;
    QVariantMap config_, position_, trail_, route_;
    QString status_ = "Loading map…", attribution_;
    QTimer watchdog_;
    bool following_ = true, loaded_ = false;
    void overlays();
    void positionSource();
    void notifyStatus(const QString &status);
    void follow();
};
