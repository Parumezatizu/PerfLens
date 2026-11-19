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
        UiButton {
            text: "サンプルで試す"
            primary: true
            enabled: !results.busy
            onClicked: sampleRequested()
        }
        // Game list is attached in a later step (provider bridge).
        EmptyState {
            Layout.fillWidth: true
            Layout.topMargin: 12
            title: "ゲーム一覧（未接続）"
        }
        UiButton {
            text: "計測を開始"
            enabled: false
            Layout.preferredWidth: 144
        }
        Item { Layout.fillHeight: true }
    }
}
