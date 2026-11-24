import QtQuick
import QtQuick.Layouts

// One row inside a grouped list card. Charts no badge, IDs, or paths: the
// shell shows the human label only.
Item {
    id: row

    property string title: ""
    property string subtitle: ""
    property string glyph: ""
    property bool selected: false
    property bool divider: false
    property bool interactive: true
    property bool showChevron: false
    property string trailing: ""
    property color trailingColor: uiColors.inkTertiary
    signal clicked()

    implicitHeight: subtitle === "" ? 58 : 66

    Rectangle {
        anchors.fill: parent
        color: row.selected ? uiColors.rowTint
                            : (hover.pressed && row.interactive ? "#140F172A"
                               : hover.containsMouse && row.interactive ? "#0A0F172A" : "transparent")

        Behavior on color {
            ColorAnimation { duration: 120 }
        }
    }

    Rectangle {
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: row.glyph === "" ? 18 : 66
        anchors.rightMargin: 18
        height: 1
        color: uiColors.divider
        visible: row.divider
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 18
        anchors.rightMargin: 18
        spacing: 12

        Rectangle {
            visible: row.glyph !== ""
            Layout.preferredWidth: 36
            Layout.preferredHeight: 36
            radius: 11
            color: row.selected ? "#1F2F6BFF" : uiColors.accentTint

            PocketGlyph {
                anchors.centerIn: parent
                name: row.glyph
                width: 19
                height: 19
                strokeWidth: 1.9
                strokeColor: row.selected ? uiColors.accent : uiColors.inkSecondary
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 1

            Text {
                Layout.fillWidth: true
                text: row.title
                textFormat: Text.PlainText
                color: uiColors.ink
                font.pixelSize: 15
                font.weight: Font.DemiBold
                elide: Text.ElideRight
            }
            Text {
                Layout.fillWidth: true
                visible: row.subtitle !== ""
                text: row.subtitle
                textFormat: Text.PlainText
                color: uiColors.inkTertiary
                font.pixelSize: 12
                elide: Text.ElideRight
            }
        }

        Text {
            visible: row.trailing !== ""
            text: row.trailing
            color: row.trailingColor
            font.pixelSize: 12
            font.weight: Font.DemiBold
        }
        PocketGlyph {
            visible: row.selected
            name: "check"
            width: 18
            height: 18
            strokeWidth: 2.2
            strokeColor: uiColors.accent
        }
        PocketGlyph {
            visible: row.showChevron
            name: "chevron"
            width: 16
            height: 16
            strokeWidth: 1.9
            strokeColor: uiColors.inkTertiary
        }
    }

    Accessible.role: Accessible.Button
    Accessible.name: row.title
    Accessible.checkable: row.selected

    MouseArea {
        id: hover
        anchors.fill: parent
        enabled: row.interactive
        hoverEnabled: true
        cursorShape: row.interactive ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: row.clicked()
    }
}
