import QtQuick
import QtQuick.Controls

// Settings workbench: section rail on the left, dense rows on the right.
Item {
    id: page

    objectName: "bSettingsPage"
    anchors.fill: parent
    signal measurementRequested()

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    readonly property string uiFont: Qt.platform.os === "windows" ? "Yu Gothic UI" : "Noto Sans CJK JP"
    property string section: "display"
    property bool capturing: false
    property string captureError: ""

    function beginHotkey() {
        page.capturing = true;
        page.captureError = "";
        keyCatcher.forceActiveFocus();
    }

    function cancelHotkey() {
        page.capturing = false;
        page.captureError = "";
    }

    Keys.onEscapePressed: page.cancelHotkey()

    Row {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 16

        Column {
            width: 160
            spacing: 2
            Repeater {
                model: [
                    { id: "display", label: page.t["settings.section.display"] },
                    { id: "capture", label: page.t["settings.section.capture"] },
                    { id: "hotkey", label: page.t["settings.section.hotkey"] },
                    { id: "data", label: page.t["settings.section.data"] }
                ]
                delegate: Item {
                    width: parent.width
                    height: 34
                    Rectangle {
                        anchors.fill: parent
                        radius: 4
                        color: page.section === modelData.id ? page.c.hover : "transparent"
                    }
                    Rectangle {
                        visible: page.section === modelData.id
                        width: 2
                        height: 16
                        anchors.left: parent.left
                        anchors.verticalCenter: parent.verticalCenter
                        color: page.c.accent
                    }
                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: 14
                        anchors.verticalCenter: parent.verticalCenter
                        text: modelData.label
                        color: page.section === modelData.id ? page.c.text : page.c.sub
                        font.pixelSize: 12
                        font.weight: page.section === modelData.id ? Font.DemiBold : Font.Normal
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: page.section = modelData.id
                    }
                }
            }
        }

        Rectangle { width: 1; height: parent.height; color: page.c.border }

        Flickable {
            id: settingsScroll
            objectName: "bSettingsScroll"
            width: parent.width - 160 - 16 - 1 - 16
            height: parent.height
            contentHeight: form.height + 16
            clip: true
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            Column {
                id: form
                width: parent.width
                spacing: 0

                // ---- Display -------------------------------------------------
                Item {
                    width: form.width
                    height: 44
                    visible: page.section === "display"
                    Text { anchors.verticalCenter: parent.verticalCenter; text: page.t["settings.section.display"]; color: page.c.text; font.pixelSize: 15; font.weight: Font.DemiBold }
                }
                Item {
                    width: form.width; height: 58; visible: page.section === "display"
                    Column { anchors.verticalCenter: parent.verticalCenter; spacing: 2
                        Text { text: page.t["settings.language"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Text { text: page.t["settings.languageDesc"]; color: page.c.sub; font.pixelSize: 10 }
                    }
                    BSegment {
                        anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                        options: [{ id: "ja", label: "日本語" }, { id: "en", label: "English" }]
                        value: settings.language
                        onPicked: settings.setLanguage(id)
                    }
                }
                Rectangle { width: form.width; height: 1; color: page.c.border; visible: page.section === "display" }
                Item {
                    width: form.width; height: 78; visible: page.section === "display"
                    Column { anchors.top: parent.top; anchors.topMargin: 12; spacing: 2
                        Text { text: page.t["settings.accent"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Text { text: page.t["settings.accentDesc"]; color: page.c.sub; font.pixelSize: 10 }
                    }
                    Row {
                        anchors.right: parent.right; anchors.top: parent.top; anchors.topMargin: 16; spacing: 8
                        Repeater {
                            model: settings.accentOptions
                            delegate: Item {
                                width: 26; height: 26
                                Rectangle {
                                    anchors.fill: parent; radius: 4
                                    color: modelData.color
                                    border.width: settings.accent === modelData.id ? 2 : 1
                                    border.color: settings.accent === modelData.id ? page.c.text : page.c.border
                                }
                                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: settings.setAccent(modelData.id) }
                            }
                        }
                    }
                }
                Rectangle { width: form.width; height: 1; color: page.c.border; visible: page.section === "display" }
                Item {
                    width: form.width; height: 78; visible: page.section === "display"
                    Column { anchors.top: parent.top; anchors.topMargin: 12; spacing: 2
                        Text { text: page.t["settings.bg"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Text { text: page.t["settings.bgDesc"]; color: page.c.sub; font.pixelSize: 10 }
                    }
                    Row {
                        anchors.right: parent.right; anchors.top: parent.top; anchors.topMargin: 16; spacing: 8
                        Repeater {
                            model: settings.backgroundOptions
                            delegate: Item {
                                width: 72; height: 26
                                Rectangle {
                                    anchors.fill: parent; radius: 4
                                    color: modelData.bg
                                    border.width: settings.background === modelData.id ? 2 : 1
                                    border.color: settings.background === modelData.id ? page.c.text : page.c.border
                                }
                                Text { x: 4; width: parent.width - 8; anchors.verticalCenter: parent.verticalCenter; text: modelData.label; color: modelData.text; font.pixelSize: 8; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight }
                                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: settings.setBackground(modelData.id) }
                            }
                        }
                    }
                }

                // ---- Capture -------------------------------------------------
                Item {
                    width: form.width; height: 44; visible: page.section === "capture"
                    Text { anchors.verticalCenter: parent.verticalCenter; text: page.t["settings.section.capture"]; color: page.c.text; font.pixelSize: 15; font.weight: Font.DemiBold }
                }
                Item {
                    width: form.width; height: 64; visible: page.section === "capture"
                    Column { anchors.verticalCenter: parent.verticalCenter; spacing: 2
                        Text { text: page.t["settings.backend"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Text { text: page.t["settings.backendDesc"]; color: page.c.sub; font.pixelSize: 10; width: form.width - 260; wrapMode: Text.Wrap }
                    }
                    BSegment {
                        anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                        options: [
                            { id: "auto", label: page.t["backend.auto"] },
                            { id: "presentmon", label: page.t["backend.presentmon"] },
                            { id: "rtss", label: page.t["backend.rtss"] }
                        ]
                        value: settings.captureBackend
                        onPicked: settings.setCaptureBackend(id)
                    }
                }
                Column {
                    width: form.width
                    visible: page.section === "capture" && settings.captureBackend !== "presentmon" && !capture.rtssAvailable
                    spacing: 4
                    Text {
                        width: parent.width
                        text: page.t["rtss.help"]
                        color: page.c.sub
                        font.pixelSize: 10
                        wrapMode: Text.Wrap
                    }
                    Row {
                        spacing: 8
                        BButton {
                            visible: capture.rtssInstalled
                            implicitWidth: 130; implicitHeight: 28; primary: false
                            label: page.t["rtss.launch"]
                            onClicked: capture.launchRtss()
                        }
                        BButton {
                            visible: !capture.rtssInstalled
                            implicitWidth: 160; implicitHeight: 28; primary: false
                            label: page.t["rtss.download"]
                            onClicked: capture.openRtssDownload()
                        }
                    }
                }
                Rectangle { width: form.width; height: 1; color: page.c.border; visible: page.section === "capture" }
                Item {
                    width: form.width; height: 126; visible: page.section === "capture"
                    Column { anchors.top: parent.top; anchors.topMargin: 10; spacing: 2
                        Text { text: page.t["settings.preset"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Text { text: page.t["settings.presetDesc"]; color: page.c.sub; font.pixelSize: 10 }
                    }
                    BSegment {
                        anchors.right: parent.right; anchors.top: parent.top; anchors.topMargin: 10
                        options: [
                            { id: "standard", label: page.t["preset.standard"] },
                            { id: "compatibility", label: page.t["preset.compat"] },
                            { id: "stutter_light", label: page.t["preset.wpr"] }
                        ]
                        value: settings.preset
                        onPicked: settings.setPreset(id)
                    }
                    Text {
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.topMargin: 58
                        text: page.t["presetDesc." + settings.preset]
                        color: settings.preset === "stutter_light" ? page.c.warn : page.c.sub
                        font.family: page.uiFont
                        font.pixelSize: 10
                        wrapMode: Text.Wrap
                    }
                }
                Rectangle { width: form.width; height: 1; color: page.c.border; visible: page.section === "capture" }
                Item {
                    width: form.width; height: 58; visible: page.section === "capture"
                    Column { anchors.verticalCenter: parent.verticalCenter; spacing: 2
                        Text { text: page.t["settings.fg"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Text { text: page.t["settings.fgDesc"]; color: page.c.sub; font.pixelSize: 10 }
                    }
                    BSegment {
                        anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                        options: [
                            { id: "unknown", label: page.t["fg.unknown"] },
                            { id: "on", label: page.t["fg.present"] },
                            { id: "off", label: page.t["fg.absent"] }
                        ]
                        value: settings.frameGeneration
                        onPicked: settings.setFrameGeneration(id)
                    }
                }
                Rectangle { width: form.width; height: 1; color: page.c.border; visible: page.section === "capture" }
                Item {
                    width: form.width; height: 58; visible: page.section === "capture"
                    Column { anchors.verticalCenter: parent.verticalCenter; spacing: 2
                        Text { text: page.t["settings.trimEdges"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Text { text: page.t["settings.trimEdgesDesc"]; color: page.c.sub; font.pixelSize: 10 }
                    }
                    BSwitch { anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; checked: settings.trimEdges; onToggled: settings.setTrimEdges(checked) }
                }
                Rectangle { width: form.width; height: 1; color: page.c.border; visible: page.section === "capture" }
                Item {
                    width: form.width; height: 58; visible: page.section === "capture"
                    Column { anchors.verticalCenter: parent.verticalCenter; spacing: 2
                        Text { text: page.t["settings.autoOpen"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Text { text: page.t["settings.autoOpenDesc"]; color: page.c.sub; font.pixelSize: 10 }
                    }
                    BSwitch { anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; checked: settings.autoOpenResults; onToggled: settings.setAutoOpenResults(checked) }
                }

                // ---- Hotkeys -------------------------------------------------
                Item {
                    width: form.width; height: 44; visible: page.section === "hotkey"
                    Text { anchors.verticalCenter: parent.verticalCenter; text: page.t["settings.section.hotkey"]; color: page.c.text; font.pixelSize: 15; font.weight: Font.DemiBold }
                }
                Item {
                    width: form.width; height: 64; visible: page.section === "hotkey"
                    Column { anchors.verticalCenter: parent.verticalCenter; spacing: 2
                        Text { text: page.t["settings.start"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Text { text: page.capturing ? page.t["hotkey.wait"] : (page.captureError || page.t["settings.startDesc"]); color: page.captureError ? page.c.error : page.c.sub; font.pixelSize: 10 }
                    }
                    Row {
                        anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; spacing: 8
                        BKeys { labels: page.capturing ? [] : settings.startHotkeyLabel.split(" + ") }
                        BButton {
                            objectName: "bChangeHotkey"
                            implicitWidth: 72; implicitHeight: 30; primary: false
                            label: page.capturing ? page.t["settings.cancel"] : page.t["settings.edit"]
                            onClicked: page.capturing ? page.cancelHotkey() : page.beginHotkey()
                        }
                    }
                }
                Rectangle { width: form.width; height: 1; color: page.c.border; visible: page.section === "hotkey" }
                Item {
                    width: form.width; height: 54; visible: page.section === "hotkey"
                    Text { anchors.verticalCenter: parent.verticalCenter; text: page.t["settings.startHotkeyEnabled"]; color: page.c.text; font.pixelSize: 12 }
                    BSwitch { anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; checked: settings.startHotkeyEnabled; onToggled: settings.setStartHotkeyEnabled(checked) }
                }
                Rectangle { width: form.width; height: 1; color: page.c.border; visible: page.section === "hotkey" }
                Item {
                    width: form.width; height: 64; visible: page.section === "hotkey"
                    Column { anchors.verticalCenter: parent.verticalCenter; spacing: 2
                        Text { text: page.t["settings.stop"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Text { text: page.t["settings.stopDesc"]; color: page.c.sub; font.pixelSize: 10 }
                    }
                    Row {
                        anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; spacing: 8
                        BKeys { labels: ["Ctrl", "Shift", "F12"] }
                        BSwitch { checked: settings.stopHotkeyEnabled; onToggled: settings.setStopHotkeyEnabled(checked) }
                    }
                }

                // ---- Data ----------------------------------------------------
                Item {
                    width: form.width; height: 44; visible: page.section === "data"
                    Text { anchors.verticalCenter: parent.verticalCenter; text: page.t["settings.section.data"]; color: page.c.text; font.pixelSize: 15; font.weight: Font.DemiBold }
                }
                Item {
                    width: form.width; height: 58; visible: page.section === "data"
                    Column { anchors.verticalCenter: parent.verticalCenter; spacing: 2
                        Text { text: page.t["settings.storage"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        Text { text: "%LOCALAPPDATA%\\PerfLens"; color: page.c.sub; font.pixelSize: 10; font.family: "Consolas" }
                    }
                }
                Rectangle { width: form.width; height: 1; color: page.c.border; visible: page.section === "data" }
                Item {
                    width: form.width; height: 54; visible: page.section === "data"
                    Text { anchors.verticalCenter: parent.verticalCenter; text: page.t["settings.version"]; color: page.c.text; font.pixelSize: 12 }
                    Text { anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; text: settings.version; color: page.c.sub; font.pixelSize: 10; font.family: "Consolas" }
                }
                Rectangle { width: form.width; height: 1; color: page.c.border; visible: page.section === "data" }
                Item {
                    width: form.width; height: 52; visible: page.section === "data"
                    BButton { anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter; implicitWidth: 160; implicitHeight: 30; primary: false; label: page.t["settings.reset"]; onClicked: settings.resetDefaults() }
                    BButton { anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; implicitWidth: 160; implicitHeight: 30; primary: false; label: page.t["nav.measure"]; onClicked: page.measurementRequested() }
                }
                Item { width: 1; height: 16 }
            }
        }
    }

    // Key capture target. It is only focused while the user is editing.
    Item {
        id: keyCatcher
        anchors.fill: parent
        focus: page.capturing
        Keys.onPressed: (event) => {
            if (!page.capturing)
                return;
            if (event.key === Qt.Key_Escape) {
                page.cancelHotkey();
                event.accepted = true;
                return;
            }
            const mods = event.modifiers;
            const parts = [];
            if (mods & Qt.ControlModifier) parts.push("Ctrl");
            if (mods & Qt.ShiftModifier) parts.push("Shift");
            if (mods & Qt.AltModifier) parts.push("Alt");
            const key = event.key;
            if (key === Qt.Key_Control || key === Qt.Key_Shift || key === Qt.Key_Alt)
                return;
            let name = "";
            if (key >= Qt.Key_F1 && key <= Qt.Key_F12)
                name = "F" + (key - Qt.Key_F1 + 1);
            else if (key >= Qt.Key_A && key <= Qt.Key_Z)
                name = String.fromCharCode(key);
            else if (key >= Qt.Key_0 && key <= Qt.Key_9)
                name = String.fromCharCode(key);
            else
                return;
            parts.push(name);
            if (parts.length < 3) {
                page.captureError = page.t["hotkey.needMod"];
                return;
            }
            const combo = parts.join("+").toLowerCase();
            if (settings.setStartHotkey(combo)) {
                page.capturing = false;
                page.captureError = "";
            } else {
                page.captureError = page.t["hotkey.duplicate"];
            }
            event.accepted = true;
        }
    }
}
