import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import QtQuick.Window

// "pocket" preview shell: an iOS-like, light-only front end layered on the
// same bridges as main.qml. Nothing here replaces the Tk or QML screens; it is
// selected only with `perflens gui --toolkit pocket`.
ApplicationWindow {
    id: root

    objectName: "pocketWindow"
    title: "PerfLens"
    // Fit small and high-DPI desktops (e.g. 1024x768 at 150% = 683x512).
    // Headless backends may report 0, so keep a sane fallback.
    readonly property int availableWidth: Screen.desktopAvailableWidth > 0
                                         ? Screen.desktopAvailableWidth : 1280
    readonly property int availableHeight: Screen.desktopAvailableHeight > 0
                                          ? Screen.desktopAvailableHeight : 800
    width: Math.max(600, Math.min(1180, availableWidth - 40))
    height: Math.max(420, Math.min(820, availableHeight - 60))
    minimumWidth: 600
    minimumHeight: 420
    visible: true
    color: uiColors.pageTop

    property bool animationsEnabled: true
    property bool componentReady: false

    readonly property bool canOpenCsv: !csvDialog.visible && !results.busy
    readonly property string statusText: capture.state === "capturing" ? "計測中 " + capture.elapsed_text
                                        : capture.state === "starting" ? "準備中…"
                                        : capture.state === "stopping" ? "解析中…"
                                        : results.busy ? "解析中…"
                                        : results.ready ? "解析完了" : "待機中"

    function openCsvDialog() {
        if (canOpenCsv)
            csvDialog.open();
    }

    Component.onCompleted: root.componentReady = true

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: uiColors.pageTop }
            GradientStop { position: 0.55; color: uiColors.pageMid }
            GradientStop { position: 1; color: uiColors.pageBottom }
        }
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: "#33FFFFFF" }
            GradientStop { position: 0.4; color: "#00FFFFFF" }
        }
    }

    Item {
        id: header
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: 60

        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0; color: "#EBFFFFFF" }
                GradientStop { position: 1; color: "#00FFFFFF" }
            }
        }

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 26
            anchors.rightMargin: 26
            spacing: 10

            Rectangle {
                width: 34
                height: 34
                radius: 11
                gradient: Gradient {
                    GradientStop { position: 0; color: "#4A84FF" }
                    GradientStop { position: 1; color: "#2A4AD0" }
                }

                PocketGlyph {
                    anchors.centerIn: parent
                    name: "oscillo"
                    width: 23
                    height: 23
                    strokeColor: "#FFFFFF"
                    accentColor: "#75FADC"
                }
            }

            Text {
                text: "PerfLens"
                color: uiColors.ink
                font.pixelSize: 16
                font.weight: Font.Bold
                font.letterSpacing: -0.2
            }

            Rectangle {
                height: 18
                radius: 9
                color: "#0F0F172A"
                implicitWidth: pocketTag.implicitWidth + 12

                Text {
                    id: pocketTag
                    anchors.centerIn: parent
                    text: "POCKET"
                    color: uiColors.inkSecondary
                    font.pixelSize: 9
                    font.weight: Font.DemiBold
                    font.letterSpacing: 1.0
                }
            }

            Item { Layout.fillWidth: true }

            Rectangle {
                height: 28
                radius: 14
                color: "#B3FFFFFF"
                border.width: 1
                border.color: uiColors.hairline
                implicitWidth: statusRow.implicitWidth + 24

                RowLayout {
                    id: statusRow
                    anchors.centerIn: parent
                    spacing: 6

                    Rectangle {
                        width: 7
                        height: 7
                        radius: 3.5
                        color: capture.state === "capturing" || capture.state === "starting"
                               || capture.state === "stopping" ? uiColors.coral
                             : results.busy ? uiColors.accent
                             : results.ready ? uiColors.mint : uiColors.inkTertiary
                    }
                    Text {
                        text: root.statusText
                        color: uiColors.inkSecondary
                        font.pixelSize: 11
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                        Layout.maximumWidth: 150
                    }
                }
            }
        }
    }

    StackLayout {
        id: pages
        objectName: "pocketPages"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: header.bottom
        anchors.bottom: parent.bottom
        clip: true

        currentIndex: ["home", "results", "history", "help"].indexOf(bridge.screen)
        onCurrentIndexChanged: {
            if (root.componentReady && root.animationsEnabled)
                pageFade.restart();
        }

        NumberAnimation {
            id: pageFade
            target: pages
            property: "opacity"
            from: 0.2
            to: 1
            duration: 200
            easing.type: Easing.OutCubic
        }

        PocketHome {
            id: homePage
            onCsvRequested: root.openCsvDialog()
        }
        PocketResults {
            id: resultsPage
            onCsvRequested: root.openCsvDialog()
        }
        PocketHistory { id: historyPage }
        PocketHelp { id: helpPage }
    }

    // Content fades under the floating tab bar instead of being cut abruptly.
    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 148
        gradient: Gradient {
            GradientStop { position: 0; color: "#00F2F4F9" }
            GradientStop { position: 0.5; color: "#BFF2F4F9" }
            GradientStop { position: 1; color: "#F7F2F4F9" }
        }
    }

    PocketTabBar {
        id: tabBar
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 20
        width: Math.min(root.width - 48, 470)
    }

    Connections {
        target: capture
        function onStateChanged() {
            if (capture.state === "starting")
                root.showMinimized();
            else if (capture.state === "error" || capture.state === "done")
                root.showNormal();
        }
        function onRestoreRequested() {
            root.showNormal();
            root.raise();
            root.requestActivate();
        }
        function onCompleted() {
            root.showNormal();
            root.raise();
            root.requestActivate();
            bridge.show("results");
        }
    }

    FileDialog {
        id: csvDialog
        objectName: "pocketCsvDialog"
        title: "計測CSVを開く"
        options: FileDialog.DontUseNativeDialog
        popupType: Popup.Item
        nameFilters: ["CSV ファイル (*.csv)"]
        onAccepted: {
            results.open_csv(selectedFile);
            bridge.show("results");
        }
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
}
