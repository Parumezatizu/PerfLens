import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs

// Selection workbench: a dense process table with a context inspector.
Item {
    id: page

    anchors.fill: parent
    signal resultsRequested()
    signal settingsRequested()

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    property string searchText: ""
    readonly property int exeWidth: Math.min(210, Math.max(110, tableArea.width * 0.32))
    readonly property int pidWidth: 64

    function matches(label, exe) {
        if (page.searchText === "")
            return true;
        const needle = page.searchText.toLowerCase();
        return String(label).toLowerCase().indexOf(needle) >= 0
               || String(exe).toLowerCase().indexOf(needle) >= 0;
    }

    function presetIndex() {
        const presets = capture.presets;
        for (let index = 0; index < presets.length; index += 1) {
            if (presets[index].id === settings.preset)
                return index;
        }
        return 0;
    }

    function frameGenerationIndex() {
        const ids = ["unknown", "on", "off"];
        const index = ids.indexOf(settings.frameGeneration);
        return index < 0 ? 0 : index;
    }

    function applyDefaults() {
        capture.setPreset(presetIndex());
        capture.setFrameGeneration(frameGenerationIndex());
    }

    function startSelected() {
        if (capture.can_start && games.selected_label !== "")
            capture.start();
    }

    Component.onCompleted: {
        games.refresh();
        applyDefaults();
    }

    Connections {
        target: games
        function onStateChanged() {
            if (games.selected_row < 0 && table.count > 0)
                games.select(0);
        }
    }

    Connections {
        target: settings
        function onChanged() {
            if (capture.state === "idle" || capture.state === "done" || capture.state === "error")
                page.applyDefaults();
        }
    }

    FileDialog {
        id: csvDialog
        title: page.t["link.csv"]
        nameFilters: ["CSV (*.csv)"]
        onAccepted: {
            results.open_csv(selectedFile);
            page.resultsRequested();
        }
    }

    Row {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 16

        // ---- Table pane ---------------------------------------------------
        Item {
            id: tableArea
            width: parent.width - inspector.width - 16
            height: parent.height

            Row {
                id: tableToolbar
                width: parent.width
                height: 40
                spacing: 8

                Rectangle {
                    width: Math.max(180, tableArea.width - 200)
                    height: 36
                    radius: 4
                    color: page.c.surface
                    border.width: 1
                    border.color: page.c.border
                    TextField {
                        id: search
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 12
                        placeholderText: page.t["select.search"]
                        color: page.c.text
                        font.family: "Yu Gothic UI"
                        font.pixelSize: 12
                        background: Item {}
                        palette.text: page.c.text
                        palette.placeholderText: page.c.sub
                        onTextChanged: page.searchText = text
                    }
                }
                BButton {
                    implicitWidth: 80
                    implicitHeight: 36
                    primary: false
                    label: page.t["select.refresh"]
                    enabled: games.can_refresh
                    onClicked: games.refresh()
                }
                Text {
                    width: Math.max(60, parent.width - search.width - 100)
                    anchors.verticalCenter: parent.verticalCenter
                    text: games.status
                    color: page.c.sub
                    font.family: "Yu Gothic UI"
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
            }

            Item {
                id: tableHeader
                anchors.top: tableToolbar.bottom
                anchors.topMargin: 8
                width: parent.width
                height: 30
                Text { x: 12; anchors.verticalCenter: parent.verticalCenter; text: page.t["select.name"]; color: page.c.sub; font.pixelSize: 11; font.weight: Font.DemiBold }
                Text { x: parent.width - page.exeWidth - page.pidWidth - 8; width: page.exeWidth; anchors.verticalCenter: parent.verticalCenter; text: page.t["select.exe"]; color: page.c.sub; font.pixelSize: 11; font.weight: Font.DemiBold; elide: Text.ElideRight }
                Text { x: parent.width - page.pidWidth - 8; width: page.pidWidth; anchors.verticalCenter: parent.verticalCenter; text: page.t["select.pid"]; color: page.c.sub; font.pixelSize: 11; font.weight: Font.DemiBold }
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: page.c.border }
            }

            ListView {
                id: table
                objectName: "bGameTable"
                anchors.top: tableHeader.bottom
                anchors.bottom: parent.bottom
                width: parent.width
                clip: true
                focus: true
                model: games
                boundsBehavior: Flickable.StopAtBounds

                Keys.onDownPressed: {
                    if (table.currentIndex < table.count - 1) {
                        table.currentIndex += 1;
                        games.select(table.currentIndex);
                    }
                }
                Keys.onUpPressed: {
                    if (table.currentIndex > 0) {
                        table.currentIndex -= 1;
                        games.select(table.currentIndex);
                    }
                }
                Keys.onReturnPressed: page.startSelected()
                Keys.onEnterPressed: page.startSelected()

                delegate: Item {
                    width: table.width
                    height: page.matches(model.gameLabel, model.exeName) ? 38 : 0
                    visible: height > 0

                    Rectangle {
                        anchors.fill: parent
                        color: games.selected_row === index ? page.c.accentSoft
                               : (rowArea.containsMouse ? page.c.hover : "transparent")
                    }
                    Rectangle {
                        visible: games.selected_row === index
                        width: 2
                        height: parent.height
                        color: page.c.accent
                    }
                    Text {
                        x: 12
                        width: parent.width - page.exeWidth - page.pidWidth - 32
                        anchors.verticalCenter: parent.verticalCenter
                        text: model.gameLabel
                        color: page.c.text
                        font.family: "Yu Gothic UI"
                        font.pixelSize: 13
                        font.weight: games.selected_row === index ? Font.DemiBold : Font.Normal
                        elide: Text.ElideRight
                    }
                    Text {
                        x: parent.width - page.exeWidth - page.pidWidth - 8
                        width: page.exeWidth
                        anchors.verticalCenter: parent.verticalCenter
                        text: model.exeName
                        color: page.c.sub
                        font.family: "Consolas"
                        font.pixelSize: 11
                        elide: Text.ElideRight
                    }
                    Text {
                        x: parent.width - page.pidWidth - 8
                        width: page.pidWidth
                        anchors.verticalCenter: parent.verticalCenter
                        text: String(model.processId)
                        color: page.c.sub
                        font.family: "Consolas"
                        font.pixelSize: 11
                    }
                    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: page.c.border; opacity: 0.5 }
                    MouseArea {
                        id: rowArea
                        anchors.fill: parent
                        hoverEnabled: true
                        onClicked: {
                            table.currentIndex = index;
                            games.select(index);
                        }
                        onDoubleClicked: page.startSelected()
                    }
                }
                Text {
                    anchors.centerIn: parent
                    width: parent.width - 32
                    text: games.status
                    color: page.c.sub
                    font.pixelSize: 12
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    visible: table.count === 0
                }
            }
        }

        // ---- Inspector ----------------------------------------------------
        Rectangle {
            id: inspector
            width: Math.min(340, Math.max(280, parent.width * 0.34))
            height: parent.height
            color: page.c.surface
            radius: 4
            border.width: 1
            border.color: page.c.border

            Column {
                id: inspectorRoot
                anchors.fill: parent
                anchors.margins: 16
                spacing: 8

                Text {
                    text: page.t["select.inspector"]
                    color: page.c.sub
                    font.pixelSize: 10
                    font.weight: Font.DemiBold
                    font.letterSpacing: 1
                }
                Text {
                    width: parent.width
                    text: games.selected_label || page.t["select.noSelection"]
                    color: page.c.text
                    font.pixelSize: 17
                    font.weight: Font.DemiBold
                    wrapMode: Text.Wrap
                }
                Text {
                    width: parent.width
                    text: games.selected_exe
                          + (games.selected_pid ? "  ·  PID " + games.selected_pid : "")
                    color: page.c.sub
                    font.family: "Consolas"
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
                Rectangle { width: parent.width; height: 1; color: page.c.border }

                Flickable {
                    id: controlsScroll
                    width: parent.width
                    height: Math.max(120, inspectorRoot.height - 232)
                    contentHeight: controls.height
                    clip: true
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                    Column {
                        id: controls
                        width: parent.width
                        spacing: 8

                        Text { text: page.t["settings.backend"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        BSegment {
                            width: parent.width
                            options: [
                                { id: "auto", label: page.t["backend.auto"] },
                                { id: "presentmon", label: page.t["backend.presentmon"] },
                                { id: "rtss", label: page.t["backend.rtss"] }
                            ]
                            value: settings.captureBackend
                            onPicked: settings.setCaptureBackend(id)
                        }
                        Text {
                            width: parent.width
                            text: page.t["settings.backendDesc"]
                            color: page.c.sub
                            font.pixelSize: 10
                            wrapMode: Text.Wrap
                        }
                        Column {
                            width: parent.width
                            spacing: 4
                            visible: settings.captureBackend !== "presentmon" && !capture.rtssAvailable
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
                                    implicitWidth: 130
                                    implicitHeight: 28
                                    primary: false
                                    label: page.t["rtss.launch"]
                                    onClicked: capture.launchRtss()
                                }
                                BButton {
                                    visible: !capture.rtssInstalled
                                    implicitWidth: 160
                                    implicitHeight: 28
                                    primary: false
                                    label: page.t["rtss.download"]
                                    onClicked: capture.openRtssDownload()
                                }
                            }
                        }
                        Rectangle { width: parent.width; height: 1; color: page.c.border }
                        Text { text: page.t["settings.preset"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        BSegment {
                            width: parent.width
                            options: [
                                { id: "standard", label: page.t["preset.standard"] },
                                { id: "compatibility", label: page.t["preset.compat"] },
                                { id: "stutter_light", label: page.t["preset.wpr"] }
                            ]
                            value: settings.preset
                            onPicked: settings.setPreset(id)
                        }
                        Text {
                            width: parent.width
                            text: page.t["presetDesc." + settings.preset]
                            color: settings.preset === "stutter_light" ? page.c.warn : page.c.sub
                            font.pixelSize: 10
                            wrapMode: Text.Wrap
                        }
                        Text { text: page.t["settings.fg"]; color: page.c.text; font.pixelSize: 12; font.weight: Font.DemiBold }
                        BSegment {
                            width: parent.width
                            options: [
                                { id: "unknown", label: page.t["fg.unknown"] },
                                { id: "on", label: page.t["fg.present"] },
                                { id: "off", label: page.t["fg.absent"] }
                            ]
                            value: settings.frameGeneration
                            onPicked: settings.setFrameGeneration(id)
                        }
                        Row {
                            width: parent.width
                            Text { anchors.verticalCenter: parent.verticalCenter; text: page.t["settings.trimEdges"]; color: page.c.text; font.pixelSize: 12 }
                            Item { width: parent.width - 120; height: 1 }
                            BSwitch { anchors.verticalCenter: parent.verticalCenter; checked: settings.trimEdges; onToggled: settings.setTrimEdges(checked) }
                        }

                        Rectangle {
                            width: parent.width
                            height: warning.height + 16
                            radius: 4
                            color: page.c.bg
                            border.width: 1
                            border.color: page.c.error
                            visible: (capture.effectiveBackend !== "rtss" && !capture.elevated)
                                     || capture.state === "error"
                                     || (capture.effectiveBackend === "rtss" && !capture.rtssAvailable)
                            Column {
                                id: warning
                                x: 8; y: 8; width: parent.width - 16; spacing: 4
                                Text {
                                    width: parent.width
                                    text: capture.state === "error" ? page.t["admin.error"]
                                          : (capture.effectiveBackend === "rtss" && !capture.rtssAvailable
                                             ? page.t["rtss.unavailable"] : page.t["admin.required"])
                                    color: page.c.error
                                    font.pixelSize: 10
                                    wrapMode: Text.Wrap
                                }
                                Text {
                                    width: parent.width
                                    visible: capture.state === "error"
                                    text: capture.message
                                    color: page.c.text
                                    font.pixelSize: 10
                                    wrapMode: Text.Wrap
                                }
                                Text {
                                    width: parent.width
                                    visible: capture.state === "error"
                                    text: page.t["admin.anticheat"]
                                    color: page.c.sub
                                    font.pixelSize: 10
                                    wrapMode: Text.Wrap
                                }
                                BButton {
                                    visible: !capture.elevated && capture.effectiveBackend !== "rtss"
                                    implicitWidth: 160
                                    implicitHeight: 28
                                    primary: false
                                    label: page.t["admin.relaunch"]
                                    onClicked: capture.relaunchAsAdministrator()
                                }
                            }
                        }
                    }
                }

                Column {
                    width: parent.width
                    spacing: 6

                    BButton {
                        objectName: "bStartButton"
                        width: parent.width
                        implicitHeight: 42
                        label: page.t["start.cta"]
                        enabled: capture.can_start && games.selected_label !== ""
                        onClicked: page.startSelected()
                    }
                    Text {
                        width: parent.width
                        text: page.t["hint.start"] + " " + settings.startHotkeyLabel
                              + (settings.stopHotkeyEnabled ? "   " + page.t["hint.stop"] : "")
                        color: page.c.sub
                        font.pixelSize: 10
                        horizontalAlignment: Text.AlignHCenter
                    }
                    Rectangle { width: parent.width; height: 1; color: page.c.border }
                    BButton {
                        objectName: "bOpenCsvButton"
                        width: parent.width
                        implicitHeight: 32
                        primary: false
                        label: page.t["link.csv"]
                        onClicked: csvDialog.open()
                    }
                    Row {
                        width: parent.width
                        Text {
                            width: parent.width / 2
                            text: page.t["link.sample"]
                            color: page.c.accentText
                            font.pixelSize: 11
                            horizontalAlignment: Text.AlignHCenter
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: { results.open_sample(); page.resultsRequested(); } }
                        }
                        Text {
                            width: parent.width / 2
                            text: page.t["link.settings"]
                            color: page.c.accentText
                            font.pixelSize: 11
                            horizontalAlignment: Text.AlignHCenter
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: page.settingsRequested() }
                        }
                    }
                }
            }
        }
    }
    DropArea {
        anchors.fill: parent
        z: 50
        onDropped: {
            if (!drop.hasUrls)
                return;
            for (let index = 0; index < drop.urls.length; index += 1) {
                const url = drop.urls[index];
                if (String(url).toLowerCase().endsWith(".csv")) {
                    results.open_csv(url);
                    page.resultsRequested();
                    return;
                }
            }
        }
    }
    Rectangle {
        anchors.fill: parent
        z: 60
        visible: false
        color: "#99000000"
    }
}
