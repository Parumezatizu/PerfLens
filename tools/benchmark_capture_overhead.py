"""Summarize saved, bounded Windows CPU/memory samples for WPR audit runs.

This tool analyzes input files only. It never starts or controls WPR, ETW,
PresentMon, or a workload. See docs/WPR_ETW_CPU_OVERHEAD.md for the schema and
measurement limits.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

try:
    from .capture_quality import (
        DEFAULT_MAX_ETL_VERIFY_BYTES,
        MAX_ETL_VERIFY_BYTES,
        validate_run_evidence,
    )
except ImportError:  # pragma: no cover - direct script execution
    from capture_quality import DEFAULT_MAX_ETL_VERIFY_BYTES, MAX_ETL_VERIFY_BYTES, validate_run_evidence


CONDITIONS = ("measurement_off", "presentmon_only", "presentmon_wpr")
PROCESSOR_METRICS = (
    "processor_time_percent",
    "privileged_time_percent",
    "dpc_time_percent",
    "interrupt_time_percent",
    "user_time_percent",
)
MEMORY_METRICS = (
    "available_bytes",
    "committed_bytes",
    "commit_limit_bytes",
    "pool_nonpaged_bytes",
    "pool_paged_bytes",
)
SYSTEM_METRICS = ("processor_queue_length", "context_switches_per_second")
LOSS_COUNTERS = ("events_lost", "log_buffers_lost", "realtime_buffers_lost")
LOSS_SOURCE_NAMES = {"wpr", "presentmon", "independent_file_trace", "other"}
MIN_COUNTER_INTERVAL_SECONDS = 0.9
SAMPLE_PLAN_EARLY_TOLERANCE_SECONDS = 0.05
MAX_SAMPLER_JSON_BYTES = 64 * 1024 * 1024
MAX_TOTAL_SAMPLER_JSON_BYTES = 256 * 1024 * 1024
MAX_INPUT_RUNS = 60
MAX_FRAME_CSV_BYTES = 64 * 1024 * 1024
CAPTURE_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


def _number(value: Any, *, minimum: float | None = None, maximum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError("sample contains a non-finite or non-numeric value")
    number = float(value)
    if minimum is not None and number < minimum:
        raise ValueError("sample contains a value below its valid range")
    if maximum is not None and number > maximum:
        raise ValueError("sample contains a value above its valid range")
    return number


def _nearest_rank(values: Iterable[float], quantile: float) -> float | None:
    ordered = sorted(values)
    if not ordered:
        return None
    index = max(0, math.ceil(quantile * len(ordered)) - 1)
    return ordered[index]


def _linear_percentile(ordered_values: list[float], quantile: float) -> float:
    """Match the product analysis pipeline's (n - 1) * q interpolation."""
    if not ordered_values:
        raise ValueError("percentile needs at least one value")
    position = (len(ordered_values) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered_values[lower]
    fraction = position - lower
    return ordered_values[lower] + (ordered_values[upper] - ordered_values[lower]) * fraction


def _weighted_mean(values: list[float], weights: list[float]) -> float:
    total_weight = sum(weights)
    if not values or len(values) != len(weights) or total_weight <= 0:
        raise ValueError("weighted samples need matching positive durations")
    return sum(value * weight for value, weight in zip(values, weights, strict=True)) / total_weight


def _weighted_nearest_rank(values: list[float], weights: list[float], quantile: float) -> float:
    if not values or len(values) != len(weights):
        raise ValueError("weighted samples need matching values and durations")
    target = quantile * sum(weights)
    elapsed = 0.0
    for value, weight in sorted(zip(values, weights, strict=True)):
        elapsed += weight
        if elapsed >= target:
            return value
    return max(values)


def _longest_consecutive_duration(flags: list[bool], weights: list[float]) -> float:
    longest = current = 0.0
    for flag, weight in zip(flags, weights, strict=True):
        if flag:
            current += weight
            longest = max(longest, current)
        else:
            current = 0.0
    return longest


def _max_consecutive(values: list[bool]) -> int:
    longest = current = 0
    for value in values:
        current = current + 1 if value else 0
        longest = max(longest, current)
    return longest


def _loss_value(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON value is not allowed: {value}")


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _summarize_event_loss(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        value = {}
    status = value.get("status")
    if not isinstance(status, str) or status not in {
        "not_collected_by_sampler", "provided_session_counters", "partial", "unavailable"
    }:
        status = "unavailable"
    source_rows = value.get("sources", [])
    sources = []
    expected_counters = 0
    complete_counters = 0
    any_counters = False
    if isinstance(source_rows, list):
        for row in source_rows:
            if not isinstance(row, dict):
                continue
            raw_name = row.get("name")
            name = raw_name if isinstance(raw_name, str) and raw_name in LOSS_SOURCE_NAMES else "other"
            before = row.get("before", {})
            after = row.get("after", {})
            if not isinstance(before, dict):
                before = {}
            if not isinstance(after, dict):
                after = {}
            counters = {}
            for counter in LOSS_COUNTERS:
                old_value = _loss_value(before.get(counter))
                new_value = _loss_value(after.get(counter))
                if new_value is None and counter in row:
                    new_value = _loss_value(row.get(counter))
                delta = new_value - old_value if old_value is not None and new_value is not None and new_value >= old_value else None
                counters[counter] = {"before": old_value, "after": new_value, "delta": delta}
                expected_counters += 1
                any_counters = any_counters or old_value is not None or new_value is not None
                complete_counters += delta is not None
            sources.append({"name": name, "scope": "session_level", "counters": counters})
    if status == "not_collected_by_sampler":
        normalized_status = status
    elif complete_counters == expected_counters and expected_counters > 0:
        normalized_status = "provided_session_counters"
    elif any_counters:
        normalized_status = "partial"
    else:
        normalized_status = "unavailable"
    return {"status": normalized_status, "scope": "session_level", "sources": sources}


def _validate_process_records(value: Any) -> set[int]:
    if not isinstance(value, list):
        raise ValueError("process records must be a list")
    seen_pids: set[int] = set()
    for process in value:
        if (not isinstance(process, dict) or not isinstance(process.get("sample_status"), str) or
                process.get("sample_status") not in {"available", "unavailable"}):
            raise ValueError("process record is malformed")
        pid = process.get("pid")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0 or pid in seen_pids:
            raise ValueError("process PID is missing, invalid, or duplicated")
        if process["sample_status"] == "available":
            for field in ("creation_filetime_utc", "cpu_100ns", "working_set_bytes", "private_bytes"):
                field_value = process.get(field)
                if isinstance(field_value, bool) or not isinstance(field_value, int) or field_value < 0:
                    raise ValueError("available process record has invalid counters")
            if not isinstance(process.get("name"), str) or not process["name"]:
                raise ValueError("available process record has no process name")
        seen_pids.add(pid)
    return seen_pids


def _validate_counter_timing(samples: Any) -> None:
    if not isinstance(samples, list) or not samples:
        raise ValueError("input has no timed samples")
    previous_elapsed = 0.0
    timing_tolerance = 2.1e-6
    for sample in samples:
        if not isinstance(sample, dict):
            raise ValueError("input has a malformed sample")
        elapsed = _number(sample.get("elapsed_seconds"), minimum=0)
        if elapsed <= previous_elapsed:
            raise ValueError("sample elapsed times must strictly increase")
        interval = _number(sample.get("counter_interval_seconds"), minimum=MIN_COUNTER_INTERVAL_SECONDS, maximum=600)
        expected_interval = elapsed - previous_elapsed
        if not math.isclose(interval, expected_interval, rel_tol=0.0, abs_tol=timing_tolerance):
            raise ValueError("counter interval does not match monotonic sample timestamps")
        previous_elapsed = elapsed


def _validate_sample_plan(document: dict[str, Any]) -> None:
    duration = document.get("requested_duration_seconds")
    interval_ms = document.get("sample_interval_milliseconds")
    if (isinstance(duration, bool) or not isinstance(duration, int) or duration < 1 or
            isinstance(interval_ms, bool) or not isinstance(interval_ms, int) or interval_ms < 1):
        raise ValueError("input has invalid sample timing metadata")

    nominal_interval = interval_ms / 1000.0
    expected_count = math.floor(duration / nominal_interval)
    remainder = duration - expected_count * nominal_interval
    expected_target_interval = nominal_interval
    if remainder >= 1.0:
        expected_count += 1
    else:
        expected_target_interval = duration / expected_count

    target_interval = _number(document.get("target_sample_interval_seconds"), minimum=1, maximum=11)
    if not math.isclose(target_interval, round(expected_target_interval, 6), rel_tol=0.0, abs_tol=1e-6):
        raise ValueError("target sample interval does not match the requested sampling plan")
    samples = document.get("samples")
    schema_two_partial = document.get("schema_version") == 2 and document.get("capture_status") == "interrupted"
    if (
        not isinstance(samples, list)
        or (len(samples) != expected_count and not (schema_two_partial and 2 <= len(samples) < expected_count))
    ):
        raise ValueError("sample count does not match the requested sampling plan")
    _validate_counter_timing(samples)
    for index, sample in enumerate(samples):
        elapsed = _number(sample.get("elapsed_seconds"), minimum=0)
        planned_elapsed = min((index + 1) * expected_target_interval, float(duration))
        if elapsed + SAMPLE_PLAN_EARLY_TOLERANCE_SECONDS < planned_elapsed:
            raise ValueError("sample timestamp precedes its planned measurement offset")


def load_run(path: Path, *, maximum_bytes: int = MAX_SAMPLER_JSON_BYTES) -> dict[str, Any]:
    if isinstance(maximum_bytes, bool) or not isinstance(maximum_bytes, int) or not 1 <= maximum_bytes <= MAX_SAMPLER_JSON_BYTES:
        raise ValueError("input sampler JSON size limit is invalid")
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError("input sampler path must be a regular non-symlink file")
        stat_before = path.stat()
        if stat_before.st_size > maximum_bytes:
            raise ValueError("input sampler JSON exceeds the validation size limit")
        with path.open("rb") as stream:
            raw = stream.read(maximum_bytes + 1)
            stat_open = os.fstat(stream.fileno())
        stat_after = path.stat()
        if len(raw) > maximum_bytes:
            raise ValueError("input sampler JSON exceeds the validation size limit")
        fingerprint_before = (stat_before.st_size, stat_before.st_mtime_ns, getattr(stat_before, "st_ino", 0))
        fingerprint_open = (stat_open.st_size, stat_open.st_mtime_ns, getattr(stat_open, "st_ino", 0))
        fingerprint_after = (stat_after.st_size, stat_after.st_mtime_ns, getattr(stat_after, "st_ino", 0))
        if fingerprint_before != fingerprint_open or fingerprint_open != fingerprint_after:
            raise ValueError("input sampler JSON changed while being read")
        document = json.loads(
            raw.decode("utf-8-sig"), object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("an input run could not be read as JSON") from exc
    if not isinstance(document, dict) or document.get("schema_version") not in {1, 2}:
        raise ValueError("unsupported input schema")
    if document.get("kind") != "perflens.capture_overhead_samples":
        raise ValueError("input is not a capture-overhead sample document")
    if document.get("schema_version") == 2:
        if document.get("capture_status") not in {"complete", "interrupted"}:
            raise ValueError("input has an invalid capture_status")
        sample_count = document.get("sample_count")
        if isinstance(sample_count, bool) or not isinstance(sample_count, int) or sample_count < 0:
            raise ValueError("input has an invalid sample_count")
        run_id = document.get("run_id")
        if run_id is not None and (
            not isinstance(run_id, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", run_id) is None
        ):
            raise ValueError("input has an invalid run_id")
        capture_id = document.get("capture_id")
        if capture_id is not None and (
            not isinstance(capture_id, str) or CAPTURE_ID_PATTERN.fullmatch(capture_id) is None
        ):
            raise ValueError("input has an invalid capture_id")
    _validate_sample_plan(document)
    if document.get("condition") not in CONDITIONS:
        raise ValueError("input has an unknown measurement condition")
    if (not isinstance(document.get("pair_id"), str) or
            re.fullmatch(r"[A-Za-z0-9._-]{1,80}", document["pair_id"]) is None):
        raise ValueError("input has no pair_id")
    for field, lower, upper in (("replicate", 1, 20), ("run_order", 1, 3)):
        value = document.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or not lower <= value <= upper:
            raise ValueError(f"input has an invalid {field}")
    interval = document.get("sample_interval_milliseconds")
    if isinstance(interval, bool) or not isinstance(interval, int) or not 1000 <= interval <= 10000:
        raise ValueError("input has an invalid sample interval")
    requested_duration = document.get("requested_duration_seconds")
    if (isinstance(requested_duration, bool) or not isinstance(requested_duration, int) or
            not 30 <= requested_duration <= 3600):
        raise ValueError("input has an invalid requested measurement duration")
    process_baseline = document.get("process_baseline")
    if not isinstance(process_baseline, dict):
        raise ValueError("input has no process baseline")
    process_baseline_elapsed = _number(process_baseline.get("elapsed_seconds"), minimum=0)
    process_baseline_pids = _validate_process_records(process_baseline.get("processes"))
    samples = document.get("samples")
    if not isinstance(samples, list) or len(samples) < 2:
        raise ValueError("input needs at least two samples")
    previous_elapsed = -1.0
    previous_process_elapsed = process_baseline_elapsed
    expected_instances: set[str] | None = None
    for sample in samples:
        if not isinstance(sample, dict):
            raise ValueError("input has a malformed sample")
        elapsed = _number(sample.get("elapsed_seconds"), minimum=0)
        if elapsed <= previous_elapsed:
            raise ValueError("sample elapsed times must strictly increase")
        previous_elapsed = elapsed
        process_elapsed = _number(sample.get("process_snapshot_elapsed_seconds"), minimum=0)
        if process_elapsed < elapsed or process_elapsed <= previous_process_elapsed:
            raise ValueError("process snapshot times must increase after each counter sample")
        previous_process_elapsed = process_elapsed
        _number(sample.get("counter_interval_seconds"), minimum=MIN_COUNTER_INTERVAL_SECONDS, maximum=600)
        processors = sample.get("processors")
        if not isinstance(processors, list) or not processors:
            raise ValueError("sample has no per-logical-processor counters")
        seen_instances: set[str] = set()
        for processor in processors:
            if not isinstance(processor, dict) or not isinstance(processor.get("instance"), str):
                raise ValueError("sample has a malformed processor record")
            instance = processor["instance"]
            if instance.casefold() == "_total" or instance in seen_instances:
                raise ValueError("per-logical-processor records must be unique and exclude _Total")
            seen_instances.add(instance)
            for metric in PROCESSOR_METRICS:
                _number(processor.get(metric), minimum=0, maximum=100)
        if expected_instances is None:
            expected_instances = seen_instances
        elif seen_instances != expected_instances:
            raise ValueError("processor instances must stay consistent across samples")
        memory = sample.get("memory")
        if not isinstance(memory, dict):
            raise ValueError("sample has no system memory counters")
        for metric in MEMORY_METRICS:
            _number(memory.get(metric), minimum=0)
        system_counters = sample.get("system_counters")
        if not isinstance(system_counters, dict):
            raise ValueError("sample has no system counters")
        for metric in SYSTEM_METRICS:
            _number(system_counters.get(metric), minimum=0)
        _validate_process_records(sample.get("processes"))
    topology = document.get("topology")
    if not isinstance(topology, dict):
        raise ValueError("input has no CPU topology")
    logical_count = topology.get("logical_processor_count")
    physical_count = topology.get("physical_core_count")
    if (isinstance(logical_count, bool) or not isinstance(logical_count, int) or logical_count < 1 or
            isinstance(physical_count, bool) or not isinstance(physical_count, int) or
            not 1 <= physical_count <= logical_count):
        raise ValueError("input has invalid CPU topology")
    if len(samples[0]["processors"]) != logical_count:
        raise ValueError("processor record count differs from the reported logical CPU count")
    sampler_pid = document.get("sampler_pid")
    requested_pids = document.get("requested_process_ids")
    if isinstance(sampler_pid, bool) or not isinstance(sampler_pid, int) or sampler_pid <= 0:
        raise ValueError("input has no valid sampler PID")
    if (not isinstance(requested_pids, list) or not requested_pids or
            any(isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0 for pid in requested_pids) or
            len(set(requested_pids)) != len(requested_pids) or sampler_pid not in requested_pids or
            len(requested_pids) > 17):
        raise ValueError("input has invalid requested process IDs")
    expected_pids = set(requested_pids)
    if process_baseline_pids != expected_pids:
        raise ValueError("process baseline records do not match the requested PID set")
    for sample in samples:
        if {process["pid"] for process in sample["processes"]} != expected_pids:
            raise ValueError("sample process records do not match the requested PID set")
    return document


def summarize_run(document: dict[str, Any]) -> dict[str, Any]:
    samples = document["samples"]
    _validate_counter_timing(samples)
    processor_values: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    saturated: dict[str, list[bool]] = defaultdict(list)
    system_core_equivalent: list[float] = []
    system_busy: list[float] = []
    interval_weights = [float(sample["counter_interval_seconds"]) for sample in samples]
    for sample in samples:
        busy = []
        for processor in sample["processors"]:
            instance = processor["instance"]
            busy_pct = float(processor["processor_time_percent"])
            busy.append(busy_pct)
            saturated[instance].append(busy_pct >= 99.0)
            for metric in PROCESSOR_METRICS:
                processor_values[instance][metric].append(float(processor[metric]))
        system_core_equivalent.append(sum(busy) / 100.0)
        system_busy.append(statistics.fmean(busy))

    per_processor: dict[str, Any] = {}
    for instance, values in sorted(processor_values.items()):
        per_processor[instance] = {
            **{
                metric: {
                    "mean_percent": _weighted_mean(items, interval_weights),
                    "p95_percent": _weighted_nearest_rank(items, interval_weights, 0.95),
                    "max_interval_sample_percent": max(items),
                }
                for metric, items in values.items()
            },
            "samples_at_or_above_99_percent": sum(saturated[instance]),
            "longest_consecutive_samples_at_or_above_99_percent": _max_consecutive(saturated[instance]),
            "longest_consecutive_seconds_at_or_above_99_percent": _longest_consecutive_duration(
                saturated[instance], interval_weights
            ),
        }

    memory_summary: dict[str, Any] = {}
    for metric in MEMORY_METRICS:
        values = [float(sample["memory"][metric]) for sample in samples]
        memory_summary[metric] = {
            "first": values[0],
            "last": values[-1],
            "min": min(values),
            "max": max(values),
        }

    process_samples: dict[tuple[int, int, str], list[tuple[float, dict[str, Any]]]] = defaultdict(list)
    process_observations: dict[int, dict[str, int]] = {
        pid: {"available_samples": 0, "unavailable_samples": 0}
        for pid in document["requested_process_ids"]
    }
    process_observation_rows = [
        (float(document["process_baseline"]["elapsed_seconds"]), document["process_baseline"]["processes"])
    ] + [
        (float(sample["process_snapshot_elapsed_seconds"]), sample["processes"])
        for sample in samples
    ]
    for elapsed, process_rows in process_observation_rows:
        for process in process_rows:
            if process.get("sample_status") != "available":
                process_observations[process["pid"]]["unavailable_samples"] += 1
                continue
            pid = process.get("pid")
            created = process.get("creation_filetime_utc")
            cpu = process.get("cpu_100ns")
            if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in (pid, created, cpu)):
                continue
            process_observations[pid]["available_samples"] += 1
            process_samples[(pid, created, str(process.get("name") or "unknown"))].append((elapsed, process))
    process_summary = []
    for (pid, created, name), observations in sorted(process_samples.items()):
        if len(observations) < 2:
            continue
        first_elapsed, first = observations[0]
        last_elapsed, last = observations[-1]
        wall = last_elapsed - first_elapsed
        cpu_seconds = (last["cpu_100ns"] - first["cpu_100ns"]) / 10_000_000
        if wall <= 0 or cpu_seconds < 0:
            continue
        working_sets = [item[1].get("working_set_bytes") for item in observations
                        if isinstance(item[1].get("working_set_bytes"), int) and item[1]["working_set_bytes"] >= 0]
        private_bytes = [item[1].get("private_bytes") for item in observations
                         if isinstance(item[1].get("private_bytes"), int) and item[1]["private_bytes"] >= 0]
        process_summary.append({
            "pid": pid,
            "creation_filetime_utc": created,
            "name": name,
            "observed_wall_seconds": wall,
            "cpu_seconds": cpu_seconds,
            "core_equivalent": cpu_seconds / wall,
            "max_sampled_working_set_bytes": max(working_sets) if working_sets else None,
            "max_sampled_private_bytes": max(private_bytes) if private_bytes else None,
            "sample_count": len(observations),
        })

    event_loss = _summarize_event_loss(document.get("event_loss"))
    # The last monotonic sample time is the coverage endpoint. Intervals are
    # separately checked against timestamp deltas before they can weight data.
    measured_coverage = float(samples[-1]["elapsed_seconds"])
    requested_duration = int(document["requested_duration_seconds"])
    coverage_shortfall = max(0.0, requested_duration - measured_coverage)
    coverage_overrun = max(0.0, measured_coverage - requested_duration)
    return {
        "condition": document["condition"],
        "capture_id": document.get("capture_id"),
        "pair_id": document["pair_id"],
        "replicate": document.get("replicate"),
        "run_order": document.get("run_order"),
        "sample_count": len(samples),
        "requested_duration_seconds": requested_duration,
        "measured_counter_coverage_seconds": measured_coverage,
        "measurement_window_shortfall_seconds": coverage_shortfall,
        "measurement_window_overrun_seconds": coverage_overrun,
        "measurement_window_coverage_ratio": min(1.0, measured_coverage / requested_duration),
        "measurement_window_within_one_second_of_requested_duration": coverage_shortfall <= 1.0 and coverage_overrun <= 1.0,
        "max_counter_interval_seconds": max(interval_weights),
        "process_snapshot_span_seconds": float(samples[-1]["process_snapshot_elapsed_seconds"]) - float(document["process_baseline"]["elapsed_seconds"]),
        "topology": document["topology"],
        "system": {
            "mean_busy_percent": _weighted_mean(system_busy, interval_weights),
            "p95_busy_percent": _weighted_nearest_rank(system_busy, interval_weights, 0.95),
            "max_interval_sample_busy_percent": max(system_busy),
            "mean_core_equivalent_busy": _weighted_mean(system_core_equivalent, interval_weights),
            "p95_core_equivalent_busy": _weighted_nearest_rank(system_core_equivalent, interval_weights, 0.95),
            "max_interval_sample_core_equivalent_busy": max(system_core_equivalent),
            "processor_queue_length_max": max(float(sample["system_counters"]["processor_queue_length"]) for sample in samples),
            "context_switches_per_second_mean": _weighted_mean(
                [float(sample["system_counters"]["context_switches_per_second"]) for sample in samples],
                interval_weights,
            ),
        },
        "per_logical_processor": per_processor,
        "memory": memory_summary,
        "processes": process_summary,
        "process_observations": {
            "requested_pids": sorted(process_observations),
            "by_pid": {str(pid): counters for pid, counters in sorted(process_observations.items())},
            "sampler_available_samples": process_observations[document["sampler_pid"]]["available_samples"],
            "sampler_sample_count": len(process_observation_rows),
        },
        "event_loss": event_loss,
        "event_loss_attribution": "Session-level counters only; no provider/event attribution inferred.",
        "limitations": [
            "One-second samples cannot resolve sub-second utilization peaks.",
            "Only supplied process IDs and the sampler process are included.",
            "Short-lived processes may exit between process snapshots.",
        ],
    }


def summarize_frame_csv(
    path: Path,
    *,
    qpc_frequency: int | None = None,
    qpc_range_ticks: tuple[int, int] | None = None,
    alignment_status: str = "unknown",
    csv_snapshot: bytes | None = None,
) -> dict[str, Any]:
    try:
        from perflens import AnalysisPipeline, CsvReader

        if csv_snapshot is not None:
            if len(csv_snapshot) > MAX_FRAME_CSV_BYTES:
                raise ValueError("verified frame-time CSV snapshot exceeds its size limit")
            capture = CsvReader().read_stream(
                io.BytesIO(csv_snapshot),
                source_path=path,
                qpc_frequency=qpc_frequency,
                qpc_range_ticks=qpc_range_ticks,
            )
        else:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FRAME_CSV_BYTES:
                raise ValueError("frame-time CSV is not a bounded regular file")
            before = path.stat()
            fingerprint = (before.st_size, before.st_mtime_ns, getattr(before, "st_ino", 0))
            capture = CsvReader().read(
                path,
                qpc_frequency=qpc_frequency,
                qpc_range_ticks=qpc_range_ticks,
            )
        result = AnalysisPipeline().run(capture)
        if csv_snapshot is None:
            after = path.stat()
            if path.is_symlink() or (after.st_size, after.st_mtime_ns, getattr(after, "st_ino", 0)) != fingerprint:
                raise ValueError("frame-time CSV changed during analysis")
    except Exception as exc:  # noqa: BLE001 - path and raw CSV contents are intentionally not echoed.
        raise ValueError("frame-time CSV could not be analyzed") from exc
    summary = result.summary
    timestamp_values = [sample.time_seconds for sample in capture.samples]
    ordered_frame_times = sorted(sample.frame_time_ms for sample in capture.samples)
    cpu_busy_sources = [
        source for source in (capture.columns.cpu_busy_ms, capture.columns.cpu_busy_percent)
        if source is not None
    ]
    gpu_busy_sources = [
        source for source in (capture.columns.gpu_busy_ms, capture.columns.gpu_busy_percent)
        if source is not None
    ]
    metric_sources = {
        "frame_time": {
            "column": capture.columns.frame_time,
            "unit": capture.columns.frame_time_unit,
            "semantics": capture.columns.frame_time_semantics,
            "timestamp_reference": capture.columns.time_reference,
        },
        "cpu_busy_average_ms": {"column": capture.columns.cpu_busy_ms, "unit": "milliseconds"},
        "cpu_busy_average_percent": {"column": capture.columns.cpu_busy_percent, "unit": "percent"},
        "gpu_busy_average_ms": {"column": capture.columns.gpu_busy_ms, "unit": "milliseconds"},
        "gpu_busy_average_percent": {"column": capture.columns.gpu_busy_percent, "unit": "percent"},
        "gpu_wait_average_ms": {"column": capture.columns.gpu_wait_ms, "unit": "milliseconds"},
    }
    skipped_row_count = summary.skipped_row_count
    frame_status = alignment_status if alignment_status in {"valid", "partial", "invalid", "unknown"} else "unknown"
    if frame_status == "valid" and skipped_row_count > 0:
        frame_status = "partial"
    return {
        "row_count": summary.frame_count,
        "skipped_row_count": skipped_row_count,
        "average_fps": summary.average_fps,
        "p99_frame_time_ms": summary.frame_time_p99_ms,
        "p99_9_frame_time_ms": _linear_percentile(ordered_frame_times, 0.999),
        "one_percent_low_fps": summary.one_percent_low_fps,
        "cpu_busy_average_ms": summary.cpu_busy_average_ms,
        "cpu_busy_average_percent": summary.cpu_busy_average_percent,
        "cpu_busy_source_columns": cpu_busy_sources,
        "gpu_busy_average_ms": summary.gpu_busy_average_ms,
        "gpu_busy_average_percent": summary.gpu_busy_average_percent,
        "gpu_busy_source_columns": gpu_busy_sources,
        "gpu_wait_average_ms": summary.gpu_wait_average_ms,
        "status": frame_status,
        "metric_sources": metric_sources,
        "frame_time_source": capture.columns.frame_time,
        "frame_time_source_unit": capture.columns.frame_time_unit,
        "frame_time_semantics": capture.columns.frame_time_semantics,
        "timestamp_reference": capture.columns.time_reference,
        "frame_capture_elapsed_seconds": {"min": min(timestamp_values), "max": max(timestamp_values)},
        "frame_metric_scope": (
            "accepted rows within verified PDH UTC window"
            if qpc_range_ticks is not None and alignment_status == "valid" else
            "accepted rows within partial PDH UTC intersection; descriptive only"
            if qpc_range_ticks is not None else
            "all accepted rows in the input CSV; descriptive only"
        ),
        "sampling_window_alignment": alignment_status,
        "comparison_eligible": (
            alignment_status == "valid" and qpc_range_ticks is not None and skipped_row_count == 0
        ),
        "comparison_eligibility_reason_codes": (
            [] if skipped_row_count == 0 else ["frame_csv_rows_skipped"]
        ),
        "qpc_crop_range_ticks": (
            {"start": qpc_range_ticks[0], "stop": qpc_range_ticks[1]}
            if qpc_range_ticks is not None else None
        ),
        "percentile_method": result.metadata["percentile_method"],
        "aggregation_scope": result.metadata["aggregation_scope"],
        "analysis_version": 1,
    }


def _frame_sources_match(left: dict[str, Any], right: dict[str, Any]) -> bool:
    required = (
        "frame_time_source", "frame_time_source_unit", "frame_time_semantics", "timestamp_reference"
    )
    return all(left.get(name) is not None and left.get(name) == right.get(name) for name in required)


def _metric_sources_match(left: dict[str, Any], right: dict[str, Any], metric_name: str) -> bool:
    left_source = left.get("metric_sources", {}).get(metric_name)
    right_source = right.get("metric_sources", {}).get(metric_name)
    return (
        isinstance(left_source, dict) and isinstance(right_source, dict) and
        left_source.get("column") is not None and left_source == right_source
    )


def _paired_frame_delta(
    pair_id: str, replicate: int, presentmon: dict[str, Any], presentmon_wpr: dict[str, Any]
) -> dict[str, Any]:
    left = presentmon["frame_metrics"]
    right = presentmon_wpr["frame_metrics"]
    source_metadata_match = (
        isinstance(left.get("row_count"), int) and left["row_count"] > 0 and
        isinstance(right.get("row_count"), int) and right["row_count"] > 0 and
        _frame_sources_match(left, right)
    )
    left_quality = presentmon.get("quality", {})
    right_quality = presentmon_wpr.get("quality", {})
    pm_alignment = left_quality.get("frame_window_alignment", {}).get("status")
    wpr_alignment = right_quality.get("frame_window_alignment", {}).get("status")
    pm_capture_identity = left_quality.get("capture_identity", {}).get("status")
    wpr_capture_identity = right_quality.get("capture_identity", {}).get("status")
    pm_capture_completeness = left_quality.get("capture_completeness", {}).get("status")
    wpr_capture_completeness = right_quality.get("capture_completeness", {}).get("status")
    pm_product_quality = left_quality.get("status", "unknown")
    wpr_product_quality = right_quality.get("status", "unknown")
    pm_csv_verified = left_quality.get("csv_artifact", {}).get("status") == "valid"
    wpr_csv_verified = right_quality.get("csv_artifact", {}).get("status") == "valid"
    pm_rows_complete = left.get("skipped_row_count") == 0
    wpr_rows_complete = right.get("skipped_row_count") == 0
    wpr_capture_verified = (
        right_quality.get("wpr", {}).get("status") == "valid"
        and right_quality.get("wpr_window_alignment", {}).get("status") == "valid"
    )
    windows_verified = (
        pm_alignment == "valid" and wpr_alignment == "valid"
        and pm_capture_identity == "valid" and wpr_capture_identity == "valid"
        and pm_capture_completeness == "valid" and wpr_capture_completeness == "valid"
        and pm_product_quality == "valid" and wpr_product_quality == "valid"
        and pm_rows_complete and wpr_rows_complete
        and pm_csv_verified and wpr_csv_verified and wpr_capture_verified
    )
    sources_match = source_metadata_match and windows_verified
    frame_time_metrics = (
        "average_fps", "one_percent_low_fps", "p99_frame_time_ms", "p99_9_frame_time_ms",
    )
    telemetry_metrics = (
        "cpu_busy_average_ms", "cpu_busy_average_percent", "gpu_busy_average_ms",
        "gpu_busy_average_percent", "gpu_wait_average_ms",
    )
    metric_names = frame_time_metrics + telemetry_metrics
    deltas = {}
    metric_source_matches = {}
    for name in metric_names:
        first = left.get(name)
        second = right.get(name)
        source_matches = (
            sources_match if name in frame_time_metrics else (
                sources_match and _metric_sources_match(left, right, name)
            )
        )
        metric_source_matches[name] = source_matches
        deltas[name + "_wpr_minus_presentmon"] = (
            second - first
            if source_matches and isinstance(first, (int, float)) and isinstance(second, (int, float))
            else None
        )
    return {
        "pair_id": pair_id,
        "replicate": replicate,
        "condition_pair": ["presentmon_only", "presentmon_wpr"],
        "frame_sources_match": source_metadata_match,
        "metric_sources_match": metric_source_matches,
        "comparability_status": "verified_aligned_window" if sources_match else (
            "frame_semantics_or_metric_source_mismatch" if not source_metadata_match
            else "frame_csv_rows_incomplete" if not (pm_rows_complete and wpr_rows_complete)
            else "capture_or_artifact_quality_not_valid"
        ),
        "sampling_window_alignment_verified": windows_verified,
        "data_quality": {
            "presentmon": presentmon.get("quality", {}).get("status", "unknown"),
            "presentmon_wpr": presentmon_wpr.get("quality", {}).get("status", "unknown"),
            "wpr": right_quality.get("wpr", {}).get("status", "unknown"),
            "wpr_window_alignment": right_quality.get("wpr_window_alignment", {}).get("status", "unknown"),
            "wpr_evidence_identity": {
                "instance_name": right_quality.get("wpr", {}).get("instance_name"),
                "etl_artifact_id": right_quality.get("wpr", {}).get("etl_artifact_id"),
                "etl_sha256": right_quality.get("wpr", {}).get("etl_sha256"),
            },
            "capture_completeness": {
                "presentmon_only": pm_capture_completeness or "unknown",
                "presentmon_wpr": wpr_capture_completeness or "unknown",
            },
            "product_quality": {
                "presentmon_only": pm_product_quality,
                "presentmon_wpr": wpr_product_quality,
            },
            "skipped_frame_rows": {
                "presentmon_only": left.get("skipped_row_count"),
                "presentmon_wpr": right.get("skipped_row_count"),
            },
            "capture_identity": {
                "presentmon_only": pm_capture_identity or "unknown",
                "presentmon_wpr": wpr_capture_identity or "unknown",
            },
        },
        "acceptance_eligible": sources_match,
        "deltas": deltas,
        "interpretation": (
            "Deltas use only rows inside each verified PDH UTC window. Matching game scene and route still require human review."
            if sources_match else
            "Numeric deltas are withheld until both captures are complete, frame rows are complete, Run Artifact identity and WPR coverage are valid, and both UTC-aligned windows are verified."
        ),
    }


def _invalidate_reused_wpr_evidence(runs: list[dict[str, Any]]) -> None:
    """Reject condition-C evidence identities repeated across distinct runs."""

    fields = (
        ("instance_name", "wpr_instance_reused_across_runs"),
        ("etl_artifact_id", "wpr_etl_artifact_reused_across_runs"),
        ("etl_sha256", "wpr_etl_content_reused_across_runs"),
    )
    reused: dict[int, set[str]] = defaultdict(set)
    for field, reason in fields:
        owners: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for run in runs:
            if run.get("condition") != "presentmon_wpr":
                continue
            wpr = run.get("quality", {}).get("wpr", {})
            value = wpr.get(field)
            if isinstance(value, str) and value:
                owners[value].append(run)
        for owners_with_same_evidence in owners.values():
            if len(owners_with_same_evidence) > 1:
                for run in owners_with_same_evidence:
                    reused[id(run)].add(reason)

    for run in runs:
        reasons = reused.get(id(run))
        if not reasons:
            continue
        ordered_reasons = sorted(reasons)
        wpr = run["quality"]["wpr"]
        wpr["status"] = "invalid"
        wpr["reason_codes"] = list(dict.fromkeys(wpr.get("reason_codes", []) + ordered_reasons))
        quality = run["quality"]
        quality["status"] = "invalid"
        quality["reason_codes"] = list(dict.fromkeys(quality.get("reason_codes", []) + ordered_reasons))
        frame_metrics = run.get("frame_metrics", {})
        frame_metrics["comparison_eligible"] = False
        frame_metrics["comparison_eligibility_reason_codes"] = list(dict.fromkeys(
            frame_metrics.get("comparison_eligibility_reason_codes", []) + ordered_reasons
        ))


def analyze_runs(
    documents: list[dict[str, Any]],
    frame_csvs: dict[tuple[str, int, str], Path] | None = None,
    *,
    artifact_root: Path | None = None,
    wpr_profile: Path | None = None,
    max_etl_verify_bytes: int = DEFAULT_MAX_ETL_VERIFY_BYTES,
) -> dict[str, Any]:
    if len(documents) > MAX_INPUT_RUNS:
        raise ValueError(f"at most {MAX_INPUT_RUNS} input runs can be analyzed at once")
    run_ids = [document.get("run_id") for document in documents if isinstance(document.get("run_id"), str)]
    if len(run_ids) != len(set(run_ids)):
        raise ValueError("a Run ID cannot be reused across capture documents")
    capture_ids = [
        document["capture_id"].lower()
        for document in documents
        if isinstance(document.get("capture_id"), str)
        and CAPTURE_ID_PATTERN.fullmatch(document["capture_id"]) is not None
    ]
    if len(capture_ids) != len(set(capture_ids)):
        raise ValueError("a capture ID cannot be reused across input runs")
    frame_csvs = frame_csvs or {}
    run_keys = {
        (document["pair_id"], document["replicate"], document["condition"])
        for document in documents
    }
    if not set(frame_csvs).issubset(run_keys):
        raise ValueError("a frame CSV mapping does not match an input run")
    resolved_frame_paths = [path.resolve() for path in frame_csvs.values()]
    if len(set(resolved_frame_paths)) != len(resolved_frame_paths):
        raise ValueError("one frame CSV cannot be assigned to multiple runs")
    runs = []
    for document in documents:
        run = summarize_run(document)
        key = (run["pair_id"], run["replicate"], run["condition"])
        csv_snapshots: list[bytes] = []
        quality = validate_run_evidence(
            document,
            frame_csv=frame_csvs.get(key),
            artifact_root=artifact_root,
            wpr_profile=wpr_profile,
            max_etl_verify_bytes=max_etl_verify_bytes,
            _csv_snapshot_sink=csv_snapshots.append,
        )
        csv_snapshot = csv_snapshots[0] if csv_snapshots else None
        run["quality"] = quality
        if key in frame_csvs:
            frame_alignment = quality.get("frame_window_alignment", {})
            aligned_ticks = quality.get("frame_window_qpc_ticks")
            clock = document.get("clock")
            qpc_frequency = clock.get("qpc_frequency") if isinstance(clock, dict) else None
            qpc_range = None
            if (
                frame_alignment.get("status") in {"valid", "partial"}
                and isinstance(aligned_ticks, dict)
                and isinstance(aligned_ticks.get("start"), int)
                and isinstance(aligned_ticks.get("stop"), int)
                and frame_alignment.get("rows_in_pdh_window", 0) > 0
            ):
                qpc_range = (aligned_ticks["start"], aligned_ticks["stop"])
            try:
                run["frame_metrics"] = summarize_frame_csv(
                    frame_csvs[key],
                    qpc_frequency=qpc_frequency if isinstance(qpc_frequency, int) else None,
                    qpc_range_ticks=qpc_range,
                    alignment_status=frame_alignment.get("status", "unknown"),
                    csv_snapshot=csv_snapshot,
                )
                if document.get("condition") in {"presentmon_only", "presentmon_wpr"}:
                    product_quality = quality.get("status", "unknown")
                    reason_codes = list(run["frame_metrics"].get("comparison_eligibility_reason_codes", []))
                    if product_quality != "valid":
                        reason_codes.extend(quality.get("reason_codes", []))
                    run["frame_metrics"]["comparison_eligible"] = (
                        product_quality == "valid" and run["frame_metrics"].get("skipped_row_count") == 0
                    )
                    run["frame_metrics"]["comparison_eligibility_reason_codes"] = list(dict.fromkeys(reason_codes))
            except ValueError:
                run["frame_metrics"] = {
                    "status": "invalid",
                    "reason_codes": ["frame_csv_analysis_failed"],
                    "sampling_window_alignment": frame_alignment.get("status", "unknown"),
                    "comparison_eligible": False,
                }
        else:
            run["frame_metrics"] = {
                "status": "not_provided",
                "sampling_window_alignment": "unknown",
                "comparison_eligible": False,
            }
        runs.append(run)

    _invalidate_reused_wpr_evidence(runs)

    by_condition: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_pair: dict[tuple[str, int], dict[str, dict[str, Any]]] = defaultdict(dict)
    for run in runs:
        by_condition[run["condition"]].append(run)
        pair_key = (run["pair_id"], run["replicate"])
        if run["condition"] in by_pair[pair_key]:
            raise ValueError("each pair_id may contain only one run for each condition")
        by_pair[pair_key][run["condition"]] = run
    pair_deltas = []
    frame_pair_deltas = []
    for (pair_id, replicate), conditions in sorted(by_pair.items(), key=lambda item: (item[0][0], item[0][1] or 0)):
        if all(condition in conditions for condition in CONDITIONS):
            off = conditions["measurement_off"]["system"]["mean_core_equivalent_busy"]
            pm = conditions["presentmon_only"]["system"]["mean_core_equivalent_busy"]
            wpr = conditions["presentmon_wpr"]["system"]["mean_core_equivalent_busy"]
            capture_complete = all(
                conditions[name]["quality"]["capture_completeness"]["status"] == "valid"
                and conditions[name]["quality"]["capture_identity"]["status"] == "valid"
                for name in CONDITIONS
            )
            windows_covered = all(
                conditions[name]["measurement_window_within_one_second_of_requested_duration"]
                for name in CONDITIONS
            )
            wpr_verified = (
                conditions["presentmon_wpr"]["quality"]["wpr"]["status"] == "valid"
                and conditions["presentmon_wpr"]["quality"]["wpr_window_alignment"]["status"] == "valid"
            )
            pm_capture_verified = all(
                conditions[condition]["quality"]["run_manifest"]["status"] == "valid"
                and conditions[condition]["quality"]["csv_artifact"]["status"] == "valid"
                and conditions[condition]["quality"]["frame_window_alignment"]["status"] == "valid"
                for condition in ("presentmon_only", "presentmon_wpr")
            )
            requested_duration_consistent = (
                conditions["measurement_off"]["requested_duration_seconds"] ==
                conditions["presentmon_only"]["requested_duration_seconds"] ==
                conditions["presentmon_wpr"]["requested_duration_seconds"]
            )
            acceptance_eligible = (
                capture_complete and windows_covered and wpr_verified and pm_capture_verified
                and requested_duration_consistent
            )
            pair_deltas.append({
                "pair_id": pair_id,
                "replicate": replicate,
                "presentmon_minus_off_core_equivalent": pm - off,
                "presentmon_wpr_minus_presentmon_core_equivalent": wpr - pm,
                "presentmon_wpr_minus_off_core_equivalent": wpr - off,
                "requested_measurement_duration_consistent": (
                    requested_duration_consistent
                ),
                "all_measurement_windows_within_one_second_of_requested_duration": all(
                    conditions[name]["measurement_window_within_one_second_of_requested_duration"]
                    for name in CONDITIONS
                ),
                "measurement_window_coverage_spread_seconds": max(
                    conditions[name]["measured_counter_coverage_seconds"] for name in CONDITIONS
                ) - min(conditions[name]["measured_counter_coverage_seconds"] for name in CONDITIONS),
                "presentmon_added_core_equivalent_at_or_above_one": (pm - off) >= 1.0,
                "wpr_added_core_equivalent_at_or_above_one": (wpr - pm) >= 1.0,
                "data_quality": {
                    "measurement_off": conditions["measurement_off"]["quality"]["capture_completeness"]["status"],
                    "presentmon_only": conditions["presentmon_only"]["quality"]["capture_completeness"]["status"],
                    "presentmon_wpr": conditions["presentmon_wpr"]["quality"]["status"],
                    "wpr": conditions["presentmon_wpr"]["quality"]["wpr"]["status"],
                    "wpr_window_alignment": conditions["presentmon_wpr"]["quality"]["wpr_window_alignment"]["status"],
                    "wpr_evidence_identity": {
                        name: conditions["presentmon_wpr"]["quality"]["wpr"].get(name)
                        for name in ("instance_name", "etl_artifact_id", "etl_sha256")
                    },
                    "presentmon_windows": {
                        name: conditions[name]["quality"]["frame_window_alignment"]["status"]
                        for name in ("presentmon_only", "presentmon_wpr")
                    },
                    "capture_identity": {
                        name: conditions[name]["quality"]["capture_identity"]["status"]
                        for name in CONDITIONS
                    },
                },
                "acceptance_eligible": acceptance_eligible,
                "interpretation": "Observed system-wide difference; background load and run-order effects are not causally removed.",
            })
        if (
            "presentmon_only" in conditions and "presentmon_wpr" in conditions and
            conditions["presentmon_only"]["frame_metrics"].get("row_count", 0) > 0 and
            conditions["presentmon_wpr"]["frame_metrics"].get("row_count", 0) > 0
        ):
            frame_pair_deltas.append(_paired_frame_delta(
                pair_id, replicate, conditions["presentmon_only"], conditions["presentmon_wpr"]
            ))
    all_conditions = all(condition in by_condition for condition in CONDITIONS)
    all_frame_metrics = bool(runs) and all(run["frame_metrics"].get("row_count", 0) > 0 for run in runs)
    eligible_pair_deltas = [delta for delta in pair_deltas if delta["acceptance_eligible"]]
    wpr_deltas = [delta["presentmon_wpr_minus_presentmon_core_equivalent"] for delta in eligible_pair_deltas]
    pm_deltas = [delta["presentmon_minus_off_core_equivalent"] for delta in eligible_pair_deltas]
    return {
        "schema_version": 2,
        "kind": "perflens.capture_overhead_summary",
        "run_count": len(runs),
        "condition_counts": {condition: len(by_condition.get(condition, [])) for condition in CONDITIONS},
        "condition_medians": {
            condition: {
                "system_mean_core_equivalent_busy": statistics.median(
                    run["system"]["mean_core_equivalent_busy"] for run in items
                ) if items else None,
                "system_mean_busy_percent": statistics.median(
                    run["system"]["mean_busy_percent"] for run in items
                ) if items else None,
                "max_sampled_commit_bytes": statistics.median(run["memory"]["committed_bytes"]["max"] for run in items)
                if items else None,
                "max_sampled_nonpaged_pool_bytes": statistics.median(run["memory"]["pool_nonpaged_bytes"]["max"] for run in items)
                if items else None,
            }
            for condition, items in ((name, by_condition.get(name, [])) for name in CONDITIONS)
        },
        "paired_system_core_equivalent_deltas": pair_deltas,
        "paired_frame_metric_deltas": frame_pair_deltas,
        "acceptance_readiness": {
            "all_three_conditions_present": all_conditions,
            "observed_complete_three_condition_pairs": len(pair_deltas),
            "complete_three_condition_pairs": len(eligible_pair_deltas),
            "at_least_three_complete_pairs": len(eligible_pair_deltas) >= 3,
            "pairs_excluded_from_acceptance": len(pair_deltas) - len(eligible_pair_deltas),
            "all_paired_requested_durations_consistent": (
                all(delta["requested_measurement_duration_consistent"] for delta in eligible_pair_deltas)
                if eligible_pair_deltas else False
            ),
            "all_paired_measurement_windows_within_one_second_of_requested_duration": (
                all(delta["all_measurement_windows_within_one_second_of_requested_duration"] for delta in eligible_pair_deltas)
                if eligible_pair_deltas else False
            ),
            "median_paired_presentmon_minus_off_core_equivalent": statistics.median(
                pm_deltas
            ) if eligible_pair_deltas else None,
            "max_paired_presentmon_minus_off_core_equivalent": max(
                pm_deltas
            ) if eligible_pair_deltas else None,
            "any_paired_presentmon_added_core_equivalent_at_or_above_one": any(
                value >= 1.0 for value in pm_deltas
            ) if pair_deltas else None,
            "median_paired_presentmon_minus_off_core_equivalent_at_or_above_one": (
                statistics.median(pm_deltas) >= 1.0
            ) if eligible_pair_deltas else None,
            "median_paired_presentmon_wpr_minus_presentmon_core_equivalent": statistics.median(
                wpr_deltas
            ) if wpr_deltas else None,
            "max_paired_presentmon_wpr_minus_presentmon_core_equivalent": max(wpr_deltas) if wpr_deltas else None,
            "any_paired_presentmon_wpr_added_core_equivalent_at_or_above_one": any(value >= 1.0 for value in wpr_deltas) if wpr_deltas else None,
            "median_paired_presentmon_wpr_minus_presentmon_core_equivalent_at_or_above_one": (
                statistics.median(wpr_deltas) >= 1.0
            ) if eligible_pair_deltas else None,
            "frame_metrics_present_for_all_runs": all_frame_metrics,
            "frame_metric_comparability": "artifact_identity_and_utc_window_alignment_required",
            "presentmon_wpr_frame_delta_pairs": sum(item["acceptance_eligible"] for item in frame_pair_deltas),
            "observed_presentmon_wpr_frame_pairs": len(frame_pair_deltas),
            "all_presentmon_wpr_frame_sources_match": (
                all(item["frame_sources_match"] for item in frame_pair_deltas)
                if frame_pair_deltas else False
            ),
            "all_presentmon_wpr_frame_windows_verified": (
                bool(frame_pair_deltas) and all(item["acceptance_eligible"] for item in frame_pair_deltas)
            ),
            "real_game_measurement_verified": False,
            "pass_fail_decision": "not_made_by_this_aggregator",
        },
        "runs": sorted(runs, key=lambda run: (run["pair_id"], run["replicate"] or 0, run["run_order"] or 0)),
        "warnings": [
            "PDH collection timestamps are recorded around each query and CPU-time means are duration-weighted; run coverage is checked against the requested duration.",
            "One-second samples cannot detect sub-second saturation spikes.",
            "System-wide deltas include background load and are not provider-level causal attribution.",
            "ETW loss counters are session-level and cannot identify the provider/event responsible.",
            "A comparison is acceptance-eligible only after Run Artifact identity, capture completeness, zero verified WPR loss, and clock coverage pass.",
            "Frame CSV metrics are cropped to the PDH window only when measured QPC-to-UTC anchors validate; otherwise they are descriptive and deltas are withheld.",
            "The aggregator cannot verify that the same game scene or route was used; that still needs human review.",
        ],
    }


def _parse_frame_csv(value: str) -> tuple[tuple[str, int, str], Path]:
    if "=" not in value:
        raise argparse.ArgumentTypeError("frame CSV must be PAIR_ID:REPLICATE:CONDITION=PATH")
    key, filename = value.split("=", 1)
    if not filename:
        raise argparse.ArgumentTypeError("frame CSV path is empty")
    parts = key.rsplit(":", 2)
    if len(parts) != 3:
        raise argparse.ArgumentTypeError("frame CSV must include a replicate number and condition")
    pair_id, replicate_text, condition = parts
    if re.fullmatch(r"[A-Za-z0-9._-]{1,80}", pair_id) is None:
        raise argparse.ArgumentTypeError("frame CSV pair_id is invalid")
    try:
        replicate = int(replicate_text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("frame CSV replicate must be an integer") from exc
    if not 1 <= replicate <= 20:
        raise argparse.ArgumentTypeError("frame CSV replicate must be between 1 and 20")
    if condition not in CONDITIONS:
        raise argparse.ArgumentTypeError("frame CSV has an unknown condition")
    return (pair_id, replicate, condition), Path(filename).expanduser()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True, type=Path, help="saved sampler JSON; repeat per run")
    parser.add_argument("--frame-csv", action="append", default=[], type=_parse_frame_csv,
                        help="PAIR_ID:REPLICATE:CONDITION=CSV; repeat per run; never reuse one CSV across runs")
    parser.add_argument("--artifact-root", type=Path,
                        help="read-only FilesystemArtifactStore root used to verify Run/CSV/WPR Artifacts")
    parser.add_argument("--wpr-profile", type=Path,
                        help="expected WPR profile path; defaults to the repository StutterLight.wprp")
    parser.add_argument("--max-etl-verify-bytes", type=int, default=DEFAULT_MAX_ETL_VERIFY_BYTES,
                        help=f"maximum ETL bytes hashed per run (1..{MAX_ETL_VERIFY_BYTES}); never ETL-replayed")
    parser.add_argument("--output", type=Path, help="summary JSON destination; omit for stdout")
    args = parser.parse_args()
    try:
        if len(args.input) > MAX_INPUT_RUNS:
            raise ValueError(f"at most {MAX_INPUT_RUNS} input runs can be analyzed at once")
        documents = []
        total_input_bytes = 0
        for input_path in args.input:
            path = input_path.expanduser()
            remaining_bytes = MAX_TOTAL_SAMPLER_JSON_BYTES - total_input_bytes
            if remaining_bytes <= 0:
                raise ValueError("combined input sampler JSON exceeds the validation size limit")
            try:
                input_info = path.lstat()
            except OSError as exc:
                raise ValueError("an input run could not be sized safely") from exc
            if path.is_symlink() or not path.is_file():
                raise ValueError("input sampler path must be a regular non-symlink file")
            size = input_info.st_size
            if size > remaining_bytes:
                raise ValueError("combined input sampler JSON exceeds the validation size limit")
            documents.append(load_run(path, maximum_bytes=min(MAX_SAMPLER_JSON_BYTES, remaining_bytes)))
            if path.is_symlink() or path.lstat().st_size != size:
                raise ValueError("input sampler JSON changed while the run set was being loaded")
            total_input_bytes += size
        frame_csvs = dict(args.frame_csv)
        if len(frame_csvs) != len(args.frame_csv):
            raise ValueError("a frame CSV mapping is duplicated")
        if not 1 <= args.max_etl_verify_bytes <= MAX_ETL_VERIFY_BYTES:
            raise ValueError(f"--max-etl-verify-bytes must be between 1 and {MAX_ETL_VERIFY_BYTES}")
        result = analyze_runs(
            documents,
            frame_csvs,
            artifact_root=args.artifact_root.expanduser() if args.artifact_root else None,
            wpr_profile=args.wpr_profile.expanduser() if args.wpr_profile else None,
            max_etl_verify_bytes=args.max_etl_verify_bytes,
        )
        encoded = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    except (OSError, TypeError, ValueError) as exc:
        message = str(exc) if str(exc) else "invalid benchmark input"
        print(f"capture overhead analysis failed: {message}", file=sys.stderr)
        return 1
    if args.output is None:
        print(encoded)
    else:
        output = args.output.expanduser()
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded)
                stream.write("\n")
        except (OSError, UnicodeError) as exc:
            print("capture overhead summary could not be written", file=sys.stderr)
            return 1
        print("capture overhead summary written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
