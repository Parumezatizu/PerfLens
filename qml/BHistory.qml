import QtQuick
import QtQuick.Controls

// Saved-Run browser and two-Run comparison for the pocket shell.
// Run list comes from HistoryBridge (manifest metadata only); opening a Run
// re-analyzes its Raw CSV on the worker pool and hands results to BResults.
Item {
    id: page
    property var controls: null

    objectName: "bHistoryPage"
    anchors.fill: parent
    signal resultsRequested()
    readonly property string notice: controls ? controls.historyMessage : history.status

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    readonly property string uiFont: Qt.platform.os === "windows" ? "Yu Gothic UI" : "Noto Sans CJK JP"
    readonly property string monoFont: Qt.platform.os === "windows" ? "Consolas" : "DejaVu Sans Mono"

    function toneColor(tone) {
        if (tone === "good")
            return page.c.ok;
        if (tone === "bad")
            return page.c.error;
        return page.c.sub;
    }

    Component.onCompleted: history.refresh()
    Keys.onEscapePressed: {
        if (history.comparisonVisible) {
            history.dismissComparison()
            historyList.forceActiveFocus(Qt.TabFocusReason)
        }
    }

    Connections {
        target: history
        function onStateChanged() {
            if (historyList.count > 0 && historyList.currentIndex < 0) historyList.currentIndex = 0
        }
        function onComparisonChanged() {
            compareScroll.contentY = 0
        }
        function onOpened() {
            page.resultsRequested();
        }
    }

    Row {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 16

        // ---- Saved Runs --------------------------------------------------
        Item {
            id: listPane
            width: parent.width - comparePane.width - 16
            height: parent.height

            Item {
                id: listHeader
                width: parent.width
                height: 66

                Row {
                    anchors.left: parent.left
                    anchors.top: parent.top
                    anchors.topMargin: 2
                    spacing: 10

                    Text {
                        text: page.t["history.title"]
                        color: page.c.text
                        font.family: page.uiFont
                        font.pixelSize: 15
                        font.weight: Font.DemiBold
                    }
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: history.count + page.t["history.countSuffix"]
                        color: page.c.sub
                        font.family: page.monoFont
                        font.pixelSize: 12
                    }
                }

                Row {
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.topMargin: 1
                    spacing: 8

                    BButton {
                        objectName: "bHistoryRefreshButton"
                        implicitWidth: 76
                        implicitHeight: 34
                        primary: false
                        label: page.t["history.refresh"]
                        enabled: !history.busy
                        onClicked: history.refresh()
                    }
                    BButton {
                        objectName: "bHistoryCompareButton"
                        implicitWidth: 116
                        implicitHeight: 34
                        label: page.t["history.compare"]
                               + (history.selectedCount > 0 ? " (" + history.selectedCount + ")" : "")
                        enabled: history.canCompare
                        onClicked: history.compare()
                    }
                }

                Text {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 4
                    textFormat: Text.PlainText
                    text: history.count ? (page.notice || page.t["history.keys"]) : ""
                    color: page.c.sub
                    font.family: page.uiFont
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
            }

            Rectangle {
                anchors.top: listHeader.bottom
                anchors.topMargin: 4
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                radius: 6
                color: page.c.surface
                border.width: 1
                border.color: page.c.border

                ListView {
                    id: historyList
                    objectName: "bHistoryList"
                    anchors.fill: parent
                    anchors.margins: 1
                    clip: true
                    focus: true
                    activeFocusOnTab: true
                    Accessible.name: page.t["history.title"]
                    Keys.onSpacePressed: event => { if (!event.isAutoRepeat) history.toggle(currentIndex) }
                    Keys.onReturnPressed: history.open(currentIndex)
                    Keys.onEnterPressed: history.open(currentIndex)
                    model: history.model
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { policy: size < 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }

                    delegate: Item {
                        width: historyList.width
                        height: 62
                        Accessible.role: Accessible.ListItem
                        Accessible.name: model.label + " " + model.detail
                        Accessible.selected: model.picked

                        Rectangle {
                            anchors.fill: parent
                            border.color: historyList.activeFocus && historyList.currentIndex === index ? page.c.accentText : "transparent"
                            color: model.picked ? page.c.accentSoft
                                   : (rowArea.containsMouse ? page.c.hover : "transparent")
                        }
                        Rectangle {
                            visible: model.picked
                            width: 2
                            height: parent.height
                            color: page.c.accent
                        }

                        Rectangle {
                            x: 14
                            anchors.verticalCenter: parent.verticalCenter
                            width: 16
                            height: 16
                            radius: 3
                            color: model.picked ? page.c.accent : "transparent"
                            border.width: 1
                            border.color: model.picked ? page.c.accent : page.c.border
                            Text {
                                anchors.centerIn: parent
                                visible: model.picked
                                text: "✓"
                                color: page.c.accentInk
                                font.pixelSize: 11
                                font.weight: Font.Bold
                            }
                        }

                        Column {
                            anchors.left: parent.left
                            anchors.leftMargin: 42
                            anchors.right: openButton.left
                            anchors.rightMargin: 12
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 3
                            Text {
                                width: parent.width
                                textFormat: Text.PlainText
                                text: model.label
                                color: page.c.text
                                font.family: page.uiFont
                                font.pixelSize: 13
                                font.weight: model.picked ? Font.DemiBold : Font.Normal
                                elide: Text.ElideRight
                            }
                            Text {
                                width: parent.width
                                textFormat: Text.PlainText
                                text: model.canOpen ? model.detail : model.detail + " · " + page.t["history.noRaw"]
                                color: page.c.sub
                                font.family: page.monoFont
                                font.pixelSize: 12
                                elide: Text.ElideMiddle
                            }
                        }

                        BButton {
                            id: openButton
                            anchors.right: parent.right
                            anchors.rightMargin: 12
                            anchors.verticalCenter: parent.verticalCenter
                            implicitWidth: 66
                            implicitHeight: 32
                            primary: false
                            label: page.t["history.open"]
                            enabled: model.canOpen && !history.busy
                            onClicked: history.open(index)
                        }

                        Rectangle {
                            anchors.bottom: parent.bottom
                            width: parent.width
                            height: 1
                            color: page.c.border
                            opacity: 0.6
                        }

                        MouseArea {
                            id: rowArea
                            anchors.fill: parent
                            anchors.rightMargin: openButton.width + 20
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                historyList.currentIndex = index
                                historyList.forceActiveFocus(Qt.MouseFocusReason)
                                history.toggle(index)
                            }
                            onDoubleClicked: {
                                if (model.canOpen && !history.busy)
                                    history.open(index);
                            }
                        }
                    }
                }

                Text {
                    anchors.centerIn: parent
                    width: Math.min(parent.width - 48, 320)
                    visible: history.count === 0
                    textFormat: Text.PlainText
                    text: page.notice || page.t["history.empty"]
                    color: page.c.sub
                    font.family: page.uiFont
                    font.pixelSize: 12
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                }
            }
        }

        // ---- Comparison inspector ---------------------------------------
        Rectangle {
            id: comparePane
            width: Math.min(430, Math.max(318, parent.width * 0.4))
            height: parent.height
            radius: 4
            color: page.c.surface
            border.width: 1
            border.color: page.c.border

            Flickable {
                id: compareScroll
                activeFocusOnTab: contentHeight > height
                Keys.onDownPressed: contentY = Math.min(contentHeight - height, contentY + 40)
                Keys.onUpPressed: contentY = Math.max(0, contentY - 40)
                anchors.fill: parent
                anchors.margins: 16
                contentHeight: compareContent.height + 16
                clip: true
                ScrollBar.vertical: ScrollBar { policy: size < 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }

                Column {
                    id: compareContent
                    width: parent.width
                    spacing: 10

                    // Empty / guidance state
                    Column {
                        width: parent.width
                        spacing: 8
                        visible: !history.comparisonVisible

                        Text {
                            text: page.t["history.guideTitle"]
                            color: page.c.text
                            font.family: page.uiFont
                            font.pixelSize: 14
                            font.weight: Font.DemiBold
                            wrapMode: Text.Wrap
                            width: parent.width
                        }
                        Text {
                            width: parent.width
                            text: page.t["history.guide"]
                            color: page.c.sub
                            font.family: page.uiFont
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                        }
                        Rectangle { width: parent.width; height: 1; color: page.c.border }
                        Text {
                            width: parent.width
                            text: page.t["history.selected"] + ": " + history.selectedCount + " / 2"
                            color: history.selectedCount === 2 ? page.c.accentText : page.c.sub
                            font.family: page.monoFont
                            font.pixelSize: 11
                        }
                    }

                    // Comparison result
                    Item {
                        objectName: "bHistoryComparePanel"
                        width: parent.width
                        height: compareDetail.height
                        visible: history.comparisonVisible

                        Column {
                            id: compareDetail
                            width: parent.width
                            spacing: 8

                            Row {
                                width: parent.width
                                spacing: 8
                                Text {
                                    width: parent.width - 124
                                    textFormat: Text.PlainText
                                    text: history.comparisonTitle
                                    color: page.c.text
                                    font.family: page.uiFont
                                    font.pixelSize: 14
                                    font.weight: Font.DemiBold
                                    wrapMode: Text.Wrap
                                }
                                BButton {
                                    objectName: "bHistoryCloseButton"
                                    implicitWidth: 112
                                    implicitHeight: 32
                                    primary: false
                                    label: page.t["history.close"]
                                    onClicked: history.dismissComparison()
                                }
                            }

                            Text {
                                width: parent.width
                                text: history.comparisonCompatible
                                      ? page.t["history.compatible"]
                                      : page.t["history.incompatible"]
                                color: history.comparisonCompatible ? page.c.ok : page.c.error
                                font.family: page.uiFont
                                font.pixelSize: 11
                                font.weight: Font.DemiBold
                                wrapMode: Text.Wrap
                            }

                            Text {
                                width: parent.width
                                visible: history.comparisonVerdict !== ""
                                text: history.comparisonVerdict
                                color: page.c.text
                                font.family: page.uiFont
                                font.pixelSize: 11
                                wrapMode: Text.Wrap
                            }

                            Rectangle {
                                width: parent.width
                                height: 1
                                color: page.c.border
                                visible: history.comparisonRows.length > 0
                            }

                            Row {
                                width: parent.width
                                visible: history.comparisonRows.length > 0
                                spacing: 6
                                Text {
                                    width: parent.width - 168
                                    text: page.t["history.metric"]
                                    color: page.c.sub
                                    font.family: page.uiFont
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                }
                                Text {
                                    width: 78
                                    horizontalAlignment: Text.AlignRight
                                    text: page.t["history.baseline"]
                                    color: page.c.sub
                                    font.family: page.uiFont
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                }
                                Text {
                                    width: 78
                                    horizontalAlignment: Text.AlignRight
                                    text: page.t["history.target"]
                                    color: page.c.sub
                                    font.family: page.uiFont
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                }
                            }

                            Repeater {
                                model: history.comparisonRows
                                delegate: Column {
                                    width: parent.width
                                    spacing: 1
                                    Row {
                                        width: parent.width
                                        spacing: 6
                                        Text {
                                            width: parent.width - 168
                                            text: modelData.label
                                            color: page.c.text
                                            font.family: page.uiFont
                                            font.pixelSize: 11
                                            elide: Text.ElideRight
                                        }
                                        Text {
                                            width: 78
                                            horizontalAlignment: Text.AlignRight
                                            text: modelData.baseline
                                            color: page.c.sub
                                            font.family: page.monoFont
                                            font.pixelSize: 11
                                            elide: Text.ElideRight
                                        }
                                        Text {
                                            width: 78
                                            horizontalAlignment: Text.AlignRight
                                            text: modelData.target
                                            color: page.c.text
                                            font.family: page.monoFont
                                            font.pixelSize: 11
                                            elide: Text.ElideRight
                                        }
                                    }
                                    Text {
                                        width: parent.width
                                        horizontalAlignment: Text.AlignRight
                                        text: modelData.delta
                                        color: page.toneColor(modelData.tone)
                                        font.family: page.monoFont
                                        font.pixelSize: 11
                                    }
                                    Rectangle {
                                        width: parent.width
                                        height: 1
                                        color: page.c.border
                                        opacity: 0.5
                                    }
                                }
                            }

                            Text {
                                width: parent.width
                                visible: history.comparisonWarnings !== ""
                                text: page.t["history.warnings"]
                                color: page.c.warn
                                font.family: page.uiFont
                                font.pixelSize: 12
                                font.weight: Font.DemiBold
                            }
                            Text {
                                width: parent.width
                                visible: history.comparisonWarnings !== ""
                                text: history.comparisonWarnings
                                color: page.c.sub
                                font.family: page.uiFont
                                font.pixelSize: 12
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                }
            }
        }
    }
}
