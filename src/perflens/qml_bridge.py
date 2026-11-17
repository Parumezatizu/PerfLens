"""QML-side results bridge: exposes analyzed capture data to QML views.

Pure Qt object mapping; analysis itself stays in the core pipeline.
Headless-testable with QCoreApplication (no scene graph required).
"""

from __future__ import annotations

from typing import Any


def _qt() -> Any:
    try:
        from PySide6.QtCore import QObject, Property, Signal, Slot
    except ImportError as exc:
        raise RuntimeError("PySide6が必要です: pip install PySide6") from exc
    return QObject, Property, Signal, Slot


class ResultsBridge:
    """One analyzed capture, exposed as QML-bindable properties."""

    def __init__(self) -> None:
        QObject, Property, Signal, Slot = _qt()

        class _Bridge(QObject):
            changed = Signal()

            def __init__(self) -> None:
                super().__init__()
                self._title = ""
                self._subtitle = ""
                self._average_fps = "—"
                self._low1_fps = "—"
                self._p95_ms = "—"
                self._xs: list = []
                self._ys: list = []
                self._spikes_x: list = []
                self._spikes_y: list = []
                self._note = ""
                self._threshold_ms = 30.0

            def _get(self, name: str) -> Any:
                return getattr(self, "_" + name)

            title = Property(str, lambda self: self._get("title"), notify=changed)
            subtitle = Property(str, lambda self: self._get("subtitle"), notify=changed)
            average_fps = Property(str, lambda self: self._get("average_fps"), notify=changed)
            low1_fps = Property(str, lambda self: self._get("low1_fps"), notify=changed)
            p95_ms = Property(str, lambda self: self._get("p95_ms"), notify=changed)
            xs = Property("QVariantList", lambda self: self._xs, notify=changed)
            ys = Property("QVariantList", lambda self: self._ys, notify=changed)
            spikes_x = Property("QVariantList", lambda self: self._spikes_x, notify=changed)
            spikes_y = Property("QVariantList", lambda self: self._spikes_y, notify=changed)
            note = Property(str, lambda self: self._get("note"), notify=changed)

            @Slot(str, result=bool)
            def load_csv(self, path: str) -> bool:
                from perflens.analysis import AnalysisPipeline
                from perflens.diagnostics import BottleneckAnalyzer
                from perflens.presentation import analyze_capture_file_with_data
                from perflens.qml_viewmodels import (
                    chart_series,
                    results_summary,
                    verdict_for,
                )

                try:
                    presentation, _capture, analysis = analyze_capture_file_with_data(path)
                    diagnostic = BottleneckAnalyzer().analyze(_capture, analysis)
                    self._threshold_ms = analysis.summary.stutter_threshold_ms
                    series = chart_series(presentation)
                    self._xs_all = list(series["xs"])
                    self._ys_all = list(series["ys"])
                    verdict = verdict_for(diagnostic.kind, str(diagnostic.confidence))
                    summary = results_summary(presentation)
                    self._title = "計測結果"
                    self._subtitle = verdict["subtitle"]
                    self._headline = verdict["title"]
                    self._average_fps = str(summary["average_fps"])
                    self._low1_fps = str(summary["one_percent_low"])
                    self._p95_ms = str(summary["p95_ms"])
                    self._apply_window()
                    self._note = ""
                    self.changed.emit()
                    return True
                except Exception as exc:  # noqa: BLE001 - surfaced to QML status
                    self._note = f"読み込めませんでした: {exc}"
                    self.changed.emit()
                    return False

            @Slot(float, float)
            def set_window(self, center: float, span: float) -> None:
                from perflens.qml_lod import slice_window, view_window

                if not hasattr(self, "_xs_all"):
                    return
                start, end = view_window(self._xs_all, center=center, span=span)
                xs, ys = slice_window(self._xs_all, self._ys_all, start, end)
                self._publish(xs, ys)
                self.changed.emit()

            def _publish(self, xs: list, ys: list) -> None:
                from perflens.qml_lod import decimate_min_max, iter_bucket_spikes

                dx, dy = decimate_min_max(xs, ys, 2000)
                self._xs = dx
                self._ys = dy
                spikes = iter_bucket_spikes(xs, ys, threshold_ms=self._threshold_ms)
                self._spikes_x = [s for s, _ in spikes]
                self._spikes_y = [v for _, v in spikes]

            def _apply_window(self) -> None:
                self._publish(self._xs_all, self._ys_all)

        self._impl = _Bridge()

        # Convenience aliases used by QML/tests.
        self.title = ""
        self.headline = ""

    @property
    def qobject(self) -> Any:
        """The QObject to expose as the ``results`` context property."""

        return self._impl


__all__ = ["ResultsBridge"]
