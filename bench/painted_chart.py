"""QQuickPaintedItem line chart (LGPL-clean custom drawing)."""

from PySide6.QtCore import Property, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtQuick import QQuickPaintedItem


BG = QColor(13, 21, 38)
LINE = QColor(101, 214, 196)
SPIKE = QColor(255, 140, 140)
FRAME = QColor(44, 66, 95)


class PaintedChart(QQuickPaintedItem):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAntialiasing(True)
        self.setRenderTarget(QQuickPaintedItem.RenderTarget.FramebufferObject)
        self._xs: list = []
        self._ys: list = []
        self._spikes_x: list = []
        self._spikes_y: list = []

    def setData(self, xs, ys, spikes_x, spikes_y):
        self._xs = list(xs)
        self._ys = list(ys)
        self._spikes_x = list(spikes_x)
        self._spikes_y = list(spikes_y)
        self.update()

    def paint(self, painter: QPainter):
        rect = self.boundingRect()
        painter.fillRect(rect, BG)
        n = len(self._xs)
        if n < 2:
            return
        left, top, right, bottom = 20.0, 20.0, rect.width() - 20.0, rect.height() - 30.0
        x0, x1 = self._xs[0], self._xs[-1]
        y_max = max(self._ys) * 1.1 if self._ys else 1.0
        if y_max <= 0:
            y_max = 1.0
        sx = (right - left) / max(1e-9, x1 - x0)
        sy = (bottom - top) / y_max
        pen = QPen(LINE)
        pen.setWidthF(1.5)
        painter.setPen(pen)
        previous = None
        for x, y in zip(self._xs, self._ys):
            point = (left + (x - x0) * sx, bottom - y * sy)
            if previous is not None:
                painter.drawLine(previous[0], previous[1], point[0], point[1])
            previous = point
        painter.setPen(Qt.NoPen)
        painter.setBrush(SPIKE)
        for x, y in zip(self._spikes_x, self._spikes_y):
            px = left + (x - x0) * sx
            py = bottom - y * sy
            painter.drawEllipse(px - 3, py - 3, 6, 6)
        painter.setPen(FRAME)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(left, top, right - left, bottom - top)
