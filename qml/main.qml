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
    property bool animationsEnabled: true
    readonly property bool canOpenCsv: !csvDialog.visible && !results.busy
    property bool componentReady: false
    property real startupOpacity: 1
    readonly property real startupFadeOpacity: animationsEnabled ? startupOpacity : 1

    // Keep the window and its input active; fade only the content and bars.
    contentItem.opacity: startupFadeOpacity

    Component.onCompleted: {
        if (animationsEnabled)
            startupFade.start()
        componentReady = true
    }

    NumberAnimation {
        id: startupFade
        target: root
        property: "startupOpacity"
        from: 0
        to: 1
        duration: 500
        easing.type: Easing.OutCubic
    }

    function openCsvDialog() {
        if (canOpenCsv)
            csvDialog.open()
    }

    Shortcut {
        sequence: "Ctrl+O"
        enabled: root.canOpenCsv
        autoRepeat: false
        onActivated: root.openCsvDialog()
    }

    Shortcut {
        sequence: "F1"
        enabled: !csvDialog.visible && bridge.screen !== "help"
        autoRepeat: false
        onActivated: bridge.show("help")
    }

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
    palette.linkVisited: uiColors.visited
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
            results.open_csv(selectedFile)
            bridge.show("results")
        }
    }

    component NavButton: UiButton {
        required property string page
        navigation: true
        current: bridge.screen === page
        implicitWidth: Math.max(64, implicitContentWidth + leftPadding + rightPadding)
        onClicked: bridge.show(page)
    }

    header: ToolBar {
        opacity: root.startupFadeOpacity
        topPadding: 12
        bottomPadding: 12
        leftPadding: 24
        rightPadding: 24
        background: Rectangle {
            color: uiColors.chrome
            Rectangle {
                anchors.bottom: parent.bottom
                width: parent.width
                height: 1
                color: uiColors.border
            }
        }
        contentItem: RowLayout {
            spacing: 6
            RowLayout {
                Layout.rightMargin: 14
                spacing: 8
                Rectangle {
                    Layout.preferredWidth: 28
                    Layout.preferredHeight: 28
                    radius: 8
                    color: uiColors.accentTile
                    border.color: uiColors.accentTileBorder
                    Row {
                        anchors.centerIn: parent
                        spacing: 2
                        Repeater {
                            model: [7, 12, 17]
                            delegate: Rectangle {
                                required property int modelData
                                anchors.bottom: parent.bottom
                                width: 3
                                height: modelData
                                radius: 1.5
                                color: root.palette.accent
                            }
                        }
                    }
                }
                Label {
                    text: "PerfLens"
                    color: palette.windowText
                    font.pixelSize: 22
                    font.weight: Font.DemiBold
                }
            }
            Rectangle {
                Layout.preferredWidth: 1
                Layout.preferredHeight: 24
                Layout.rightMargin: 9
                color: uiColors.divider
            }
            NavButton { text: "ホーム"; page: "home" }
            NavButton { text: "結果"; page: "results" }
            NavButton { text: "履歴"; page: "history" }
            NavButton { text: "使い方"; page: "help" }
            Item { Layout.fillWidth: true }
            UiButton {
                text: "CSVを開く"
                primary: true
                enabled: root.canOpenCsv
                onClicked: root.openCsvDialog()
            }
        }
    }

    footer: ToolBar {
        opacity: root.startupFadeOpacity
        topPadding: 8
        bottomPadding: 8
        leftPadding: 24
        rightPadding: 24
        background: Rectangle {
            color: uiColors.chrome
            Rectangle { width: parent.width; height: 1; color: uiColors.border }
        }
        contentItem: RowLayout {
            spacing: 8
            Rectangle {
                Layout.preferredWidth: 6
                Layout.preferredHeight: 6
                radius: 3
                color: results.busy ? root.palette.accent : root.palette.placeholderText
            }
            Label {
                Layout.fillWidth: true
                text: results.status || "待機中"
                color: palette.placeholderText
                font.pixelSize: 12
                textFormat: Text.PlainText
                elide: Text.ElideRight
            }
        }
    }

    StackLayout {
        id: pages
        property real pageOpacity: 1
        anchors.fill: parent
        opacity: root.animationsEnabled ? pageOpacity : 1
        currentIndex: ["home", "results", "history", "help"].indexOf(bridge.screen)
        // StackLayout switches immediately; this changes only the incoming page's opacity.
        onCurrentIndexChanged: {
            if (root.componentReady && root.animationsEnabled) {
                pageFade.stop()
                pageOpacity = 0
                pageFade.start()
            }
        }
        NumberAnimation {
            id: pageFade
            target: pages
            property: "pageOpacity"
            to: 1
            duration: 400
            easing.type: Easing.OutCubic
        }
        HomeScreen {
            id: homePage
            onSampleRequested: {
                results.open_sample()
                bridge.show("results")
            }
        }
        ResultsScreen { id: resultsPage }
        HistoryScreen { id: historyPage }
        HelpScreen { id: helpPage }
    }
}
