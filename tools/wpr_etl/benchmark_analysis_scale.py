"""Profile the saved WPR ETL analyzer without starting WPR or ETW.

The synthetic mode creates a repeatable ready-thread burst. Run each analyzer
mode in a separate process when comparing peak RSS. The output omits input and
temporary paths and includes hashes for all five compatibility outputs.

Examples::

    python tools/wpr_etl/benchmark_analysis_scale.py --synthetic-ready-rows 30000 --mode compact
    python tools/wpr_etl/benchmark_analysis_scale.py --synthetic-ready-rows 30000 --mode legacy
    python tools/wpr_etl/benchmark_analysis_scale.py --synthetic-ready-rows 30000 --synthetic-dpc-rows 30000 --synthetic-dpc-hitch-every 1 --mode compact
    python tools/wpr_etl/benchmark_analysis_scale.py --raw-dir path/to/raw_export --mode compact
"""

from __future__ import annotations

import argparse
import cProfile
import csv
import gzip
import hashlib
import io
import json
import os
import platform
import pstats
import sys
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any


_OUTPUT_FILES = (
    "timeline.csv",
    "events.csv",
    "event_windows.csv",
    "cause_summary.csv",
    "report.md",
)
_GZIP_INPUTS = (
    "system_cpu_bins.jsonl.gz",
    "cpu_scheduling.jsonl.gz",
    "cpu_samples.jsonl.gz",
    "ready_threads.jsonl.gz",
    "disk_io.jsonl.gz",
    "hard_faults.jsonl.gz",
    "dpc_isr.jsonl.gz",
    "memory_utilization.jsonl.gz",
    "threads.jsonl.gz",
)
_PROFILE_FUNCTIONS = (
    "_read_jsonl",
    "_build_timeline",
    "_feature_seeds_from_observations",
    "_correlate",
    "_write_csv",
    "_write_windows",
    "_write_report",
)
_NS_PER_MS = 1_000_000
_NS_PER_SECOND = 1_000_000_000
_TARGET = "Synthetic-Game.exe"


def _ensure_project_import() -> None:
    project_root = Path(__file__).resolve().parents[2]
    for import_root in (project_root, project_root / "src"):
        if import_root.is_dir() and str(import_root) not in sys.path:
            sys.path.insert(0, str(import_root))


def _write_gzip_jsonl(path: Path, rows: Any) -> None:
    with path.open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as compressed:
            for row in rows:
                compressed.write(json.dumps(row, sort_keys=True, separators=(",", ":")).encode("utf-8"))
                compressed.write(b"\n")


def build_synthetic_raw_export(
    path: Path,
    ready_rows: int,
    *,
    dpc_rows: int = 0,
    dpc_hitch_every: int = 50,
) -> None:
    """Write a deterministic export with configurable ready and DPC row counts."""
    if isinstance(ready_rows, bool) or not isinstance(ready_rows, int) or not 1 <= ready_rows <= 1_000_000:
        raise ValueError("ready_rows must be an integer in the range 1..1000000")
    if isinstance(dpc_rows, bool) or not isinstance(dpc_rows, int) or not 0 <= dpc_rows <= 1_000_000:
        raise ValueError("dpc_rows must be an integer in the range 0..1000000")
    if isinstance(dpc_hitch_every, bool) or not isinstance(dpc_hitch_every, int) or dpc_hitch_every < 1:
        raise ValueError("dpc_hitch_every must be a positive integer")
    path.mkdir(parents=True)
    metadata = {
        "schema_version": 1,
        "source_file_name": "synthetic.etl",
        "source_file_size_bytes": 1,
        "source_unchanged_during_extraction": True,
        "target_executable": _TARGET,
        "target_process_ids": [42],
        "logical_processor_count": 12,
        "timeline_bin_width_ns": 5 * _NS_PER_MS,
    }
    (path / "metadata.json").write_text(json.dumps(metadata, sort_keys=True) + "\n", encoding="utf-8")
    (path / "processes.jsonl").write_text(
        json.dumps({"process_id": 42, "process_name": _TARGET}, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    def bins():
        width = 5 * _NS_PER_MS
        for index in range(2_000):
            start = index * width
            yield {
                "start_rel_ns": start,
                "stop_rel_ns": start + width,
                "bin_width_ns": width,
                "logical_processor_count": 12,
                "cpu_coverage_ns": width * 12,
                "cpu_running_ns": width * 9,
                "cpu_idle_ns": width * 3,
                "game_running_ns": width,
            }

    _write_gzip_jsonl(path / "system_cpu_bins.jsonl.gz", bins())
    burst_start = 8_000 * _NS_PER_MS
    _write_gzip_jsonl(path / "cpu_scheduling.jsonl.gz", ({
        "start_rel_ns": burst_start + 6 * _NS_PER_MS,
        "stop_rel_ns": burst_start + 10 * _NS_PER_MS,
        "processor": 3,
        "process_id": 42,
        "process_name": _TARGET,
        "thread_id": 777,
        "thread_name": "SyntheticReadyBurst",
    },))
    ready_row = {
        "timestamp_rel_ns": burst_start,
        "process_id": 42,
        "process_name": _TARGET,
        "thread_id": 777,
        "thread_name": "SyntheticReadyBurst",
    }
    _write_gzip_jsonl(path / "ready_threads.jsonl.gz", (ready_row for _ in range(ready_rows)))
    if dpc_rows:
        def dpc_observations():
            for index in range(dpc_rows):
                start = 100 * _NS_PER_MS + (index % 90) * (100 * _NS_PER_MS)
                duration = 2_500_000 if index % dpc_hitch_every == 0 else 250_000
                yield {
                    "start_rel_ns": start,
                    "stop_rel_ns": start + duration,
                    "duration_ns": duration,
                    "kind": "DPC",
                    "module": f"synthetic-driver-{index % 4}.sys",
                }

        _write_gzip_jsonl(path / "dpc_isr.jsonl.gz", dpc_observations())
    for filename in _GZIP_INPUTS:
        file = path / filename
        if not file.exists():
            _write_gzip_jsonl(file, ())


def _peak_rss_bytes() -> int | None:
    try:
        import resource
    except ImportError:
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return int(peak)
    return int(peak * 1024)


def _output_hashes(output_directory: Path) -> dict[str, str]:
    hashes = {}
    for name in _OUTPUT_FILES:
        digest = hashlib.sha256()
        with (output_directory / name).open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
        hashes[name] = digest.hexdigest()
    return hashes


def _candidate_count(output_directory: Path) -> int:
    with (output_directory / "events.csv").open(encoding="utf-8", newline="") as stream:
        return max(0, sum(1 for _ in csv.reader(stream)) - 1)


def _profile_summary(profile: cProfile.Profile) -> dict[str, dict[str, float | int]]:
    stats = pstats.Stats(profile)
    summaries: dict[str, dict[str, float | int]] = {}
    for function_name in _PROFILE_FUNCTIONS:
        calls = 0
        self_seconds = 0.0
        cumulative_seconds = 0.0
        for key, values in stats.stats.items():
            if key[2] == function_name:
                calls += values[1]
                self_seconds += values[2]
                cumulative_seconds += values[3]
        if calls:
            summaries[function_name] = {
                "calls": calls,
                "self_seconds": round(self_seconds, 6),
                "cumulative_seconds": round(cumulative_seconds, 6),
            }
    return summaries


def run_benchmark(
    mode: str,
    *,
    raw_directory: Path | None = None,
    synthetic_ready_rows: int | None = None,
    synthetic_dpc_rows: int = 0,
    synthetic_dpc_hitch_every: int = 50,
) -> dict[str, Any]:
    if mode not in {"compact", "legacy"}:
        raise ValueError("mode must be 'compact' or 'legacy'")
    if (raw_directory is None) == (synthetic_ready_rows is None):
        raise ValueError("provide exactly one of raw_directory or synthetic_ready_rows")
    if raw_directory is not None and synthetic_dpc_rows:
        raise ValueError("synthetic_dpc_rows can only be used with a generated synthetic export")
    raw = None
    temporary_parent = None
    if raw_directory is not None:
        raw = raw_directory.expanduser().resolve()
        if not raw.is_dir():
            raise ValueError("raw_directory must point to an existing directory")
        temporary_parent = Path(tempfile.gettempdir()).resolve()
        if temporary_parent == raw or raw in temporary_parent.parents:
            raise ValueError("temporary directory must be outside the read-only raw export")
    _ensure_project_import()
    from perflens.etl_analysis_core import analyze
    from tools.wpr_etl.analyze import main as cli_main

    with tempfile.TemporaryDirectory(prefix="perflens-etl-scale-", dir=temporary_parent) as temporary:
        root = Path(temporary)
        if synthetic_ready_rows is not None:
            raw = root / "raw"
            build_synthetic_raw_export(
                raw,
                synthetic_ready_rows,
                dpc_rows=synthetic_dpc_rows,
                dpc_hitch_every=synthetic_dpc_hitch_every,
            )
        output = root / "analysis"

        profiler = cProfile.Profile()
        wall_start = time.perf_counter()
        cpu_start = time.process_time()
        profiler.enable()
        if mode == "compact":
            with redirect_stdout(io.StringIO()):
                exit_code = cli_main(["--raw-dir", str(raw), "--output-dir", str(output)])
            if exit_code != 0:
                raise RuntimeError(f"compact CLI exited with code {exit_code}")
            warning_count = None
        else:
            _, status = analyze(raw, output)
            warning_count = len(status.warnings)
        candidate_count = _candidate_count(output)
        profiler.disable()
        wall_seconds = time.perf_counter() - wall_start
        process_cpu_seconds = time.process_time() - cpu_start
        peak_rss_bytes = _peak_rss_bytes()
        hashes = _output_hashes(output)
        return {
            "benchmark_version": 1,
            "mode": mode,
            "input_kind": "synthetic" if synthetic_ready_rows is not None else "saved_raw_export",
            "synthetic_ready_rows": synthetic_ready_rows,
            "synthetic_dpc_rows": synthetic_dpc_rows if synthetic_ready_rows is not None else None,
            "synthetic_dpc_hitch_every": (
                synthetic_dpc_hitch_every if synthetic_ready_rows is not None else None
            ),
            "candidate_count": candidate_count,
            "warning_count": warning_count,
            "wall_seconds": round(wall_seconds, 6),
            "process_cpu_seconds": round(process_cpu_seconds, 6),
            "peak_rss_bytes": peak_rss_bytes,
            "profile": _profile_summary(profiler),
            "output_sha256": hashes,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "logical_cpu_count": os.cpu_count(),
            "measurement_scope": {
                "timed_interval": "analysis, five output writes, and one streamed events.csv row count; synthetic generation excluded",
                "peak_rss": "whole-process high-water mark; synthetic generation is streaming and uses little retained memory",
                "output_hashing": "streamed after the peak-RSS snapshot",
                "limits": "apply external CPU, address-space, and wall-clock limits when profiling saved exports",
                "safety": "uses a temporary synthetic export or reads a saved Raw export; never starts WPR/ETW or changes the source",
            },
        }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--raw-dir", type=Path, help="existing TraceProcessing Raw export (read only)")
    inputs.add_argument("--synthetic-ready-rows", type=int, help="generate a synthetic export with 1..1000000 ready rows")
    parser.add_argument("--mode", choices=("compact", "legacy"), required=True)
    parser.add_argument("--synthetic-dpc-rows", type=int, default=0, help="add 0..1000000 synthetic DPC rows; requires --synthetic-ready-rows")
    parser.add_argument("--synthetic-dpc-hitch-every", type=int, default=50, help="make every Nth synthetic DPC row >=2 ms so the compact seed path is stressed")
    parser.add_argument("--json-output", type=Path, help="new JSON file; existing files are never overwritten")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        if args.raw_dir is not None and args.json_output is not None:
            raw = args.raw_dir.expanduser().resolve()
            target = args.json_output.expanduser().resolve()
            if target == raw or raw in target.parents:
                raise ValueError("json_output must be outside the read-only raw export")
        result = run_benchmark(
            args.mode,
            raw_directory=args.raw_dir,
            synthetic_ready_rows=args.synthetic_ready_rows,
            synthetic_dpc_rows=args.synthetic_dpc_rows,
            synthetic_dpc_hitch_every=args.synthetic_dpc_hitch_every,
        )
        payload = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.json_output is None:
            print(payload, end="")
        else:
            args.json_output.parent.mkdir(parents=True, exist_ok=True)
            with args.json_output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(payload)
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"benchmark_analysis_scale.py: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
