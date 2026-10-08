from __future__ import annotations

from pathlib import Path

from tools.wpr_etl.benchmark_analysis_scale import (
    build_synthetic_raw_export,
    main,
    run_benchmark,
)


def test_synthetic_scale_benchmark_compact_mode_matches_legacy_outputs() -> None:
    compact = run_benchmark(
        "compact", synthetic_ready_rows=30_000, synthetic_dpc_rows=30_000,
        synthetic_dpc_hitch_every=1,
    )
    legacy = run_benchmark(
        "legacy", synthetic_ready_rows=30_000, synthetic_dpc_rows=30_000,
        synthetic_dpc_hitch_every=1,
    )

    assert compact["candidate_count"] == legacy["candidate_count"]
    assert compact["candidate_count"] > 1
    assert compact["output_sha256"] == legacy["output_sha256"]
    assert compact["profile"]["_build_timeline"]["calls"] == 1
    assert compact["profile"]["_correlate"]["calls"] == 1
    assert compact["synthetic_dpc_rows"] == 30_000
    assert compact["synthetic_dpc_hitch_every"] == 1
    assert "never starts WPR/ETW" in compact["measurement_scope"]["safety"]


def test_benchmark_result_cannot_be_written_inside_read_only_raw_export(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    build_synthetic_raw_export(raw, 1)
    raw_before = {
        item.name: item.read_bytes()
        for item in raw.iterdir()
        if item.is_file()
    }

    assert main([
        "--raw-dir", str(raw),
        "--mode", "compact",
        "--json-output", str(raw / "benchmark.json"),
    ]) == 2

    assert not (raw / "benchmark.json").exists()
    assert {
        item.name: item.read_bytes()
        for item in raw.iterdir()
        if item.is_file()
    } == raw_before


def test_benchmark_refuses_temp_root_inside_read_only_raw_export(
    tmp_path: Path,
    monkeypatch,
) -> None:
    raw = tmp_path / "raw"
    build_synthetic_raw_export(raw, 1)
    raw_before = {item.name for item in raw.iterdir()}
    monkeypatch.setattr("tools.wpr_etl.benchmark_analysis_scale.tempfile.tempdir", str(raw))

    assert main(["--raw-dir", str(raw), "--mode", "compact"]) == 2

    assert {item.name for item in raw.iterdir()} == raw_before
