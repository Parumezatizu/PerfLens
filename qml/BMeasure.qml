import QtQuick

// B2: dark, single-purpose measurement screen.
Item {
    id: page

    anchors.fill: parent

    readonly property var c: settings.colors
    readonly property var t: settings.strings

    Rectangle {
        anchors.fill: parent
        color: page.c.measureBg
    }

    Column {
        anchors.centerIn: parent
        spacing: 8

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: capture.target_label
            color: page.c.measureText
            font.pixelSize: 20
            font.weight: Font.DemiBold
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: capture.elapsed_text
            color: page.c.measureText
            font.pixelSize: 88
            font.weight: Font.DemiBold
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: page.t["measure.note"]
            color: page.c.measureSub
            font.pixelSize: 12
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: page.t["measure.trimNote"]
            color: page.c.measureSub
            font.pixelSize: 12
            visible: settings.trimEdges
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: page.t["measure.rtssNote"]
            color: page.c.measureSub
            font.pixelSize: 12
            visible: settings.captureBackend === "rtss"
        }
    }

    BButton {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: hint.top
        anchors.bottomMargin: 16
        implicitWidth: 320
        implicitHeight: 56
        label: page.t["measure.stop"]
        onClicked: capture.stop()
    }

    Text {
        id: hint
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 40
        text: settings.stopHotkeyEnabled ? page.t["measure.hint"] : ""
        color: page.c.measureSub
        font.pixelSize: 12
    }
}
