"""Unit tests for QML chart LOD decimation (peak-preserving by construction)."""

from __future__ import annotations

import pytest

from perflens.qml_lod import (
    decimate_min_max,
    iter_bucket_spikes,
    slice_window,
    view_window,
)


def _spiky(n: int) -> tuple[list[float], list[float]]:
    times = [i * 0.008 for i in range(n)]
    values = [8.0] * n
    values[n // 3] = 400.0
    values[2 * n // 3] = 250.0
    return times, values


def test_small_input_passes_through() -> None:
    times = [0.0, 0.1, 0.2]
    values = [8.0, 9.0, 500.0]
    assert decimate_min_max(times, values, 2000) == (times, values)


def test_decimation_preserves_spikes() -> None:
    times, values = _spiky(100_000)
    out_times, out_values = decimate_min_max(times, values, 2000)
    assert len(out_values) <= 2000
    assert max(out_values) == pytest.approx(400.0)
    assert 250.0 in out_values or any(abs(v - 250.0) < 1e-9 for v in out_values)
    # Time order is preserved for the polyline.
    assert all(b >= a for a, b in zip(out_times, out_times[1:]))


def test_decimation_rejects_bad_limits() -> None:
    with pytest.raises(ValueError):
        decimate_min_max([0.0], [1.0], 1)
    with pytest.raises(ValueError):
        decimate_min_max([0.0], [1.0], True)  # type: ignore[arg-type]


def test_decimation_drops_non_finite() -> None:
    times = [0.0, 1.0, 2.0, 3.0]
    values = [8.0, float("nan"), 500.0, float("inf")]
    out_times, out_values = decimate_min_max(times, values, 2000)
    assert out_values == [8.0, 500.0]
    assert out_times == [0.0, 2.0]


def test_view_window_clamps() -> None:
    times = [float(i) for i in range(100)]
    assert view_window(times) == (0.0, 99.0)
    assert view_window(times, center=50.0, span=10.0) == (45.0, 55.0)
    # A span wider than the data collapses to the full extent.
    assert view_window(times, center=50.0, span=1000.0) == (0.0, 99.0)
    # Center near the edge is shifted, not clipped.
    start, end = view_window(times, center=1.0, span=10.0)
    assert (start, end) == (0.0, 10.0)
    assert view_window([]) == (0.0, 1.0)


def test_slice_window_bounds() -> None:
    times = [0.0, 1.0, 2.0, 3.0]
    values = [8.0, 9.0, 10.0, 11.0]
    assert slice_window(times, values, 1.0, 2.0) == ([1.0, 2.0], [9.0, 10.0])


def test_spike_listing_threshold() -> None:
    assert iter_bucket_spikes([0.0, 1.0], [8.0, 500.0], threshold_ms=30.0) == [(1.0, 500.0)]
    with pytest.raises(ValueError):
        iter_bucket_spikes([0.0], [1.0], threshold_ms=0.0)
