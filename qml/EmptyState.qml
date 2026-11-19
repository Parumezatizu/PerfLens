import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

UiSurface {
    id: state
    property alias title: titleLabel.text
    property alias detail: detailLabel.text
    property string actionText: ""
    signal actionRequested()
    padding: 24

    contentItem: ColumnLayout {
        spacing: 8
        Rectangle {
            Layout.preferredWidth: 22
            Layout.preferredHeight: 3
            Layout.bottomMargin: 5
            radius: 1.5
            color: titleLabel.palette.accent
        }
        Label {
            id: titleLabel
            Layout.fillWidth: true
            font.pixelSize: 18
            font.weight: Font.DemiBold
            wrapMode: Text.WordWrap
        }
        Label {
            id: detailLabel
            Layout.fillWidth: true
            color: palette.placeholderText
            font.pixelSize: 14
            wrapMode: Text.WordWrap
        }
        UiButton {
            visible: state.actionText !== ""
            text: state.actionText
            onClicked: state.actionRequested()
        }
    }
}
