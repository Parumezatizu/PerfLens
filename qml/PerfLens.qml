import QtQuick
import QtQuick.Controls
import QtQuick.Window

// PerfLens workbench shell. The previous screen had a large centered card;
// this shell is deliberately a desktop pane layout: fixed navigation rail,
// a compact command bar, a full-width content area and a status line.
ApplicationWindow {
    id: root

    objectName: "perfLensWindow"
    title: settings.appName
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

    // The native prototype implements only the shared context properties.
    // File export, filtering and detached chart data are optional additions.
    property var pocketControls: null
    property string settingsSection: "display"
    readonly property bool offline: pocketControls !== null && pocketControls.candidateState === "unsupported"
    readonly property string statusText: results.busy ? t["loading"]
            : capture.state === "error" ? t["admin.error"]
            : results.ready ? t["status.done"]
            : results.status ? t["status.failed"] : t["status.ready"]

    function openSettings(section) {
        settingsSection = section
        screen = "settings"
    }

    function applyDefaults() {
        if (measuring) return
        const presets = capture.presets
        if (!presets || !presets.length) return
        const preset = presets.findIndex(item => item.id === settings.preset)
        const fg = ["unknown", "on", "off"].indexOf(settings.frameGeneration)
        if (preset >= 0) capture.setPreset(preset)
        if (fg >= 0) capture.setFrameGeneration(fg)
    }

    readonly property string captureDefaults: settings.preset + "/" + settings.frameGeneration
    onCaptureDefaultsChanged: applyDefaults()
    onScreenChanged: {
        navHint = ""
        if (!measuring) pageLoader.forceActiveFocus()
    }

    // Tab must also reveal controls below the fold in a short window.
    onActiveFocusItemChanged: {
        const item = activeFocusItem
        if (!item || !item.activeFocusOnTab) return
        for (let p = item.parent; p; p = p.parent) {
            const view = p as Flickable
            if (!view || p instanceof ListView) continue
            const y = item.mapToItem(view.contentItem, 0, 0).y
            if (y < view.contentY) view.contentY = Math.max(0, y - 6)
            else if (y + item.height > view.contentY + view.height)
                view.contentY = y + item.height - view.height + 6
            break
        }
    }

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

    // ---- Navigation rail --------------------------------------------------
    Rectangle {
        id: rail
        width: root.width < 1150 ? 164 : 188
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
                    height: 44
                    id: navItem
                    activeFocusOnTab: modelData.enabled
                    Accessible.role: Accessible.Button
                    Accessible.name: modelData.label
                    Accessible.description: modelData.enabled ? "" : root.t["nav.resultsDisabled"]
                    Accessible.onPressAction: activate()
                    Keys.onReturnPressed: activate()
                    Keys.onEnterPressed: activate()
                    Keys.onSpacePressed: activate()
                    function activate() {
                        if (!modelData.enabled) return
                        if (modelData.id === "settings") root.openSettings("display")
                        else root.screen = modelData.id
                    }
                    opacity: modelData.enabled ? 1.0 : 0.38
                    readonly property bool active: root.screen === modelData.id && !root.measuring
                    Rectangle {
                        anchors.fill: parent
                        anchors.leftMargin: 8
                        anchors.rightMargin: 8
                        radius: 4
                        border.color: navItem.activeFocus ? root.c.accentText : "transparent"
                        color: navItem.active ? root.c.accentSoft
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
                        onClicked: navItem.activate()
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

        }
        Text {
            anchors.left: parent.left
            anchors.leftMargin: 24
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 20
            text: settings.appName + "  " + settings.version
            color: root.c.sub
            font.family: root.monoFont
            font.pixelSize: 11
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
                textFormat: Text.PlainText
                text: root.screen === "select"
                      ? (root.offline ? root.t["select.import"] : root.t["select.title"])
                      : root.screen === "results" ? results.source
                      : root.screen === "history" ? root.t["history.guideTitle"]
                      : root.t["settings.sub"]
                color: root.c.sub
                font.family: root.uiFont
                font.pixelSize: 11
                elide: Text.ElideRight
                anchors.right: topActions.left
                anchors.rightMargin: 12
            }
            Row {
                id: topActions
                anchors.right: parent.right
                anchors.rightMargin: 16
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                BButton {
                    visible: root.screen !== "settings"
                    implicitWidth: 82
                    implicitHeight: 32
                    primary: false
                    label: root.t["settings.section.help"]
                    onClicked: root.openSettings("help")
                }
                BButton {
                    objectName: "bFullscreenToggle"
                    implicitWidth: 138
                    implicitHeight: 32
                    primary: false
                    label: root.t["topbar.fullscreen"] + "   F11"
                    onClicked: root.visibility = root.fullScreen ? Window.Windowed : Window.FullScreen
                }
            }
        }

        Loader {
            id: pageLoader
            focus: !root.measuring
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
                text: root.offline ? (root.screen === "select" ? "Ctrl + O   ·   " + root.t["link.csv"] : "")
                      : (settings.startHotkeyEnabled ? root.t["hint.start"] + " " + settings.startHotkeyLabel : "")
                      + (settings.stopHotkeyEnabled ? "    " + root.t["hint.stop"] : "")
                color: root.c.sub
                font.family: root.uiFont
                font.pixelSize: 10
            }
            Text {
                anchors.right: parent.right
                anchors.rightMargin: 24
                anchors.verticalCenter: parent.verticalCenter
                text: root.statusText + (results.ready ? "   ·   " + root.t["status.samples"] + " " + results.sampleCount : "")
                color: root.statusText === root.t["status.failed"] || capture.state === "error" ? root.c.error : root.c.sub
                font.family: root.monoFont
                font.pixelSize: 11
            }
        }
    }

    // ---- Measure ----------------------------------------------------------
    Loader {
        anchors.fill: parent
        active: root.measuring
        focus: active
        sourceComponent: measurePage
    }

    Component {
        id: selectPage
        BSelect {
            controls: root.pocketControls
            onResultsRequested: root.screen = "results"
            onSettingsRequested: root.openSettings("capture")
        }
    }
    Component {
        id: resultsPage
        BResults {
            controls: root.pocketControls
            onNewMeasurementRequested: root.screen = "select"
            onSettingsRequested: root.openSettings("capture")
        }
    }
    Component {
        id: historyPage
        BHistory {
            controls: root.pocketControls
            onResultsRequested: root.screen = "results"
        }
    }
    Component {
        id: settingsPage
        BSettings {
            controls: root.pocketControls
            Component.onCompleted: section = root.settingsSection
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
