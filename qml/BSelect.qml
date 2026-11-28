import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs

// B1: command-palette style game selection.
Item {
    id: page

    anchors.fill: parent
    signal resultsRequested()
    signal settingsRequested()

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    property string searchText: ""

    function matches(label) {
        if (page.searchText === "")
            return true;
        return String(label).toLowerCase().indexOf(page.searchText.toLowerCase()) >= 0;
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

    Component.onCompleted: {
        games.refresh();
        applyDefaults();
    }

    Connections {
        target: games
        function onStateChanged() {
            if (games.selected_row < 0 && list.count > 0)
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

    Column {
        width: Math.min(1440, page.width - 64)
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        anchors.topMargin: 32
        spacing: 16

        Rectangle {
            id: adminBanner
            width: parent.width
            height: visible ? adminText.height + 32 : 0
            visible: (settings.captureBackend !== "rtss" && !capture.elevated)
                     || capture.state === "error"
                     || (settings.captureBackend === "rtss" && !capture.rtssAvailable)
            radius: 10
            color: page.c.surface
            border.width: 1
            border.color: page.c.error

            Column {
                id: adminText
                x: 16
                y: 16
                width: parent.width - 32
                spacing: 6

                Text {
                    width: parent.width
                    text: capture.state === "error"
                          ? page.t["admin.error"]
                          : (settings.captureBackend === "rtss" && !capture.rtssAvailable
                             ? page.t["rtss.unavailable"] : page.t["admin.required"])
                    color: page.c.error
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    wrapMode: Text.Wrap
                }
                Text {
                    width: parent.width
                    visible: capture.state === "error" && capture.message !== ""
                    text: capture.message
                    color: page.c.text
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
                Text {
                    width: parent.width
                    visible: capture.state === "error"
                    text: page.t["admin.anticheat"]
                    color: page.c.sub
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
                BButton {
                    visible: !capture.elevated && settings.captureBackend !== "rtss"
                    implicitWidth: 220
                    implicitHeight: 36
                    primary: false
                    label: page.t["admin.relaunch"]
                    onClicked: capture.relaunchAsAdministrator()
                }
            }
        }

        Rectangle {
            id: panel
            width: parent.width
            height: 56 + list.height + 64
            radius: 12
            color: page.c.surface
            border.width: 1
            border.color: page.c.border

            Item {
                id: searchRow
                width: parent.width
                height: 56

                TextField {
                    id: search
                    anchors.fill: parent
                    anchors.leftMargin: 20
                    anchors.rightMargin: 20
                    placeholderText: page.t["search.placeholder"]
                    color: page.c.text
                    font.pixelSize: 14
                    background: Item {}
                    palette.text: page.c.text
                    palette.placeholderText: page.c.sub
                    onTextChanged: page.searchText = text
                }
                Text {
                    anchors.right: parent.right
                    anchors.rightMargin: 20
                    anchors.verticalCenter: parent.verticalCenter
                    text: "/"
                    color: page.c.sub
                    font.pixelSize: 12
                }
                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: 1
                    color: page.c.border
                }
            }

            ListView {
                id: list
                anchors.top: searchRow.bottom
                width: parent.width
                height: Math.min(
                    Math.max(4, Math.min(9, Math.floor((page.height - 420) / 52))),
                    count
                ) * 52
                model: games
                clip: true

                delegate: Item {
                    width: list.width
                    height: page.matches(model.gameLabel) ? 52 : 0
                    visible: height > 0

                    Rectangle {
                        anchors.fill: parent
                        color: games.selected_row === index ? page.c.accentSoft : "transparent"
                    }
                    Text {
                        anchors.left: parent.left
                        anchors.leftMargin: 20
                        anchors.verticalCenter: parent.verticalCenter
                        text: model.gameLabel
                        color: page.c.text
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                    }
                    Text {
                        anchors.right: parent.right
                        anchors.rightMargin: 20
                        anchors.verticalCenter: parent.verticalCenter
                        text: games.selected_row === index ? "Enter" : ""
                        color: page.c.accentText
                        font.pixelSize: 12
                    }
                    Rectangle {
                        anchors.bottom: parent.bottom
                        width: parent.width
                        height: 1
                        color: page.c.border
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: games.select(index)
                    }
                }

                Text {
                    anchors.centerIn: parent
                    width: parent.width - 40
                    horizontalAlignment: Text.AlignHCenter
                    text: games.status
                    color: page.c.sub
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                    visible: list.count === 0
                }
            }

            Item {
                id: panelFoot
                anchors.top: list.bottom
                width: parent.width
                height: 64

                Text {
                    anchors.left: parent.left
                    anchors.leftMargin: 20
                    anchors.verticalCenter: parent.verticalCenter
                    text: page.t["panel.keys"]
                    color: page.c.sub
                    font.pixelSize: 12
                }
                BButton {
                    objectName: "bStartButton"
                    anchors.right: parent.right
                    anchors.rightMargin: 20
                    anchors.verticalCenter: parent.verticalCenter
                    implicitWidth: 170
                    implicitHeight: 40
                    label: page.t["start.cta"]
                    enabled: capture.can_start && games.selected_label !== ""
                    onClicked: capture.start()
                }
            }
        }

        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            text: (settings.startHotkeyEnabled
                   ? page.t["hint.start"] + " " + settings.startHotkeyLabel : "")
                  + (settings.stopHotkeyEnabled ? page.t["hint.stop"] : "")
                  + ((typeof hotkeys !== "undefined" && hotkeys.enabled && !hotkeys.active)
                     ? " " + page.t["hotkey.startUnavailable"] : "")
            color: page.c.sub
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }

        Item {
            width: parent.width
            height: 40

            Text {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                text: page.t["defaults"] + " ・ "
                      + page.t["settings.backend"] + ": "
                      + page.t["backend." + settings.captureBackend]
                color: page.c.sub
                font.pixelSize: 12
            }
            Row {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 20

                BButton {
                    objectName: "bShowResultsButton"
                    visible: results.ready
                    implicitWidth: 150
                    implicitHeight: 36
                    primary: false
                    label: page.t["results.open"]
                    onClicked: page.resultsRequested()
                }
                Text {
                    text: page.t["link.sample"]
                    color: page.c.accentText
                    font.pixelSize: 12
                    anchors.verticalCenter: parent.verticalCenter
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            results.open_sample();
                            page.resultsRequested();
                        }
                    }
                }
                Text {
                    text: page.t["link.settings"]
                    color: page.c.accentText
                    font.pixelSize: 12
                    anchors.verticalCenter: parent.verticalCenter
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: page.settingsRequested()
                    }
                }
                BButton {
                    objectName: "bOpenCsvButton"
                    implicitWidth: 170
                    implicitHeight: 36
                    primary: false
                    label: page.t["link.csv"]
                    onClicked: csvDialog.open()
                }
            }
        }
    }

    DropArea {
        id: csvDrop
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
        visible: csvDrop.containsDrag
        color: "#99000000"

        Text {
            anchors.centerIn: parent
            text: page.t["csv.drop"]
            color: "white"
            font.pixelSize: 20
            font.weight: Font.DemiBold
        }
    }
}
