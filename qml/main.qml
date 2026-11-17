import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: root
    title: "PerfLens"
    width: 1280
    height: 860
    visible: true
    color: "#0d1526"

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
            text: bridge.status
            color: "#93a9c7"
            elide: Text.ElideRight
            anchors.verticalCenter: parent.verticalCenter
            anchors.left: parent.left
            anchors.leftMargin: 12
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
