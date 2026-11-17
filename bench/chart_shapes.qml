import QtQuick
import QtQuick.Shapes

Window {
    width: 1100
    height: 500
    visible: true
    color: "#0d1526"
    Shape {
        id: chart
        width: 1100
        height: 500
        anchors.centerIn: parent
        property var xs: bridge.xs
        property var ys: bridge.ys
        property real x0: 0
        property real x1: 1
        property real yMax: 1
        Component.onCompleted: {
            var n = xs.length;
            x0 = xs[0];
            x1 = xs[n - 1];
            var m = 0;
            for (var i = 0; i < ys.length; i++) if (ys[i] > m) m = ys[i];
            yMax = m * 1.1;
            var pts = [];
            for (var j = 0; j < n; j++) {
                pts.push(Qt.point(
                    20 + (xs[j] - x0) / (x1 - x0) * (width - 40),
                    height - 30 - (ys[j] / yMax) * (height - 50)
                ));
            }
            line.path = pts;
            spikeRepeater.model = bridge.spikes_x.length;
        }
        ShapePath {
            strokeColor: "#65d6c4"
            strokeWidth: 1.5
            fillColor: "transparent"
            PathPolyline {
                id: line
                path: []
            }
        }
    }
    Repeater {
        id: spikeRepeater
        model: 0
        delegate: Rectangle {
            required property int index
            width: 6
            height: 6
            radius: 3
            color: "#ff8c8c"
            x: 20 + (bridge.spikes_x[index] - chart.x0) / (chart.x1 - chart.x0) * (chart.width - 40) - 3
            y: chart.height - 30 - (bridge.spikes_y[index] / chart.yMax) * (chart.height - 50) - 3
        }
    }
}
