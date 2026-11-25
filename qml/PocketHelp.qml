import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: page

    component StepRow: Item {
        id: step

        required property int number
        required property string title
        required property string detail

        implicitHeight: stepLayout.implicitHeight + 30

        Rectangle {
            anchors.top: parent.top
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: 18
            anchors.rightMargin: 18
            height: 1
            color: uiColors.divider
            visible: step.number > 1
        }

        RowLayout {
            id: stepLayout
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: 16
            anchors.rightMargin: 18
            anchors.topMargin: 15
            spacing: 14

            Rectangle {
                Layout.alignment: Qt.AlignTop
                width: 28
                height: 28
                radius: 14
                color: uiColors.accentTint

                Text {
                    anchors.centerIn: parent
                    text: step.number
                    color: uiColors.accent
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3

                Text {
                    Layout.fillWidth: true
                    text: step.title
                    color: uiColors.ink
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                }
                Text {
                    Layout.fillWidth: true
                    text: step.detail
                    color: uiColors.inkTertiary
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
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
            spacing: 20

            Column {
                width: parent.width
                spacing: 5
                Text {
                    text: "使い方"
                    color: uiColors.ink
                    font.pixelSize: 32
                    font.weight: Font.Bold
                    font.letterSpacing: -0.4
                }
                Text {
                    text: "3ステップで計測結果を確認できます。"
                    color: uiColors.inkSecondary
                    font.pixelSize: 15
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
                        height: 54
                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: 18
                            anchors.verticalCenter: parent.verticalCenter
                            text: "はじめかた"
                            color: uiColors.ink
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                        }
                    }

                    StepRow {
                        width: parent.width
                        number: 1
                        title: "ゲームを計測する"
                        detail: "ホームでゲーム候補を選び「計測を開始」。停止はボタンか Ctrl+Shift+F12 です。"
                    }
                    StepRow {
                        width: parent.width
                        number: 2
                        title: "CSVを開く"
                        detail: "計測済みのCSVは「CSVを開く」（Ctrl+O）から解析できます。解析後は「計測として保存」で履歴に追加できます。"
                    }
                    StepRow {
                        width: parent.width
                        number: 3
                        title: "結果と履歴を見る"
                        detail: "結果の指標とグラフを確認し、履歴では保存済みRunを開いたり2件を比較できます。"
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
                        height: 54
                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: 18
                            anchors.verticalCenter: parent.verticalCenter
                            text: "ショートカット"
                            color: uiColors.ink
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                        }
                    }

                    PocketRow {
                        width: parent.width
                        title: "計測を停止"
                        glyph: "stop"
                        trailing: "Ctrl+Shift+F12"
                        interactive: false
                        divider: true
                    }
                    PocketRow {
                        width: parent.width
                        title: "CSVを開く"
                        glyph: "folder"
                        trailing: "Ctrl O"
                        interactive: false
                        divider: true
                    }
                    PocketRow {
                        width: parent.width
                        title: "使い方を表示"
                        glyph: "help"
                        trailing: "F1"
                        interactive: false
                        divider: true
                    }
                    PocketRow {
                        width: parent.width
                        title: "グラフを移動"
                        glyph: "chart"
                        trailing: "ドラッグ / ← →"
                        interactive: false
                        divider: true
                    }
                    PocketRow {
                        width: parent.width
                        title: "拡大・縮小"
                        glyph: "zoom"
                        trailing: "ホイール / ＋ －"
                        interactive: false
                        divider: true
                    }
                }
            }

            PocketCard {
                width: parent.width

                contentItem: ColumnLayout {
                    spacing: 8
                    Text {
                        text: "解析について"
                        color: uiColors.ink
                        font.pixelSize: 15
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "解析はすべてこのPC内で行われ、結果は保存済みのRawデータから再生成できます。AI分析文は手動でコピーする形式で、自動送信はありません。"
                        color: uiColors.inkSecondary
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                    }
                    RowLayout {
                        Layout.topMargin: 2
                        spacing: 6
                        PocketGlyph {
                            name: "lock"
                            width: 13
                            height: 13
                            strokeWidth: 1.9
                            strokeColor: uiColors.inkTertiary
                        }
                        Text {
                            text: "ローカル完結 · アカウント不要"
                            color: uiColors.inkTertiary
                            font.pixelSize: 11
                        }
                    }
                }
            }
        }
    }
}
