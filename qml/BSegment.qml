import QtQuick

// Exclusive segmented control for 2-3 short options.
Item {
    id: control

    property var options: []      // [{ id, label }]
    property string value: ""
    signal picked(string id)

    readonly property var c: settings.colors

    implicitWidth: row.implicitWidth
    implicitHeight: 40

    Rectangle {
        anchors.fill: parent
        radius: 8
        color: control.c.surface
        border.width: 1
        border.color: control.c.border
    }

    Row {
        id: row
        anchors.fill: parent

        Repeater {
            model: control.options
            delegate: Item {
                width: labelText.implicitWidth + 32
                height: parent.height

                Rectangle {
                    anchors.fill: parent
                    color: control.value === modelData.id ? control.c.accentSoft : "transparent"
                    Rectangle {
                        visible: index > 0
                        width: 1
                        height: parent.height
                        color: control.c.border
                    }
                }
                Text {
                    id: labelText
                    anchors.centerIn: parent
                    text: modelData.label
                    color: control.value === modelData.id ? control.c.accentText : control.c.sub
                    font.pixelSize: 14
                    font.weight: control.value === modelData.id ? Font.DemiBold : Font.Normal
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: control.picked(modelData.id)
                }
            }
        }
    }
}
