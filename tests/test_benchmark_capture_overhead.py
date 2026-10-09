from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from tools.benchmark_capture_overhead import _parse_frame_csv, analyze_runs, load_run, summarize_run


def _run(
    condition: str,
    busy_percent: float,
    *,
    pair_id: str = "scene-a",
    replicate: int = 1,
    busy_processors: int = 1,
):
    samples = []
    for index, elapsed in enumerate((10.0, 20.0, 30.0)):
        processors = []
        for cpu in range(12):
            busy = busy_percent if cpu < busy_processors else 0.0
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
            "counter_interval_seconds": 10.0,
            "process_snapshot_elapsed_seconds": elapsed + 0.05,
            "time_utc": f"2026-10-08T00:00:0{index}Z",
            "processors": processors,
            "memory": {
                "available_bytes": 4_000_000_000 - index * 1000,
                "committed_bytes": 8_000_000_000 + index * 1000,
                "commit_limit_bytes": 20_000_000_000,
                "pool_nonpaged_bytes": 100_000_000 + index,
                "pool_paged_bytes": 200_000_000 + index,
            },
            "system_counters": {
                "processor_queue_length": 0.0,
                "context_switches_per_second": 100.0 + index,
            },
            "processes": [{
                "pid": 1234,
                "creation_filetime_utc": 133_000_000_000_000_000,
                "name": "game",
                "cpu_100ns": (index + 1) * 100_000_000,
                "working_set_bytes": 500_000_000 + index,
                "private_bytes": 400_000_000 + index,
                "sample_status": "available",
            }, {
                "pid": 4321,
                "creation_filetime_utc": 133_000_000_000_000_001,
                "name": "sampler",
                "cpu_100ns": index * 100_000,
                "working_set_bytes": 50_000_000 + index,
                "private_bytes": 40_000_000 + index,
                "sample_status": "available",
            }],
        })
    return {
        "schema_version": 1,
        "kind": "perflens.capture_overhead_samples",
        "condition": condition,
        "pair_id": pair_id,
        "replicate": replicate,
        "run_order": 1,
        "requested_duration_seconds": 30,
        "sample_interval_milliseconds": 10000,
        "target_sample_interval_seconds": 10.0,
        "sampler_pid": 4321,
        "requested_process_ids": [1234, 4321],
        "process_baseline": {
            "elapsed_seconds": 0.05,
            "time_utc": "2026-10-08T00:00:00.050Z",
            "processes": [{
                "pid": 1234,
                "creation_filetime_utc": 133_000_000_000_000_000,
                "name": "game",
                "cpu_100ns": 0,
                "working_set_bytes": 500_000_000,
                "private_bytes": 400_000_000,
                "sample_status": "available",
            }, {
                "pid": 4321,
                "creation_filetime_utc": 133_000_000_000_000_001,
                "name": "sampler",
                "cpu_100ns": 0,
                "working_set_bytes": 50_000_000,
                "private_bytes": 40_000_000,
                "sample_status": "available",
            }],
        },
        "topology": {"physical_core_count": 6, "logical_processor_count": 12},
        "event_loss": {
            "status": "provided_session_counters",
            "sources": [{
                "name": "wpr",
                "before": {"events_lost": 2, "log_buffers_lost": 0, "realtime_buffers_lost": 0},
                "after": {"events_lost": 3, "log_buffers_lost": 0, "realtime_buffers_lost": 0},
            }],
        },
        "samples": samples,
    }


def test_summary_detects_one_hot_logical_cpu_and_reports_core_equivalent() -> None:
    result = summarize_run(_run("presentmon_wpr", 100.0))

    assert result["system"]["mean_core_equivalent_busy"] == 1.0
    assert result["system"]["mean_busy_percent"] == pytest.approx(100 / 12)
    assert result["measured_counter_coverage_seconds"] == 30.0
    assert result["process_snapshot_span_seconds"] == 30.0
    assert result["process_observations"]["sampler_available_samples"] == 4
    game_process = next(process for process in result["processes"] if process["name"] == "game")
    assert game_process["observed_wall_seconds"] == 30.0
    assert game_process["cpu_seconds"] == 30.0
    assert game_process["core_equivalent"] == 1.0
    assert result["per_logical_processor"]["0,0"]["samples_at_or_above_99_percent"] == 3
    assert result["per_logical_processor"]["0,0"]["longest_consecutive_samples_at_or_above_99_percent"] == 3
    assert result["per_logical_processor"]["0,1"]["samples_at_or_above_99_percent"] == 0
    assert result["event_loss"] == {
        "status": "provided_session_counters",
        "scope": "session_level",
        "sources": [{
                "name": "wpr",
                "scope": "session_level",
                "counters": {
                    "events_lost": {"before": 2, "after": 3, "delta": 1},
                    "log_buffers_lost": {"before": 0, "after": 0, "delta": 0},
                    "realtime_buffers_lost": {"before": 0, "after": 0, "delta": 0},
            },
        }],
    }
    assert "provider/event" in result["event_loss_attribution"]


def test_cpu_means_weight_actual_counter_intervals() -> None:
    document = _run("presentmon_wpr", 0.0)
    for sample, elapsed in zip(document["samples"], (1.0, 3.0, 4.0), strict=True):
        sample["elapsed_seconds"] = elapsed
        sample["process_snapshot_elapsed_seconds"] = elapsed + 0.05
    document["samples"][0]["counter_interval_seconds"] = 1.0
    document["samples"][1]["counter_interval_seconds"] = 2.0
    document["samples"][2]["counter_interval_seconds"] = 1.0
    document["samples"][1]["processors"][0]["processor_time_percent"] = 100.0

    result = summarize_run(document)

    assert result["measured_counter_coverage_seconds"] == 4.0
    assert result["measurement_window_shortfall_seconds"] == 26.0
    assert result["system"]["mean_core_equivalent_busy"] == pytest.approx(0.5)
    assert result["system"]["mean_busy_percent"] == pytest.approx(100 / 12 / 2)


def test_subsecond_coverage_difference_is_reported_as_tolerance() -> None:
    document = _run("measurement_off", 10.0)
    document["samples"][-1]["elapsed_seconds"] = 30.5
    document["samples"][-1]["counter_interval_seconds"] = 10.5
    document["samples"][-1]["process_snapshot_elapsed_seconds"] = 30.55

    result = summarize_run(document)

    assert result["measured_counter_coverage_seconds"] == 30.5
    assert result["measurement_window_overrun_seconds"] == pytest.approx(0.5)
    assert result["measurement_window_within_one_second_of_requested_duration"] is True


def test_subsecond_tail_sampling_plan_spreads_samples_across_full_window(tmp_path: Path) -> None:
    import json

    document = _run("measurement_off", 10.0)
    document["sample_interval_milliseconds"] = 9999
    document["target_sample_interval_seconds"] = 10.0
    for sample, elapsed in zip(document["samples"], (10.05, 20.05, 30.05), strict=True):
        sample["elapsed_seconds"] = elapsed
        sample["process_snapshot_elapsed_seconds"] = elapsed + 0.05
    document["samples"][0]["counter_interval_seconds"] = 10.05
    input_path = tmp_path / "subsecond-tail.json"
    input_path.write_text(json.dumps(document), encoding="utf-8")

    assert load_run(input_path)["target_sample_interval_seconds"] == 10.0


def test_rejects_counter_intervals_inconsistent_with_sample_timestamps(tmp_path: Path) -> None:
    import json

    document = _run("measurement_off", 10.0)
    for sample, elapsed in zip(document["samples"], (1.0, 2.0, 3.0), strict=True):
        sample["elapsed_seconds"] = elapsed
        sample["counter_interval_seconds"] = 10.0
        sample["process_snapshot_elapsed_seconds"] = elapsed + 0.05
    input_path = tmp_path / "inconsistent-counter-intervals.json"
    input_path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(ValueError, match="counter interval does not match"):
        load_run(input_path)


def test_rejects_catchup_burst_counter_samples_even_when_timestamps_match(tmp_path: Path) -> None:
    import json

    document = _run("measurement_off", 10.0)
    for sample, elapsed in zip(document["samples"], (10.0, 10.5, 30.0), strict=True):
        sample["elapsed_seconds"] = elapsed
        sample["process_snapshot_elapsed_seconds"] = elapsed + 0.05
    document["samples"][0]["counter_interval_seconds"] = 10.0
    document["samples"][1]["counter_interval_seconds"] = 0.5
    document["samples"][2]["counter_interval_seconds"] = 19.5
    input_path = tmp_path / "subsecond-counter-sample.json"
    input_path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(ValueError, match="below its valid range"):
        load_run(input_path)


def test_one_second_plan_accepts_windows_timer_jitter_and_rejects_large_early_offset(tmp_path: Path) -> None:
    import copy
    import json

    document = _run("measurement_off", 10.0)
    document["sample_interval_milliseconds"] = 1000
    document["target_sample_interval_seconds"] = 1.0
    template = document["samples"][0]
    samples = []
    for index in range(30):
        elapsed = index + 1 - 0.009434
        sample = copy.deepcopy(template)
        sample["elapsed_seconds"] = elapsed
        sample["counter_interval_seconds"] = elapsed if index == 0 else 1.0
        sample["process_snapshot_elapsed_seconds"] = elapsed + 0.05
        sample["time_utc"] = f"2026-10-08T00:00:{index + 1:02d}Z"
        samples.append(sample)
    document["samples"] = samples

    input_path = tmp_path / "one-second-windows-jitter.json"
    input_path.write_text(json.dumps(document), encoding="utf-8")
    loaded = load_run(input_path)

    assert len(loaded["samples"]) == 30
    assert summarize_run(loaded)["measured_counter_coverage_seconds"] == pytest.approx(29.990566)

    too_early = copy.deepcopy(document)
    too_early["samples"][0]["elapsed_seconds"] = 0.94
    too_early["samples"][0]["counter_interval_seconds"] = 0.94
    too_early["samples"][1]["counter_interval_seconds"] = (
        too_early["samples"][1]["elapsed_seconds"] - too_early["samples"][0]["elapsed_seconds"]
    )
    early_path = tmp_path / "one-second-too-early.json"
    early_path.write_text(json.dumps(too_early), encoding="utf-8")

    with pytest.raises(ValueError, match="precedes its planned measurement offset"):
        load_run(early_path)


def test_complete_pairs_surface_one_core_equivalent_signal_without_calling_it_a_verdict() -> None:
    documents = [
        _run("measurement_off", 10.0),
        _run("presentmon_only", 50.0),
        _run("presentmon_wpr", 100.0),
    ]

    result = analyze_runs(documents)

    assert result["acceptance_readiness"]["observed_complete_three_condition_pairs"] == 1
    assert result["acceptance_readiness"]["complete_three_condition_pairs"] == 0
    assert result["acceptance_readiness"]["median_paired_presentmon_minus_off_core_equivalent"] is None
    assert result["acceptance_readiness"]["median_paired_presentmon_wpr_minus_presentmon_core_equivalent"] is None
    assert result["paired_system_core_equivalent_deltas"][0]["presentmon_minus_off_core_equivalent"] == pytest.approx(0.4)
    assert result["paired_system_core_equivalent_deltas"][0]["presentmon_wpr_minus_presentmon_core_equivalent"] == pytest.approx(0.5)
    assert result["paired_system_core_equivalent_deltas"][0]["acceptance_eligible"] is False
    assert result["acceptance_readiness"]["pass_fail_decision"] == "not_made_by_this_aggregator"
    assert result["acceptance_readiness"]["real_game_measurement_verified"] is False


def test_pairing_keeps_replicates_independent() -> None:
    documents = []
    for replicate in (1, 2):
        documents.extend(
            _run(condition, load, pair_id="same-scene", replicate=replicate)
            for condition, load in (("measurement_off", 10.0), ("presentmon_only", 20.0), ("presentmon_wpr", 30.0))
        )

    result = analyze_runs(documents)

    assert result["acceptance_readiness"]["observed_complete_three_condition_pairs"] == 2
    assert result["acceptance_readiness"]["complete_three_condition_pairs"] == 0
    assert {item["replicate"] for item in result["paired_system_core_equivalent_deltas"]} == {1, 2}
    assert result["acceptance_readiness"]["all_paired_measurement_windows_within_one_second_of_requested_duration"] is False


def test_incomplete_or_mismatched_windows_are_not_ready() -> None:
    documents = [
        _run("measurement_off", 10.0),
        _run("presentmon_only", 20.0),
        _run("presentmon_wpr", 30.0),
    ]
    documents[-1]["requested_duration_seconds"] = 40

    result = analyze_runs(documents)

    assert result["paired_system_core_equivalent_deltas"][0]["requested_measurement_duration_consistent"] is False
    assert result["paired_system_core_equivalent_deltas"][0]["all_measurement_windows_within_one_second_of_requested_duration"] is False
    assert result["acceptance_readiness"]["all_paired_requested_durations_consistent"] is False
    assert result["acceptance_readiness"]["all_paired_measurement_windows_within_one_second_of_requested_duration"] is False


def test_one_large_pair_cpu_delta_is_not_hidden_by_the_median() -> None:
    documents = []
    for replicate, wpr_load, wpr_cores in ((1, 90.0, 2), (2, 30.0, 1), (3, 30.0, 1)):
        for condition, load, cores in (
            ("measurement_off", 10.0, 1),
            ("presentmon_only", 20.0, 1),
            ("presentmon_wpr", wpr_load, wpr_cores),
        ):
            documents.append(_run(
                condition, load, pair_id="outlier-scene", replicate=replicate, busy_processors=cores
            ))

    readiness = analyze_runs(documents)["acceptance_readiness"]
    assert readiness["median_paired_presentmon_wpr_minus_presentmon_core_equivalent"] is None
    assert readiness["max_paired_presentmon_wpr_minus_presentmon_core_equivalent"] is None
    assert readiness["any_paired_presentmon_wpr_added_core_equivalent_at_or_above_one"] is None
    observed = analyze_runs(documents)["paired_system_core_equivalent_deltas"]
    assert max(item["presentmon_wpr_minus_presentmon_core_equivalent"] for item in observed) == pytest.approx(1.6)


def test_rejects_nonmonotonic_sample_times_and_aggregate_total_counter(tmp_path: Path) -> None:
    invalid_time = _run("measurement_off", 10.0)
    invalid_time["samples"][1]["elapsed_seconds"] = 0.0
    input_path = tmp_path / "invalid-time.json"
    import json

    input_path.write_text(json.dumps(invalid_time), encoding="utf-8")
    with pytest.raises(ValueError, match="strictly increase"):
        load_run(input_path)

    aggregate = _run("measurement_off", 10.0)
    aggregate["samples"][0]["processors"].append({
        **aggregate["samples"][0]["processors"][0],
        "instance": "_Total",
    })
    input_path.write_text(json.dumps(aggregate), encoding="utf-8")
    with pytest.raises(ValueError, match="exclude _Total"):
        load_run(input_path)

    missing_sampler = _run("measurement_off", 10.0)
    missing_sampler["samples"][0]["processes"] = missing_sampler["samples"][0]["processes"][:1]
    input_path.write_text(json.dumps(missing_sampler), encoding="utf-8")
    with pytest.raises(ValueError, match="requested PID set"):
        load_run(input_path)


def test_frame_csv_reuses_product_analysis_and_preserves_semantics(tmp_path: Path) -> None:
    from tools.benchmark_capture_overhead import analyze_runs

    csv_path = tmp_path / "frames.csv"
    csv_path.write_text(
        "MsBetweenPresents,TimeInSeconds,ProcessID\n"
        "10,0,7\n"
        "20,0.01,7\n"
        "30,0.03,7\n"
        "100,0.06,7\n",
        encoding="utf-8",
    )
    run = _run("presentmon_only", 10.0)
    result = analyze_runs([run], {("scene-a", 1, "presentmon_only"): csv_path})
    frame_metrics = result["runs"][0]["frame_metrics"]

    assert frame_metrics["row_count"] == 4
    assert frame_metrics["one_percent_low_fps"] == pytest.approx(10.0)
    assert frame_metrics["p99_frame_time_ms"] == pytest.approx(97.9)
    assert frame_metrics["p99_9_frame_time_ms"] == pytest.approx(99.79)
    assert frame_metrics["percentile_method"] == "linear_interpolation_(n-1)*q"
    assert frame_metrics["frame_time_source_unit"] == "milliseconds"
    assert frame_metrics["frame_time_semantics"] == "present_interval"
    assert frame_metrics["sampling_window_alignment"] == "unknown"
    assert frame_metrics["comparison_eligible"] is False
    assert frame_metrics["frame_capture_elapsed_seconds"] == {"min": 0.0, "max": 0.06}
    assert str(csv_path) not in str(result)


def test_empty_frame_csv_is_reported_invalid_without_aborting_summary(tmp_path: Path) -> None:
    csv_path = tmp_path / "empty.csv"
    csv_path.write_text("MsBetweenPresents,CPUStartQPC,ProcessID\n", encoding="utf-8")

    result = analyze_runs(
        [_run("presentmon_only", 10.0)],
        {("scene-a", 1, "presentmon_only"): csv_path},
    )

    assert result["runs"][0]["frame_metrics"]["status"] == "invalid"
    assert result["runs"][0]["frame_metrics"]["reason_codes"] == ["frame_csv_analysis_failed"]
    assert result["runs"][0]["frame_metrics"]["comparison_eligible"] is False


def test_frame_metrics_include_cpu_gpu_busy_and_paired_wpr_delta(tmp_path: Path) -> None:
    frame_csvs = {}
    documents = []
    for condition, offset in (("presentmon_only", 0), ("presentmon_wpr", 2)):
        csv_path = tmp_path / f"{condition}.csv"
        rows = [10 + offset, 20 + offset, 30 + offset, 100 + offset]
        csv_path.write_text(
            "MsBetweenPresents,TimeInSeconds,ProcessID,MsCPUBusy,MsGPUBusy,MsGPUWait\n" +
            "".join(f"{frame},{index / 100},{7},{frame / 2},{frame / 3},1\n"
                    for index, frame in enumerate(rows)),
            encoding="utf-8",
        )
        documents.append(_run(condition, 10.0))
        frame_csvs[("scene-a", 1, condition)] = csv_path

    result = analyze_runs(documents, frame_csvs)
    pm_frame = next(run for run in result["runs"] if run["condition"] == "presentmon_only")["frame_metrics"]
    paired = result["paired_frame_metric_deltas"][0]

    assert pm_frame["cpu_busy_average_ms"] == pytest.approx(20.0)
    assert pm_frame["gpu_busy_average_ms"] == pytest.approx(40 / 3)
    assert pm_frame["gpu_wait_average_ms"] == pytest.approx(1.0)
    assert pm_frame["cpu_busy_source_columns"] == ["MsCPUBusy"]
    assert pm_frame["gpu_busy_source_columns"] == ["MsGPUBusy"]
    assert paired["frame_sources_match"] is True
    assert paired["sampling_window_alignment_verified"] is False
    assert paired["deltas"]["p99_frame_time_ms_wpr_minus_presentmon"] is None
    assert paired["deltas"]["p99_9_frame_time_ms_wpr_minus_presentmon"] is None
    assert paired["deltas"]["cpu_busy_average_ms_wpr_minus_presentmon"] is None
    assert paired["deltas"]["gpu_busy_average_ms_wpr_minus_presentmon"] is None
    assert paired["comparability_status"] == "capture_or_artifact_quality_not_valid"


def test_frame_pair_does_not_publish_deltas_when_semantics_differ(tmp_path: Path) -> None:
    presentmon_path = tmp_path / "pm.csv"
    wpr_path = tmp_path / "wpr.csv"
    presentmon_path.write_text(
        "MsBetweenPresents,TimeInSeconds\n16,0\n17,0.016\n", encoding="utf-8"
    )
    wpr_path.write_text(
        "MsBetweenAppStart,TimeInSeconds\n16,0\n17,0.016\n", encoding="utf-8"
    )
    result = analyze_runs(
        [_run("presentmon_only", 10.0), _run("presentmon_wpr", 10.0)],
        {
            ("scene-a", 1, "presentmon_only"): presentmon_path,
            ("scene-a", 1, "presentmon_wpr"): wpr_path,
        },
    )

    paired = result["paired_frame_metric_deltas"][0]
    assert paired["frame_sources_match"] is False
    assert paired["deltas"]["p99_frame_time_ms_wpr_minus_presentmon"] is None


def test_frame_pair_requires_matching_source_for_each_telemetry_delta(tmp_path: Path) -> None:
    presentmon_path = tmp_path / "pm.csv"
    wpr_path = tmp_path / "wpr.csv"
    presentmon_path.write_text(
        "MsBetweenPresents,TimeInSeconds,MsCPUBusy,MsGPUBusy\n16,0,4,8\n17,0.016,5,9\n", encoding="utf-8"
    )
    wpr_path.write_text(
        "MsBetweenPresents,TimeInSeconds,CPUBusy,GPUBusy\n16,0,6,10\n17,0.016,7,11\n", encoding="utf-8"
    )
    result = analyze_runs(
        [_run("presentmon_only", 10.0), _run("presentmon_wpr", 10.0)],
        {
            ("scene-a", 1, "presentmon_only"): presentmon_path,
            ("scene-a", 1, "presentmon_wpr"): wpr_path,
        },
    )

    paired = result["paired_frame_metric_deltas"][0]
    assert paired["frame_sources_match"] is True
    assert paired["metric_sources_match"]["cpu_busy_average_ms"] is False
    assert paired["deltas"]["cpu_busy_average_ms_wpr_minus_presentmon"] is None
    assert paired["metric_sources_match"]["gpu_busy_average_ms"] is False
    assert paired["deltas"]["gpu_busy_average_ms_wpr_minus_presentmon"] is None
    assert paired["metric_sources_match"]["p99_frame_time_ms"] is False
    assert paired["deltas"]["p99_frame_time_ms_wpr_minus_presentmon"] is None


def test_frame_csv_requires_a_valid_pair_and_replicate() -> None:
    assert _parse_frame_csv("scene-a:2:presentmon_only=frames.csv")[0] == ("scene-a", 2, "presentmon_only")
    for value in (
        "scene-a=frames.csv", "scene-a:2=frames.csv", "bad/id:2:presentmon_only=frames.csv",
        "scene-a:0:presentmon_only=frames.csv", "scene-a:21:presentmon_only=frames.csv",
        "scene-a:2:unknown=frames.csv",
    ):
        with pytest.raises(argparse.ArgumentTypeError):
            _parse_frame_csv(value)


def test_one_csv_cannot_be_reused_for_multiple_condition_runs(tmp_path: Path) -> None:
    csv_path = tmp_path / "frames.csv"
    csv_path.write_text("MsBetweenPresents\n16\n", encoding="utf-8")
    documents = [
        _run("measurement_off", 10.0),
        _run("presentmon_only", 10.0),
    ]
    with pytest.raises(ValueError, match="cannot be assigned to multiple runs"):
        analyze_runs(documents, {
            ("scene-a", 1, "measurement_off"): csv_path,
            ("scene-a", 1, "presentmon_only"): csv_path,
        })


def test_analyzer_rejects_reused_run_id_across_capture_documents() -> None:
    measurement_off = _run("measurement_off", 10.0)
    presentmon = _run("presentmon_only", 10.0)
    measurement_off["run_id"] = "reused-run"
    presentmon["run_id"] = "reused-run"

    with pytest.raises(ValueError, match="Run ID cannot be reused"):
        analyze_runs([measurement_off, presentmon])


def test_analyzer_caps_input_run_count_before_processing_documents() -> None:
    from tools.benchmark_capture_overhead import MAX_INPUT_RUNS

    with pytest.raises(ValueError, match="at most .* input runs"):
        analyze_runs([{}] * (MAX_INPUT_RUNS + 1))


def test_analyzer_rejects_reused_capture_id_when_off_capture_is_relabelled() -> None:
    import copy

    first = _run("measurement_off", 10.0, pair_id="scene-a", replicate=1)
    first["capture_id"] = "a" * 32
    second = copy.deepcopy(first)
    second["pair_id"] = "scene-b"
    second["replicate"] = 2

    with pytest.raises(ValueError, match="capture ID cannot be reused"):
        analyze_runs([first, second])


def test_legacy_schema_two_without_capture_id_loads_but_is_not_acceptance_ready(tmp_path: Path) -> None:
    import json

    document = _run("measurement_off", 10.0)
    document.update({"schema_version": 2, "capture_status": "complete", "sample_count": 3})
    input_path = tmp_path / "legacy-schema-two.json"
    input_path.write_text(json.dumps(document), encoding="utf-8")

    loaded = load_run(input_path)
    result = analyze_runs([loaded])

    assert result["runs"][0]["quality"]["capture_identity"]["status"] == "partial"
    assert result["acceptance_readiness"]["complete_three_condition_pairs"] == 0


def test_incomplete_event_loss_values_are_labeled_partial_or_unavailable() -> None:
    document = _run("measurement_off", 10.0)
    document["event_loss"] = {
        "status": "provided_session_counters",
        "sources": [{"name": "wpr", "before": {"events_lost": 1}, "after": {"events_lost": 2}}],
    }
    result = summarize_run(document)
    assert result["event_loss"]["status"] == "partial"

    document["event_loss"] = {"status": "provided_session_counters", "sources": []}
    assert summarize_run(document)["event_loss"]["status"] == "unavailable"
