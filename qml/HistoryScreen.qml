import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 12
        Label {
            text: "保存済みの計測"
            color: palette.windowText
            font.pixelSize: 28
            font.bold: true
        }
        Label {
            text: "（履歴一覧はここに表示されます）"
            color: "#93a9c7"
            font.pixelSize: 12
        }
        Item { Layout.fillHeight: true }
    }
}
