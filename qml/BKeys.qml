import QtQuick

// Keyboard keycaps, e.g. Ctrl + Shift + F11.
Row {
    id: keys

    property var labels: []
    readonly property var c: settings.colors

    spacing: 8

    Repeater {
        model: keys.labels
        delegate: Rectangle {
            width: Math.max(24, text.implicitWidth + 16)
            height: 24
            radius: 3
            color: keys.c.surface
            border.width: 1
            border.color: keys.c.border

            Text {
                id: text
                anchors.centerIn: parent
                text: modelData
                color: keys.c.text
                font.pixelSize: 12
                font.weight: Font.DemiBold
            }
        }
    }
}
