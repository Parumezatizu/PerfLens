import QtQuick
import QtQuick.Layouts

Item {
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 16
        PageHeading {
            Layout.fillWidth: true
            section: "HISTORY"
            title: "保存済みの計測"
        }
        EmptyState {
            Layout.fillWidth: true
            title: "履歴は未接続"
        }
        Item { Layout.fillHeight: true }
    }
}
