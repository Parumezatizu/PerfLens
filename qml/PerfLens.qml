import QtQuick
import QtQuick.Controls
import QtQuick.Window

// B shell: command-palette selection, dark measurement, report, settings.
ApplicationWindow {
    id: root

    objectName: "perfLensWindow"
    title: "PerfLens"
    readonly property int availableWidth: Screen.desktopAvailableWidth > 0
                                         ? Screen.desktopAvailableWidth : 1280
    readonly property int availableHeight: Screen.desktopAvailableHeight > 0
                                          ? Screen.desktopAvailableHeight : 800
    // Keep the native title bar reachable: a large default window can be
    // placed partly off-screen by Windows (especially at 150% scaling), and
    // then it cannot be dragged back. Clamp to the available area and center.
    width: Math.max(560, Math.min(1040, availableWidth - 80))
    height: Math.max(480, Math.min(780, availableHeight - 80))
    x: Math.max(0, Math.round((availableWidth - width) / 2))
    y: Math.max(0, Math.round((availableHeight - height) / 2))
    minimumWidth: 560
    minimumHeight: 480
    visible: true
    color: c.bg

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    readonly property bool measuring: capture.state === "starting"
                                      || capture.state === "capturing"
                                      || capture.state === "stopping"
    readonly property int contentWidth: Math.min(1040, width - 48)

    // select | results | settings; the capture states override this.
    property string screen: "select"
    // Kept for the shared engine initial properties (unused by the B shell).
    property bool animationsEnabled: true

    Connections {
        target: capture
        function onCompleted() {
            if (settings.autoOpenResults)
                root.screen = "results";
        }
        function onRestoreRequested() {
            root.show();
            root.raise();
            root.requestActivate();
        }
    }

    Rectangle {
        anchors.fill: parent
        color: root.c.bg
    }

    Item {
        id: header
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: 64
        visible: !root.measuring

        Item {
            width: root.contentWidth
            height: parent.height
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.verticalCenter: parent.verticalCenter

            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: "PerfLens"
                color: root.c.text
                font.pixelSize: 20
                font.weight: Font.Bold
            }

            Row {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 24

                Repeater {
                    model: [
                        { id: "measure", label: root.t["tab.measure"] },
                        { id: "settings", label: root.t["tab.settings"] }
                    ]
                    delegate: Item {
                        id: tab
                        width: tabText.width
                        height: 40
                        readonly property bool active: (modelData.id === "settings")
                                                       === (root.screen === "settings")

                        Text {
                            id: tabText
                            anchors.centerIn: parent
                            text: modelData.label
                            color: tab.active ? root.c.text : root.c.sub
                            font.pixelSize: 14
                            font.weight: tab.active ? Font.DemiBold : Font.Normal
                        }
                        Rectangle {
                            width: tabText.width
                            height: 2
                            radius: 1
                            color: root.c.accent
                            anchors.bottom: parent.bottom
                            visible: tab.active
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.screen = modelData.id === "settings" ? "settings" : "select"
                        }
                    }
                }
            }
        }
    }

    Loader {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.topMargin: header.visible ? header.height : 0
        sourceComponent: root.measuring ? measurePage
                       : root.screen === "settings" ? settingsPage
                       : root.screen === "results" ? resultsPage
                       : selectPage
    }

    Component {
        id: selectPage
        BSelect {
            onResultsRequested: root.screen = "results"
            onSettingsRequested: root.screen = "settings"
        }
    }
    Component {
        id: measurePage
        BMeasure {}
    }
    Component {
        id: resultsPage
        BResults {
            onNewMeasurement: root.screen = "select"
        }
    }
    Component {
        id: settingsPage
        BSettings {}
    }
}
