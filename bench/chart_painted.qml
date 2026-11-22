import QtQuick
import PerfLensChart 1.0

Window {
    width: 1100
    height: 500
    visible: true
    color: "#0d1526"
    PaintedChart {
        id: chart
        anchors.fill: parent
    }
}
