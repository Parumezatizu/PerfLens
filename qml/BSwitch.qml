import QtQuick

// Small on/off switch; the knob is a circle, no shadows.
Item {
    id: control

    property bool checked: false
    signal toggled()

    readonly property var c: settings.colors

    implicitWidth: 40
    implicitHeight: 24

    Rectangle {
        anchors.fill: parent
        radius: 12
        color: control.checked ? control.c.accent : control.c.border
        Behavior on color { ColorAnimation { duration: 150 } }
    }
    Rectangle {
        width: 18
        height: 18
        radius: 9
        y: 3
        x: control.checked ? 19 : 3
        color: control.c.surface
        Behavior on x { NumberAnimation { duration: 150 } }
    }
    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            control.checked = !control.checked;
            control.toggled();
        }
    }
}
