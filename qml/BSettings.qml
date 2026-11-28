import QtQuick

// B4: settings, including language, palette, capture defaults and hotkeys.
Item {
    id: page

    objectName: "bSettingsPage"
    anchors.fill: parent

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    property bool capturing: false
    property string captureError: ""

    onCapturingChanged: {
        if (capturing)
            keyCatcher.forceActiveFocus();
    }

    function keyName(event) {
        const key = event.key;
        if (key >= Qt.Key_F1 && key <= Qt.Key_F24)
            return "F" + (key - Qt.Key_F1 + 1);
        if (key >= Qt.Key_A && key <= Qt.Key_Z)
            return String.fromCharCode(key);
        if (key >= Qt.Key_0 && key <= Qt.Key_9)
            return String.fromCharCode(key);
        if (key === Qt.Key_Space) return "Space";
        if (key === Qt.Key_Tab) return "Tab";
        if (key === Qt.Key_Insert) return "Insert";
        if (key === Qt.Key_Delete) return "Delete";
        if (key === Qt.Key_Home) return "Home";
        if (key === Qt.Key_End) return "End";
        if (key === Qt.Key_PageUp) return "PageUp";
        if (key === Qt.Key_PageDown) return "PageDown";
        if (key === Qt.Key_Left) return "Left";
        if (key === Qt.Key_Right) return "Right";
        if (key === Qt.Key_Up) return "Up";
        if (key === Qt.Key_Down) return "Down";
        return "";
    }

    Item {
        id: keyCatcher
        anchors.fill: parent
        focus: page.capturing
        Keys.onPressed: (event) => {
            event.accepted = true;
            if (event.key === Qt.Key_Escape) {
                page.capturing = false;
                page.captureError = "";
                return;
            }
            if (event.key === Qt.Key_Control || event.key === Qt.Key_Shift
                    || event.key === Qt.Key_Alt || event.key === Qt.Key_Meta)
                return;
            const parts = [];
            if (event.modifiers & Qt.ControlModifier) parts.push("Ctrl");
            if (event.modifiers & Qt.ShiftModifier) parts.push("Shift");
            if (event.modifiers & Qt.AltModifier) parts.push("Alt");
            if (event.modifiers & Qt.MetaModifier) parts.push("Win");
            if (parts.length === 0) {
                page.captureError = page.t["hotkey.needMod"];
                return;
            }
            const name = page.keyName(event);
            if (name === "")
                return;
            const combo = parts.concat([name]).join("+");
            if (combo.toLowerCase() === "ctrl+shift+f12") {
                page.captureError = page.t["hotkey.duplicate"];
                return;
            }
            if (settings.setStartHotkey(combo)) {
                page.capturing = false;
                page.captureError = "";
            } else {
                page.captureError = page.t["hotkey.needMod"];
            }
        }
    }

    Flickable {
        id: settingsScroll
        objectName: "bSettingsScroll"
        anchors.fill: parent
        contentHeight: column.height + 64
        clip: true

        Column {
            id: column
            width: Math.min(1200, page.width - 64)
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: 24
            spacing: 12

            Text {
                text: page.t["settings.title"]
                color: page.c.text
                font.pixelSize: 32
                font.weight: Font.Bold
            }
            Text {
                text: page.t["settings.sub"]
                color: page.c.sub
                font.pixelSize: 14
            }

            Rectangle {
                width: parent.width
                height: settingsColumn.height + 48
                radius: 12
                color: page.c.surface
                border.width: 1
                border.color: page.c.border

                Column {
                    id: settingsColumn
                    width: parent.width - 48
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.top: parent.top
                    anchors.topMargin: 24
                    spacing: 0

                    // ---- Language -------------------------------------------------
                    Text {
                        text: page.t["group.general"]
                        color: page.c.text
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        topPadding: 8
                        bottomPadding: 4
                    }
                    Item {
                        width: parent.width
                        height: 64
                        Column {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                text: page.t["settings.language"]
                                color: page.c.text
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                text: page.t["settings.languageDesc"]
                                color: page.c.sub
                                font.pixelSize: 12
                            }
                        }
                        BSegment {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            options: [{ id: "ja", label: "日本語" }, { id: "en", label: "English" }]
                            value: settings.language
                            onPicked: settings.setLanguage(id)
                        }
                    }
                    Rectangle { width: parent.width; height: 1; color: page.c.border }

                    // ---- Appearance -----------------------------------------------
                    Text {
                        text: page.t["group.color"]
                        color: page.c.text
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        topPadding: 16
                        bottomPadding: 4
                    }
                    Text {
                        text: page.t["settings.accent"]
                        color: page.c.text
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                    }
                    Text {
                        text: page.t["settings.accentDesc"]
                        color: page.c.sub
                        font.pixelSize: 12
                    }
                    Item {
                        width: parent.width
                        height: 64
                        Row {
                            spacing: 16
                            Repeater {
                                model: settings.accentOptions
                                delegate: Item {
                                    width: 40
                                    height: 64
                                    Rectangle {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        y: 6
                                        width: 34
                                        height: 34
                                        radius: 17
                                        color: "transparent"
                                        border.width: 2
                                        border.color: settings.accent === modelData.id ? page.c.text : "transparent"
                                        Rectangle {
                                            anchors.centerIn: parent
                                            width: 26
                                            height: 26
                                            radius: 13
                                            color: modelData.color
                                            border.width: 1
                                            border.color: page.c.border
                                        }
                                    }
                                    Text {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        anchors.bottom: parent.bottom
                                        text: modelData.label
                                        color: settings.accent === modelData.id ? page.c.text : page.c.sub
                                        font.pixelSize: 12
                                        font.weight: settings.accent === modelData.id ? Font.DemiBold : Font.Normal
                                    }
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: settings.setAccent(modelData.id)
                                    }
                                }
                            }
                        }
                    }

                    Text {
                        text: page.t["settings.bg"]
                        color: page.c.text
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        topPadding: 8
                    }
                    Text {
                        text: page.t["settings.bgDesc"]
                        color: page.c.sub
                        font.pixelSize: 12
                    }
                    Item {
                        width: parent.width
                        height: 64
                        Row {
                            spacing: 16
                            Repeater {
                                model: settings.backgroundOptions
                                delegate: Item {
                                    id: bgSwatch
                                    width: Math.max(48, bgLabel.implicitWidth + 12)
                                    height: 64
                                    Rectangle {
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        y: 6
                                        width: 40
                                        height: 30
                                        radius: 8
                                        color: modelData.bg
                                        border.width: 2
                                        border.color: settings.background === modelData.id ? page.c.text : page.c.border
                                        Rectangle {
                                            x: 8
                                            y: 6
                                            width: 22
                                            height: 18
                                            radius: 3
                                            color: modelData.surface
                                            border.width: 1
                                            border.color: page.c.border
                                        }
                                    }
                                    Text {
                                        id: bgLabel
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        anchors.bottom: parent.bottom
                                        text: modelData.label
                                        color: settings.background === modelData.id ? page.c.text : page.c.sub
                                        font.pixelSize: 12
                                        font.weight: settings.background === modelData.id ? Font.DemiBold : Font.Normal
                                    }
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: settings.setBackground(modelData.id)
                                    }
                                }
                            }
                        }
                    }
                    Rectangle { width: parent.width; height: 1; color: page.c.border; }

                    // ---- Measurement ----------------------------------------------
                    Text {
                        text: page.t["group.measure"]
                        color: page.c.text
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        topPadding: 16
                        bottomPadding: 4
                    }
                    Item {
                        width: parent.width
                        height: 64
                        Column {
                            id: presetText
                            width: parent.width - 240
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                text: page.t["settings.preset"]
                                color: page.c.text
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                text: page.t["settings.presetDesc"]
                                color: page.c.sub
                                font.pixelSize: 12
                                width: parent.width
                                wrapMode: Text.Wrap
                            }
                        }
                        BSegment {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            options: [
                                { id: "standard", label: page.t["preset.standard"] },
                                { id: "compatibility", label: page.t["preset.compat"] },
                                { id: "stutter_light", label: page.t["preset.wpr"] }
                            ]
                            value: settings.preset
                            onPicked: settings.setPreset(id)
                        }
                    }
                    Rectangle { width: parent.width; height: 1; color: page.c.border }
                    Item {
                        width: parent.width
                        height: 64
                        Column {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                text: page.t["settings.fg"]
                                color: page.c.text
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                text: page.t["settings.fgDesc"]
                                color: page.c.sub
                                font.pixelSize: 12
                            }
                        }
                        BSegment {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            options: [
                                { id: "unknown", label: page.t["fg.unknown"] },
                                { id: "on", label: page.t["fg.present"] },
                                { id: "off", label: page.t["fg.absent"] }
                            ]
                            value: settings.frameGeneration
                            onPicked: settings.setFrameGeneration(id)
                        }
                    }
                    Item {
                        width: parent.width
                        height: 64
                        Column {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                text: page.t["settings.trimEdges"]
                                color: page.c.text
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                text: page.t["settings.trimEdgesDesc"]
                                color: page.c.sub
                                font.pixelSize: 12
                                width: parent.width
                                wrapMode: Text.Wrap
                            }
                        }
                        BSwitch {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            checked: settings.trimEdges
                            onToggled: settings.setTrimEdges(checked)
                        }
                    }
                    Item {
                        width: parent.width
                        height: 64
                        Column {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                text: page.t["settings.backend"]
                                color: page.c.text
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                text: page.t["settings.backendDesc"]
                                color: page.c.sub
                                font.pixelSize: 12
                                width: parent.width
                                wrapMode: Text.Wrap
                            }
                        }
                        BSegment {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            options: [
                                { id: "presentmon", label: page.t["backend.presentmon"] },
                                { id: "rtss", label: page.t["backend.rtss"] }
                            ]
                            value: settings.captureBackend
                            onPicked: settings.setCaptureBackend(id)
                        }
                    }
                    Rectangle { width: parent.width; height: 1; color: page.c.border }

                    // ---- Controls --------------------------------------------------
                    Text {
                        text: page.t["group.actions"]
                        color: page.c.text
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        topPadding: 16
                        bottomPadding: 4
                    }
                    Item {
                        width: parent.width
                        height: 64
                        Column {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                text: page.t["settings.stop"]
                                color: page.c.text
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                text: page.t["settings.stopDesc"]
                                color: page.c.sub
                                font.pixelSize: 12
                            }
                        }
                        Row {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 16
                            BKeys { labels: ["Ctrl", "Shift", "F12"] }
                            BSwitch {
                                checked: settings.stopHotkeyEnabled
                                onToggled: settings.setStopHotkeyEnabled(checked)
                            }
                        }
                    }
                    Rectangle { width: parent.width; height: 1; color: page.c.border }
                    Item {
                        width: parent.width
                        height: 72
                        Column {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                text: page.t["settings.start"]
                                color: page.c.text
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                text: page.capturing ? page.t["hotkey.wait"] : page.t["settings.startDesc"]
                                color: page.capturing ? page.c.accentText : page.c.sub
                                font.pixelSize: 12
                            }
                            Text {
                                text: page.captureError
                                color: page.c.error
                                font.pixelSize: 12
                                visible: page.captureError !== ""
                            }
                        }
                        Row {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 12
                            BKeys {
                                labels: page.capturing ? [] : settings.startHotkeyLabel.split(" + ")
                                visible: !page.capturing
                            }
                            BButton {
                                objectName: "bChangeHotkey"
                                implicitWidth: 72
                                implicitHeight: 32
                                primary: false
                                label: page.capturing ? page.t["settings.cancel"] : page.t["settings.edit"]
                                onClicked: {
                                    page.capturing = !page.capturing;
                                    page.captureError = "";
                                }
                            }
                        }
                    }
                    Rectangle { width: parent.width; height: 1; color: page.c.border }
                    Item {
                        width: parent.width
                        height: 64
                        Column {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                text: page.t["settings.autoOpen"]
                                color: page.c.text
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                text: page.t["settings.autoOpenDesc"]
                                color: page.c.sub
                                font.pixelSize: 12
                            }
                        }
                        BSwitch {
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            checked: settings.autoOpenResults
                            onToggled: settings.setAutoOpenResults(checked)
                        }
                    }
                    Rectangle { width: parent.width; height: 1; color: page.c.border }

                    // ---- Data ------------------------------------------------------
                    Text {
                        text: page.t["group.data"]
                        color: page.c.text
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        topPadding: 16
                        bottomPadding: 4
                    }
                    Item {
                        width: parent.width
                        height: 56
                        Column {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                text: page.t["settings.storage"]
                                color: page.c.text
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                text: "%LOCALAPPDATA%\\PerfLens\\sessions"
                                color: page.c.sub
                                font.pixelSize: 12
                            }
                        }
                    }
                    Rectangle { width: parent.width; height: 1; color: page.c.border }
                    Item {
                        width: parent.width
                        height: 56
                        Column {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                text: page.t["settings.version"]
                                color: page.c.text
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                text: "0.2.0"
                                color: page.c.sub
                                font.pixelSize: 12
                            }
                        }
                    }
                }
            }

            Text {
                text: page.t["settings.reset"]
                color: page.c.accentText
                font.pixelSize: 12
                anchors.right: parent.right
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: settings.resetDefaults()
                }
            }
        }
    }
}
