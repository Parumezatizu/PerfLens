from __future__ import annotations

import gzip
import hashlib
import io
import json
import subprocess
import threading
from pathlib import Path

import pytest

from perflens.clock_sync import ClockAnchor, fit_qpc_utc_alignment
from perflens import etw_correlation
from perflens.etw_correlation import (
    EtwNormalizationQuality,
    EtwNormalizedRecord,
    EtwNormalizer,
    TraceProcessingAdapter,
    correlate_stutter_candidates,
    iter_normalized_records,
)
from perflens.stutter_detector import StutterCandidate


BASE_UTC_NS = 1_800_000_000_000_000_000


def _alignment():
    return fit_qpc_utc_alignment(
        [ClockAnchor(10_000, BASE_UTC_NS), ClockAnchor(30_000, BASE_UTC_NS + 2_000_000_000)],
        10_000,
    )


def _candidate(qpc: int = 20_000) -> StutterCandidate:
    return StutterCandidate(1, 60, 4321, qpc, 67.0, 16.7, 25.0, 30.0, 4.0)


def test_etw_normalizer_maps_selected_export_rows_to_source_neutral_utc(tmp_path: Path) -> None:
    source = tmp_path / "raw"
    source.mkdir()
    row = {
        "initialize_utc": "2027-01-15T08:00:00.000000Z",
        "complete_utc": "2027-01-15T08:00:00.020000Z",
        "io_time_ns": 20_000_000,
        "service_time_ns": 7_000_000,
        "process_id": 4321,
        "path": "private/path/is/not-normalized",
    }
    with gzip.open(source / "disk_io.jsonl.gz", "wt", encoding="utf-8") as stream:
        stream.write(json.dumps(row) + "\n")
    normalized = tmp_path / "normalized.jsonl"
    source_hash = hashlib.sha256(b"source etl").hexdigest()

    quality = EtwNormalizer().normalize(source, normalized, source_artifact_sha256=source_hash)
    records = tuple(iter_normalized_records(normalized))

    assert quality.status == "available"
    assert quality.available_categories == ("disk_io",)
    assert quality.missing_sources == ("cpu_sample", "hard_fault", "dpc_isr", "memory")
    assert records[0].category == "disk_io"
    assert records[0].timestamp_utc_ns > BASE_UTC_NS
    assert records[0].duration_ns == 20_000_000
    assert records[0].metrics["service_time_ns"] == 7_000_000
    assert records[0].schema_version == 1
    assert records[0].source_artifact_sha256 == source_hash
    assert quality.source_artifact_sha256 == source_hash
    assert "path" not in normalized.read_text(encoding="utf-8")


def test_etw_normalizer_reports_empty_and_malformed_exports(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    empty_quality = EtwNormalizer().normalize(empty, tmp_path / "empty-normalized.jsonl")
    assert empty_quality.status == "empty_trace_output"
    assert empty_quality.records_written == 0

    no_events = tmp_path / "no-events"
    no_events.mkdir()
    (no_events / "hard_faults.jsonl.gz").write_bytes(gzip.compress(b""))
    no_events_quality = EtwNormalizer().normalize(no_events, tmp_path / "no-events-normalized.jsonl")
    assert no_events_quality.status == "partial"
    assert no_events_quality.available_categories == ()
    assert no_events_quality.empty_categories == ("hard_fault",)
    assert "hard_fault" in no_events_quality.missing_sources

    raw = tmp_path / "partial"
    raw.mkdir()
    with gzip.open(raw / "hard_faults.jsonl.gz", "wt", encoding="utf-8") as stream:
        stream.write("not-json\n")
        stream.write(json.dumps({"timestamp_utc": "not a timestamp"}) + "\n")
    partial = EtwNormalizer().normalize(raw, tmp_path / "partial-normalized.jsonl")
    assert partial.status == "partial"
    assert partial.malformed_rows == 2
    assert partial.records_written == 0


def test_stutter_correlates_hard_fault_disk_and_dpc_with_before_during_after_windows() -> None:
    center = BASE_UTC_NS + 1_000_000_000
    report = correlate_stutter_candidates(
        (_candidate(),),
        (
            EtwNormalizedRecord("hard_fault", center - 10_000_000, process_id=4321),
            EtwNormalizedRecord("disk_io", center - 5_000_000, center - 20_000_000, 20_000_000, 4321,
                                {"service_time_ns": 7_000_000}),
            EtwNormalizedRecord("dpc_isr", center - 2_000_000, center - 2_000_000, 8_000_000),
            EtwNormalizedRecord("cpu_sample", center + 5_000_000, process_id=4321),
            EtwNormalizedRecord("memory", center - 1_000_000_000),
            EtwNormalizedRecord("memory", center + 1_000_000_000),
        ),
        _alignment(),
        capture_start_utc_ns=BASE_UTC_NS,
        capture_stop_utc_ns=BASE_UTC_NS + 3_000_000_000,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    )

    event = report.candidates[0]
    assert report.status == "available"
    assert event.status == "correlated"
    assert event.timestamp_utc_ns == center
    assert event.observation["hard_fault_before_count"] == 1
    assert event.observation["disk_io_over_5ms_before_count"] == 1
    assert event.observation["dpc_isr_overlap_ms"] > 5
    assert event.observation["target_cpu_sample_during_frame_count"] == 1
    assert event.confidence == "medium"
    assert "does not prove causality" in event.limitation.casefold()


def test_stutter_correlation_refuses_missing_clock_mapping() -> None:
    unsynced = fit_qpc_utc_alignment((), 0)
    report = correlate_stutter_candidates((_candidate(),), (), unsynced)

    assert report.status == "insufficient_synchronization"
    assert report.candidates == ()


def test_correlation_counts_boundary_crossing_io_once_and_assigns_boundary_points() -> None:
    center = BASE_UTC_NS + 1_000_000_000
    frame_end = center + 67_000_000
    point_times = (center - 1, center, frame_end, center + 250_000_000)
    event = correlate_stutter_candidates(
        (_candidate(),),
        (
            EtwNormalizedRecord(
                "disk_io", center + 4_000_000,
                start_utc_ns=center - 3_000_000, duration_ns=7_000_000,
                metrics={"service_time_ns": 7_000_000},
            ),
            *(EtwNormalizedRecord("hard_fault", point) for point in point_times),
        ),
        _alignment(),
        capture_start_utc_ns=BASE_UTC_NS,
        capture_stop_utc_ns=BASE_UTC_NS + 2_000_000_000,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    ).candidates[0]

    obs = event.observation
    assert obs["disk_io_count"] == obs["disk_io_over_5ms_count"] == 1
    assert obs["disk_io_over_5ms_before_count"] == obs["disk_io_over_5ms_during_frame_count"] == 1
    assert obs["disk_io_over_5ms_after_count"] == 0
    assert obs["hard_fault_count"] == 4
    assert (obs["hard_fault_before_count"], obs["hard_fault_during_frame_count"], obs["hard_fault_after_count"]) == (1, 1, 2)
    assert any(text.startswith("1 disk I/O operation") for text in event.supporting_evidence)
    assert any(text.startswith("2 hard fault(s)") for text in event.supporting_evidence)


def test_correlation_uses_dpc_elapsed_union_for_evidence() -> None:
    center = BASE_UTC_NS + 1_000_000_000
    event = correlate_stutter_candidates(
        (_candidate(),),
        (
            EtwNormalizedRecord("dpc_isr", center - 2_000_000, duration_ns=3_000_000),
            EtwNormalizedRecord("dpc_isr", center - 1_000_000, duration_ns=3_000_000),
            EtwNormalizedRecord("hard_fault", center - 1),
        ),
        _alignment(),
        capture_start_utc_ns=BASE_UTC_NS,
        capture_stop_utc_ns=BASE_UTC_NS + 2_000_000_000,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    ).candidates[0]

    obs = event.observation
    assert obs["dpc_isr_overlap_ms"] == 4.0
    assert obs["dpc_isr_cpu_time_ms"] == 6.0
    assert obs["dpc_isr_before_overlap_ms"] == obs["dpc_isr_during_frame_overlap_ms"] == 2.0
    assert obs["dpc_isr_before_cpu_time_ms"] == obs["dpc_isr_during_frame_cpu_time_ms"] == 3.0
    assert event.confidence == "low"
    assert all("DPC/ISR" not in text for text in event.supporting_evidence)


def test_stutter_correlation_distinguishes_empty_window_and_outside_trace() -> None:
    center = BASE_UTC_NS + 1_000_000_000
    available = {"cpu_sample", "disk_io", "hard_fault", "dpc_isr", "memory"}
    no_evidence = correlate_stutter_candidates(
        (_candidate(),),
        (EtwNormalizedRecord("memory", center - 800_000_000), EtwNormalizedRecord("memory", center + 800_000_000)),
        _alignment(),
        available_categories=available,
        capture_start_utc_ns=BASE_UTC_NS,
        capture_stop_utc_ns=BASE_UTC_NS + 2_000_000_000,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    ).candidates[0]
    outside = correlate_stutter_candidates(
        (_candidate(40_000),),
        (EtwNormalizedRecord("memory", center - 100_000_000), EtwNormalizedRecord("memory", center + 100_000_000)),
        _alignment(),
        available_categories=available,
        capture_start_utc_ns=BASE_UTC_NS + 850_000_000,
        capture_stop_utc_ns=BASE_UTC_NS + 1_150_000_000,
    ).candidates[0]

    assert no_evidence.confidence == "unknown"
    assert no_evidence.counter_evidence
    assert outside.status == "outside_trace_window"


def test_weak_single_signal_does_not_claim_high_confidence() -> None:
    center = BASE_UTC_NS + 1_000_000_000
    report = correlate_stutter_candidates(
        (_candidate(),),
        (EtwNormalizedRecord("hard_fault", center - 30_000_000, process_id=4321),),
        _alignment(),
        available_categories={"hard_fault"},
        capture_start_utc_ns=BASE_UTC_NS,
        capture_stop_utc_ns=BASE_UTC_NS + 2_000_000_000,
    )

    assert report.candidates[0].confidence == "low"
    assert report.candidates[0].supporting_evidence
    assert len(report.candidates[0].unavailable_data) == 6


def test_wpr_capture_bounds_do_not_certify_quiet_etl_coverage() -> None:
    report = correlate_stutter_candidates(
        (_candidate(),),
        (),
        _alignment(),
        available_categories=(),
        source_status="partial",
        capture_start_utc_ns=BASE_UTC_NS,
        capture_stop_utc_ns=BASE_UTC_NS + 2_000_000_000,
    )

    assert report.status == "partial"
    assert report.candidates[0].status == "coverage_unverified"
    assert report.candidates[0].confidence == "unknown"
    assert "capture start/stop bounds" not in " ".join(report.candidates[0].unavailable_data)
    assert "absence is not counter-evidence" in " ".join(report.candidates[0].unavailable_data)


def test_correlation_requires_capture_bounds_and_does_not_infer_them_from_records() -> None:
    report = correlate_stutter_candidates(
        (_candidate(),),
        (EtwNormalizedRecord("hard_fault", BASE_UTC_NS + 1_000_000_000),),
        _alignment(),
    )

    assert report.status == "insufficient_trace_bounds"
    assert report.candidates[0].status == "trace_bounds_unavailable"


def test_circular_trace_bounds_do_not_make_missing_events_counter_evidence() -> None:
    report = correlate_stutter_candidates(
        (_candidate(),),
        (),
        _alignment(),
        available_categories={"cpu_sample", "disk_io", "hard_fault", "dpc_isr", "memory"},
        capture_start_utc_ns=BASE_UTC_NS,
        capture_stop_utc_ns=BASE_UTC_NS + 10_000_000_000,
        trace_coverage_status="unknown",
        trace_loss_status="verified_zero",
    )

    event = report.candidates[0]
    assert report.status == "partial"
    assert event.status == "coverage_unverified"
    assert event.counter_evidence == ()
    assert event.confidence == "unknown"
    assert any("retained ETL time range is unknown" in item for item in event.unavailable_data)


def test_partial_correlation_window_cannot_report_absence_with_verified_quality() -> None:
    report = correlate_stutter_candidates(
        (_candidate(),),
        (),
        _alignment(),
        available_categories={"cpu_sample", "disk_io", "hard_fault", "dpc_isr", "memory"},
        capture_start_utc_ns=BASE_UTC_NS + 900_000_000,
        capture_stop_utc_ns=BASE_UTC_NS + 1_250_000_000,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    )

    event = report.candidates[0]
    assert event.status == "partial_window"
    assert event.counter_evidence == ()
    assert any("does not cover the complete" in item for item in event.unavailable_data)


def test_lost_events_prevent_absence_evidence_even_with_complete_coverage() -> None:
    report = correlate_stutter_candidates(
        (_candidate(),),
        (),
        _alignment(),
        available_categories={"cpu_sample", "disk_io", "hard_fault", "dpc_isr", "memory"},
        capture_start_utc_ns=BASE_UTC_NS,
        capture_stop_utc_ns=BASE_UTC_NS + 2_000_000_000,
        trace_coverage_status="complete",
        trace_loss_status="loss_detected",
    )

    event = report.candidates[0]
    assert report.status == "partial"
    assert event.status == "trace_loss_detected"
    assert event.counter_evidence == ()
    assert any("WPR reported lost events or buffers" in item for item in event.unavailable_data)


def test_partial_normalization_prevents_absence_evidence() -> None:
    report = correlate_stutter_candidates(
        (_candidate(),),
        (),
        _alignment(),
        available_categories={"cpu_sample", "disk_io", "hard_fault", "dpc_isr", "memory"},
        source_status="partial",
        capture_start_utc_ns=BASE_UTC_NS,
        capture_stop_utc_ns=BASE_UTC_NS + 2_000_000_000,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    )

    event = report.candidates[0]
    assert report.status == "partial"
    assert event.status == "normalization_partial"
    assert event.counter_evidence == ()
    assert any("normalization is partial" in item for item in event.unavailable_data)


def _extract_inputs(tmp_path: Path) -> tuple[Path, Path, Path]:
    executable = tmp_path / "WprEtlExtractor.exe"
    executable.write_bytes(b"configured extractor")
    trace = tmp_path / "capture.etl"
    trace.write_bytes(b"etl-data")
    destination = tmp_path / "raw"
    return executable, trace, destination


class _FakeProcess:
    def __init__(
        self,
        returncode: int | None = 0,
        *,
        stdout: bytes = b"",
        stderr: bytes = b"",
        on_poll=None,
        terminate_exits: bool = True,
    ) -> None:
        self.returncode = returncode
        self.stdout = io.BytesIO(stdout)
        self.stderr = io.BytesIO(stderr)
        self.on_poll = on_poll
        self.terminate_exits = terminate_exits
        self.terminate_calls = 0
        self.kill_calls = 0
        self.wait_calls: list[float | None] = []

    def poll(self):
        if self.on_poll is not None:
            self.on_poll(self)
        return self.returncode

    def terminate(self):
        self.terminate_calls += 1
        if self.terminate_exits:
            self.returncode = -15

    def kill(self):
        self.kill_calls += 1
        self.returncode = -9

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        if timeout is not None and self.returncode is None:
            raise subprocess.TimeoutExpired("fake extractor", timeout)
        if self.returncode is None:
            raise AssertionError("wait without a timeout must only happen after kill")
        return self.returncode


def _enable_windows(monkeypatch, *, headroom=(8 * 1024**3, 30 * 1024**3)) -> None:
    monkeypatch.setattr(etw_correlation.sys, "platform", "win32")
    monkeypatch.setattr(etw_correlation, "_read_windows_resource_headroom", lambda: headroom)


def test_extractor_uses_configured_executable_safe_argv_and_runtime_guard_args(tmp_path: Path, monkeypatch) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch)
    captured: dict[str, object] = {}
    process = _FakeProcess()

    def fake_popen(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return process

    monkeypatch.setattr(etw_correlation.subprocess, "Popen", fake_popen)
    result = TraceProcessingAdapter(executable).extract(
        trace,
        destination,
        target_executable="Game.exe",
    )

    assert result.status == "extracted"
    # The 8-byte fixture scales the worst-case budget down to its floors.
    assert captured["argv"] == [
        str(executable), str(trace), str(destination), "--target-exe", "Game.exe",
        "--max-private-memory-gb", "4", "--min-available-ram-gb", "2",
        "--min-available-commit-gb", "4",
    ]
    assert captured["kwargs"] == {
        "shell": False,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "close_fds": True,
    }
    assert result.returncode == 0


@pytest.mark.parametrize(
    ("case", "headroom", "expected_status"),
    [
        ("platform", (8 * 1024**3, 30 * 1024**3), "platform_unavailable"),
        ("missing_extractor", (8 * 1024**3, 30 * 1024**3), "extractor_unavailable"),
        ("unknown_headroom", None, "skipped_resource_limit"),
        ("low_ram", (1 * 1024**3, 30 * 1024**3), "skipped_resource_limit"),
        ("low_commit", (8 * 1024**3, 5 * 1024**3), "skipped_resource_limit"),
    ],
)
def test_extractor_preflight_failures_do_not_launch(
    tmp_path: Path, monkeypatch, case: str, headroom, expected_status: str
) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    if case == "platform":
        monkeypatch.setattr(etw_correlation.sys, "platform", "linux")
    else:
        _enable_windows(monkeypatch, headroom=headroom)
    adapter_executable = executable
    if case == "missing_extractor":
        adapter_executable = tmp_path / "missing.exe"
    launched: list[object] = []
    monkeypatch.setattr(etw_correlation.subprocess, "Popen", lambda *a, **k: launched.append(a))

    result = TraceProcessingAdapter(adapter_executable).extract(
        trace,
        destination,
        target_executable="Game.exe",
    )

    assert result.status == expected_status
    assert launched == []
    assert not destination.exists()


def test_extractor_rejects_etl_symlink_and_oversize_without_launch(tmp_path: Path, monkeypatch) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch)
    launched: list[object] = []
    monkeypatch.setattr(etw_correlation.subprocess, "Popen", lambda *a, **k: launched.append(a))

    linked_trace = tmp_path / "linked.etl"
    linked_trace.symlink_to(trace)
    linked = TraceProcessingAdapter(executable).extract(
        linked_trace, destination, target_executable="Game.exe"
    )
    oversized = TraceProcessingAdapter(executable).extract(
        trace, destination, target_executable="Game.exe", max_etl_bytes=2
    )

    assert linked.status == "etl_unavailable"
    assert oversized.status == "etl_too_large"
    assert launched == []
    assert not destination.exists()


def test_extractor_fails_closed_if_resource_headroom_cannot_be_read(tmp_path: Path, monkeypatch) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch, headroom=None)
    launched: list[object] = []
    monkeypatch.setattr(etw_correlation.subprocess, "Popen", lambda *a, **k: launched.append(a))

    result = TraceProcessingAdapter(executable).extract(
        trace, destination, target_executable="Game.exe"
    )

    assert result.status == "skipped_resource_limit"
    assert launched == []


def test_extractor_does_not_launch_when_already_cancelled(tmp_path: Path, monkeypatch) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch)
    launched: list[object] = []
    cancellation = threading.Event()
    cancellation.set()
    monkeypatch.setattr(etw_correlation.subprocess, "Popen", lambda *a, **k: launched.append(a))

    result = TraceProcessingAdapter(executable).extract(
        trace, destination, target_executable="Game.exe", cancellation_event=cancellation
    )

    assert result.status == "cancelled"
    assert launched == []
    assert not destination.exists()


def test_extractor_monitor_stops_exact_child_when_output_cap_is_exceeded(tmp_path: Path, monkeypatch) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch)
    process = _FakeProcess(returncode=None)
    calls: list[object] = []

    def fake_popen(_argv, **_kwargs):
        calls.append(process)
        return process

    def write_large_output(_process):
        output = destination / "partial.jsonl.gz"
        if not output.exists():
            output.write_bytes(b"x" * 128)

    process.on_poll = write_large_output
    monkeypatch.setattr(etw_correlation.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(etw_correlation, "_EXTRACTOR_POLL_SECONDS", 0.001)

    result = TraceProcessingAdapter(executable).extract(
        trace, destination, target_executable="Game.exe", max_output_bytes=64
    )

    assert result.status == "output_limit_exceeded"
    assert calls == [process]
    assert process.terminate_calls == 1
    assert process.wait_calls == [etw_correlation._PROCESS_TERMINATE_GRACE_SECONDS]
    assert process.kill_calls == 0
    assert list(destination.iterdir()) == []


@pytest.mark.parametrize("failure", ["cancel", "timeout", "kill_fallback"])
def test_extractor_cancellation_and_timeout_reap_child_and_clean_private_files(
    tmp_path: Path, monkeypatch, failure: str
) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch)
    outside = tmp_path / "keep.txt"
    outside.write_text("untouched", encoding="utf-8")
    process = _FakeProcess(
        returncode=None,
        terminate_exits=failure != "kill_fallback",
    )
    cancellation = threading.Event()
    if failure == "timeout":
        cancellation = None

    def fake_popen(*_args, **_kwargs):
        (destination / "partial.jsonl.gz").write_bytes(b"partial")
        if failure == "cancel":
            cancellation.set()
        return process

    monkeypatch.setattr(etw_correlation.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(etw_correlation, "_EXTRACTOR_POLL_SECONDS", 0.001)

    timeout_seconds = 0.01
    if failure == "timeout":
        monkeypatch.setattr(etw_correlation, "_MAX_EXTRACTOR_TIMEOUT_SECONDS", 0.01)
        timeout_seconds = 10.0

    result = TraceProcessingAdapter(executable).extract(
        trace,
        destination,
        target_executable="Game.exe",
        timeout_seconds=timeout_seconds,
        cancellation_event=cancellation,
    )

    assert result.status == ("cancelled" if failure == "cancel" else "timeout")
    assert process.terminate_calls == 1
    assert process.wait_calls[0] == etw_correlation._PROCESS_TERMINATE_GRACE_SECONDS
    assert process.kill_calls == (1 if failure == "kill_fallback" else 0)
    if failure == "kill_fallback":
        assert process.wait_calls[-1] is None
    assert list(destination.iterdir()) == []
    assert outside.read_text(encoding="utf-8") == "untouched"


@pytest.mark.parametrize("returncode", [42, 43])
def test_extractor_maps_runtime_resource_guard_codes_and_cleans_partial_files(
    tmp_path: Path, monkeypatch, returncode: int
) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch)
    process = _FakeProcess(returncode=returncode, stderr=b"bounded guard diagnostic")

    def fake_popen(_argv, **_kwargs):
        (destination / "partial.jsonl.gz").write_bytes(b"partial")
        return process

    monkeypatch.setattr(etw_correlation.subprocess, "Popen", fake_popen)
    result = TraceProcessingAdapter(executable).extract(
        trace, destination, target_executable="Game.exe"
    )

    assert result.status == "skipped_resource_limit"
    assert result.returncode == returncode
    assert result.stderr == "bounded guard diagnostic"
    assert process.wait_calls == [None]
    assert list(destination.iterdir()) == []


def test_extractor_bounds_captured_output_and_preserves_basic_call(tmp_path: Path, monkeypatch) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch)
    process = _FakeProcess(stdout=b"o" * 200_000, stderr=b"e" * 200_000)
    monkeypatch.setattr(etw_correlation.subprocess, "Popen", lambda *_a, **_k: process)

    # The pre-existing basic call remains valid; all new protections have safe defaults.
    result = TraceProcessingAdapter(executable).extract(
        trace, destination, target_executable="Game.exe"
    )

    assert result.status == "extracted"
    assert len(result.stdout.encode("utf-8")) <= etw_correlation._MAX_EXTRACTOR_OUTPUT_BYTES
    assert len(result.stderr.encode("utf-8")) <= etw_correlation._MAX_EXTRACTOR_OUTPUT_BYTES


def test_extractor_failure_cleans_only_private_output_and_bounds_diagnostic(tmp_path: Path, monkeypatch) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch)
    outside = tmp_path / "keep.txt"
    outside.write_text("untouched", encoding="utf-8")
    process = _FakeProcess(returncode=1, stderr=b"x" * 200_000)

    def fake_popen(_argv, **_kwargs):
        (destination / "partial.jsonl.gz").write_bytes(b"partial")
        return process

    monkeypatch.setattr(etw_correlation.subprocess, "Popen", fake_popen)
    result = TraceProcessingAdapter(executable).extract(
        trace, destination, target_executable="Game.exe"
    )

    assert result.status == "extract_failed"
    assert result.returncode == 1
    assert len(result.stderr.encode("utf-8")) <= etw_correlation._MAX_EXTRACTOR_OUTPUT_BYTES
    assert list(destination.iterdir()) == []
    assert outside.read_text(encoding="utf-8") == "untouched"


def test_extractor_reaps_child_if_second_output_drainer_cannot_start(tmp_path: Path, monkeypatch) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch)
    outside = tmp_path / "keep.txt"
    outside.write_text("untouched", encoding="utf-8")
    process = _FakeProcess(returncode=None)
    started_streams: list[object] = []

    class JoinSpy:
        joined = False

        def join(self, timeout=None):
            self.joined = True

    drainer = JoinSpy()

    def fake_popen(_argv, **_kwargs):
        (destination / "partial.jsonl.gz").write_bytes(b"partial")
        return process

    def start_drainer(stream, _buffer):
        started_streams.append(stream)
        if len(started_streams) == 2:
            raise RuntimeError("simulated thread startup failure")
        return drainer

    monkeypatch.setattr(etw_correlation.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(etw_correlation, "_start_pipe_drainer", start_drainer)

    result = TraceProcessingAdapter(executable).extract(
        trace, destination, target_executable="Game.exe"
    )

    assert result.status == "extractor_monitor_failed"
    assert result.returncode == -15
    assert process.terminate_calls == 1
    assert process.wait_calls == [etw_correlation._PROCESS_TERMINATE_GRACE_SECONDS]
    assert drainer.joined
    assert len(started_streams) == 2
    assert list(destination.iterdir()) == []
    assert outside.read_text(encoding="utf-8") == "untouched"


def test_extractor_rejects_symlink_in_output_without_touching_its_target(tmp_path: Path, monkeypatch) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch)
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")
    process = _FakeProcess(returncode=None)

    def add_symlink(_process):
        link = destination / "escape.txt"
        if not link.exists() and not link.is_symlink():
            link.symlink_to(outside)

    process.on_poll = add_symlink
    monkeypatch.setattr(etw_correlation.subprocess, "Popen", lambda *_a, **_k: process)
    monkeypatch.setattr(etw_correlation, "_EXTRACTOR_POLL_SECONDS", 0.001)

    result = TraceProcessingAdapter(executable).extract(
        trace, destination, target_executable="Game.exe"
    )

    assert result.status == "output_path_unsafe"
    assert process.terminate_calls == 1
    assert list(destination.iterdir()) == []
    assert outside.read_text(encoding="utf-8") == "keep"


def test_extractor_rejects_preexisting_output_symlink_without_launch(tmp_path: Path, monkeypatch) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    _enable_windows(monkeypatch)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    destination.symlink_to(outside, target_is_directory=True)
    launched: list[object] = []
    monkeypatch.setattr(etw_correlation.subprocess, "Popen", lambda *a, **k: launched.append(a))

    result = TraceProcessingAdapter(executable).extract(
        trace, destination, target_executable="Game.exe"
    )

    assert result.status == "output_path_unsafe"
    assert launched == []
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_extraction_limits_scale_with_trace_size_but_keep_large_etl_guard(tmp_path: Path) -> None:
    from perflens.etw_correlation import _scaled_extraction_limits

    gib = 1024**3
    # 39.5 MiB game capture: small budgets that fit ordinary gaming PCs.
    assert _scaled_extraction_limits(int(39.5 * 1024**2)) == (4.0, 2.0, 6.0)
    # 1 GiB ETL: identical to the previous static worst-case budget.
    assert _scaled_extraction_limits(gib) == (16, 6.0, 24.0)
    # Larger ETLs stay capped, never exceed the static budget.
    assert _scaled_extraction_limits(10 * gib) == (22.0, 6.0, 24.0)


def test_large_etl_keeps_strict_commit_gate(tmp_path: Path, monkeypatch) -> None:
    executable, trace, destination = _extract_inputs(tmp_path)
    with open(trace, "wb") as stream:
        stream.truncate(2 * 1024**3)
    _enable_windows(monkeypatch, headroom=(8 * 1024**3, 23 * 1024**3))
    launched: list[object] = []
    monkeypatch.setattr(etw_correlation.subprocess, "Popen", lambda *a, **k: launched.append(a))

    result = TraceProcessingAdapter(executable).extract(
        trace,
        destination,
        target_executable="Game.exe",
        max_etl_bytes=4 * 1024**3,
    )

    assert result.status == "skipped_resource_limit"
    assert launched == []
