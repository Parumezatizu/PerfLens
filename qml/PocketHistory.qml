import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: page
    objectName: "historyPage"

    property bool compareMode: false

    function refreshIfEmpty() {
        if (history.count === 0 && !history.busy)
            history.refresh();
    }

    onVisibleChanged: if (visible) refreshIfEmpty()

    Connections {
        target: history
        function onComparisonChanged() {
            if (history.comparisonVisible)
                Qt.callLater(function() {
                    scroll.contentY = Math.max(0, scroll.contentHeight - scroll.height);
                });
        }
    }

    Flickable {
        id: scroll
        objectName: "historyScroll"
        anchors.fill: parent
        contentWidth: width
        contentHeight: content.height + 132
        clip: true
        boundsBehavior: Flickable.DragAndOvershootBounds
        flickableDirection: Flickable.VerticalFlick
        interactive: contentHeight > height

        Column {
            id: content
            width: Math.min(scroll.width - 56, 780)
            x: (scroll.width - width) / 2
            y: 4
            spacing: 16

            RowLayout {
                width: parent.width
                spacing: 12

                Column {
                    Layout.fillWidth: true
                    spacing: 5
                    Text {
                        text: "履歴"
                        color: uiColors.ink
                        font.pixelSize: 32
                        font.weight: Font.Bold
                        font.letterSpacing: -0.4
                    }
                    Text {
                        text: "保存済みの計測を開く・比べる。"
                        color: uiColors.inkSecondary
                        font.pixelSize: 15
                    }
                }
                PocketButton {
                    objectName: "historyRefresh"
                    variant: "quiet"
                    glyph: "refresh"
                    text: "更新"
                    enabled: !history.busy
                    onClicked: history.refresh()
                }
            }

            RowLayout {
                width: parent.width
                spacing: 8

                PocketButton {
                    objectName: "historyModeOpen"
                    text: "開く"
                    variant: page.compareMode ? "plain" : "tinted"
                    onClicked: page.compareMode = false
                }
                PocketButton {
                    objectName: "historyModeCompare"
                    text: "比較"
                    variant: page.compareMode ? "tinted" : "plain"
                    onClicked: page.compareMode = true
                }
                Item { Layout.fillWidth: true }
                Text {
                    visible: page.compareMode
                    text: history.selectedCount + " / 2 件"
                    color: uiColors.inkTertiary
                    font.pixelSize: 12
                }
            }

            Text {
                width: parent.width
                visible: history.status !== ""
                text: history.status
                textFormat: Text.PlainText
                color: history.status.indexOf("できません") >= 0
                       || history.status.indexOf("ありません") >= 0 ? uiColors.error : uiColors.inkTertiary
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }

            PocketCard {
                width: parent.width
                visible: history.count === 0 && !history.busy
                topPadding: 28
                bottomPadding: 28

                contentItem: ColumnLayout {
                    spacing: 12

                    Item {
                        Layout.alignment: Qt.AlignHCenter
                        width: 72
                        height: 72

                        Rectangle {
                            anchors.fill: parent
                            radius: 22
                            color: "#F2F4F8"
                            PocketGlyph {
                                anchors.centerIn: parent
                                name: "clock"
                                width: 32
                                height: 32
                                strokeWidth: 1.7
                                strokeColor: uiColors.inkTertiary
                            }
                        }
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: "履歴はまだありません"
                        color: uiColors.ink
                        font.pixelSize: 19
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        Layout.maximumWidth: 460
                        Layout.alignment: Qt.AlignHCenter
                        horizontalAlignment: Text.AlignHCenter
                        text: "ホームで計測を完了すると、ここに保存されます。CSVからの保存はTk画面（--toolkit tk）で行えます。"
                        color: uiColors.inkSecondary
                        font.pixelSize: 14
                        wrapMode: Text.Wrap
                    }
                }
            }

            PocketCard {
                width: parent.width
                visible: history.count > 0
                topPadding: 0
                bottomPadding: 0
                leftPadding: 0
                rightPadding: 0

                contentItem: Column {
                    width: parent.width

                    Repeater {
                        model: history.model

                        delegate: PocketRow {
                            required property int index
                            required property string label
                            required property string detail
                            required property bool picked
                            required property bool canOpen

                            width: parent.width
                            title: label
                            subtitle: detail
                            glyph: "chart"
                            selected: page.compareMode && picked
                            showChevron: !page.compareMode
                            divider: index > 0
                            onClicked: page.compareMode ? history.toggle(index) : history.open(index)
                        }
                    }
                }
            }

            RowLayout {
                width: parent.width
                visible: page.compareMode
                spacing: 10

                PocketButton {
                    objectName: "historyCompareButton"
                    variant: "filled"
                    text: "比較する"
                    enabled: history.canCompare
                    onClicked: history.compare()
                }
                Text {
                    Layout.fillWidth: true
                    text: history.canCompare ? "2件のRunを比較します。"
                                             : "比較するRunを2件選んでください。"
                    color: uiColors.inkTertiary
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
            }

            PocketCard {
                width: parent.width
                visible: history.comparisonVisible

                contentItem: ColumnLayout {
                    spacing: 10

                    Text {
                        Layout.fillWidth: true
                        text: history.comparisonTitle
                        color: uiColors.ink
                        font.pixelSize: 18
                        font.weight: Font.Bold
                        wrapMode: Text.Wrap
                    }
                    Text {
                        Layout.fillWidth: true
                        text: history.comparisonVerdict
                        color: history.comparisonCompatible ? uiColors.mint : uiColors.error
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: history.comparisonWarnings !== ""
                        text: history.comparisonWarnings
                        color: uiColors.error
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text {
                            Layout.fillWidth: true
                            text: "指標"
                            color: uiColors.inkTertiary
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                        }
                        Text {
                            Layout.preferredWidth: 92
                            horizontalAlignment: Text.AlignRight
                            text: "基準"
                            color: uiColors.inkTertiary
                            font.pixelSize: 11
                        }
                        Text {
                            Layout.preferredWidth: 92
                            horizontalAlignment: Text.AlignRight
                            text: "比較"
                            color: uiColors.inkTertiary
                            font.pixelSize: 11
                        }
                        Text {
                            Layout.preferredWidth: 92
                            horizontalAlignment: Text.AlignRight
                            text: "差"
                            color: uiColors.inkTertiary
                            font.pixelSize: 11
                        }
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: uiColors.divider
                    }
                    Repeater {
                        model: history.comparisonRows

                        delegate: RowLayout {
                            required property var modelData

                            Layout.fillWidth: true
                            spacing: 8

                            Text {
                                Layout.fillWidth: true
                                text: modelData.label
                                color: uiColors.ink
                                font.pixelSize: 13
                                elide: Text.ElideRight
                            }
                            Text {
                                Layout.preferredWidth: 92
                                horizontalAlignment: Text.AlignRight
                                text: modelData.baseline
                                color: uiColors.inkSecondary
                                font.pixelSize: 13
                            }
                            Text {
                                Layout.preferredWidth: 92
                                horizontalAlignment: Text.AlignRight
                                text: modelData.target
                                color: uiColors.ink
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                            }
                            Text {
                                Layout.preferredWidth: 92
                                horizontalAlignment: Text.AlignRight
                                text: modelData.delta
                                color: modelData.tone === "good" ? uiColors.mint
                                     : modelData.tone === "bad" ? uiColors.error
                                     : uiColors.inkTertiary
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                            }
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: history.comparisonRows.length === 0
                        text: "比較できる指標がありませんでした。"
                        color: uiColors.inkTertiary
                        font.pixelSize: 12
                    }
                }
            }
        }
    }
}
