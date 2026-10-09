from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tools.capture_quality import validate_run_evidence


RUN_ID = "legacy:quality-session"
FREQUENCY = 1_000_000_000
WINDOW_START = 20_000_000_000
WINDOW_STOP = WINDOW_START + 30 * FREQUENCY
UTC_START = 1_800_000_000_000_000_000


def _anchor(ticks: int, label: str) -> dict[str, object]:
    return {
        "source_ticks": ticks,
        "reference_ns": UTC_START + ticks - WINDOW_START,
        "uncertainty_ns": 100,
        "label": label,
    }


def _make_case(
    tmp_path: Path,
    *,
    run_id: str = RUN_ID,
    artifact_store_root: Path | None = None,
    include_wpr: bool = True,
    wpr_overrides: dict[str, object] | None = None,
    include_wpr_quality: bool = True,
    csv_text: str | None = None,
    sampler_overrides: dict[str, object] | None = None,
    session_status_overrides: dict[str, object] | None = None,
    session_diagnostics_overrides: dict[str, object] | None = None,
) -> tuple[dict[str, object], Path, Path, Path]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    store = artifact_store_root or (tmp_path / "artifact-store")
    run_hash = hashlib.sha256(run_id.encode("utf-8")).hexdigest()
    run_directory = store / "runs" / run_hash
    artifacts_directory = run_directory / "artifacts"
    artifacts_directory.mkdir(parents=True)
    csv_bytes = (csv_text or (
        "MsBetweenPresents,CPUStartQPC,ProcessID\n"
        f"99,{WINDOW_START - FREQUENCY},42\n"
        f"10,{WINDOW_START + 10 * FREQUENCY},42\n"
        f"20,{WINDOW_START + 20 * FREQUENCY},42\n"
        f"88,{WINDOW_STOP + FREQUENCY},42\n"
    )).encode("utf-8")
    etl_bytes = b"small synthetic ETL payload"
    profile = tmp_path / "StutterLight.wprp"
    profile.write_bytes(b"synthetic reviewed profile bytes")
    profile_sha = hashlib.sha256(profile.read_bytes()).hexdigest()
    etl_sha = hashlib.sha256(etl_bytes).hexdigest()

    wpr_quality: dict[str, object] = {
        "status": "stopped",
        "started": True,
        "stopped": True,
        "start_confirmed": True,
        "instance_name": "PerfLens-0123456789abcdef",
        "profile": profile.name,
        "profile_sha256": profile_sha,
        "etl_path": "wpr.etl",
        "etl_size_bytes": len(etl_bytes),
        "etl_sha256": etl_sha,
        "events_lost": 0,
        "events_lost_status": "measured_by_xperf_tracestats",
        "lost_buffers": 0,
        "lost_buffers_status": "measured_by_xperf_tracestats",
        "qpc_frequency": FREQUENCY,
        "clock_anchors": [
            _anchor(WINDOW_START - 5 * FREQUENCY, "wpr_started"),
            _anchor(WINDOW_STOP + 5 * FREQUENCY, "wpr_stop_requested"),
            _anchor(WINDOW_STOP + 5 * FREQUENCY + 1000, "wpr_stop_completed"),
        ],
    }
    wpr_quality.update(wpr_overrides or {})

    pm_clock_anchors = [
        _anchor(WINDOW_START - 2 * FREQUENCY, "presentmon_start"),
        _anchor(WINDOW_STOP + 2 * FREQUENCY, "presentmon_stop"),
    ]
    session_status = {
        "session_id": run_id.removeprefix("legacy:"),
        "state": "completed",
        "diagnostics": dict(wpr_quality),
        "artifact": {
            "returncode": 0,
            "forced_termination": False,
            "qpc_frequency": FREQUENCY,
            "clock_anchors": pm_clock_anchors,
        },
    }
    if session_diagnostics_overrides:
        diagnostics = dict(session_status["diagnostics"])
        diagnostics.update(session_diagnostics_overrides)
        session_status["diagnostics"] = diagnostics
    session_status.update(session_status_overrides or {})

    artifacts: list[dict[str, object]] = []

    def put(artifact_id: str, role: str, source: str, content_type: str, data: bytes) -> None:
        uri = f"artifacts/{hashlib.sha256(artifact_id.encode('utf-8')).hexdigest()}.bin"
        (artifacts_directory / Path(uri).name).write_bytes(data)
        artifacts.append({
            "artifact_id": artifact_id,
            "run_id": run_id,
            "role": role,
            "source": source,
            "content_type": content_type,
            "uri": uri,
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })

    put("artifact:presentmon", "raw_capture", "presentmon", "text/csv", csv_bytes)
    if include_wpr:
        put("artifact:wpr-etl", "raw_capture", "wpr", "application/x-etl", etl_bytes)
        if include_wpr_quality:
            put("artifact:wpr-quality", "status", "wpr", "application/json", json.dumps(wpr_quality).encode())
    put("artifact:session-status", "status", "legacy-session", "application/json", json.dumps(session_status).encode())
    manifest = {
        "schema_version": "2",
        "run": {"run_id": run_id, "state": "collected", "artifact_ids": [item["artifact_id"] for item in artifacts]},
        "artifacts": artifacts,
    }
    (run_directory / "run.manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    frame_csv = tmp_path / "capture.csv"
    frame_csv.write_bytes(csv_bytes)

    document: dict[str, object] = {
        "condition": "presentmon_wpr",
        "capture_id": hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:32],
        "run_id": run_id,
        "capture_status": "complete",
        "sample_count": 3,
        "requested_duration_seconds": 30,
        "sample_interval_milliseconds": 10000,
        "samples": [
            {"qpc_ticks": WINDOW_START + 10 * FREQUENCY, "elapsed_seconds": 10.0, "counter_interval_seconds": 10.0},
            {"qpc_ticks": WINDOW_START + 20 * FREQUENCY, "elapsed_seconds": 20.0, "counter_interval_seconds": 10.0},
            {"qpc_ticks": WINDOW_STOP, "elapsed_seconds": 30.0, "counter_interval_seconds": 10.0},
        ],
        "clock": {
            "source": "windows_qpc",
            "qpc_frequency": FREQUENCY,
            "measurement_window_start_ticks": WINDOW_START,
            "measurement_window_stop_ticks": WINDOW_STOP,
            "anchors": [
                _anchor(WINDOW_START - FREQUENCY, "pdh_start"),
                _anchor(WINDOW_STOP + FREQUENCY, "pdh_stop"),
            ],
        },
    }
    document.update(sampler_overrides or {})
    if not include_wpr:
        document["condition"] = "presentmon_only"
    return document, store, profile, frame_csv


def _validate(case: tuple[dict[str, object], Path, Path, Path], **kwargs):
    document, store, profile, frame_csv = case
    return validate_run_evidence(
        document,
        frame_csv=frame_csv,
        artifact_root=store,
        wpr_profile=profile,
        **kwargs,
    )


def _benchmark_run(condition: str, busy_percent: float) -> dict[str, object]:
    samples = []
    for index, elapsed in enumerate((10.0, 20.0, 30.0)):
        processors = []
        for cpu in range(12):
            busy = busy_percent if cpu == 0 else 0.0
            processors.append({
                "instance": f"0,{cpu}",
                "processor_time_percent": busy,
                "privileged_time_percent": busy / 2,
                "dpc_time_percent": busy / 10,
                "interrupt_time_percent": busy / 20,
                "user_time_percent": busy / 2,
            })
        samples.append({
            "elapsed_seconds": elapsed,
            "qpc_ticks": WINDOW_START + int(elapsed * FREQUENCY),
            "counter_interval_seconds": 10.0,
            "process_snapshot_elapsed_seconds": elapsed + 0.05,
            "time_utc": f"2026-10-08T00:00:0{index}Z",
            "processors": processors,
            "memory": {
                "available_bytes": 4_000_000_000,
                "committed_bytes": 8_000_000_000,
                "commit_limit_bytes": 20_000_000_000,
                "pool_nonpaged_bytes": 100_000_000,
                "pool_paged_bytes": 200_000_000,
            },
            "system_counters": {"processor_queue_length": 0.0, "context_switches_per_second": 100.0},
            "processes": [
                {"pid": 1234, "creation_filetime_utc": 133_000_000_000_000_000,
                 "name": "game", "cpu_100ns": (index + 1) * 100_000_000,
                 "working_set_bytes": 500_000_000, "private_bytes": 400_000_000,
                 "sample_status": "available"},
                {"pid": 4321, "creation_filetime_utc": 133_000_000_000_000_001,
                 "name": "sampler", "cpu_100ns": index * 100_000,
                 "working_set_bytes": 50_000_000, "private_bytes": 40_000_000,
                 "sample_status": "available"},
            ],
        })
    return {
        "schema_version": 2,
        "kind": "perflens.capture_overhead_samples",
        "condition": condition,
        "capture_id": hashlib.sha256(
            f"{condition}:{busy_percent}:{WINDOW_START}".encode("utf-8")
        ).hexdigest()[:32],
        "pair_id": "validated-scene",
        "replicate": 1,
        "run_order": 1,
        "run_id": None,
        "capture_status": "complete",
        "sample_count": 3,
        "requested_duration_seconds": 30,
        "sample_interval_milliseconds": 10000,
        "target_sample_interval_seconds": 10.0,
        "clock": {
            "source": "windows_qpc",
            "qpc_frequency": FREQUENCY,
            "measurement_window_start_ticks": WINDOW_START,
            "measurement_window_stop_ticks": WINDOW_STOP,
            "anchors": [
                {"source_ticks": WINDOW_START - FREQUENCY, "reference_ns": UTC_START - FREQUENCY,
                 "uncertainty_ns": 100, "label": "pdh_start"},
                {"source_ticks": WINDOW_STOP + FREQUENCY, "reference_ns": UTC_START + 31 * FREQUENCY,
                 "uncertainty_ns": 100, "label": "pdh_stop"},
            ],
        },
        "sampler_pid": 4321,
        "requested_process_ids": [1234, 4321],
        "process_baseline": {
            "elapsed_seconds": 0.05,
            "processes": [
                {"pid": 1234, "creation_filetime_utc": 133_000_000_000_000_000,
                 "name": "game", "cpu_100ns": 0, "working_set_bytes": 500_000_000,
                 "private_bytes": 400_000_000, "sample_status": "available"},
                {"pid": 4321, "creation_filetime_utc": 133_000_000_000_000_001,
                 "name": "sampler", "cpu_100ns": 0, "working_set_bytes": 50_000_000,
                 "private_bytes": 40_000_000, "sample_status": "available"},
            ],
        },
        "topology": {"physical_core_count": 6, "logical_processor_count": 12},
        "event_loss": {"status": "not_collected_by_sampler", "sources": []},
        "samples": samples,
    }


def test_aggregator_accepts_only_verified_wpr_and_matching_presentmon_windows(tmp_path: Path) -> None:
    from tools.benchmark_capture_overhead import analyze_runs

    artifact_root = tmp_path / "artifact-store"
    b_case = _make_case(
        tmp_path / "b", run_id="legacy:pm-only", artifact_store_root=artifact_root, include_wpr=False,
    )
    c_case = _make_case(
        tmp_path / "c", run_id="legacy:pm-wpr", artifact_store_root=artifact_root,
    )
    off = _benchmark_run("measurement_off", 10.0)
    pm = _benchmark_run("presentmon_only", 20.0)
    wpr = _benchmark_run("presentmon_wpr", 30.0)
    for run, case in ((pm, b_case), (wpr, c_case)):
        metadata, _store, _profile, _csv = case
        run["run_id"] = metadata["run_id"]
        run["capture_id"] = metadata["capture_id"]
        run["clock"] = metadata["clock"]
        for target, source in zip(run["samples"], metadata["samples"], strict=True):
            target["qpc_ticks"] = source["qpc_ticks"]
    result = analyze_runs(
        [off, pm, wpr],
        {
            ("validated-scene", 1, "presentmon_only"): b_case[3],
            ("validated-scene", 1, "presentmon_wpr"): c_case[3],
        },
        artifact_root=artifact_root,
        wpr_profile=c_case[2],
    )

    assert result["acceptance_readiness"]["complete_three_condition_pairs"] == 1
    assert result["paired_system_core_equivalent_deltas"][0]["acceptance_eligible"] is True
    assert result["paired_frame_metric_deltas"][0]["acceptance_eligible"] is True
    assert result["paired_frame_metric_deltas"][0]["deltas"]["p99_frame_time_ms_wpr_minus_presentmon"] == 0.0
    assert next(run for run in result["runs"] if run["condition"] == "presentmon_wpr")["frame_metrics"]["row_count"] == 2

    off.pop("capture_id")
    pm.pop("capture_id")
    incomplete = analyze_runs(
        [off, pm, wpr],
        {
            ("validated-scene", 1, "presentmon_only"): b_case[3],
            ("validated-scene", 1, "presentmon_wpr"): c_case[3],
        },
        artifact_root=artifact_root,
        wpr_profile=c_case[2],
    )
    assert incomplete["acceptance_readiness"]["complete_three_condition_pairs"] == 0
    assert incomplete["paired_system_core_equivalent_deltas"][0]["acceptance_eligible"] is False
    frame_delta = incomplete["paired_frame_metric_deltas"][0]
    assert frame_delta["acceptance_eligible"] is False
    assert frame_delta["deltas"]["p99_frame_time_ms_wpr_minus_presentmon"] is None
    assert next(
        run for run in incomplete["runs"] if run["condition"] == "presentmon_only"
    )["frame_metrics"]["comparison_eligible"] is False


def test_interrupted_wpr_capture_cannot_contribute_frame_comparison(tmp_path: Path) -> None:
    from tools.benchmark_capture_overhead import analyze_runs

    artifact_root = tmp_path / "artifact-store"
    b_case = _make_case(
        tmp_path / "b", run_id="legacy:pm-only", artifact_store_root=artifact_root, include_wpr=False,
    )
    c_case = _make_case(tmp_path / "c", run_id="legacy:pm-wpr", artifact_store_root=artifact_root)
    off = _benchmark_run("measurement_off", 10.0)
    pm = _benchmark_run("presentmon_only", 20.0)
    wpr = _benchmark_run("presentmon_wpr", 30.0)
    for run, case in ((pm, b_case), (wpr, c_case)):
        metadata, _store, _profile, _csv = case
        run["run_id"] = metadata["run_id"]
        run["capture_id"] = metadata["capture_id"]
        run["clock"] = metadata["clock"]
        for target, source in zip(run["samples"], metadata["samples"], strict=True):
            target["qpc_ticks"] = source["qpc_ticks"]
    wpr["capture_status"] = "interrupted"

    result = analyze_runs(
        [off, pm, wpr],
        {
            ("validated-scene", 1, "presentmon_only"): b_case[3],
            ("validated-scene", 1, "presentmon_wpr"): c_case[3],
        },
        artifact_root=artifact_root,
        wpr_profile=c_case[2],
    )

    wpr_summary = next(run for run in result["runs"] if run["condition"] == "presentmon_wpr")
    assert wpr_summary["quality"]["frame_window_alignment"]["status"] == "valid"
    assert wpr_summary["quality"]["capture_completeness"]["status"] == "invalid"
    assert wpr_summary["frame_metrics"]["comparison_eligible"] is False
    delta = result["paired_frame_metric_deltas"][0]
    assert delta["sampling_window_alignment_verified"] is False
    assert delta["acceptance_eligible"] is False
    assert delta["comparability_status"] == "capture_or_artifact_quality_not_valid"
    assert delta["deltas"]["p99_frame_time_ms_wpr_minus_presentmon"] is None


def test_skipped_frame_row_blocks_pair_delta_even_when_window_is_valid(tmp_path: Path) -> None:
    from tools.benchmark_capture_overhead import analyze_runs

    artifact_root = tmp_path / "artifact-store"
    partial_csv = (
        "MsBetweenPresents,CPUStartQPC,ProcessID\n"
        f"99,{WINDOW_START - FREQUENCY},42\n"
        f"10,{WINDOW_START + 10 * FREQUENCY},42\n"
        f"0,{WINDOW_START + 15 * FREQUENCY},42\n"
        f"20,{WINDOW_START + 20 * FREQUENCY},42\n"
        f"88,{WINDOW_STOP + FREQUENCY},42\n"
    )
    b_case = _make_case(
        tmp_path / "b", run_id="legacy:pm-only", artifact_store_root=artifact_root,
        include_wpr=False, csv_text=partial_csv,
    )
    c_case = _make_case(
        tmp_path / "c", run_id="legacy:pm-wpr", artifact_store_root=artifact_root,
        csv_text=partial_csv,
    )
    off = _benchmark_run("measurement_off", 10.0)
    pm = _benchmark_run("presentmon_only", 20.0)
    wpr = _benchmark_run("presentmon_wpr", 30.0)
    for run, case in ((pm, b_case), (wpr, c_case)):
        metadata, _store, _profile, _csv = case
        run["run_id"] = metadata["run_id"]
        run["capture_id"] = metadata["capture_id"]
        run["clock"] = metadata["clock"]
        for target, source in zip(run["samples"], metadata["samples"], strict=True):
            target["qpc_ticks"] = source["qpc_ticks"]
    result = analyze_runs(
        [off, pm, wpr],
        {
            ("validated-scene", 1, "presentmon_only"): b_case[3],
            ("validated-scene", 1, "presentmon_wpr"): c_case[3],
        },
        artifact_root=artifact_root,
        wpr_profile=c_case[2],
    )

    pm_summary = next(run for run in result["runs"] if run["condition"] == "presentmon_only")
    wpr_summary = next(run for run in result["runs"] if run["condition"] == "presentmon_wpr")
    assert pm_summary["quality"]["status"] == "valid"
    assert wpr_summary["quality"]["status"] == "valid"
    assert pm_summary["frame_metrics"]["skipped_row_count"] == 1
    assert pm_summary["frame_metrics"]["status"] == "partial"
    assert pm_summary["frame_metrics"]["sampling_window_alignment"] == "valid"
    assert pm_summary["frame_metrics"]["comparison_eligible"] is False
    assert "frame_csv_rows_skipped" in pm_summary["frame_metrics"]["comparison_eligibility_reason_codes"]
    delta = result["paired_frame_metric_deltas"][0]
    assert delta["acceptance_eligible"] is False
    assert delta["comparability_status"] == "frame_csv_rows_incomplete"
    assert delta["deltas"]["p99_frame_time_ms_wpr_minus_presentmon"] is None


def test_frame_analysis_uses_exact_csv_bytes_that_passed_hash_check(tmp_path: Path, monkeypatch) -> None:
    from tools import capture_quality
    from tools.benchmark_capture_overhead import analyze_runs

    artifact_root = tmp_path / "artifact-store"
    b_case = _make_case(
        tmp_path / "b", run_id="legacy:pm-only", artifact_store_root=artifact_root, include_wpr=False,
    )
    c_case = _make_case(tmp_path / "c", run_id="legacy:pm-wpr", artifact_store_root=artifact_root)
    off = _benchmark_run("measurement_off", 10.0)
    pm = _benchmark_run("presentmon_only", 20.0)
    wpr = _benchmark_run("presentmon_wpr", 30.0)
    for run, case in ((pm, b_case), (wpr, c_case)):
        metadata, _store, _profile, _csv = case
        run["run_id"] = metadata["run_id"]
        run["capture_id"] = metadata["capture_id"]
        run["clock"] = metadata["clock"]
        for target, source in zip(run["samples"], metadata["samples"], strict=True):
            target["qpc_ticks"] = source["qpc_ticks"]

    original_scan = capture_quality._scan_csv_qpc
    changed = False

    def replace_after_snapshot(raw: bytes, qpc_range=None):
        nonlocal changed
        assert isinstance(raw, bytes)
        if not changed:
            changed = True
            original_bytes = b_case[3].read_bytes()
            b_case[3].write_bytes(original_bytes.replace(b"10,", b"90,").replace(b"20,", b"200,"))
        return original_scan(raw, qpc_range)

    monkeypatch.setattr(capture_quality, "_scan_csv_qpc", replace_after_snapshot)
    result = analyze_runs(
        [off, pm, wpr],
        {
            ("validated-scene", 1, "presentmon_only"): b_case[3],
            ("validated-scene", 1, "presentmon_wpr"): c_case[3],
        },
        artifact_root=artifact_root,
        wpr_profile=c_case[2],
    )

    pm_summary = next(run for run in result["runs"] if run["condition"] == "presentmon_only")
    assert changed is True
    assert pm_summary["quality"]["csv_artifact"]["status"] == "valid"
    assert pm_summary["frame_metrics"]["p99_frame_time_ms"] == pytest.approx(19.9)
    assert result["paired_frame_metric_deltas"][0]["deltas"][
        "p99_frame_time_ms_wpr_minus_presentmon"
    ] == pytest.approx(0.0)


def test_duplicate_wpr_instance_or_etl_cannot_count_as_multiple_runs(tmp_path: Path) -> None:
    from tools.benchmark_capture_overhead import analyze_runs

    artifact_root = tmp_path / "artifact-store"
    cases = [
        _make_case(
            tmp_path / f"{name}", run_id=run_id, artifact_store_root=artifact_root,
            include_wpr=include_wpr,
        )
        for name, run_id, include_wpr in (
            ("b1", "legacy:pm-only-1", False), ("c1", "legacy:pm-wpr-1", True),
            ("b2", "legacy:pm-only-2", False), ("c2", "legacy:pm-wpr-2", True),
        )
    ]
    runs = []
    csvs = {}
    for pair_id, replicate, pair_cases, busy_values in (
        ("scene-a", 1, (cases[0], cases[1]), (20.0, 30.0)),
        ("scene-b", 2, (cases[2], cases[3]), (21.0, 31.0)),
    ):
        off = _benchmark_run("measurement_off", 10.0 + replicate)
        off["pair_id"] = pair_id
        off["replicate"] = replicate
        runs.append(off)
        for condition, case, busy in zip(("presentmon_only", "presentmon_wpr"), pair_cases, busy_values, strict=True):
            run = _benchmark_run(condition, busy)
            run["pair_id"] = pair_id
            run["replicate"] = replicate
            metadata, _store, _profile, frame_csv = case
            run["run_id"] = metadata["run_id"]
            run["capture_id"] = metadata["capture_id"]
            run["clock"] = metadata["clock"]
            for target, source in zip(run["samples"], metadata["samples"], strict=True):
                target["qpc_ticks"] = source["qpc_ticks"]
            runs.append(run)
            csvs[(pair_id, replicate, condition)] = frame_csv

    result = analyze_runs(
        runs, csvs, artifact_root=artifact_root, wpr_profile=cases[1][2]
    )

    wpr_runs = [run for run in result["runs"] if run["condition"] == "presentmon_wpr"]
    assert len(wpr_runs) == 2
    assert all(run["quality"]["status"] == "invalid" for run in wpr_runs)
    for run in wpr_runs:
        assert "wpr_instance_reused_across_runs" in run["quality"]["reason_codes"]
        assert "wpr_etl_content_reused_across_runs" in run["quality"]["reason_codes"]
        assert run["frame_metrics"]["comparison_eligible"] is False
    assert result["acceptance_readiness"]["complete_three_condition_pairs"] == 0
    assert all(item["acceptance_eligible"] is False for item in result["paired_system_core_equivalent_deltas"])
    assert all(item["acceptance_eligible"] is False for item in result["paired_frame_metric_deltas"])


def test_valid_wpr_run_artifacts_and_windows_are_verified_and_qpc_crop_is_returned(tmp_path: Path) -> None:
    result = _validate(_make_case(tmp_path))

    assert result["status"] == "valid"
    assert result["run_manifest"]["status"] == "valid"
    assert result["csv_artifact"]["status"] == "valid"
    assert result["wpr"]["status"] == "valid"
    assert result["wpr_window_alignment"]["status"] == "valid"
    assert result["frame_window_alignment"]["status"] == "valid"
    assert result["frame_window_alignment"]["rows_in_pdh_window"] == 2
    assert result["frame_window_qpc_ticks"] == {"start": WINDOW_START, "stop": WINDOW_STOP}
    json.dumps(result)


def test_capture_without_unique_identity_is_partial(tmp_path: Path) -> None:
    case = _make_case(tmp_path)
    case[0].pop("capture_id")

    result = _validate(case)

    assert result["capture_identity"]["status"] == "partial"
    assert result["capture_identity"]["reason_codes"] == ["capture_id_unavailable"]
    assert result["status"] == "partial"


def test_wpr_must_cover_the_entire_pdh_window(tmp_path: Path) -> None:
    case = _make_case(tmp_path, wpr_overrides={
        "clock_anchors": [
            _anchor(WINDOW_START + FREQUENCY, "wpr_started"),
            _anchor(WINDOW_STOP + 2 * FREQUENCY, "wpr_stop_requested"),
            _anchor(WINDOW_STOP + 2 * FREQUENCY + 1000, "wpr_stop_completed"),
        ]
    })

    result = _validate(case)

    assert result["wpr"]["status"] == "valid"
    assert result["wpr_window_alignment"]["status"] == "invalid"
    assert result["wpr_window_alignment"]["reason_codes"] == ["wpr_did_not_cover_pdh_window"]
    assert result["status"] == "invalid"


@pytest.mark.parametrize(
    ("overrides", "reason", "status"),
    [
        ({"started": False}, "wpr_start_failed", "invalid"),
        ({"stopped": False}, "wpr_stop_failed", "invalid"),
        ({"status": "stop_retry_failed", "stopped": False}, "wpr_stop_failed", "invalid"),
        ({"started": None}, "wpr_start_status_unavailable", "partial"),
        ({"stopped": None}, "wpr_stop_status_unavailable", "partial"),
        ({"status": None}, "wpr_stop_status_unavailable", "partial"),
        ({"status": []}, "wpr_stop_status_unavailable", "partial"),
        ({"events_lost_status": []}, "events_lost_measurement_unverified", "partial"),
        ({"profile_sha256": "0" * 64}, "wpr_profile_sha256_mismatch", "invalid"),
        ({"etl_sha256": "0" * 64}, "wpr_etl_artifact_mismatch", "invalid"),
        ({"events_lost": -1}, "events_lost_negative", "invalid"),
        ({"lost_buffers": -1}, "lost_buffers_negative", "invalid"),
        ({"events_lost": 1}, "events_lost_nonzero", "invalid"),
        ({"lost_buffers": 1}, "lost_buffers_nonzero", "invalid"),
    ],
)
def test_wpr_metadata_distinguishes_failure_from_missing_evidence(
    tmp_path: Path, overrides: dict[str, object], reason: str, status: str
) -> None:
    result = _validate(_make_case(tmp_path, wpr_overrides=overrides))

    assert result["wpr"]["status"] == status
    assert reason in result["wpr"]["reason_codes"]
    assert result["status"] == status


@pytest.mark.parametrize("field", ["start_error", "stop_error"])
def test_session_diagnostics_lifecycle_errors_must_match_wpr_quality(
    tmp_path: Path, field: str
) -> None:
    result = _validate(_make_case(tmp_path, session_diagnostics_overrides={field: "reported failure"}))

    assert result["wpr"]["status"] == "invalid"
    assert "wpr_session_quality_mismatch" in result["wpr"]["reason_codes"]
    assert result["status"] == "invalid"


def test_missing_presentmon_exit_or_completion_metadata_is_partial(tmp_path: Path) -> None:
    missing_returncode = _validate(_make_case(tmp_path / "returncode", session_status_overrides={
        "artifact": {"forced_termination": False},
    }))
    missing_completion = _validate(_make_case(tmp_path / "state", session_status_overrides={
        "state": None,
    }))

    assert missing_returncode["run_manifest"]["status"] == "partial"
    assert missing_returncode["run_manifest"]["reason_codes"] == ["presentmon_returncode_unavailable"]
    assert missing_completion["run_manifest"]["status"] == "partial"
    assert missing_completion["run_manifest"]["reason_codes"] == ["session_completion_status_unavailable"]


def test_missing_start_confirmation_and_unavailable_loss_are_partial(tmp_path: Path) -> None:
    case = _make_case(tmp_path, wpr_overrides={
        "start_confirmed": None,
        "lost_buffers": None,
        "lost_buffers_status": "unavailable_xperf_not_found",
    })

    result = _validate(case)

    assert result["wpr"]["status"] == "partial"
    assert result["status"] == "partial"
    assert "wpr_start_confirmation_missing" in result["wpr"]["reason_codes"]


def test_explicitly_unconfirmed_wpr_start_is_invalid(tmp_path: Path) -> None:
    result = _validate(_make_case(tmp_path, wpr_overrides={"start_confirmed": False}))

    assert result["wpr"]["status"] == "invalid"
    assert result["wpr"]["reason_codes"] == ["wpr_start_confirmation_failed"]


def test_missing_wpr_quality_artifact_keeps_condition_c_partial(tmp_path: Path) -> None:
    result = _validate(_make_case(tmp_path, include_wpr_quality=False))

    assert result["run_manifest"]["status"] == "valid"
    assert result["wpr"]["status"] == "unknown"
    assert result["status"] == "partial"


@pytest.mark.parametrize(
    ("quality_overrides", "diagnostics_overrides", "reason", "status"),
    [
        ({"instance_name": None}, {}, "wpr_instance_binding_unavailable", "partial"),
        ({"instance_name": "Other-logger"}, {}, "wpr_instance_name_invalid", "invalid"),
        ({}, {"instance_name": "PerfLens-abcdef0123456789"}, "wpr_instance_name_mismatch", "invalid"),
    ],
)
def test_wpr_instance_must_match_run_session_diagnostics(
    tmp_path: Path,
    quality_overrides: dict[str, object],
    diagnostics_overrides: dict[str, object],
    reason: str,
    status: str,
) -> None:
    result = _validate(_make_case(
        tmp_path, wpr_overrides=quality_overrides,
        session_diagnostics_overrides=diagnostics_overrides,
    ))

    assert result["wpr"]["status"] == status
    assert reason in result["wpr"]["reason_codes"]


def test_wpr_session_binding_requires_complete_matching_quality_records() -> None:
    from tools.capture_quality import EvidenceError, _validate_wpr_session_binding

    quality = {
        "status": "stopped", "started": True, "stopped": True, "start_confirmed": True,
        "instance_name": "PerfLens-0123456789abcdef", "profile": "StutterLight.wprp",
        "profile_sha256": "a" * 64, "etl_path": "wpr.etl", "etl_size_bytes": 10,
        "etl_sha256": "b" * 64, "events_lost": 0, "events_lost_status": "measured",
        "lost_buffers": 0, "lost_buffers_status": "measured", "qpc_frequency": FREQUENCY,
        "clock_anchors": [],
    }
    diagnostics = dict(quality)
    diagnostics.pop("qpc_frequency")

    with pytest.raises(EvidenceError) as caught:
        _validate_wpr_session_binding(quality, {"diagnostics": diagnostics})

    assert caught.value.code == "wpr_session_quality_binding_incomplete"
    assert caught.value.status == "partial"


def test_interrupted_run_and_stale_csv_are_not_acceptance_inputs(tmp_path: Path) -> None:
    case = _make_case(tmp_path, sampler_overrides={"capture_status": "interrupted"})
    result = _validate(case)
    assert result["capture_completeness"]["status"] == "invalid"
    assert result["status"] == "invalid"

    document, store, profile, frame_csv = _make_case(tmp_path / "stale")
    stale = frame_csv.with_name("stale.csv")
    stale.write_text("MsBetweenPresents,CPUStartQPC,ProcessID\n16,10,42\n", encoding="utf-8")
    stale_result = validate_run_evidence(
        document, frame_csv=stale, artifact_root=store, wpr_profile=profile
    )
    assert stale_result["csv_artifact"]["status"] == "invalid"
    assert "frame_csv_does_not_match_run_artifact" in stale_result["csv_artifact"]["reason_codes"]


def test_missing_clock_anchors_leave_alignment_unknown_without_fabricating_a_match(tmp_path: Path) -> None:
    case = _make_case(tmp_path, sampler_overrides={
        "clock": {"source": "windows_qpc", "qpc_frequency": FREQUENCY,
                  "measurement_window_start_ticks": WINDOW_START,
                  "measurement_window_stop_ticks": WINDOW_STOP, "anchors": []}
    })
    result = _validate(case)

    assert result["frame_window_alignment"]["status"] == "unknown"
    assert result["wpr_window_alignment"]["status"] == "unknown"
    assert result["status"] == "partial"


def test_clock_anchors_without_measured_uncertainty_are_not_trusted(tmp_path: Path) -> None:
    case = _make_case(tmp_path)
    document = case[0]
    del document["clock"]["anchors"][0]["uncertainty_ns"]

    result = _validate(case)

    assert result["frame_window_alignment"]["status"] == "unknown"
    assert result["wpr_window_alignment"]["status"] == "unknown"
    assert result["status"] == "partial"


@pytest.mark.parametrize(
    ("change", "expected_status", "reason"),
    [
        ("missing", "partial", "sampler_qpc_sample_timestamps_unavailable"),
        ("nonmonotonic", "invalid", "sampler_qpc_sample_timestamps_inconsistent"),
        ("elapsed_mismatch", "invalid", "sampler_qpc_sample_timing_mismatch"),
    ],
)
def test_qpc_sample_timestamps_gate_capture_completeness(
    tmp_path: Path, change: str, expected_status: str, reason: str
) -> None:
    case = _make_case(tmp_path)
    document = case[0]
    samples = document["samples"]
    if change == "missing":
        samples[1].pop("qpc_ticks")
    elif change == "nonmonotonic":
        samples[1]["qpc_ticks"] = samples[0]["qpc_ticks"] - 1
    else:
        samples[1]["qpc_ticks"] += FREQUENCY // 100

    result = _validate(case)

    assert result["capture_completeness"]["status"] == expected_status
    assert reason in result["capture_completeness"]["reason_codes"]
    assert result["status"] != "valid"


def test_relative_timestamp_csv_cannot_be_joined_to_utc_window(tmp_path: Path) -> None:
    relative_csv = "MsBetweenPresents,TimeInSeconds,ProcessID\n16,0,42\n17,0.016,42\n"
    document, store, profile, frame_csv = _make_case(tmp_path, csv_text=relative_csv)
    result = validate_run_evidence(document, frame_csv=frame_csv, artifact_root=store, wpr_profile=profile)

    assert result["csv_artifact"]["status"] == "valid"
    assert result["frame_window_alignment"]["status"] == "unknown"
    assert "csv_qpc_column_missing" in result["frame_window_alignment"]["reason_codes"]


def test_empty_csv_is_invalid_and_never_alignment_evidence(tmp_path: Path) -> None:
    case = _make_case(tmp_path, csv_text="MsBetweenPresents,CPUStartQPC,ProcessID\n")

    result = _validate(case)

    assert result["csv_artifact"]["status"] == "valid"
    assert result["frame_window_alignment"]["status"] == "invalid"
    assert result["frame_window_alignment"]["reason_codes"] == ["csv_has_no_rows"]
    assert result["status"] == "invalid"


def test_malformed_qpc_anchor_and_out_of_range_csv_ticks_are_not_joined(tmp_path: Path) -> None:
    malformed_anchor_case = _make_case(tmp_path / "anchor")
    malformed_doc = malformed_anchor_case[0]
    malformed_doc["clock"]["anchors"].append({"source_ticks": "bad"})
    malformed_anchor_result = _validate(malformed_anchor_case)

    huge_qpc_case = _make_case(
        tmp_path / "qpc",
        csv_text=(
            "MsBetweenPresents,CPUStartQPC,ProcessID\n"
            + f"10,{1 << 80},42\n"
        ),
    )
    huge_qpc_result = _validate(huge_qpc_case)

    assert malformed_anchor_result["frame_window_alignment"]["status"] == "unknown"
    assert malformed_anchor_result["status"] == "partial"
    assert huge_qpc_result["frame_window_alignment"]["status"] == "invalid"
    assert huge_qpc_result["frame_window_alignment"]["reason_codes"] == ["csv_qpc_value_invalid"]


def test_large_etl_hash_is_bounded_and_reported_partial(tmp_path: Path) -> None:
    result = _validate(_make_case(tmp_path), max_etl_verify_bytes=4)

    assert result["wpr"]["status"] == "partial"
    assert "evidence_file_exceeds_validation_limit" in result["wpr"]["reason_codes"]


def test_csv_artifact_identity_detects_wrong_run_id(tmp_path: Path) -> None:
    case = _make_case(tmp_path)
    document, store, profile, frame_csv = case
    document["run_id"] = "legacy:other-session"

    result = validate_run_evidence(document, frame_csv=frame_csv, artifact_root=store, wpr_profile=profile)

    assert result["run_manifest"]["status"] == "unknown"
    assert result["run_manifest"]["reason_codes"] == ["run_manifest_unavailable"]
    assert result["wpr"]["status"] == "unknown"


def test_csv_from_another_run_is_rejected_by_artifact_hash(tmp_path: Path) -> None:
    case_a = _make_case(tmp_path / "run-a", run_id="legacy:run-a")
    case_b = _make_case(
        tmp_path / "run-b", run_id="legacy:run-b", artifact_store_root=case_a[1],
        csv_text="MsBetweenPresents,CPUStartQPC,ProcessID\n16,21000000000,42\n",
    )
    document, store, profile, _frame_csv = case_a

    result = validate_run_evidence(
        document, frame_csv=case_b[3], artifact_root=store, wpr_profile=profile
    )

    assert result["csv_artifact"]["status"] == "invalid"
    assert result["csv_artifact"]["reason_codes"] == ["frame_csv_does_not_match_run_artifact"]


def test_run_manifest_directory_symlink_is_rejected_before_external_read(tmp_path: Path) -> None:
    import shutil

    document, store, profile, frame_csv = _make_case(tmp_path)
    run_directory = store / "runs" / hashlib.sha256(RUN_ID.encode("utf-8")).hexdigest()
    outside = tmp_path / "outside-run"
    shutil.copytree(run_directory, outside)
    shutil.rmtree(run_directory)
    try:
        run_directory.symlink_to(outside, target_is_directory=True)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"this environment cannot create directory symlinks: {exc}")

    result = validate_run_evidence(document, frame_csv=frame_csv, artifact_root=store, wpr_profile=profile)

    assert result["run_manifest"]["status"] == "invalid"
    assert result["run_manifest"]["reason_codes"] == ["run_manifest_directory_is_symlink"]

