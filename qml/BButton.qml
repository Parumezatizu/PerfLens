import QtQuick
import QtQuick.Controls

AbstractButton {
    id: button

    property alias label: button.text
    property bool primary: true
    readonly property var c: settings.colors

    implicitWidth: 200
    implicitHeight: 42
    horizontalPadding: 8
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.name: text
    Keys.onReturnPressed: event => { if (!event.isAutoRepeat) click() }
    Keys.onEnterPressed: event => { if (!event.isAutoRepeat) click() }

    background: Rectangle {
        radius: 6
        color: !button.enabled ? button.c.hover
               : button.primary ? (button.down || button.hovered ? button.c.accentHover : button.c.accent)
               : button.down || button.hovered ? button.c.hover : button.c.surface
        border.width: button.visualFocus ? 2 : button.primary ? 0 : 1
        border.color: button.visualFocus ? button.c.text : button.down ? button.c.accentText : button.c.border
    }
    contentItem: Text {
        text: button.text
        textFormat: Text.PlainText
        color: !button.enabled ? button.c.sub : button.primary ? button.c.accentInk : button.c.text
        font.pixelSize: button.height >= 40 ? 14 : 12
        font.weight: Font.DemiBold
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
