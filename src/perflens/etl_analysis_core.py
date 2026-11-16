#!/usr/bin/env python3
"""Deterministic analysis of WprEtlExtractor JSONL exports.

All event times and durations are trace-relative nanoseconds in the raw export.
The analyzer emits candidate stalls only: without a simultaneous PresentMon
capture, it cannot establish that an ETW interval caused a presented-frame hitch.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import gzip
import heapq
import json
import math
import shutil
import sqlite3
import statistics
import sys
import tempfile
from contextlib import contextmanager
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence


NS_PER_MS = 1_000_000
NS_PER_SECOND = 1_000_000_000
CORRELATION_NS = 250 * NS_PER_MS
MIN_CPU_COVERAGE_PERCENT = 80.0
OUTPUT_FILES = (
    "timeline.csv",
    "events.csv",
    "cause_summary.csv",
    "event_windows.csv",
    "report.md",
)
EVENT_COLUMNS = (
    "timestamp",
    "duration",
    "severity",
    "category",
    "process",
    "thread_id",
    "cpu_usage",
    "system_cpu_usage",
    "thread_cpu_time_ms",
    "thread_cpu_usage_lcpu_percent",
    "context_switch_count",
    "ready_event_count",
    "waiting_count",
    "ready_time",
    "io_type",
    "io_time",
    "service_time",
    "path",
    "hard_fault_count",
    "notes",
    "io_size_bytes",
    "physical_disk",
    "queue_depth_at_start",
    "hard_fault_file",
    "driver_modules",
    "event_id",
    "timestamp_rel_ns",
    "start_rel_ns",
    "stop_rel_ns",
    "candidate_types",
    "confidence",
    "evidence_observed",
    "inference",
)
TIMELINE_COLUMNS = (
    "timestamp_rel_ns",
    "timestamp_rel_ms",
    "bin_width_ns",
    "cpu_coverage_ns",
    "coverage_percent",
    "cpu_running_ns",
    "cpu_idle_ns",
    "cpu_usage_percent",
    "cpu_idle_percent",
    "game_running_ns",
    "game_cpu_usage_percent",
    "game_cpu_lcpu_percent",
    "top_thread_id",
    "top_thread_name",
    "top_thread_cpu_percent",
    "target_thread_count",
    "cpu_sample_count",
    "cpu_sample_weight_ms",
    "target_thread_running_ns",
    "target_context_switch_count",
    "switch_out_ready_count",
    "switch_out_waiting_count",
    "switch_out_other_count",
    "ready_event_count",
    "max_ready_latency_ms",
    "io_event_count",
    "io_max_latency_ms",
    "flush_count",
    "hard_fault_count",
    "hard_fault_bytes",
    "dpc_isr_count",
    "dpc_isr_max_ms",
    "commit_bytes",
    "active_in_use_bytes",
    "standby_bytes",
    "modified_bytes",
    "free_bytes",
    "available_approx_bytes",
)
SUMMARY_COLUMNS = (
    "group_type",
    "group",
    "count",
    "rate_per_minute",
    "duration_median_ms",
    "duration_p95_ms",
    "duration_p99_ms",
    "duration_max_ms",
    "share_percent",
)
WINDOW_COLUMNS = (
    "event_id",
    "candidate_timestamp_rel_ns",
    "window_timestamp_rel_ns",
    "offset_ms",
    "game_cpu_usage_percent",
    "game_cpu_lcpu_percent",
    "cpu_usage_percent",
    "cpu_idle_percent",
    "top_thread_id",
    "top_thread_cpu_percent",
    "target_thread_running_ns",
    "target_context_switch_count",
    "switch_out_ready_count",
    "switch_out_waiting_count",
    "switch_out_other_count",
    "max_ready_latency_ms",
    "io_event_count",
    "io_max_latency_ms",
    "flush_count",
    "hard_fault_count",
    "hard_fault_bytes",
    "dpc_isr_count",
    "dpc_isr_max_ms",
    "commit_bytes",
    "available_approx_bytes",
)

CATEGORY_NAMES = {
    "A": "Single-thread CPU bottleneck",
    "B": "Multi-core CPU saturation",
    "C": "Storage flush stall",
    "D": "Paging / hard-fault stall",
    "E": "Asset streaming",
    "F": "Internal synchronization / unknown wait",
    "G": "Driver / DPC / ISR stall",
    "unknown": "Unknown / insufficient evidence",
}


@dataclass
class InputStatus:
    warnings: list[str] = field(default_factory=list)
    files_seen: dict[str, int] = field(default_factory=dict)
    malformed_rows: Counter[str] = field(default_factory=Counter)
    incomplete_files: set[str] = field(default_factory=set)
    missing_files: set[str] = field(default_factory=set)
    empty_files: set[str] = field(default_factory=set)

    def warn(self, message: str) -> None:
        self.warnings.append(message)


@dataclass
class Seed:
    kind: str
    start_ns: int
    stop_ns: int
    thread_id: int | None = None
    io: Mapping[str, Any] | None = None
    detail: str = ""


@dataclass
class Candidate:
    event_id: str
    start_ns: int
    stop_ns: int
    seeds: list[Seed]
    category: str = "unknown"
    confidence: str = "low"
    evidence: list[str] = field(default_factory=list)
    inference: str = "Insufficient correlated evidence to assign a cause."
    correlated_io: list[Mapping[str, Any]] = field(default_factory=list)
    correlated_faults: list[Mapping[str, Any]] = field(default_factory=list)
    correlated_dpc: list[Mapping[str, Any]] = field(default_factory=list)
    correlated_ready: list[Mapping[str, Any]] = field(default_factory=list)
    correlated_game_cpu_drop: bool = False
    correlated_cpu_idle_rise: bool = False
    max_game_cpu: float = 0.0
    mean_game_cpu: float = 0.0
    event_mean_cpu_usage: float = 0.0
    event_mean_cpu_idle: float = 0.0
    max_thread_cpu: float = 0.0
    top_thread_id: int | None = None
    max_ready_ms: float | None = None
    thread_cpu_ns: int = 0
    thread_cpu_usage_lcpu_percent: float = 0.0
    context_switch_count: int = 0
    ready_event_count: int = 0
    waiting_count: int = 0
    max_io_ms: float | None = None
    max_service_ms: float | None = None
    hard_fault_count: int = 0
    hard_fault_bytes: int = 0
    max_dpc_ms: float | None = None
    notes: list[str] = field(default_factory=list)
    correlated_dpc_count: int = 0
    correlated_dpc_modules: tuple[str, ...] = ()
    externalized_seed_kinds: tuple[str, ...] = ()
    externalized_seed_evidence: tuple[str, ...] = ()
    feature_note_runs: tuple[tuple[str, int], ...] = ()

    @property
    def duration_ns(self) -> int:
        return max(0, self.stop_ns - self.start_ns)

    @property
    def timestamp_ns(self) -> int:
        return self.start_ns

    @property
    def severity(self) -> str:
        ms = self.duration_ns / NS_PER_MS
        if ms >= 50:
            return "severe"
        if ms >= 20:
            return "moderate"
        return "light"


# timestamp, thread id, estimated latency, and the compatibility payload when
# the caller asks for the legacy Candidate.correlated_ready details.
ReadyObservation = tuple[int, int, int, Mapping[str, Any] | None]
_READY_INSERT_BATCH_SIZE = 8_192
_READY_SQLITE_CACHE_KIB = 8_192
_READY_SCRATCH_MIN_BYTES = 64 * 1024 * 1024
_READY_SCRATCH_MAX_BYTES = 1024 * 1024 * 1024
_READY_SCRATCH_FACTOR = 8


ANALYSIS_RESULT_SCHEMA_VERSION = 1
ANALYSIS_VERSION = "wpr-etl-analysis/1"
_ANALYSIS_EVIDENCE_CODES = frozenset({
    "cpu_idle_spike",
    "disk_io",
    "dpc_isr",
    "flush_io",
    "game_cpu_drop",
    "hard_fault_burst",
    "pagefile_fault",
    "pagefile_read",
    "ready_latency",
    "thread_one_lcpu",
})


@dataclass(frozen=True, slots=True)
class AnalysisOptions:
    """Options that define the deterministic analysis window."""

    exclude_edge_seconds: float = 0.0
    require_cpu_bin_context: bool = False


@dataclass(frozen=True, slots=True)
class AnalysisCandidate:
    """Safe candidate summary with no ETW rows, paths, stacks, or free text.

    ``evidence_codes`` is limited to the analyzer's fixed feature-code set;
    it does not expose the internal seeds or their source payloads.
    """

    candidate_id: str
    start_rel_ns: int
    stop_rel_ns: int
    category: str
    confidence: str
    evidence_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AnalysisInputQuality:
    """Input-file quality kept separate from the candidate classifications."""

    files_seen: tuple[tuple[str, int], ...]
    malformed_rows: tuple[tuple[str, int], ...]
    missing_files: tuple[str, ...]
    empty_files: tuple[str, ...]
    incomplete_files: tuple[str, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """Output-directory-free result from analyzing an existing Raw export.

    Candidate timestamps stay in the ETL-relative nanosecond time domain.
    This API reads the supplied Raw export but does not create or write files.
    """

    schema_version: int
    analysis_version: str
    timestamp_basis: str
    options: AnalysisOptions
    candidates: tuple[AnalysisCandidate, ...]
    quality: AnalysisInputQuality


@dataclass(slots=True)
class _ComputedAnalysis:
    """In-memory output context retained only until legacy files are written."""

    result: AnalysisResult
    candidates: list[Candidate]
    input_status: InputStatus
    raw_dir: Path
    metadata: Mapping[str, Any]
    target_name: str
    processes: list[dict[str, Any]]
    timeline: list[dict[str, Any]]
    analysis_timeline: list[dict[str, Any]]
    io_rows: list[dict[str, Any]]
    faults: list[dict[str, Any]]
    dpc_rows: list[dict[str, Any]]
    dpc_summary: _DpcSummary | None
    ready_event_count: int
    ready_long_wait_count: int
    logical_count: int
    bin_width: int
    export_stats: dict[str, int]
    cpu_bins_start_ns: int
    cpu_bins_stop_ns: int
    usable_cpu_bins_start_ns: int
    usable_cpu_bins_stop_ns: int
    observed_start_ns: int
    observed_stop_ns: int
    analysis_start_ns: int
    analysis_stop_ns: int
    candidate_rate_exposure_ns: int
    require_cpu_bin_context: bool


@dataclass(frozen=True, slots=True)
class _DpcSummary:
    count: int
    max_span_ns: int | None
    max_duration_ns: int | None
    longest_kind: str
    longest_module: str
    amd_max_duration_ns: int | None
    count_over_500us: int
    count_over_2ms: int
    count_over_5ms: int


def _summarize_dpc_rows(rows: Sequence[Mapping[str, Any]]) -> _DpcSummary:
    count = 0
    max_span_ns: int | None = None
    max_duration_ns: int | None = None
    longest_kind = ""
    longest_module = ""
    amd_max_duration_ns: int | None = None
    count_over_500us = count_over_2ms = count_over_5ms = 0
    for row in rows:
        duration_ns = int(row.get("_duration_ns", 0))
        span_ns = int(row.get("_stop", 0)) - int(row.get("_start", 0))
        count += 1
        max_span_ns = max(max_span_ns or 0, span_ns)
        if max_duration_ns is None or duration_ns > max_duration_ns:
            max_duration_ns = duration_ns
            longest_kind = _text(row.get("_kind"))
            longest_module = _text(row.get("module"))
        if _text(row.get("module")).lower() == "amdkmdag.sys":
            amd_max_duration_ns = max(amd_max_duration_ns or 0, duration_ns)
        count_over_500us += int(duration_ns >= 500_000)
        count_over_2ms += int(duration_ns >= 2 * NS_PER_MS)
        count_over_5ms += int(duration_ns >= 5 * NS_PER_MS)
    return _DpcSummary(
        count=count,
        max_span_ns=max_span_ns,
        max_duration_ns=max_duration_ns,
        longest_kind=longest_kind,
        longest_module=longest_module,
        amd_max_duration_ns=amd_max_duration_ns,
        count_over_500us=count_over_500us,
        count_over_2ms=count_over_2ms,
        count_over_5ms=count_over_5ms,
    )


class _ReadyObservationStore:
    """Disk-backed observations used only during one compact analysis."""

    def __init__(self, database_path: Path, scratch_limit_bytes: int) -> None:
        self._connection = sqlite3.connect(database_path)
        self._pending: list[tuple[int, int, int | None, int]] = []
        self._ready_sequence = 0
        self._schedule_pending: list[tuple[int, int, int]] = []
        self._schedule_sequence = 0
        self._dpc_pending: list[tuple[int, int, int, str, str, int, str]] = []
        self._dpc_sequence = 0
        self._dpc_count = 0
        self._dpc_max_span_ns: int | None = None
        self._dpc_max_duration_ns: int | None = None
        self._dpc_longest_kind = ""
        self._dpc_longest_module = ""
        self._dpc_amd_max_duration_ns: int | None = None
        self._dpc_count_over_500us = 0
        self._dpc_count_over_2ms = 0
        self._dpc_count_over_5ms = 0
        main_limit_bytes = scratch_limit_bytes * 3 // 4
        temp_limit_bytes = scratch_limit_bytes - main_limit_bytes
        main_page_limit = max(1, main_limit_bytes // 4096)
        temp_page_limit = max(1, temp_limit_bytes // 4096)
        try:
            self._connection.execute("PRAGMA page_size=4096")
            self._connection.execute("PRAGMA temp.page_size=4096")
            self._connection.execute("PRAGMA journal_mode=OFF")
            self._connection.execute("PRAGMA synchronous=OFF")
            self._connection.execute("PRAGMA temp_store=FILE")
            self._connection.execute(f"PRAGMA main.cache_size=-{_READY_SQLITE_CACHE_KIB // 2}")
            self._connection.execute(f"PRAGMA temp.cache_size=-{_READY_SQLITE_CACHE_KIB // 2}")
            self._connection.execute(f"PRAGMA main.max_page_count={main_page_limit}")
            self._connection.execute(f"PRAGMA temp.max_page_count={temp_page_limit}")
            self._connection.execute(
                "CREATE TABLE ready_observations ("
                "timestamp_ns INTEGER NOT NULL, thread_id INTEGER NOT NULL, "
                "latency_ns INTEGER, source_sequence INTEGER NOT NULL)"
            )
            self._connection.execute(
                "CREATE TABLE schedule_starts ("
                "thread_id INTEGER NOT NULL, timestamp_ns INTEGER NOT NULL, "
                "source_sequence INTEGER NOT NULL)"
            )
            self._connection.execute(
                "CREATE TABLE dpc_observations ("
                "start_ns INTEGER NOT NULL, stop_ns INTEGER NOT NULL, "
                "duration_ns INTEGER NOT NULL, kind TEXT NOT NULL, "
                "module TEXT NOT NULL, source_sequence INTEGER NOT NULL, "
                "seed_stop_sort_key TEXT NOT NULL)"
            )
        except BaseException:
            self._connection.close()
            raise

    @staticmethod
    def _check_int64(values: Sequence[int]) -> None:
        if any(value < -(2**63) or value > (2**63 - 1) for value in values):
            raise ValueError("ready observation exceeds SQLite's signed 64-bit integer range")

    def add_ready(self, timestamp_ns: int, thread_id: int, latency_ns: int | None = None) -> None:
        sequence = self._ready_sequence
        check_values = (timestamp_ns, thread_id, sequence)
        if latency_ns is not None:
            check_values += (latency_ns,)
        self._check_int64(check_values)
        self._pending.append((timestamp_ns, thread_id, latency_ns, sequence))
        self._ready_sequence += 1
        if len(self._pending) >= _READY_INSERT_BATCH_SIZE:
            self._flush()

    def add_schedule_start(self, timestamp_ns: int, thread_id: int) -> None:
        sequence = self._schedule_sequence
        self._check_int64((timestamp_ns, thread_id, sequence))
        self._schedule_pending.append((thread_id, timestamp_ns, sequence))
        self._schedule_sequence += 1
        if len(self._schedule_pending) >= _READY_INSERT_BATCH_SIZE:
            self._flush_schedules()

    def _flush(self) -> None:
        if not self._pending:
            return
        self._connection.executemany(
            "INSERT INTO ready_observations VALUES (?, ?, ?, ?)", self._pending,
        )
        self._pending.clear()

    def _flush_schedules(self) -> None:
        if not self._schedule_pending:
            return
        self._connection.executemany(
            "INSERT INTO schedule_starts VALUES (?, ?, ?)", self._schedule_pending,
        )
        self._schedule_pending.clear()

    def add_dpc(self, start_ns: int, stop_ns: int, duration_ns: int, kind: str, module: str) -> None:
        sequence = self._dpc_sequence
        self._check_int64((start_ns, stop_ns, duration_ns, sequence))
        seed_stop_sort_key = f"{max(stop_ns, start_ns + duration_ns):020d}"
        self._dpc_pending.append((
            start_ns, stop_ns, duration_ns, kind, module, sequence, seed_stop_sort_key,
        ))
        self._dpc_sequence += 1
        self._dpc_count += 1
        self._dpc_max_span_ns = max(self._dpc_max_span_ns or 0, stop_ns - start_ns)
        if self._dpc_max_duration_ns is None or duration_ns > self._dpc_max_duration_ns:
            self._dpc_max_duration_ns = duration_ns
            self._dpc_longest_kind = kind
            self._dpc_longest_module = module
        if module.lower() == "amdkmdag.sys":
            self._dpc_amd_max_duration_ns = max(self._dpc_amd_max_duration_ns or 0, duration_ns)
        self._dpc_count_over_500us += int(duration_ns >= 500_000)
        self._dpc_count_over_2ms += int(duration_ns >= 2 * NS_PER_MS)
        self._dpc_count_over_5ms += int(duration_ns >= 5 * NS_PER_MS)
        if len(self._dpc_pending) >= _READY_INSERT_BATCH_SIZE:
            self._flush_dpc()

    def _flush_dpc(self) -> None:
        if not self._dpc_pending:
            return
        self._connection.executemany(
            "INSERT INTO dpc_observations VALUES (?, ?, ?, ?, ?, ?, ?)", self._dpc_pending,
        )
        self._dpc_pending.clear()

    def finalize_schedules(self) -> None:
        self._flush_schedules()
        self._connection.execute(
            "CREATE INDEX schedule_by_thread_time ON schedule_starts("
            "thread_id, timestamp_ns, source_sequence)"
        )

    def finalize_ready(self) -> int:
        self._flush()
        self._connection.execute(
            "UPDATE ready_observations SET latency_ns = ("
            "SELECT schedule_starts.timestamp_ns - ready_observations.timestamp_ns "
            "FROM schedule_starts "
            "WHERE schedule_starts.thread_id = ready_observations.thread_id "
            "AND schedule_starts.timestamp_ns >= ready_observations.timestamp_ns "
            "ORDER BY schedule_starts.timestamp_ns, schedule_starts.source_sequence "
            "LIMIT 1)"
        )
        self._connection.execute(
            "CREATE INDEX ready_by_time ON ready_observations(timestamp_ns, source_sequence)"
        )
        self._connection.execute(
            "CREATE INDEX ready_by_thread_time ON ready_observations("
            "thread_id, timestamp_ns, source_sequence)"
        )
        self._connection.commit()
        row = self._connection.execute(
            "SELECT COUNT(*) FROM ready_observations WHERE latency_ns >= ?",
            (5 * NS_PER_MS,),
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def finalize_dpc(self) -> None:
        self._flush_dpc()
        self._connection.execute(
            "CREATE INDEX dpc_by_start ON dpc_observations("
            "start_ns, seed_stop_sort_key, kind, source_sequence)"
        )

    def iter_dpc(self) -> Iterator[Mapping[str, Any]]:
        cursor = self._connection.execute(
            "SELECT start_ns, stop_ns, duration_ns, kind, module "
            "FROM dpc_observations ORDER BY source_sequence"
        )
        try:
            while rows := cursor.fetchmany(_READY_INSERT_BATCH_SIZE):
                for start_ns, stop_ns, duration_ns, kind, module in rows:
                    yield {
                        "_start": start_ns,
                        "_stop": stop_ns,
                        "_duration_ns": duration_ns,
                        "_kind": kind,
                        "module": module,
                    }
        finally:
            cursor.close()

    def iter_dpc_hitches(self) -> Iterator[Mapping[str, Any]]:
        # Seed clustering sorts by event time later, so the scratch-table row
        # order is not observable and does not need a temporary sort.
        cursor = self._connection.execute(
            "SELECT start_ns, stop_ns, duration_ns, kind, module "
            "FROM dpc_observations WHERE duration_ns >= ? "
            "ORDER BY start_ns, seed_stop_sort_key, kind, source_sequence",
            (2 * NS_PER_MS,),
        )
        try:
            while rows := cursor.fetchmany(_READY_INSERT_BATCH_SIZE):
                for start_ns, stop_ns, duration_ns, kind, module in rows:
                    yield {
                        "_start": start_ns,
                        "_stop": stop_ns,
                        "_duration_ns": duration_ns,
                        "_kind": kind,
                        "module": module,
                    }
        finally:
            cursor.close()

    def dpc_overlap_summary(self, start_ns: int, stop_ns: int) -> tuple[int, int | None, tuple[str, ...]]:
        if self._dpc_max_span_ns is None:
            return 0, None, ()
        minimum, maximum = -(2**63), 2**63 - 1
        if start_ns > maximum or stop_ns < minimum:
            return 0, None, ()
        earliest_start = max(minimum, start_ns - self._dpc_max_span_ns)
        latest_start = min(maximum, stop_ns)
        earliest_stop = max(minimum, start_ns)
        if earliest_start > latest_start:
            return 0, None, ()
        cursor = self._connection.execute(
            "SELECT duration_ns, module FROM dpc_observations "
            "WHERE start_ns >= ? AND start_ns <= ? AND stop_ns >= ?",
            (earliest_start, latest_start, earliest_stop),
        )
        count = 0
        max_duration_ns: int | None = None
        modules: set[str] = set()
        try:
            while rows := cursor.fetchmany(_READY_INSERT_BATCH_SIZE):
                for duration_ns, module in rows:
                    count += 1
                    max_duration_ns = max(max_duration_ns or 0, duration_ns)
                    if module:
                        modules.add(module)
        finally:
            cursor.close()
        return count, max_duration_ns, tuple(sorted(modules))

    def dpc_summary(self) -> _DpcSummary:
        return _DpcSummary(
            count=self._dpc_count,
            max_span_ns=self._dpc_max_span_ns,
            max_duration_ns=self._dpc_max_duration_ns,
            longest_kind=self._dpc_longest_kind,
            longest_module=self._dpc_longest_module,
            amd_max_duration_ns=self._dpc_amd_max_duration_ns,
            count_over_500us=self._dpc_count_over_500us,
            count_over_2ms=self._dpc_count_over_2ms,
            count_over_5ms=self._dpc_count_over_5ms,
        )

    def iter_by_thread(self) -> Iterator[tuple[int, int, int, None]]:
        cursor = self._connection.execute(
            "SELECT timestamp_ns, thread_id, latency_ns "
            "FROM ready_observations "
            "WHERE latency_ns IS NOT NULL "
            "ORDER BY thread_id, timestamp_ns, source_sequence"
        )
        try:
            while rows := cursor.fetchmany(_READY_INSERT_BATCH_SIZE):
                for timestamp_ns, thread_id, latency_ns in rows:
                    yield timestamp_ns, thread_id, latency_ns, None
        finally:
            cursor.close()

    def max_latency_between(self, start_ns: int, stop_ns: int) -> int | None:
        minimum, maximum = -(2**63), 2**63 - 1
        start_ns, stop_ns = max(start_ns, minimum), min(stop_ns, maximum)
        if start_ns > stop_ns:
            return None
        row = self._connection.execute(
            "SELECT MAX(latency_ns) FROM ready_observations "
            "WHERE timestamp_ns >= ? AND timestamp_ns <= ? "
            "AND latency_ns IS NOT NULL",
            (start_ns, stop_ns),
        ).fetchone()
        return row[0] if row is not None else None

    def close(self) -> None:
        self._connection.close()


@contextmanager
def _temporary_ready_observation_store(raw_dir: Path) -> Iterator[_ReadyObservationStore]:
    raw_dir = raw_dir.expanduser().resolve()
    temp_root = Path(tempfile.gettempdir()).expanduser().resolve()
    if temp_root == raw_dir or raw_dir in temp_root.parents:
        raise ValueError("temporary analysis storage must be outside the read-only Raw export")
    raw_bytes = sum(path.stat().st_size for path in raw_dir.iterdir() if path.is_file()) if raw_dir.is_dir() else 0
    scratch_limit_bytes = min(
        _READY_SCRATCH_MAX_BYTES,
        max(_READY_SCRATCH_MIN_BYTES, raw_bytes * _READY_SCRATCH_FACTOR),
    )
    available_bytes = shutil.disk_usage(temp_root).free
    if available_bytes < scratch_limit_bytes:
        raise OSError(
            f"ready-observation analysis needs up to {scratch_limit_bytes} bytes of free scratch space; "
            f"only {available_bytes} bytes are available"
        )
    with tempfile.TemporaryDirectory(prefix="perflens-etl-ready-") as temporary_directory:
        store = _ReadyObservationStore(
            Path(temporary_directory) / "ready-observations.sqlite3",
            scratch_limit_bytes,
        )
        try:
            yield store
        finally:
            store.close()


def _number(value: Any, default: float = 0.0) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def _integer(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _cpu_context_is_covered(
    timeline: Sequence[Mapping[str, Any]],
    start_ns: int,
    stop_ns: int,
    starts: Sequence[int] | None = None,
) -> bool:
    if not timeline or stop_ns <= start_ns:
        return False
    if starts is None:
        starts = [int(row["timestamp_rel_ns"]) for row in timeline]
    index = bisect.bisect_right(starts, start_ns) - 1
    if index < 0:
        return False
    covered_until = start_ns
    while index < len(timeline) and covered_until < stop_ns:
        row = timeline[index]
        row_start = int(row["timestamp_rel_ns"])
        row_stop = int(row["_stop"])
        if row_start > covered_until or _number(row.get("coverage_percent")) < MIN_CPU_COVERAGE_PERCENT:
            return False
        covered_until = min(stop_ns, row_stop)
        index += 1
    return covered_until >= stop_ns


def _cpu_context_exposure_ns(
    timeline: Sequence[Mapping[str, Any]],
    start_ns: int,
    stop_ns: int,
) -> int:
    """Measure candidate-start time whose ±250 ms CPU context is available."""
    exposure_ns = 0
    segment_start: int | None = None
    segment_stop: int | None = None

    def add_segment() -> None:
        nonlocal exposure_ns, segment_start, segment_stop
        if segment_start is None or segment_stop is None:
            return
        eligible_start = max(start_ns, segment_start + CORRELATION_NS)
        eligible_stop = min(stop_ns, segment_stop - CORRELATION_NS)
        exposure_ns += max(0, eligible_stop - eligible_start)

    for row in timeline:
        row_start = int(row["timestamp_rel_ns"])
        row_stop = int(row["_stop"])
        covered = _number(row.get("coverage_percent")) >= MIN_CPU_COVERAGE_PERCENT
        if not covered or (segment_stop is not None and row_start != segment_stop):
            add_segment()
            segment_start = segment_stop = None
        if covered:
            if segment_start is None:
                segment_start = row_start
            segment_stop = row_stop
    add_segment()
    return exposure_ns


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _load_metadata(path: Path, status: InputStatus) -> dict[str, Any]:
    if not path.is_file():
        status.warn("metadata.json is missing; target process IDs and CPU count will be inferred where possible.")
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        status.warn(f"metadata.json could not be parsed ({type(exc).__name__}); defaults are in use.")
        return {}
    if not isinstance(value, dict):
        status.warn("metadata.json root is not an object; defaults are in use.")
        return {}
    return value


def _read_jsonl(path: Path, status: InputStatus, *, required: bool = True) -> Iterator[dict[str, Any]]:
    """Yield valid object rows, continuing past malformed/truncated input."""
    if not path.is_file():
        if required:
            status.warn(f"{path.name} is missing; related evidence will be unavailable.")
        status.files_seen[path.name] = 0
        status.incomplete_files.add(path.name)
        status.missing_files.add(path.name)
        return
    count = 0
    try:
        opener = gzip.open if path.name.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8", errors="replace") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    status.malformed_rows[path.name] += 1
                    continue
                if not isinstance(row, dict):
                    status.malformed_rows[path.name] += 1
                    continue
                count += 1
                yield row
    except (OSError, EOFError, gzip.BadGzipFile, UnicodeError) as exc:
        status.warn(f"{path.name} could not be fully read ({type(exc).__name__}); valid preceding rows were retained.")
        status.incomplete_files.add(path.name)
    status.files_seen[path.name] = count
    if status.malformed_rows[path.name]:
        status.warn(f"{path.name}: skipped {status.malformed_rows[path.name]} malformed row(s).")
        status.incomplete_files.add(path.name)
    elif count == 0 and path.name not in status.incomplete_files:
        # Preserve the existing classifier's file-presence semantics while
        # making an empty export distinguishable in the reusable result API.
        status.empty_files.add(path.name)


def _input_quality(status: InputStatus) -> AnalysisInputQuality:
    return AnalysisInputQuality(
        files_seen=tuple(sorted(status.files_seen.items())),
        malformed_rows=tuple(sorted(
            (name, count) for name, count in status.malformed_rows.items() if count
        )),
        missing_files=tuple(sorted(status.missing_files)),
        empty_files=tuple(sorted(status.empty_files)),
        incomplete_files=tuple(sorted(status.incomplete_files)),
        warnings=tuple(sorted(set(status.warnings))),
    )


def _to_analysis_candidate(candidate: Candidate) -> AnalysisCandidate:
    evidence_codes = {
        seed.kind for seed in candidate.seeds if seed.kind in _ANALYSIS_EVIDENCE_CODES
    }
    evidence_codes.update(
        kind for kind in candidate.externalized_seed_kinds if kind in _ANALYSIS_EVIDENCE_CODES
    )
    if candidate.correlated_game_cpu_drop:
        evidence_codes.add("game_cpu_drop")
    if candidate.correlated_cpu_idle_rise:
        evidence_codes.add("cpu_idle_spike")
    if any(
        row.get("_kind") == "Flush"
        and max(int(row.get("_io_ns", 0)), int(row.get("_service_ns", 0))) > 20 * NS_PER_MS
        for row in candidate.correlated_io
    ):
        evidence_codes.add("flush_io")
    if any(
        _is_pagefile(_text(row.get("path")) + " " + _text(row.get("file_name")))
        for row in candidate.correlated_faults
    ):
        evidence_codes.add("pagefile_fault")
    if any(
        row.get("_kind") == "Read"
        and _is_pagefile(_text(row.get("path")) + " " + _text(row.get("file_name")))
        for row in candidate.correlated_io
    ):
        evidence_codes.add("pagefile_read")
    return AnalysisCandidate(
        candidate_id=candidate.event_id,
        start_rel_ns=candidate.start_ns,
        stop_rel_ns=candidate.stop_ns,
        category=candidate.category,
        confidence=candidate.confidence,
        evidence_codes=tuple(sorted(evidence_codes)),
    )


def _validate_analysis_options(exclude_edge_seconds: float) -> None:
    if not math.isfinite(exclude_edge_seconds) or exclude_edge_seconds < 0:
        raise ValueError("exclude-edge-seconds must be a finite, non-negative number")


def _is_target(row: Mapping[str, Any], target_ids: set[int], target_name: str) -> bool:
    process_id = _integer(row.get("process_id"))
    process_name = _text(row.get("process_name")).lower()
    target_lower = target_name.lower()
    if target_ids and process_id is not None:
        return process_id in target_ids
    return process_name == target_lower or target_lower in process_name


def _load_processes(raw_dir: Path, status: InputStatus) -> list[dict[str, Any]]:
    return list(_read_jsonl(raw_dir / "processes.jsonl", status, required=False))


def _game_path(path: str) -> bool:
    low = path.lower().replace("/", "\\")
    return any(token in low for token in ("wuthering", "wuwa", "client-win64-shipping.exe"))


def _is_pagefile(path: str) -> bool:
    return "pagefile.sys" in path.lower()


def _io_kind(value: Any) -> str:
    kind = _text(value).strip()
    low = kind.lower()
    if "flush" in low:
        return "Flush"
    if "write" in low:
        return "Write"
    if "read" in low:
        return "Read"
    return kind or "Unknown"


def _overlap(a_start: int, a_stop: int, b_start: int, b_stop: int) -> bool:
    return a_start <= b_stop and b_start <= a_stop


class _IntervalOverlapIndex:
    """Answer closed-interval overlap queries using starts and prefix max stops."""

    __slots__ = ("starts", "prefix_max_stops")

    def __init__(self, intervals: Iterable[tuple[int, int]]) -> None:
        ordered = sorted(intervals)
        self.starts: list[int] = []
        self.prefix_max_stops: list[int] = []
        max_stop: int | None = None
        for start, stop in ordered:
            self.starts.append(start)
            max_stop = stop if max_stop is None else max(max_stop, stop)
            self.prefix_max_stops.append(max_stop)

    def overlaps(self, start_ns: int, stop_ns: int) -> bool:
        """Return whether any indexed interval intersects [start_ns, stop_ns]."""
        index = bisect.bisect_right(self.starts, stop_ns) - 1
        return index >= 0 and self.prefix_max_stops[index] >= start_ns


def _intervals(flags: Sequence[bool], starts: Sequence[int], stops: Sequence[int], *, max_gap_bins: int = 0) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []
    active_start: int | None = None
    last_true = -1
    for index, flag in enumerate(flags):
        if flag:
            if active_start is None:
                active_start = index
            last_true = index
        elif active_start is not None and index - last_true > max_gap_bins:
            result.append((starts[active_start], stops[last_true]))
            active_start = None
    if active_start is not None:
        result.append((starts[active_start], stops[last_true]))
    return result


def _build_timeline(
    raw_dir: Path,
    metadata: Mapping[str, Any],
    target_ids: set[int],
    target_name: str,
    status: InputStatus,
    *,
    retain_ready_details: bool,
    ready_store: _ReadyObservationStore | None = None,
) -> tuple[
    list[dict[str, Any]], list[ReadyObservation] | _ReadyObservationStore, int, int,
    list[dict[str, Any]], int, list[dict[str, Any]], list[dict[str, Any]] | _ReadyObservationStore,
    int, dict[str, int], int | None, int | None, int,
]:
    source_bins = list(_read_jsonl(raw_dir / "system_cpu_bins.jsonl.gz", status))
    normalized: dict[int, dict[str, Any]] = {}
    bin_width = _integer(metadata.get("timeline_bin_width_ns")) or 5 * NS_PER_MS
    logical_count = _integer(metadata.get("logical_processor_count")) or 0
    observed_start_ns: int | None = None
    observed_stop_ns: int | None = None

    def observe_time(start_ns: int | None, stop_ns: int | None = None) -> None:
        nonlocal observed_start_ns, observed_stop_ns
        if start_ns is None or start_ns < 0:
            return
        if stop_ns is not None and (stop_ns < 0 or stop_ns < start_ns):
            return
        stop_ns = max(start_ns, stop_ns if stop_ns is not None else start_ns)
        observed_start_ns = start_ns if observed_start_ns is None else min(observed_start_ns, start_ns)
        observed_stop_ns = stop_ns if observed_stop_ns is None else max(observed_stop_ns, stop_ns)

    for row in source_bins:
        start = _integer(row.get("start_rel_ns"))
        if start is None:
            continue
        observe_time(start, _integer(row.get("stop_rel_ns")))
        width = _integer(row.get("bin_width_ns")) or bin_width
        if width > 0:
            bin_width = width
        logical_count = logical_count or (_integer(row.get("logical_processor_count")) or 0)
        coverage = max(0, _integer(row.get("cpu_coverage_ns")) or 0)
        run = max(0, _integer(row.get("cpu_running_ns")) or 0)
        idle = max(0, _integer(row.get("cpu_idle_ns")) or 0)
        game = max(0, _integer(row.get("game_running_ns")) or 0)
        normalized[start] = {
            "timestamp_rel_ns": start,
            "timestamp_rel_ms": _fmt(start / NS_PER_MS),
            "bin_width_ns": width,
            "cpu_coverage_ns": coverage,
            "cpu_running_ns": run,
            "cpu_idle_ns": idle,
            "game_running_ns": game,
            "_stop": _integer(row.get("stop_rel_ns")) or start + width,
            "_thread_ns": {},
            "_ready_count": 0,
            "_ready_max_ns": None,
            "_sample_count": 0,
            "_sample_weight_ns": 0,
            "_switch_count": 0,
            "_switch_ready_count": 0,
            "_switch_waiting_count": 0,
            "_switch_other_count": 0,
            "_io_count": 0,
            "_io_max_ns": None,
            "_flush_count": 0,
            "_fault_count": 0,
            "_fault_bytes": 0,
            "_dpc_count": 0,
            "_dpc_max_ns": None,
        }

    starts = sorted(normalized)
    schedules_by_thread: dict[int, list[int]] = defaultdict(list)
    observed_processors: set[int] = set()
    for row in _read_jsonl(raw_dir / "cpu_scheduling.jsonl.gz", status):
        processor = _integer(row.get("processor"))
        if processor is not None:
            observed_processors.add(processor)
        observe_time(_integer(row.get("start_rel_ns")), _integer(row.get("stop_rel_ns")))
        if not _is_target(row, target_ids, target_name):
            continue
        start = _integer(row.get("start_rel_ns"))
        stop = _integer(row.get("stop_rel_ns"))
        thread_id = _integer(row.get("thread_id"))
        if start is None or stop is None or stop <= start or thread_id is None:
            continue
        thread_name = _text(row.get("thread_name"))
        end_state = _text(row.get("end_state"))
        if ready_store is None:
            schedules_by_thread[thread_id].append(start)
        else:
            ready_store.add_schedule_start(start, thread_id)
        index = max(0, bisect.bisect_right(starts, start) - 1)
        while index < len(starts):
            bin_start = starts[index]
            target_bin = normalized[bin_start]
            bin_stop = target_bin["_stop"]
            if bin_start >= stop:
                break
            overlap_ns = min(stop, bin_stop) - max(start, bin_start)
            if overlap_ns > 0:
                values = target_bin["_thread_ns"]
                values[thread_id] = values.get(thread_id, 0) + overlap_ns
                target_bin.setdefault("_thread_names", {})[thread_id] = thread_name
            index += 1
        if row.get("switch_out_matches_previous", True):
            switch_index = max(0, bisect.bisect_right(starts, stop) - 1) if starts else -1
            if switch_index >= 0 and starts[switch_index] <= stop < normalized[starts[switch_index]]["_stop"]:
                switch_bin = normalized[starts[switch_index]]
                switch_bin["_switch_count"] += 1
                state = end_state.lower()
                if "wait" in state:
                    switch_bin["_switch_waiting_count"] += 1
                elif "ready" in state:
                    switch_bin["_switch_ready_count"] += 1
                else:
                    switch_bin["_switch_other_count"] += 1

    if ready_store is None:
        for times in schedules_by_thread.values():
            times.sort()
    else:
        ready_store.finalize_schedules()

    sample_stats = {"count": 0, "weight_ns": 0, "with_stack": 0}
    for row in _read_jsonl(raw_dir / "cpu_samples.jsonl.gz", status):
        processor = _integer(row.get("processor"))
        if processor is not None:
            observed_processors.add(processor)
        sample_timestamp = _integer(row.get("timestamp_rel_ns"))
        observe_time(sample_timestamp)
        if not _is_target(row, target_ids, target_name):
            continue
        timestamp = sample_timestamp
        if timestamp is None:
            continue
        sample_stats["count"] += 1
        weight = max(0, _integer(row.get("weight_ns")) or 0)
        sample_stats["weight_ns"] += weight
        if row.get("call_stack") or row.get("top_stack_frame"):
            sample_stats["with_stack"] += 1
        index = max(0, bisect.bisect_right(starts, timestamp) - 1) if starts else -1
        if index >= 0 and starts[index] <= timestamp < normalized[starts[index]]["_stop"]:
            normalized[starts[index]]["_sample_count"] += 1
            normalized[starts[index]]["_sample_weight_ns"] += weight

    if not logical_count:
        logical_count = max(observed_processors, default=0) + 1 if observed_processors else 1
        status.warn(f"Logical processor count was inferred as {logical_count}; metadata did not provide it.")
    logical_count = max(logical_count, 1)

    ready: list[ReadyObservation] = []
    ready_event_count = 0
    ready_long_wait_count = 0
    for row in _read_jsonl(raw_dir / "ready_threads.jsonl.gz", status):
        timestamp = _integer(row.get("timestamp_rel_ns"))
        observe_time(timestamp)
        if not _is_target(row, target_ids, target_name):
            continue
        thread_id = _integer(row.get("thread_id"))
        if timestamp is None or thread_id is None:
            continue
        ready_event_count += 1
        if ready_store is None:
            times = schedules_by_thread.get(thread_id, [])
            at = bisect.bisect_left(times, timestamp)
            next_run = times[at] if at < len(times) else None
            latency = next_run - timestamp if next_run is not None and next_run >= timestamp else None
        else:
            ready_store.add_ready(timestamp, thread_id)
            latency = None
        if latency is not None:
            ready_detail = None
            if retain_ready_details:
                ready_detail = dict(row)
                ready_detail["_latency_ns"] = latency
            ready.append((timestamp, thread_id, latency, ready_detail))
            if latency >= 5 * NS_PER_MS:
                ready_long_wait_count += 1
        index = max(0, bisect.bisect_right(starts, timestamp) - 1)
        if starts and starts[index] <= timestamp < normalized[starts[index]]["_stop"]:
            target_bin = normalized[starts[index]]
            target_bin["_ready_count"] += 1
            if latency is not None:
                target_bin["_ready_max_ns"] = max(target_bin["_ready_max_ns"] or 0, latency)
    if ready_store is not None:
        ready_long_wait_count = ready_store.finalize_ready()
        for timestamp, _thread_id, latency, _detail in ready_store.iter_by_thread():
            index = max(0, bisect.bisect_right(starts, timestamp) - 1) if starts else -1
            if index >= 0 and starts[index] <= timestamp < normalized[starts[index]]["_stop"]:
                target_bin = normalized[starts[index]]
                target_bin["_ready_max_ns"] = max(target_bin["_ready_max_ns"] or 0, latency)
        ready_observations: list[ReadyObservation] | _ReadyObservationStore = ready_store
    else:
        ready.sort(key=lambda observation: observation[0])
        ready_observations = ready

    io_rows: list[dict[str, Any]] = []
    unknown_initiation_rows = 0
    for row in _read_jsonl(raw_dir / "disk_io.jsonl.gz", status):
        start = _integer(row.get("initialize_rel_ns"))
        stop = _integer(row.get("complete_rel_ns"))
        observe_time(start, stop)
        if not _is_target(row, target_ids, target_name) and not _game_path(_text(row.get("path"))) and not _is_pagefile(_text(row.get("path"))):
            continue
        if start is None or start <= 0:
            # The extractor records 0 when initiation predates tracing.
            # Measuring from trace origin would fabricate e.g. minute-long
            # durations for kilobyte reads, so these rows are excluded from
            # duration evidence instead of being trusted.
            unknown_initiation_rows += 1
            continue
        io_time = _integer(row.get("io_time_ns"))
        service = _integer(row.get("service_time_ns"))
        if start is None:
            continue
        if io_time is None and stop is not None:
            io_time = max(0, stop - start)
        io_row = dict(row)
        io_row["_start"] = start
        io_row["_stop"] = stop if stop is not None and stop >= start else start + (io_time or 0)
        io_row["_io_ns"] = max(0, io_time or 0)
        io_row["_service_ns"] = max(0, service or 0)
        io_row["_kind"] = _io_kind(row.get("io_type"))
        io_rows.append(io_row)
        index = max(0, bisect.bisect_right(starts, start) - 1) if starts else -1
        while index >= 0 and index < len(starts) and starts[index] <= io_row["_stop"]:
            target_bin = normalized[starts[index]]
            if _overlap(start, io_row["_stop"], starts[index], target_bin["_stop"]):
                target_bin["_io_count"] += 1
                target_bin["_io_max_ns"] = max(target_bin["_io_max_ns"] or 0, io_row["_io_ns"])
                if io_row["_kind"] == "Flush":
                    target_bin["_flush_count"] += 1
            index += 1

    if unknown_initiation_rows:
        status.warn(
            f"disk_io.jsonl.gz: skipped {unknown_initiation_rows} row(s) with unknown "
            "initiation (I/O started before tracing); their durations were not measured."
        )

    faults: list[dict[str, Any]] = []
    for row in _read_jsonl(raw_dir / "hard_faults.jsonl.gz", status):
        timestamp = _integer(row.get("timestamp_rel_ns"))
        io_duration = max(0, _integer(row.get("io_time_ns")) or 0)
        observe_time(timestamp, timestamp + io_duration if timestamp is not None else None)
        if not _is_target(row, target_ids, target_name):
            continue
        if timestamp is None:
            continue
        fault = dict(row)
        fault["_timestamp"] = timestamp
        fault["_io_ns"] = io_duration
        fault["_bytes"] = max(0, _integer(row.get("size_bytes")) or 0)
        faults.append(fault)
        index = max(0, bisect.bisect_right(starts, timestamp) - 1) if starts else -1
        if index >= 0 and starts[index] <= timestamp < normalized[starts[index]]["_stop"]:
            normalized[starts[index]]["_fault_count"] += 1
            normalized[starts[index]]["_fault_bytes"] += fault["_bytes"]

    dpc_rows: list[dict[str, Any]] = []
    invalid_dpc_intervals = 0
    for row in _read_jsonl(raw_dir / "dpc_isr.jsonl.gz", status):
        expanded = [row]
        fragments = row.get("fragments")
        parent_duration = _integer(row.get("duration_ns"))
        if isinstance(fragments, list) and (parent_duration is None or parent_duration <= 0):
            expanded = [item for item in fragments if isinstance(item, dict)] or [row]
        for item in expanded:
            start = _integer(item.get("start_rel_ns"))
            stop = _integer(item.get("stop_rel_ns"))
            duration = _integer(item.get("duration_ns"))
            if duration is None and start is not None and stop is not None:
                duration = stop - start
            if (
                start is None
                or start < 0
                or duration is None
                or duration <= 0
                or (stop is not None and (stop < 0 or stop < start))
            ):
                invalid_dpc_intervals += 1
                continue
            observe_time(start, stop if stop is not None else start + duration)
            activity = dict(item)
            activity["_start"] = start
            activity["_stop"] = max(start, stop if stop is not None else start + duration)
            activity["_duration_ns"] = duration
            activity["_kind"] = _text(item.get("kind")) or "DPC/ISR"
            if ready_store is None:
                dpc_rows.append(activity)
            else:
                ready_store.add_dpc(
                    start,
                    activity["_stop"],
                    duration,
                    activity["_kind"],
                    _text(item.get("module")),
                )
            index = max(0, bisect.bisect_right(starts, start) - 1) if starts else -1
            while index >= 0 and index < len(starts) and starts[index] <= activity["_stop"]:
                target_bin = normalized[starts[index]]
                if _overlap(start, activity["_stop"], starts[index], target_bin["_stop"]):
                    target_bin["_dpc_count"] += 1
                    target_bin["_dpc_max_ns"] = max(target_bin["_dpc_max_ns"] or 0, duration)
                index += 1
    if invalid_dpc_intervals:
        status.warn(
            f"Ignored {invalid_dpc_intervals:,} DPC/ISR interval fragment(s) with invalid relative timestamps or non-positive durations."
        )
    if ready_store is not None:
        ready_store.finalize_dpc()
        dpc_observations: list[dict[str, Any]] | _ReadyObservationStore = ready_store
    else:
        dpc_observations = dpc_rows

    snapshots = list(_read_jsonl(raw_dir / "memory_utilization.jsonl.gz", status))
    snapshot_rows = []
    for row in snapshots:
        timestamp = _integer(row.get("timestamp_rel_ns"))
        if timestamp is not None:
            observe_time(timestamp)
            snapshot_rows.append((timestamp, row))
    snapshot_rows.sort(key=lambda pair: pair[0])

    timeline: list[dict[str, Any]] = []
    snapshot_index = 0
    latest_snapshot: Mapping[str, Any] = {}
    for start in starts:
        item = normalized[start]
        width = item["bin_width_ns"]
        denom = max(1, width * logical_count)
        run_ns = item["cpu_running_ns"]
        idle_ns = item["cpu_idle_ns"]
        game_ns = item["game_running_ns"]
        coverage_ns = item["cpu_coverage_ns"]
        thread_usage = item["_thread_ns"]
        top_thread = max(thread_usage.items(), key=lambda pair: (pair[1], -pair[0])) if thread_usage else (None, 0)
        while snapshot_index < len(snapshot_rows) and snapshot_rows[snapshot_index][0] <= start:
            latest_snapshot = snapshot_rows[snapshot_index][1]
            snapshot_index += 1
        commit = _integer(latest_snapshot.get("commit_bytes"))
        active = _integer(latest_snapshot.get("active_in_use_bytes"))
        standby = _integer(latest_snapshot.get("standby_bytes"))
        modified = _integer(latest_snapshot.get("modified_bytes"))
        free = _integer(latest_snapshot.get("free_bytes"))
        zero = _integer(latest_snapshot.get("zero_bytes"))
        available = sum(value or 0 for value in (standby, free, zero)) if latest_snapshot else None
        timeline.append({
            "timestamp_rel_ns": start,
            "timestamp_rel_ms": _fmt(start / NS_PER_MS),
            "bin_width_ns": width,
            "cpu_coverage_ns": coverage_ns,
            "coverage_percent": _pct(coverage_ns, denom),
            "cpu_running_ns": run_ns,
            "cpu_idle_ns": idle_ns,
            "cpu_usage_percent": _pct(run_ns, denom),
            "cpu_idle_percent": _pct(idle_ns, denom),
            "game_running_ns": game_ns,
            "game_cpu_usage_percent": _pct(game_ns, denom),
            "game_cpu_lcpu_percent": _pct(game_ns, width),
            "top_thread_id": top_thread[0],
            "top_thread_name": item.get("_thread_names", {}).get(top_thread[0], "") if top_thread[0] is not None else "",
            "top_thread_cpu_percent": _pct(top_thread[1], width),
            "target_thread_count": len(thread_usage),
            "cpu_sample_count": item["_sample_count"],
            "cpu_sample_weight_ms": round(item["_sample_weight_ns"] / NS_PER_MS, 6),
            "target_thread_running_ns": sum(thread_usage.values()),
            "target_context_switch_count": item["_switch_count"],
            "switch_out_ready_count": item["_switch_ready_count"],
            "switch_out_waiting_count": item["_switch_waiting_count"],
            "switch_out_other_count": item["_switch_other_count"],
            "ready_event_count": item["_ready_count"],
            "max_ready_latency_ms": _nullable_ms(item["_ready_max_ns"]),
            "io_event_count": item["_io_count"],
            "io_max_latency_ms": _nullable_ms(item["_io_max_ns"]),
            "flush_count": item["_flush_count"],
            "hard_fault_count": item["_fault_count"],
            "hard_fault_bytes": item["_fault_bytes"],
            "dpc_isr_count": item["_dpc_count"],
            "dpc_isr_max_ms": _nullable_ms(item["_dpc_max_ns"]),
            "commit_bytes": commit,
            "active_in_use_bytes": active,
            "standby_bytes": standby,
            "modified_bytes": modified,
            "free_bytes": free,
            "available_approx_bytes": available,
            "_stop": item["_stop"],
            "_thread_ns": thread_usage,
            "_thread_names": item.get("_thread_names", {}),
        })
    thread_stats = {"count": 0, "with_new_thread_stack": 0}
    for row in _read_jsonl(raw_dir / "threads.jsonl.gz", status):
        if not _is_target(row, target_ids, target_name):
            continue
        thread_stats["count"] += 1
        if row.get("new_thread_stack"):
            thread_stats["with_new_thread_stack"] += 1
    sample_stats["threads_count"] = thread_stats["count"]
    sample_stats["threads_with_new_thread_stack"] = thread_stats["with_new_thread_stack"]
    return (
        timeline, ready_observations, ready_event_count, ready_long_wait_count, io_rows,
        logical_count, faults, dpc_observations, bin_width, sample_stats,
        observed_start_ns, observed_stop_ns, invalid_dpc_intervals,
    )


def _fmt(value: float | int | None, places: int = 6) -> str:
    if value is None:
        return ""
    return f"{float(value):.{places}f}"


def _pct(numerator: int | float, denominator: int | float) -> float:
    return round(float(numerator) * 100.0 / max(float(denominator), 1.0), 5)


def _nullable_ms(ns: int | None) -> float | None:
    return round(ns / NS_PER_MS, 6) if ns is not None else None


def _feature_seeds_from_observations(
    timeline: Sequence[Mapping[str, Any]],
    ready: Sequence[ReadyObservation] | _ReadyObservationStore,
    io_rows: Sequence[Mapping[str, Any]],
    faults: Sequence[Mapping[str, Any]],
    dpc_rows: Sequence[Mapping[str, Any]] | _ReadyObservationStore,
    bin_width: int,
) -> list[Seed]:
    seeds: list[Seed] = []
    if timeline:
        starts = [int(row["timestamp_rel_ns"]) for row in timeline]
        stops = [int(row["_stop"]) for row in timeline]
        valid_coverage = [float(row.get("coverage_percent", 0.0)) >= MIN_CPU_COVERAGE_PERCENT for row in timeline]
        game_values = [float(row["game_cpu_usage_percent"]) for row in timeline]
        idle_values = [float(row["cpu_idle_percent"]) for row in timeline]
        prefix_game = [0.0]
        prefix_idle = [0.0]
        prefix_valid = [0]
        for game, idle, valid in zip(game_values, idle_values, valid_coverage):
            prefix_game.append(prefix_game[-1] + (game if valid else 0.0))
            prefix_idle.append(prefix_idle[-1] + (idle if valid else 0.0))
            prefix_valid.append(prefix_valid[-1] + int(valid))

        def mean_in_window(prefix: Sequence[float], values: Sequence[float], start_ns: int, stop_ns: int) -> float | None:
            left = bisect.bisect_left(starts, start_ns)
            right = bisect.bisect_left(starts, stop_ns)
            if right <= left:
                return None
            represented_start = max(start_ns, starts[left])
            represented_stop = min(stop_ns, stops[right - 1])
            if represented_stop - represented_start < (stop_ns - start_ns) * 0.75:
                return None
            valid_count = prefix_valid[right] - prefix_valid[left]
            if valid_count < math.ceil((right - left) * 0.75):
                return None
            return (prefix[right] - prefix[left]) / valid_count

        game_drop_flags = []
        idle_spike_flags = []
        game_baselines: list[float | None] = []
        for index, start in enumerate(starts):
            current_game = mean_in_window(prefix_game, game_values, start - 100 * NS_PER_MS, start + bin_width)
            baseline_game = mean_in_window(prefix_game, game_values, start - 1100 * NS_PER_MS, start - 100 * NS_PER_MS)
            current_idle = mean_in_window(prefix_idle, idle_values, start - 100 * NS_PER_MS, start + bin_width)
            baseline_idle = mean_in_window(prefix_idle, idle_values, start - 350 * NS_PER_MS, start - 100 * NS_PER_MS)
            game_baselines.append(baseline_game)
            game_drop_flags.append(
                current_game is not None and baseline_game is not None
                and baseline_game >= 2.0 and current_game <= baseline_game * 0.50
                and baseline_game - current_game >= 1.5
            )
            idle_spike_flags.append(
                current_idle is not None and baseline_idle is not None
                and current_idle - baseline_idle >= 15.0
            )
        for start, stop in _intervals(game_drop_flags, starts, stops):
            seeds.append(Seed("game_cpu_drop", start, stop, detail="smoothed game CPU fell at least 50% from its preceding baseline"))
        for start, stop in _intervals(idle_spike_flags, starts, stops):
            seeds.append(Seed("cpu_idle_spike", start, stop, detail="smoothed system idle rose at least 15 percentage points"))

        full_cpu_bins: dict[int, list[int]] = defaultdict(list)
        for index, row in enumerate(timeline):
            if float(row.get("coverage_percent", 0.0)) < MIN_CPU_COVERAGE_PERCENT:
                continue
            for thread_id, run_ns in row.get("_thread_ns", {}).items():
                if float(run_ns) / max(bin_width, 1) >= 0.90:
                    full_cpu_bins[int(thread_id)].append(index)
        for thread_id, indexes in sorted(full_cpu_bins.items()):
            if not indexes:
                continue
            first = previous = indexes[0]
            for index in indexes[1:] + [len(timeline) + 1]:
                if index == previous + 1:
                    previous = index
                    continue
                start, stop = starts[first], stops[previous]
                if stop - start >= 20 * NS_PER_MS:
                    seeds.append(Seed("thread_one_lcpu", start, stop, thread_id=thread_id,
                                      detail="thread used at least 90% of one logical CPU in consecutive 5 ms bins"))
                first = previous = index

    def append_ready_seed(thread_id: int, group: tuple[int, int, int, int]) -> None:
        seeds.append(Seed(
            "ready_latency", group[0], group[2], thread_id=thread_id,
            detail=f"{group[3]} ready wait(s) of at least 5 ms; wait is approximated to next schedule-in",
        ))

    if isinstance(ready, _ReadyObservationStore):
        ready_for_seeds: Iterable[ReadyObservation] = ready.iter_by_thread()
    else:
        ready_for_seeds = sorted(ready, key=lambda observation: (observation[1], observation[0]))
    current_thread_id: int | None = None
    ready_group: tuple[int, int, int, int] | None = None
    for timestamp, thread_id, latency, _detail in ready_for_seeds:
        if current_thread_id is not None and thread_id != current_thread_id:
            if ready_group is not None:
                append_ready_seed(current_thread_id, ready_group)
            ready_group = None
        current_thread_id = thread_id
        if latency < 5 * NS_PER_MS:
            continue
        if ready_group is not None and timestamp - ready_group[1] > 25 * NS_PER_MS:
            append_ready_seed(thread_id, ready_group)
            ready_group = None
        if ready_group is None:
            ready_group = (timestamp, timestamp, timestamp + latency, 1)
        else:
            ready_group = (
                ready_group[0], timestamp,
                max(ready_group[2], timestamp + latency), ready_group[3] + 1,
            )
    if current_thread_id is not None and ready_group is not None:
        append_ready_seed(current_thread_id, ready_group)

    for row in io_rows:
        duration = int(row.get("_io_ns", 0))
        service = int(row.get("_service_ns", 0))
        measured = max(duration, service)
        if measured > 20 * NS_PER_MS:
            seeds.append(Seed("disk_io", int(row["_start"]), max(int(row["_stop"]), int(row["_start"]) + duration, int(row["_start"]) + service), io=row,
                              detail=f"{row.get('_kind', 'Unknown')} I/O duration {duration / NS_PER_MS:.3f} ms; disk service {service / NS_PER_MS:.3f} ms"))

    fault_sorted = sorted(faults, key=lambda row: int(row["_timestamp"]))
    group_faults: list[Mapping[str, Any]] = []
    group_start_ns: int | None = None
    for row in fault_sorted:
        timestamp = int(row["_timestamp"])
        if group_faults and group_start_ns is not None and timestamp - group_start_ns > 500 * NS_PER_MS:
            _add_fault_seed(seeds, group_faults)
            group_faults = []
            group_start_ns = None
        if not group_faults:
            group_start_ns = timestamp
        group_faults.append(row)
    if group_faults:
        _add_fault_seed(seeds, group_faults)

    if not isinstance(dpc_rows, _ReadyObservationStore):
        for row in dpc_rows:
            duration = int(row.get("_duration_ns", 0))
            if duration >= 2 * NS_PER_MS:
                seeds.append(Seed(
                    "dpc_isr",
                    int(row["_start"]),
                    max(int(row["_stop"]), int(row["_start"]) + duration),
                    detail=f"{row.get('_kind', 'DPC/ISR')} duration {duration / NS_PER_MS:.3f} ms",
                ))
    return seeds


def _feature_seeds(
    timeline: Sequence[Mapping[str, Any]],
    intervals: Sequence[Mapping[str, Any]],
    ready: Sequence[Mapping[str, Any]],
    io_rows: Sequence[Mapping[str, Any]],
    faults: Sequence[Mapping[str, Any]],
    dpc_rows: Sequence[Mapping[str, Any]] | _ReadyObservationStore,
    bin_width: int,
) -> list[Seed]:
    """Preserve the legacy helper signature exported by tools/wpr_etl/analyze.py."""
    del intervals  # Kept for callers of the previous helper contract.
    observations: list[ReadyObservation] = []
    for row in ready:
        timestamp = _integer(row.get("timestamp_rel_ns"))
        thread_id = _integer(row.get("thread_id"))
        latency = _integer(row.get("_latency_ns"))
        if timestamp is None or thread_id is None or latency is None:
            continue
        observations.append((timestamp, thread_id, latency, row))
    observations.sort(key=lambda observation: observation[0])
    return _feature_seeds_from_observations(
        timeline, observations, io_rows, faults, dpc_rows, bin_width,
    )


def _add_ready_seed(seeds: list[Seed], thread_id: int, rows: Sequence[Mapping[str, Any]]) -> None:
    start = int(rows[0]["timestamp_rel_ns"])
    stop = max(int(row["timestamp_rel_ns"]) + (_integer(row.get("_latency_ns")) or 0) for row in rows)
    seeds.append(Seed("ready_latency", start, stop, thread_id=thread_id,
                      detail=f"{len(rows)} ready wait(s) of at least 5 ms; wait is approximated to next schedule-in"))


def _add_fault_seed(seeds: list[Seed], rows: Sequence[Mapping[str, Any]]) -> None:
    slow = [row for row in rows if int(row.get("_io_ns", 0)) >= 20 * NS_PER_MS]
    if len(rows) < 5 and not slow:
        return
    start = int(rows[0]["_timestamp"])
    stop = max(int(row["_timestamp"]) + int(row.get("_io_ns", 0)) for row in rows)
    size = sum(int(row.get("_bytes", 0)) for row in rows)
    seeds.append(Seed("hard_fault_burst", start, max(stop, start + 1),
                      detail=f"{len(rows)} target-process hard fault(s), {size} bytes; {len(slow)} with I/O latency >=20 ms"))


def _cluster_seeds(
    seeds: Sequence[Seed],
    gap_ns: int = 25 * NS_PER_MS,
    *,
    externalized_dpc_store: _ReadyObservationStore | None = None,
) -> list[Candidate]:
    if not seeds:
        ordered = []
    else:
        ordered = sorted(seeds, key=lambda seed: (seed.start_ns, seed.stop_ns, seed.kind, seed.thread_id or -1))
    if externalized_dpc_store is not None:
        def dpc_seed_stream() -> Iterator[Seed]:
            for row in externalized_dpc_store.iter_dpc_hitches():
                start = int(row["_start"])
                duration = int(row["_duration_ns"])
                yield Seed(
                    "dpc_isr",
                    start,
                    max(int(row["_stop"]), start + duration),
                    detail=f"{row.get('_kind', 'DPC/ISR')} duration {duration / NS_PER_MS:.3f} ms",
                )

        key = lambda seed: (seed.start_ns, seed.stop_ns, seed.kind, seed.thread_id or -1)
        ordered_seeds: Iterable[Seed] = heapq.merge(ordered, dpc_seed_stream(), key=key)
        candidates: list[Candidate] = []
        group_seeds: list[Seed] = []
        group_start: int | None = None
        group_stop = -1
        group_boundary_stop = -1
        group_dpc_evidence: set[str] = set()
        group_dpc_kinds: set[str] = set()
        feature_note_runs: list[tuple[str, int]] = []

        def append_candidate() -> None:
            nonlocal group_seeds, group_start, group_stop, group_boundary_stop
            nonlocal group_dpc_evidence, group_dpc_kinds, feature_note_runs
            if group_start is None:
                return
            index = len(candidates) + 1
            candidates.append(Candidate(
                event_id=f"E{index:06d}",
                start_ns=group_start,
                stop_ns=group_stop,
                seeds=group_seeds,
                externalized_seed_kinds=tuple(sorted(group_dpc_kinds)),
                externalized_seed_evidence=tuple(sorted(group_dpc_evidence)),
                feature_note_runs=tuple(feature_note_runs),
            ))
            group_seeds = []
            group_start = None
            group_stop = -1
            group_boundary_stop = -1
            group_dpc_evidence = set()
            group_dpc_kinds = set()
            feature_note_runs = []

        for seed in ordered_seeds:
            if group_start is not None and seed.start_ns > group_boundary_stop + gap_ns:
                append_candidate()
            if group_start is None:
                group_start = seed.start_ns
                group_stop = seed.stop_ns
            elif seed.stop_ns > group_stop:
                group_stop = max(group_stop, seed.stop_ns)
            # The legacy clusterer initializes its gap boundary to -1. Keep
            # that behavior for negative ETL-relative timestamps while the
            # candidate's reported stop remains the actual maximum seed stop.
            group_boundary_stop = max(group_boundary_stop, seed.stop_ns)
            if feature_note_runs and feature_note_runs[-1][0] == seed.kind:
                previous_kind, previous_count = feature_note_runs[-1]
                feature_note_runs[-1] = (previous_kind, previous_count + 1)
            else:
                feature_note_runs.append((seed.kind, 1))
            if seed.kind == "dpc_isr":
                group_dpc_kinds.add(seed.kind)
                if seed.detail:
                    group_dpc_evidence.add(seed.detail)
            else:
                group_seeds.append(seed)
        append_candidate()
        return candidates

    if not ordered:
        return []
    groups: list[list[Seed]] = []
    current: list[Seed] = []
    current_stop = -1
    for seed in ordered:
        if current and seed.start_ns > current_stop + gap_ns:
            groups.append(current)
            current = []
        current.append(seed)
        current_stop = max(current_stop, seed.stop_ns)
    if current:
        groups.append(current)
    result = []
    for index, group in enumerate(groups, 1):
        result.append(Candidate(
            event_id=f"E{index:06d}",
            start_ns=min(seed.start_ns for seed in group),
            stop_ns=max(seed.stop_ns for seed in group),
            seeds=group,
        ))
    return result


def _correlate(
    candidates: Sequence[Candidate],
    timeline: Sequence[Mapping[str, Any]],
    io_rows: Sequence[Mapping[str, Any]],
    faults: Sequence[Mapping[str, Any]],
    dpc_rows: Sequence[Mapping[str, Any]],
    ready: Sequence[ReadyObservation] | _ReadyObservationStore,
    availability: Mapping[str, bool],
    all_seeds: Sequence[Seed],
    *,
    ready_is_sorted: bool = False,
    retain_ready_details: bool = True,
) -> None:
    times = [int(row["timestamp_rel_ns"]) for row in timeline]
    io_sorted = sorted(io_rows, key=lambda row: int(row["_start"]))
    io_starts = [int(row["_start"]) for row in io_sorted]
    io_prefix_max_stop: list[int] = []
    max_stop = -1
    for row in io_sorted:
        max_stop = max(max_stop, int(row["_stop"]))
        io_prefix_max_stop.append(max_stop)
    fault_sorted = sorted(faults, key=lambda row: int(row["_timestamp"]))
    fault_times = [int(row["_timestamp"]) for row in fault_sorted]
    dpc_store = dpc_rows if isinstance(dpc_rows, _ReadyObservationStore) else None
    if dpc_store is None:
        dpc_sorted = sorted(dpc_rows, key=lambda row: int(row["_start"]))
        dpc_starts = [int(row["_start"]) for row in dpc_sorted]
        dpc_prefix_max_stop: list[int] = []
        max_stop = -1
        for row in dpc_sorted:
            max_stop = max(max_stop, int(row["_stop"]))
            dpc_prefix_max_stop.append(max_stop)
    else:
        dpc_sorted = []
        dpc_starts = []
        dpc_prefix_max_stop = []
    ready_store = ready if isinstance(ready, _ReadyObservationStore) else None
    ready_sorted = (
        None if ready_store is not None
        else ready if ready_is_sorted
        else sorted(ready, key=lambda row: row[0])
    )
    game_cpu_drop_intervals: list[tuple[int, int]] = []
    cpu_idle_spike_intervals: list[tuple[int, int]] = []
    for seed in all_seeds:
        if seed.kind == "game_cpu_drop":
            game_cpu_drop_intervals.append((seed.start_ns, seed.stop_ns))
        elif seed.kind == "cpu_idle_spike":
            cpu_idle_spike_intervals.append((seed.start_ns, seed.stop_ns))
    game_cpu_drop_index = _IntervalOverlapIndex(game_cpu_drop_intervals)
    cpu_idle_spike_index = _IntervalOverlapIndex(cpu_idle_spike_intervals)
    for candidate in candidates:
        win_start = candidate.start_ns - CORRELATION_NS
        win_stop = candidate.stop_ns + CORRELATION_NS
        candidate.correlated_game_cpu_drop = game_cpu_drop_index.overlaps(win_start, win_stop)
        candidate.correlated_cpu_idle_rise = cpu_idle_spike_index.overlaps(win_start, win_stop)
        if candidate.correlated_game_cpu_drop and not any(seed.kind == "game_cpu_drop" for seed in candidate.seeds):
            candidate.evidence.append("A game CPU reduction candidate occurred within the +/-250 ms correlation window.")
        if candidate.correlated_cpu_idle_rise and not any(seed.kind == "cpu_idle_spike" for seed in candidate.seeds):
            candidate.evidence.append("A system CPU idle rise candidate occurred within the +/-250 ms correlation window.")
        left = bisect.bisect_left(times, win_start)
        right = bisect.bisect_right(times, win_stop)
        window_rows = timeline[left:right]
        if window_rows:
            game_values = [_number(row.get("game_cpu_usage_percent")) for row in window_rows]
            candidate.max_game_cpu = max(game_values, default=0.0)
            top_rows = [row for row in window_rows if _number(row.get("top_thread_cpu_percent")) > candidate.max_thread_cpu]
            if top_rows:
                top = max(top_rows, key=lambda row: _number(row.get("top_thread_cpu_percent")))
                candidate.max_thread_cpu = _number(top.get("top_thread_cpu_percent"))
                candidate.top_thread_id = _integer(top.get("top_thread_id"))

        event_left = bisect.bisect_left(times, candidate.start_ns)
        event_right = bisect.bisect_right(times, candidate.stop_ns)
        event_rows = timeline[event_left:event_right]
        if event_rows:
            candidate.mean_game_cpu = statistics.fmean(_number(row.get("game_cpu_usage_percent")) for row in event_rows)
            candidate.event_mean_cpu_usage = statistics.fmean(_number(row.get("cpu_usage_percent")) for row in event_rows)
            candidate.event_mean_cpu_idle = statistics.fmean(_number(row.get("cpu_idle_percent")) for row in event_rows)
            candidate.context_switch_count = sum(_integer(row.get("target_context_switch_count")) or 0 for row in event_rows)
            candidate.ready_event_count = sum(_integer(row.get("ready_event_count")) or 0 for row in event_rows)
            candidate.waiting_count = sum(_integer(row.get("switch_out_waiting_count")) or 0 for row in event_rows)
            selected_thread = next((seed.thread_id for seed in candidate.seeds if seed.thread_id is not None), candidate.top_thread_id)
            if selected_thread is not None:
                candidate.thread_cpu_ns = sum(
                    int(row.get("_thread_ns", {}).get(selected_thread, 0)) for row in event_rows
                )
                if candidate.duration_ns > 0:
                    candidate.thread_cpu_usage_lcpu_percent = min(100.0, candidate.thread_cpu_ns * 100.0 / candidate.duration_ns)

        io_right = bisect.bisect_right(io_starts, win_stop)
        io_left = bisect.bisect_left(io_prefix_max_stop, win_start, 0, io_right)
        candidate.correlated_io = [row for row in io_sorted[io_left:io_right] if int(row["_stop"]) >= win_start]
        fault_left = bisect.bisect_left(fault_times, win_start)
        fault_right = bisect.bisect_right(fault_times, win_stop)
        candidate.correlated_faults = fault_sorted[fault_left:fault_right]
        if dpc_store is not None:
            count, max_duration_ns, modules = dpc_store.dpc_overlap_summary(win_start, win_stop)
            candidate.correlated_dpc = []
            candidate.correlated_dpc_count = count
            candidate.correlated_dpc_modules = modules
            candidate.max_dpc_ms = max_duration_ns / NS_PER_MS if max_duration_ns is not None else None
        else:
            dpc_right = bisect.bisect_right(dpc_starts, win_stop)
            dpc_left = bisect.bisect_left(dpc_prefix_max_stop, win_start, 0, dpc_right)
            candidate.correlated_dpc = [row for row in dpc_sorted[dpc_left:dpc_right] if int(row["_stop"]) >= win_start]
            candidate.correlated_dpc_count = len(candidate.correlated_dpc)
            candidate.correlated_dpc_modules = tuple(sorted({
                _text(row.get("module")) for row in candidate.correlated_dpc if _text(row.get("module"))
            }))
        if ready_store is not None:
            max_ready_ns = ready_store.max_latency_between(win_start, win_stop)
            candidate.correlated_ready = []
            candidate.max_ready_ms = (
                max_ready_ns / NS_PER_MS if max_ready_ns is not None else None
            )
        else:
            assert ready_sorted is not None
            ready_left = bisect.bisect_left(ready_sorted, win_start, key=lambda row: row[0])
            ready_right = bisect.bisect_right(ready_sorted, win_stop, key=lambda row: row[0])
            if retain_ready_details:
                candidate.correlated_ready = [
                    detail
                    for index in range(ready_left, ready_right)
                    if (detail := ready_sorted[index][3]) is not None
                ]
            else:
                candidate.correlated_ready = []
            candidate.max_ready_ms = max(
                (ready_sorted[index][2] / NS_PER_MS for index in range(ready_left, ready_right)),
                default=None,
            )
        candidate.max_io_ms = max((int(row.get("_io_ns", 0)) / NS_PER_MS for row in candidate.correlated_io), default=None)
        candidate.max_service_ms = max((int(row.get("_service_ns", 0)) / NS_PER_MS for row in candidate.correlated_io), default=None)
        candidate.hard_fault_count = len(candidate.correlated_faults)
        candidate.hard_fault_bytes = sum(int(row.get("_bytes", 0)) for row in candidate.correlated_faults)
        if dpc_store is None:
            candidate.max_dpc_ms = max((int(row.get("_duration_ns", 0)) / NS_PER_MS for row in candidate.correlated_dpc), default=None)
        _classify(candidate, event_rows, availability)


def _classify(candidate: Candidate, window_rows: Sequence[Mapping[str, Any]], availability: Mapping[str, bool]) -> None:
    types = {seed.kind for seed in candidate.seeds} | set(candidate.externalized_seed_kinds)
    flags: list[tuple[str, str]] = []
    idle_rise = "cpu_idle_spike" in types or candidate.correlated_cpu_idle_rise
    game_drop = "game_cpu_drop" in types or candidate.correlated_game_cpu_drop
    # Context-window CPU peaks can belong to adjacent activity. A is only
    # supported by a one-LCPU interval that is part of this candidate.
    one_lcpu = "thread_one_lcpu" in types
    high_ready = candidate.max_ready_ms is not None and candidate.max_ready_ms >= 5.0
    high_io = [row for row in candidate.correlated_io if max(int(row.get("_io_ns", 0)), int(row.get("_service_ns", 0))) > 20 * NS_PER_MS]
    flushes = [row for row in high_io if row.get("_kind") == "Flush"]
    page_faults = [row for row in candidate.correlated_faults if _is_pagefile(_text(row.get("path")) + " " + _text(row.get("file_name")))]
    pagefile_reads = [
        row for row in candidate.correlated_io
        if row.get("_kind") == "Read"
        and _is_pagefile(_text(row.get("path")) + " " + _text(row.get("file_name")))
    ]
    game_reads = [row for row in candidate.correlated_io if row.get("_kind") == "Read" and _game_path(_text(row.get("path")))]
    target_faults = len(candidate.correlated_faults)
    slow_faults = [row for row in candidate.correlated_faults if int(row.get("_io_ns", 0)) >= 20 * NS_PER_MS]
    max_dpc = candidate.max_dpc_ms or 0.0
    mean_cpu_usage = candidate.event_mean_cpu_usage
    active_thread_counts = [_integer(row.get("target_thread_count")) or 0 for row in window_rows]
    multi_thread = max(active_thread_counts, default=0) >= 2
    idle_high = idle_rise or candidate.event_mean_cpu_idle >= 70.0
    ready_complete = availability.get("ready_threads.jsonl.gz", False)
    io_complete = availability.get("disk_io.jsonl.gz", False)
    faults_complete = availability.get("hard_faults.jsonl.gz", False)
    dpc_complete = availability.get("dpc_isr.jsonl.gz", False)
    ready_low = ready_complete and (candidate.max_ready_ms is None or candidate.max_ready_ms < 5.0)
    dpc_count = candidate.correlated_dpc_count or len(candidate.correlated_dpc)
    dpc_modules = candidate.correlated_dpc_modules or tuple(sorted({
        _text(row.get("module")) for row in candidate.correlated_dpc if _text(row.get("module"))
    }))

    if one_lcpu and ready_low and io_complete and faults_complete and dpc_complete and not high_io and not candidate.correlated_faults and max_dpc < 2.0:
        flags.append(("A", "A game thread sustained near one logical CPU; long ready waits and competing I/O/fault/DPC evidence were absent in the correlation window."))
    if mean_cpu_usage >= 85.0 and idle_high is False and high_ready and multi_thread:
        flags.append(("B", "System CPU utilization was high across multiple target threads and ready latency was elevated."))
    if flushes and (game_drop or idle_high):
        flags.append(("C", "A flush overlapped game CPU reduction or a system idle rise."))
    if faults_complete and (target_faults >= 5 or slow_faults) and (game_drop or idle_high or high_ready):
        suffix = " including pagefile.sys" if page_faults else ""
        label = "hard-fault burst" if target_faults >= 5 else "slow target-process hard fault"
        flags.append(("D", f"A target-process {label}{suffix} overlapped the candidate window."))
    elif faults_complete and page_faults and (game_drop or idle_high or high_ready):
        flags.append(("D", "A pagefile hard fault overlapped game CPU reduction or system idle increase."))
    elif io_complete and pagefile_reads and (game_drop or idle_high or high_ready):
        flags.append(("D", "A pagefile Read overlapped game CPU reduction, system idle increase, or elevated ready latency."))
    normal_service_reads = [row for row in game_reads if int(row.get("_service_ns", 0)) < 20 * NS_PER_MS]
    if io_complete and len(game_reads) >= 2 and len(normal_service_reads) >= 2 and (game_drop or idle_high):
        flags.append(("E", "A burst of game-path reads with sub-20 ms disk service time overlapped reduced game CPU or increased idle."))
    if dpc_complete and max_dpc >= 2.0 and (game_drop or idle_high):
        flags.append(("G", f"A DPC/ISR interval up to {max_dpc:.3f} ms overlapped this candidate."))
    disk_or_fault = bool(high_io or candidate.correlated_faults or game_reads)
    if (game_drop or idle_high) and candidate.event_mean_cpu_idle >= 50.0 and ready_low and io_complete and faults_complete and dpc_complete and not disk_or_fault and max_dpc < 2.0:
        flags.append(("F", "Game CPU was reduced while system idle was high; no matching long I/O, hard fault, ready delay, or DPC/ISR was observed."))

    codes = sorted({code for code, _ in flags})
    if len(codes) == 1:
        candidate.category = codes[0]
    elif len(codes) > 1:
        candidate.category = "mixed:" + "+".join(codes)
    else:
        candidate.category = "unknown"

    candidate.evidence = sorted({
        *[seed.detail for seed in candidate.seeds if seed.detail],
        *candidate.externalized_seed_evidence,
        *candidate.evidence,
    })
    absent_evidence = [name for name, present in availability.items() if not present]
    if absent_evidence:
        candidate.evidence.append("Unavailable/incomplete inputs: " + ", ".join(sorted(absent_evidence)) + ".")
    if candidate.correlated_io:
        candidate.evidence.append(
            f"Correlated I/O: {len(candidate.correlated_io)} request(s), max IO {candidate.max_io_ms:.3f} ms, max service {candidate.max_service_ms:.3f} ms."
        )
    if candidate.correlated_faults:
        candidate.evidence.append(f"Correlated target hard faults: {candidate.hard_fault_count}, {candidate.hard_fault_bytes} bytes.")
    if dpc_count:
        candidate.evidence.append(f"Correlated DPC/ISR records: {dpc_count}, max {candidate.max_dpc_ms:.3f} ms.")
        candidate.evidence.append("DPC/ISR module(s): " + ", ".join(dpc_modules) + ".")
    candidate.inference = " ".join(text for _, text in flags) if flags else "The measured signals did not meet a category rule; cause remains unknown."
    candidate.notes = [f"feature={seed.kind}" for seed in candidate.seeds]
    if candidate.max_ready_ms is not None:
        candidate.notes.append(f"max estimated ready latency={candidate.max_ready_ms:.3f} ms")
    if candidate.max_io_ms is not None:
        candidate.notes.append(f"max correlated IO={candidate.max_io_ms:.3f} ms")
    if candidate.max_service_ms is not None:
        candidate.notes.append(f"max disk service={candidate.max_service_ms:.3f} ms")
    if candidate.max_dpc_ms is not None:
        candidate.notes.append(f"max DPC/ISR={candidate.max_dpc_ms:.3f} ms")
    direct = bool(candidate.correlated_io or candidate.correlated_faults or candidate.correlated_dpc_count or candidate.correlated_dpc or one_lcpu or high_ready)
    if len(codes) > 1 and direct:
        candidate.confidence = "medium"
    elif len(codes) == 1 and len(candidate.evidence) >= 2:
        candidate.confidence = "high" if codes[0] in {"A", "D", "G"} else "medium"
    elif len(codes) == 1:
        candidate.confidence = "medium"
    else:
        candidate.confidence = "low"
    if codes == ["F"]:
        candidate.confidence = "low"
    if absent_evidence:
        candidate.confidence = "low"


def _write_csv(path: Path, columns: Sequence[str], rows: Iterable[Mapping[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: _csv_value(row.get(column)) for column in columns})


def _csv_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple, set)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if isinstance(value, float):
        return _fmt(value, 6)
    return value


def _event_row(candidate: Candidate, target_name: str) -> dict[str, Any]:
    all_seeds = [seed for seed in candidate.seeds if seed.io is not None]
    io = max(all_seeds, key=lambda seed: max(int(seed.io.get("_io_ns", 0)), int(seed.io.get("_service_ns", 0)))).io if all_seeds else None
    if io is None and candidate.correlated_io:
        io = max(candidate.correlated_io, key=lambda row: int(row.get("_io_ns", 0)))
    fault = max(candidate.correlated_faults, key=lambda row: int(row.get("_io_ns", 0))) if candidate.correlated_faults else None
    thread = next((seed.thread_id for seed in candidate.seeds if seed.thread_id is not None), candidate.top_thread_id)
    candidate_types = {seed.kind for seed in candidate.seeds} | set(candidate.externalized_seed_kinds)
    if candidate.feature_note_runs:
        note_features = "; ".join(
            "; ".join([f"feature={kind}"] * count)
            for kind, count in candidate.feature_note_runs
        )
        note_details = [note for note in candidate.notes if not note.startswith("feature=")]
        notes = "; ".join([note_features, *note_details] if note_features else note_details)
    else:
        notes = "; ".join(candidate.notes)
    process = target_name
    if io is not None and _text(io.get("process_name")):
        process = _text(io.get("process_name"))
    return {
        "timestamp": _fmt(candidate.timestamp_ns / NS_PER_SECOND, 9),
        "duration": _fmt(candidate.duration_ns / NS_PER_MS, 6),
        "severity": candidate.severity,
        "category": candidate.category,
        "process": process,
        "thread_id": thread,
        "cpu_usage": _fmt(candidate.mean_game_cpu, 5),
        "system_cpu_usage": _fmt(candidate.event_mean_cpu_usage, 5),
        "thread_cpu_time_ms": _fmt(candidate.thread_cpu_ns / NS_PER_MS),
        "thread_cpu_usage_lcpu_percent": _fmt(candidate.thread_cpu_usage_lcpu_percent, 5),
        "context_switch_count": candidate.context_switch_count,
        "ready_event_count": candidate.ready_event_count,
        "waiting_count": candidate.waiting_count,
        "ready_time": _fmt(candidate.max_ready_ms) if candidate.max_ready_ms is not None else "",
        "io_type": _text(io.get("_kind")) if io else "",
        "io_time": _fmt(int(io.get("_io_ns", 0)) / NS_PER_MS) if io else (_fmt(candidate.max_io_ms) if candidate.max_io_ms is not None else ""),
        "service_time": _fmt(int(io.get("_service_ns", 0)) / NS_PER_MS) if io else (_fmt(candidate.max_service_ms) if candidate.max_service_ms is not None else ""),
        "path": _text(io.get("path")) if io else (_text(fault.get("path")) if fault else ""),
        "hard_fault_count": candidate.hard_fault_count,
        "notes": notes,
        "io_size_bytes": _integer(io.get("size_bytes")) if io else "",
        "physical_disk": _integer(io.get("disk_number")) if io else "",
        "queue_depth_at_start": _integer(io.get("queue_depth_at_start")) if io else "",
        "hard_fault_file": _text(fault.get("file_name") or fault.get("path")) if fault else "",
        "driver_modules": ";".join(candidate.correlated_dpc_modules or tuple(sorted({
            _text(row.get("module")) for row in candidate.correlated_dpc if _text(row.get("module"))
        }))),
        "event_id": candidate.event_id,
        "timestamp_rel_ns": candidate.timestamp_ns,
        "start_rel_ns": candidate.start_ns,
        "stop_rel_ns": candidate.stop_ns,
        "candidate_types": ";".join(sorted(candidate_types)),
        "confidence": candidate.confidence,
        "evidence_observed": " | ".join(candidate.evidence),
        "inference": candidate.inference,
    }


def _write_windows(path: Path, candidates: Sequence[Candidate], timeline: Sequence[Mapping[str, Any]]) -> None:
    times = [int(row["timestamp_rel_ns"]) for row in timeline]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=WINDOW_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for candidate in candidates:
            low = candidate.start_ns - CORRELATION_NS
            high = candidate.stop_ns + CORRELATION_NS
            first = max(0, bisect.bisect_left(times, low))
            last = bisect.bisect_right(times, high)
            for row in timeline[first:last]:
                writer.writerow({
                    "event_id": candidate.event_id,
                    "candidate_timestamp_rel_ns": candidate.timestamp_ns,
                    "window_timestamp_rel_ns": row["timestamp_rel_ns"],
                    "offset_ms": _fmt((int(row["timestamp_rel_ns"]) - candidate.timestamp_ns) / NS_PER_MS, 3),
                    "game_cpu_usage_percent": row.get("game_cpu_usage_percent"),
                    "game_cpu_lcpu_percent": row.get("game_cpu_lcpu_percent"),
                    "cpu_usage_percent": row.get("cpu_usage_percent"),
                    "cpu_idle_percent": row.get("cpu_idle_percent"),
                    "top_thread_id": row.get("top_thread_id"),
                    "top_thread_cpu_percent": row.get("top_thread_cpu_percent"),
                    "target_thread_running_ns": row.get("target_thread_running_ns"),
                    "target_context_switch_count": row.get("target_context_switch_count"),
                    "switch_out_ready_count": row.get("switch_out_ready_count"),
                    "switch_out_waiting_count": row.get("switch_out_waiting_count"),
                    "switch_out_other_count": row.get("switch_out_other_count"),
                    "max_ready_latency_ms": row.get("max_ready_latency_ms"),
                    "io_event_count": row.get("io_event_count"),
                    "io_max_latency_ms": row.get("io_max_latency_ms"),
                    "flush_count": row.get("flush_count"),
                    "hard_fault_count": row.get("hard_fault_count"),
                    "hard_fault_bytes": row.get("hard_fault_bytes"),
                    "dpc_isr_count": row.get("dpc_isr_count"),
                    "dpc_isr_max_ms": row.get("dpc_isr_max_ms"),
                    "commit_bytes": row.get("commit_bytes"),
                    "available_approx_bytes": row.get("available_approx_bytes"),
                })


def _percentile(values: Sequence[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * p
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _summary_rows(candidates: Sequence[Candidate], duration_minutes: float) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def emit(group_type: str, group: str, selected: Sequence[Candidate], total: int) -> None:
        durations = [candidate.duration_ns / NS_PER_MS for candidate in selected]
        rows.append({
            "group_type": group_type,
            "group": group,
            "count": len(selected),
            "rate_per_minute": _fmt(len(selected) / duration_minutes if duration_minutes > 0 else 0.0, 6),
            "duration_median_ms": _fmt(statistics.median(durations) if durations else None),
            "duration_p95_ms": _fmt(_percentile(durations, 0.95)),
            "duration_p99_ms": _fmt(_percentile(durations, 0.99)),
            "duration_max_ms": _fmt(max(durations) if durations else None),
            "share_percent": _fmt(len(selected) * 100.0 / total if total else 0.0, 5),
        })

    categories = sorted({candidate.category for candidate in candidates})
    for category in categories:
        emit("category", category, [candidate for candidate in candidates if candidate.category == category], len(candidates))
    for severity in ("severe", "moderate", "light"):
        selected = [candidate for candidate in candidates if candidate.severity == severity]
        emit("severity", severity, selected, len(candidates))
        present_codes = sorted({
            code
            for candidate in selected
            for code in (candidate.category.split(":", 1)[1].split("+") if candidate.category.startswith("mixed:") else [candidate.category])
            if code in CATEGORY_NAMES
        })
        for code in present_codes:
            attributed = [candidate for candidate in selected if (
                candidate.category == code
                or candidate.category.startswith("mixed:") and code in candidate.category.split(":", 1)[1].split("+")
            )]
            emit(f"{severity}_cause_presence", code, attributed, len(selected))
    # Fractional attribution makes composite causes comparable while the
    # exclusive category rows above still sum to the candidate count.
    for scope, selected in [("all_cause_presence", candidates)] + [
        (f"{severity}_cause_presence_fractional", [candidate for candidate in candidates if candidate.severity == severity])
        for severity in ("severe", "moderate", "light")
    ]:
        cause_counts: Counter[str] = Counter()
        for candidate in selected:
            codes = candidate.category.split(":", 1)[1].split("+") if candidate.category.startswith("mixed:") else [candidate.category]
            valid = [code for code in codes if code in CATEGORY_NAMES]
            if valid:
                for code in valid:
                    cause_counts[code] += 1.0 / len(valid)
            else:
                cause_counts["unknown"] += 1.0
        for code in sorted(cause_counts):
            rows.append({
                "group_type": scope,
                "group": code,
                "count": _fmt(cause_counts[code], 3),
                "rate_per_minute": _fmt(cause_counts[code] / duration_minutes if duration_minutes > 0 else 0.0, 6),
                "duration_median_ms": "",
                "duration_p95_ms": "",
                "duration_p99_ms": "",
                "duration_max_ms": "",
                "share_percent": _fmt(cause_counts[code] * 100.0 / len(selected) if selected else 0.0, 5),
            })
    return rows


def _write_report(
    path: Path,
    raw_dir: Path,
    metadata: Mapping[str, Any],
    status: InputStatus,
    timeline: Sequence[Mapping[str, Any]],
    candidates: Sequence[Candidate],
    logical_count: int,
    bin_width: int,
    processes: Sequence[Mapping[str, Any]],
    io_rows: Sequence[Mapping[str, Any]],
    faults: Sequence[Mapping[str, Any]],
    dpc_rows: Sequence[Mapping[str, Any]],
    dpc_summary: _DpcSummary | None,
    ready_event_count: int,
    ready_long_wait_count: int,
    export_stats: Mapping[str, int],
    cpu_bins_start_ns: int,
    cpu_bins_stop_ns: int,
    usable_cpu_bins_start_ns: int,
    usable_cpu_bins_stop_ns: int,
    observed_start_ns: int,
    observed_stop_ns: int,
    analysis_start_ns: int,
    analysis_stop_ns: int,
    candidate_rate_exposure_ns: int,
    require_cpu_bin_context: bool,
) -> None:
    if timeline:
        output_timeline_start_ns = min(int(row["timestamp_rel_ns"]) for row in timeline)
        output_timeline_stop_ns = max(int(row["_stop"]) for row in timeline)
    else:
        output_timeline_start_ns = output_timeline_stop_ns = 0
    output_timeline_duration_ns = max(0, output_timeline_stop_ns - output_timeline_start_ns)
    analysis_duration_ns = max(0, analysis_stop_ns - analysis_start_ns)
    duration_minutes = candidate_rate_exposure_ns / (60 * NS_PER_SECOND)
    rate_exposure_basis = (
        "full CPU-context candidate-start time"
        if require_cpu_bin_context else "the complete candidate scope"
    )
    category_counts = Counter(candidate.category for candidate in candidates)
    by_cause_presence: Counter[str] = Counter()
    for candidate in candidates:
        codes = candidate.category.split(":", 1)[1].split("+") if candidate.category.startswith("mixed:") else [candidate.category]
        valid = [code for code in codes if code in CATEGORY_NAMES]
        if valid:
            for code in valid:
                by_cause_presence[code] += 1 / len(valid)
        else:
            by_cause_presence["unknown"] += 1
    raw_counts = status.files_seen
    game_asset_rows = [
        row for row in io_rows
        if any(_text(row.get("path")).lower().endswith(extension) for extension in (".pak", ".ucas", ".utoc"))
    ]
    pagefile_io_rows = [
        row for row in io_rows
        if _is_pagefile(_text(row.get("path")) + " " + _text(row.get("file_name")))
    ]
    pagefile_read_rows = [row for row in pagefile_io_rows if row.get("_kind") == "Read"]
    pagefile_write_rows = [row for row in pagefile_io_rows if row.get("_kind") == "Write"]
    flush_rows = [row for row in io_rows if row.get("_kind") == "Flush"]
    flush_spikes = [row for row in flush_rows if max(int(row.get("_io_ns", 0)), int(row.get("_service_ns", 0))) > 20 * NS_PER_MS]
    max_flush = max(
        flush_spikes,
        key=lambda row: max(int(row.get("_io_ns", 0)), int(row.get("_service_ns", 0))),
        default=None,
    )
    pagefile_faults = [
        row for row in faults
        if _is_pagefile(_text(row.get("path")) + " " + _text(row.get("file_name")))
    ]
    fault_window: list[Mapping[str, Any]] = []
    fault_window_start = 0
    fault_window_bytes = 0
    max_fault_window_count = 0
    max_fault_window_bytes = 0
    max_fault_window_span_ns = 0
    for fault in sorted(faults, key=lambda row: int(row["_timestamp"])):
        fault_window.append(fault)
        fault_window_bytes += int(fault.get("_bytes", 0))
        while int(fault["_timestamp"]) - int(fault_window[fault_window_start]["_timestamp"]) > 500 * NS_PER_MS:
            fault_window_bytes -= int(fault_window[fault_window_start].get("_bytes", 0))
            fault_window_start += 1
        active_count = len(fault_window) - fault_window_start
        if active_count > max_fault_window_count:
            max_fault_window_count = active_count
            max_fault_window_bytes = fault_window_bytes
            max_fault_window_span_ns = int(fault["_timestamp"]) - int(fault_window[fault_window_start]["_timestamp"])
    available_gib = [
        value / (1024 ** 3)
        for row in timeline
        if (value := _integer(row.get("available_approx_bytes"))) is not None
    ]
    commit_gib = [
        value / (1024 ** 3)
        for row in timeline
        if (value := _integer(row.get("commit_bytes"))) is not None
    ]
    dpc_summary = dpc_summary or _summarize_dpc_rows(dpc_rows)
    dpc_module = dpc_summary.longest_module
    dpc_kind = dpc_summary.longest_kind
    dpc_tail = f" ({dpc_kind}, {dpc_module})" if dpc_kind or dpc_module else ""
    amd_gpu_dpc_tail = (
        f"; max amdkmdag.sys {dpc_summary.amd_max_duration_ns / NS_PER_MS:.3f} ms"
        if dpc_summary.amd_max_duration_ns is not None else ""
    )
    lines = [
        "# ETW stutter-candidate report",
        "",
        "> These are ETW-derived stall/stutter candidates, not confirmed frame stutters. PresentMon was not captured alongside this trace, so frame presentation intervals and actual visible hitch timing are unavailable.",
        "",
        "## Scope and time base",
        "",
        f"- Raw export: `{_markdown_escape(_text(metadata.get('source_file_name')) or raw_dir.name)}`",
        f"- Target process: `{_markdown_escape(_text(metadata.get('target_executable')) or 'Client-Win64-Shipping.exe')}`; target PIDs: `{_markdown_escape(', '.join(str(x) for x in metadata.get('target_process_ids', [])) or 'not recorded')}`",
        f"- System CPU bins cover `{cpu_bins_start_ns / NS_PER_SECOND:.6f}–{cpu_bins_stop_ns / NS_PER_SECOND:.6f} s`; `timeline.csv` interval: `{output_timeline_start_ns / NS_PER_SECOND:.6f}–{output_timeline_stop_ns / NS_PER_SECOND:.6f} s` (`{output_timeline_duration_ns / NS_PER_SECOND:.6f} s`); timeline resolution: `{bin_width / NS_PER_MS:.3f} ms`; logical processors: `{logical_count}`.",
        f"- Bins meeting the `{MIN_CPU_COVERAGE_PERCENT:.0f}%` CPU coverage threshold have an extent of `{usable_cpu_bins_start_ns / NS_PER_SECOND:.6f}–{usable_cpu_bins_stop_ns / NS_PER_SECOND:.6f} s`; candidate-rate exposure sums only contiguous runs.",
        f"- Exported ETW event timestamps span `{observed_start_ns / NS_PER_SECOND:.6f}–{observed_stop_ns / NS_PER_SECOND:.6f} s`; candidate scope: `{analysis_start_ns / NS_PER_SECOND:.6f}–{analysis_stop_ns / NS_PER_SECOND:.6f} s` (`{analysis_duration_ns / NS_PER_SECOND:.3f} s`). Candidate-rate exposure is `{candidate_rate_exposure_ns / NS_PER_SECOND:.3f} s` ({duration_minutes:.3f} min), based on {rate_exposure_basis}.",
        "- Raw `*_rel_ns` fields are trace-relative nanoseconds. CSV `timestamp` is seconds from the trace time origin; durations and IO/ready latency columns are milliseconds. No UTC conversion is inferred from extraction wall-clock timestamps.",
        "- Edge trimming measures the initial exclusion from the ETL relative-time origin (`0 s`) and the final exclusion from the last valid exported event, including recorded I/O completion latency where available.",
        f"- CPU-bin context restriction: `{'on' if require_cpu_bin_context else 'off'}`; when on, every bin in the full ±{CORRELATION_NS / NS_PER_MS:.0f} ms candidate correlation window must have at least `{MIN_CPU_COVERAGE_PERCENT:.0f}%` CPU coverage.",
        "- Machine-wide CPU percentages are normalized to total logical processor capacity. One logical CPU at full load is therefore approximately `100 / logical_processor_count` percent of machine capacity.",
        "- In `events.csv`, `cpu_usage` is game CPU and `system_cpu_usage` is whole-system CPU as percentages of total machine capacity; `thread_cpu_usage_lcpu_percent` is the selected thread's share of one logical CPU during the candidate. `thread_cpu_time_ms` and context-switch/wait-state counts come from precise schedule intervals. `waiting_count` counts target switch-outs whose recorded thread state contains `Wait`; `ready_event_count` counts target ready events.",
        "- Candidate durations classify as severe at `>=50 ms`, moderate at `>=20 ms and <50 ms`, and light below `20 ms`.",
        "",
        "## Candidate totals",
        "",
        f"- Candidates: **{len(candidates)}** ({len(candidates) / duration_minutes if duration_minutes > 0 else 0.0:.3f}/min over {duration_minutes:.3f} min).",
        f"- Severe (`>=50 ms`): **{sum(candidate.severity == 'severe' for candidate in candidates)}**; moderate (`20–<50 ms`): **{sum(candidate.severity == 'moderate' for candidate in candidates)}**; light (`<20 ms`): **{sum(candidate.severity == 'light' for candidate in candidates)}**.",
        "- Candidate duration median/p95/p99/max: " + _duration_stats(candidates) + ".",
        "",
        "### Exclusive category distribution",
        "",
        "| Category | Count | Share |",
        "|---|---:|---:|",
    ]
    if candidates:
        for category, count in sorted(category_counts.items()):
            name = CATEGORY_NAMES.get(category, category.replace("mixed:", "Mixed causes "))
            lines.append(f"| {category} — {name} | {count} | {count * 100 / len(candidates):.1f}% |")
    else:
        lines.append("| none | 0 | 0.0% |")
    lines += ["", "### Cause presence (composite candidates count fractionally)", "", "| Cause | Weighted count | Share of candidates |", "|---|---:|---:|"]
    if candidates:
        for code, count in sorted(by_cause_presence.items()):
            lines.append(f"| {code} — {CATEGORY_NAMES.get(code, 'Unknown')} | {count:.2f} | {count * 100 / len(candidates):.1f}% |")
    else:
        lines.append("| none | 0.00 | 0.0% |")
    lines += ["", "### Cause mix by severity", "", "| Severity | " + " | ".join(list(CATEGORY_NAMES)) + " |", "|---|" + "---:|" * len(CATEGORY_NAMES)]
    for severity in ("severe", "moderate", "light"):
        selected = [candidate for candidate in candidates if candidate.severity == severity]
        cells = []
        for code in CATEGORY_NAMES:
            attributed = 0.0
            for candidate in selected:
                codes = candidate.category.split(":", 1)[1].split("+") if candidate.category.startswith("mixed:") else [candidate.category]
                if code in codes:
                    attributed += 1.0 / len(codes)
            cells.append(f"{attributed:.2f} ({attributed * 100 / len(selected):.1f}%)" if selected else "0.00 (0.0%)")
        lines.append(f"| {severity} ({len(selected)}) | " + " | ".join(cells) + " |")
    lines += [
        "",
        "This table fractionally attributes each mixed candidate across its listed causes, so the per-severity percentages remain comparable and sum to 100% (apart from rounding). The exclusive category table above retains the `mixed:...` labels.",
        "",
        "## Observed ETW data",
        "",
        f"- 5 ms system CPU bins: {raw_counts.get('system_cpu_bins.jsonl.gz', 0):,}; target scheduling intervals: {raw_counts.get('cpu_scheduling.jsonl.gz', 0):,}; target ready events: {ready_event_count:,}; target sampled CPU samples: {export_stats.get('count', 0):,} (sample weight {export_stats.get('weight_ns', 0) / NS_PER_MS:.3f} ms; stack text present on {export_stats.get('with_stack', 0):,}); target threads: {export_stats.get('threads_count', 0):,} (new-thread stack present on {export_stats.get('threads_with_new_thread_stack', 0):,}).",
        f"- Correlated storage rows: {len(io_rows):,}; target hard faults: {len(faults):,}; DPC/ISR intervals: {dpc_summary.count:,}; memory utilization snapshots: {raw_counts.get('memory_utilization.jsonl.gz', 0):,}.",
        f"- Storage IO time over 20/50/100 ms: {sum(int(row.get('_io_ns', 0)) > 20 * NS_PER_MS for row in io_rows):,} / {sum(int(row.get('_io_ns', 0)) > 50 * NS_PER_MS for row in io_rows):,} / {sum(int(row.get('_io_ns', 0)) > 100 * NS_PER_MS for row in io_rows):,}; disk service over 20/50/100 ms: {sum(int(row.get('_service_ns', 0)) > 20 * NS_PER_MS for row in io_rows):,} / {sum(int(row.get('_service_ns', 0)) > 50 * NS_PER_MS for row in io_rows):,} / {sum(int(row.get('_service_ns', 0)) > 100 * NS_PER_MS for row in io_rows):,}; flushes with either measure over 20 ms: {sum(row.get('_kind') == 'Flush' and max(int(row.get('_io_ns', 0)), int(row.get('_service_ns', 0))) > 20 * NS_PER_MS for row in io_rows):,}.",
        f"- Game asset file reads/writes (`.pak`/`.ucas`/`.utoc`): {len(game_asset_rows):,}; IO time over 50/100 ms: {sum(int(row.get('_io_ns', 0)) > 50 * NS_PER_MS for row in game_asset_rows):,} / {sum(int(row.get('_io_ns', 0)) > 100 * NS_PER_MS for row in game_asset_rows):,}; service time over 50/100 ms: {sum(int(row.get('_service_ns', 0)) > 50 * NS_PER_MS for row in game_asset_rows):,} / {sum(int(row.get('_service_ns', 0)) > 100 * NS_PER_MS for row in game_asset_rows):,}; max IO/service: {_max_ms([int(row.get('_io_ns', 0)) for row in game_asset_rows])} / {_max_ms([int(row.get('_service_ns', 0)) for row in game_asset_rows])} ms.",
        f"- Small game-asset IO (<=4 KiB) with service time >50 ms: {sum((_integer(row.get('size_bytes')) or 0) <= 4096 and int(row.get('_service_ns', 0)) > 50 * NS_PER_MS for row in game_asset_rows):,}; pagefile disk rows: {len(pagefile_io_rows):,} (Read {len(pagefile_read_rows):,}, Write {len(pagefile_write_rows):,}); max Read IO/service {_max_ms([int(row.get('_io_ns', 0)) for row in pagefile_read_rows])} / {_max_ms([int(row.get('_service_ns', 0)) for row in pagefile_read_rows])} ms; max Write IO/service {_max_ms([int(row.get('_io_ns', 0)) for row in pagefile_write_rows])} / {_max_ms([int(row.get('_service_ns', 0)) for row in pagefile_write_rows])} ms.",
        f"- Long Flushes (>20 ms IO or service): {len(flush_spikes):,}; largest IO/service: {_max_ms([int(max_flush.get('_io_ns', 0))])} / {_max_ms([int(max_flush.get('_service_ns', 0))])} ms (file path/size are not supplied for these Flush records)." if max_flush else "- Long Flushes (>20 ms IO or service): 0.",
        f"- Hard-fault bytes read: {sum(int(row.get('_bytes', 0)) for row in faults):,}; pagefile hard faults: {sum(_is_pagefile(_text(row.get('path')) + ' ' + _text(row.get('file_name'))) for row in faults):,}; max hard-fault IO latency: {_max_ms([int(row.get('_io_ns', 0)) for row in faults])} ms.",
        f"- Largest target-process hard-fault burst within a rolling 500 ms: {max_fault_window_count:,} faults / {max_fault_window_bytes:,} bytes across {max_fault_window_span_ns / NS_PER_MS:.3f} ms; of {len(pagefile_faults):,} target pagefile hard faults, the slowest IO was {_max_ms([int(row.get('_io_ns', 0)) for row in pagefile_faults])} ms.",
        f"- Max DPC/ISR duration: {_max_ms([dpc_summary.max_duration_ns or 0])} ms{dpc_tail}{amd_gpu_dpc_tail}; intervals >=0.5/2/5 ms: {dpc_summary.count_over_500us:,} / {dpc_summary.count_over_2ms:,} / {dpc_summary.count_over_5ms:,}; ready-to-next-schedule-in estimated waits >=5 ms: {ready_long_wait_count:,}.",
        f"- During the trace, approximate available memory ranged {min(available_gib):.2f}–{max(available_gib):.2f} GiB and commit ranged {min(commit_gib):.2f}–{max(commit_gib):.2f} GiB." if available_gib and commit_gib else "- Memory ranges were unavailable in the normalized timeline.",
        "- Memory values in `timeline.csv` are the last observed snapshot carried forward. `available_approx_bytes` is Free + Zero + Standby; it is an approximation, and snapshots do not expose every Windows memory list on every trace.",
        "- Memory compression state/counters are not available in this raw export schema. Call stacks are retained in the raw sample/scheduling/thread exports, but this report does not resolve symbols.",
        "",
        "## Interpretation rules and limits",
        "",
        f"- System CPU bins end at `{cpu_bins_stop_ns / NS_PER_SECOND:.3f} s`, while exported ETW events continue to `{observed_stop_ns / NS_PER_SECOND:.3f} s`; " + (
            "the CPU-bin context restriction omits candidates whose complete correlation windows are not covered."
            if require_cpu_bin_context else
            "candidates after the CPU bins end lack matching system CPU/idle measurements, so their CPU-related cause remains unknown."
        ),
        "- When edge exclusion is enabled, a candidate is retained only if its entire interval falls inside the analysis window; candidates crossing either trim boundary are dropped. The raw export is never modified.",
        "- Ready latency is estimated as the delay from each ready event to the next schedule-in for that thread. This can overestimate the actual ready wait if intervening scheduling data is incomplete; it is not a direct ready-duration field.",
        "- `A` requires a target thread at >=90% of one logical CPU in consecutive 5 ms bins, low estimated ready latency, and no correlated long I/O, target hard faults, or DPC/ISR. This identifies CPU occupancy, not necessarily a game-engine bottleneck; long candidate spans can be sustained workload rather than a discrete visible hitch.",
        "- `B` requires >=85% system CPU capacity, multiple target threads, elevated ready latency, and no high idle signal.",
        "- `C`/`D`/`E`/`G` require temporal correlation within ±250 ms and their category-specific evidence. `F` is a low-confidence wait hypothesis after the measured alternatives are absent. `unknown` means the available signals do not support a rule.",
        "- Event correlation rows include every available 5 ms CPU bin from 250 ms before the candidate through 250 ms after its end. `event_windows.csv` is the detailed candidate-by-candidate correlation table.",
        "",
        "## Input quality",
        "",
    ]
    if status.warnings:
        lines.extend(f"- Warning: {_markdown_escape(warning)}" for warning in sorted(set(status.warnings)))
    else:
        lines.append("- No missing or malformed input files/rows were detected.")
    if metadata.get("source_unchanged_during_extraction") is False:
        lines.append("- **Invalid source snapshot:** extraction metadata says the ETL changed during extraction. Treat these results as invalid.")
    lines += ["", "## Reproducibility", "", "Run `python3 tools/wpr_etl/analyze.py --raw-dir <raw-export> --output-dir <analysis-output>`; add `--exclude-edge-seconds 10` to omit candidates in the first and last 10 seconds and `--require-cpu-bin-context` to require at least 80% CPU coverage throughout the full correlation window. Inputs are read-only; output CSV and Markdown files are written to the selected output directory. The analyzer uses only the Python standard library.", ""]
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def _duration_stats(candidates: Sequence[Candidate]) -> str:
    values = [candidate.duration_ns / NS_PER_MS for candidate in candidates]
    if not values:
        return "n/a"
    return " / ".join(f"{name} {value:.3f} ms" for name, value in (
        ("median", statistics.median(values)),
        ("p95", _percentile(values, 0.95) or 0),
        ("p99", _percentile(values, 0.99) or 0),
        ("max", max(values)),
    ))


def _max_ms(values: Sequence[int]) -> str:
    return f"{max(values, default=0) / NS_PER_MS:.3f}"


def _markdown_escape(value: str) -> str:
    return value.replace("\r", " ").replace("\n", " ").replace("|", "\\|").replace("`", "'")


def _compute_analysis_impl(
    raw_dir: str | Path,
    *,
    exclude_edge_seconds: float = 0.0,
    require_cpu_bin_context: bool = False,
    retain_ready_details: bool = True,
    ready_store: _ReadyObservationStore | None,
) -> _ComputedAnalysis:
    raw_dir = Path(raw_dir).expanduser().resolve()
    status = InputStatus()
    metadata = _load_metadata(raw_dir / "metadata.json", status)
    target_name = _text(metadata.get("target_executable")) or "Client-Win64-Shipping.exe"
    target_ids = {
        pid for value in metadata.get("target_process_ids", []) if (pid := _integer(value)) is not None
    } if isinstance(metadata.get("target_process_ids", []), list) else set()
    processes = _load_processes(raw_dir, status)
    if not target_ids and processes:
        target_ids = {
            pid for row in processes
            if _text(row.get("process_name")).lower() == target_name.lower()
            if (pid := _integer(row.get("process_id"))) is not None
        }
    (
        timeline,
        ready_observations,
        ready_event_count,
        ready_long_wait_count,
        io_rows,
        logical_count,
        faults,
        dpc_observations,
        bin_width,
        export_stats,
        observed_start_ns,
        observed_stop_ns,
        invalid_dpc_intervals,
    ) = _build_timeline(
        raw_dir, metadata, target_ids, target_name, status,
        retain_ready_details=retain_ready_details,
        ready_store=ready_store,
    )
    dpc_summary = (
        ready_store.dpc_summary()
        if ready_store is not None
        else _summarize_dpc_rows(dpc_observations)
    )
    dpc_rows = dpc_observations if isinstance(dpc_observations, list) else []
    if observed_start_ns is None:
        observed_start_ns = min((int(row["timestamp_rel_ns"]) for row in timeline), default=0)
    if observed_stop_ns is None:
        observed_stop_ns = max((int(row["_stop"]) for row in timeline), default=observed_start_ns)
    cpu_bins_start_ns = min((int(row["timestamp_rel_ns"]) for row in timeline), default=0)
    cpu_bins_stop_ns = max((int(row["_stop"]) for row in timeline), default=cpu_bins_start_ns)
    usable_cpu_bins = [
        row for row in timeline
        if _number(row.get("coverage_percent")) >= MIN_CPU_COVERAGE_PERCENT
    ]
    usable_cpu_bins_start_ns = min(
        (int(row["timestamp_rel_ns"]) for row in usable_cpu_bins),
        default=cpu_bins_start_ns,
    )
    usable_cpu_bins_stop_ns = max(
        (int(row["_stop"]) for row in usable_cpu_bins),
        default=usable_cpu_bins_start_ns,
    )
    trim_ns = round(exclude_edge_seconds * NS_PER_SECOND)
    # *_rel_ns values are relative to the ETL time origin. Exclude the startup
    # interval from t=0 even when the first recorded provider event is later.
    analysis_start_ns = trim_ns
    analysis_stop_ns = observed_stop_ns - trim_ns
    if require_cpu_bin_context:
        if not timeline:
            raise ValueError("require-cpu-bin-context needs system CPU bins")
        if not usable_cpu_bins:
            raise ValueError("require-cpu-bin-context needs bins meeting the CPU coverage threshold")
        analysis_start_ns = max(analysis_start_ns, usable_cpu_bins_start_ns)
        analysis_stop_ns = min(analysis_stop_ns, usable_cpu_bins_stop_ns)
    if analysis_stop_ns <= analysis_start_ns:
        if require_cpu_bin_context:
            raise ValueError("analysis constraints leave no positive analysis window")
        if trim_ns:
            raise ValueError("edge trimming leaves no positive analysis window")
    seeds = _feature_seeds_from_observations(
        timeline, ready_observations, io_rows, faults, dpc_observations, bin_width,
    )
    candidates = _cluster_seeds(
        seeds,
        externalized_dpc_store=(
            dpc_observations if isinstance(dpc_observations, _ReadyObservationStore) else None
        ),
    )
    source_names = (
        "system_cpu_bins.jsonl.gz", "cpu_scheduling.jsonl.gz", "ready_threads.jsonl.gz",
        "cpu_samples.jsonl.gz", "disk_io.jsonl.gz", "hard_faults.jsonl.gz",
        "dpc_isr.jsonl.gz", "memory_utilization.jsonl.gz", "threads.jsonl.gz",
    )
    availability = {
        name: (raw_dir / name).is_file() and name not in status.incomplete_files
        for name in source_names
    }
    _correlate(
        candidates, timeline, io_rows, faults, dpc_observations, ready_observations, availability, seeds,
        ready_is_sorted=True, retain_ready_details=retain_ready_details,
    )
    # Keep legacy candidate classification stable, but expose semantically
    # rejected DPC/ISR fragments as incomplete structured input quality.
    if invalid_dpc_intervals:
        status.incomplete_files.add("dpc_isr.jsonl.gz")
    timeline_starts = (
        [int(row["timestamp_rel_ns"]) for row in timeline]
        if require_cpu_bin_context else None
    )
    candidates = [
        candidate for candidate in candidates
        if candidate.start_ns >= analysis_start_ns and candidate.stop_ns <= analysis_stop_ns
        and (
            not require_cpu_bin_context
            or _cpu_context_is_covered(
                timeline,
                candidate.start_ns - CORRELATION_NS,
                candidate.stop_ns + CORRELATION_NS,
                timeline_starts,
            )
        )
    ]
    analysis_timeline = [
        row for row in timeline
        if int(row["_stop"]) > analysis_start_ns and int(row["timestamp_rel_ns"]) < analysis_stop_ns
    ]
    candidate_rate_exposure_ns = (
        _cpu_context_exposure_ns(timeline, analysis_start_ns, analysis_stop_ns)
        if require_cpu_bin_context else max(0, analysis_stop_ns - analysis_start_ns)
    )
    result = AnalysisResult(
        schema_version=ANALYSIS_RESULT_SCHEMA_VERSION,
        analysis_version=ANALYSIS_VERSION,
        timestamp_basis="etl_relative_ns",
        options=AnalysisOptions(
            exclude_edge_seconds=exclude_edge_seconds,
            require_cpu_bin_context=require_cpu_bin_context,
        ),
        candidates=tuple(_to_analysis_candidate(candidate) for candidate in candidates),
        quality=_input_quality(status),
    )
    return _ComputedAnalysis(
        result=result,
        candidates=candidates,
        input_status=status,
        raw_dir=raw_dir,
        metadata=metadata,
        target_name=target_name,
        processes=processes,
        timeline=timeline,
        analysis_timeline=analysis_timeline,
        io_rows=io_rows,
        faults=faults,
        dpc_rows=dpc_rows,
        dpc_summary=dpc_summary,
        ready_event_count=ready_event_count,
        ready_long_wait_count=ready_long_wait_count,
        logical_count=logical_count,
        bin_width=bin_width,
        export_stats=export_stats,
        cpu_bins_start_ns=cpu_bins_start_ns,
        cpu_bins_stop_ns=cpu_bins_stop_ns,
        usable_cpu_bins_start_ns=usable_cpu_bins_start_ns,
        usable_cpu_bins_stop_ns=usable_cpu_bins_stop_ns,
        observed_start_ns=observed_start_ns,
        observed_stop_ns=observed_stop_ns,
        analysis_start_ns=analysis_start_ns,
        analysis_stop_ns=analysis_stop_ns,
        candidate_rate_exposure_ns=candidate_rate_exposure_ns,
        require_cpu_bin_context=require_cpu_bin_context,
    )


def _compute_analysis(
    raw_dir: str | Path,
    *,
    exclude_edge_seconds: float = 0.0,
    require_cpu_bin_context: bool = False,
    retain_ready_details: bool = True,
) -> _ComputedAnalysis:
    if retain_ready_details:
        return _compute_analysis_impl(
            raw_dir,
            exclude_edge_seconds=exclude_edge_seconds,
            require_cpu_bin_context=require_cpu_bin_context,
            retain_ready_details=True,
            ready_store=None,
        )
    try:
        with _temporary_ready_observation_store(Path(raw_dir)) as ready_store:
            return _compute_analysis_impl(
                raw_dir,
                exclude_edge_seconds=exclude_edge_seconds,
                require_cpu_bin_context=require_cpu_bin_context,
                retain_ready_details=False,
                ready_store=ready_store,
            )
    except sqlite3.Error as exc:
        raise OSError(f"ready-observation scratch analysis failed: {exc}") from exc


def analyze_raw_export(
    raw_dir: str | Path,
    *,
    exclude_edge_seconds: float = 0.0,
    require_cpu_bin_context: bool = False,
) -> AnalysisResult:
    """Analyze an existing TraceProcessing Raw export without writing files."""
    _validate_analysis_options(exclude_edge_seconds)
    return _compute_analysis(
        raw_dir,
        exclude_edge_seconds=exclude_edge_seconds,
        require_cpu_bin_context=require_cpu_bin_context,
        retain_ready_details=False,
    ).result


def _write_analysis_outputs(computed: _ComputedAnalysis, output_dir: Path) -> None:
    candidates = computed.candidates
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(output_dir / "timeline.csv", TIMELINE_COLUMNS, computed.analysis_timeline)
    _write_csv(output_dir / "events.csv", EVENT_COLUMNS, (_event_row(event, computed.target_name) for event in candidates))
    _write_csv(
        output_dir / "cause_summary.csv",
        SUMMARY_COLUMNS,
        _summary_rows(candidates, computed.candidate_rate_exposure_ns / (60 * NS_PER_SECOND)),
    )
    _write_windows(output_dir / "event_windows.csv", candidates, computed.timeline)
    _write_report(
        output_dir / "report.md",
        computed.raw_dir,
        computed.metadata,
        computed.input_status,
        computed.analysis_timeline,
        candidates,
        computed.logical_count,
        computed.bin_width,
        computed.processes,
        computed.io_rows,
        computed.faults,
        computed.dpc_rows,
        computed.dpc_summary,
        computed.ready_event_count,
        computed.ready_long_wait_count,
        computed.export_stats,
        computed.cpu_bins_start_ns,
        computed.cpu_bins_stop_ns,
        computed.usable_cpu_bins_start_ns,
        computed.usable_cpu_bins_stop_ns,
        computed.observed_start_ns,
        computed.observed_stop_ns,
        computed.analysis_start_ns,
        computed.analysis_stop_ns,
        computed.candidate_rate_exposure_ns,
        computed.require_cpu_bin_context,
    )


def _analyze_to_files(
    raw_dir: Path,
    output_dir: Path,
    *,
    exclude_edge_seconds: float = 0.0,
    require_cpu_bin_context: bool = False,
    retain_ready_details: bool,
) -> tuple[list[Candidate], InputStatus]:
    raw_dir = raw_dir.expanduser().resolve()
    output_dir = output_dir.expanduser().resolve()
    if output_dir == raw_dir or raw_dir in output_dir.parents:
        raise ValueError("output-dir must be outside raw-dir so raw exports remain read-only")
    _validate_analysis_options(exclude_edge_seconds)
    output_dir.mkdir(parents=True, exist_ok=True)
    computed = _compute_analysis(
        raw_dir,
        exclude_edge_seconds=exclude_edge_seconds,
        require_cpu_bin_context=require_cpu_bin_context,
        retain_ready_details=retain_ready_details,
    )
    _write_analysis_outputs(computed, output_dir)
    return computed.candidates, computed.input_status


def analyze(
    raw_dir: Path,
    output_dir: Path,
    *,
    exclude_edge_seconds: float = 0.0,
    require_cpu_bin_context: bool = False,
) -> tuple[list[Candidate], InputStatus]:
    """Compatibility API that computes results and writes the legacy outputs."""
    return _analyze_to_files(
        raw_dir,
        output_dir,
        exclude_edge_seconds=exclude_edge_seconds,
        require_cpu_bin_context=require_cpu_bin_context,
        retain_ready_details=True,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", required=True, type=Path, help="WprEtlExtractor raw JSONL export directory")
    parser.add_argument("--output-dir", required=True, type=Path, help="directory for timeline/events/report outputs")
    parser.add_argument("--exclude-edge-seconds", type=float, default=0.0, help="exclude this many seconds from the ETL time origin and final valid event")
    parser.add_argument("--require-cpu-bin-context", action="store_true", help="require >=80% system CPU-bin coverage throughout the full ±250 ms candidate correlation window")
    args = parser.parse_args(argv)
    try:
        candidates, status = _analyze_to_files(
            args.raw_dir,
            args.output_dir,
            exclude_edge_seconds=args.exclude_edge_seconds,
            require_cpu_bin_context=args.require_cpu_bin_context,
            retain_ready_details=False,
        )
    except (OSError, ValueError) as exc:
        print(f"analyze.py: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote {len(candidates)} ETW stutter candidate(s) to {args.output_dir}")
    if status.warnings:
        print(f"Input warnings: {len(set(status.warnings))}; see report.md", file=sys.stderr)
    return 0


__all__ = [
    "ANALYSIS_RESULT_SCHEMA_VERSION",
    "ANALYSIS_VERSION",
    "AnalysisCandidate",
    "CATEGORY_NAMES",
    "EVENT_COLUMNS",
    "OUTPUT_FILES",
    "SUMMARY_COLUMNS",
    "TIMELINE_COLUMNS",
    "WINDOW_COLUMNS",
    "AnalysisInputQuality",
    "AnalysisOptions",
    "AnalysisResult",
    "Candidate",
    "InputStatus",
    "Seed",
    "analyze",
    "analyze_raw_export",
    "main",
]


if __name__ == "__main__":
    raise SystemExit(main())
