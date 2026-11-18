import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

ApplicationWindow {
    id: root
    title: "PerfLens"
    width: 1280
    height: 860
    minimumWidth: 640
    minimumHeight: 560
    visible: true
    color: "#0d1526"

    FileDialog {
        id: csvDialog
        objectName: "csvDialog"
        title: "計測CSVを開く"
        nameFilters: ["CSV ファイル (*.csv)"]
        onAccepted: {
            bridge.show("results")
            results.open_csv(selectedFile)
        }
    }

    header: ToolBar {
        background: Rectangle { color: "#16233b" }
        RowLayout {
            anchors.fill: parent
            anchors.margins: 8
            Label {
                text: "PerfLens"
                color: "#65d6c4"
                font.pixelSize: 22
                font.bold: true
            }
            Item { Layout.fillWidth: true }
            Button {
                text: "ホーム"
                onClicked: bridge.show("home")
            }
            Button {
                text: "結果"
                onClicked: bridge.show("results")
            }
            Button {
                text: "CSVを開く"
                enabled: !results.busy
                onClicked: csvDialog.open()
            }
            Button {
                text: "履歴"
                onClicked: bridge.show("history")
            }
            Button {
                text: "使い方"
                onClicked: bridge.show("help")
            }
        }
    }

    footer: ToolBar {
        background: Rectangle { color: "#16233b" }
        Label {
            text: results.busy ? "CSVを解析中…" : bridge.status
            color: "#93a9c7"
            textFormat: Text.PlainText
            elide: Text.ElideRight
            anchors.verticalCenter: parent.verticalCenter
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.margins: 12
        }
    }

    StackLayout {
        id: pages
        anchors.fill: parent
        currentIndex: ["home", "results", "history", "help"].indexOf(bridge.screen)
        HomeScreen { id: homePage }
        ResultsScreen { id: resultsPage }
        HistoryScreen { id: historyPage }
        HelpScreen { id: helpPage }
    }
}
