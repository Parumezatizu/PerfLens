import QtQuick

// Floating bottom tab bar. Equal-width slots; the active slot expands into a
// tinted capsule with its label, which is the iOS 18/26 tab treatment.
Item {
    id: bar

    property var tabs: [
        { key: "home", label: "ホーム", glyph: "home" },
        { key: "results", label: "結果", glyph: "chart" },
        { key: "history", label: "履歴", glyph: "clock" },
        { key: "help", label: "使い方", glyph: "help" }
    ]
    readonly property string current: bridge.screen

    implicitHeight: 64
    implicitWidth: 448

    Rectangle {
        anchors.fill: parent
        anchors.margins: -6
        radius: height / 2
        color: "#080F172A"
    }
    Rectangle {
        anchors.fill: parent
        anchors.margins: -2
        radius: height / 2
        color: "#0A0F172A"
    }
    Rectangle {
        anchors.fill: parent
        radius: height / 2
        color: "#F5FFFFFF"
        border.width: 1
        border.color: uiColors.hairline
    }

    Row {
        id: row
        anchors.centerIn: parent
        width: parent.width - 12
        height: parent.height - 12

        Repeater {
            model: bar.tabs

            delegate: Item {
                id: tab

                required property int index
                required property var modelData

                readonly property bool active: bar.current === modelData.key

                objectName: "pocketTab" + modelData.key
                width: row.width / bar.tabs.length
                height: row.height

                Rectangle {
                    anchors.fill: parent
                    anchors.margins: 4
                    radius: (height) / 2
                    color: tab.active ? uiColors.accentTint
                                      : (mouse.containsMouse ? "#0A0F172A" : "transparent")

                    Behavior on color {
                        ColorAnimation { duration: 150 }
                    }
                }

                Row {
                    anchors.centerIn: parent
                    spacing: 7

                    PocketGlyph {
                        name: tab.modelData.glyph
                        width: 21
                        height: 21
                        strokeWidth: 1.9
                        strokeColor: tab.active ? uiColors.accent : uiColors.inkTertiary
                    }
                    Text {
                        visible: tab.active
                        text: tab.modelData.label
                        color: uiColors.accent
                        font.pixelSize: 12
                        font.weight: Font.DemiBold
                    }
                }

                activeFocusOnTab: true
                Keys.onReturnPressed: bridge.show(tab.modelData.key)
                Keys.onSpacePressed: bridge.show(tab.modelData.key)

                Rectangle {
                    anchors.fill: parent
                    anchors.margins: 4
                    radius: height / 2
                    color: "transparent"
                    border.width: 2
                    border.color: uiColors.accent
                    opacity: tab.activeFocus ? 0.4 : 0
                    visible: opacity > 0
                }

                MouseArea {
                    id: mouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        tab.forceActiveFocus();
                        bridge.show(tab.modelData.key);
                    }
                }

                Accessible.role: Accessible.Button
                Accessible.name: tab.modelData.label
                Accessible.checkable: true
                Accessible.checked: tab.active
            }
        }
    }
}
