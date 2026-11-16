from __future__ import annotations

import csv
import hashlib
import gzip
import json
import sqlite3
import sys
from dataclasses import FrozenInstanceError, fields
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from random import Random
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from perflens.etl_analysis_core import analyze_raw_export as shared_analyze_raw_export  # noqa: E402
from perflens import etl_analysis_core as etl_core  # noqa: E402
from perflens.artifact_store import FilesystemArtifactStore  # noqa: E402
from perflens.domain import Artifact, Run  # noqa: E402
from perflens.etl_analysis import EtlAnalysisService  # noqa: E402
from tools.wpr_etl.analyze import (  # noqa: E402
    AnalysisCandidate,
    Candidate,
    EVENT_COLUMNS,
    _feature_seeds,
    analyze,
    analyze_raw_export,
    main,
)


NS_MS = 1_000_000
BIN_NS = 5 * NS_MS
TARGET = "Client-Win64-Shipping.exe"

_LEGACY_OUTPUT_SHA256 = {
    "default": {
        "cause_summary.csv": "8f9a29c659441bc332949587798674c603bd5d4484cb567613ecb3f0d675a65c",
        "event_windows.csv": "0721cd4787fdeef8e8dd10705e3dce8bd412ea3cccade7b5fbdaba1713f93e85",
        "events.csv": "f4330f9bacc096d935ee45191b817956ed82d2959f421a1267835856cdbd8d4a",
        "report.md": "13a703a1c7613caf5eca03797155de67a037454c558806a390459cab2047b278",
        "timeline.csv": "ac455b257e14a051db359275f767ba557f5fdbfad5b535062a299bf9b4c57902",
    },
    "trim4": {
        "cause_summary.csv": "a92436935e4e857c624eb3abccdb9a345cfd77fa18fbdaa67db64bb004fbbde4",
        "event_windows.csv": "3b135032dd1edc9f4c9b696ff2d1eb75c69b14d3d2473944bfeebd7abf517f14",
        "events.csv": "d7fcb9689a1ae059524bfb44482c8439526f1b475d6d3088e2fd55b5b74f5dbd",
        "report.md": "4e8d1235e3c16f006df821f9e5179e864bb012ba4966808f2d6aa88429f96c89",
        "timeline.csv": "57d56dda8147ea71179639ec4129977e72487911ae9435d29a8f6f8d59c3bdba",
    },
    "context2": {
        "cause_summary.csv": "e47cc1f36ec66671f251cbe760c8cff9cdd4bdd6976d2cc7ef7282f54cb035fc",
        "event_windows.csv": "c713ecbe6f5f176c5de4ac9b993e4d71dc2cc50e5ee2929c40edc88650a48b15",
        "events.csv": "512e1ea182e632fef403d75acb82b7c46d01c6c2dde2b849eaeac2f4cc72608c",
        "report.md": "2e3046681985d0a08cc538a01927ca7f18c0821d44c36a76a7b93b6bd6086c8c",
        "timeline.csv": "320200bbb5a86d7cb0e59b3d93345014d01cd436668c51a67e2652b13d593602",
    },
}


def _write_gzip_jsonl(path: Path, rows: list[dict]) -> None:
    with gzip.open(path, "wt", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, sort_keys=True) + "\n")


def _fixture(raw_dir: Path) -> None:
    raw_dir.mkdir(parents=True)
    metadata = {
        "schema_version": 1,
        "source_file_name": "test.etl",
        "source_file_size_bytes": 123,
        "source_unchanged_during_extraction": True,
        "target_executable": TARGET,
        "target_process_ids": [42],
        "logical_processor_count": 12,
        "timeline_bin_width_ns": BIN_NS,
    }
    (raw_dir / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    (raw_dir / "processes.jsonl").write_text(json.dumps({"process_id": 42, "process_name": TARGET}) + "\n", encoding="utf-8")

    bins = []
    for index in range(2000):
        start = index * BIN_NS
        in_flush_stall = 300 <= index < 320
        in_fault_stall = 600 <= index < 620
        in_asset_stall = 1400 <= index < 1420
        in_internal_wait = 1600 <= index < 1620
        in_mixed_stall = 1800 <= index < 1820
        in_multi_core = 1300 <= index < 1320
        in_dpc_stall = 140 <= index < 160
        in_pagefile_read_stall = 1940 <= index < 1960
        in_adjacent_cpu_drop = 840 <= index < 860
        idle = 45_000_000 if in_flush_stall or in_fault_stall or in_asset_stall or in_internal_wait or in_mixed_stall or in_dpc_stall or in_pagefile_read_stall else (3_000_000 if in_multi_core else 12_000_000)
        running = BIN_NS * 12 - idle
        game = BIN_NS * 2 if in_multi_core else (0 if in_flush_stall or in_fault_stall or in_asset_stall or in_internal_wait or in_mixed_stall or in_dpc_stall or in_pagefile_read_stall or in_adjacent_cpu_drop else BIN_NS)
        bins.append({
            "start_rel_ns": start,
            "stop_rel_ns": start + BIN_NS,
            "bin_width_ns": BIN_NS,
            "logical_processor_count": 12,
            "cpu_coverage_ns": BIN_NS * 12,
            "cpu_running_ns": running,
            "cpu_idle_ns": idle,
            "game_running_ns": game,
        })
    _write_gzip_jsonl(raw_dir / "system_cpu_bins.jsonl.gz", bins)

    # A single target thread occupies one logical CPU for 100 ms. A separate
    # ready event earlier in the trace reaches its next schedule-in after 2 ms.
    scheduling = [
        {"start_rel_ns": 502 * NS_MS, "stop_rel_ns": 507 * NS_MS, "processor": 0,
         "process_id": 42, "process_name": TARGET, "thread_id": 99, "thread_name": "GameThread"}
    ]
    for start in range(4000 * NS_MS, 4100 * NS_MS, BIN_NS):
        scheduling.append({
            "start_rel_ns": start,
            "stop_rel_ns": start + BIN_NS,
            "processor": 2,
            "process_id": 42,
            "process_name": TARGET,
            "thread_id": 99,
            "thread_name": "GameThread",
            "end_state": "Ready",
        })
    scheduling.extend([
        {"start_rel_ns": 6500 * NS_MS, "stop_rel_ns": 6600 * NS_MS, "processor": 0,
         "process_id": 42, "process_name": TARGET, "thread_id": 100, "thread_name": "RenderWorker", "end_state": "Waiting"},
        {"start_rel_ns": 6560 * NS_MS, "stop_rel_ns": 6600 * NS_MS, "processor": 1,
         "process_id": 42, "process_name": TARGET, "thread_id": 99, "thread_name": "GameThread", "end_state": "Ready"},
    ])
    _write_gzip_jsonl(raw_dir / "cpu_scheduling.jsonl.gz", scheduling)

    _write_gzip_jsonl(raw_dir / "ready_threads.jsonl.gz", [
        {"timestamp_rel_ns": 500 * NS_MS, "process_id": 42, "process_name": TARGET,
         "thread_id": 99, "thread_name": "GameThread"},
        {"timestamp_rel_ns": 6500 * NS_MS, "process_id": 42, "process_name": TARGET,
         "thread_id": 99, "thread_name": "GameThread"}
    ])
    _write_gzip_jsonl(raw_dir / "cpu_samples.jsonl.gz", [
        {"timestamp_rel_ns": 4010 * NS_MS, "weight_ns": 1 * NS_MS, "processor": 2,
         "process_id": 42, "process_name": TARGET, "thread_id": 99,
         "top_stack_frame": "Game.exe!Tick", "call_stack": "Game.exe!Tick <- Engine.dll!Run"},
        {"malformed": True},
    ])
    _write_gzip_jsonl(raw_dir / "disk_io.jsonl.gz", [
        {"initialize_rel_ns": 1510 * NS_MS, "complete_rel_ns": 1600 * NS_MS,
         "io_time_ns": 90 * NS_MS, "service_time_ns": 88 * NS_MS,
         "process_id": 42, "process_name": TARGET, "thread_id": 99,
         "io_type": "Flush", "path": "C:\\Wuthering Waves\\data\\chunk.pak",
         "size_bytes": 4096, "disk_number": 0, "queue_depth_at_start": 1},
        {"initialize_rel_ns": 4500 * NS_MS, "complete_rel_ns": 4620 * NS_MS,
         "io_time_ns": 120 * NS_MS, "service_time_ns": 4 * NS_MS,
         "process_id": 42, "process_name": TARGET, "thread_id": 99,
         "io_type": "Read", "path": "D:\\Wuthering Waves\\assets\\asset.pak",
         "size_bytes": 4096, "disk_number": 0},
        {"initialize_rel_ns": 4800 * NS_MS, "complete_rel_ns": 4805 * NS_MS,
         "io_time_ns": 5 * NS_MS, "service_time_ns": 25 * NS_MS,
         "process_id": 42, "process_name": TARGET, "thread_id": 99,
         "io_type": "Write", "path": "C:\\Wuthering Waves\\cache\\shader.bin",
         "size_bytes": 4096, "disk_number": 0},
        {"initialize_rel_ns": 7010 * NS_MS, "complete_rel_ns": 7015 * NS_MS,
         "io_time_ns": 5 * NS_MS, "service_time_ns": 3 * NS_MS,
         "process_id": 42, "process_name": TARGET, "thread_id": 99,
         "io_type": "Read", "path": "D:\\Wuthering Waves\\assets\\tile_a.pak", "size_bytes": 1_048_576},
        {"initialize_rel_ns": 7020 * NS_MS, "complete_rel_ns": 7025 * NS_MS,
         "io_time_ns": 5 * NS_MS, "service_time_ns": 3 * NS_MS,
         "process_id": 42, "process_name": TARGET, "thread_id": 99,
         "io_type": "Read", "path": "D:\\Wuthering Waves\\assets\\tile_b.pak", "size_bytes": 1_048_576},
        {"initialize_rel_ns": 9010 * NS_MS, "complete_rel_ns": 9100 * NS_MS,
         "io_time_ns": 90 * NS_MS, "service_time_ns": 45 * NS_MS,
         "process_id": 42, "process_name": TARGET, "thread_id": 99,
         "io_type": "Flush", "path": "C:\\Wuthering Waves\\data\\region.pak", "size_bytes": 4096},
        {"initialize_rel_ns": 5210 * NS_MS, "complete_rel_ns": 5300 * NS_MS,
         "io_time_ns": 90 * NS_MS, "service_time_ns": 45 * NS_MS,
         "process_id": 42, "process_name": TARGET, "thread_id": 99,
         "io_type": "Flush", "path": "C:\\Wuthering Waves\\data\\unrelated.pak", "size_bytes": 4096},
        {"initialize_rel_ns": 9705 * NS_MS, "complete_rel_ns": 9750 * NS_MS,
         "io_time_ns": 45 * NS_MS, "service_time_ns": 30 * NS_MS,
         "process_id": 4, "process_name": "System", "thread_id": 4,
         "io_type": "Read", "path": "C:\\pagefile.sys", "file_name": "pagefile.sys", "size_bytes": 4096},
    ])
    _write_gzip_jsonl(raw_dir / "hard_faults.jsonl.gz", [
        *[
            {"timestamp_rel_ns": (3000 + index * 20) * NS_MS,
             "process_id": 42, "process_name": TARGET, "thread_id": 99,
             "path": "C:\\pagefile.sys", "file_name": "pagefile.sys",
             "size_bytes": 5_000_000, "io_time_ns": 8 * NS_MS}
            for index in range(7)
        ],
        *[
            {"timestamp_rel_ns": (9010 + index * 5) * NS_MS,
             "process_id": 42, "process_name": TARGET, "thread_id": 99,
             "path": "C:\\pagefile.sys", "file_name": "pagefile.sys",
             "size_bytes": 4_000_000, "io_time_ns": 8 * NS_MS}
            for index in range(5)
        ],
        *[
            {"timestamp_rel_ns": (12_000 + index * 400) * NS_MS,
             "process_id": 42, "process_name": TARGET, "thread_id": 99,
             "path": "D:\\Wuthering Waves\\assets\\slowly-touched.pak",
             "file_name": "slowly-touched.pak", "size_bytes": 4096, "io_time_ns": 1 * NS_MS}
            for index in range(5)
        ],
    ])
    _write_gzip_jsonl(raw_dir / "dpc_isr.jsonl.gz", [
        {"start_rel_ns": 700 * NS_MS, "stop_rel_ns": 704 * NS_MS,
         "duration_ns": 4 * NS_MS, "processor": 0, "kind": "DPC", "module": "dxgkrnl.sys"}
    ])
    _write_gzip_jsonl(raw_dir / "memory_utilization.jsonl.gz", [
        {"timestamp_rel_ns": 0, "commit_bytes": 8_000_000_000,
         "active_in_use_bytes": 6_000_000_000, "standby_bytes": 2_000_000_000,
         "modified_bytes": 100_000_000, "free_bytes": 1_000_000_000, "zero_bytes": 200_000_000}
    ])
    _write_gzip_jsonl(raw_dir / "threads.jsonl.gz", [
        {"process_id": 42, "process_name": TARGET, "thread_id": 99,
         "thread_name": "GameThread", "new_thread_stack": "Game.exe!Start"}
    ])


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _raw_hashes(raw_dir: Path) -> dict[str, str]:
    return {
        path.relative_to(raw_dir).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(raw_dir.rglob("*"))
        if path.is_file()
    }


def test_legacy_outputs_match_pre_refactor_baseline_hashes(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    profiles = (
        ("default", {}),
        ("trim4", {"exclude_edge_seconds": 4.0}),
        ("context2", {"exclude_edge_seconds": 2.0, "require_cpu_bin_context": True}),
    )

    for profile, options in profiles:
        output_dir = tmp_path / profile
        candidates, status = analyze(raw_dir, output_dir, **options)
        assert candidates
        assert isinstance(candidates[0], Candidate)
        assert not status.warnings
        for filename, expected_sha256 in _LEGACY_OUTPUT_SHA256[profile].items():
            actual_sha256 = hashlib.sha256((output_dir / filename).read_bytes()).hexdigest()
            assert actual_sha256 == expected_sha256, f"{profile}/{filename} changed"


def test_ready_rows_keep_legacy_candidate_details_and_report_counts(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    output_dir = tmp_path / "analysis"
    _fixture(raw_dir)
    with gzip.open(raw_dir / "ready_threads.jsonl.gz", "wt", encoding="utf-8") as stream:
        for row in (
            {"timestamp_rel_ns": 800 * NS_MS, "process_id": 42, "process_name": TARGET,
             "thread_id": 77, "thread_name": "ZeroWait"},
            {"timestamp_rel_ns": 800 * NS_MS, "process_id": 42, "process_name": TARGET,
             "thread_id": 89, "thread_name": "EqualTimestamp"},
            {"timestamp_rel_ns": 800 * NS_MS, "process_id": 42, "process_name": TARGET,
             "thread_id": 123, "thread_name": "NoScheduleInCandidate"},
            {"timestamp_rel_ns": 900 * NS_MS, "process_id": 42, "process_name": TARGET,
             "thread_id": 88, "thread_name": "ExactFiveMs"},
            {"timestamp_rel_ns": 1200 * NS_MS, "process_id": 42, "process_name": TARGET,
             "thread_id": 123, "thread_name": "NoScheduleIn"},
            {"process_id": 42, "process_name": TARGET, "thread_id": 123},
            {"timestamp_rel_ns": 1200 * NS_MS, "process_id": 42, "process_name": TARGET},
            {"timestamp_rel_ns": 850 * NS_MS, "process_id": 4, "process_name": "System",
             "thread_id": 77, "thread_name": "NonTarget"},
        ):
            stream.write(json.dumps(row) + "\n")
    with gzip.open(raw_dir / "cpu_scheduling.jsonl.gz", "at", encoding="utf-8") as stream:
        for row in (
            {"start_rel_ns": 800 * NS_MS, "stop_rel_ns": 805 * NS_MS,
             "process_id": 42, "process_name": TARGET, "thread_id": 77},
            {"start_rel_ns": 805 * NS_MS, "stop_rel_ns": 810 * NS_MS,
             "process_id": 42, "process_name": TARGET, "thread_id": 89},
            {"start_rel_ns": 905 * NS_MS, "stop_rel_ns": 910 * NS_MS,
             "process_id": 42, "process_name": TARGET, "thread_id": 88},
        ):
            stream.write(json.dumps(row) + "\n")

    candidates, status = analyze(raw_dir, output_dir)
    ready_candidate = next(candidate for candidate in candidates if candidate.correlated_ready)
    ready_details = {
        (row["thread_id"], row["_latency_ns"]): row
        for row in ready_candidate.correlated_ready
    }

    assert not status.warnings
    assert (77, 0) in ready_details
    assert (89, 5 * NS_MS) in ready_details
    assert (88, 5 * NS_MS) in ready_details
    assert not any(row["thread_id"] == 123 for row in ready_candidate.correlated_ready)
    equal_timestamp_threads = [
        row["thread_id"] for row in ready_candidate.correlated_ready
        if row.get("timestamp_rel_ns") == 800 * NS_MS
    ]
    assert equal_timestamp_threads == [77, 89]
    assert ready_details[(77, 0)]["thread_name"] == "ZeroWait"
    assert ready_candidate.max_ready_ms == pytest.approx(5.0)
    report = (output_dir / "report.md").read_text(encoding="utf-8")
    assert "target ready events: 5" in report
    assert "estimated waits >=5 ms: 2" in report

    cli_output = tmp_path / "cli-analysis"
    assert main(["--raw-dir", str(raw_dir), "--output-dir", str(cli_output)]) == 0
    for filename in ("timeline.csv", "events.csv", "event_windows.csv", "cause_summary.csv", "report.md"):
        assert (cli_output / filename).read_bytes() == (output_dir / filename).read_bytes()


def test_output_free_result_and_cli_leave_raw_export_unchanged(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    before = _raw_hashes(raw_dir)
    unused_output = tmp_path / "must-not-be-created"

    assert analyze_raw_export is shared_analyze_raw_export
    result = shared_analyze_raw_export(raw_dir)

    assert result.schema_version == 1
    assert result.analysis_version == "wpr-etl-analysis/1"
    assert result.timestamp_basis == "etl_relative_ns"
    assert result.options.exclude_edge_seconds == 0.0
    assert result.options.require_cpu_bin_context is False
    assert result.candidates
    dto = next(candidate for candidate in result.candidates if "disk_io" in candidate.evidence_codes)
    assert isinstance(dto, AnalysisCandidate)
    assert tuple(field.name for field in fields(dto)) == (
        "candidate_id", "start_rel_ns", "stop_rel_ns", "category", "confidence", "evidence_codes"
    )
    assert all(code in {
        "cpu_idle_spike", "disk_io", "dpc_isr", "flush_io", "game_cpu_drop",
        "hard_fault_burst", "pagefile_fault", "pagefile_read", "ready_latency",
        "thread_one_lcpu",
    } for code in dto.evidence_codes)
    assert not hasattr(dto, "seeds")
    assert not hasattr(dto, "correlated_io")
    assert "Wuthering" not in repr(result)
    with pytest.raises(FrozenInstanceError):
        dto.category = "mutated"  # type: ignore[misc]
    assert result.quality.files_seen
    assert result.quality.empty_files == ()
    assert result.quality.missing_files == ()
    all_evidence_codes = {code for candidate in result.candidates for code in candidate.evidence_codes}
    assert {"flush_io", "pagefile_fault", "pagefile_read"}.issubset(all_evidence_codes)
    assert {"game_cpu_drop", "cpu_idle_spike"}.issubset(all_evidence_codes)
    assert not unused_output.exists()
    assert _raw_hashes(raw_dir) == before
    cli_output = tmp_path / "cli-output"
    assert main(["--raw-dir", str(raw_dir), "--output-dir", str(cli_output)]) == 0
    assert _raw_hashes(raw_dir) == before
    for filename, expected_sha256 in _LEGACY_OUTPUT_SHA256["default"].items():
        actual_sha256 = hashlib.sha256((cli_output / filename).read_bytes()).hexdigest()
        assert actual_sha256 == expected_sha256, f"CLI {filename} changed"


def test_compact_ready_scratch_is_outside_raw_and_removed_after_sqlite_error(
    tmp_path: Path,
    monkeypatch,
) -> None:
    raw_dir = tmp_path / "raw"
    scratch = tmp_path / "scratch"
    _fixture(raw_dir)
    scratch.mkdir()
    before = _raw_hashes(raw_dir)
    monkeypatch.setattr(etl_core.tempfile, "tempdir", str(scratch))

    closed = []
    original_close = etl_core._ReadyObservationStore.close

    def fail_finalize(_store):
        raise sqlite3.OperationalError("injected scratch failure")

    def tracked_close(store):
        original_close(store)
        closed.append(True)

    monkeypatch.setattr(etl_core._ReadyObservationStore, "finalize_ready", fail_finalize)
    monkeypatch.setattr(etl_core._ReadyObservationStore, "close", tracked_close)
    with pytest.raises(OSError, match="ready-observation scratch analysis failed"):
        shared_analyze_raw_export(raw_dir)

    assert closed == [True]
    assert list(scratch.iterdir()) == []
    assert _raw_hashes(raw_dir) == before


def test_compact_ready_scratch_cleans_up_on_cancellation(tmp_path: Path, monkeypatch) -> None:
    raw_dir = tmp_path / "raw"
    scratch = tmp_path / "scratch"
    _fixture(raw_dir)
    scratch.mkdir()
    before = _raw_hashes(raw_dir)
    monkeypatch.setattr(etl_core.tempfile, "tempdir", str(scratch))

    def cancel_add(_store, _timestamp_ns, _thread_id, _latency_ns=None):
        raise KeyboardInterrupt

    monkeypatch.setattr(etl_core._ReadyObservationStore, "add_ready", cancel_add)
    with pytest.raises(KeyboardInterrupt):
        shared_analyze_raw_export(raw_dir)

    assert list(scratch.iterdir()) == []
    assert _raw_hashes(raw_dir) == before


def test_compact_ready_scratch_refuses_raw_root_and_insufficient_disk(
    tmp_path: Path,
    monkeypatch,
) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    before = _raw_hashes(raw_dir)

    monkeypatch.setattr(etl_core.tempfile, "tempdir", str(raw_dir))
    with pytest.raises(ValueError, match="outside the read-only Raw export"):
        shared_analyze_raw_export(raw_dir)
    assert _raw_hashes(raw_dir) == before

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(etl_core.tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(etl_core.shutil, "disk_usage", lambda _path: SimpleNamespace(free=0))
    with pytest.raises(OSError, match="free scratch space"):
        shared_analyze_raw_export(raw_dir)
    assert list(scratch.iterdir()) == []
    assert _raw_hashes(raw_dir) == before


def test_compact_ready_scratch_rejects_values_outside_sqlite_integer_range(
    tmp_path: Path,
    monkeypatch,
) -> None:
    raw_dir = tmp_path / "raw"
    scratch = tmp_path / "scratch"
    _fixture(raw_dir)
    scratch.mkdir()
    monkeypatch.setattr(etl_core.tempfile, "tempdir", str(scratch))

    with pytest.raises(ValueError, match="signed 64-bit integer range"):
        with etl_core._temporary_ready_observation_store(raw_dir) as store:
            store.add_ready(2**63, 1, 0)
    assert list(scratch.iterdir()) == []


def test_ready_store_uses_inclusive_bounds_and_keeps_zero_latency(tmp_path: Path) -> None:
    store = etl_core._ReadyObservationStore(tmp_path / "ready.sqlite3", 128 * 1024 * 1024)
    try:
        store.add_schedule_start(100, 7)
        store.add_schedule_start(300, 7)
        store.add_schedule_start(5_000_000, 8)
        store.finalize_schedules()
        store.add_ready(100, 7)
        store.add_ready(200, 7)
        store.add_ready(0, 8)
        store.add_ready(301, 7)

        assert store.finalize_ready() == 1
        assert store.max_latency_between(100, 200) == 100
        assert store.max_latency_between(100, 100) == 0
        assert store.max_latency_between(201, 299) is None
        assert store.max_latency_between(301, 400) is None
        assert store.max_latency_between(200, 100) is None
        assert [(row[0], row[2]) for row in store.iter_by_thread()] == [
            (100, 0), (200, 100), (0, 5_000_000),
        ]
    finally:
        store.close()


def test_compact_dpc_store_preserves_inclusive_overlap_and_summary_details(tmp_path: Path) -> None:
    store = etl_core._ReadyObservationStore(tmp_path / "dpc.sqlite3", 128 * 1024 * 1024)
    try:
        store.add_dpc(0, 99, 99, "DPC", "expired.sys")
        store.add_dpc(100, 200, 100, "ISR", "z.sys")
        store.add_dpc(200, 300, 2 * NS_MS, "DPC", "a.sys")
        store.add_dpc(300, 400, 5 * NS_MS, "DPC", "z.sys")
        store.finalize_dpc()

        assert store.dpc_overlap_summary(200, 300) == (3, 5 * NS_MS, ("a.sys", "z.sys"))
        assert store.dpc_overlap_summary(201, 299) == (1, 2 * NS_MS, ("a.sys",))
        assert store.dpc_overlap_summary(401, 500) == (0, None, ())
        assert [row["_duration_ns"] for row in store.iter_dpc_hitches()] == [
            2 * NS_MS, 5 * NS_MS,
        ]
        assert store.dpc_summary() == etl_core._DpcSummary(
            count=4,
            max_span_ns=100,
            max_duration_ns=5 * NS_MS,
            longest_kind="DPC",
            longest_module="z.sys",
            amd_max_duration_ns=None,
            count_over_500us=2,
            count_over_2ms=2,
            count_over_5ms=1,
        )
    finally:
        store.close()


def test_compact_dpc_overlap_clamps_windows_to_sqlite_integer_range(tmp_path: Path) -> None:
    maximum = 2**63 - 1
    minimum = -(2**63)
    store = etl_core._ReadyObservationStore(tmp_path / "dpc-int64.sqlite3", 128 * 1024 * 1024)
    try:
        store.add_dpc(maximum - 2 * NS_MS, maximum, 2 * NS_MS, "DPC", "edge.sys")
        store.finalize_dpc()

        assert store.dpc_overlap_summary(maximum - 2 * NS_MS, maximum + 1) == (
            1, 2 * NS_MS, ("edge.sys",),
        )
        assert store.dpc_overlap_summary(maximum + 1, maximum + 2) == (0, None, ())
        assert store.dpc_overlap_summary(minimum - 2, minimum - 1) == (0, None, ())
    finally:
        store.close()


def test_compact_dpc_overlap_matches_closed_interval_reference_for_many_windows(tmp_path: Path) -> None:
    random = Random(0xD0C)
    rows = []
    for index in range(2_000):
        start = random.randrange(0, 20_000_000_000)
        stop = start + random.randrange(1, 500_000_001)
        duration = random.randrange(1, 500_000_001)
        rows.append((start, stop, duration, "DPC", f"driver-{index % 7}.sys"))
    rows.extend([
        (0, 15_000_000_000, 15_000_000_000, "ISR", "long.sys"),
        (8_000_000_000, 8_000_000_001, 1, "ISR", "edge.sys"),
    ])
    store = etl_core._ReadyObservationStore(tmp_path / "dpc-overlap.sqlite3", 128 * 1024 * 1024)
    try:
        for row in rows:
            store.add_dpc(*row)
        store.finalize_dpc()

        windows = [(0, 1), (8_000_000_001, 8_000_000_001)]
        windows.extend(
            (start, start + random.randrange(0, 750_000_001))
            for start in (random.randrange(0, 20_000_000_000) for _ in range(128))
        )
        for window_start, window_stop in windows:
            matching = [
                row for row in rows
                if row[0] <= window_stop and row[1] >= window_start
            ]
            expected = (
                len(matching),
                max((row[2] for row in matching), default=None),
                tuple(sorted({row[4] for row in matching if row[4]})),
            )
            assert store.dpc_overlap_summary(window_start, window_stop) == expected
    finally:
        store.close()


def test_compact_outputs_preserve_dpc_evidence_when_module_is_missing(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    _write_gzip_jsonl(raw_dir / "dpc_isr.jsonl.gz", [
        {"start_rel_ns": 700 * NS_MS, "stop_rel_ns": 704 * NS_MS,
         "duration_ns": 4 * NS_MS, "kind": "DPC"},
    ])
    legacy_dir = tmp_path / "legacy"
    compact_dir = tmp_path / "compact"

    candidates, status = analyze(raw_dir, legacy_dir)
    assert not status.warnings
    assert any("DPC/ISR module(s): ." in " | ".join(candidate.evidence) for candidate in candidates)
    assert main(["--raw-dir", str(raw_dir), "--output-dir", str(compact_dir)]) == 0
    for filename in etl_core.OUTPUT_FILES:
        assert (compact_dir / filename).read_bytes() == (legacy_dir / filename).read_bytes()


def test_compact_dpc_seed_merge_preserves_effective_stop_note_order(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    with gzip.open(raw_dir / "dpc_isr.jsonl.gz", "at", encoding="utf-8") as stream:
        for row in (
            {"start_rel_ns": 700 * NS_MS, "stop_rel_ns": 702 * NS_MS,
             "duration_ns": 30 * NS_MS, "kind": "ISR", "module": "long.sys"},
            {"start_rel_ns": 700 * NS_MS, "stop_rel_ns": 702 * NS_MS,
             "duration_ns": 10 * NS_MS, "kind": "DPC", "module": "short.sys"},
        ):
            stream.write(json.dumps(row) + "\n")
    with gzip.open(raw_dir / "disk_io.jsonl.gz", "at", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "initialize_rel_ns": 700 * NS_MS,
            "complete_rel_ns": 720 * NS_MS,
            "io_time_ns": 25 * NS_MS,
            "service_time_ns": 25 * NS_MS,
            "io_type": "Read",
            "process_id": 42,
            "process_name": TARGET,
            "path": r"C:\Games\example.pak",
        }) + "\n")

    legacy_dir = tmp_path / "legacy"
    compact_dir = tmp_path / "compact"
    analyze(raw_dir, legacy_dir)
    assert main(["--raw-dir", str(raw_dir), "--output-dir", str(compact_dir)]) == 0
    for filename in etl_core.OUTPUT_FILES:
        assert (compact_dir / filename).read_bytes() == (legacy_dir / filename).read_bytes()


def test_compact_seed_merge_preserves_negative_relative_timestamp_grouping(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    with gzip.open(raw_dir / "cpu_scheduling.jsonl.gz", "at", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "start_rel_ns": -15 * NS_MS,
            "stop_rel_ns": -14 * NS_MS,
            "process_id": 42,
            "process_name": TARGET,
            "thread_id": 42,
            "thread_name": "EarlyThread",
        }) + "\n")
    with gzip.open(raw_dir / "ready_threads.jsonl.gz", "at", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "timestamp_rel_ns": -20 * NS_MS,
            "process_id": 42,
            "process_name": TARGET,
            "thread_id": 42,
            "thread_name": "EarlyThread",
        }) + "\n")
    with gzip.open(raw_dir / "dpc_isr.jsonl.gz", "at", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "start_rel_ns": 20 * NS_MS,
            "stop_rel_ns": 22 * NS_MS,
            "duration_ns": 2 * NS_MS,
            "processor": 0,
            "kind": "DPC",
            "module": "driver.sys",
        }) + "\n")

    legacy_dir = tmp_path / "legacy"
    compact_dir = tmp_path / "compact"
    analyze(raw_dir, legacy_dir)
    assert main(["--raw-dir", str(raw_dir), "--output-dir", str(compact_dir)]) == 0
    for filename in etl_core.OUTPUT_FILES:
        assert (compact_dir / filename).read_bytes() == (legacy_dir / filename).read_bytes()


def test_ready_store_handles_many_overlapping_candidate_windows(tmp_path: Path) -> None:
    row_count = 3_000
    store = etl_core._ReadyObservationStore(tmp_path / "ready.sqlite3", 128 * 1024 * 1024)
    try:
        for index in range(row_count):
            timestamp = index * 1_000_000
            thread_id = index + 1
            store.add_schedule_start(timestamp + 2_000_000, thread_id)
            store.add_ready(timestamp, thread_id)
        store.finalize_schedules()
        store.finalize_ready()

        observed = [
            store.max_latency_between(index * 10_000_000, index * 10_000_000 + 1_000_000_000)
            for index in range(64)
        ]
        assert observed == [2_000_000] * 64
    finally:
        store.close()


def test_ready_store_closes_connection_if_initialization_fails(
    tmp_path: Path,
    monkeypatch,
) -> None:
    connection = SimpleNamespace(closed=False)

    def fail_execute(_statement):
        raise sqlite3.OperationalError("injected initialization failure")

    def close_connection():
        connection.closed = True

    connection.execute = fail_execute
    connection.close = close_connection
    monkeypatch.setattr(etl_core.sqlite3, "connect", lambda _path: connection)

    with pytest.raises(sqlite3.OperationalError, match="injected initialization failure"):
        etl_core._ReadyObservationStore(tmp_path / "ready.sqlite3", 128 * 1024 * 1024)
    assert connection.closed


def test_compact_ready_scratch_cleans_up_when_sqlite_page_limit_is_reached(
    tmp_path: Path,
    monkeypatch,
) -> None:
    raw_dir = tmp_path / "raw"
    scratch = tmp_path / "scratch"
    _fixture(raw_dir)
    scratch.mkdir()
    before = _raw_hashes(raw_dir)
    monkeypatch.setattr(etl_core.tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(etl_core, "_READY_SCRATCH_MIN_BYTES", 32 * 1024)
    monkeypatch.setattr(etl_core, "_READY_SCRATCH_MAX_BYTES", 32 * 1024)
    monkeypatch.setattr(etl_core, "_READY_SCRATCH_FACTOR", 0)

    with pytest.raises(OSError, match="ready-observation scratch analysis failed"):
        shared_analyze_raw_export(raw_dir)

    assert list(scratch.iterdir()) == []
    assert _raw_hashes(raw_dir) == before


def test_safe_evidence_codes_use_existing_flush_threshold_without_raw_paths() -> None:
    candidate = etl_core.Candidate("E000001", 0, NS_MS, [])
    candidate.correlated_game_cpu_drop = True
    candidate.correlated_cpu_idle_rise = True
    candidate.correlated_io = [
        {
            "_kind": "Flush", "_io_ns": 20 * NS_MS, "_service_ns": 0,
            "path": r"C:\private\save\trace-target.pak",
        },
        {
            "_kind": "Read", "_io_ns": NS_MS, "_service_ns": NS_MS,
            "path": r"C:\private\pagefile.sys", "file_name": "pagefile.sys",
        },
    ]
    candidate.correlated_faults = [
        {"path": r"C:\private\pagefile.sys", "file_name": "pagefile.sys"}
    ]

    at_threshold = etl_core._to_analysis_candidate(candidate)
    assert set(at_threshold.evidence_codes) == {
        "game_cpu_drop", "cpu_idle_spike", "pagefile_fault", "pagefile_read"
    }
    assert "C:\\private" not in repr(at_threshold)

    candidate.correlated_io[0]["_service_ns"] = 20 * NS_MS + 1
    above_threshold = etl_core._to_analysis_candidate(candidate)
    assert "flush_io" in above_threshold.evidence_codes


def test_cli_help_retains_legacy_description(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])

    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert "Deterministic analysis of WprEtlExtractor JSONL exports." in help_text
    assert "without a simultaneous PresentMon" in help_text


def test_empty_source_quality_is_reported_without_changing_legacy_classification(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    _write_gzip_jsonl(raw_dir / "ready_threads.jsonl.gz", [])

    result = analyze_raw_export(raw_dir)

    assert "ready_threads.jsonl.gz" in result.quality.empty_files
    assert "ready_threads.jsonl.gz" not in result.quality.incomplete_files
    categories = {candidate.category for candidate in result.candidates}
    assert "A" in categories
    assert "F" in categories


def test_output_free_quality_reports_missing_files(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    (raw_dir / "disk_io.jsonl.gz").unlink()

    result = analyze_raw_export(raw_dir)

    assert "disk_io.jsonl.gz" in result.quality.missing_files
    assert "disk_io.jsonl.gz" in result.quality.incomplete_files


def test_output_free_quality_reports_broken_gzip(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    (raw_dir / "dpc_isr.jsonl.gz").write_bytes(b"not a gzip stream")

    result = analyze_raw_export(raw_dir)

    assert "dpc_isr.jsonl.gz" in result.quality.incomplete_files
    assert "dpc_isr.jsonl.gz" not in result.quality.empty_files
    assert any("dpc_isr.jsonl.gz could not be fully read" in warning for warning in result.quality.warnings)


def test_output_free_quality_reports_malformed_json_rows(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    with gzip.open(raw_dir / "cpu_samples.jsonl.gz", "at", encoding="utf-8") as stream:
        stream.write("not valid JSON\n")

    result = analyze_raw_export(raw_dir)

    assert ("cpu_samples.jsonl.gz", 1) in result.quality.malformed_rows
    assert "cpu_samples.jsonl.gz" in result.quality.incomplete_files
    assert any("skipped 1 malformed row(s)" in warning for warning in result.quality.warnings)


def test_correlated_feature_interval_index_matches_linear_reference_randomized() -> None:
    rng = Random(441)
    kinds = ("game_cpu_drop", "cpu_idle_spike", "dpc_isr")
    all_seeds = []
    for _ in range(1_000):
        start = rng.randrange(-5 * 1_000_000_000, 5 * 1_000_000_000)
        stop = start + rng.randrange(0, 500 * NS_MS)
        all_seeds.append(etl_core.Seed(rng.choice(kinds), start, stop))

    candidates = []
    for index in range(250):
        start = rng.randrange(-5 * 1_000_000_000, 5 * 1_000_000_000)
        stop = start + rng.randrange(0, 500 * NS_MS)
        candidates.append(etl_core.Candidate(f"R{index:06d}", start, stop, []))

    # Closed intervals that touch either expanded-window endpoint still overlap.
    boundary_start = 10_000_000_000
    boundary_stop = 11_000_000_000
    boundary_window_start = boundary_start - etl_core.CORRELATION_NS
    boundary_window_stop = boundary_stop + etl_core.CORRELATION_NS
    all_seeds.extend((
        etl_core.Seed("game_cpu_drop", boundary_window_start - 10, boundary_window_start),
        etl_core.Seed("cpu_idle_spike", boundary_window_stop, boundary_window_stop + 10),
        etl_core.Seed("dpc_isr", 30_000_000_000 - etl_core.CORRELATION_NS,
                      30_000_000_000 + etl_core.CORRELATION_NS),
    ))
    candidates.append(etl_core.Candidate("boundary", boundary_start, boundary_stop, []))
    candidates.append(etl_core.Candidate("decoy-kind", 30_000_000_000, 30_000_000_000, []))

    availability = {
        name: True for name in (
            "ready_threads.jsonl.gz", "disk_io.jsonl.gz",
            "hard_faults.jsonl.gz", "dpc_isr.jsonl.gz",
            "system_cpu_bins.jsonl.gz", "cpu_scheduling.jsonl.gz",
            "cpu_samples.jsonl.gz", "memory_utilization.jsonl.gz", "threads.jsonl.gz",
        )
    }
    etl_core._correlate(candidates, [], [], [], [], [], availability, all_seeds)

    for candidate in candidates:
        window_start = candidate.start_ns - etl_core.CORRELATION_NS
        window_stop = candidate.stop_ns + etl_core.CORRELATION_NS
        expected_game_drop = any(
            seed.kind == "game_cpu_drop"
            and etl_core._overlap(seed.start_ns, seed.stop_ns, window_start, window_stop)
            for seed in all_seeds
        )
        expected_idle_rise = any(
            seed.kind == "cpu_idle_spike"
            and etl_core._overlap(seed.start_ns, seed.stop_ns, window_start, window_stop)
            for seed in all_seeds
        )
        assert candidate.correlated_game_cpu_drop is expected_game_drop
        assert candidate.correlated_cpu_idle_rise is expected_idle_rise
    assert candidates[-2].correlated_game_cpu_drop
    assert candidates[-2].correlated_cpu_idle_rise
    assert not candidates[-1].correlated_game_cpu_drop
    assert not candidates[-1].correlated_cpu_idle_rise


def test_correlate_scales_to_50k_dpc_candidates() -> None:
    count = 50_000
    all_seeds = []
    candidates = []
    for index in range(count):
        start = index * 1_000_000_000
        seed = etl_core.Seed("dpc_isr", start, start + NS_MS)
        all_seeds.append(seed)
        candidates.append(etl_core.Candidate(f"E{index:06d}", start, start + NS_MS, [seed]))

    availability = {
        name: True for name in (
            "ready_threads.jsonl.gz", "disk_io.jsonl.gz",
            "hard_faults.jsonl.gz", "dpc_isr.jsonl.gz",
        )
    }
    etl_core._correlate(candidates, [], [], [], [], [], availability, all_seeds)

    assert len(candidates) == count
    assert not any(candidate.correlated_game_cpu_drop for candidate in candidates)
    assert not any(candidate.correlated_cpu_idle_rise for candidate in candidates)


def test_synthetic_etw_export_produces_correlated_stutter_candidates(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    output_dir = tmp_path / "analysis"
    _fixture(raw_dir)

    candidates, status = analyze(raw_dir, output_dir)
    rows = _read_csv(output_dir / "events.csv")

    assert not status.warnings
    assert len(rows) >= 11
    assert set(EVENT_COLUMNS).issubset(rows[0])
    assert {"A", "B", "C", "D", "E", "F", "G", "mixed:C+D", "unknown"}.issubset({row["category"] for row in rows})
    flush = next(row for row in rows if "disk_io" in row["candidate_types"] and row["io_type"] == "Flush")
    assert float(flush["io_time"]) == pytest.approx(90.0)
    assert float(flush["service_time"]) == pytest.approx(88.0)
    assert flush["severity"] == "severe"
    assert "flush" in flush["inference"].lower()
    unrelated_flush = next(row for row in rows if row["io_type"] == "Flush" and "unrelated.pak" in row["path"])
    assert unrelated_flush["category"] == "unknown"

    service_stall = next(row for row in rows if row["io_type"] == "Write")
    assert float(service_stall["io_time"]) == pytest.approx(5.0)
    assert float(service_stall["service_time"]) == pytest.approx(25.0)
    assert service_stall["severity"] == "moderate"

    paging = next(row for row in rows if "hard_fault_burst" in row["candidate_types"])
    assert paging["category"] == "D"
    assert int(paging["hard_fault_count"]) >= 7
    assert paging["severity"] == "severe"
    pagefile_read = next(row for row in rows if row["io_type"] == "Read" and row["path"].lower().endswith("pagefile.sys"))
    assert pagefile_read["category"] == "D"
    assert "pagefile Read" in pagefile_read["inference"]

    saturation = next(row for row in rows if row["category"] == "B")
    assert float(saturation["system_cpu_usage"]) >= 85.0
    assert float(saturation["ready_time"]) >= 5.0
    asset = next(row for row in rows if row["category"] == "E")
    assert "game-path reads" in asset["inference"].lower()
    internal_wait = next(row for row in rows if row["category"] == "F")
    assert "no matching long I/O" in internal_wait["inference"]
    assert internal_wait["confidence"] == "low"
    driver = next(row for row in rows if row["category"] == "G")
    assert "dxgkrnl.sys" in driver["driver_modules"]
    mixed = next(row for row in rows if row["category"] == "mixed:C+D")
    assert mixed["hard_fault_file"].lower().endswith("pagefile.sys")

    single = next(row for row in rows if row["category"] == "A")
    assert single["thread_id"] == "99"
    assert 8.0 <= float(single["cpu_usage"]) <= 9.0
    assert float(single["thread_cpu_usage_lcpu_percent"]) == pytest.approx(100.0)
    assert float(single["thread_cpu_time_ms"]) == pytest.approx(100.0)
    assert int(single["context_switch_count"]) >= 19

    adjacent_drop = next(row for row in rows if "game_cpu_drop" in row["candidate_types"] and float(row["timestamp_rel_ns"]) / NS_MS > 4200)
    assert adjacent_drop["category"] != "A"
    assert adjacent_drop["confidence"] == "low"

    timeline = _read_csv(output_dir / "timeline.csv")
    assert len(timeline) == 2000
    assert timeline[0]["bin_width_ns"] == str(BIN_NS)
    assert int(timeline[802]["cpu_sample_count"]) == 1
    assert float(timeline[802]["top_thread_cpu_percent"]) == pytest.approx(100.0)
    assert int(timeline[802]["target_thread_running_ns"]) == BIN_NS
    assert int(timeline[802]["switch_out_ready_count"]) >= 1
    assert int(timeline[0]["available_approx_bytes"]) == 3_200_000_000

    windows = _read_csv(output_dir / "event_windows.csv")
    flush_id = flush["event_id"]
    flush_window = [row for row in windows if row["event_id"] == flush_id]
    assert flush_window
    assert min(float(row["offset_ms"]) for row in flush_window) <= -250
    assert max(float(row["offset_ms"]) for row in flush_window) >= 250
    report = (output_dir / "report.md").read_text(encoding="utf-8")
    assert "not confirmed frame stutters" in report
    assert "Cause mix by severity" in report
    assert "pagefile hard faults" in report
    assert "Game asset file reads/writes" in report
    assert "Largest target-process hard-fault burst within a rolling 500 ms" in report
    assert "Long Flushes" in report
    assert "max Read IO/service" in report and "max Write IO/service" in report
    assert "approximate available memory ranged" in report
    assert "Exported ETW event timestamps span `0.000000–13.601000 s`" in report
    assert "| severe (" in report and "| moderate (" in report and "| light (" in report
    summary = _read_csv(output_dir / "cause_summary.csv")
    assert any(row["group_type"] == "category" and row["group"] == "C" and int(row["count"]) >= 1 for row in summary)
    assert any(row["group_type"] == "severe_cause_presence_fractional" and row["group"] == "D" for row in summary)
    assert all("duration_p95_ms" in row and "rate_per_minute" in row for row in summary)

    trimmed_dir = tmp_path / "trimmed-analysis"
    trimmed_candidates, trimmed_status = analyze(raw_dir, trimmed_dir, exclude_edge_seconds=4.0)
    trimmed_rows = _read_csv(trimmed_dir / "events.csv")
    trimmed_report = (trimmed_dir / "report.md").read_text(encoding="utf-8")
    assert not trimmed_status.warnings
    assert 0 < len(trimmed_candidates) < len(candidates)
    assert all(int(row["start_rel_ns"]) >= 4 * 1_000_000_000 for row in trimmed_rows)
    assert all(int(row["stop_rel_ns"]) <= 9_601_000_000 for row in trimmed_rows)
    assert "candidate scope: `4.000000–9.601000 s` (`5.601 s`). Candidate-rate exposure is `5.601 s`" in trimmed_report
    assert "System CPU bins cover `0.000000–10.000000 s`; `timeline.csv` interval: `4.000000–9.605000 s`" in trimmed_report
    assert "crossing either trim boundary are dropped" in trimmed_report

    cpu_dir = tmp_path / "cpu-bin-analysis"
    cpu_candidates, cpu_status = analyze(
        raw_dir, cpu_dir, exclude_edge_seconds=2.0, require_cpu_bin_context=True
    )
    cpu_rows = _read_csv(cpu_dir / "events.csv")
    cpu_report = (cpu_dir / "report.md").read_text(encoding="utf-8")
    assert not cpu_status.warnings
    assert 0 < len(cpu_candidates) < len(candidates)
    assert all(int(row["start_rel_ns"]) - 250 * NS_MS >= 0 for row in cpu_rows)
    assert all(int(row["stop_rel_ns"]) + 250 * NS_MS <= 10_000 * NS_MS for row in cpu_rows)
    assert "candidate scope: `2.000000–10.000000 s` (`8.000 s`). Candidate-rate exposure is `7.750 s`" in cpu_report
    assert "CPU-bin context restriction: `on`" in cpu_report

    first_outputs = {name: (output_dir / name).read_bytes() for name in (
        "timeline.csv", "events.csv", "cause_summary.csv", "event_windows.csv", "report.md"
    )}
    analyze(raw_dir, output_dir)
    assert first_outputs == {name: (output_dir / name).read_bytes() for name in first_outputs}


def test_missing_and_invalid_raw_inputs_emit_empty_report_without_traceback(tmp_path: Path) -> None:
    raw_dir = tmp_path / "missing-raw"
    output_dir = tmp_path / "empty-analysis"
    raw_dir.mkdir()
    (raw_dir / "metadata.json").write_text("not json", encoding="utf-8")
    (raw_dir / "cpu_scheduling.jsonl.gz").write_bytes(b"not a gzip file")

    candidates, status = analyze(raw_dir, output_dir)

    assert candidates == []
    assert status.warnings
    assert (output_dir / "report.md").exists()
    assert "could not be parsed" in (output_dir / "report.md").read_text(encoding="utf-8")
    assert main(["--raw-dir", str(raw_dir), "--output-dir", str(tmp_path / "cli-output")]) == 0


def test_refuses_to_write_analysis_inside_raw_export(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)

    with pytest.raises(ValueError, match="outside raw-dir"):
        analyze(raw_dir, raw_dir / "analysis")


def test_invalid_option_is_rejected_before_output_directory_creation(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    output_dir = tmp_path / "invalid-analysis"
    _fixture(raw_dir)

    with pytest.raises(ValueError, match="exclude-edge-seconds must be a finite"):
        analyze(raw_dir, output_dir, exclude_edge_seconds=-1.0)

    assert not output_dir.exists()


def test_invalid_dpc_fragment_is_ignored_while_valid_aggregate_fragments_are_kept(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    output_dir = tmp_path / "analysis"
    _fixture(raw_dir)
    _write_gzip_jsonl(raw_dir / "dpc_isr.jsonl.gz", [
        {
            "start_rel_ns": -88_503_386_715_700,
            "stop_rel_ns": 4_443_300,
            "duration_ns": -53_900,
            "processor": 0,
            "kind": "DeferredProcedureCall",
            "module": "amdkmdag.sys",
            "fragment_count": 2,
            "fragments": [
                {"start_rel_ns": -88_503_386_715_700, "stop_rel_ns": 4_343_200, "duration_ns": None},
                {"start_rel_ns": 8_001 * NS_MS, "stop_rel_ns": 8_003 * NS_MS, "duration_ns": None},
            ],
        }
    ])

    _, status = analyze(raw_dir, output_dir)

    report = (output_dir / "report.md").read_text(encoding="utf-8")
    timeline = _read_csv(output_dir / "timeline.csv")
    assert any("Ignored 1 DPC/ISR interval fragment" in warning for warning in status.warnings)
    assert "Exported ETW event timestamps span `0.000000–13.601000 s`" in report
    assert "DPC/ISR intervals: 1;" in report
    assert int(timeline[1600]["dpc_isr_count"]) == 1


def test_semantically_invalid_dpc_marks_input_incomplete_without_changing_cli_outputs(
    tmp_path: Path,
) -> None:
    raw_dir = tmp_path / "raw"
    output_dir = tmp_path / "analysis"
    _fixture(raw_dir)
    _write_gzip_jsonl(raw_dir / "dpc_isr.jsonl.gz", [
        {
            "start_rel_ns": 700 * NS_MS,
            "stop_rel_ns": 704 * NS_MS,
            "duration_ns": 4 * NS_MS,
            "processor": 0,
            "kind": "DPC",
            "module": "dxgkrnl.sys",
        },
        {
            "start_rel_ns": 4_000 * NS_MS,
            "stop_rel_ns": 3_990 * NS_MS,
            "duration_ns": 10 * NS_MS,
            "processor": 0,
            "kind": "DPC",
            "module": "amdkmdag.sys",
        },
    ])
    before = _raw_hashes(raw_dir)

    result = shared_analyze_raw_export(raw_dir)
    candidates, status = analyze(raw_dir, output_dir)

    assert "dpc_isr.jsonl.gz" in result.quality.incomplete_files
    assert "dpc_isr.jsonl.gz" in status.incomplete_files
    assert any("Ignored 1 DPC/ISR interval fragment" in warning for warning in status.warnings)
    assert {candidate.category for candidate in candidates} >= {"A", "F", "G"}
    analyzer_by_category = {candidate.category: candidate for candidate in result.candidates}
    assert analyzer_by_category["A"].confidence == "high"
    assert analyzer_by_category["F"].confidence == "low"
    assert analyzer_by_category["G"].confidence == "high"
    expected_sha256 = {
        "cause_summary.csv": "8f9a29c659441bc332949587798674c603bd5d4484cb567613ecb3f0d675a65c",
        "event_windows.csv": "0721cd4787fdeef8e8dd10705e3dce8bd412ea3cccade7b5fbdaba1713f93e85",
        "events.csv": "f4330f9bacc096d935ee45191b817956ed82d2959f421a1267835856cdbd8d4a",
        "report.md": "bf2feb184838b5ea0a94498bd8dbefa14ac7a92c7ee211f2aaae106c6b53f816",
        "timeline.csv": "ac455b257e14a051db359275f767ba557f5fdbfad5b535062a299bf9b4c57902",
    }
    assert {
        filename: hashlib.sha256((output_dir / filename).read_bytes()).hexdigest()
        for filename in expected_sha256
    } == expected_sha256
    assert _raw_hashes(raw_dir) == before


def test_product_withholds_negative_dpc_evidence_but_keeps_observed_g_with_limitation(
    tmp_path: Path,
) -> None:
    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    _write_gzip_jsonl(raw_dir / "dpc_isr.jsonl.gz", [
        {
            "start_rel_ns": 700 * NS_MS,
            "stop_rel_ns": 704 * NS_MS,
            "duration_ns": 4 * NS_MS,
            "processor": 0,
            "kind": "DPC",
            "module": "dxgkrnl.sys",
        },
        {
            "start_rel_ns": 4_000 * NS_MS,
            "stop_rel_ns": 3_990 * NS_MS,
            "duration_ns": 10 * NS_MS,
            "processor": 0,
            "kind": "DPC",
            "module": "amdkmdag.sys",
        },
    ])
    metadata_path = raw_dir / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["counters"] = {
        "contextSwitchParseFailures": 0,
        "readyThreadParseFailures": 0,
    }
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    before = _raw_hashes(raw_dir)

    store = FilesystemArtifactStore(tmp_path / "store")
    run = Run(
        "run:semantic-dpc-quality",
        state="collected",
        started_at=datetime(2026, 10, 9, tzinfo=timezone.utc),
    )
    store.register_run(run)
    source = Artifact(
        artifact_id="artifact:semantic-dpc-source",
        run_id=run.run_id,
        role="raw_capture",
        source="wpr",
        uri="artifacts/" + hashlib.sha256(b"artifact:semantic-dpc-source").hexdigest() + ".bin",
        content_type="application/x-etl",
        producer="WprMemoryCollector",
        schema_version="1",
    )
    source = store.put(source, BytesIO(b"immutable-etl-source"))

    outcome = EtlAnalysisService(store).analyze_export(
        run.run_id,
        source,
        raw_dir,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    )

    assert outcome.status == "analyzed"
    quality = {item.filename: item.status for item in outcome.input_quality}
    assert quality["dpc_isr.jsonl.gz"] == "incomplete"
    assert "input_quality_incomplete" in outcome.limitation_codes
    by_analyzer_category = {item.analyzer_category: item for item in outcome.candidates}
    for category in ("A", "F"):
        candidate = by_analyzer_category[category]
        assert candidate.category == "unknown"
        assert candidate.product_confidence == "unknown"
        assert any(item.reason_code == "negative_evidence_incomplete" for item in candidate.withheld)
    assert by_analyzer_category["A"].analyzer_confidence == "high"
    assert by_analyzer_category["F"].analyzer_confidence == "low"
    positive_g = by_analyzer_category["G"]
    assert positive_g.category == "G"
    assert "dpc_isr" in positive_g.evidence_codes
    assert positive_g.withheld == ()
    assert positive_g.analyzer_confidence == "high"
    assert positive_g.product_confidence == "medium"
    assert by_analyzer_category["unknown"].product_confidence == "unknown"
    surviving_mixed = by_analyzer_category["mixed:C+D"]
    assert surviving_mixed.category == "mixed:C+D"
    assert surviving_mixed.analyzer_confidence == "medium"
    assert surviving_mixed.product_confidence == "medium"
    assert _raw_hashes(raw_dir) == before


def test_cpu_bin_context_ends_at_last_bin_meeting_coverage_threshold(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    output_dir = tmp_path / "analysis"
    _fixture(raw_dir)
    bin_path = raw_dir / "system_cpu_bins.jsonl.gz"
    with gzip.open(bin_path, "rt", encoding="utf-8") as stream:
        bins = [json.loads(line) for line in stream]
    bins[-1]["cpu_coverage_ns"] = 40_000_000
    _write_gzip_jsonl(bin_path, bins)

    candidates, status = analyze(
        raw_dir, output_dir, exclude_edge_seconds=2.0, require_cpu_bin_context=True
    )

    report = (output_dir / "report.md").read_text(encoding="utf-8")
    rows = _read_csv(output_dir / "events.csv")
    assert not status.warnings
    assert candidates
    assert "Bins meeting the `80%` CPU coverage threshold have an extent of `0.000000–9.995000 s`" in report
    assert "candidate scope: `2.000000–9.995000 s` (`7.995 s`). Candidate-rate exposure is `7.745 s`" in report
    assert all(int(row["stop_rel_ns"]) + 250 * NS_MS <= 9_995 * NS_MS for row in rows)


def test_trace_start_short_history_and_legacy_feature_seed_helper_signature() -> None:
    timeline = []
    for index in range(40):
        start = index * BIN_NS
        timeline.append({
            "timestamp_rel_ns": start,
            "_stop": start + BIN_NS,
            "coverage_percent": 100.0,
            "game_cpu_usage_percent": 8.33 if index < 20 else 0.0,
            "cpu_idle_percent": 12.0,
            "_thread_ns": {},
        })

    ready = [
        {"timestamp_rel_ns": 1 * NS_MS, "thread_id": 77, "_latency_ns": 5 * NS_MS},
        {"timestamp_rel_ns": 20 * NS_MS, "thread_id": 77, "_latency_ns": 6 * NS_MS},
    ]
    seeds = _feature_seeds(timeline, [], ready, [], [], [], BIN_NS)

    assert not any(seed.kind == "game_cpu_drop" for seed in seeds)
    ready_seed = next(seed for seed in seeds if seed.kind == "ready_latency")
    assert (ready_seed.thread_id, ready_seed.start_ns, ready_seed.stop_ns) == (
        77, 1 * NS_MS, 26 * NS_MS,
    )
    assert "2 ready wait(s)" in ready_seed.detail


def test_pre_trace_io_rows_are_excluded_from_duration_evidence(tmp_path: Path) -> None:
    """IO rows with initialize_rel_ns == 0 predate tracing.

    Measuring from trace origin fabricates minute-long durations for
    kilobyte reads (observed: 62.8 s for a 64 KiB read). They must be
    skipped with a visible warning instead of anchoring candidates.
    """

    raw_dir = tmp_path / "raw"
    _fixture(raw_dir)
    poison = {
        "initialize_rel_ns": 0,
        "complete_rel_ns": 62837037000,
        "io_time_ns": 62837037000,
        "service_time_ns": 551000,
        "process_id": 42,
        "process_name": TARGET,
        "thread_id": 99,
        "io_type": "Read",
        "path": "D:\\Games\\Wuthering Waves Game\\Client\\Binaries\\Win64\\pakchunk70-UHD-WindowsNoEditor.pak",
        "file_name": "pakchunk70-UHD-WindowsNoEditor.pak",
        "size_bytes": 65536,
        "disk_number": 0,
    }
    disk_path = raw_dir / "disk_io.jsonl.gz"
    with gzip.open(disk_path, "rt", encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    rows.append(poison)
    _write_gzip_jsonl(disk_path, rows)

    result = shared_analyze_raw_export(raw_dir)

    assert any("unknown initiation" in warning for warning in result.quality.warnings)
    assert all(
        (candidate.stop_rel_ns - candidate.start_rel_ns) < 62_000_000_000
        for candidate in result.candidates
    )
