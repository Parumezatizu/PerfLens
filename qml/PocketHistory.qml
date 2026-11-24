import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: page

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
            spacing: 20

            Column {
                width: parent.width
                spacing: 5
                Text {
                    text: "履歴"
                    color: uiColors.ink
                    font.pixelSize: 32
                    font.weight: Font.Bold
                    font.letterSpacing: -0.4
                }
                Text {
                    text: "保存済みの計測をあとから見返します。"
                    color: uiColors.inkSecondary
                    font.pixelSize: 15
                }
            }

            PocketCard {
                width: parent.width
                topPadding: 24
                bottomPadding: 24

                contentItem: ColumnLayout {
                    spacing: 12

                    Item {
                        Layout.alignment: Qt.AlignHCenter
                        width: 72
                        height: 72

                        Rectangle {
                            anchors.fill: parent
                            radius: 24
                            color: "#F2F4F8"
                            PocketGlyph {
                                anchors.centerIn: parent
                                name: "clock"
                                width: 34
                                height: 34
                                strokeWidth: 1.7
                                strokeColor: uiColors.inkTertiary
                            }
                        }
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: "履歴はまだ接続されていません"
                        color: uiColors.ink
                        font.pixelSize: 19
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        Layout.maximumWidth: 480
                        Layout.alignment: Qt.AlignHCenter
                        horizontalAlignment: Text.AlignHCenter
                        text: "この画面では、保存済みRunの一覧・比較はまだ移植されていません。Tk画面（--toolkit tk）の「履歴」から利用できます。"
                        color: uiColors.inkSecondary
                        font.pixelSize: 14
                        wrapMode: Text.Wrap
                    }
                    Rectangle {
                        Layout.alignment: Qt.AlignHCenter
                        height: 25
                        radius: 12.5
                        color: uiColors.accentTint
                        implicitWidth: plannedText.implicitWidth + 22
                        Text {
                            id: plannedText
                            anchors.centerIn: parent
                            text: "移植予定"
                            color: uiColors.accent
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                        }
                    }
                }
            }

            PocketCard {
                width: parent.width
                topPadding: 0
                bottomPadding: 0
                leftPadding: 0
                rightPadding: 0

                contentItem: Column {
                    width: parent.width

                    Item {
                        width: parent.width
                        height: 52

                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: 18
                            anchors.verticalCenter: parent.verticalCenter
                            text: "この画面で使えるもの"
                            color: uiColors.ink
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                        }
                    }

                    PocketRow {
                        width: parent.width
                        title: "CSV解析"
                        subtitle: "PresentMon形式のCSVを読み込みます"
                        glyph: "chart"
                        trailing: "利用可"
                        trailingColor: uiColors.mint
                        interactive: false
                        divider: true
                    }
                    PocketRow {
                        width: parent.width
                        title: "サンプル"
                        subtitle: "ゲームなしで画面と判定を確認できます"
                        glyph: "sparkle"
                        trailing: "利用可"
                        trailingColor: uiColors.mint
                        interactive: false
                        divider: true
                    }
                    PocketRow {
                        width: parent.width
                        title: "計測"
                        subtitle: "PresentMonによるライブ計測はWindowsのみ"
                        glyph: "play"
                        trailing: "未接続"
                        interactive: false
                        divider: true
                    }
                    PocketRow {
                        width: parent.width
                        title: "履歴・比較"
                        subtitle: "保存済みRunの再解析と2件比較"
                        glyph: "clock"
                        trailing: "未接続"
                        interactive: false
                        divider: true
                    }
                }
            }
        }
    }
}
