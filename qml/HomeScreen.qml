import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    signal sampleRequested()

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 16
        PageHeading {
            Layout.fillWidth: true
            section: "HOME"
            title: "CSVから計測結果を見る"
        }
        Label {
            text: "右上の「CSVを開く」（Ctrl+O）から計測済みのCSVを選んでください。"
            color: palette.placeholderText
            font.pixelSize: 16
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        UiButton {
            text: "サンプルで試す"
            primary: true
            enabled: !results.busy
            onClicked: sampleRequested()
        }
        // Game list is attached in a later step (provider bridge).
        EmptyState {
            Layout.fillWidth: true
            title: "ゲーム一覧"
            detail: "このプレビューではゲームの選択と計測開始は未接続です。"
        }
        UiButton {
            text: "計測を開始"
            enabled: false
            Layout.preferredWidth: 144
        }
        Item { Layout.fillHeight: true }
    }
}
