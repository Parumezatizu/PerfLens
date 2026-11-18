"""Map completed analysis to Qt properties; never infer a diagnosis here."""

from __future__ import annotations

import math
from typing import Any

from .presentation import analyze_capture_file_with_data
from .qml_viewmodels import ChartSeries, ChartWindow, results_summary


def _read_results(path: str) -> tuple[dict[str, str], ChartSeries, ChartWindow]:
    presentation, capture, analysis = analyze_capture_file_with_data(path)
    summary = results_summary(presentation)
    summary.update(
        title=presentation.title,
        subtitle=presentation.summary,
        source=presentation.source_label,
        confidence=presentation.confidence_label,
    )
    series = ChartSeries(capture, analysis)
    return summary, series, series.window(*series.bounds())


class ResultsBridge:
    """Own the QObject exposed as the ``results`` QML context property."""

    def __init__(self) -> None:
        from PySide6.QtCore import (
            QObject, Property, QRunnable, QThreadPool, Qt, QUrl, Signal, Slot,
        )

        class _ReadJob(QRunnable):
            def __init__(self, path, done):
                super().__init__()
                self.path = path
                self.done = done

            def run(self) -> None:
                try:
                    loaded = _read_results(self.path)
                except Exception as exc:
                    self.done.emit(None, f"読み込めませんでした: {exc}")
                else:
                    self.done.emit(loaded, "")

        class _Bridge(QObject):
            changed = Signal()
            chartChanged = Signal()
            busyChanged = Signal()
            _readDone = Signal(object, str)

            def __init__(self) -> None:
                super().__init__()
                self._summary: dict[str, str] = {}
                self._series: ChartSeries | None = None
                self._window = ChartWindow(0.0, 1.0, [], [], [], [])
                self._note = ""
                self._busy = False
                self._pool = QThreadPool(self)
                self._readDone.connect(self._finish_load, Qt.ConnectionType.QueuedConnection)

            title = Property(str, lambda self: self._summary.get("title", ""), notify=changed)
            subtitle = Property(str, lambda self: self._summary.get("subtitle", ""), notify=changed)
            source = Property(str, lambda self: self._summary.get("source", ""), notify=changed)
            confidence = Property(str, lambda self: self._summary.get("confidence", ""), notify=changed)
            average_fps = Property(str, lambda self: self._summary.get("average_fps", "—"), notify=changed)
            low1_fps = Property(str, lambda self: self._summary.get("one_percent_low", "—"), notify=changed)
            p95_ms = Property(str, lambda self: self._summary.get("p95_ms", "—"), notify=changed)
            note = Property(str, lambda self: self._note, notify=changed)
            ready = Property(bool, lambda self: self._series is not None, notify=changed)
            busy = Property(bool, lambda self: self._busy, notify=busyChanged)

            xs = Property("QVariantList", lambda self: self._window.xs, notify=chartChanged)
            ys = Property("QVariantList", lambda self: self._window.ys, notify=chartChanged)
            spikes_x = Property("QVariantList", lambda self: self._window.spikes_x, notify=chartChanged)
            spikes_y = Property("QVariantList", lambda self: self._window.spikes_y, notify=chartChanged)
            window_start = Property(float, lambda self: self._window.start, notify=chartChanged)
            window_end = Property(float, lambda self: self._window.end, notify=chartChanged)
            ymax = Property(float, lambda self: self._window.ymax, notify=chartChanged)
            max_label = Property(str, lambda self: f"{self._window.ymax:.1f} ms", notify=chartChanged)
            start_label = Property(str, lambda self: f"{self._window.start:.2f} 秒", notify=chartChanged)
            end_label = Property(str, lambda self: f"{self._window.end:.2f} 秒", notify=chartChanged)
            has_points = Property(bool, lambda self: bool(self._window.xs), notify=chartChanged)

            @Slot(QUrl)
            def open_csv(self, url: QUrl) -> None:
                if self._busy:
                    return
                path = url.toLocalFile()
                if not path:
                    self._finish_load(None, "ローカルのCSVファイルを選んでください")
                    return
                self._note = ""
                self._busy = True
                self.changed.emit()
                self.busyChanged.emit()
                self._pool.start(_ReadJob(path, self._readDone))

            def load_csv(self, path: str) -> bool:
                """Synchronous entry for callers outside QML."""
                if self._busy:
                    return False
                try:
                    loaded = _read_results(path)
                except Exception as exc:
                    self._finish_load(None, f"読み込めませんでした: {exc}")
                    return False
                self._finish_load(loaded, "")
                return True

            @Slot(object, str)
            def _finish_load(self, loaded, note: str) -> None:
                if loaded is not None:
                    self._summary, self._series, self._window = loaded
                self._note = note
                was_busy, self._busy = self._busy, False
                self.changed.emit()
                if loaded is not None:
                    self.chartChanged.emit()
                if was_busy:
                    self.busyChanged.emit()

            def _show_window(self, start: float, end: float) -> None:
                if self._series is not None and (start, end) != (self._window.start, self._window.end):
                    self._window = self._series.window(start, end)
                    self.chartChanged.emit()

            @Slot(float, float)
            def set_window(self, center: float, span: float) -> None:
                if self._series is not None and math.isfinite(center) and math.isfinite(span) and span > 0:
                    self._show_window(*self._series.bounds(center, span))

            @Slot(float)
            def pan_by(self, fraction: float) -> None:
                start, end = self._window.start, self._window.end
                span = end - start
                self.set_window(start + span * (0.5 + fraction), span)

            @Slot(float, float)
            def zoom_at(self, fraction: float, factor: float) -> None:
                if self._series is not None:
                    self._show_window(*self._series.zoom_bounds(
                        self._window.start, self._window.end, fraction, factor
                    ))

            @Slot()
            def reset_window(self) -> None:
                if self._series is not None:
                    self._show_window(*self._series.bounds())

        self._impl = _Bridge()

    @property
    def qobject(self) -> Any:
        return self._impl

    def load_csv(self, path: str) -> bool:
        return self._impl.load_csv(path)

    def wait_for_load(self, timeout_ms: int = 5000) -> None:
        """Wait briefly for a worker read; never block shutdown indefinitely.

        Cooperative cancel is backlog (Astra review): a huge CSV can still
        take up to timeout_ms to close. The job holds the receiver alive,
        so a late finish cannot emit into a destroyed object.
        """
        self._impl._pool.waitForDone(max(0, int(timeout_ms)))


__all__ = ["ResultsBridge"]
