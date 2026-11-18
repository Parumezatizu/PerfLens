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
    color: palette.window

    // The style's default palette can come from the platform rather than the
    // application. Explicitly inherit the app palette for controls and popups.
    SystemPalette { id: appColors }
    SystemPalette { id: disabledColors; colorGroup: SystemPalette.Disabled }
    palette.window: appColors.window
    palette.windowText: appColors.windowText
    palette.base: appColors.base
    palette.alternateBase: appColors.alternateBase
    palette.text: appColors.text
    palette.button: appColors.button
    palette.buttonText: appColors.buttonText
    palette.placeholderText: appColors.placeholderText
    palette.highlight: appColors.highlight
    palette.highlightedText: appColors.highlightedText
    palette.accent: appColors.accent
    palette.brightText: appColors.windowText
    palette.link: appColors.accent
    palette.linkVisited: "#b3b8ef"
    palette.toolTipBase: appColors.button
    palette.toolTipText: appColors.buttonText
    palette.light: appColors.light
    palette.midlight: appColors.midlight
    palette.mid: appColors.mid
    palette.dark: appColors.dark
    palette.shadow: appColors.shadow
    palette.disabled.windowText: disabledColors.windowText
    palette.disabled.text: disabledColors.text
    palette.disabled.buttonText: disabledColors.buttonText
    palette.disabled.button: disabledColors.button

    FileDialog {
        id: csvDialog
        objectName: "csvDialog"
        title: "計測CSVを開く"
        // Native pickers may stay light even when the application is dark.
        options: FileDialog.DontUseNativeDialog
        popupType: Popup.Item
        nameFilters: ["CSV ファイル (*.csv)"]
        onAccepted: {
            bridge.show("results")
            results.open_csv(selectedFile)
        }
    }

    component HeaderButton: Button {
        font.pixelSize: 14
        implicitWidth: Math.max(80, implicitContentWidth + leftPadding + rightPadding)
        Layout.minimumHeight: 36
        leftPadding: 12
        rightPadding: 12
        opacity: enabled ? 1 : 0.75
    }

    header: ToolBar {
        topPadding: 8
        bottomPadding: 8
        leftPadding: 16
        rightPadding: 16
        background: Rectangle { color: "#16233b" }
        contentItem: RowLayout {
            spacing: 8
            Label {
                text: "PerfLens"
                color: palette.accent
                font.pixelSize: 22
                font.bold: true
            }
            Item { Layout.fillWidth: true }
            HeaderButton {
                text: "ホーム"
                onClicked: bridge.show("home")
            }
            HeaderButton {
                text: "結果"
                onClicked: bridge.show("results")
            }
            HeaderButton {
                text: "CSVを開く"
                font.bold: true
                enabled: !results.busy
                onClicked: csvDialog.open()
            }
            HeaderButton {
                text: "履歴"
                onClicked: bridge.show("history")
            }
            HeaderButton {
                text: "使い方"
                onClicked: bridge.show("help")
            }
        }
    }

    footer: ToolBar {
        topPadding: 8
        bottomPadding: 8
        leftPadding: 16
        rightPadding: 16
        background: Rectangle { color: "#16233b" }
        contentItem: Label {
            text: results.busy ? "CSVを解析中…" : bridge.status
            color: "#93a9c7"
            font.pixelSize: 12
            textFormat: Text.PlainText
            elide: Text.ElideRight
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
