from __future__ import annotations

import json
import sys
from pathlib import Path

from tools.benchmark_pipeline import main, run_benchmark, write_synthetic_csv


def test_synthetic_benchmark_fixture_is_deterministic_and_strict(tmp_path: Path) -> None:
    csv_path = tmp_path / "capture.csv"
    write_synthetic_csv(csv_path, 64)
    first = run_benchmark(tmp_path / "first.csv", 64)
    second = run_benchmark(tmp_path / "second.csv", 64)

    assert first["rows_requested"] == 64
    assert first["rows_read"] == 64
    assert first["samples"] == 64
    assert first["skipped_rows"] == 0
    assert first["analysis_frame_count"] == 64
    assert first["bottleneck"] == "GPU"
    assert first["peak_tracemalloc_bytes"] > 0
    assert "not RSS" in first["measurement_scope"]["peak_memory"]
    assert first["average_fps"] == second["average_fps"]
    assert json.dumps(first, ensure_ascii=False, allow_nan=False)


def test_synthetic_benchmark_rejects_invalid_row_count(tmp_path: Path) -> None:
    try:
        write_synthetic_csv(tmp_path / "capture.csv", 0)
    except ValueError:
        pass
    else:
        raise AssertionError("0行のbenchmarkは拒否される必要があります")


def test_cli_output_does_not_echo_result_path(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    output = tmp_path / "private-benchmark.json"
    monkeypatch.setattr(
        sys,
        "argv",
        ["benchmark_pipeline", "--rows", "8", "--output", str(output)],
    )

    assert main() == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == "benchmark JSON written"
    assert str(output) not in captured.out
    assert json.loads(output.read_text(encoding="utf-8"))["rows_read"] == 8
