import QtQuick
import QtQuick.Controls
import QtQuick.Window

// PerfLens workbench shell. The previous screen had a large centered card;
// this shell is deliberately a desktop pane layout: fixed navigation rail,
// a compact command bar, a full-width content area and a status line.
ApplicationWindow {
    id: root

    objectName: "perfLensWindow"
    title: "PerfLens"
    readonly property int currentScreenWidth: Screen.width > 0 ? Screen.width : 1280
    readonly property int currentScreenHeight: Screen.height > 0 ? Screen.height : 800
    readonly property bool fullScreen: visibility === Window.FullScreen
    width: fullScreen ? currentScreenWidth : Math.max(960, Math.min(1480, currentScreenWidth - 80))
    height: fullScreen ? currentScreenHeight : Math.max(600, Math.min(900, currentScreenHeight - 100))
    x: fullScreen ? Screen.virtualX
                  : Screen.virtualX + Math.max(0, Math.round((currentScreenWidth - width) / 2))
    y: fullScreen ? Screen.virtualY
                  : Screen.virtualY + Math.max(0, Math.round((currentScreenHeight - height) / 2))
    minimumWidth: 960
    minimumHeight: 600
    visible: true
    color: c.bg

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    readonly property string uiFont: Qt.platform.os === "windows" ? "Yu Gothic UI" : "Noto Sans CJK JP"
    readonly property string monoFont: Qt.platform.os === "windows" ? "Consolas" : "DejaVu Sans Mono"
    readonly property bool measuring: capture.state === "starting"
                                      || capture.state === "capturing"
                                      || capture.state === "stopping"
    property string screen: "select"
    property bool animationsEnabled: true
    property string navHint: ""
    property real navHintX: 0
    property real navHintY: 0

    onScreenChanged: navHint = ""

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

    // ---- Navigation rail --------------------------------------------------
    Rectangle {
        id: rail
        width: 208
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.left: parent.left
        color: root.c.surface
        border.width: 1
        border.color: root.c.border
        visible: !root.measuring

        Column {
            anchors.fill: parent
            anchors.topMargin: 16
            anchors.bottomMargin: 12

            Item {
                width: parent.width
                height: 62
                PerfLensLogo {
                    x: 16
                    anchors.verticalCenter: parent.verticalCenter
                    markSize: 30
                    flat: true
                    accentColor: root.c.accent
                    tileColor: root.c.surface
                    tileBorderColor: root.c.border
                    textColor: root.c.text
                }
                Text {
                    x: 53
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 8
                    text: "FRAME ANALYSIS"
                    color: root.c.sub
                    font.family: root.monoFont
                    font.pixelSize: 8
                    font.letterSpacing: 1.1
                }
            }

            Item { width: 1; height: 16 }

            Repeater {
                model: [
                    { id: "select", label: root.t["nav.measure"], enabled: true },
                    { id: "results", label: root.t["nav.results"], enabled: results.ready },
                    { id: "history", label: root.t["nav.history"], enabled: true },
                    { id: "settings", label: root.t["nav.settings"], enabled: true }
                ]
                delegate: Item {
                    objectName: "bNavItem_" + modelData.id
                    width: rail.width
                    height: 38
                    opacity: modelData.enabled ? 1.0 : 0.38
                    readonly property bool active: root.screen === modelData.id && !root.measuring
                    Rectangle {
                        anchors.fill: parent
                        anchors.leftMargin: 8
                        anchors.rightMargin: 8
                        radius: 4
                        color: active ? root.c.hover
                                      : (area.containsMouse && modelData.enabled ? root.c.hover : "transparent")
                    }
                    Rectangle {
                        x: 12
                        anchors.verticalCenter: parent.verticalCenter
                        width: 3
                        height: 18
                        radius: 1.5
                        color: root.c.accent
                        visible: parent.active
                    }
                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: 24
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData.label
                        color: parent.active ? root.c.text : root.c.sub
                        font.family: root.uiFont
                        font.pixelSize: 13
                        font.weight: parent.active ? Font.DemiBold : Font.Normal
                    }
                    MouseArea {
                        id: area
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: modelData.enabled ? Qt.PointingHandCursor : Qt.ForbiddenCursor
                        onClicked: {
                            if (modelData.enabled)
                                root.screen = modelData.id;
                        }
                        onContainsMouseChanged: {
                            if (containsMouse && !modelData.enabled) {
                                const origin = mapToItem(root.contentItem, 0, 0);
                                root.navHint = modelData.id === "results"
                                               ? root.t["nav.resultsDisabled"]
                                               : root.t["nav.unavailable"];
                                root.navHintX = origin.x + width + 8;
                                root.navHintY = origin.y + 4;
                            } else if (!containsMouse && !modelData.enabled) {
                                root.navHint = "";
                            }
                        }
                    }
                }
            }

            Item { width: 1; height: Math.max(0, parent.height - 360) }

            Rectangle {
                width: parent.width - 24
                x: 12
                height: 1
                color: root.c.border
            }
            Column {
                width: parent.width
                x: 16
                topPadding: 12
                spacing: 3
                Text {
                    text: root.t["nav.backend"] + ": "
                          + (settings.captureBackend === "auto"
                             ? root.t["backend.auto"] + " (" + root.t["backend." + capture.effectiveBackend] + ")"
                             : root.t["backend." + settings.captureBackend])
                    color: root.c.sub
                    font.family: root.uiFont
                    font.pixelSize: 10
                }
                Text {
                    text: "v" + settings.version + " · " + (capture.state === "capturing" ? root.t["status.capturing"] : root.t["status.ready"])
                    color: root.c.sub
                    font.family: root.monoFont
                    font.pixelSize: 10
                }
            }
        }
    }

    // ---- Main column ------------------------------------------------------
    Item {
        id: main
        anchors.left: rail.right
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        visible: !root.measuring

        Rectangle {
            id: topbar
            height: 52
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            color: root.c.bg
            border.width: 1
            border.color: root.c.border

            Text {
                id: pageTitle
                anchors.left: parent.left
                anchors.leftMargin: 24
                anchors.verticalCenter: parent.verticalCenter
                text: root.screen === "select" ? root.t["nav.measure"]
                      : root.screen === "results" ? root.t["nav.results"]
                      : root.screen === "history" ? root.t["nav.history"]
                      : root.t["nav.settings"]
                color: root.c.text
                font.family: root.uiFont
                font.pixelSize: 15
                font.weight: Font.DemiBold
            }
            Text {
                anchors.left: pageTitle.right
                anchors.leftMargin: 16
                anchors.verticalCenter: parent.verticalCenter
                text: root.screen === "select"
                      ? (games.selected_label || root.t["topbar.noTarget"])
                      : root.screen === "results" ? (results.title || root.t["topbar.noTarget"])
                      : root.screen === "history" ? (history.status || root.t["history.title"])
                      : root.t["settings.sub"]
                color: root.c.sub
                font.family: root.uiFont
                font.pixelSize: 11
                elide: Text.ElideRight
                width: Math.min(420, Math.max(0, parent.width - pageTitle.width - 420))
            }
            Row {
                anchors.right: parent.right
                anchors.rightMargin: 24
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                Text {
                    objectName: "bFullscreenToggle"
                    text: root.t["topbar.fullscreen"]
                    color: root.c.sub
                    font.pixelSize: 10
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.visibility = root.visibility === Window.FullScreen
                                                   ? Window.Windowed : Window.FullScreen
                    }
                }
                Rectangle {
                    width: backendText.width + 16
                    height: 22
                    radius: 4
                    color: root.c.accentSoft
                    Text {
                        id: backendText
                        anchors.centerIn: parent
                        text: settings.captureBackend === "auto"
                              ? root.t["backend.auto"] + " · " + root.t["backend." + capture.effectiveBackend]
                              : root.t["backend." + settings.captureBackend]
                        color: root.c.accentText
                        font.family: root.monoFont
                        font.pixelSize: 10
                        font.weight: Font.DemiBold
                    }
                }
                Rectangle {
                    width: 8
                    height: 8
                    radius: 4
                    color: capture.state === "error" ? root.c.error
                          : capture.state === "capturing" ? root.c.accent : root.c.sub
                }
            }
        }

        Loader {
            id: pageLoader
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: topbar.bottom
            anchors.bottom: statusbar.top
            sourceComponent: root.screen === "select" ? selectPage
                             : root.screen === "results" ? resultsPage
                             : root.screen === "history" ? historyPage : settingsPage
        }

        Rectangle {
            id: statusbar
            height: 28
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            color: root.c.surface
            border.width: 1
            border.color: root.c.border
            Text {
                anchors.left: parent.left
                anchors.leftMargin: 24
                anchors.verticalCenter: parent.verticalCenter
                text: (settings.startHotkeyEnabled ? root.t["hint.start"] + " " + settings.startHotkeyLabel : "")
                      + (settings.stopHotkeyEnabled ? "    " + root.t["hint.stop"] : "")
                color: root.c.sub
                font.family: root.uiFont
                font.pixelSize: 10
            }
            Text {
                anchors.right: parent.right
                anchors.rightMargin: 24
                anchors.verticalCenter: parent.verticalCenter
                text: root.t["status.samples"] + ": " + results.sampleCount
                color: root.c.sub
                font.family: root.monoFont
                font.pixelSize: 10
            }
        }
    }

    // ---- Measure ----------------------------------------------------------
    Loader {
        anchors.fill: parent
        visible: root.measuring
        sourceComponent: measurePage
    }

    Component {
        id: selectPage
        BSelect {
            onResultsRequested: root.screen = "results"
            onSettingsRequested: root.screen = "settings"
        }
    }
    Component {
        id: resultsPage
        BResults {
            onNewMeasurementRequested: root.screen = "select"
            onSettingsRequested: root.screen = "settings"
        }
    }
    Component {
        id: historyPage
        BHistory {
            onResultsRequested: root.screen = "results"
        }
    }
    Component {
        id: settingsPage
        BSettings {
            onMeasurementRequested: root.screen = "select"
        }
    }
    Component {
        id: measurePage
        BMeasure {}
    }

    // Dark, theme-matched hint for disabled navigation entries (avoids the
    // bright default native tooltip against the dark shell).
    Rectangle {
        id: navHintBox
        objectName: "bNavHint"
        visible: root.navHint !== ""
        x: root.navHintX
        y: root.navHintY
        z: 1000
        width: navHintText.implicitWidth + 20
        height: navHintText.implicitHeight + 12
        radius: 4
        color: root.c.surface
        border.width: 1
        border.color: root.c.border
        Text {
            id: navHintText
            anchors.centerIn: parent
            text: root.navHint
            color: root.c.text
            font.family: root.uiFont
            font.pixelSize: 10
        }
    }
}
