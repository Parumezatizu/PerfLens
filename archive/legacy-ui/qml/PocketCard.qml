import QtQuick
import QtQuick.Controls

// Rounded white surface with a hairline border and a layered "soft shadow"
// (no blur effect: two low-alpha rings are cheap and render identically on
// every platform).
Pane {
    id: card

    property int radius: 24
    property bool elevated: true
    property color fillColor: "#FFFFFF"
    property color lineColor: uiColors.hairline

    topPadding: 18
    bottomPadding: 18
    leftPadding: 18
    rightPadding: 18

    background: Item {
        Rectangle {
            visible: card.elevated
            anchors.fill: parent
            anchors.margins: -6
            radius: card.radius + 7
            color: "#050F172A"
        }
        Rectangle {
            visible: card.elevated
            anchors.fill: parent
            anchors.margins: -2
            radius: card.radius + 3
            color: "#080F172A"
        }
        Rectangle {
            anchors.fill: parent
            radius: card.radius
            color: card.fillColor
            border.width: 1
            border.color: card.lineColor
        }
    }
}
