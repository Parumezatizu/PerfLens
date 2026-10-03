from __future__ import annotations

import csv
import gzip
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.wpr_etl.analyze import EVENT_COLUMNS, _feature_seeds, analyze, main  # noqa: E402


NS_MS = 1_000_000
BIN_NS = 5 * NS_MS
TARGET = "Client-Win64-Shipping.exe"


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


def test_trace_start_with_short_history_does_not_create_cpu_drop_seed() -> None:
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

    seeds = _feature_seeds(timeline, [], [], [], [], [], BIN_NS)

    assert not any(seed.kind == "game_cpu_drop" for seed in seeds)
