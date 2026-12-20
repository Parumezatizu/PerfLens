"""Detect and exclude background, idle/waiting, and loading-like intervals.

The raw capture is never modified.  Detection is deterministic from frame
telemetry (and, for live captures, an observed foreground timeline).  Every
excluded interval records its time range and basis, and a filter that would
remove every frame falls back to the original capture with an explicit note.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, replace
from statistics import fmean
from typing import Iterable

from .foreground import ForegroundTimeline
from .models import CaptureData, FrameSample


ACTIVITY_FILTER_VERSION = 1

FOREGROUND_BACKGROUND = "foreground_background"
LOW_POWER_STABLE_FPS = "low_power_stable_fps"
LOADING_LIKE_STALL = "loading_like_stall"

# "Clearly not full power" uses GPU busy time because PresentMon's CPUBusy
# includes the wait until Present and can be near 100% even on a capped or
# idle screen.  A 50% threshold is conservative: a game running at its 144 Hz
# cap with ~60-70% GPU load stays in the analysis, while menus/loading/background
# screens with clear GPU headroom are excluded.
_LOW_POWER_GPU_MAX = 0.50
_LOW_POWER_GPU_PERCENT_MAX = 50.0
_MIN_TELEMETRY_COVERAGE = 0.70
_MIN_WINDOW_FRAMES = 20
_WINDOW_SECONDS = 2.0
_WINDOW_HOP_SECONDS = 0.5
_STABLE_P95_P50_MAX = 1.12
_STABLE_P99_P50_MAX = 1.25
_STABLE_MEAN_DEVIATION_MAX = 0.08
_STALL_MIN_MS = 30.0
_STALL_MERGE_GAP_SECONDS = 1.0
_LOADING_ADJACENCY_SECONDS = 1.0
_LOADING_GPU_IDLE_MAX = 0.25
_LOADING_GPU_PERCENT_MAX = 25.0
_LOADING_CPU_IDLE_MAX = 0.25
_LOADING_CPU_PERCENT_MAX = 25.0


@dataclass(frozen=True, slots=True)
class ActivityInterval:
    """One interval removed from (or proposed for) analysis, with its basis."""

    start_seconds: float
    end_seconds: float
    basis: str
    detail: str = ""
    frame_count: int = 0

    def to_json(self) -> dict[str, object]:
        return {
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
            "basis": self.basis,
            "detail": self.detail,
            "frame_count": self.frame_count,
        }


@dataclass(frozen=True, slots=True)
class ActivityFilterReport:
    """Auditable record of automatic non-gameplay frame exclusions."""

    intervals: tuple[ActivityInterval, ...] = ()
    applied: bool = False
    excluded_frame_count: int = 0
    included_frame_count: int = 0
    candidate_frame_count: int = 0
    note: str = ""

    def to_json(self) -> dict[str, object]:
        return {
            "schema_version": ACTIVITY_FILTER_VERSION,
            "applied": self.applied,
            "intervals": [item.to_json() for item in self.intervals],
            "excluded_frame_count": self.excluded_frame_count,
            "included_frame_count": self.included_frame_count,
            "candidate_frame_count": self.candidate_frame_count,
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class ActivityFilterResult:
    capture: CaptureData
    report: ActivityFilterReport


def filter_capture_activity(
    capture: CaptureData,
    *,
    foreground_timeline: ForegroundTimeline | None = None,
    first_frame_qpc: int | None = None,
    qpc_frequency: int | None = None,
    stored_intervals: Iterable[ActivityInterval] | None = None,
) -> ActivityFilterResult:
    """Return a capture without non-gameplay frames plus its exclusion record."""

    if not isinstance(capture, CaptureData):
        raise TypeError("captureはCaptureDataである必要があります")
    if not capture.samples:
        return ActivityFilterResult(
            capture,
            ActivityFilterReport(included_frame_count=0),
        )

    if stored_intervals is not None:
        intervals = _merge_intervals(tuple(stored_intervals))
    else:
        base: list[ActivityInterval] = []
        if foreground_timeline is not None:
            base.extend(
                foreground_background_intervals(
                    capture,
                    foreground_timeline,
                    first_frame_qpc=first_frame_qpc,
                    qpc_frequency=qpc_frequency,
                )
            )
        idle = _low_power_stable_intervals(capture.samples)
        base.extend(idle)
        base.extend(_loading_like_intervals(capture.samples, tuple(base)))
        intervals = _merge_intervals(tuple(base))

    finalized: list[ActivityInterval] = []
    for interval in intervals:
        count = sum(
            1
            for sample in capture.samples
            if interval.start_seconds <= sample.time_seconds <= interval.end_seconds
        )
        if count == 0:
            continue
        finalized.append(
            ActivityInterval(
                interval.start_seconds,
                interval.end_seconds,
                interval.basis,
                interval.detail,
                count,
            )
        )
    finalized_tuple = tuple(finalized)
    excluded = {
        sample.frame_index
        for sample in capture.samples
        if any(
            item.start_seconds <= sample.time_seconds <= item.end_seconds
            for item in finalized_tuple
        )
    }
    candidate_count = len(excluded)
    if not finalized_tuple or candidate_count == 0:
        return ActivityFilterResult(
            capture,
            ActivityFilterReport(
                intervals=finalized_tuple,
                applied=False,
                excluded_frame_count=0,
                included_frame_count=len(capture.samples),
                candidate_frame_count=0,
            ),
        )

    kept = tuple(sample for sample in capture.samples if sample.frame_index not in excluded)
    if len(kept) < 2:
        note = (
            f"待機・背景の可能性がある区間が全フレーム（{candidate_count}枚）を覆うため、"
            "自動除外せず元の統計を表示しています。"
        )
        return ActivityFilterResult(
            capture,
            ActivityFilterReport(
                intervals=finalized_tuple,
                applied=False,
                excluded_frame_count=0,
                included_frame_count=len(capture.samples),
                candidate_frame_count=candidate_count,
                note=note,
            ),
        )

    filtered = replace(capture, samples=kept)
    note = (
        f"待機・背景の可能性がある{len(finalized_tuple)}区間"
        f"（{candidate_count}フレーム）を解析対象から除外しました。"
        "元のCSVはそのまま残ります。"
    )
    return ActivityFilterResult(
        filtered,
        ActivityFilterReport(
            intervals=finalized_tuple,
            applied=True,
            excluded_frame_count=candidate_count,
            included_frame_count=len(kept),
            candidate_frame_count=candidate_count,
            note=note,
        ),
    )


def foreground_background_intervals(
    capture: CaptureData,
    timeline: ForegroundTimeline,
    *,
    first_frame_qpc: int | None,
    qpc_frequency: int | None,
) -> tuple[ActivityInterval, ...]:
    """Map observed non-foreground QPC intervals onto capture time."""

    if not timeline.supported or not capture.samples:
        return ()
    frequency = qpc_frequency or timeline.qpc_frequency
    if (
        isinstance(frequency, bool)
        or not isinstance(frequency, int)
        or frequency <= 0
        or isinstance(first_frame_qpc, bool)
        or not isinstance(first_frame_qpc, int)
    ):
        return ()
    capture_start = min(sample.time_seconds for sample in capture.samples)
    capture_end = max(sample.time_seconds for sample in capture.samples)
    pad_seconds = max(0.0, timeline.sample_interval_ms / 1000.0)
    result: list[ActivityInterval] = []
    for interval in timeline.intervals:
        if interval.state != "background":
            continue
        start = (interval.start_qpc - first_frame_qpc) / frequency
        end = (interval.end_qpc - first_frame_qpc) / frequency
        if interval.initially_background:
            start = min(start, capture_start)
        else:
            # The game may have lost foreground anytime since the previous
            # sample, so exclude one sampling interval on the start side.
            start -= pad_seconds
        start = max(capture_start, start)
        end = min(capture_end, end)
        if end < capture_start or start > capture_end:
            continue
        if end < start:
            end = start
        detail = (
            f"対象プロセスが前面でない区間（{timeline.sample_interval_ms}ms間隔の観測、"
            "開始側は観測間隔1つ分を拡張）"
        )
        result.append(ActivityInterval(start, end, FOREGROUND_BACKGROUND, detail))
    return tuple(result)


def _low_power_stable_intervals(
    samples: Iterable[FrameSample],
) -> tuple[ActivityInterval, ...]:
    ordered = sorted(samples, key=lambda sample: (sample.time_seconds, sample.frame_index))
    if len(ordered) < _MIN_WINDOW_FRAMES:
        return ()
    times = [float(sample.time_seconds) for sample in ordered]
    span = times[-1] - times[0]
    if not math.isfinite(span) or span <= 0.0:
        return ()
    window = min(_WINDOW_SECONDS, span)
    if span > window:
        starts: list[float] = []
        cursor = times[0]
        while cursor < times[-1] - window:
            starts.append(cursor)
            cursor += _WINDOW_HOP_SECONDS
        starts.append(times[-1] - window)
    else:
        starts = [times[0]]

    found: list[ActivityInterval] = []
    for start in starts:
        end = start + window
        lo = bisect.bisect_left(times, start - 1e-9)
        hi = bisect.bisect_right(times, end + 1e-9)
        if hi - lo < _MIN_WINDOW_FRAMES:
            continue
        window_samples = ordered[lo:hi]
        detail = _stable_low_power_detail(window_samples)
        if detail is None:
            continue
        found.append(
            ActivityInterval(
                float(window_samples[0].time_seconds),
                float(window_samples[-1].time_seconds),
                LOW_POWER_STABLE_FPS,
                detail,
            )
        )
    return _merge_intervals(tuple(found))


def _stable_low_power_detail(samples: list[FrameSample]) -> str | None:
    count = len(samples)
    frame_times = [sample.frame_time_ms for sample in samples]
    p50 = _ordered_percentile(sorted(frame_times), 0.50)
    p95 = _ordered_percentile(sorted(frame_times), 0.95)
    p99 = _ordered_percentile(sorted(frame_times), 0.99)
    if not all(math.isfinite(value) and value > 0.0 for value in (p50, p95, p99)):
        return None
    mean = fmean(frame_times)
    if not math.isfinite(mean) or mean <= 0.0:
        return None
    if (
        p95 / p50 > _STABLE_P95_P50_MAX
        or p99 / p50 > _STABLE_P99_P50_MAX
        or abs(mean / p50 - 1.0) > _STABLE_MEAN_DEVIATION_MAX
    ):
        return None

    minimum = max(5, math.ceil(count * _MIN_TELEMETRY_COVERAGE))
    gpu_pairs = [
        (sample.gpu_busy_ms, sample.frame_time_ms)
        for sample in samples
        if sample.gpu_busy_ms is not None
    ]
    load_text: str | None = None
    if len(gpu_pairs) >= minimum:
        total_frame = math.fsum(frame for _, frame in gpu_pairs)
        if total_frame <= 0.0:
            return None
        ratio = math.fsum(busy for busy, _ in gpu_pairs) / total_frame
        if ratio <= _LOW_POWER_GPU_MAX:
            load_text = f"GPU Busy約{ratio * 100.0:.0f}%"
    else:
        gpu_percent = [
            sample.gpu_busy_percent
            for sample in samples
            if sample.gpu_busy_percent is not None
        ]
        if len(gpu_percent) >= minimum:
            average = fmean(gpu_percent)
            if average <= _LOW_POWER_GPU_PERCENT_MAX:
                load_text = f"GPU使用率約{average:.0f}%"
    if load_text is None:
        return None
    fps = 1000.0 / p50
    return (
        f"{load_text}・フレーム間隔が安定（約{fps:.1f}FPS、"
        f"p95/p50={p95 / p50:.2f}、p99/p50={p99 / p50:.2f}）"
    )


def _loading_like_intervals(
    samples: Iterable[FrameSample],
    existing: tuple[ActivityInterval, ...],
) -> tuple[ActivityInterval, ...]:
    ordered = sorted(samples, key=lambda sample: (sample.time_seconds, sample.frame_index))
    if len(ordered) < _MIN_WINDOW_FRAMES:
        return ()
    frame_times = sorted(sample.frame_time_ms for sample in ordered)
    p50 = _ordered_percentile(frame_times, 0.50)
    threshold = max(p50 * 2.0, _STALL_MIN_MS)
    stall_frames = [sample for sample in ordered if sample.frame_time_ms >= threshold]
    if not stall_frames:
        return ()
    episodes: list[list[FrameSample]] = []
    current: list[FrameSample] = []
    for frame in stall_frames:
        if current and frame.time_seconds - current[-1].time_seconds >= _STALL_MERGE_GAP_SECONDS:
            episodes.append(current)
            current = []
        current.append(frame)
    if current:
        episodes.append(current)

    result: list[ActivityInterval] = []
    for episode in episodes:
        start = min(frame.time_seconds for frame in episode)
        end = max(frame.time_seconds for frame in episode)
        if any(
            interval.start_seconds <= start and end <= interval.end_seconds
            for interval in existing
        ):
            continue
        adjacent = any(
            start <= interval.end_seconds + _LOADING_ADJACENCY_SECONDS
            and end >= interval.start_seconds - _LOADING_ADJACENCY_SECONDS
            for interval in existing
        )
        gpu_detail = _episode_gpu_idle_detail(episode)
        gpu_idle = gpu_detail is not None
        both_idle = gpu_idle and _episode_cpu_idle(episode)
        if not ((adjacent and gpu_idle) or both_idle):
            continue
        detail_parts = ["停止区間"]
        if gpu_detail:
            detail_parts.append(gpu_detail)
        if adjacent:
            detail_parts.append("待機・低負荷区間の近く")
        if both_idle:
            detail_parts.append("CPU/GPUとも低負荷")
        result.append(
            ActivityInterval(
                start,
                end,
                LOADING_LIKE_STALL,
                "・".join(detail_parts),
            )
        )
    return tuple(result)


def _episode_gpu_idle_detail(episode: list[FrameSample]) -> str | None:
    pairs = [
        (frame.gpu_busy_ms, frame.frame_time_ms)
        for frame in episode
        if frame.gpu_busy_ms is not None
    ]
    if pairs:
        total = math.fsum(frame for _, frame in pairs)
        if total <= 0.0:
            return None
        ratio = math.fsum(busy for busy, _ in pairs) / total
        if ratio <= _LOADING_GPU_IDLE_MAX:
            return f"GPU Busy約{ratio * 100.0:.0f}%"
        return None
    percents = [
        frame.gpu_busy_percent
        for frame in episode
        if frame.gpu_busy_percent is not None
    ]
    if percents:
        average = fmean(percents)
        if average <= _LOADING_GPU_PERCENT_MAX:
            return f"GPU使用率約{average:.0f}%"
    return None


def _episode_cpu_idle(episode: list[FrameSample]) -> bool:
    pairs = [
        (frame.cpu_busy_ms, frame.frame_time_ms)
        for frame in episode
        if frame.cpu_busy_ms is not None
    ]
    if pairs:
        total = math.fsum(frame for _, frame in pairs)
        if total <= 0.0:
            return False
        ratio = math.fsum(busy for busy, _ in pairs) / total
        return ratio <= _LOADING_CPU_IDLE_MAX
    percents = [
        frame.cpu_busy_percent
        for frame in episode
        if frame.cpu_busy_percent is not None
    ]
    if percents:
        return fmean(percents) <= _LOADING_CPU_PERCENT_MAX
    return False


def _ordered_percentile(ordered: list[float], quantile: float) -> float:
    if not ordered:
        return 0.0
    index = (len(ordered) - 1) * quantile
    lower = math.floor(index)
    upper = math.ceil(index)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def _merge_intervals(intervals: tuple[ActivityInterval, ...]) -> tuple[ActivityInterval, ...]:
    cleaned: list[ActivityInterval] = []
    for interval in intervals:
        start = float(interval.start_seconds)
        end = float(interval.end_seconds)
        if not (math.isfinite(start) and math.isfinite(end)) or end < start:
            continue
        cleaned.append(
            ActivityInterval(start, end, interval.basis, interval.detail, interval.frame_count)
        )
    cleaned.sort(key=lambda item: (item.start_seconds, item.end_seconds, item.basis))
    merged: list[ActivityInterval] = []
    for interval in cleaned:
        if not merged or interval.start_seconds > merged[-1].end_seconds:
            merged.append(interval)
            continue
        previous = merged[-1]
        bases = []
        for basis in (*previous.basis.split("+"), *interval.basis.split("+")):
            if basis and basis not in bases:
                bases.append(basis)
        if previous.basis == interval.basis:
            detail = previous.detail or interval.detail
        else:
            details = []
            for item in (previous.detail, interval.detail):
                if item and item not in details:
                    details.append(item)
            detail = "; ".join(details)
        merged[-1] = ActivityInterval(
            previous.start_seconds,
            max(previous.end_seconds, interval.end_seconds),
            "+".join(bases),
            detail,
        )
    return tuple(merged)


def activity_intervals_from_json(payload: object) -> tuple[ActivityInterval, ...] | None:
    """Read stored applied intervals for deterministic history reanalysis.

    Returns None when the payload is absent, not applied, or malformed, so the
    caller can fall back to deterministic detection instead of trusting an
    unexpected record.
    """

    if not isinstance(payload, dict) or payload.get("applied") is not True:
        return None
    items = payload.get("intervals")
    if not isinstance(items, list):
        return None
    result: list[ActivityInterval] = []
    for item in items:
        if not isinstance(item, dict):
            return None
        start = item.get("start_seconds")
        end = item.get("end_seconds")
        basis = item.get("basis")
        detail = item.get("detail", "")
        if (
            isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, (int, float))
            or not isinstance(end, (int, float))
            or not math.isfinite(float(start))
            or not math.isfinite(float(end))
            or float(end) < float(start)
            or not isinstance(basis, str)
            or not basis
            or not isinstance(detail, str)
        ):
            return None
        result.append(ActivityInterval(float(start), float(end), basis, detail))
    return tuple(result)


__all__ = [
    "ACTIVITY_FILTER_VERSION",
    "ActivityFilterReport",
    "ActivityFilterResult",
    "ActivityInterval",
    "FOREGROUND_BACKGROUND",
    "LOADING_LIKE_STALL",
    "LOW_POWER_STABLE_FPS",
    "activity_intervals_from_json",
    "filter_capture_activity",
    "foreground_background_intervals",
]
