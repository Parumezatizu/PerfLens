import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs

Item {
    id: page
    property var controls: null
    anchors.fill: parent
    signal resultsRequested()
    signal settingsRequested()
    readonly property var c: settings.colors
    readonly property var t: settings.strings
    readonly property string candidateState: controls ? controls.candidateState : ""
    readonly property bool offline: candidateState === "unsupported"
    readonly property bool canStart: capture.can_start && games.selected_row >= 0 && !results.busy
    readonly property bool rtss: settings.captureBackend === "rtss"
    readonly property string presetKey: settings.preset === "compatibility" ? "compat"
                                        : settings.preset === "standard" ? "standard" : "wpr"

    function startSelected() {
        if (canStart) capture.start()
    }
    function openCsv(url) {
        if (results.busy) return
        results.open_csv(url)
        page.resultsRequested()
    }
    function chooseCsv() {
        if (results.busy) return
        csvLoader.active = true;
        (csvLoader.item as FileDialog).open()
    }

    Shortcut { sequence: "Ctrl+O"; enabled: page.visible; onActivated: page.chooseCsv() }
    Loader {
        id: csvLoader
        active: false
        sourceComponent: FileDialog {
            title: page.t["link.csv"]
            nameFilters: ["CSV (*.csv)"]
            onAccepted: page.openCsv(selectedFile)
        }
    }

    component ImportActions: Row {
        spacing: 8
        BButton {
            objectName: "bOpenCsvButton"
            width: (parent.width - parent.spacing) / 2
            implicitHeight: page.offline ? 44 : 36
            primary: page.offline
            label: page.t["link.csv"]
            enabled: !results.busy
            onClicked: page.chooseCsv()
        }
        BButton {
            objectName: "bSampleButton"
            width: (parent.width - parent.spacing) / 2
            implicitHeight: page.offline ? 44 : 36
            primary: false
            label: page.t["link.sample"]
            enabled: !results.busy
            onClicked: {
                results.open_sample()
                page.resultsRequested()
            }
        }
    }

    Loader {
        anchors.fill: parent
        anchors.margins: 16
        focus: true
        sourceComponent: page.offline ? importPage : picker
    }
    Component {
        id: importPage
        Item {
            Rectangle {
                anchors.centerIn: parent
                width: Math.min(530, parent.width)
                height: intro.height + 72
                radius: 10
                color: page.c.surface
                border.color: page.c.border
                Column {
                    id: intro
                    x: 36
                    y: 36
                    width: parent.width - 72
                    spacing: 14
                    Text {
                        text: page.t["select.import"]
                        color: page.c.text
                        font.pixelSize: 24
                        font.weight: Font.DemiBold
                    }
                    Text {
                        text: page.t["select.local"]
                        color: page.c.text
                        font.pixelSize: 14
                    }
                    ImportActions { width: parent.width }
                    Text {
                        text: page.t["select.offline"]
                        color: page.c.sub
                        font.pixelSize: 12
                    }
                }
            }
        }
    }
    Component {
        id: picker
        Row {
            id: pickerRow
            spacing: 16

            Component.onCompleted: {
                if (page.controls) page.controls.filterCandidates("")
                if (page.candidateState !== "ready") games.refresh()
                syncSelection()
            }
            function syncSelection() {
                if (games.selected_row < 0 && table.count) games.select(0)
                table.currentIndex = games.selected_row
            }
            Connections {
                target: games
                function onStateChanged() { pickerRow.syncSelection() }
                function onSelectionChanged() { table.currentIndex = games.selected_row }
            }

            Item {
                id: tableArea
                width: parent.width - inspector.width - 16
                height: parent.height
                readonly property int exeWidth: Math.min(210, Math.max(110, width * 0.32))
                readonly property int pidWidth: 70
                Row {
                    id: tableToolbar
                    width: parent.width
                    spacing: 8
                    TextField {
                        id: search
                        objectName: "bGameSearch"
                        width: parent.width - 98
                        height: 38
                        leftPadding: 12
                        placeholderText: page.t["select.search"]
                        Accessible.name: placeholderText
                        color: page.c.text
                        placeholderTextColor: page.c.sub
                        font.pixelSize: 13
                        background: Rectangle {
                            radius: 6
                            color: page.c.surface
                            border.color: search.activeFocus ? page.c.accentText : page.c.border
                        }
                        enabled: page.controls !== null
                        onTextChanged: if (page.controls) page.controls.filterCandidates(text)
                        Keys.onEscapePressed: clear()
                        Keys.onDownPressed: table.forceActiveFocus(Qt.TabFocusReason)
                        onAccepted: if (table.count) table.forceActiveFocus(Qt.TabFocusReason)
                    }
                    BButton {
                        implicitWidth: 90
                        implicitHeight: 38
                        primary: false
                        label: page.t["select.refresh"]
                        enabled: games.can_refresh
                        onClicked: games.refresh()
                    }
                }

                Item {
                    id: tableHeader
                    anchors.top: tableToolbar.bottom
                    anchors.topMargin: 8
                    width: parent.width
                    height: 30
                    Text { x: 12; anchors.verticalCenter: parent.verticalCenter; text: page.t["select.name"]; color: page.c.sub; font.pixelSize: 11; font.weight: Font.DemiBold }
                    Text { x: parent.width - tableArea.exeWidth - tableArea.pidWidth - 8; width: tableArea.exeWidth; anchors.verticalCenter: parent.verticalCenter; text: page.t["select.exe"]; color: page.c.sub; font.pixelSize: 11; font.weight: Font.DemiBold; elide: Text.ElideRight }
                    Text { x: parent.width - tableArea.pidWidth - 8; width: tableArea.pidWidth; anchors.verticalCenter: parent.verticalCenter; text: page.t["select.pid"]; color: page.c.sub; font.pixelSize: 11; font.weight: Font.DemiBold }
                    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: page.c.border }
                }

                ListView {
                    id: table
                    objectName: "bGameTable"
                    anchors.top: tableHeader.bottom
                    anchors.bottom: listFooter.top
                    width: parent.width
                    clip: true
                    focus: true
                    model: games
                    boundsBehavior: Flickable.StopAtBounds

                    activeFocusOnTab: true
                    keyNavigationEnabled: false
                    Accessible.name: page.t["select.title"]
                    ScrollBar.vertical: ScrollBar { policy: size < 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
                    Keys.onDownPressed: games.select(currentIndex + 1)
                    Keys.onUpPressed: games.select(currentIndex - 1)
                    Keys.onReturnPressed: event => { if (!event.isAutoRepeat) page.startSelected() }
                    Keys.onEnterPressed: event => { if (!event.isAutoRepeat) page.startSelected() }
                    Keys.onEscapePressed: search.clear()

                    delegate: Item {
                        width: table.width
                        height: 44
                        Accessible.role: Accessible.ListItem
                        Accessible.name: model.gameLabel + " " + model.exeName + " " + model.processId
                        Accessible.selected: games.selected_row === index

                        Rectangle {
                            anchors.fill: parent
                            border.color: table.activeFocus && games.selected_row === index ? page.c.accentText : "transparent"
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
                            width: parent.width - tableArea.exeWidth - tableArea.pidWidth - 32
                            anchors.verticalCenter: parent.verticalCenter
                            textFormat: Text.PlainText
                            text: model.gameLabel
                            color: page.c.text
                            font.family: "Yu Gothic UI"
                            font.pixelSize: 13
                            font.weight: games.selected_row === index ? Font.DemiBold : Font.Normal
                            elide: Text.ElideRight
                        }
                        Text {
                            x: parent.width - tableArea.exeWidth - tableArea.pidWidth - 8
                            width: tableArea.exeWidth
                            anchors.verticalCenter: parent.verticalCenter
                            textFormat: Text.PlainText
                            text: model.exeName
                            color: page.c.sub
                            font.family: "Consolas"
                            font.pixelSize: 11
                            elide: Text.ElideRight
                        }
                        Text {
                            x: parent.width - tableArea.pidWidth - 8
                            width: tableArea.pidWidth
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
                                table.forceActiveFocus(Qt.MouseFocusReason)
                                games.select(index);
                            }
                            onDoubleClicked: page.startSelected()
                        }
                    }
                    Text {
                        anchors.centerIn: parent
                        width: parent.width - 40
                        text: !page.controls ? games.status : page.candidateState === "ready" ? page.t["select.none"]
                              : page.candidateState === "error" ? page.t["select.error"]
                              : page.candidateState === "empty" ? page.t["select.empty"] : page.t["select.loading"]
                        color: page.candidateState === "error" ? page.c.error : page.c.sub
                        font.pixelSize: 13
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        visible: table.count === 0
                    }
                }
                Item {
                    id: listFooter
                    width: parent.width
                    height: 34
                    anchors.bottom: parent.bottom
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: table.count + page.t["select.count"]
                        color: page.c.sub
                        font.pixelSize: 11
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.right: parent.right
                        text: page.t["panel.keys"]
                        color: page.c.sub
                        font.pixelSize: 11
                    }
                }
            }
            Rectangle {
                id: inspector
                width: Math.min(370, Math.max(302, parent.width * 0.36))
                height: parent.height
                color: page.c.surface
                radius: 8
                border.color: page.c.border
                Flickable {
                    anchors.fill: parent
                    anchors.margins: 16
                    anchors.bottomMargin: actions.height + 30
                    clip: true
                    contentHeight: details.height
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { policy: size < 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }

                    Column {
                        id: details
                        width: parent.width - 6
                        spacing: 8
                        Text {
                            text: page.t["select.confirm"]
                            color: page.c.sub
                            font.pixelSize: 12
                        }
                        Text {
                            width: parent.width
                            text: games.selected_label || page.t["select.noSelection"]
                            textFormat: Text.PlainText
                            color: page.c.text
                            font.pixelSize: games.selected_label ? 18 : 14
                            font.weight: Font.DemiBold
                            elide: Text.ElideRight
                        }
                        Text {
                            width: parent.width
                            visible: games.selected_row >= 0
                            text: games.selected_exe + "  ·  PID " + games.selected_pid
                            textFormat: Text.PlainText
                            color: page.c.sub
                            font.pixelSize: 12
                            elide: Text.ElideMiddle
                        }
                        Rectangle { width: parent.width; height: 1; color: page.c.border }
                        Text {
                            width: parent.width
                            visible: capture.state === "error" || (page.rtss ? !capture.rtssAvailable : !capture.elevated)
                            text: capture.state === "error" ? page.t["admin.error"] + "\n" + capture.message
                                  : page.rtss ? page.t["rtss.unavailable"] : page.t["admin.required"]
                            textFormat: Text.PlainText
                            color: page.c.error
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                        }
                        BButton {
                            visible: !page.rtss && !capture.elevated
                            width: parent.width
                            implicitHeight: 34
                            primary: false
                            label: page.t["admin.relaunch"]
                            onClicked: capture.relaunchAsAdministrator()
                        }
                        Text {
                            width: parent.width
                            text: page.rtss ? "RTSS" : page.t["preset." + page.presetKey]
                            color: page.c.text
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                        }
                        Text {
                            width: parent.width
                            text: page.rtss ? page.t["measure.rtssNote"] : page.t["presetDesc." + settings.preset]
                            color: page.rtss || settings.preset === "stutter_light" ? page.c.warn : page.c.sub
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                        }
                        Text {
                            visible: capture.state === "error" && !page.rtss
                            width: parent.width
                            text: page.t["admin.anticheat"]
                            color: page.c.sub
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                        }
                    }
                }
                Column {
                    id: actions
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.margins: 16
                    spacing: 9
                    BButton {
                        objectName: "bCaptureSettings"
                        width: parent.width
                        implicitHeight: 34
                        primary: false
                        label: page.t["select.edit"]
                        onClicked: page.settingsRequested()
                    }
                    BButton {
                        objectName: "bStartButton"
                        width: parent.width
                        label: page.t["start.cta"]
                        enabled: page.canStart
                        onClicked: page.startSelected()
                    }
                    Rectangle { width: parent.width; height: 1; color: page.c.border }
                    Text {
                        text: page.t["csv.drop"]
                        color: page.c.sub
                        font.pixelSize: 11
                    }
                    ImportActions { width: parent.width }
                }
            }
        }
    }
    DropArea {
        id: csvDrop
        anchors.fill: parent
        enabled: !results.busy
        onDropped: drop => {
            for (const url of drop.urls) {
                if (String(url).toLowerCase().endsWith(".csv")) {
                    drop.accept(Qt.CopyAction)
                    page.openCsv(url)
                    return
                }
            }
        }
        Rectangle {
            anchors.fill: parent
            visible: csvDrop.containsDrag
            color: page.c.accentSoft
            border.width: 2
            border.color: page.c.accent
            Text {
                anchors.centerIn: parent
                text: page.t["csv.drop"]
                color: page.c.text
                font.pixelSize: 18
            }
        }
    }
}
