import QtQuick

Window {
    width: 1100
    height: 500
    visible: true
    color: "#0d1526"
    Canvas {
        id: chart
        width: 1100
        height: 500
        anchors.centerIn: parent
        property var xs: bridge.xs
        property var ys: bridge.ys
        onPaint: {
            var ctx = getContext("2d");
            ctx.clearRect(0, 0, width, height);
            var n = xs.length;
            if (n < 2) return;
            var x0 = xs[0], x1 = xs[n - 1];
            var yMax = 0;
            for (var i = 0; i < ys.length; i++) if (ys[i] > yMax) yMax = ys[i];
            yMax *= 1.1;
            var sx = function(x) { return 20 + (x - x0) / (x1 - x0) * (width - 40); };
            var sy = function(v) { return height - 30 - (v / yMax) * (height - 50); };
            ctx.strokeStyle = "#65d6c4";
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            for (var j = 0; j < n; j++) {
                if (j === 0) ctx.moveTo(sx(xs[j]), sy(ys[j]));
                else ctx.lineTo(sx(xs[j]), sy(ys[j]));
            }
            ctx.stroke();
            ctx.fillStyle = "#ff8c8c";
            for (var k = 0; k < bridge.spikes_x.length; k++) {
                ctx.fillRect(sx(bridge.spikes_x[k]) - 3, sy(bridge.spikes_y[k]) - 3, 6, 6);
            }
            ctx.strokeStyle = "#2c425f";
            ctx.lineWidth = 1;
            ctx.strokeRect(20.5, 20.5, width - 40, height - 50);
        }
        Component.onCompleted: requestPaint()
        Timer {
            interval: 500
            running: true
            repeat: false
            onTriggered: chart.requestPaint()
        }
    }
}
