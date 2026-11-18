import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 12
        Label {
            text: "ゲームを選んでください"
            color: palette.windowText
            font.pixelSize: 28
            font.bold: true
        }
        Label {
            text: "計測したいゲームを起動したまま、一覧から選んで「計測を開始」を押します。"
            color: "#93a9c7"
            font.pixelSize: 16
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        // Game list is attached in a later step (provider bridge).
        // Placeholder keeps navigation and theming verifiable now.
        Label {
            text: "（ゲーム一覧はここに表示されます）"
            color: "#93a9c7"
            font.pixelSize: 12
        }
        Item { Layout.fillHeight: true }
        Button {
            text: "計測を開始"
            font.pixelSize: 16
            font.bold: true
            enabled: false
            opacity: enabled ? 1 : 0.75
            Layout.fillWidth: true
            Layout.preferredHeight: 64
        }
    }
}
