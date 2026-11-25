import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: page

    signal csvRequested()

    Connections {
        target: results
        function onRunSaved() { history.refresh() }
    }

    component Chip: Rectangle {
        id: chip

        property string label: ""
        property color fg: uiColors.inkSecondary
        property color bg: "#F2F4F8"
        property int maxTextWidth: 240

        height: 25
        radius: 12.5
        color: bg
        implicitWidth: Math.min(chipLabel.implicitWidth, chip.maxTextWidth) + 20

        Text {
            id: chipLabel
            anchors.centerIn: parent
            width: Math.min(implicitWidth, chip.maxTextWidth)
            text: chip.label
            color: chip.fg
            font.pixelSize: 11
            font.weight: Font.DemiBold
            elide: Text.ElideMiddle
        }
    }

    component MetricTile: PocketCard {
        id: tile

        required property string label
        required property string value

        radius: 20
        topPadding: 14
        bottomPadding: 14
        leftPadding: 16
        rightPadding: 16

        contentItem: ColumnLayout {
            spacing: 3
            Text {
                Layout.fillWidth: true
                text: tile.label
                color: uiColors.inkTertiary
                font.pixelSize: 11
                elide: Text.ElideRight
            }
            Text {
                Layout.fillWidth: true
                text: tile.value
                color: uiColors.ink
                font.pixelSize: 27
                font.weight: Font.Bold
                font.letterSpacing: -0.5
                elide: Text.ElideRight
            }
        }
    }

    Flickable {
        id: scroll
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

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 5
                    Text {
                        text: "結果"
                        color: uiColors.ink
                        font.pixelSize: 32
                        font.weight: Font.Bold
                        font.letterSpacing: -0.4
                    }
                    Text {
                        Layout.fillWidth: true
                        text: results.ready ? results.source : "CSVを開くと解析結果を表示します。"
                        textFormat: Text.PlainText
                        color: uiColors.inkSecondary
                        font.pixelSize: 15
                        elide: Text.ElideRight
                    }
                }
            }

            // Error note stays visible above everything it explains.
            Pane {
                width: parent.width
                visible: results.note !== ""
                topPadding: 14
                bottomPadding: 14
                leftPadding: 16
                rightPadding: 16

                background: Rectangle {
                    radius: 18
                    color: uiColors.coralTint
                    border.width: 1
                    border.color: "#1AFF4D4F"
                }

                contentItem: Text {
                    text: results.note
                    textFormat: Text.PlainText
                    color: uiColors.error
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                }
            }

            PocketCard {
                width: parent.width
                visible: results.busy

                contentItem: ColumnLayout {
                    spacing: 10
                    Text {
                        text: "CSVを解析しています…"
                        color: uiColors.ink
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "解析はこのPC内で決定論的に実行されます。"
                        color: uiColors.inkTertiary
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                }
            }

            PocketCard {
                width: parent.width
                visible: !results.ready && !results.busy
                topPadding: 30
                bottomPadding: 30

                contentItem: ColumnLayout {
                    spacing: 14

                    Item {
                        Layout.alignment: Qt.AlignHCenter
                        Layout.topMargin: 6
                        width: 78
                        height: 78

                        Rectangle {
                            anchors.fill: parent
                            radius: 24
                            color: uiColors.accentTint
                            PocketGlyph {
                                anchors.centerIn: parent
                                name: "chart"
                                width: 34
                                height: 34
                                strokeWidth: 1.7
                                strokeColor: uiColors.accent
                            }
                        }
                    }

                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: "まだ結果がありません"
                        color: uiColors.ink
                        font.pixelSize: 20
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        Layout.maximumWidth: 460
                        Layout.alignment: Qt.AlignHCenter
                        horizontalAlignment: Text.AlignHCenter
                        text: "CSVを開くか、サンプルで試して画面と判定を確認できます。"
                        color: uiColors.inkSecondary
                        font.pixelSize: 14
                        wrapMode: Text.Wrap
                    }
                    RowLayout {
                        Layout.alignment: Qt.AlignHCenter
                        spacing: 10
                        PocketButton {
                            variant: "filled"
                            glyph: "sparkle"
                            text: "サンプルで試す"
                            onClicked: results.open_sample()
                        }
                        PocketButton {
                            variant: "tinted"
                            glyph: "folder"
                            text: "CSVを開く"
                            onClicked: page.csvRequested()
                        }
                    }
                }
            }

            RowLayout {
                width: parent.width
                visible: !results.ready && !results.busy
                spacing: 10

                Repeater {
                    model: [
                        { glyph: "lock", title: "ローカル完結", detail: "解析は端末内で実行" },
                        { glyph: "chart", title: "決定論的解析", detail: "同じRawから再現" },
                        { glyph: "check", title: "アカウント不要", detail: "自動送信はありません" }
                    ]

                    delegate: PocketCard {
                        required property var modelData

                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        radius: 18
                        topPadding: 14
                        bottomPadding: 14
                        leftPadding: 12
                        rightPadding: 12

                        contentItem: ColumnLayout {
                            spacing: 6
                            PocketGlyph {
                                Layout.alignment: Qt.AlignHCenter
                                name: modelData.glyph
                                width: 20
                                height: 20
                                strokeWidth: 1.9
                                strokeColor: uiColors.accent
                            }
                            Text {
                                Layout.fillWidth: true
                                horizontalAlignment: Text.AlignHCenter
                                text: modelData.title
                                color: uiColors.ink
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                            }
                            Text {
                                Layout.fillWidth: true
                                horizontalAlignment: Text.AlignHCenter
                                text: modelData.detail
                                color: uiColors.inkTertiary
                                font.pixelSize: 10
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                }
            }

            PocketCard {
                width: parent.width
                visible: results.ready
                topPadding: 20
                bottomPadding: 18

                contentItem: ColumnLayout {
                    spacing: 8

                    Text {
                        Layout.fillWidth: true
                        text: results.title
                        textFormat: Text.PlainText
                        color: uiColors.ink
                        font.pixelSize: 22
                        font.weight: Font.Bold
                        font.letterSpacing: -0.3
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                    }
                    Text {
                        Layout.fillWidth: true
                        text: results.subtitle
                        textFormat: Text.PlainText
                        color: uiColors.inkSecondary
                        font.pixelSize: 14
                        wrapMode: Text.Wrap
                        maximumLineCount: 3
                        elide: Text.ElideRight
                    }
                    RowLayout {
                        Layout.topMargin: 2
                        spacing: 8
                        Chip {
                            label: "確信度 " + results.confidence
                            fg: uiColors.mint
                            bg: uiColors.mintTint
                        }
                        Chip {
                            label: results.source
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.topMargin: 4
                        spacing: 10
                        visible: results.canSaveRun || results.savedRun || results.saveNote !== ""

                        PocketButton {
                            objectName: "pocketSaveRun"
                            variant: "tinted"
                            glyph: "save"
                            text: results.savedRun ? "保存済み" : "計測として保存"
                            enabled: results.canSaveRun
                            onClicked: results.save_run()
                        }
                        Text {
                            Layout.fillWidth: true
                            visible: text !== ""
                            text: results.saveNote
                            color: uiColors.error
                            font.pixelSize: 11
                            wrapMode: Text.Wrap
                        }
                    }
                }
            }

            PocketCard {
                width: parent.width
                visible: results.sessionNote !== ""
                topPadding: 14
                bottomPadding: 14

                contentItem: ColumnLayout {
                    spacing: 4
                    Text {
                        text: "計測メモ"
                        color: uiColors.inkSecondary
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        text: results.sessionNote
                        textFormat: Text.PlainText
                        color: uiColors.inkTertiary
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                }
            }

            RowLayout {
                width: parent.width
                visible: results.ready
                spacing: 10

                MetricTile {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    label: "平均FPS"
                    value: results.average_fps
                }
                MetricTile {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    label: "1% Low"
                    value: results.low1_fps
                }
                MetricTile {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    label: "95%フレーム時間"
                    value: results.p95_ms
                }
            }

            PocketChartCard {
                width: parent.width
                visible: results.ready
            }

            RowLayout {
                width: parent.width
                visible: results.ready
                spacing: 6
                Item { Layout.fillWidth: true }
                Text {
                    text: "ドラッグで移動 · ホイールで拡大 · 全体表示でリセット"
                    color: uiColors.inkTertiary
                    font.pixelSize: 11
                }
                Item { Layout.fillWidth: true }
            }
        }
    }
}
