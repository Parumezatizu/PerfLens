import QtQuick
import QtQuick.Controls

AbstractButton {
    id: control
    readonly property var c: settings.colors
    implicitWidth: 44
    implicitHeight: 34
    checkable: true
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.CheckBox
    Keys.onReturnPressed: click()
    Keys.onEnterPressed: click()
    contentItem: Item {
        Rectangle {
            anchors.centerIn: parent
            width: 42
            height: 24
            radius: 12
            color: control.checked ? control.c.accent : control.c.hover
            border.width: control.visualFocus ? 2 : 1
            border.color: control.visualFocus ? control.c.text : control.checked ? control.c.accent : control.c.sub
            Rectangle {
                width: 16
                height: 16
                radius: 8
                y: 4
                x: control.checked ? 22 : 4
                color: control.checked ? control.c.accentInk : control.c.sub
            }
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
