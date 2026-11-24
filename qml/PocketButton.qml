import QtQuick

// Capsule button. Variants:
//   filled  - solid accent, white text (primary action)
//   tinted  - accent tint, accent text (secondary action)
//   plain   - accent text only (inline action)
//   quiet   - neutral grey capsule
//   onColor - white capsule for use on the accent hero card
//   glass   - translucent white capsule for use on the accent hero card
Item {
    id: button

    property string text: ""
    property string glyph: ""
    property string variant: "filled"
    signal clicked()

    activeFocusOnTab: true
    implicitHeight: 44
    implicitWidth: row.implicitWidth + (variant === "plain" ? 10 : 38)
    opacity: enabled ? 1 : 0.55
    scale: press.pressed && enabled ? 0.965 : 1

    readonly property color fg: {
        if (!enabled)
            return uiColors.inkTertiary;
        switch (variant) {
        case "filled":
            return "#FFFFFF";
        case "glass":
            return "#FFFFFF";
        case "onColor":
            return uiColors.accent;
        case "tinted":
        case "plain":
            return uiColors.accent;
        default:
            return uiColors.ink;
        }
    }

    readonly property color bgColor: {
        if (!enabled)
            return variant === "plain" ? "transparent" : "#EEF1F6";
        switch (variant) {
        case "filled":
            return press.pressed ? uiColors.accentPressed : uiColors.accent;
        case "onColor":
            return press.pressed ? "#E8EFFF" : "#FFFFFF";
        case "glass":
            return press.pressed ? "#33FFFFFF" : "#1FFFFFFF";
        case "tinted":
            return press.pressed ? "#D9E4FF" : uiColors.accentTint;
        case "quiet":
            return press.pressed ? "#E2E8F2" : "#F2F4F8";
        default:
            return "transparent";
        }
    }

    Behavior on scale {
        NumberAnimation { duration: 110; easing.type: Easing.OutCubic }
    }

    Rectangle {
        id: background
        anchors.fill: parent
        radius: height / 2
        color: button.bgColor

        Behavior on color {
            ColorAnimation { duration: 140 }
        }
    }

    Rectangle {
        anchors.fill: parent
        radius: height / 2
        color: "transparent"
        border.width: 2
        border.color: uiColors.accent
        opacity: button.activeFocus ? 0.45 : 0
        visible: opacity > 0

        Behavior on opacity {
            NumberAnimation { duration: 120 }
        }
    }

    Row {
        id: row
        anchors.centerIn: parent
        spacing: 7

        PocketGlyph {
            visible: button.glyph !== ""
            name: button.glyph
            width: 18
            height: 18
            strokeWidth: 2.0
            strokeColor: button.fg
        }
        Text {
            text: button.text
            color: button.fg
            font.pixelSize: 15
            font.weight: Font.DemiBold
        }
    }

    MouseArea {
        id: press
        anchors.fill: parent
        enabled: button.enabled
        hoverEnabled: true
        cursorShape: button.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: {
            button.forceActiveFocus(Qt.MouseFocusReason);
            button.clicked();
        }
    }

    Keys.onReturnPressed: {
        if (button.enabled)
            button.clicked();
    }
    Keys.onSpacePressed: {
        if (button.enabled)
            button.clicked();
    }

    Accessible.role: Accessible.Button
    Accessible.name: text
}
