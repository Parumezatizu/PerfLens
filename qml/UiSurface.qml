import QtQuick
import QtQuick.Controls

Pane {
    id: surface
    property color topColor: uiColors.surfaceTop
    property color bottomColor: uiColors.surfaceBottom
    padding: 16
    background: Rectangle {
        radius: 12
        border.width: 1
        border.color: uiColors.border
        gradient: Gradient {
            GradientStop { position: 0; color: surface.topColor }
            GradientStop { position: 1; color: surface.bottomColor }
        }
    }
}
