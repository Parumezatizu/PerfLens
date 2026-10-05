from __future__ import annotations

import pytest

from perflens.stutter_detector import StutterDetector, StutterDetectorConfig


QPC_FREQUENCY = 10_000_000


@pytest.mark.parametrize("fps", [30, 60, 120, 144, 165, 180])
def test_stable_frame_rates_do_not_create_candidates(fps: int) -> None:
    detector = StutterDetector()
    detector.set_frequency(QPC_FREQUENCY)
    frame_time = 1000 / fps
    interval = round(QPC_FREQUENCY / fps)

    candidates = [
        detector.observe(frame_time, qpc_ticks=index * interval, process_id=1234)
        for index in range(fps * 5)
    ]

    assert not any(candidates)


def test_isolated_hitch_uses_absolute_and_relative_thresholds() -> None:
    detector = StutterDetector()
    detector.set_frequency(QPC_FREQUENCY)
    for index in range(60):
        assert detector.observe(1000 / 60, qpc_ticks=index * 166_667, process_id=1234) is None

    candidate = detector.observe(50.0, qpc_ticks=60 * 166_667, process_id=1234)

    assert candidate is not None
    assert candidate.kind == "stutter_candidate"
    assert candidate.frame_time_ms == 50.0
    assert candidate.baseline_ms == pytest.approx(1000 / 60)
    assert candidate.absolute_threshold_ms == 25.0
    assert candidate.relative_threshold_ms == pytest.approx(30.0)
    assert candidate.relative_ratio == pytest.approx(3.0)


def test_consecutive_hitches_are_individually_recorded_without_cause_claims() -> None:
    detector = StutterDetector()
    detector.set_frequency(QPC_FREQUENCY)
    for index in range(40):
        detector.observe(1000 / 60, qpc_ticks=index * 166_667, process_id=1234)

    candidates = [
        detector.observe(value, qpc_ticks=(41 + offset) * 166_667, process_id=1234)
        for offset, value in enumerate((45.0, 52.0, 80.0))
    ]

    assert [item.frame_time_ms for item in candidates if item] == [45.0, 52.0, 80.0]
    assert all(item.kind == "stutter_candidate" for item in candidates if item)


def test_sustained_slowdown_adapts_rolling_baseline_after_transition() -> None:
    detector = StutterDetector()
    detector.set_frequency(QPC_FREQUENCY)
    for index in range(60):
        detector.observe(1000 / 60, qpc_ticks=index * 166_667, process_id=1234)

    transition = [
        detector.observe(40.0, qpc_ticks=(60 + index) * 166_667, process_id=1234)
        for index in range(120)
    ]

    assert any(transition[:40])
    assert detector.current_baseline_ms == pytest.approx(40.0)
    assert not any(transition[-10:])


def test_invalid_missing_nan_and_infinite_frame_times_do_not_change_baseline() -> None:
    detector = StutterDetector()
    detector.set_frequency(QPC_FREQUENCY)
    for index in range(40):
        detector.observe(1000 / 60, qpc_ticks=index * 166_667, process_id=1234)
    baseline = detector.current_baseline_ms
    count = detector.baseline_samples

    for offset, invalid in enumerate((None, float("nan"), float("inf"), -1.0, 1001.0)):
        assert detector.observe(invalid, qpc_ticks=(50 + offset) * 166_667, process_id=1234) is None

    assert detector.current_baseline_ms == baseline
    assert detector.baseline_samples == count


def test_baseline_warmup_suppresses_early_frames() -> None:
    detector = StutterDetector(StutterDetectorConfig(minimum_baseline_samples=20))
    detector.set_frequency(QPC_FREQUENCY)
    for index in range(19):
        detector.observe(16.67, qpc_ticks=index * 166_667, process_id=1234)

    assert detector.observe(80.0, qpc_ticks=19 * 166_667, process_id=1234) is None
    assert detector.baseline_samples == 20


def test_baseline_does_not_follow_small_variation_or_single_extreme_outlier() -> None:
    detector = StutterDetector()
    detector.set_frequency(QPC_FREQUENCY)
    for index in range(60):
        detector.observe(16.4 + (index % 5) * 0.1, qpc_ticks=index * 166_667, process_id=1234)
    prior = detector.current_baseline_ms

    outlier = detector.observe(900.0, qpc_ticks=60 * 166_667, process_id=1234)

    assert outlier is not None
    assert detector.current_baseline_ms == prior


def test_reset_clears_baseline_indices_and_candidate_sequence() -> None:
    detector = StutterDetector()
    detector.set_frequency(QPC_FREQUENCY)
    for index in range(40):
        detector.observe(16.67, qpc_ticks=index * 166_667, process_id=1234)
    first = detector.observe(50.0, qpc_ticks=40 * 166_667, process_id=1234)
    assert first is not None

    detector.reset()
    assert detector.baseline_samples == 0
    assert detector.current_baseline_ms is None
    for index in range(30):
        assert detector.observe(16.67, qpc_ticks=index * 166_667, process_id=1234) is None
    second = detector.observe(50.0, qpc_ticks=30 * 166_667, process_id=1234)

    assert second is not None
    assert second.sequence == 1
    assert second.frame_index == 31


def test_invalid_identity_or_qpc_is_ignored() -> None:
    detector = StutterDetector()
    for bad_pid, bad_qpc in ((0, 1), (1234, None), (1234, -1), (True, 3)):
        assert detector.observe(40.0, qpc_ticks=bad_qpc, process_id=bad_pid) is None
    assert detector.baseline_samples == 0
