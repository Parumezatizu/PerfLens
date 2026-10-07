from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

from perflens.clock_sync import ClockAnchor, fit_qpc_utc_alignment
from perflens.etw_correlation import (
    EtwNormalizationQuality,
    EtwNormalizedRecord,
    EtwNormalizer,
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
