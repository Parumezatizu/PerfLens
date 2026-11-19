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
        Repeater {
            model: [
                { title: "CSVを開く", detail: "「CSVを開く」（Ctrl+O）で計測済みのCSVを選びます。" },
                { title: "結果を見る", detail: "グラフはドラッグで移動、ホイールで拡大・縮小。キーボードはTabでグラフを選び、←／→・＋／－で操作します。" },
                { title: "サンプルで試す", detail: "CSVがないときは、ホームまたは結果で「サンプルで試す」を選びます。" }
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
                            color: uiColors.accentTile
                            border.color: uiColors.accentTileBorder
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
