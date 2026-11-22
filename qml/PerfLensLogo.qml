import QtQuick
import QtQuick.Controls

Row {
    id: logo
    required property color accentColor
    required property color tileColor
    required property color tileBorderColor
    required property color textColor
    property int markSize: 32

    spacing: Math.round(markSize / 4)

    Rectangle {
        id: tile
        width: logo.markSize
        height: width
        anchors.verticalCenter: parent.verticalCenter
        radius: width / 4
        // Keep the mark on a dark surface even when the chrome is light.
        readonly property bool lightTile: logo.tileColor.hslLightness > 0.5
        color: lightTile ? "#172f38" : Qt.darker(logo.tileColor, 1.6)
        border.color: lightTile ? "#365358" : Qt.darker(logo.tileBorderColor, 1.3)

        Canvas {
            id: mark
            anchors.fill: parent
            antialiasing: true
            readonly property color ink: tile.lightTile ? "#baf9ed" : logo.accentColor
            onInkChanged: requestPaint()
            onPaint: {
                const ctx = getContext("2d")
                ctx.reset()
                ctx.clearRect(0, 0, width, height)
                ctx.scale(width / 32, height / 32)
                ctx.lineCap = "round"
                ctx.lineJoin = "round"

                // Match the 32-unit artwork in qml_app.py. Leave the bottom
                // open for the bar chart and keep the arc wide at 16 px.
                const gauge = ctx.createLinearGradient(5.5, 0, 26.5, 0)
                gauge.addColorStop(0, "#4ce5a2")
                gauge.addColorStop(0.5, "#ffd268")
                gauge.addColorStop(1, "#ff6578")
                ctx.strokeStyle = gauge
                ctx.lineWidth = 3.4
                ctx.beginPath()
                ctx.arc(16, 16.5, 10.5, 145 * Math.PI / 180, 395 * Math.PI / 180)
                ctx.stroke()

                ctx.fillStyle = ink
                ctx.globalAlpha = 0.40
                ctx.fillRect(9.5, 19, 3, 6.5)
                ctx.fillRect(14.5, 17.5, 3, 8)
                ctx.fillRect(19.5, 15, 3, 10.5)
                ctx.globalAlpha = 1
                ctx.strokeStyle = ink
                ctx.lineWidth = 2.6
                ctx.beginPath()
                ctx.moveTo(9.5, 18.5)
                ctx.lineTo(11.75, 18.5)
                ctx.lineTo(13.5, 15.5)
                ctx.lineTo(15.5, 18.5)
                ctx.lineTo(18.25, 11.5)
                ctx.lineTo(20.75, 18.5)
                ctx.lineTo(22.5, 18.5)
                ctx.stroke()
            }
        }
    }

    Label {
        anchors.verticalCenter: parent.verticalCenter
        text: "PerfLens"
        color: logo.textColor
        font.pixelSize: Math.round(logo.markSize * 22 / 32)
        font.weight: Font.DemiBold
        font.letterSpacing: -0.3
    }
}
