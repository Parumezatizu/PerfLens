import QtQuick

// Full-window live measurement surface. No navigation, no card: the timer is
// the only primary object while a capture is running.
Item {
    id: page

    objectName: "bMeasurePage"
    anchors.fill: parent

    readonly property var c: settings.colors
    readonly property var t: settings.strings
    readonly property string mono: Qt.platform.os === "windows" ? "Consolas" : "DejaVu Sans Mono"

    Rectangle {
        anchors.fill: parent
        color: page.c.measureBg
    }

    // Target block
    Column {
        anchors.left: parent.left
        anchors.leftMargin: 40
        anchors.top: parent.top
        anchors.topMargin: 32
        spacing: 4
        Text {
            text: capture.state === "capturing" ? page.t["measure.recording"]
                  : page.t["status." + capture.state] || ""
            color: page.c.measureSub
            font.pixelSize: 10
            font.letterSpacing: 1.4
        }
        Text {
            width: page.width - 80
            elide: Text.ElideMiddle
            textFormat: Text.PlainText
            text: capture.target_label || page.t["topbar.noTarget"]
            color: page.c.measureText
            font.pixelSize: 22
            font.weight: Font.DemiBold
        }
        Text {
            text: page.t["settings.backend"] + "  ·  " + page.t["backend." + capture.effectiveBackend]
            color: page.c.measureSub
            font.pixelSize: 11
        }
    }

    Column {
        anchors.centerIn: parent
        spacing: 10

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: page.t["measure.elapsed"]
            color: page.c.measureSub
            font.pixelSize: 10
            font.letterSpacing: 1.4
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: capture.elapsed_text
            color: page.c.measureText
            font.family: page.mono
            font.pixelSize: 108
            font.weight: Font.DemiBold
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            visible: capture.state === "capturing"
            text: page.t["measure.note"]
            color: page.c.measureSub
            font.pixelSize: 11
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: page.t["measure.trimNote"]
            color: page.c.measureSub
            font.pixelSize: 10
            visible: settings.trimEdges
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: page.t["measure.rtssNote"]
            color: page.c.measureSub
            font.pixelSize: 10
            visible: settings.captureBackend === "rtss"
        }
    }

    BButton {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: hint.top
        anchors.bottomMargin: 20
        implicitWidth: 240
        implicitHeight: 48
        objectName: "bStopButton"
        visible: capture.state === "capturing"
        focus: visible
        label: page.t["measure.stop"]
        onClicked: capture.stop()
    }

    // Starting/stopping run on worker threads; the spinner keeps the screen
    // alive while the clock is not meaningful.
    Row {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: hint.top
        anchors.bottomMargin: 20
        spacing: 8
        visible: capture.state === "starting" || capture.state === "stopping"

        BSpinner {
            size: 16
            arcColor: page.c.measureSub
            anchors.verticalCenter: parent.verticalCenter
        }

        Text {
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, page.width - 100)
            textFormat: Text.PlainText
            elide: Text.ElideRight
            text: capture.message !== "" ? capture.message : page.t["loading"]
            color: page.c.measureSub
            font.pixelSize: 11
        }
    }

    Text {
        id: hint
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 32
        text: settings.stopHotkeyEnabled && capture.state === "capturing" ? page.t["measure.hint"] : ""
        color: page.c.measureSub
        font.pixelSize: 11
    }
}
