import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import org.freedesktop.gstreamer.Qt6GLVideoItem 1.0
import Argos 1.0

ApplicationWindow {
    id: root
    width: 800; height: 480; minimumWidth: 640; minimumHeight: 400
    visible: true; title: "Argos · Ride map"; color: "#101d29"
    font.family: "DejaVu Sans"
    property var data: tracking.telemetry
    property bool recording: data.state === "recording"
    property bool paused: data.state === "paused"
    function duration(ms) {
        let s = Math.floor((ms || 0) / 1000)
        return Math.floor(s / 3600).toString().padStart(2,"0") + ":" + Math.floor(s / 60 % 60).toString().padStart(2,"0") + ":" + (s % 60).toString().padStart(2,"0")
    }
    component TouchButton: Button {
        implicitHeight: 48
        font.pixelSize: 15; font.bold: true
        background: Rectangle { radius: 7; color: !parent.enabled ? "#40515b" : parent.down ? "#81b898" : "#ade3bd" }
        contentItem: Text { text: parent.text; color: parent.enabled ? "#112d24" : "#c2ced3"; font: parent.font; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
    header: Rectangle {
        height: 52; color: "#101d29"
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: 16; anchors.rightMargin: 16; spacing: 16
            Text { text: "ARGOS"; color: "#f1f5f5"; font.pixelSize: 23; font.bold: true; font.letterSpacing: 3 }
            Text { text: video.requested ? "CAMERA" : "RIDE MAP"; color: "#a6bcc7"; font.pixelSize: 11; font.letterSpacing: 1 }
            Item { Layout.fillWidth: true }
            Text { text: (root.data.demo ? "REPLAY  ·  " : "") + (root.data.status || "Waiting for GPS"); color: root.data.fresh ? "#ade3bd" : "#f2c482"; font.pixelSize: 12 }
        }
    }
    Item {
        anchors.fill: parent; visible: !video.requested
        RowLayout {
            anchors.fill: parent; anchors.margins: 12; spacing: 12
            ColumnLayout {
                Layout.preferredWidth: 164; Layout.maximumWidth: 164; Layout.fillHeight: true; spacing: 5
                Text { text: "SPEED"; color: "#a6bcc7"; font.pixelSize: 10; font.letterSpacing: 1 }
                RowLayout {
                    Text { text: root.data.speed_mps === undefined ? "—" : (root.data.speed_mps * 3.6).toFixed(1); color: "#f1f5f5"; font.pixelSize: 40; font.bold: true }
                    Text { text: "km/h"; color: "#a6bcc7"; font.pixelSize: 12 }
                }
                Text { text: (root.data.distance_m / 1000).toFixed(2) + " km"; color: "#edf2f0"; font.pixelSize: 23; font.bold: true }
                Text { text: root.duration(root.data.elapsed_ms); color: "#c4d4dd"; font.pixelSize: 19 }
                Text { text: "ACCURACY  " + (root.data.accuracy_m === undefined ? "—" : "±" + root.data.accuracy_m.toFixed(0) + " m") + (root.data.fresh ? "" : " · last"); color: "#a6bcc7"; font.pixelSize: 10 }
                Text { text: root.data.latitude === undefined ? "No position yet" : root.data.latitude.toFixed(5) + ", " + root.data.longitude.toFixed(5); color: "#a6bcc7"; font.pixelSize: 10 }
                Item { Layout.fillHeight: true }
                Text { text: root.recording ? "● RECORDING" : root.paused ? "Ⅱ PAUSED" : (root.data.state || "idle").toUpperCase(); color: root.recording ? "#ade3bd" : "#f2c482"; font.pixelSize: 11; font.bold: true }
                TouchButton { objectName: "recordButton"; Layout.fillWidth: true; text: root.recording ? "Pause" : root.paused ? "Resume" : "Start ride"; enabled: root.data.state !== "error"; onClicked: tracking.command(root.recording ? "pause" : root.paused ? "resume" : "start") }
                RowLayout {
                    Layout.fillWidth: true; spacing: 6
                    TouchButton { objectName: "stopButton"; Layout.fillWidth: true; text: "Stop"; enabled: root.recording || root.paused; onClicked: tracking.command("stop") }
                    TouchButton { Layout.fillWidth: true; text: "GPX"; onClicked: files.open() }
                }
                TouchButton { objectName: "cameraButton"; Layout.fillWidth: true; text: "Camera  →"; onClicked: video.open() }
            }
            Rectangle {
                Layout.fillWidth: true; Layout.fillHeight: true; color: "#e8ece2"; clip: true
                NativeMap {
                    id: map; objectName: "nativeMap"; anchors.fill: parent
                    config: tracking.mapConfig; position: tracking.telemetry; trail: tracking.trail; route: tracking.route
                    MouseArea {
                        anchors.fill: parent; property point lastPoint
                        onPressed: mouse => lastPoint = Qt.point(mouse.x, mouse.y)
                        onPositionChanged: mouse => {
                            if (pressed) { map.pan(mouse.x-lastPoint.x,mouse.y-lastPoint.y); lastPoint=Qt.point(mouse.x,mouse.y) }
                        }
                        onWheel: wheel => { map.zoomBy(Math.pow(2,wheel.angleDelta.y/480),wheel.x,wheel.y); wheel.accepted=true }
                    }
                    PinchHandler {
                        target: null; rotationAxis.enabled: false
                        onScaleChanged: delta => map.zoomBy(delta,centroid.position.x,centroid.position.y)
                        onTranslationChanged: delta => { if (active) map.pan(delta.x,delta.y) }
                    }
                }
                Rectangle {
                    anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right; anchors.margins: 8
                    height: statusText.implicitHeight + 14; radius: 5; color: "#eef5f7f1"
                    Text { id: statusText; anchors.fill: parent; anchors.margins: 7; text: map.status; color: "#2b4a41"; font.pixelSize: 11; wrapMode: Text.Wrap }
                }
                Column {
                    anchors.right: parent.right; anchors.top: parent.top; anchors.topMargin: 55; anchors.rightMargin: 10; spacing: 6
                    TouchButton { width: 48; text: "+"; onClicked: map.zoomBy(2,map.width/2,map.height/2) }
                    TouchButton { width: 48; text: "−"; onClicked: map.zoomBy(0.5,map.width/2,map.height/2) }
                    TouchButton { width: 66; text: "Retry"; visible: map.status.indexOf("unavailable") >= 0; onClicked: map.retry() }
                }
                TouchButton { objectName: "recenterButton"; anchors.right: parent.right; anchors.bottom: credits.top; anchors.bottomMargin: 10; anchors.rightMargin: 10; width: 154; text: map.following ? "N ↑  Following" : "◎  Recenter"; onClicked: map.recenter() }
                Rectangle {
                    id: credits; anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                    height: attribution.implicitHeight + 10; color: "#eef5f7f1"
                    Text {
                        id: attribution; anchors.left: parent.left; anchors.right: parent.right; anchors.margins: 5; anchors.verticalCenter: parent.verticalCenter
                        text: map.attributionHtml; textFormat: Text.StyledText; wrapMode: Text.Wrap; font.pixelSize: 10; color: "#2b4a41"; linkColor: "#205c73"
                        onLinkActivated: link => Qt.openUrlExternally(link)
                    }
                }
            }
        }
    }
    Item {
        anchors.fill: parent; anchors.margins: 12; visible: video.requested
        GstGLQt6VideoItem { id: videoItem; objectName: "videoItem"; anchors.fill: parent; anchors.bottomMargin: 65 }
        Text { anchors.centerIn: videoItem; visible: !video.active; text: video.status; color: "#d0dce1"; font.pixelSize: 18 }
        RowLayout {
            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 52; spacing: 12
            TouchButton { objectName: "backButton"; text: "←  Back"; Layout.preferredWidth: 130; onClicked: video.close() }
            Text { text: video.status; color: "#a6bcc7"; font.pixelSize: 11; Layout.fillWidth: true; wrapMode: Text.Wrap }
            Text { text: (root.recording ? "● REC  " : root.paused ? "Ⅱ PAUSED  " : "") + root.duration(root.data.elapsed_ms); color: "#ade3bd"; font.pixelSize: 15 }
        }
    }
    footer: Rectangle {
        height: 25; color: "#0a151f"
        Text { anchors.fill: parent; anchors.leftMargin: 16; verticalAlignment: Text.AlignVCenter; text: root.data.error || tracking.message || "Green · recorded trail    Blue dashed · planned route    GPS and recording continue in Camera"; color: root.data.error ? "#f2c482" : "#8ba5b3"; font.pixelSize: 10; elide: Text.ElideRight }
    }
    Dialog {
        id: files; anchors.centerIn: parent; width: Math.min(root.width-40,520); modal: true; title: "Planned routes & GPX export"
        standardButtons: Dialog.Close
        ColumnLayout {
            anchors.fill: parent; spacing: 12
            Label { text: "Import a local GPX route or track" }
            TextField { id: routePath; Layout.fillWidth: true; placeholderText: "/home/pi/routes/ride.gpx"; selectByMouse: true }
            TouchButton { text: "Import planned route"; Layout.fillWidth: true; enabled: !tracking.busy && routePath.text.length>0; onClicked: tracking.importRoute(routePath.text) }
            Label { text: "Export current / most recent ride" }
            TextField { id: exportPath; Layout.fillWidth: true; placeholderText: "/home/pi/ride.gpx"; selectByMouse: true }
            TouchButton { text: "Export GPX"; Layout.fillWidth: true; enabled: !tracking.busy && exportPath.text.length>0 && !!root.data.track_id; onClicked: tracking.exportTrack(exportPath.text) }
            Label { text: tracking.busy ? "Working…" : tracking.message; Layout.fillWidth: true; wrapMode: Text.Wrap }
        }
    }
}
