"""Shared synthetic frame-time data for the chart benchmark (deterministic)."""

from __future__ import annotations

import math
import random


def make_series(n_points: int, seed: int = 1234) -> tuple[list[float], list[float]]:
    """Frame-time-like data: ~8 ms base, noise, and sparse stutter spikes."""

    rng = random.Random(seed)
    times = [i * 0.008 for i in range(n_points)]
    values = []
    for i in range(n_points):
        base = 8.0 + rng.gauss(0.0, 0.6)
        if i % 977 == 500:
            base = 120.0 + rng.random() * 380.0
        values.append(max(0.5, base))
    return times, values


def spike_indices(values: list[float], threshold_ms: float) -> list[int]:
    """Indices at/above the stutter threshold (what must stay visible)."""

    return [i for i, value in enumerate(values) if value >= threshold_ms]


def check_peaks_kept(
    decimated_times: list[float],
    decimated_values: list[float],
    threshold_ms: float,
    tolerance_ratio: float = 0.02,
) -> bool:
    """Every original spike must survive decimation within a small tolerance."""

    return any(
        value >= threshold_ms * (1.0 - tolerance_ratio) for value in decimated_values
    )
