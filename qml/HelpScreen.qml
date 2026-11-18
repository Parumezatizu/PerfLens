import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 12
        Label {
            text: "使い方"
            color: palette.windowText
            font.pixelSize: 28
            font.bold: true
        }
        Label {
            text: "1. ゲームを起動したまま、一覧から選びます。\n2. 「計測を開始」を押してプレイします。\n3. 停止すると結果が出ます。止まった場面はあとで確認できます。"
            color: palette.windowText
            font.pixelSize: 16
            lineHeight: 1.4
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        Item { Layout.fillHeight: true }
    }
}
