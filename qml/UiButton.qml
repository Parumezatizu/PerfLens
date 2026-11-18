import QtQuick
import QtQuick.Controls

Button {
    id: control
    // Navigation stays a normal button; bridge.screen is the selection source.
    property bool navigation: false
    property bool current: false
    property bool primary: false
    readonly property bool animate: ApplicationWindow.window?.animationsEnabled ?? false

    hoverEnabled: true
    leftPadding: 14
    rightPadding: 14
    topPadding: 8
    bottomPadding: 8
    font.pixelSize: 14
    font.weight: primary || current ? Font.DemiBold : Font.Normal
    Accessible.description: current ? "表示中の画面" : ""

    contentItem: Text {
        text: control.text
        textFormat: Text.PlainText
        font: control.font
        color: !control.enabled ? control.palette.placeholderText
                                : control.current ? control.palette.accent : control.palette.buttonText
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }

    background: Rectangle {
        implicitHeight: 38
        radius: 8
        color: {
            if (!control.enabled) return "#172338"
            if (control.primary) return control.down ? "#204943" : control.hovered ? "#306260" : "#254e4c"
            if (control.down) return "#1a3046"
            if (control.hovered) return "#253c58"
            if (control.current) return "#1b3244"
            return control.navigation ? "transparent" : control.palette.button
        }
        border.width: control.visualFocus ? 2 : 1
        border.color: {
            if (control.visualFocus) return control.palette.accent
            if (!control.enabled) return "#2b3b54"
            if (control.primary) return "#548c85"
            if (control.navigation) return control.current ? "#305264" : "transparent"
            return "#405672"
        }
        Behavior on color {
            enabled: control.animate && control.enabled && !control.down
            ColorAnimation { duration: 180; easing.type: Easing.OutCubic }
        }
        Rectangle {
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 1
            anchors.horizontalCenter: parent.horizontalCenter
            width: 22
            height: 2
            radius: 1
            color: control.palette.accent
            opacity: control.current ? 1 : 0
            Behavior on opacity {
                enabled: control.animate
                NumberAnimation { duration: 180; easing.type: Easing.OutCubic }
            }
        }
    }
}
