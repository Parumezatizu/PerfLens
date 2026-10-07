"""Post-capture ETW normalization and deliberately cautious correlation.

The adapter consumes the existing TraceProcessing JSONL export. It does not
parse ETL or import TraceProcessing-specific types into the analysis layer.
"""

from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
import uuid
from bisect import bisect_left
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from .clock_sync import ClockAlignment, ClockSyncError, parse_utc_timestamp_ns
from .stutter_detector import StutterCandidate


_SOURCE_FILES: dict[str, tuple[str, ...]] = {
    "cpu_sample": ("cpu_samples.jsonl.gz",),
    "disk_io": ("disk_io.jsonl.gz",),
    "hard_fault": ("hard_faults.jsonl.gz",),
    "dpc_isr": ("dpc_isr.jsonl.gz",),
    "memory": ("memory_utilization.jsonl.gz",),
}
_MAX_ROW_BYTES = 1024 * 1024
_TRACE_COVERAGE_STATUSES = frozenset({"complete", "partial", "unknown"})
_TRACE_LOSS_STATUSES = frozenset({"verified_zero", "loss_detected", "unknown"})


@dataclass(frozen=True, slots=True)
class EtwNormalizedRecord:
    """A source-neutral ETW observation with timestamps mapped to UTC."""

    category: str
    timestamp_utc_ns: int
    start_utc_ns: int | None = None
    duration_ns: int | None = None
    process_id: int | None = None
    metrics: Mapping[str, int | float | str | bool | None] | None = None
    source: str = "etw"
    schema_version: int = 1
    source_artifact_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class EtwNormalizationQuality:
    status: str
    files_seen: tuple[str, ...]
    missing_sources: tuple[str, ...]
    records_written: int
    malformed_rows: int
    error: str | None = None
    available_categories: tuple[str, ...] = ()
    source_artifact_sha256: str | None = None
    empty_categories: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EtwExtractionResult:
    status: str
    output_directory: str | None
    returncode: int | None
    elapsed_ms: float | None
    stdout: str = ""
    stderr: str = ""


@dataclass(frozen=True, slots=True)
class CorrelatedCandidate:
    sequence: int
    timestamp_utc_ns: int | None
    frame_time_ms: float
    status: str
    observation: Mapping[str, int | float]
    supporting_evidence: tuple[str, ...]
    counter_evidence: tuple[str, ...]
    confidence: str
    unavailable_data: tuple[str, ...]
    limitation: str = "Temporal correlation alone does not prove causality."


@dataclass(frozen=True, slots=True)
class CorrelationReport:
    status: str
    pre_window_ms: int
    post_window_ms: int
    candidates: tuple[CorrelatedCandidate, ...]
    limitations: tuple[str, ...]


class TraceProcessingAdapter:
    """Invoke the existing Windows extractor when a built component is present."""

    def __init__(self, executable_path: str | Path | None = None) -> None:
        self.executable_path = Path(executable_path) if executable_path is not None else self._default_executable()

    @staticmethod
    def _default_executable() -> Path:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent / "perflens" / "components" / "wpr" / "WprEtlExtractor.exe"
        repository_root = Path(__file__).resolve().parents[2]
        return repository_root / "tools" / "wpr_etl" / "windows" / "publish" / "win-x64" / "WprEtlExtractor.exe"

    @property
    def available(self) -> bool:
        return sys.platform == "win32" and self.executable_path.is_file()

    def extract(
        self,
        etl_path: str | Path,
        output_directory: str | Path,
        *,
        target_executable: str,
        timeout_seconds: float = 1800.0,
    ) -> EtwExtractionResult:
        if sys.platform != "win32":
            return EtwExtractionResult("platform_unavailable", None, None, None)
        if not self.executable_path.is_file():
            return EtwExtractionResult("extractor_unavailable", None, None, None)
        trace = Path(etl_path).expanduser().resolve()
        destination = Path(output_directory).expanduser().resolve()
        if not trace.is_file() or trace.is_symlink():
            return EtwExtractionResult("etl_unavailable", None, None, None)
        if destination.exists() and (destination.is_symlink() or not destination.is_dir() or any(destination.iterdir())):
            return EtwExtractionResult("output_not_empty", None, None, None)
        destination.mkdir(parents=True, exist_ok=True)
        import time

        started = time.monotonic()
        try:
            completed = subprocess.run(
                [str(self.executable_path), str(trace), str(destination), "--target-exe", target_executable],
                shell=False,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return EtwExtractionResult("timeout", str(destination), None, (time.monotonic() - started) * 1000)
        except (OSError, subprocess.SubprocessError) as exc:
            return EtwExtractionResult(type(exc).__name__.casefold(), str(destination), None, (time.monotonic() - started) * 1000)
        elapsed = (time.monotonic() - started) * 1000
        status = "extracted" if completed.returncode == 0 else "extract_failed"
        return EtwExtractionResult(
            status,
            str(destination),
            completed.returncode,
            elapsed,
            _bounded(completed.stdout),
            _bounded(completed.stderr),
        )


class EtwNormalizer:
    """Normalize the extractor's compressed JSONL files into UTC observations."""

    def normalize(
        self,
        raw_directory: str | Path,
        output_path: str | Path,
        *,
        source_artifact_sha256: str | None = None,
    ) -> EtwNormalizationQuality:
        raw_root = Path(raw_directory).expanduser().resolve()
        output = Path(output_path).expanduser().resolve()
        if not raw_root.is_dir() or raw_root.is_symlink():
            return EtwNormalizationQuality("raw_export_unavailable", (), tuple(_SOURCE_FILES), 0, 0)
        if output.exists() or output.is_symlink():
            return EtwNormalizationQuality("output_exists", (), tuple(_SOURCE_FILES), 0, 0)
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_name(f".{output.name}.{uuid.uuid4().hex}.tmp")
        seen: list[str] = []
        malformed = 0
        records = 0
        available_categories: set[str] = set()
        empty_categories: list[str] = []
        try:
            with temporary.open("x", encoding="utf-8", newline="\n") as destination:
                for category, filenames in _SOURCE_FILES.items():
                    source = next((raw_root / name for name in filenames if (raw_root / name).is_file()), None)
                    if source is None:
                        continue
                    seen.append(source.name)
                    category_records = 0
                    try:
                        with gzip.open(source, "rt", encoding="utf-8", errors="strict", newline="") as stream:
                            for line in stream:
                                if len(line) > _MAX_ROW_BYTES:
                                    malformed += 1
                                    continue
                                try:
                                    row = json.loads(line)
                                    record = replace(
                                        _normalize_record(category, row),
                                        source_artifact_sha256=source_artifact_sha256,
                                    )
                                except (json.JSONDecodeError, UnicodeError, TypeError, ValueError, ClockSyncError):
                                    malformed += 1
                                    continue
                                destination.write(json.dumps(asdict(record), ensure_ascii=False, separators=(",", ":"), allow_nan=False))
                                destination.write("\n")
                                records += 1
                                category_records += 1
                    except (OSError, EOFError, UnicodeError):
                        malformed += 1
                    if category_records:
                        available_categories.add(category)
                    else:
                        # TraceProcessing creates output files even when no
                        # provider event was present. Treat empty outputs as
                        # unavailable evidence instead of proven zero activity.
                        empty_categories.append(category)
                destination.flush()
                os.fsync(destination.fileno())
            os.replace(temporary, output)
        except (OSError, ValueError, TypeError):
            temporary.unlink(missing_ok=True)
            return EtwNormalizationQuality(
                "normalization_failed", tuple(seen), tuple(_SOURCE_FILES), records, malformed,
                source_artifact_sha256=source_artifact_sha256,
            )
        missing = tuple(category for category in _SOURCE_FILES if category not in available_categories)
        if not seen:
            status = "empty_trace_output"
        elif malformed or empty_categories:
            status = "partial"
        else:
            status = "available"
        categories = tuple(category for category in _SOURCE_FILES if category in available_categories)
        return EtwNormalizationQuality(
            status, tuple(seen), missing, records, malformed, None, categories,
            source_artifact_sha256, tuple(empty_categories),
        )


def source_categories_from_files(files_seen: Iterable[str]) -> tuple[str, ...]:
    names = frozenset(files_seen)
    return tuple(category for category, filenames in _SOURCE_FILES.items() if any(name in names for name in filenames))


def iter_normalized_records(path: str | Path) -> Iterator[EtwNormalizedRecord]:
    """Read normalized records one line at a time after capture has stopped."""

    with Path(path).open("r", encoding="utf-8") as stream:
        for line in stream:
            if len(line) > _MAX_ROW_BYTES:
                continue
            try:
                value = json.loads(line)
                yield EtwNormalizedRecord(**value)
            except (json.JSONDecodeError, TypeError, ValueError):
                continue


def correlate_stutter_candidates(
    candidates: Iterable[StutterCandidate],
    records: Iterable[EtwNormalizedRecord],
    alignment: ClockAlignment,
    *,
    pre_window_ms: int = 250,
    post_window_ms: int = 250,
    available_categories: Iterable[str] = tuple(_SOURCE_FILES),
    source_status: str = "available",
    capture_start_utc_ns: int | None = None,
    capture_stop_utc_ns: int | None = None,
    trace_coverage_status: str = "unknown",
    trace_loss_status: str = "unknown",
) -> CorrelationReport:
    """Compare captured ETW observations around each candidate, without causality claims."""

    candidates = tuple(candidates)
    available = frozenset(available_categories)
    if isinstance(pre_window_ms, bool) or not isinstance(pre_window_ms, int) or pre_window_ms < 0:
        raise ValueError("pre_window_msは0以上の整数である必要があります")
    if isinstance(post_window_ms, bool) or not isinstance(post_window_ms, int) or post_window_ms < 0:
        raise ValueError("post_window_msは0以上の整数である必要があります")
    if trace_coverage_status not in _TRACE_COVERAGE_STATUSES:
        raise ValueError("trace_coverage_statusはcomplete、partial、unknownのいずれかである必要があります")
    if trace_loss_status not in _TRACE_LOSS_STATUSES:
        raise ValueError("trace_loss_statusはverified_zero、loss_detected、unknownのいずれかである必要があります")
    if not alignment.valid:
        return CorrelationReport("insufficient_synchronization", pre_window_ms, post_window_ms, (), (alignment.reason or "Clock synchronization is unavailable.",))
    if source_status not in {"available", "partial"}:
        return CorrelationReport("source_unavailable", pre_window_ms, post_window_ms, (), (f"ETW normalization status: {source_status}.",))
    if (capture_start_utc_ns is None) != (capture_stop_utc_ns is None):
        return CorrelationReport("insufficient_trace_bounds", pre_window_ms, post_window_ms, (),
                                 ("Both ETW capture start and stop bounds are required.",))
    if capture_start_utc_ns is not None and (
        isinstance(capture_start_utc_ns, bool) or not isinstance(capture_start_utc_ns, int)
        or isinstance(capture_stop_utc_ns, bool) or not isinstance(capture_stop_utc_ns, int)
        or capture_start_utc_ns < 0 or capture_stop_utc_ns < capture_start_utc_ns
    ):
        return CorrelationReport("insufficient_trace_bounds", pre_window_ms, post_window_ms, (),
                                 ("ETW capture bounds are invalid.",))

    row_type = tuple[int, int, int | None, int | None, int | None]
    indexed: dict[str, list[row_type]] = {category: [] for category in _SOURCE_FILES}
    for record in records:
        if not isinstance(record, EtwNormalizedRecord) or record.category not in indexed:
            continue
        start_ns = record.start_utc_ns if record.start_utc_ns is not None else record.timestamp_utc_ns
        stop_ns = start_ns + (record.duration_ns or 0)
        service_time = _optional_int((record.metrics or {}).get("service_time_ns"))
        indexed[record.category].append((start_ns, stop_ns, record.process_id, record.duration_ns, service_time))
    indexes: dict[str, tuple[list[row_type], list[int], list[int]]] = {}
    for values in indexed.values():
        values.sort(key=lambda item: item[0])
    for category, values in indexed.items():
        starts = [row[0] for row in values]
        prefix_max_stop: list[int] = []
        maximum = -1
        for _start, stop, _pid, _duration, _service in values:
            maximum = max(maximum, stop)
            prefix_max_stop.append(maximum)
        indexes[category] = values, starts, prefix_max_stop

    valid_times: list[tuple[StutterCandidate, int]] = []
    for candidate in candidates:
        try:
            valid_times.append((candidate, alignment.map_ticks(candidate.qpc_ticks)))
        except ClockSyncError:
            continue
    if not valid_times:
        return CorrelationReport("no_candidates", pre_window_ms, post_window_ms, (), ("No candidate could be mapped to the ETW UTC clock.",))
    if capture_start_utc_ns is None or capture_stop_utc_ns is None:
        quality_limitations = _trace_quality_limitations(trace_coverage_status, trace_loss_status, source_status)
        reports = tuple(
            CorrelatedCandidate(
                candidate.sequence, event_ns, candidate.frame_time_ms,
                "trace_bounds_unavailable", {}, (), (), "unknown",
                tuple(dict.fromkeys((
                    *_unavailable(available),
                    "ETW capture start/stop bounds are unavailable.",
                    *quality_limitations,
                ))),
            )
            for candidate, event_ns in valid_times
        )
        return CorrelationReport("insufficient_trace_bounds", pre_window_ms, post_window_ms, reports,
                                 (
                                     "ETW coverage cannot be inferred from the first and last exported events.",
                                     *quality_limitations,
                                 ))
    trace_start, trace_stop = capture_start_utc_ns, capture_stop_utc_ns
    quality_limitations = _trace_quality_limitations(trace_coverage_status, trace_loss_status, source_status)
    absence_evidence_allowed = (
        source_status == "available"
        and trace_coverage_status == "complete"
        and trace_loss_status == "verified_zero"
    )
    pre_ns = pre_window_ms * 1_000_000
    post_ns = post_window_ms * 1_000_000
    reports: list[CorrelatedCandidate] = []
    for category, values in indexed.items():
        indexed[category] = [
            (max(start, trace_start), min(stop, trace_stop), pid, duration, service)
            for start, stop, pid, duration, service in values
            if stop >= trace_start and start <= trace_stop
        ]
    for category, values in indexed.items():
        values.sort(key=lambda item: item[0])
    for category, values in indexed.items():
        indexes[category] = values, [row[0] for row in values], _prefix_max_stops(values)
    for candidate, event_ns in valid_times:
        left, right = event_ns - pre_ns, event_ns + post_ns
        if right < trace_start or left > trace_stop:
            reports.append(CorrelatedCandidate(candidate.sequence, event_ns, candidate.frame_time_ms, "outside_trace_window", {}, (), (), "unknown", _unavailable(available)))
            continue
        observation: dict[str, int | float] = {}
        unavailable = list(_unavailable(available))
        unavailable.extend(quality_limitations)
        partial_window = left < trace_start or right > trace_stop
        if partial_window:
            unavailable.append("The ETW trace does not cover the complete before/after correlation window.")
        support: list[str] = []
        counter: list[str] = []
        event_counts: dict[str, int] = {}
        during_stop = min(right, event_ns + round(candidate.frame_time_ms * 1_000_000))
        segments = (
            ("before", left, event_ns),
            ("during_frame", event_ns, during_stop),
            ("after", during_stop, right),
        )
        corroborating_categories = 0
        for category in _SOURCE_FILES:
            values, starts, prefix_max_stop = indexes[category]
            matching = _overlapping(values, starts, prefix_max_stop, left, right)
            event_counts[category] = len(matching)
            observation[f"{category}_count"] = len(matching)
            segment_matches: dict[str, list[row_type]] = {}
            for segment, segment_start, segment_stop in segments:
                matched = (
                    _overlapping(values, starts, prefix_max_stop, segment_start, segment_stop)
                    if segment_stop >= segment_start else []
                )
                segment_matches[segment] = matched
                observation[f"{category}_{segment}_count"] = len(matched)
            if category not in available:
                continue
            if not matching and absence_evidence_allowed and not partial_window:
                counter.append(f"No {category.replace('_', ' ')} observation overlapped the correlation window.")
            if category == "disk_io":
                slow_by_segment = {
                    segment: sum((service or 0) >= 5_000_000 for _start, _stop, _pid, _duration, service in matched)
                    for segment, matched in segment_matches.items()
                }
                slow = sum(slow_by_segment.values())
                observation["disk_io_over_5ms_count"] = slow
                for segment, count in slow_by_segment.items():
                    observation[f"disk_io_over_5ms_{segment}_count"] = count
                if slow_by_segment["before"] + slow_by_segment["during_frame"]:
                    support.append(f"{slow_by_segment['before'] + slow_by_segment['during_frame']} disk I/O operation(s) lasted at least 5 ms before or during the candidate frame.")
                    corroborating_categories += 1
            elif category == "hard_fault":
                relevant = len(segment_matches["before"]) + len(segment_matches["during_frame"])
                if relevant:
                    support.append(f"{relevant} hard fault(s) occurred before or during the candidate frame.")
                    corroborating_categories += 1
            elif category == "dpc_isr":
                total_duration = sum(max(0, min(stop, right) - max(start, left)) for start, stop, _pid, _duration, _service in matching)
                observation["dpc_isr_overlap_ms"] = total_duration / 1_000_000
                relevant_overlap = 0
                for segment, segment_start, segment_stop in segments:
                    duration_ns = sum(
                        max(0, min(stop, segment_stop) - max(start, segment_start))
                        for start, stop, _pid, _duration, _service in segment_matches[segment]
                    ) if segment_stop >= segment_start else 0
                    observation[f"dpc_isr_{segment}_overlap_ms"] = duration_ns / 1_000_000
                    if segment in {"before", "during_frame"}:
                        relevant_overlap += duration_ns
                if total_duration >= 5_000_000:
                    support.append(f"DPC/ISR intervals overlapped {total_duration / 1_000_000:.2f} ms of the window.")
                if relevant_overlap >= 5_000_000:
                    corroborating_categories += 1
            elif category == "cpu_sample":
                for segment, matched in segment_matches.items():
                    count = sum(1 for _start, _stop, pid, _duration, _service in matched if pid == candidate.process_id)
                    observation[f"target_cpu_sample_{segment}_count"] = count
        confidence = (
            "medium" if corroborating_categories >= 2 and absence_evidence_allowed
            else "low" if corroborating_categories else "unknown"
        )
        candidate_status = "partial_window" if partial_window else (
            "correlated" if absence_evidence_allowed else _unverified_quality_status(
                trace_coverage_status, trace_loss_status, source_status
            )
        )
        reports.append(CorrelatedCandidate(
            candidate.sequence, event_ns, candidate.frame_time_ms,
            candidate_status, observation,
            tuple(support), tuple(counter), confidence, tuple(unavailable),
        ))
    report_status = "partial" if source_status == "partial" or not absence_evidence_allowed else "available"
    limitations = (
        "Temporal proximity is supporting evidence only; it does not establish root cause.",
        *quality_limitations,
    )
    return CorrelationReport(report_status, pre_window_ms, post_window_ms, tuple(reports), limitations)


def _trace_quality_limitations(coverage_status: str, loss_status: str, source_status: str) -> tuple[str, ...]:
    limitations: list[str] = []
    if coverage_status == "partial":
        limitations.append("The retained ETL is known to cover only part of the capture interval; absence is not counter-evidence.")
    elif coverage_status == "unknown":
        limitations.append("The retained ETL time range is unknown; absence is not counter-evidence.")
    if loss_status == "loss_detected":
        limitations.append("WPR reported lost events or buffers; absence is not counter-evidence.")
    elif loss_status == "unknown":
        limitations.append("WPR event and buffer loss could not both be verified as zero; absence is not counter-evidence.")
    if source_status == "partial":
        limitations.append("ETW normalization is partial; missing observations are not counter-evidence.")
    return tuple(limitations)


def _unverified_quality_status(coverage_status: str, loss_status: str, source_status: str) -> str:
    if coverage_status != "complete":
        return "coverage_unverified"
    if loss_status == "loss_detected":
        return "trace_loss_detected"
    if source_status == "partial":
        return "normalization_partial"
    return "trace_loss_unverified"


def _normalize_record(category: str, row: object) -> EtwNormalizedRecord:
    if not isinstance(row, dict):
        raise TypeError("JSONL row must be an object")
    timestamp_key = {
        "cpu_sample": "timestamp_utc",
        "disk_io": "complete_utc",
        "hard_fault": "timestamp_utc",
        "dpc_isr": "start_utc",
        "memory": "timestamp_utc",
    }[category]
    timestamp = parse_utc_timestamp_ns(row.get(timestamp_key))
    start = timestamp
    duration = _optional_int(row.get("io_time_ns") or row.get("duration_ns"))
    if category == "disk_io":
        initialize = row.get("initialize_utc")
        if isinstance(initialize, str):
            start = parse_utc_timestamp_ns(initialize)
        duration = _optional_int(row.get("io_time_ns")) or duration
    elif category == "dpc_isr":
        stop_text = row.get("stop_utc")
        if isinstance(stop_text, str):
            stop_ns = parse_utc_timestamp_ns(stop_text)
            duration = max(0, stop_ns - timestamp)
    elif category == "cpu_sample":
        duration = _optional_int(row.get("weight_ns"))
    pid = _optional_int(row.get("process_id"))
    metrics: dict[str, int | float | str | bool | None] = {}
    for key in ("service_time_ns", "io_time_ns", "size_bytes", "is_isr", "is_dpc", "commit_bytes", "free_bytes"):
        value = row.get(key)
        if isinstance(value, (int, float, str, bool)) or value is None:
            metrics[key] = value
    return EtwNormalizedRecord(category, timestamp, start, duration, pid, metrics)


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _overlapping(
    rows: list[tuple[int, int, int | None, int | None, int | None]],
    starts: list[int],
    prefix_max_stop: list[int],
    start_ns: int,
    stop_ns: int,
) -> list[tuple[int, int, int | None, int | None, int | None]]:
    first = bisect_left(prefix_max_stop, start_ns)
    last = bisect_left(starts, stop_ns + 1)
    result = []
    for row in rows[first:last]:
        if row[1] >= start_ns:
            result.append(row)
    return result


def _prefix_max_stops(values: list[tuple[int, int, int | None, int | None, int | None]]) -> list[int]:
    maximum = -1
    result: list[int] = []
    for _start, stop, _pid, _duration, _service in values:
        maximum = max(maximum, stop)
        result.append(maximum)
    return result


def _unavailable(available: frozenset[str]) -> tuple[str, ...]:
    return tuple(f"{category} data was not present in the ETW export." for category in _SOURCE_FILES if category not in available)


def _bounded(value: object) -> str:
    return value[:4096] if isinstance(value, str) else ""


__all__ = [
    "CorrelatedCandidate",
    "CorrelationReport",
    "EtwNormalizedRecord",
    "EtwNormalizationQuality",
    "EtwNormalizer",
    "EtwExtractionResult",
    "TraceProcessingAdapter",
    "correlate_stutter_candidates",
    "iter_normalized_records",
    "source_categories_from_files",
]
