import QtQuick
import QtQuick.Controls

// Oscilloscope mark for the QML shells. The 32-unit tile mirrors the
// 100-unit geometry used by _window_icon in qml_app.py; ticks are dropped
// when the header mark is small.
Row {
    id: logo
    required property color accentColor
    required property color tileColor
    required property color tileBorderColor
    required property color textColor
    property int markSize: 32
    property bool flat: false

    spacing: Math.round(markSize / 4)

    Rectangle {
        id: tile
        width: logo.markSize
        height: width
        anchors.verticalCenter: parent.verticalCenter
        radius: width / 4
        // Keep the mark on a dark surface even when the chrome is light.
        readonly property bool lightTile: logo.tileColor.hslLightness > 0.5
        color: logo.flat ? "transparent"
                         : (lightTile ? "#172f38" : Qt.darker(logo.tileColor, 1.6))
        border.color: logo.flat ? "transparent"
                               : (lightTile ? "#365358" : Qt.darker(logo.tileBorderColor, 1.3))

        readonly property color ink: logo.flat ? logo.textColor
                                       : (lightTile ? "#eaf7f5" : logo.textColor)
        readonly property color wave: logo.accentColor

        Canvas {
            id: mark
            anchors.fill: parent
            antialiasing: true

            readonly property bool detailed: logo.markSize >= 30
            property color ringColor: logo.flat
                                       ? Qt.rgba(logo.textColor.r, logo.textColor.g, logo.textColor.b, 0.55)
                                       : tile.ink
            property color waveColor: tile.wave

            onDetailedChanged: requestPaint()
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            onRingColorChanged: requestPaint()
            onWaveColorChanged: requestPaint()

            onPaint: {
                const ctx = getContext("2d")
                ctx.reset()
                ctx.clearRect(0, 0, width, height)
                ctx.scale(width / 32, height / 32)
                ctx.lineCap = "round"
                ctx.lineJoin = "round"

                // 100-unit oscilloscope artwork scaled to the 32-unit tile.
                ctx.strokeStyle = ringColor
                ctx.lineWidth = detailed ? 1.15 : 2.2
                ctx.beginPath()
                ctx.arc(16, 16, 12.8, 0, Math.PI * 2)
                ctx.stroke()

                if (detailed) {
                    ctx.globalAlpha = 0.6
                    ctx.lineWidth = 0.78
                    for (let i = 0; i < 12; i++) {
                        const a = i * Math.PI / 6
                        ctx.beginPath()
                        ctx.moveTo(16 + 14.2 * Math.cos(a), 16 + 14.2 * Math.sin(a))
                        ctx.lineTo(16 + 15.5 * Math.cos(a), 16 + 15.5 * Math.sin(a))
                        ctx.stroke()
                    }
                    ctx.globalAlpha = 1
                }

                ctx.strokeStyle = waveColor
                ctx.lineWidth = detailed ? 1.92 : 2.4
                ctx.beginPath()
                ctx.moveTo(7.0, 17.3)
                ctx.lineTo(10.9, 17.3)
                ctx.lineTo(12.8, 10.9)
                ctx.lineTo(15.4, 23.0)
                ctx.lineTo(17.9, 14.1)
                ctx.lineTo(20.2, 17.3)
                ctx.lineTo(25.0, 17.3)
                ctx.stroke()

                ctx.fillStyle = "#ff90ab"
                ctx.beginPath()
                ctx.arc(15.4, 23.0, detailed ? 0.9 : 1.2, 0, Math.PI * 2)
                ctx.fill()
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
