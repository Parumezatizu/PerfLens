import QtQuick
import QtQuick.Controls

Pane {
    id: surface
    property color topColor: "#192941"
    property color bottomColor: "#142137"
    padding: 16
    background: Rectangle {
        radius: 12
        border.width: 1
        border.color: "#30425e"
        gradient: Gradient {
            GradientStop { position: 0; color: surface.topColor }
            GradientStop { position: 1; color: surface.bottomColor }
        }
    }
}
