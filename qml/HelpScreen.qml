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
            text: "このプレビューで結果を見るには、「CSVを開く」から計測ファイルを選んでください。"
            color: palette.placeholderText
            font.pixelSize: 14
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        Repeater {
            model: [
                { title: "ゲームを選ぶ", detail: "ゲームを起動したまま、一覧から選びます。" },
                { title: "計測する", detail: "「計測を開始」を押してプレイします。" },
                { title: "結果を確認する", detail: "停止すると結果が出ます。止まった場面はあとで確認できます。" }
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
                            wrapMode: Text.WordWrap
                        }
                    }
                }
            }
        }
        Item { Layout.fillHeight: true }
    }
}
