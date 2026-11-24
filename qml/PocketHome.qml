import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: home

    signal csvRequested()

    component Chip: Rectangle {
        property string label: ""
        height: 24
        radius: 12
        color: "#0F0F172A"
        implicitWidth: chipLabel.implicitWidth + 20
        Text {
            id: chipLabel
            anchors.centerIn: parent
            text: parent.label
            color: uiColors.inkSecondary
            font.pixelSize: 11
            font.weight: Font.DemiBold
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
            spacing: 18

            Column {
                width: parent.width
                spacing: 5
                Text {
                    text: "ホーム"
                    color: uiColors.ink
                    font.pixelSize: 32
                    font.weight: Font.Bold
                    font.letterSpacing: -0.4
                }
                Text {
                    text: "計測の準備をしましょう。"
                    color: uiColors.inkSecondary
                    font.pixelSize: 15
                }
            }

            // Accent hero: the one saturated surface in the shell.
            Pane {
                width: parent.width
                topPadding: 24
                bottomPadding: 22
                leftPadding: 24
                rightPadding: 24

                background: Rectangle {
                    id: heroBackground
                    radius: 28
                    clip: true
                    gradient: Gradient {
                        GradientStop { position: 0; color: "#4A84FF" }
                        GradientStop { position: 1; color: "#2A4AD0" }
                    }
                    PocketGlyph {
                        anchors.right: parent.right
                        anchors.rightMargin: 12
                        anchors.verticalCenter: parent.verticalCenter
                        name: "oscillo"
                        width: 220
                        height: 220
                        strokeColor: "#FFFFFF"
                        accentColor: "#FFFFFF"
                        opacity: 0.13
                    }
                    Rectangle {
                        anchors.fill: parent
                        radius: parent.radius
                        gradient: Gradient {
                            GradientStop { position: 0; color: "#26FFFFFF" }
                            GradientStop { position: 0.55; color: "#00FFFFFF" }
                        }
                    }
                }

                contentItem: ColumnLayout {
                    spacing: 12

                    Text {
                        text: "QUICK START"
                        color: "#CFE0FF"
                        font.pixelSize: 10
                        font.weight: Font.DemiBold
                        font.letterSpacing: 1.8
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "まずは計測データを開く"
                        color: "#FFFFFF"
                        font.pixelSize: 24
                        font.weight: Font.Bold
                        wrapMode: Text.Wrap
                    }
                    Text {
                        Layout.fillWidth: true
                        Layout.maximumWidth: 460
                        text: "CSVを読み込むか、同梱サンプルで画面と判定を確認できます。"
                        color: "#D9E4FF"
                        font.pixelSize: 14
                        wrapMode: Text.Wrap
                    }
                    RowLayout {
                        spacing: 10
                        PocketButton {
                            objectName: "pocketOpenCsv"
                            variant: "onColor"
                            glyph: "folder"
                            text: "CSVを開く"
                            onClicked: home.csvRequested()
                        }
                        PocketButton {
                            objectName: "pocketSample"
                            variant: "glass"
                            glyph: "sparkle"
                            text: "サンプルで試す"
                            onClicked: {
                                results.open_sample();
                                bridge.show("results");
                            }
                        }
                    }
                    RowLayout {
                        spacing: 6
                        PocketGlyph {
                            name: "lock"
                            width: 13
                            height: 13
                            strokeWidth: 1.9
                            strokeColor: "#B9CDFF"
                        }
                        Text {
                            text: "解析はこのPC内で完結します。"
                            color: "#CFE0FF"
                            font.pixelSize: 11
                        }
                    }
                }
            }

            RowLayout {
                width: parent.width
                spacing: 12

                ColumnLayout {
                    spacing: 2
                    Text {
                        text: "ゲーム候補"
                        color: uiColors.ink
                        font.pixelSize: 20
                        font.weight: Font.DemiBold
                    }
                    Text {
                        visible: text !== ""
                        text: games.status
                        color: uiColors.inkTertiary
                        font.pixelSize: 12
                    }
                }
                Item { Layout.fillWidth: true }
                PocketButton {
                    objectName: "pocketRefresh"
                    variant: "tinted"
                    glyph: "refresh"
                    text: "更新"
                    enabled: games.can_refresh
                    onClicked: games.refresh()
                }
            }

            PocketCard {
                width: parent.width
                topPadding: 6
                bottomPadding: 6
                leftPadding: 0
                rightPadding: 0

                contentItem: Column {
                    width: parent.width

                    Repeater {
                        id: gameRows
                        model: games

                        delegate: PocketRow {
                            required property int index
                            required property string gameLabel

                            width: parent.width
                            title: gameLabel
                            glyph: "pad"
                            selected: games.selected_row === index
                            divider: index > 0
                            onClicked: games.select(index)
                        }
                    }

                    Item {
                        width: parent.width
                        height: 104
                        visible: gameRows.count === 0

                        Column {
                            anchors.centerIn: parent
                            spacing: 5

                            Text {
                                anchors.horizontalCenter: parent.horizontalCenter
                                text: games.status === "" ? "候補が見つかりません" : games.status
                                color: uiColors.ink
                                font.pixelSize: 14
                                font.weight: Font.DemiBold
                            }
                            Text {
                                anchors.horizontalCenter: parent.horizontalCenter
                                text: games.can_refresh
                                      ? "ゲームを起動してから「更新」を押してください。"
                                      : "ライブ計測はWindows専用です。CSV解析は利用できます。"
                                color: uiColors.inkTertiary
                                font.pixelSize: 12
                            }
                        }
                    }
                }
            }

            PocketCard {
                width: parent.width

                contentItem: ColumnLayout {
                    spacing: 12

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                text: "計測を開始"
                                color: uiColors.ink
                                font.pixelSize: 17
                                font.weight: Font.DemiBold
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "Windowsでは同梱のPresentMonで自動計測します。"
                                color: uiColors.inkTertiary
                                font.pixelSize: 12
                                wrapMode: Text.Wrap
                            }
                        }
                        Chip { label: "Windows"; }
                    }

                    PocketButton {
                        Layout.fillWidth: true
                        variant: "filled"
                        glyph: "play"
                        text: "計測を開始"
                        enabled: false
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "この画面では未接続です。計測はTk画面（--toolkit tk）から利用できます。"
                        color: uiColors.inkTertiary
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }
                }
            }
        }
    }
}
