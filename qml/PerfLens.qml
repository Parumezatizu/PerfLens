import QtQuick
import QtQuick.Controls
import QtQuick.Window

// B shell: command-palette selection, dark measurement, report, settings.
ApplicationWindow {
    id: root

    objectName: "perfLensWindow"
    title: "PerfLens"
    // Screen.desktopAvailableWidth spans the whole virtual desktop across
    // monitors; with a second monitor on the left that put the window in the
    // dead zone right of the primary screen. Use the current screen's width
    // and its virtual origin instead, and keep the title bar on-screen.
    readonly property int currentScreenWidth: Screen.width > 0 ? Screen.width : 1280
    readonly property int currentScreenHeight: Screen.height > 0 ? Screen.height : 800
    width: Math.max(560, Math.min(1040, currentScreenWidth - 80))
    height: Math.max(480, Math.min(780, currentScreenHeight - 120))
    x: Screen.virtualX + Math.max(0, Math.round((currentScreenWidth - width) / 2))
    y: Screen.virtualY + Math.max(0, Math.round((currentScreenHeight - height) / 2))
    minimumWidth: 560
    minimumHeight: 480
    visible: true
    color: c.bg

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    readonly property bool measuring: capture.state === "starting"
                                      || capture.state === "capturing"
                                      || capture.state === "stopping"
    readonly property int contentWidth: Math.min(1560, width - 64)

    // select | results | settings; the capture states override this.
    property string screen: "select"
    // Kept for the shared engine initial properties (unused by the B shell).
    property bool animationsEnabled: true

    Shortcut {
        sequence: "F11"
        onActivated: root.visibility = root.visibility === Window.FullScreen
                                   ? Window.Windowed : Window.FullScreen
    }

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
