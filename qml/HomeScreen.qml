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
            section: "CAPTURE"
            title: "ゲームを選んでください"
        }
        Label {
            text: "計測したいゲームを起動したまま、一覧から選んで「計測を開始」を押します。"
            color: palette.placeholderText
            font.pixelSize: 16
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        // Game list is attached in a later step (provider bridge).
        EmptyState {
            Layout.fillWidth: true
            title: "ゲーム一覧"
            detail: "このプレビューではゲームを選択できません。計測済みのデータは「CSVを開く」から確認できます。"
        }
        UiButton {
            text: "計測を開始"
            primary: true
            enabled: false
            Layout.preferredWidth: 144
        }
        Item { Layout.fillHeight: true }
    }
}
