import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    id: heading
    property alias title: titleLabel.text
    property alias section: sectionLabel.text
    Layout.fillHeight: false
    spacing: 12
    transform: EntranceMotion { target: heading }

    Rectangle {
        Layout.preferredWidth: 3
        Layout.fillHeight: true
        Layout.topMargin: 2
        Layout.bottomMargin: 2
        radius: 1.5
        color: titleLabel.palette.accent
    }
    ColumnLayout {
        Layout.fillWidth: true
        spacing: 3
        Label {
            id: sectionLabel
            color: palette.accent
            font.pixelSize: 12
            font.weight: Font.DemiBold
            font.letterSpacing: 1.5
        }
        Label {
            id: titleLabel
            Layout.fillWidth: true
            font.pixelSize: 28
            font.weight: Font.DemiBold
            wrapMode: Text.WordWrap
        }
    }
}
