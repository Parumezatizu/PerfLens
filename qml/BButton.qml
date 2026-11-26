import QtQuick

// Flat, shadow-free button used by the B shell.
Rectangle {
    id: button

    property string label: ""
    property bool primary: true
    property bool enabled: true
    signal clicked()

    readonly property var c: settings.colors

    implicitWidth: 200
    implicitHeight: 48
    radius: 8
    color: !enabled ? c.hover : primary ? c.accent : c.surface
    border.width: primary ? 0 : 1
    border.color: c.border
    opacity: enabled ? 1.0 : 0.55

    Text {
        anchors.centerIn: parent
        text: button.label
        color: button.primary ? c.accentInk : c.text
        font.pixelSize: 14
        font.weight: Font.DemiBold
    }

    MouseArea {
        anchors.fill: parent
        enabled: button.enabled
        cursorShape: Qt.PointingHandCursor
        onClicked: button.clicked()
    }
}
