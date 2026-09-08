"""Measure the current PresentMon-compatible CSV and analysis path.

This is a developer benchmark, not a runtime dependency or a pytest test. It
creates deterministic synthetic CSV rows, then measures CSV ingestion and the
legacy-compatible deterministic ``AnalysisPipeline`` separately. The output
contains no source path so it can be attached to issue reports safely.
``peak_tracemalloc_bytes`` covers the combined read and analysis interval; it
is Python allocation tracing, not process RSS or native allocation tracking.

Examples::

    python tools/benchmark_pipeline.py
    python tools/benchmark_pipeline.py --rows 1000000 --output benchmark.json
    python tools/benchmark_pipeline.py --rows 100000 --csv ./.bench/capture.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any


def _ensure_project_import() -> None:
    """Allow direct execution before an editable install exists."""

    try:
        import perflens  # noqa: F401
    except ModuleNotFoundError:
        project_root = Path(__file__).resolve().parents[1]
        source_root = project_root / "src"
        sys.path.insert(0, str(source_root))


def write_synthetic_csv(path: Path, rows: int) -> None:
    """Write deterministic, valid PresentMon-like rows for one benchmark."""

    if isinstance(rows, bool) or not isinstance(rows, int) or not 1 <= rows <= 2_000_000:
        raise ValueError("rowsは1..2000000の整数である必要があります")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(
            (
                "MsBetweenPresents",
                "TimeInSeconds",
                "CPUBusy [%]",
                "GPUBusy [%]",
                "GPU Wait [ms]",
            )
        )
        elapsed = 0.0
        for index in range(rows):
            frame_time = 50.0 if index and index % 10_000 == 0 else 16.666667
            writer.writerow(
                (
                    f"{frame_time:.6f}",
                    f"{elapsed:.6f}",
                    "45.0",
                    "90.0",
                    "1.0",
                )
            )
            elapsed += frame_time / 1000.0


def run_benchmark(csv_path: Path, rows: int) -> dict[str, Any]:
    """Generate and measure one benchmark case, returning strict JSON data."""

    _ensure_project_import()
    from perflens import AnalysisPipeline, CsvReader

    total_started = time.perf_counter()
    write_started = time.perf_counter()
    write_synthetic_csv(csv_path, rows)
    write_seconds = time.perf_counter() - write_started

    tracemalloc.start()
    try:
        read_started = time.perf_counter()
        capture = CsvReader().read(csv_path)
        read_seconds = time.perf_counter() - read_started

        analysis_started = time.perf_counter()
        result = AnalysisPipeline().run(capture)
        analysis_seconds = time.perf_counter() - analysis_started
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    return {
        "benchmark_version": 1,
        "rows_requested": rows,
        "rows_read": capture.quality.total_row_count,
        "samples": len(capture.samples),
        "skipped_rows": capture.skipped_row_count,
        "invalid_telemetry_counts": dict(capture.invalid_telemetry_counts),
        "write_seconds": write_seconds,
        "csv_read_seconds": read_seconds,
        "analysis_seconds": analysis_seconds,
        "total_seconds": time.perf_counter() - total_started,
        "peak_tracemalloc_bytes": peak_bytes,
        "measurement_scope": {
            "write": "synthetic CSV generation; excluded from peak_tracemalloc_bytes",
            "csv_read": "CsvReader.read including file I/O",
            "analysis": "AnalysisPipeline.run after CSV read",
            "peak_memory": "combined CsvReader plus AnalysisPipeline Python allocations; not RSS",
        },
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "analysis_frame_count": result.summary.frame_count,
        "average_fps": result.summary.average_fps,
        "bottleneck": result.summary.bottleneck,
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--rows",
        type=int,
        default=100_000,
        help="合成するPresentMon互換CSVのデータ行数（最大2000000）",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        help="CSVを保持するパス。省略時は一時ディレクトリを使います",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="結果JSONの保存先。省略時は標準出力へ出力します",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    try:
        if args.csv is not None:
            result = run_benchmark(args.csv.expanduser(), args.rows)
        else:
            with tempfile.TemporaryDirectory(prefix="perflens-benchmark-") as directory:
                result = run_benchmark(Path(directory) / "capture.csv", args.rows)
        encoded = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    except (OSError, TypeError, ValueError, csv.Error) as exc:
        print(f"benchmark failed: {exc}", file=sys.stderr)
        return 1

    if args.output is None:
        print(encoded)
    else:
        output = args.output.expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(f"{encoded}\n", encoding="utf-8", newline="\n")
        print("benchmark JSON written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
