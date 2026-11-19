import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    signal sampleRequested()

    Component.onCompleted: games.refresh()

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
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 12
            Label {
                Layout.fillWidth: true
                text: "ゲーム候補"
                font.pixelSize: 20
                font.weight: Font.DemiBold
            }
            UiButton {
                objectName: "refreshGamesButton"
                text: "候補を更新"
                enabled: games.can_refresh
                onClicked: games.refresh()
            }
        }

        Label {
            objectName: "gamesStatus"
            Layout.fillWidth: true
            color: palette.placeholderText
            text: games.status
            wrapMode: Text.Wrap
        }

        ListView {
            id: gameList
            objectName: "gameList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            model: games
            visible: count > 0
            clip: true
            activeFocusOnTab: true
            Accessible.name: "ゲーム候補"
            currentIndex: games.selected_row
            keyNavigationEnabled: false
            Keys.onDownPressed: games.select(currentIndex + 1)
            Keys.onUpPressed: games.select(currentIndex - 1)
            ScrollBar.vertical: ScrollBar { id: gameScroll }

            delegate: ItemDelegate {
                required property var game
                required property int index
                objectName: "gameRow" + index
                width: gameList.width - gameScroll.width
                highlighted: games.selected_row === index
                Accessible.name: game.label
                Accessible.description: game.detail
                onClicked: {
                    games.select(index)
                    gameList.forceActiveFocus()
                }
                contentItem: Column {
                    spacing: 3
                    Label {
                        width: parent.width
                        text: game.label
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font.weight: Font.DemiBold
                    }
                    Label {
                        width: parent.width
                        text: game.title
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        visible: text !== ""
                    }
                    Label {
                        width: parent.width
                        text: game.detail
                        textFormat: Text.PlainText
                        color: palette.placeholderText
                        font.pixelSize: 12
                        elide: Text.ElideRight
                        visible: text !== ""
                    }
                }
            }
        }
        Item { Layout.fillHeight: true; visible: !gameList.visible }

        Label {
            objectName: "selectedGameLabel"
            Layout.fillWidth: true
            visible: gameList.visible
            text: games.selected_label ? "選択中: " + games.selected_label : "候補を選択してください。"
            textFormat: Text.PlainText
            elide: Text.ElideRight
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            UiButton {
                objectName: "startCaptureButton"
                text: "計測を開始"
                enabled: false
                Layout.preferredWidth: 144
            }
            Label {
                Layout.fillWidth: true
                text: "計測機能の接続後に開始できます。"
                color: palette.placeholderText
                wrapMode: Text.Wrap
            }
        }
    }
}
