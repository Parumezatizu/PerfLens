"""Post-capture ETW normalization and deliberately cautious correlation.

The adapter consumes the existing TraceProcessing JSONL export. It does not
parse ETL or import TraceProcessing-specific types into the analysis layer.
"""

from __future__ import annotations

import gzip
import json
import math
import os
import stat
import subprocess
import sys
import threading
import time
import uuid
from bisect import bisect_left
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, BinaryIO, Iterable, Iterator, Mapping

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
_GIB = 1024 * 1024 * 1024
_MIB = 1024 * 1024
_MAX_EXTRACTOR_TIMEOUT_SECONDS = 30 * 60
_EXTRACTOR_POLL_SECONDS = 0.05
_PROCESS_TERMINATE_GRACE_SECONDS = 2.0
_MAX_EXTRACTOR_OUTPUT_BYTES = 64 * 1024
_RESOURCE_GUARD_EXIT_CODES = frozenset({42, 43})
_TRACE_COVERAGE_STATUSES = frozenset({"complete", "partial", "unknown"})
_TRACE_LOSS_STATUSES = frozenset({"verified_zero", "loss_detected", "unknown"})
_CorrelationRow = tuple[int, int, int | None, int | None, int | None]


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
        cancellation_event: threading.Event | None = None,
        max_private_memory_gb: float = 22.0,
        min_available_ram_gb: float = 2.0,
        min_available_commit_gb: float = 4.0,
        start_available_ram_gb: float = 6.0,
        start_available_commit_gb: float = 24.0,
        max_etl_bytes: int = _GIB,
        max_output_bytes: int = 32 * _MIB,
    ) -> EtwExtractionResult:
        started = time.monotonic()
        if sys.platform != "win32":
            return EtwExtractionResult("platform_unavailable", None, None, None)
        if not self.executable_path.is_file():
            return EtwExtractionResult("extractor_unavailable", None, None, None)
        if cancellation_event is not None and cancellation_event.is_set():
            return EtwExtractionResult("cancelled", None, None, None)
        trace = Path(etl_path).expanduser().absolute()
        destination = Path(output_directory).expanduser().absolute()
        try:
            trace_stat = trace.lstat()
        except OSError:
            return EtwExtractionResult("etl_unavailable", None, None, None)
        if not stat.S_ISREG(trace_stat.st_mode) or _path_is_linklike(trace):
            return EtwExtractionResult("etl_unavailable", None, None, None)
        if not _positive_int(max_etl_bytes) or not _positive_int(max_output_bytes):
            return EtwExtractionResult("invalid_limits", None, None, None)
        if trace_stat.st_size > max_etl_bytes:
            return EtwExtractionResult("etl_too_large", None, None, None)
        if not _valid_extractor_options(
            timeout_seconds,
            max_private_memory_gb,
            min_available_ram_gb,
            min_available_commit_gb,
            start_available_ram_gb,
            start_available_commit_gb,
        ):
            return EtwExtractionResult("invalid_limits", None, None, None)

        # Scale the static worst-case budget down to the actual trace size so
        # ordinary small captures are not rejected on gaming PCs, while the
        # large-ETL behavior is unchanged.
        scaled_private, scaled_start_ram, scaled_start_commit = _scaled_extraction_limits(
            trace_stat.st_size
        )
        max_private_memory_gb = min(float(max_private_memory_gb), scaled_private)
        start_available_ram_gb = min(float(start_available_ram_gb), scaled_start_ram)
        start_available_commit_gb = min(float(start_available_commit_gb), scaled_start_commit)

        if _path_is_linklike(destination):
            return EtwExtractionResult("output_path_unsafe", None, None, None)
        if destination.exists():
            if not destination.is_dir():
                return EtwExtractionResult("output_unavailable", None, None, None)
            try:
                if any(destination.iterdir()):
                    return EtwExtractionResult("output_not_empty", None, None, None)
            except OSError:
                return EtwExtractionResult("output_unavailable", None, None, None)
        try:
            headroom = _read_windows_resource_headroom()
        except Exception:
            return EtwExtractionResult("skipped_resource_limit", None, None, None)
        if headroom is None:
            return EtwExtractionResult("skipped_resource_limit", None, None, None)
        available_ram, available_commit = headroom
        if (
            available_ram < _gb_to_bytes(start_available_ram_gb)
            or available_commit < _gb_to_bytes(start_available_commit_gb)
        ):
            return EtwExtractionResult("skipped_resource_limit", None, None, None)

        try:
            destination.mkdir(parents=True, exist_ok=True)
        except OSError:
            return EtwExtractionResult("output_unavailable", None, None, None)
        if _path_is_linklike(destination) or not destination.is_dir():
            return EtwExtractionResult("output_path_unsafe", None, None, None)
        try:
            if any(destination.iterdir()):
                return EtwExtractionResult("output_not_empty", None, None, None)
        except OSError:
            return EtwExtractionResult("output_path_unsafe", None, None, None)
        destination_identity = _directory_identity(destination)
        if destination_identity is None:
            return EtwExtractionResult("output_path_unsafe", None, None, None)

        try:
            current_trace_stat = trace.lstat()
        except OSError:
            _clean_private_directory(destination, destination_identity)
            return EtwExtractionResult("etl_unavailable", str(destination), None, _elapsed_ms(started))
        if (
            not stat.S_ISREG(current_trace_stat.st_mode)
            or _path_is_linklike(trace)
            or current_trace_stat.st_size > max_etl_bytes
            or current_trace_stat.st_size != trace_stat.st_size
            or current_trace_stat.st_mtime_ns != trace_stat.st_mtime_ns
            or (current_trace_stat.st_dev, current_trace_stat.st_ino) != (trace_stat.st_dev, trace_stat.st_ino)
        ):
            _clean_private_directory(destination, destination_identity)
            return EtwExtractionResult("etl_changed", str(destination), None, _elapsed_ms(started))
        if cancellation_event is not None and cancellation_event.is_set():
            _clean_private_directory(destination, destination_identity)
            return EtwExtractionResult("cancelled", str(destination), None, _elapsed_ms(started))

        effective_timeout = min(float(timeout_seconds), _MAX_EXTRACTOR_TIMEOUT_SECONDS)
        argv = [
            str(self.executable_path),
            str(trace),
            str(destination),
            "--target-exe",
            target_executable,
            "--max-private-memory-gb",
            _format_gb(max_private_memory_gb),
            "--min-available-ram-gb",
            _format_gb(min_available_ram_gb),
            "--min-available-commit-gb",
            _format_gb(min_available_commit_gb),
        ]
        try:
            process = subprocess.Popen(
                argv,
                shell=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                close_fds=True,
            )
        except (OSError, subprocess.SubprocessError):
            _clean_private_directory(destination, destination_identity)
            return EtwExtractionResult("extractor_start_failed", str(destination), None, _elapsed_ms(started))

        stdout_buffer = bytearray()
        stderr_buffer = bytearray()
        drainers: list[threading.Thread] = []
        try:
            drainers.append(_start_pipe_drainer(process.stdout, stdout_buffer))
            drainers.append(_start_pipe_drainer(process.stderr, stderr_buffer))
        except Exception:
            _terminate_exact_process(process)
            returncode = _process_returncode(process)
            _join_drainers(tuple(drainers))
            _clean_private_directory(destination, destination_identity)
            return EtwExtractionResult(
                "extractor_monitor_failed",
                str(destination),
                returncode,
                _elapsed_ms(started),
                _decode_bounded(stdout_buffer),
                _decode_bounded(stderr_buffer),
            )
        failure_status: str | None = None
        returncode: int | None = None
        deadline = time.monotonic() + effective_timeout
        while True:
            if cancellation_event is not None and cancellation_event.is_set():
                failure_status = "cancelled"
                break
            try:
                total_bytes, output_safe = _directory_usage(destination, destination_identity)
            except OSError:
                total_bytes, output_safe = 0, False
            if not output_safe:
                failure_status = "output_path_unsafe"
                break
            if total_bytes > max_output_bytes:
                failure_status = "output_limit_exceeded"
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                failure_status = "timeout"
                break
            try:
                returncode = process.poll()
            except (OSError, subprocess.SubprocessError):
                failure_status = "extractor_monitor_failed"
                break
            if returncode is not None:
                break
            if cancellation_event is not None:
                cancellation_event.wait(min(_EXTRACTOR_POLL_SECONDS, remaining))
            else:
                time.sleep(min(_EXTRACTOR_POLL_SECONDS, remaining))

        if failure_status is not None:
            _terminate_exact_process(process)
            returncode = _process_returncode(process)
            _join_drainers(drainers)
            _clean_private_directory(destination, destination_identity)
            return EtwExtractionResult(
                failure_status,
                str(destination),
                returncode,
                _elapsed_ms(started),
                _decode_bounded(stdout_buffer),
                _decode_bounded(stderr_buffer),
            )

        try:
            returncode = process.wait()
        except (OSError, subprocess.SubprocessError):
            _terminate_exact_process(process)
            _join_drainers(drainers)
            _clean_private_directory(destination, destination_identity)
            return EtwExtractionResult(
                "extractor_monitor_failed", str(destination), _process_returncode(process),
                _elapsed_ms(started), _decode_bounded(stdout_buffer), _decode_bounded(stderr_buffer),
            )
        _join_drainers(drainers)
        if returncode in _RESOURCE_GUARD_EXIT_CODES:
            _clean_private_directory(destination, destination_identity)
            status = "skipped_resource_limit"
        elif returncode != 0:
            _clean_private_directory(destination, destination_identity)
            status = "extract_failed"
        else:
            try:
                total_bytes, output_safe = _directory_usage(destination, destination_identity)
            except OSError:
                total_bytes, output_safe = 0, False
            if not output_safe:
                _clean_private_directory(destination, destination_identity)
                status = "output_path_unsafe"
            elif total_bytes > max_output_bytes:
                _clean_private_directory(destination, destination_identity)
                status = "output_limit_exceeded"
            else:
                status = "extracted"
        return EtwExtractionResult(
            status,
            str(destination),
            returncode,
            _elapsed_ms(started),
            _decode_bounded(stdout_buffer),
            _decode_bounded(stderr_buffer),
        )


def _read_windows_resource_headroom() -> tuple[int, int] | None:
    """Return available physical RAM and pagefile/commit headroom in bytes."""

    if sys.platform != "win32":
        return None
    try:
        import ctypes

        class MemoryStatusEx(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        global_memory_status = kernel32.GlobalMemoryStatusEx
        global_memory_status.argtypes = [ctypes.POINTER(MemoryStatusEx)]
        global_memory_status.restype = ctypes.c_int
        status = MemoryStatusEx()
        status.dwLength = ctypes.sizeof(MemoryStatusEx)
        if not global_memory_status(ctypes.byref(status)):
            return None
        return int(status.ullAvailPhys), int(status.ullAvailPageFile)
    except Exception:
        # Missing APIs, ctypes errors, and unexpected structure failures must
        # all fail closed before launching the large ETL consumer.
        return None


def _valid_extractor_options(
    timeout_seconds: float,
    max_private_memory_gb: float,
    min_available_ram_gb: float,
    min_available_commit_gb: float,
    start_available_ram_gb: float,
    start_available_commit_gb: float,
) -> bool:
    values = (
        timeout_seconds,
        max_private_memory_gb,
        min_available_ram_gb,
        min_available_commit_gb,
        start_available_ram_gb,
        start_available_commit_gb,
    )
    try:
        if any(not isinstance(value, (int, float)) or isinstance(value, bool) for value in values):
            return False
        if any(not math.isfinite(value) for value in values):
            return False
        return (
            timeout_seconds > 0
            and max_private_memory_gb >= 1
            and min_available_ram_gb >= 1
            and min_available_commit_gb >= 1
            and start_available_ram_gb >= 0
            and start_available_commit_gb >= 0
        )
    except (TypeError, OverflowError):
        return False


def _positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _gb_to_bytes(value: float) -> int:
    return int(float(value) * _GIB)


def _scaled_extraction_limits(etl_size_bytes: int) -> tuple[float, float, float]:
    """Scale the extractor memory budget to the trace size.

    The static 22 GiB child cap / 24 GiB commit gate protects worst-case
    (1 GiB ETL) runs, but it blocks small captures on ordinary gaming PCs.
    TraceProcessing memory grows roughly with input size, so small ETLs get
    small budgets while the large-ETL behavior is unchanged.
    """

    gib = etl_size_bytes / _GIB
    return (
        min(22.0, max(4.0, math.ceil(gib * 16))),
        min(6.0, max(2.0, math.ceil(gib * 8))),
        min(24.0, max(6.0, math.ceil(gib * 32))),
    )


def _format_gb(value: float) -> str:
    return format(float(value), ".15g")


def _path_is_linklike(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & reparse)


def _directory_identity(path: Path) -> tuple[int, int] | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    if not stat.S_ISDIR(info.st_mode) or _path_is_linklike(path):
        return None
    return int(info.st_dev), int(info.st_ino)


def _directory_usage(path: Path, expected_identity: tuple[int, int] | None = None) -> tuple[int, bool]:
    """Measure regular files below a private output dir without following links."""

    identity = _directory_identity(path)
    if identity is None or (expected_identity is not None and identity != expected_identity):
        return 0, False
    total = 0
    pending = [path]
    while pending:
        current = pending.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            return total, False
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                return total, False
            attributes = getattr(info, "st_file_attributes", 0)
            reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            if stat.S_ISLNK(info.st_mode) or attributes & reparse:
                return total, False
            if stat.S_ISDIR(info.st_mode):
                pending.append(Path(entry.path))
            elif stat.S_ISREG(info.st_mode):
                total += int(info.st_size)
            else:
                return total, False
    if _directory_identity(path) != identity:
        return total, False
    return total, True


def _clean_private_directory(path: Path, expected_identity: tuple[int, int] | None = None) -> None:
    """Remove only entries below the original output directory, never links."""

    identity = _directory_identity(path)
    if identity is None or (expected_identity is not None and identity != expected_identity):
        return

    def remove_entry(entry_path: Path) -> None:
        try:
            info = entry_path.lstat()
        except FileNotFoundError:
            return
        except OSError:
            return
        attributes = getattr(info, "st_file_attributes", 0)
        reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        is_reparse = bool(attributes & reparse)
        if is_reparse:
            try:
                if stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode):
                    entry_path.rmdir()
                else:
                    entry_path.unlink()
            except OSError:
                return
        elif stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode):
            try:
                for child in entry_path.iterdir():
                    remove_entry(child)
                entry_path.rmdir()
            except OSError:
                return
        else:
            try:
                entry_path.unlink()
            except OSError:
                return

    try:
        for child in path.iterdir():
            remove_entry(child)
    except OSError:
        return
    if _directory_identity(path) != identity:
        return


def _start_pipe_drainer(pipe: BinaryIO | None, buffer: bytearray) -> threading.Thread:
    def drain() -> None:
        if pipe is None:
            return
        try:
            while True:
                chunk = pipe.read(8192)
                if not chunk:
                    return
                remaining = _MAX_EXTRACTOR_OUTPUT_BYTES - len(buffer)
                if remaining > 0:
                    buffer.extend(chunk[:remaining])
        except (OSError, ValueError):
            return

    thread = threading.Thread(target=drain, name="perflens-etl-output-drain", daemon=True)
    thread.start()
    return thread


def _join_drainers(threads: tuple[threading.Thread, ...]) -> None:
    for thread in threads:
        thread.join(timeout=1.0)


def _decode_bounded(value: bytearray) -> str:
    return bytes(value).decode("utf-8", errors="replace")[:_MAX_EXTRACTOR_OUTPUT_BYTES]


def _terminate_exact_process(process: subprocess.Popen[bytes]) -> None:
    """Stop and reap only the exact child object returned by Popen."""

    try:
        if process.poll() is not None:
            return
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        process.terminate()
    except (OSError, ProcessLookupError, subprocess.SubprocessError):
        pass
    try:
        process.wait(timeout=_PROCESS_TERMINATE_GRACE_SECONDS)
        return
    except subprocess.TimeoutExpired:
        pass
    except (OSError, ProcessLookupError, subprocess.SubprocessError):
        return
    try:
        process.kill()
    except (OSError, ProcessLookupError, subprocess.SubprocessError):
        pass
    try:
        process.wait()
    except (OSError, ProcessLookupError, subprocess.SubprocessError):
        pass


def _process_returncode(process: subprocess.Popen[bytes]) -> int | None:
    try:
        return process.poll()
    except (OSError, subprocess.SubprocessError):
        return getattr(process, "returncode", None)


def _elapsed_ms(started: float) -> float:
    return (time.monotonic() - started) * 1000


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
    """Compare ETW observations around each candidate, without causality claims.

    A duration can intersect multiple segments. Full-window counts count each
    row once. DPC overlap is elapsed coverage, while CPU time adds the clipped
    duration of each recorded interval.
    """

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

    indexed: dict[str, list[_CorrelationRow]] = {category: [] for category in _SOURCE_FILES}
    for record in records:
        if not isinstance(record, EtwNormalizedRecord) or record.category not in indexed:
            continue
        start_ns = record.start_utc_ns if record.start_utc_ns is not None else record.timestamp_utc_ns
        stop_ns = start_ns + (record.duration_ns or 0)
        service_time = _optional_int((record.metrics or {}).get("service_time_ns"))
        indexed[record.category].append((start_ns, stop_ns, record.process_id, record.duration_ns, service_time))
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
    indexes: dict[str, tuple[list[_CorrelationRow], list[int], list[int]]] = {}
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
        during_stop = min(right, event_ns + round(candidate.frame_time_ms * 1_000_000))
        # A point belongs to the segment starting at its timestamp. The
        # final segment also owns the outer right endpoint of the window.
        segments = (
            ("before", left, event_ns, False),
            ("during_frame", event_ns, during_stop, False),
            ("after", during_stop, right, True),
        )
        corroborating_categories = 0
        for category in _SOURCE_FILES:
            values, starts, prefix_max_stop = indexes[category]
            matching = _overlapping(values, starts, prefix_max_stop, left, right)
            observation[f"{category}_count"] = len(matching)
            segment_matches: dict[str, list[_CorrelationRow]] = {}
            for segment, segment_start, segment_stop, include_stop in segments:
                matched = _overlapping(
                    values, starts, prefix_max_stop, segment_start, segment_stop,
                    include_stop=include_stop,
                )
                segment_matches[segment] = matched
                observation[f"{category}_{segment}_count"] = len(matched)
            if category not in available:
                continue
            if not matching and absence_evidence_allowed and not partial_window:
                counter.append(f"No {category.replace('_', ' ')} observation overlapped the correlation window.")
            if category == "disk_io":
                slow_rows = [row for row in matching if (row[4] or 0) >= 5_000_000]
                observation["disk_io_over_5ms_count"] = len(slow_rows)
                slow_by_segment = {
                    segment: sum((service or 0) >= 5_000_000 for _start, _stop, _pid, _duration, service in matched)
                    for segment, matched in segment_matches.items()
                }
                for segment, count in slow_by_segment.items():
                    observation[f"disk_io_over_5ms_{segment}_count"] = count
                relevant = sum(_overlaps_window(row, left, during_stop, include_stop=False) for row in slow_rows)
                if relevant:
                    support.append(f"{relevant} disk I/O operation(s) lasted at least 5 ms before or during the candidate frame.")
                    corroborating_categories += 1
            elif category == "hard_fault":
                relevant = len(segment_matches["before"]) + len(segment_matches["during_frame"])
                if relevant:
                    support.append(f"{relevant} hard fault(s) occurred before or during the candidate frame.")
                    corroborating_categories += 1
            elif category == "dpc_isr":
                elapsed_ns, cpu_ns = _interval_durations(matching, left, right)
                observation["dpc_isr_overlap_ms"] = elapsed_ns / 1_000_000
                observation["dpc_isr_cpu_time_ms"] = cpu_ns / 1_000_000
                relevant_overlap = 0
                for segment, segment_start, segment_stop, _include_stop in segments:
                    duration_ns, segment_cpu_ns = _interval_durations(
                        segment_matches[segment], segment_start, segment_stop,
                    )
                    observation[f"dpc_isr_{segment}_overlap_ms"] = duration_ns / 1_000_000
                    observation[f"dpc_isr_{segment}_cpu_time_ms"] = segment_cpu_ns / 1_000_000
                    if segment in {"before", "during_frame"}:
                        relevant_overlap += duration_ns
                if elapsed_ns >= 5_000_000:
                    support.append(f"DPC/ISR intervals overlapped {elapsed_ns / 1_000_000:.2f} ms of the window.")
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
    rows: list[_CorrelationRow],
    starts: list[int],
    prefix_max_stop: list[int],
    start_ns: int,
    stop_ns: int,
    *,
    include_stop: bool = True,
) -> list[_CorrelationRow]:
    first = bisect_left(prefix_max_stop, start_ns)
    last = bisect_left(starts, stop_ns + int(include_stop))
    return [
        row for row in rows[first:last]
        if _overlaps_window(row, start_ns, stop_ns, include_stop=include_stop)
    ]


def _overlaps_window(row: _CorrelationRow, start_ns: int, stop_ns: int, *, include_stop: bool) -> bool:
    start, stop, _, duration, _ = row
    if not duration:
        if include_stop:
            return start_ns <= start <= stop_ns
        return start_ns <= start < stop_ns
    return max(start, start_ns) < min(stop, stop_ns)


def _interval_durations(rows: list[_CorrelationRow], start_ns: int, stop_ns: int) -> tuple[int, int]:
    """Return elapsed union and accumulated CPU time for rows sorted by start.

    The CPU total adds recorded durations and has no per-CPU attribution.
    """
    elapsed_ns = cpu_ns = 0
    covered_until = start_ns
    for start, stop, _pid, _duration, _service in rows:
        start, stop = max(start, start_ns), min(stop, stop_ns)
        if stop <= start:
            continue
        cpu_ns += stop - start
        elapsed_ns += max(0, stop - max(start, covered_until))
        covered_until = max(covered_until, stop)
    return elapsed_ns, cpu_ns


def _prefix_max_stops(values: list[_CorrelationRow]) -> list[int]:
    maximum = -1
    result: list[int] = []
    for _start, stop, _pid, _duration, _service in values:
        maximum = max(maximum, stop)
        result.append(maximum)
    return result


def _unavailable(available: frozenset[str]) -> tuple[str, ...]:
    return tuple(f"{category} data was not present in the ETW export." for category in _SOURCE_FILES if category not in available)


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
