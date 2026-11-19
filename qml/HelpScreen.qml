import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 16
        PageHeading {
            Layout.fillWidth: true
            section: "GUIDE"
            title: "使い方"
        }
        Label {
            text: "計測済みのCSVを開いて解析できます。このプレビューではゲームの選択と計測開始は未接続です。"
            color: palette.placeholderText
            font.pixelSize: 14
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        Repeater {
            model: [
                { title: "CSVを開く", detail: "右上の「CSVを開く」（Ctrl+O）から、計測済みのCSVを選びます。" },
                { title: "結果を確認する", detail: "解析が終わると、平均FPSやフレーム時間のグラフが表示されます。" },
                { title: "CSVが手元にないとき", detail: "ホームまたは結果の空画面で「サンプルで試す」を押します。" }
            ]
            delegate: UiSurface {
                id: step
                required property int index
                required property var modelData
                Layout.fillWidth: true
                contentItem: RowLayout {
                    spacing: 14
                    Label {
                        Layout.alignment: Qt.AlignTop
                        text: "0" + (step.index + 1)
                        color: palette.accent
                        font.pixelSize: 15
                        font.weight: Font.DemiBold
                        padding: 8
                        background: Rectangle {
                            radius: 8
                            color: "#1c393f"
                            border.color: "#355961"
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Label {
                            text: step.modelData.title
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                        }
                        Label {
                            Layout.fillWidth: true
                            text: step.modelData.detail
                            color: palette.placeholderText
                            font.pixelSize: 14
                            wrapMode: Text.Wrap
                        }
                    }
                }
            }
        }
        Item { Layout.fillHeight: true }
    }
}
