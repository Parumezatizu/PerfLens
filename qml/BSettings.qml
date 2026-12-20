import QtQuick
import QtQuick.Controls

// Only the selected settings section is instantiated.
Item {
    id: page
    property var controls: null

    objectName: "bSettingsPage"
    anchors.fill: parent
    signal measurementRequested()

    readonly property var c: settings.colors
    readonly property var t: settings.strings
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


    onSectionChanged: {
        cancelHotkey()
        settingsScroll.contentY = 0
    }

    component Heading: Text {
        width: parent.width
        color: page.c.text
        font.pixelSize: 14
        font.weight: Font.DemiBold
        wrapMode: Text.Wrap
    }
    component Detail: Text {
        width: parent.width
        color: page.c.sub
        font.pixelSize: 12
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
    }
    component Divider: Rectangle {
        width: parent.width
        height: 1
        color: page.c.border
    }
    component Swatches: Row {
        id: swatches
        required property bool accent
        width: parent.width
        spacing: 8
        Repeater {
            id: samples
            model: swatches.accent ? settings.accentOptions : settings.backgroundOptions
            delegate: AbstractButton {
                id: swatch
                width: (swatches.width + swatches.spacing) / samples.count - swatches.spacing
                height: 42
                text: modelData.label
                focusPolicy: Qt.StrongFocus
                readonly property bool selected: modelData.id === (swatches.accent ? settings.accent : settings.background)
                Accessible.role: Accessible.RadioButton
                Accessible.checked: selected
                Accessible.name: text
                onClicked: swatches.accent ? settings.setAccent(modelData.id) : settings.setBackground(modelData.id)
                Keys.onReturnPressed: click()
                Keys.onEnterPressed: click()
                background: Rectangle {
                    radius: 6
                    color: swatches.accent ? modelData.color : modelData.bg
                    border.width: swatch.visualFocus ? 3 : swatch.selected ? 2 : 1
                    border.color: swatch.visualFocus ? page.c.accentTextHover : swatch.selected ? page.c.text : page.c.border
                }
                contentItem: Text {
                    text: (swatch.selected ? "✓  " : "") + swatch.text
                    color: swatches.accent ? "#ffffff" : modelData.text
                    font.pixelSize: 12
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                HoverHandler { cursorShape: Qt.PointingHandCursor }
            }
        }
    }

    BSegment {
        id: sections
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(parent.width - 40, 920)
        y: 16
        options: ["display", "capture", "hotkey", "data", "help"].map(
            key => ({id: key, label: page.t["settings.section." + key]}))
        value: page.section
        onPicked: id => page.section = id
    }

    Text {
        id: saveError
        anchors.top: sections.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        width: sections.width
        text: page.controls ? page.controls.settingsError : ""
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.pixelSize: 12
        color: page.c.error
        height: text ? implicitHeight : 0
    }
    Flickable {
        id: settingsScroll
        objectName: "bSettingsScroll"
        anchors.top: saveError.bottom
        anchors.topMargin: 16
        anchors.bottom: back.top
        anchors.bottomMargin: 12
        anchors.horizontalCenter: parent.horizontalCenter
        width: sections.width
        contentHeight: form.height + 12
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: size < 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
        Loader {
            id: form
            width: settingsScroll.width - 12
            focus: true
            sourceComponent: page.section === "capture" ? captureForm
                           : page.section === "hotkey" ? hotkeyForm
                           : page.section === "data" ? dataForm
                           : page.section === "help" ? helpForm : displayForm
        }
    }
    BButton {
        id: back
        objectName: "bBackToMeasure"
        anchors.right: sections.right
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 16
        implicitHeight: 36
        label: page.t["results.back"]
        primary: false
        onClicked: page.measurementRequested()
    }

    Component {
        id: displayForm
        Column {
            spacing: 10
            Heading { text: page.t["settings.language"] }
            BSegment {
                options: [{id: "ja", label: "日本語"}, {id: "en", label: "English"}]
                value: settings.language
                onPicked: id => settings.setLanguage(id)
            }
            Divider {}
            Heading { text: page.t["settings.accent"] }
            Detail { text: page.t["settings.accentDesc"] }
            Swatches { accent: true }
            Divider {}
            Heading { text: page.t["settings.bg"] }
            Detail { text: page.t["settings.bgDesc"] }
            Swatches { accent: false }
        }
    }
    Component {
        id: captureForm
        Column {
            spacing: 10
            Heading { text: page.t["settings.backend"] }
            BSegment {
                width: parent.width
                options: ["auto", "presentmon", "rtss"].map(key => ({id: key, label: page.t["backend." + key]}))
                value: settings.captureBackend
                onPicked: id => settings.setCaptureBackend(id)
            }
            Detail { text: page.t["settings.backendDesc"] }
            Column {
                width: parent.width
                visible: settings.captureBackend === "rtss" && !capture.rtssAvailable
                spacing: 6
                Detail { text: page.t["rtss.help"] }
                BButton {
                    implicitHeight: 34
                    primary: false
                    label: capture.rtssInstalled ? page.t["rtss.launch"] : page.t["rtss.download"]
                    onClicked: capture.rtssInstalled ? capture.launchRtss() : capture.openRtssDownload()
                }
            }
            Divider {}
            Heading { text: page.t["settings.preset"] }
            Detail { text: page.t["settings.presetDesc"] }
            BSegment {
                width: parent.width
                height: 46
                options: [
                    {id: "standard", label: page.t["preset.standard"]},
                    {id: "compatibility", label: page.t["preset.compat"]},
                    {id: "stutter_light", label: page.t["preset.wpr"]}
                ]
                value: settings.preset
                onPicked: id => settings.setPreset(id)
            }
            Detail {
                text: page.t["presetDesc." + settings.preset]
                color: settings.preset === "stutter_light" ? page.c.warn : page.c.sub
            }
            Divider {}
            Item {
                width: parent.width
                height: 48
                Column {
                    width: parent.width - 320
                    Heading { text: page.t["settings.fg"] }
                    Detail { text: page.t["settings.fgDesc"] }
                }
                BSegment {
                    anchors.right: parent.right
                    options: [
                        {id: "unknown", label: page.t["fg.unknown"]},
                        {id: "on", label: page.t["fg.present"]},
                        {id: "off", label: page.t["fg.absent"]}
                    ]
                    value: settings.frameGeneration
                    onPicked: id => settings.setFrameGeneration(id)
                }
            }
            Divider {}
            Item {
                width: parent.width
                height: 48
                Column {
                    width: parent.width - 64
                    Heading { text: page.t["settings.trimEdges"] }
                    Detail { text: page.t["settings.trimEdgesDesc"] }
                }
                BSwitch {
                    objectName: "bTrimEdges"
                    anchors.right: parent.right
                    Accessible.name: page.t["settings.trimEdges"]
                    checked: settings.trimEdges
                    onToggled: settings.setTrimEdges(checked)
                }
            }
            Divider {}
            Item {
                width: parent.width
                height: 48
                Column {
                    width: parent.width - 64
                    Heading { text: page.t["settings.autoOpen"] }
                    Detail { text: page.t["settings.autoOpenDesc"] }
                }
                BSwitch {
                    anchors.right: parent.right
                    Accessible.name: page.t["settings.autoOpen"]
                    checked: settings.autoOpenResults
                    onToggled: settings.setAutoOpenResults(checked)
                }
            }
        }
    }
    Component {
        id: hotkeyForm
        Column {
            spacing: 12
            Heading { text: page.t["settings.start"] }
            Detail {
                text: page.capturing ? page.t["hotkey.wait"] : (page.captureError || page.t["settings.startDesc"])
                color: page.captureError ? page.c.error : page.c.sub
            }
            Row {
                spacing: 12
                BKeys { anchors.verticalCenter: parent.verticalCenter; labels: settings.startHotkeyLabel.split(" + ") }
                BButton {
                    objectName: "bChangeHotkey"
                    implicitWidth: 96
                    implicitHeight: 34
                    primary: false
                    label: page.capturing ? page.t["settings.cancel"] : page.t["settings.edit"]
                    onClicked: page.capturing ? page.cancelHotkey() : page.beginHotkey()
                }
            }
            Item {
                width: parent.width
                height: 36
                Detail { anchors.verticalCenter: parent.verticalCenter; text: page.t["settings.startHotkeyEnabled"] }
                BSwitch {
                    anchors.right: parent.right
                    Accessible.name: page.t["settings.startHotkeyEnabled"]
                    checked: settings.startHotkeyEnabled
                    onToggled: settings.setStartHotkeyEnabled(checked)
                }
            }
            Divider {}
            Heading { text: page.t["settings.stop"] }
            Detail { text: page.t["settings.stopDesc"] }
            Item {
                width: parent.width
                height: 36
                BKeys { anchors.verticalCenter: parent.verticalCenter; labels: page.controls ? page.controls.stopHotkeyLabel.split(" + ") : ["Ctrl", "Shift", "F12"] }
                BSwitch {
                    anchors.right: parent.right
                    Accessible.name: page.t["settings.stop"]
                    checked: settings.stopHotkeyEnabled
                    onToggled: settings.setStopHotkeyEnabled(checked)
                }
            }
        }
    }
    Component {
        id: dataForm
        Column {
            spacing: 12
            Heading { text: page.t["settings.storage"] }
            Detail { text: page.controls ? page.controls.storagePath : "%LOCALAPPDATA%\\PerfLens" }
            Divider {}
            Heading { text: page.t["settings.version"] }
            Detail { text: settings.version }
            Divider {}
            BButton { primary: false; label: page.t["settings.reset"]; onClicked: settings.resetDefaults() }
        }
    }
    Component {
        id: helpForm
        Column {
            spacing: 14
            Heading { text: page.t["nav.measure"] }
            Detail { text: page.controls && page.controls.candidateState === "unsupported" ? page.t["select.offline"] : page.t["help.measure"] }
            Detail { text: page.t["help.import"] }
            Divider {}
            Heading { text: page.t["chart.title"] }
            Detail { text: page.t["help.chart"] }
            Divider {}
            Heading { text: page.t["nav.history"] }
            Detail { text: page.t["help.history"] }
        }
    }

    // Key capture target. It is only focused while the user is editing.
    Item {
        id: keyCatcher
        onActiveFocusChanged: if (!activeFocus && page.capturing) page.cancelHotkey()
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
