import QtQuick

// Small stroke icon set for the pocket shell. Everything is drawn on the
// 24-unit grid so no binary assets or font glyphs are required.
Canvas {
    id: glyph

    property string name: ""
    property color strokeColor: uiColors.ink
    property color accentColor: glyph.strokeColor
    property real strokeWidth: 1.8

    implicitWidth: 22
    implicitHeight: 22

    onNameChanged: requestPaint()
    onStrokeColorChanged: requestPaint()
    onAccentColorChanged: requestPaint()
    onStrokeWidthChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    onPaint: {
        const ctx = getContext("2d");
        ctx.clearRect(0, 0, width, height);
        ctx.save();
        ctx.scale(width / 24, height / 24);
        ctx.strokeStyle = glyph.strokeColor;
        ctx.fillStyle = glyph.strokeColor;
        ctx.lineWidth = glyph.strokeWidth;
        ctx.lineCap = "round";
        ctx.lineJoin = "round";

        const roundRect = (x, y, w, h, r) => {
            ctx.beginPath();
            ctx.moveTo(x + r, y);
            ctx.lineTo(x + w - r, y);
            ctx.quadraticCurveTo(x + w, y, x + w, y + r);
            ctx.lineTo(x + w, y + h - r);
            ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
            ctx.lineTo(x + r, y + h);
            ctx.quadraticCurveTo(x, y + h, x, y + h - r);
            ctx.lineTo(x, y + r);
            ctx.quadraticCurveTo(x, y, x + r, y);
            ctx.closePath();
        };

        switch (glyph.name) {
        case "home":
            ctx.beginPath();
            ctx.moveTo(3.6, 10.4);
            ctx.lineTo(12, 3.8);
            ctx.lineTo(20.4, 10.4);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(6.2, 9.6);
            ctx.lineTo(6.2, 18.4);
            ctx.quadraticCurveTo(6.2, 20.2, 8, 20.2);
            ctx.lineTo(16, 20.2);
            ctx.quadraticCurveTo(17.8, 20.2, 17.8, 18.4);
            ctx.lineTo(17.8, 9.6);
            ctx.stroke();
            break;
        case "chart":
            ctx.beginPath();
            ctx.moveTo(4.4, 4.4);
            ctx.lineTo(4.4, 19.6);
            ctx.lineTo(20, 19.6);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(7.4, 15.4);
            ctx.lineTo(10.8, 11.6);
            ctx.lineTo(13.8, 14.2);
            ctx.lineTo(18.6, 8.6);
            ctx.stroke();
            break;
        case "clock":
            ctx.beginPath();
            ctx.arc(12, 12, 8, 0, Math.PI * 2);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(12, 7.4);
            ctx.lineTo(12, 12.4);
            ctx.lineTo(15.6, 14.4);
            ctx.stroke();
            break;
        case "help":
            ctx.beginPath();
            ctx.arc(12, 12, 8, 0, Math.PI * 2);
            ctx.stroke();
            ctx.font = "700 11px sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText("?", 12, 12.6);
            break;
        case "folder":
            ctx.beginPath();
            ctx.moveTo(4.6, 9.6);
            ctx.lineTo(4.6, 18.2);
            ctx.quadraticCurveTo(4.6, 19.8, 6.2, 19.8);
            ctx.lineTo(17.8, 19.8);
            ctx.quadraticCurveTo(19.4, 19.8, 19.4, 18.2);
            ctx.lineTo(19.4, 10.4);
            ctx.quadraticCurveTo(19.4, 8.8, 17.8, 8.8);
            ctx.lineTo(12.6, 8.8);
            ctx.lineTo(10.6, 6.4);
            ctx.quadraticCurveTo(10.1, 5.6, 9.2, 5.6);
            ctx.lineTo(6.2, 5.6);
            ctx.quadraticCurveTo(4.6, 5.6, 4.6, 7.2);
            ctx.closePath();
            ctx.stroke();
            break;
        case "sparkle":
            ctx.beginPath();
            ctx.moveTo(11.4, 3.4);
            ctx.quadraticCurveTo(12.8, 9.4, 19.6, 11.6);
            ctx.quadraticCurveTo(12.8, 13.8, 11.4, 19.8);
            ctx.quadraticCurveTo(10, 13.8, 3.2, 11.6);
            ctx.quadraticCurveTo(10, 9.4, 11.4, 3.4);
            ctx.fill();
            ctx.beginPath();
            ctx.arc(18.8, 5.4, 1.5, 0, Math.PI * 2);
            ctx.fill();
            break;
        case "refresh":
            ctx.beginPath();
            ctx.arc(12, 12, 6.8, -Math.PI / 3, Math.PI * 4 / 3);
            ctx.stroke();
            ctx.save();
            ctx.translate(12 + 6.8 * Math.cos(Math.PI * 4 / 3), 12 + 6.8 * Math.sin(Math.PI * 4 / 3));
            ctx.rotate(-Math.PI / 6);
            ctx.beginPath();
            ctx.moveTo(2.6, 0);
            ctx.lineTo(-2.2, -2.8);
            ctx.lineTo(-2.2, 2.8);
            ctx.closePath();
            ctx.fill();
            ctx.restore();
            break;
        case "zoom":
            ctx.beginPath();
            ctx.arc(10.4, 10.4, 5.6, 0, Math.PI * 2);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(14.6, 14.6);
            ctx.lineTo(19.4, 19.4);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(8, 10.4);
            ctx.lineTo(12.8, 10.4);
            ctx.moveTo(10.4, 8);
            ctx.lineTo(10.4, 12.8);
            ctx.stroke();
            break;
        case "check":
            ctx.beginPath();
            ctx.moveTo(5.4, 12.6);
            ctx.lineTo(10.2, 17.2);
            ctx.lineTo(18.6, 7.4);
            ctx.stroke();
            break;
        case "chevron":
            ctx.beginPath();
            ctx.moveTo(9.4, 5.6);
            ctx.lineTo(15.8, 12);
            ctx.lineTo(9.4, 18.4);
            ctx.stroke();
            break;
        case "lock":
            ctx.beginPath();
            ctx.moveTo(7.4, 10.8);
            ctx.lineTo(7.4, 9.2);
            ctx.quadraticCurveTo(7.4, 5.6, 12, 5.6);
            ctx.quadraticCurveTo(16.6, 5.6, 16.6, 9.2);
            ctx.lineTo(16.6, 10.8);
            ctx.stroke();
            roundRect(4.8, 10.8, 14.4, 8.8, 2.4);
            ctx.stroke();
            break;
        case "pad":
            roundRect(3.4, 7.6, 17.2, 9.2, 4.6);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(8.2, 10.6);
            ctx.lineTo(8.2, 13.8);
            ctx.moveTo(6.6, 12.2);
            ctx.lineTo(9.8, 12.2);
            ctx.stroke();
            ctx.beginPath();
            ctx.arc(16, 11.4, 1.1, 0, Math.PI * 2);
            ctx.fill();
            ctx.beginPath();
            ctx.arc(17.6, 13.2, 1.1, 0, Math.PI * 2);
            ctx.fill();
            break;
        case "save":
            roundRect(5.5, 10.6, 13, 8.4, 2.2);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(12, 4.8);
            ctx.lineTo(12, 12.2);
            ctx.moveTo(9.4, 9.7);
            ctx.lineTo(12, 12.3);
            ctx.lineTo(14.6, 9.7);
            ctx.stroke();
            break;
        case "stop":
            roundRect(7.2, 7.2, 9.6, 9.6, 2.2);
            ctx.fill();
            break;
        case "play":
            ctx.beginPath();
            ctx.moveTo(9.2, 6.4);
            ctx.lineTo(18.4, 12);
            ctx.lineTo(9.2, 17.6);
            ctx.closePath();
            ctx.fill();
            break;
        case "oscillo": {
            const big = glyph.width >= 120;
            const mid = glyph.width >= 30;
            const ringWidth = big ? 0.4 : mid ? 0.9 : 2.2;
            const waveWidth = big ? 0.7 : mid ? 1.5 : 2.4;

            ctx.lineWidth = ringWidth;
            ctx.beginPath();
            ctx.arc(12, 12, 9.6, 0, Math.PI * 2);
            ctx.stroke();

            if (mid) {
                ctx.lineWidth = ringWidth * 0.68;
                ctx.globalAlpha = 0.6;
                for (let i = 0; i < 12; i++) {
                    const a = i * Math.PI / 6;
                    ctx.beginPath();
                    ctx.moveTo(12 + 10.7 * Math.cos(a), 12 + 10.7 * Math.sin(a));
                    ctx.lineTo(12 + 11.6 * Math.cos(a), 12 + 11.6 * Math.sin(a));
                    ctx.stroke();
                }
                ctx.globalAlpha = 1;
            }

            ctx.strokeStyle = glyph.accentColor;
            ctx.lineWidth = waveWidth;
            ctx.beginPath();
            ctx.moveTo(5.3, 13);
            ctx.lineTo(8.2, 13);
            ctx.lineTo(9.6, 8.2);
            ctx.lineTo(11.5, 17.3);
            ctx.lineTo(13.4, 10.6);
            ctx.lineTo(15.1, 13);
            ctx.lineTo(18.7, 13);
            ctx.stroke();

            ctx.fillStyle = uiColors.spike;
            ctx.beginPath();
            ctx.arc(11.5, 17.3, big ? 0.4 : mid ? 0.7 : 1.1, 0, Math.PI * 2);
            ctx.fill();
            break;
        }
        case "pulse":
            ctx.beginPath();
            ctx.moveTo(2.4, 12);
            ctx.lineTo(6.2, 12);
            ctx.lineTo(8.4, 7.2);
            ctx.lineTo(11.2, 17);
            ctx.lineTo(13.6, 9.6);
            ctx.lineTo(15.6, 12);
            ctx.lineTo(21.6, 12);
            ctx.stroke();
            break;
        case "gauge":
            ctx.beginPath();
            ctx.arc(12, 13.2, 7.4, Math.PI, Math.PI * 2);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(12, 13.2);
            ctx.lineTo(16.2, 9.6);
            ctx.stroke();
            ctx.beginPath();
            ctx.arc(12, 13.2, 1.6, 0, Math.PI * 2);
            ctx.fill();
            break;
        }
        ctx.restore();
    }

    Accessible.role: Accessible.Graphic
}
