"""Level-of-detail decimation for the QML frame-time chart (pure functions).

A full capture can hold tens of thousands of points.  The chart never draws
more than a few thousand: samples are grouped into time buckets and each
bucket keeps its minimum and maximum, so stutter peaks can never disappear
no matter how far out the user zooms.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from typing import Iterable, Sequence


def decimate_min_max(
    times: Sequence[float],
    values: Sequence[float],
    max_points: int,
    *,
    finite: bool = False,
) -> tuple[list[float], list[float]]:
    """Downsample to at most max_points while preserving peaks.

    Returns (times, values), keeping each bucket's extrema in time order.
    Flat buckets keep their endpoints. By default non-finite values are
    dropped; pass ``finite=True`` only for prevalidated numeric sequences.
    """

    if isinstance(max_points, bool) or not isinstance(max_points, int) or max_points < 2:
        raise ValueError("max_pointsは2以上の整数である必要があります")
    if not finite:
        pairs = [
            (float(time), float(value))
            for time, value in zip(times, values)
            if isinstance(time, (int, float))
            and isinstance(value, (int, float))
            and math.isfinite(time)
            and math.isfinite(value)
        ]
        times = [time for time, _ in pairs]
        values = [value for _, value in pairs]
    count = min(len(times), len(values))
    if count <= max_points:
        return list(times[:count]), list(values[:count])
    bucket_count = max(1, max_points // 2)
    out_times: list[float] = []
    out_values: list[float] = []
    for index in range(bucket_count):
        left = index * count // bucket_count
        chunk = values[left : (index + 1) * count // bucket_count]
        low, high = min(chunk), max(chunk)
        if low == high:
            # Keep both ends of a flat bucket so it spans its time interval.
            i, j = left, left + len(chunk) - 1
        else:
            i, j = sorted((left + chunk.index(low), left + chunk.index(high)))
        out_times.append(times[i])
        out_values.append(values[i])
        if times[j] != times[i] or values[j] != values[i]:
            out_times.append(times[j])
            out_values.append(values[j])
    return out_times, out_values


def view_window(
    times: Sequence[float],
    *,
    center: float | None = None,
    span: float | None = None,
) -> tuple[float, float]:
    """Clamp a requested (center, span) time window to the data extent."""

    finite = [float(time) for time in times if isinstance(time, (int, float)) and math.isfinite(time)]
    if not finite:
        return (0.0, 1.0)
    start, end = min(finite), max(finite)
    if end <= start:
        upper = max(start + 1.0, math.nextafter(start, math.inf))
        return (start, upper) if math.isfinite(upper) else (math.nextafter(start, -math.inf), start)
    if (
        center is None or not math.isfinite(center) or span is None
        or not math.isfinite(span) or span <= 0 or span >= end - start
    ):
        return (start, end)
    left = min(max(center - span / 2.0, start), end - span)
    return (left, min(end, left + span))


def slice_window(
    times: Sequence[float],
    values: Sequence[float],
    start: float,
    end: float,
) -> tuple[list[float], list[float]]:
    """Return the samples inside [start, end] (inclusive, time-ordered input)."""

    stop = min(len(times), len(values))
    left = bisect_left(times, start, 0, stop)
    right = bisect_right(times, end, left, stop)
    return list(times[left:right]), list(values[left:right])


def iter_bucket_spikes(
    times: Iterable[float],
    values: Iterable[float],
    *,
    threshold_ms: float,
) -> list[tuple[float, float]]:
    """Collect (time, value) spikes at or above the stutter threshold."""

    if isinstance(threshold_ms, bool) or not isinstance(threshold_ms, (int, float)):
        raise ValueError("threshold_msは数値である必要があります")
    limit = float(threshold_ms)
    if not math.isfinite(limit) or limit <= 0:
        raise ValueError("threshold_msは有限の正数である必要があります")
    return [
        (float(time), float(value))
        for time, value in zip(times, values)
        if isinstance(time, (int, float))
        and isinstance(value, (int, float))
        and math.isfinite(time)
        and math.isfinite(value)
        and value >= limit
    ]


__all__ = [
    "decimate_min_max",
    "iter_bucket_spikes",
    "slice_window",
    "view_window",
]
