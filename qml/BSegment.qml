import QtQuick
import QtQuick.Controls

Row {
    id: control
    property var options: []
    property string value: ""
    signal picked(string id)
    readonly property var c: settings.colors

    width: 300
    height: 38
    spacing: 4

    Repeater {
        model: control.options
        delegate: AbstractButton {
            id: choice
            width: (control.width - control.spacing * (control.options.length - 1)) / control.options.length
            height: control.height
            text: modelData.label
            readonly property bool selected: control.value === modelData.id
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus
            Accessible.role: Accessible.RadioButton
            Accessible.checked: selected
            Accessible.name: text
            onClicked: control.picked(modelData.id)
            Keys.onReturnPressed: click()
            Keys.onEnterPressed: click()
            Keys.onLeftPressed: focusPrevious()
            Keys.onRightPressed: focusNext()
            function focusPrevious() {
                if (index > 0) nextItemInFocusChain(false).forceActiveFocus(Qt.BacktabFocusReason)
            }
            function focusNext() {
                if (index + 1 < control.options.length) nextItemInFocusChain(true).forceActiveFocus(Qt.TabFocusReason)
            }
            background: Rectangle {
                radius: 5
                color: choice.selected ? control.c.accentSoft : choice.hovered ? control.c.hover : control.c.surface
                border.width: choice.visualFocus ? 2 : 1
                border.color: choice.visualFocus ? control.c.text : choice.selected ? control.c.accent : control.c.border
            }
            contentItem: Text {
                text: choice.text
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                color: choice.selected ? control.c.accentText : control.c.text
                font.pixelSize: 12
                font.weight: choice.selected ? Font.DemiBold : Font.Normal
                wrapMode: Text.Wrap
            }
            HoverHandler { cursorShape: Qt.PointingHandCursor }
        }
    }
}
