import QtQuick
import QtQuick.Controls

// Indeterminate loading indicator: a rotating arc. The Canvas paints once;
// the spin is a plain item rotation, so nothing repaints while it runs.
// PERFLENS_REDUCED_MOTION=1 keeps the arc static (accessibility opt-out).
Item {
    id: root

    property int size: 18
    property color arcColor: "#9AA3AB"
    property int spinMs: 900
    property bool active: visible && opacity > 0

    readonly property bool spinning: active
        && (ApplicationWindow.window ? ApplicationWindow.window.animationsEnabled : true)

    implicitWidth: size
    implicitHeight: size

    onArcColorChanged: ring.requestPaint()
    onWidthChanged: ring.requestPaint()
    onHeightChanged: ring.requestPaint()

    Canvas {
        id: ring
        anchors.fill: parent
        antialiasing: true
        onPaint: {
            const ctx = getContext("2d");
            if (ctx.reset)
                ctx.reset();
            else
                ctx.clearRect(0, 0, width, height);
            const d = Math.min(width, height);
            const lineWidth = Math.max(1.5, d * 0.14);
            const radius = Math.max(1, d / 2 - lineWidth / 2 - 0.5);
            ctx.lineWidth = lineWidth;
            ctx.strokeStyle = root.arcColor;
            ctx.lineCap = "round";
            ctx.beginPath();
            // 270-degree arc with an open quarter makes the rotation visible.
            ctx.arc(width / 2, height / 2, radius, Math.PI * 0.25, Math.PI * 1.75);
            ctx.stroke();
        }
    }

    RotationAnimation on rotation {
        running: root.spinning
        loops: Animation.Infinite
        from: 0
        to: 360
        duration: root.spinMs
    }
}
