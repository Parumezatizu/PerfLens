"""Qt-facing view models for analysis results (thin, no analysis logic).

Pure helpers are unit-tested headless.  The QObject wrapper needs only
QCoreApplication, so it stays out of widgets and offscreen concerns.
"""

from __future__ import annotations

from typing import Any

from .analysis import AnalysisResult
from .diagnostics import BottleneckDiagnostic
from .dpg_viewmodels import format_fps, format_ms, verdict_tone
from .presentation import AnalysisPresentation


def results_summary(presentation: AnalysisPresentation) -> dict[str, Any]:
    """Extract headline numbers as display strings from a presentation."""

    def metric(key: str) -> float | None:
        for item in presentation.metrics:
            if item.key == key:
                try:
                    return float(item.value) if item.value is not None else None
                except (TypeError, ValueError):
                    return None
        return None

    average = metric("average_fps")
    low1 = metric("one_percent_low")
    p95 = metric("p95")
    return {
        "average_fps": format_fps(average),
        "one_percent_low": format_fps(low1),
        "p95_ms": format_ms(p95),
    }


def verdict_for(diagnostic_kind: str, confidence: str) -> dict[str, str]:
    """Map a diagnostic kind to friendly QML headline text."""

    title, subtitle = verdict_tone(diagnostic_kind, confidence)
    return {"title": title, "subtitle": subtitle}


def chart_series(presentation: AnalysisPresentation) -> dict[str, list[float]]:
    """Flatten downsampled points for QML (x seconds, y ms, spike flags)."""

    xs: list[float] = []
    ys: list[float] = []
    stutter_flags: list[bool] = []
    for point in presentation.points:
        xs.append(float(point.time_seconds))
        ys.append(float(point.frame_time_ms))
        stutter_flags.append(bool(point.stutter_candidate))
    return {"xs": xs, "ys": ys, "stutter": stutter_flags}


__all__ = [
    "chart_series",
    "results_summary",
    "verdict_for",
]
