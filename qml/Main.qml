import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import org.freedesktop.gstreamer.Qt6GLVideoItem 1.0

ApplicationWindow {
    id: root
    width: 800; height: 480; minimumWidth: 640; minimumHeight: 400
    visible: true
    title: "Argos · Edge dashboard prototype"
    color: "#101d29"
    font.family: "DejaVu Sans"
    property real elapsed: 0
    property real speed: 18.4
    property real latitude: 37.5665
    property real longitude: 126.9780
    property real phase: 0
    Timer {
        interval: 200; running: true; repeat: true
        onTriggered: {
            root.elapsed += 0.2
            root.speed = 18.4 + 3.2 * Math.sin(root.elapsed / 8)
            root.latitude = 37.5665 + 0.002 * Math.sin(root.elapsed / 24)
            root.longitude = 126.9780 + 0.003 * Math.cos(root.elapsed / 24)
        }
    }
    header: Rectangle {
        height: 64; color: "#101d29"
        RowLayout {
            anchors.fill: parent; anchors.leftMargin: 22; anchors.rightMargin: 20
            Text { text: "ARGOS"; color: "#f1f5f5"; font.pixelSize: 24; font.bold: true; font.letterSpacing: 3 }
            Rectangle { width: 1; height: 24; color: "#40515d" }
            Text { text: video.requested ? "CAMERA PREVIEW" : "EDGE DASHBOARD"; color: "#a6bcc7"; font.pixelSize: 12; font.letterSpacing: 1 }
            Item { Layout.fillWidth: true }
            Rectangle {
                width: 157; height: 30; radius: 15; color: "#304b45"
                Text { anchors.centerIn: parent; text: "●  DEMO TELEMETRY"; color: "#a1e4c0"; font.pixelSize: 10; font.bold: true }
            }
        }
    }
    Item {
        anchors.fill: parent; anchors.margins: 16
        visible: !video.requested
        RowLayout {
            anchors.fill: parent; spacing: 16
            ColumnLayout {
                Layout.minimumWidth: 190; Layout.maximumWidth: 190; Layout.preferredWidth: 190; Layout.fillWidth: false; Layout.fillHeight: true; spacing: 10
                Text { text: "GROUND SPEED"; color: "#a6bcc7"; font.pixelSize: 11; font.letterSpacing: 1 }
                RowLayout {
                    Text { text: root.speed.toFixed(1); color: "#f0f8f5"; font.pixelSize: 54; font.bold: true }
                    Text { text: "km/h"; color: "#80b9a0"; font.pixelSize: 13; Layout.alignment: Qt.AlignBottom; Layout.bottomMargin: 12 }
                }
                Rectangle { Layout.fillWidth: true; height: 1; color: "#34434c" }
                Text { text: "REPLAY POSITION"; color: "#a6bcc7"; font.pixelSize: 11; Layout.topMargin: 10 }
                Text { text: root.latitude.toFixed(5) + "° N\n" + root.longitude.toFixed(5) + "° E"; color: "#edf2f0"; font.pixelSize: 16; lineHeight: 1.4 }
                Text { text: "Sensors and relay\nrun independently"; color: "#8ba5b3"; font.pixelSize: 12; lineHeight: 1.3 }
                Item { Layout.fillHeight: true }
                Button {
                    text: "Camera  →"; Layout.fillWidth: true; Layout.preferredHeight: 52
                    onClicked: video.open()
                    background: Rectangle { color: parent.down ? "#81b898" : "#ade3bd"; radius: 8 }
                    contentItem: Text { text: parent.text; color: "#112d24"; font.pixelSize: 17; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                }
            }
            Rectangle {
                Layout.minimumWidth: 300; Layout.preferredWidth: 550; Layout.fillWidth: true; Layout.fillHeight: true; color: "#e6e9df"; radius: 12; clip: true
                Canvas {
                    id: map
                    anchors.fill: parent
                    property var trail: []
                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.fillStyle = "#e6e9df"; ctx.fillRect(0, 0, width, height)
                        var cx = width / 2, cy = height / 2
                        var px = Math.cos(root.phase) * width * 0.26
                        var py = Math.sin(root.phase) * height * 0.23
                        // Synthetic local map: fixed geometry, no provider/network dependency.
                        ctx.save(); ctx.translate(cx - px, cy - py)
                        ctx.fillStyle = "#c9ddc1"; ctx.fillRect(-310, -160, 160, 130); ctx.fillRect(100, 80, 180, 120)
                        ctx.strokeStyle = "#b6d7da"; ctx.lineWidth = 34
                        ctx.beginPath(); ctx.moveTo(-700, 80); ctx.bezierCurveTo(-130, 200, 60, -160, 700, -60); ctx.stroke()
                        ctx.strokeStyle = "#ffffff"; ctx.lineWidth = 8
                        for (var x = -800; x <= 800; x += 85) { ctx.beginPath(); ctx.moveTo(x,-600); ctx.lineTo(x,600); ctx.stroke() }
                        for (var y = -600; y <= 600; y += 70) { ctx.beginPath(); ctx.moveTo(-800,y); ctx.lineTo(800,y); ctx.stroke() }
                        ctx.strokeStyle = "#b9c4bc"; ctx.lineWidth = 1
                        for (var i = -6; i <= 6; ++i) { ctx.strokeRect(i*85+14,-54,55,37); ctx.strokeRect(i*85+14,16,55,37) }
                        if (trail.length > 1) {
                            ctx.strokeStyle = "#21775d"; ctx.lineWidth = 4; ctx.lineJoin = "round"
                            ctx.beginPath(); ctx.moveTo(trail[0].x, trail[0].y)
                            for (var t = 1; t < trail.length; ++t) ctx.lineTo(trail[t].x, trail[t].y)
                            ctx.stroke()
                        }
                        ctx.restore()
                        ctx.fillStyle = "#ffffff"; ctx.beginPath(); ctx.arc(cx,cy,13,0,Math.PI*2); ctx.fill()
                        ctx.fillStyle = "#176a50"; ctx.beginPath(); ctx.arc(cx,cy,8,0,Math.PI*2); ctx.fill()
                    }
                    Timer {
                        interval: 500; running: !video.requested; repeat: true; triggeredOnStart: true
                        onTriggered: {
                            root.phase = root.elapsed / 24
                            var points = map.trail
                            points.push({x: Math.cos(root.phase) * map.width * 0.26, y: Math.sin(root.phase) * map.height * 0.23})
                            if (points.length > 120) points.shift()
                            map.trail = points; map.requestPaint()
                        }
                    }
                }
                Rectangle {
                    anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 12
                    width: 160; height: 28; color: "#f5f7f1"; radius: 5
                    Text { anchors.centerIn: parent; text: "SYNTHETIC MAP · 2 Hz"; color: "#43584c"; font.pixelSize: 10; font.bold: true }
                }
                Rectangle {
                    anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 12
                    width: 110; height: 28; color: "#f5f7f1"; radius: 5
                    Text { anchors.centerIn: parent; text: "N ↑   FOLLOWING"; color: "#43584c"; font.pixelSize: 10 }
                }
            }
        }
    }
    Item {
        anchors.fill: parent; anchors.margins: 16; visible: video.requested
        GstGLQt6VideoItem { id: videoItem; objectName: "videoItem"; anchors.fill: parent; anchors.bottomMargin: 72 }
        Text {
            anchors.centerIn: videoItem; visible: !video.active
            text: video.status; color: "#d0dce1"; font.pixelSize: 18
        }
        RowLayout {
            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
            height: 56; spacing: 16
            Button {
                text: "←  Back"; Layout.preferredWidth: 130; Layout.preferredHeight: 52
                onClicked: video.close()
                background: Rectangle { color: parent.down ? "#81b898" : "#ade3bd"; radius: 8 }
                contentItem: Text { text: parent.text; color: "#112d24"; font.pixelSize: 17; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }
            Text { text: video.status; color: "#a6bcc7"; font.pixelSize: 12; Layout.fillWidth: true; wrapMode: Text.Wrap }
        }
    }
    footer: Rectangle {
        height: 28; color: "#0a151f"
        Text { anchors.left: parent.left; anchors.leftMargin: 20; anchors.verticalCenter: parent.verticalCenter; text: "PERFORMANCE PROTOTYPE  /  " + (video.requested ? (syntheticVideo ? "TEST VIDEO" : "RTSP PREVIEW") : "PREVIEW OFF") + "  /  NO LIVE GPS"; color: "#8ba5b3"; font.pixelSize: 9; font.letterSpacing: 1 }
    }
}
