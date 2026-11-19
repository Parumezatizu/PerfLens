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
        width: logo.markSize
        height: width
        anchors.verticalCenter: parent.verticalCenter
        radius: width / 4
        color: logo.tileColor
        border.color: logo.tileBorderColor

        Canvas {
            id: mark
            anchors.fill: parent
            readonly property color ink: logo.accentColor
            onInkChanged: requestPaint()
            onPaint: {
                const ctx = getContext("2d")
                ctx.reset()
                ctx.clearRect(0, 0, width, height)
                ctx.scale(width / 32, height / 32)
                ctx.strokeStyle = ink
                ctx.lineCap = "round"
                ctx.lineJoin = "round"

                // Break the lens rim so the frame-time trace can pass through it.
                ctx.globalAlpha = 0.55
                ctx.lineWidth = 1.4
                ctx.beginPath()
                ctx.arc(16, 16, 9.5, Math.PI + 0.33, 2 * Math.PI - 0.33)
                ctx.stroke()
                ctx.beginPath()
                ctx.arc(16, 16, 9.5, 0.48, Math.PI - 0.48)
                ctx.stroke()

                ctx.globalAlpha = 1
                ctx.lineWidth = 2
                ctx.beginPath()
                ctx.moveTo(5.5, 18)
                ctx.lineTo(10, 18)
                ctx.lineTo(12.5, 15.5)
                ctx.lineTo(15.5, 18)
                ctx.lineTo(19.5, 11)
                ctx.lineTo(22, 18)
                ctx.lineTo(26.5, 18)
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
