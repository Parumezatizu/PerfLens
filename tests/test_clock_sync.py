from __future__ import annotations

import pytest

from perflens.clock_sync import (
    ClockAnchor,
    ClockSyncError,
    fit_qpc_utc_alignment,
    parse_utc_timestamp_ns,
)


def test_qpc_and_utc_anchors_fit_a_known_offset_and_rate() -> None:
    offset_ns = 1_700_000_000_000_000_000
    alignment = fit_qpc_utc_alignment(
        (
            ClockAnchor(100_000_000, offset_ns, label="start"),
            ClockAnchor(150_000_000, offset_ns + 5_000_000_000, label="stop"),
        ),
        10_000_000,
    )

    assert alignment.valid
    assert alignment.map_ticks(125_000_000) == offset_ns + 2_500_000_000
    assert alignment.maximum_residual_ns == 0


def test_timestamp_conversion_round_trip_preserves_qpc_ticks() -> None:
    offset_ns = 1_700_000_000_000_000_000
    alignment = fit_qpc_utc_alignment(
        (ClockAnchor(10_000_000, offset_ns), ClockAnchor(30_000_000, offset_ns + 2_000_000_000)),
        10_000_000,
    )
    qpc_ticks = 22_345_678

    utc_ns = alignment.map_ticks(qpc_ticks)

    assert alignment.unmap_reference_ns(utc_ns) == qpc_ticks


def test_missing_duplicate_or_non_monotonic_sync_data_is_unavailable() -> None:
    assert not fit_qpc_utc_alignment((), 10_000_000).valid
    assert not fit_qpc_utc_alignment((ClockAnchor(1, 100), ClockAnchor(1, 200)), 10_000_000).valid
    assert not fit_qpc_utc_alignment((ClockAnchor(1, 200), ClockAnchor(2, 100)), 10_000_000).valid


def test_invalid_qpc_rate_or_clock_step_is_rejected() -> None:
    assert not fit_qpc_utc_alignment((ClockAnchor(1, 100), ClockAnchor(2, 200)), 0).valid
    assert not fit_qpc_utc_alignment(
        (ClockAnchor(0, 1_700_000_000_000_000_000), ClockAnchor(10_000_000, 1_701_000_000_000_000_000)),
        10_000_000,
    ).valid


def test_unavailable_alignment_refuses_conversion() -> None:
    alignment = fit_qpc_utc_alignment((), 10_000_000)

    with pytest.raises(ClockSyncError):
        alignment.map_ticks(10)


def test_etw_utc_timestamp_requires_an_explicit_offset() -> None:
    assert parse_utc_timestamp_ns("2026-10-05T00:00:00Z") > 0
    with pytest.raises(ClockSyncError):
        parse_utc_timestamp_ns("2026-10-05T00:00:00")
