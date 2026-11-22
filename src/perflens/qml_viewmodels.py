"""Display projections and chart viewports, without a Qt dependency."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .analysis import AnalysisResult
from .models import CaptureData
from .presentation import AnalysisPresentation
from .qml_lod import decimate_min_max, slice_window, view_window


def results_summary(presentation: AnalysisPresentation) -> dict[str, str]:
    """Extract headline numbers as display strings from a presentation."""

    metrics = {item.key: item for item in presentation.metrics}

    def metric(key: str) -> str:
        item = metrics.get(key)
        return f"{item.display} {item.unit}" if item is not None and item.value is not None else "—"

    return {
        "average_fps": metric("average_fps"),
        "one_percent_low": metric("one_percent_low"),
        "p95_ms": metric("p95"),
    }


@dataclass(frozen=True, slots=True)
class ChartWindow:
    start: float
    end: float
    xs: list[float]
    ys: list[float]
    spikes_x: list[float]
    spikes_y: list[float]

    @property
    def ymax(self) -> float:
        return max(1.0, max(self.ys, default=0.0), max(self.spikes_y, default=0.0))


class ChartSeries:
    """Retain normalized samples and core candidates for window-local LOD.

    Presentation points are already sampled. Reusing them would lose frames
    even at maximum zoom. Stable time sorting handles CSV timestamp regressions
    without changing the capture or the analysis order.
    """

    def __init__(self, capture: CaptureData, analysis: AnalysisResult) -> None:
        samples = sorted(capture.samples, key=lambda sample: sample.time_seconds)
        stutters = sorted(analysis.stutter_candidates, key=lambda sample: sample.time_seconds)
        self._xs = [float(sample.time_seconds) for sample in samples]
        self._ys = [float(sample.frame_time_ms) for sample in samples]
        self._spikes_x = [float(sample.time_seconds) for sample in stutters]
        self._spikes_y = [float(sample.frame_time_ms) for sample in stutters]
        self._extent = (self._xs[0], self._xs[-1]) if self._xs else ()

    def bounds(
        self, center: float | None = None, span: float | None = None
    ) -> tuple[float, float]:
        return view_window(self._extent, center=center, span=span)

    def zoom_bounds(
        self, start: float, end: float, fraction: float, factor: float
    ) -> tuple[float, float]:
        if not (math.isfinite(fraction) and math.isfinite(factor) and factor > 0):
            return start, end
        left, right = self.bounds()
        fraction = min(max(fraction, 0.0), 1.0)
        span = end - start
        # Avoid an unusable sub-frame scale or a span smaller than the
        # representable distance between timestamps at large absolute times.
        min_span = max(0.05, 4 * math.ulp(right))
        target = min(right - left, max(min_span, span * factor))
        anchor = start + span * fraction
        return self.bounds(anchor + target * (0.5 - fraction), target)

    def window(self, start: float, end: float) -> ChartWindow:
        xs, ys = slice_window(self._xs, self._ys, start, end)
        spikes_x, spikes_y = slice_window(self._spikes_x, self._spikes_y, start, end)
        # Both sources are finite normalized samples from the core (including
        # the copied values in its stutter candidates).
        xs, ys = decimate_min_max(xs, ys, 2000, finite=True)
        spikes_x, spikes_y = decimate_min_max(spikes_x, spikes_y, 500, finite=True)
        return ChartWindow(start, end, xs, ys, spikes_x, spikes_y)
