import QtQuick
import QtQuick.Controls

// Saved-Run browser and two-Run comparison for the pocket shell.
// Run list comes from HistoryBridge (manifest metadata only); opening a Run
// re-analyzes its Raw CSV on the worker pool and hands results to BResults.
Item {
    id: page

    objectName: "bHistoryPage"
    anchors.fill: parent
    signal resultsRequested()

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

    Connections {
        target: history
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
                height: 58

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
                        font.pixelSize: 10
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
                        implicitHeight: 30
                        primary: false
                        label: page.t["history.refresh"]
                        enabled: !history.busy
                        onClicked: history.refresh()
                    }
                    BButton {
                        objectName: "bHistoryCompareButton"
                        implicitWidth: 104
                        implicitHeight: 30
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
                    text: history.status
                    color: page.c.sub
                    font.family: page.uiFont
                    font.pixelSize: 10
                    elide: Text.ElideRight
                }
            }

            Rectangle {
                anchors.top: listHeader.bottom
                anchors.topMargin: 4
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                radius: 4
                color: page.c.surface
                border.width: 1
                border.color: page.c.border

                ListView {
                    id: historyList
                    objectName: "bHistoryList"
                    anchors.fill: parent
                    anchors.margins: 1
                    clip: true
                    model: history.model
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                    delegate: Item {
                        width: historyList.width
                        height: 58

                        Rectangle {
                            anchors.fill: parent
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
                                text: model.label
                                color: page.c.text
                                font.family: page.uiFont
                                font.pixelSize: 13
                                font.weight: model.picked ? Font.DemiBold : Font.Normal
                                elide: Text.ElideRight
                            }
                            Text {
                                width: parent.width
                                text: model.canOpen ? model.detail : model.detail + " · " + page.t["history.noRaw"]
                                color: page.c.sub
                                font.family: page.monoFont
                                font.pixelSize: 10
                                elide: Text.ElideMiddle
                            }
                        }

                        BButton {
                            id: openButton
                            anchors.right: parent.right
                            anchors.rightMargin: 12
                            anchors.verticalCenter: parent.verticalCenter
                            implicitWidth: 66
                            implicitHeight: 28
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
                            onClicked: history.toggle(index)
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
                    visible: history.count === 0 && !history.busy
                    text: page.t["history.empty"]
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
            width: Math.min(340, Math.max(280, parent.width * 0.34))
            height: parent.height
            radius: 4
            color: page.c.surface
            border.width: 1
            border.color: page.c.border

            Flickable {
                id: compareScroll
                anchors.fill: parent
                anchors.margins: 16
                contentHeight: compareContent.height + 16
                clip: true
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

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
                            font.pixelSize: 10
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
                                    implicitHeight: 28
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
                                    font.pixelSize: 9
                                    font.weight: Font.DemiBold
                                }
                                Text {
                                    width: 78
                                    horizontalAlignment: Text.AlignRight
                                    text: page.t["history.baseline"]
                                    color: page.c.sub
                                    font.family: page.uiFont
                                    font.pixelSize: 9
                                    font.weight: Font.DemiBold
                                }
                                Text {
                                    width: 78
                                    horizontalAlignment: Text.AlignRight
                                    text: page.t["history.target"]
                                    color: page.c.sub
                                    font.family: page.uiFont
                                    font.pixelSize: 9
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
                                            font.pixelSize: 10
                                            elide: Text.ElideRight
                                        }
                                        Text {
                                            width: 78
                                            horizontalAlignment: Text.AlignRight
                                            text: modelData.baseline
                                            color: page.c.sub
                                            font.family: page.monoFont
                                            font.pixelSize: 10
                                            elide: Text.ElideRight
                                        }
                                        Text {
                                            width: 78
                                            horizontalAlignment: Text.AlignRight
                                            text: modelData.target
                                            color: page.c.text
                                            font.family: page.monoFont
                                            font.pixelSize: 10
                                            elide: Text.ElideRight
                                        }
                                    }
                                    Text {
                                        width: parent.width
                                        horizontalAlignment: Text.AlignRight
                                        text: modelData.delta
                                        color: page.toneColor(modelData.tone)
                                        font.family: page.monoFont
                                        font.pixelSize: 9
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
                                font.pixelSize: 10
                                font.weight: Font.DemiBold
                            }
                            Text {
                                width: parent.width
                                visible: history.comparisonWarnings !== ""
                                text: history.comparisonWarnings
                                color: page.c.sub
                                font.family: page.uiFont
                                font.pixelSize: 10
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                }
            }
        }
    }
}
