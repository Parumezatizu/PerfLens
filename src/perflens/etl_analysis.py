"""Safe product-facing wrapper for the shared WPR ETL analysis core.

The wrapper accepts an already extracted TraceProcessing Raw directory. It
does not read ETL files, run an extractor, or expose extractor rows. It bounds
and validates the fixed export files before invoking the shared analyzer,
then stores a deterministic, separate analysis Artifact.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import stat
import tempfile
import zlib
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Literal, Mapping

from .artifact_store import ArtifactStoreError, FilesystemArtifactStore, RunManifest
from .domain import Artifact
from .etl_analysis_core import (
    ANALYSIS_RESULT_SCHEMA_VERSION,
    ANALYSIS_VERSION,
    AnalysisResult,
    analyze_raw_export,
)


ETL_ANALYSIS_FORMAT = "perflens.etl-analysis"
ETL_ANALYSIS_SCHEMA_VERSION = "3"
ETL_ANALYSIS_PRODUCER = "perflens-etl-analysis-v3"

_COVERAGE_STATUSES = frozenset({"complete", "partial", "unknown"})
_LOSS_STATUSES = frozenset({"verified_zero", "loss_detected", "unknown"})
_CATEGORIES = frozenset("ABCDEFG")
_EVIDENCE_CODES = frozenset({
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
_CANDIDATE_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
_PROFILE_NAMES = frozenset({"stutterlight.wprp", "stutterlight.light"})
_LIMITATION_CODES = frozenset({
    "candidate_only",
    "etl_relative_time",
    "coverage_unverified",
    "loss_detected",
    "loss_unverified",
    "input_quality_incomplete",
})
_WITHHELD_REASON_CODES = frozenset({
    "title_specific_rule",
    "category_evidence_missing",
    "negative_evidence_incomplete",
    "coverage_unverified",
    "loss_detected",
    "loss_unverified",
    "required_input_incomplete",
    "category_unknown",
    "invalid_analyzer_category",
})
_SKIP_REASON_CODES = frozenset({
    "run_manifest_unavailable",
    "source_etl_unavailable",
    "source_etl_not_registered",
    "invalid_trace_quality",
    "raw_export_unavailable",
    "unsafe_export_directory",
    "unsafe_file_type",
    "raw_read_error",
    "metadata_size_limit",
    "compressed_file_limit",
    "decompressed_file_limit",
    "decompressed_total_limit",
    "row_limit",
    "line_length_limit",
    "gzip_integrity_error",
    "analysis_failed",
    "unsupported_analyzer_result",
    "analysis_artifact_size_limit",
    "analysis_persist_failed",
    "analysis_persist_validation_failed",
    "history_cancelled",
    "history_run_ineligible",
    "source_etl_ambiguous",
    "source_etl_metadata_missing",
    "etl_size_limit",
    "extractor_unavailable",
    "target_identity_unavailable",
    "scratch_directory_unavailable",
    "scratch_space_insufficient",
    "source_etl_integrity_mismatch",
    "extractor_failed",
    "extractor_resource_limit",
    "extractor_output_limit",
    "extractor_timeout",
    "extractor_platform_unavailable",
    "history_io_failed",
})

# Only these filenames are opened. Unknown files in an export directory are
# ignored and never traversed or serialized.
_JSONL_FILES = (
    "processes.jsonl",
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
_GZIP_FILES = frozenset(name for name in _JSONL_FILES if name.endswith(".gz"))
_KNOWN_FILES = ("metadata.json", *_JSONL_FILES)
_NEGATIVE_EVIDENCE_FILES = (
    "system_cpu_bins.jsonl.gz",
    "cpu_scheduling.jsonl.gz",
    "ready_threads.jsonl.gz",
    "disk_io.jsonl.gz",
    "hard_faults.jsonl.gz",
    "dpc_isr.jsonl.gz",
)
_B_EVIDENCE_FILES = (
    "system_cpu_bins.jsonl.gz",
    "cpu_scheduling.jsonl.gz",
    "ready_threads.jsonl.gz",
)
_PARSE_FAILURES_BY_FILE = {
    "system_cpu_bins.jsonl.gz": "context_switch_parse_failures",
    "cpu_scheduling.jsonl.gz": "context_switch_parse_failures",
    "ready_threads.jsonl.gz": "ready_thread_parse_failures",
}
_MAX_STORED_ARTIFACT_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class EtlAnalysisLimits:
    """Resource bounds for one fixed TraceProcessing Raw export."""

    max_compressed_file_bytes: int = 16 * 1024 * 1024
    max_decompressed_file_bytes: int = 32 * 1024 * 1024
    max_total_decompressed_bytes: int = 64 * 1024 * 1024
    max_total_rows: int = 25_000
    max_line_bytes: int = 256 * 1024
    max_metadata_bytes: int = 1024 * 1024

    def __post_init__(self) -> None:
        for name in (
            "max_compressed_file_bytes",
            "max_decompressed_file_bytes",
            "max_total_decompressed_bytes",
            "max_total_rows",
            "max_line_bytes",
            "max_metadata_bytes",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True, slots=True)
class EtlInputFileQuality:
    """Bounded quality information for one known extractor output."""

    filename: str
    status: Literal["available", "missing", "empty", "incomplete"]
    rows: int | None
    malformed_rows: int
    parse_failure_code: str | None = None
    parse_failure_count: int | None = None


@dataclass(frozen=True, slots=True)
class EtlWithheldClassification:
    category: str
    reason_code: str


@dataclass(frozen=True, slots=True)
class EtlAnalysisCandidate:
    """Product classification and both confidence meanings for one candidate.

    ``confidence`` retains its existing meaning: the shared analyzer's
    confidence in its hypothesis. ``product_confidence`` reflects the final
    product category after evidence-completeness gates.
    """

    candidate_id: str
    start_rel_ns: int
    stop_rel_ns: int
    analyzer_category: str
    category: str
    confidence: str
    evidence_codes: tuple[str, ...]
    withheld: tuple[EtlWithheldClassification, ...] = ()
    product_confidence: str = "unknown"

    @property
    def analyzer_confidence(self) -> str:
        """Explicit alias for the backwards-compatible analyzer confidence."""

        return self.confidence


@dataclass(frozen=True, slots=True)
class EtlAnalysisOutcome:
    status: str
    reason_code: str | None
    run_id: str | None
    source_etl_artifact_id: str | None
    source_etl_sha256: str | None
    artifact: Artifact | None
    manifest: RunManifest | None
    candidates: tuple[EtlAnalysisCandidate, ...]
    input_quality: tuple[EtlInputFileQuality, ...]
    limitation_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _ScannedFile:
    filename: str
    status: Literal["available", "missing", "empty", "incomplete"]
    compressed_bytes: int
    decompressed_bytes: int
    rows: int | None
    sha256: str | None


@dataclass(frozen=True, slots=True)
class _ExtractorParseFailures:
    context_switch_parse_failures: int | None
    ready_thread_parse_failures: int | None


class _ResourceRejected(Exception):
    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


def skipped_outcome(
    status: str,
    fixed_reason_code: str,
    source_etl_id: str | None = None,
    source_etl_sha256: str | None = None,
    *,
    run_id: str | None = None,
) -> EtlAnalysisOutcome:
    """Create a data-free outcome for a skipped or unavailable analysis."""

    if not isinstance(status, str) or status not in {"skipped", "unavailable", "resource_rejected", "failed"}:
        raise ValueError("status must be a supported fixed outcome status")
    if not isinstance(fixed_reason_code, str) or fixed_reason_code not in _SKIP_REASON_CODES:
        raise ValueError("fixed_reason_code is not a supported fixed code")
    safe_id = source_etl_id if isinstance(source_etl_id, str) and _CANDIDATE_ID.fullmatch(source_etl_id) else None
    safe_sha = source_etl_sha256 if isinstance(source_etl_sha256, str) and re.fullmatch(r"[0-9a-f]{64}", source_etl_sha256) else None
    safe_run = run_id if isinstance(run_id, str) and _CANDIDATE_ID.fullmatch(run_id) else None
    return EtlAnalysisOutcome(
        status=status,
        reason_code=fixed_reason_code,
        run_id=safe_run,
        source_etl_artifact_id=safe_id,
        source_etl_sha256=safe_sha,
        artifact=None,
        manifest=None,
        candidates=(),
        input_quality=(),
        limitation_codes=(fixed_reason_code,),
    )


def _regular_open(path: Path) -> Any:
    """Open one fixed path without following a final-component symlink."""

    flags = os.O_RDONLY
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise _ResourceRejected("unsafe_file_type") from exc
    try:
        info = os.fstat(fd)
        if not _is_regular(info):
            raise _ResourceRejected("unsafe_file_type")
        return os.fdopen(fd, "rb")
    except Exception:
        os.close(fd)
        raise


def _is_reparse_point(info: os.stat_result) -> bool:
    # Windows junctions and other reparse points may not report as symlinks.
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & 0x400)


def _is_regular(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and not _is_reparse_point(info)


def _scan_stream(
    stream: Any,
    *,
    filename: str,
    is_gzip: bool,
    limits: EtlAnalysisLimits,
    running_total: list[int],
    running_rows: list[int],
) -> tuple[int, int | None, str]:
    digest = hashlib.sha256()
    decompressed = 0
    rows = 0
    line_bytes = 0
    try:
        if is_gzip:
            reader = gzip.GzipFile(fileobj=stream, mode="rb")
        else:
            reader = stream
        while True:
            chunk = reader.read(64 * 1024)
            if not chunk:
                break
            decompressed += len(chunk)
            running_total[0] += len(chunk)
            if decompressed > limits.max_decompressed_file_bytes:
                raise _ResourceRejected("decompressed_file_limit")
            if running_total[0] > limits.max_total_decompressed_bytes:
                raise _ResourceRejected("decompressed_total_limit")
            digest.update(chunk)
            newline_count = chunk.count(b"\n")
            running_rows[0] += newline_count
            rows += newline_count
            if running_rows[0] > limits.max_total_rows:
                raise _ResourceRejected("row_limit")
            pieces = chunk.split(b"\n")
            if len(pieces) == 1:
                line_bytes += len(chunk)
                if line_bytes > limits.max_line_bytes:
                    raise _ResourceRejected("line_length_limit")
            else:
                if line_bytes + len(pieces[0]) > limits.max_line_bytes:
                    raise _ResourceRejected("line_length_limit")
                if any(len(piece) > limits.max_line_bytes for piece in pieces[1:-1]):
                    raise _ResourceRejected("line_length_limit")
                line_bytes = len(pieces[-1])
                if line_bytes > limits.max_line_bytes:
                    raise _ResourceRejected("line_length_limit")
        if decompressed and line_bytes:
            rows += 1
            running_rows[0] += 1
            if running_rows[0] > limits.max_total_rows:
                raise _ResourceRejected("row_limit")
        if line_bytes > limits.max_line_bytes:
            raise _ResourceRejected("line_length_limit")
        return decompressed, rows if filename in _JSONL_FILES else None, digest.hexdigest()
    except _ResourceRejected:
        raise
    except (EOFError, OSError, gzip.BadGzipFile, zlib.error) as exc:
        raise _ResourceRejected("gzip_integrity_error" if is_gzip else "raw_read_error") from exc
    finally:
        if is_gzip:
            try:
                reader.close()
            except Exception:
                pass


def _copy_bounded(stream: Any, target: Path, maximum: int, reason_code: str) -> int:
    copied = 0
    try:
        with target.open("xb") as output:
            while True:
                chunk = stream.read(64 * 1024)
                if not chunk:
                    break
                copied += len(chunk)
                if copied > maximum:
                    raise _ResourceRejected(reason_code)
                output.write(chunk)
    except _ResourceRejected:
        raise
    except OSError as exc:
        raise _ResourceRejected("raw_read_error") from exc
    return copied


def _parse_extractor_parse_failures(metadata: bytes | None) -> _ExtractorParseFailures:
    if metadata is None:
        return _ExtractorParseFailures(None, None)
    try:
        parsed = json.loads(metadata.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        return _ExtractorParseFailures(None, None)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("counters"), dict):
        return _ExtractorParseFailures(None, None)
    counters = parsed["counters"]

    def value(name: str) -> int | None:
        count = counters.get(name)
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            return None
        return count

    # WprEtlExtractor uses JsonSerializerDefaults.Web with IncludeFields, so
    # these are the serialized camelCase names of its two parse-failure fields.
    return _ExtractorParseFailures(
        context_switch_parse_failures=value("contextSwitchParseFailures"),
        ready_thread_parse_failures=value("readyThreadParseFailures"),
    )


def _scan_raw_export(
    raw_directory: str | Path,
    snapshot_directory: str | Path,
    limits: EtlAnalysisLimits,
) -> tuple[tuple[_ScannedFile, ...], str, int | None, _ExtractorParseFailures]:
    root = Path(raw_directory)
    snapshot_root = Path(snapshot_directory)
    try:
        root_info = root.lstat()
    except OSError as exc:
        raise _ResourceRejected("raw_export_unavailable") from exc
    if stat.S_ISLNK(root_info.st_mode) or _is_reparse_point(root_info) or not stat.S_ISDIR(root_info.st_mode):
        raise _ResourceRejected("unsafe_export_directory")

    files: list[_ScannedFile] = []
    total_bytes = [0]
    total_rows = [0]
    fingerprint = hashlib.sha256()
    export_schema_version: int | None = None
    extractor_failures = _ExtractorParseFailures(None, None)
    for filename in _KNOWN_FILES:
        path = root / filename
        snapshot_path = snapshot_root / filename
        try:
            info = path.lstat()
        except FileNotFoundError:
            files.append(_ScannedFile(filename, "missing", 0, 0, None, None))
            fingerprint.update(f"{filename}\0missing\0".encode("ascii"))
            continue
        except OSError as exc:
            raise _ResourceRejected("raw_read_error") from exc
        if stat.S_ISLNK(info.st_mode) or not _is_regular(info):
            raise _ResourceRejected("unsafe_file_type")
        max_bytes = limits.max_metadata_bytes if filename == "metadata.json" else limits.max_compressed_file_bytes
        if info.st_size > max_bytes:
            raise _ResourceRejected("metadata_size_limit" if filename == "metadata.json" else "compressed_file_limit")
        try:
            stream = _regular_open(path)
        except _ResourceRejected:
            raise
        with stream:
            if filename == "metadata.json":
                if os.fstat(stream.fileno()).st_size > limits.max_metadata_bytes:
                    raise _ResourceRejected("metadata_size_limit")
                _copy_bounded(stream, snapshot_path, limits.max_metadata_bytes, "metadata_size_limit")
                raw = snapshot_path.read_bytes()
                digest = hashlib.sha256(raw).hexdigest()
                if raw:
                    try:
                        parsed = json.loads(raw.decode("utf-8"))
                        if not isinstance(parsed, dict):
                            raise ValueError
                    except (UnicodeError, json.JSONDecodeError, ValueError):
                        files.append(_ScannedFile(filename, "incomplete", len(raw), len(raw), None, digest))
                    else:
                        value = parsed.get("schema_version")
                        if isinstance(value, int) and not isinstance(value, bool) and value == 1:
                            export_schema_version = value
                            extractor_failures = _parse_extractor_parse_failures(raw)
                        files.append(_ScannedFile(filename, "available", len(raw), len(raw), None, digest))
                else:
                    files.append(_ScannedFile(filename, "empty", 0, 0, None, digest))
                fingerprint.update(filename.encode("ascii") + b"\0" + digest.encode("ascii") + b"\0")
                continue
            # Copy first, under the same bound used for the source file. Both
            # validation and analysis then consume this exact private snapshot.
            actual_size = os.fstat(stream.fileno()).st_size
            if actual_size > max_bytes:
                raise _ResourceRejected("compressed_file_limit")
            copied_size = _copy_bounded(stream, snapshot_path, max_bytes, "compressed_file_limit")
        with snapshot_path.open("rb") as snapshot_stream:
            decompressed, rows, digest = _scan_stream(
                snapshot_stream,
                filename=filename,
                is_gzip=filename in _GZIP_FILES,
                limits=limits,
                running_total=total_bytes,
                running_rows=total_rows,
            )
            status: Literal["available", "missing", "empty"] = "available" if decompressed else "empty"
            files.append(_ScannedFile(filename, status, copied_size, decompressed, rows, digest))
            fingerprint.update(filename.encode("ascii") + b"\0" + digest.encode("ascii") + b"\0")
    return tuple(files), fingerprint.hexdigest(), export_schema_version, extractor_failures


def _source_identity(
    store: FilesystemArtifactStore, run_id: str, source_etl: Artifact | None
) -> tuple[RunManifest | None, Artifact | None, EtlAnalysisOutcome | None]:
    try:
        manifest = store.read_manifest(run_id)
    except Exception:
        return None, None, skipped_outcome("unavailable", "run_manifest_unavailable", run_id=run_id)
    if source_etl is None or not isinstance(source_etl, Artifact):
        return manifest, None, skipped_outcome("unavailable", "source_etl_unavailable", run_id=run_id)
    registered = next((item for item in manifest.artifacts if item.artifact_id == source_etl.artifact_id), None)
    if (
        registered is None
        or registered != source_etl
        or registered.run_id != run_id
        or registered.role != "raw_capture"
        or registered.source != "wpr"
        or registered.content_type != "application/x-etl"
        or registered.sha256 is None
        or registered.size_bytes is None
    ):
        return manifest, None, skipped_outcome(
            "unavailable",
            "source_etl_not_registered",
            source_etl.artifact_id,
            source_etl.sha256,
            run_id=run_id,
        )
    return manifest, registered, None


def _safe_profile(value: str | None) -> str:
    if not isinstance(value, str):
        return "unknown"
    name = value.replace("\\", "/").rsplit("/", 1)[-1].casefold()
    return "StutterLight.wprp" if name in _PROFILE_NAMES else "unknown"


def _safe_version(value: str | None) -> str:
    return value if isinstance(value, str) and _VERSION.fullmatch(value) else "unknown"


def _file_quality(
    scanned: tuple[_ScannedFile, ...],
    quality: Any | None,
    extractor_failures: _ExtractorParseFailures,
) -> tuple[EtlInputFileQuality, ...]:
    scan_by_name = {item.filename: item for item in scanned}
    malformed = dict(getattr(quality, "malformed_rows", ())) if quality is not None else {}
    missing = set(getattr(quality, "missing_files", ())) if quality is not None else set()
    empty = set(getattr(quality, "empty_files", ())) if quality is not None else set()
    incomplete = set(getattr(quality, "incomplete_files", ())) if quality is not None else set()
    seen = dict(getattr(quality, "files_seen", ())) if quality is not None else {}
    output: list[EtlInputFileQuality] = []
    for filename in _KNOWN_FILES:
        file = scan_by_name[filename]
        if filename in incomplete:
            status = "incomplete"
        elif filename in missing or file.status == "missing":
            status = "missing"
        elif filename in empty or file.status == "empty":
            status = "empty"
        elif file.status == "incomplete":
            status = "incomplete"
        else:
            status = "available"
        row_count = seen.get(filename, file.rows)
        if isinstance(row_count, bool) or not isinstance(row_count, int) or row_count < 0:
            row_count = file.rows
        malformed_count = malformed.get(filename, 0)
        if isinstance(malformed_count, bool) or not isinstance(malformed_count, int) or malformed_count < 0:
            malformed_count = 0
        parse_failure_code = _PARSE_FAILURES_BY_FILE.get(filename)
        parse_failure_count = (
            getattr(extractor_failures, parse_failure_code)
            if parse_failure_code is not None
            else None
        )
        if parse_failure_code is not None and (parse_failure_count is None or parse_failure_count > 0):
            status = "incomplete"
        output.append(EtlInputFileQuality(
            filename=filename,
            status=status,
            rows=row_count,
            malformed_rows=malformed_count,
            parse_failure_code=parse_failure_code,
            parse_failure_count=parse_failure_count,
        ))
    return tuple(output)


def _parse_categories(value: str) -> tuple[str, ...]:
    if not isinstance(value, str):
        return ()
    if value in _CATEGORIES:
        return (value,)
    if value.startswith("mixed:"):
        parts = tuple(value[6:].split("+"))
        if parts and all(part in _CATEGORIES for part in parts) and len(set(parts)) == len(parts):
            return tuple(sorted(parts))
    return ()


_CONFIDENCE_RANK = {"low": 0, "medium": 1, "high": 2}


def _product_confidence(
    analyzer_confidence: str,
    category: str,
    withheld: tuple[EtlWithheldClassification, ...],
    dpc_status: str,
) -> str:
    """Return confidence in the final, product-approved category.

    A withheld/unknown result has no product-approved cause. When only some
    mixed components survive, or a G result comes from a partial DPC stream,
    preserve analyzer confidence but cap product confidence at medium because
    the available evidence cannot rule out competing causes.
    """

    if category == "unknown" or analyzer_confidence == "unknown":
        return "unknown"
    categories = _parse_categories(category)
    partially_supported = bool(withheld) or (
        "G" in categories and dpc_status == "incomplete"
    )
    if partially_supported and _CONFIDENCE_RANK[analyzer_confidence] > _CONFIDENCE_RANK["medium"]:
        return "medium"
    return analyzer_confidence


def _gate_component(
    category: str,
    evidence: frozenset[str],
    quality: Mapping[str, EtlInputFileQuality],
    coverage: str,
    loss: str,
) -> str | None:
    def available(files: tuple[str, ...]) -> bool:
        return all(quality[name].status == "available" for name in files)

    has_context = bool({"game_cpu_drop", "cpu_idle_spike"} & evidence)
    if category == "E":
        return "title_specific_rule"
    if category == "A":
        if "thread_one_lcpu" not in evidence:
            return "category_evidence_missing"
        if not available(_NEGATIVE_EVIDENCE_FILES):
            return "negative_evidence_incomplete"
        if coverage != "complete":
            return "coverage_unverified"
        if loss == "loss_detected":
            return "loss_detected"
        if loss != "verified_zero":
            return "loss_unverified"
        return None
    if category == "F":
        if not has_context:
            return "category_evidence_missing"
        if not available(_NEGATIVE_EVIDENCE_FILES):
            return "negative_evidence_incomplete"
        if coverage != "complete":
            return "coverage_unverified"
        if loss == "loss_detected":
            return "loss_detected"
        if loss != "verified_zero":
            return "loss_unverified"
        return None
    if category == "B":
        if "ready_latency" not in evidence:
            return "category_evidence_missing"
        if not available(_B_EVIDENCE_FILES):
            return "required_input_incomplete"
        return None
    if category == "C":
        if "flush_io" not in evidence or not has_context:
            return "category_evidence_missing"
        if not available(("disk_io.jsonl.gz", "system_cpu_bins.jsonl.gz")):
            return "required_input_incomplete"
        return None
    if category == "D":
        if not ({"pagefile_fault", "pagefile_read"} & evidence):
            return "category_evidence_missing"
        if not (has_context or "ready_latency" in evidence):
            return "category_evidence_missing"
        if not available(("hard_faults.jsonl.gz",)):
            return "required_input_incomplete"
        supporting_sources: list[str] = []
        if has_context and available(("system_cpu_bins.jsonl.gz",)):
            supporting_sources.append("system_cpu_bins.jsonl.gz")
        if "ready_latency" in evidence and available(("ready_threads.jsonl.gz",)):
            supporting_sources.append("ready_threads.jsonl.gz")
        if not supporting_sources:
            return "required_input_incomplete"
        return None
    if category == "G":
        if "dpc_isr" not in evidence or not has_context:
            return "category_evidence_missing"
        dpc_status = quality["dpc_isr.jsonl.gz"].status
        if (
            dpc_status not in {"available", "incomplete"}
            or not available(("system_cpu_bins.jsonl.gz",))
        ):
            return "required_input_incomplete"
        return None
    return "category_unknown"


def _product_candidates(
    result: AnalysisResult,
    input_quality: tuple[EtlInputFileQuality, ...],
    coverage: str,
    loss: str,
) -> tuple[EtlAnalysisCandidate, ...]:
    file_quality = {item.filename: item for item in input_quality}
    output: list[EtlAnalysisCandidate] = []
    for item in result.candidates:
        if (
            not isinstance(item.candidate_id, str)
            or not _CANDIDATE_ID.fullmatch(item.candidate_id)
            or isinstance(item.start_rel_ns, bool)
            or not isinstance(item.start_rel_ns, int)
            or isinstance(item.stop_rel_ns, bool)
            or not isinstance(item.stop_rel_ns, int)
            or item.start_rel_ns < 0
            or item.stop_rel_ns < item.start_rel_ns
            or not isinstance(item.category, str)
            or not isinstance(item.confidence, str)
            or item.confidence not in {"high", "medium", "low", "unknown"}
        ):
            continue
        evidence = tuple(sorted({code for code in item.evidence_codes if isinstance(code, str) and code in _EVIDENCE_CODES}))
        evidence_set = frozenset(evidence)
        categories = _parse_categories(item.category)
        withheld: list[EtlWithheldClassification] = []
        supported: list[str] = []
        if not categories:
            category = "unknown"
            if item.category != "unknown":
                withheld.append(EtlWithheldClassification("unknown", "invalid_analyzer_category"))
        else:
            for candidate_category in categories:
                reason = _gate_component(candidate_category, evidence_set, file_quality, coverage, loss)
                if reason is None:
                    supported.append(candidate_category)
                else:
                    withheld.append(EtlWithheldClassification(candidate_category, reason))
            category = (
                supported[0] if len(supported) == 1
                else "mixed:" + "+".join(sorted(supported)) if supported
                else "unknown"
            )
        output.append(EtlAnalysisCandidate(
            candidate_id=item.candidate_id,
            start_rel_ns=item.start_rel_ns,
            stop_rel_ns=item.stop_rel_ns,
            analyzer_category=(
                item.category
                if item.category in _CATEGORIES or item.category == "unknown" or _parse_categories(item.category)
                else "unknown"
            ),
            category=category,
            confidence=item.confidence,
            product_confidence=_product_confidence(
                item.confidence,
                category,
                tuple(withheld),
                file_quality["dpc_isr.jsonl.gz"].status,
            ),
            evidence_codes=evidence,
            withheld=tuple(withheld),
        ))
    return tuple(output)


def _safe_quality_payload(quality: tuple[EtlInputFileQuality, ...]) -> list[dict[str, object]]:
    return [
        {
            "filename": item.filename,
            "status": item.status,
            "rows": item.rows,
            "malformed_rows": item.malformed_rows,
            "parse_failure_code": item.parse_failure_code,
            "parse_failure_count": item.parse_failure_count,
        }
        for item in quality
    ]


def _candidate_payload(candidates: tuple[EtlAnalysisCandidate, ...]) -> list[dict[str, object]]:
    return [
        {
            "candidate_id": item.candidate_id,
            "start_rel_ns": item.start_rel_ns,
            "stop_rel_ns": item.stop_rel_ns,
            "analyzer_category": item.analyzer_category,
            "category": item.category,
            "confidence": item.confidence,
            "product_confidence": item.product_confidence,
            "evidence_codes": list(item.evidence_codes),
            "withheld": [
                {"category": withheld.category, "reason_code": withheld.reason_code}
                for withheld in item.withheld
            ],
        }
        for item in candidates
    ]


def _dump_payload(payload: Mapping[str, object]) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("ascii")


def _artifact_for_payload(run_id: str, payload: bytes) -> Artifact:
    digest = hashlib.sha256(payload).hexdigest()
    run_digest = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:16]
    artifact_id = f"etl-analysis:{run_digest}:{ETL_ANALYSIS_SCHEMA_VERSION}:{digest}"
    return Artifact(
        artifact_id=artifact_id,
        run_id=run_id,
        role="analysis",
        source=ETL_ANALYSIS_FORMAT,
        uri="artifacts/" + "0" * 64 + ".bin",
        content_type="application/json",
        producer=ETL_ANALYSIS_PRODUCER,
        schema_version=ETL_ANALYSIS_SCHEMA_VERSION,
    )


def _decode_artifact(
    store: FilesystemArtifactStore,
    artifact: Artifact,
    manifest: RunManifest,
    *,
    expected_source_etl: Artifact | None = None,
) -> EtlAnalysisOutcome | None:
    if (
        artifact.role != "analysis"
        or artifact.source != ETL_ANALYSIS_FORMAT
        or artifact.producer != ETL_ANALYSIS_PRODUCER
        or artifact.schema_version != ETL_ANALYSIS_SCHEMA_VERSION
        or artifact.content_type != "application/json"
        or artifact.size_bytes is None
        or artifact.size_bytes > _MAX_STORED_ARTIFACT_BYTES
    ):
        return None
    try:
        with store.open(artifact) as stream:
            raw = stream.read(_MAX_STORED_ARTIFACT_BYTES + 1)
        if len(raw) > _MAX_STORED_ARTIFACT_BYTES:
            return None
        payload = json.loads(raw.decode("ascii"))
    except (ArtifactStoreError, OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    if (
        payload.get("format") != ETL_ANALYSIS_FORMAT
        or payload.get("schema_version") != ETL_ANALYSIS_SCHEMA_VERSION
        or payload.get("producer") != ETL_ANALYSIS_PRODUCER
        or payload.get("run_id") != manifest.run.run_id
        or payload.get("analyzer_version") != ANALYSIS_VERSION
        or not (
            type(payload.get("raw_export_schema_version")) is int
            and payload["raw_export_schema_version"] == 1
            or payload.get("raw_export_schema_version") == "unknown"
        )
        or payload.get("timestamp_basis") != "etl_relative_ns"
        or not isinstance(payload.get("trace_coverage_status"), str)
        or payload["trace_coverage_status"] not in _COVERAGE_STATUSES
        or not isinstance(payload.get("trace_loss_status"), str)
        or payload["trace_loss_status"] not in _LOSS_STATUSES
        or not isinstance(payload.get("trace_processing_version"), str)
        or not isinstance(payload.get("wpr_profile"), str)
    ):
        return None
    source = payload.get("source_etl")
    if not isinstance(source, dict):
        return None
    source_id, source_sha = source.get("artifact_id"), source.get("sha256")
    registered = next((item for item in manifest.artifacts if item.artifact_id == source_id), None)
    if (
        registered is None
        or registered.role != "raw_capture"
        or registered.source != "wpr"
        or registered.content_type != "application/x-etl"
        or registered.sha256 != source_sha
        or (expected_source_etl is not None and registered != expected_source_etl)
    ):
        return None
    quality_raw = payload.get("input_quality")
    candidates_raw = payload.get("candidates")
    limitations_raw = payload.get("limitation_codes")
    if (
        not isinstance(quality_raw, list)
        or not isinstance(candidates_raw, list)
        or not isinstance(limitations_raw, list)
        or any(not isinstance(code, str) or code not in _LIMITATION_CODES for code in limitations_raw)
    ):
        return None
    quality: list[EtlInputFileQuality] = []
    try:
        for item in quality_raw:
            if not isinstance(item, dict) or item.get("filename") not in _KNOWN_FILES:
                return None
            filename = item["filename"]
            if (
                not isinstance(item.get("status"), str)
                or item["status"] not in {"available", "missing", "empty", "incomplete"}
                or item.get("rows") is not None
                and (isinstance(item["rows"], bool) or not isinstance(item["rows"], int) or item["rows"] < 0)
                or isinstance(item.get("malformed_rows"), bool)
                or not isinstance(item.get("malformed_rows"), int)
                or item["malformed_rows"] < 0
            ):
                return None
            parse_failure_code = item.get("parse_failure_code")
            parse_failure_count = item.get("parse_failure_count")
            expected_failure_code = _PARSE_FAILURES_BY_FILE.get(filename)
            if (
                parse_failure_code != expected_failure_code
                or expected_failure_code is None and parse_failure_count is not None
                or expected_failure_code is not None
                and parse_failure_count is not None
                and (
                    isinstance(parse_failure_count, bool)
                    or not isinstance(parse_failure_count, int)
                    or parse_failure_count < 0
                )
                or expected_failure_code is not None
                and (parse_failure_count is None or parse_failure_count > 0)
                and item["status"] != "incomplete"
            ):
                return None
            quality.append(EtlInputFileQuality(
                filename=filename,
                status=item["status"],
                rows=item.get("rows"),
                malformed_rows=item["malformed_rows"],
                parse_failure_code=parse_failure_code,
                parse_failure_count=parse_failure_count,
            ))
        candidates = tuple(_candidate_from_payload(item) for item in candidates_raw)
        if tuple(item.filename for item in quality) != _KNOWN_FILES:
            return None
        dpc_status = quality[_KNOWN_FILES.index("dpc_isr.jsonl.gz")].status
        if any(
            "G" in _parse_categories(candidate.category)
            and dpc_status not in {"available", "incomplete"}
            for candidate in candidates
        ):
            return None
        if any(
            candidate.product_confidence != _product_confidence(
                candidate.analyzer_confidence,
                candidate.category,
                candidate.withheld,
                dpc_status,
            )
            for candidate in candidates
        ):
            return None
        if any(not isinstance(code, str) or not _CANDIDATE_ID.fullmatch(code) for code in limitations_raw):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return EtlAnalysisOutcome(
        status="reused",
        reason_code=None,
        run_id=manifest.run.run_id,
        source_etl_artifact_id=source_id,
        source_etl_sha256=source_sha,
        artifact=artifact,
        manifest=manifest,
        candidates=candidates,
        input_quality=tuple(quality),
        limitation_codes=tuple(limitations_raw),
    )


def _candidate_from_payload(item: object) -> EtlAnalysisCandidate:
    if not isinstance(item, dict):
        raise ValueError("candidate payload is invalid")
    candidate_id = item.get("candidate_id")
    analyzer_category = item.get("analyzer_category")
    category = item.get("category")
    confidence = item.get("confidence")
    product_confidence = item.get("product_confidence")
    if (
        not isinstance(candidate_id, str)
        or not _CANDIDATE_ID.fullmatch(candidate_id)
        or not isinstance(analyzer_category, str)
        or analyzer_category not in _CATEGORIES | {"unknown"} and not _parse_categories(analyzer_category)
        or not isinstance(category, str)
        or category not in _CATEGORIES | {"unknown"} and not _parse_categories(category)
        or confidence not in {"high", "medium", "low", "unknown"}
        or product_confidence not in {"high", "medium", "low", "unknown"}
    ):
        raise ValueError("candidate payload is invalid")
    start, stop = item.get("start_rel_ns"), item.get("stop_rel_ns")
    evidence = item.get("evidence_codes")
    withheld_raw = item.get("withheld")
    if (
        isinstance(start, bool) or not isinstance(start, int) or start < 0
        or isinstance(stop, bool) or not isinstance(stop, int) or stop < start
        or not isinstance(evidence, list) or any(not isinstance(code, str) or code not in _EVIDENCE_CODES for code in evidence)
        or not isinstance(withheld_raw, list)
    ):
        raise ValueError("candidate payload is invalid")
    withheld: list[EtlWithheldClassification] = []
    for entry in withheld_raw:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("category"), str)
            or entry["category"] not in _CATEGORIES
            or not isinstance(entry.get("reason_code"), str)
            or entry["reason_code"] not in _WITHHELD_REASON_CODES
        ):
            raise ValueError("candidate payload is invalid")
        withheld.append(EtlWithheldClassification(entry["category"], entry["reason_code"]))
    return EtlAnalysisCandidate(
        candidate_id=candidate_id,
        start_rel_ns=start,
        stop_rel_ns=stop,
        analyzer_category=analyzer_category,
        category=category,
        confidence=confidence,
        evidence_codes=tuple(evidence),
        withheld=tuple(withheld),
        product_confidence=product_confidence,
    )


class EtlAnalysisService:
    """Apply product evidence gates and persist separate ETL analysis."""

    def __init__(
        self,
        store: FilesystemArtifactStore,
        *,
        limits: EtlAnalysisLimits | None = None,
        analyzer: Any = analyze_raw_export,
    ) -> None:
        if not isinstance(store, FilesystemArtifactStore):
            raise TypeError("store must be FilesystemArtifactStore")
        if limits is not None and not isinstance(limits, EtlAnalysisLimits):
            raise TypeError("limits must be EtlAnalysisLimits or None")
        self._store = store
        self._limits = limits or EtlAnalysisLimits()
        self._analyzer = analyzer

    def load_existing(self, run_id: str) -> EtlAnalysisOutcome | None:
        """Load one supported, integrity-checked ETL analysis Artifact."""

        try:
            manifest = self._store.read_manifest(run_id)
        except Exception:
            return None
        matches: list[EtlAnalysisOutcome] = []
        for artifact in manifest.artifacts:
            outcome = _decode_artifact(self._store, artifact, manifest)
            if outcome is not None:
                matches.append(outcome)
        # Manifest order records insertion order; the newest valid immutable
        # result is the most useful history view when a Run has been rebuilt.
        return matches[-1] if matches else None

    def analyze_export(
        self,
        run_id: str,
        source_etl: Artifact,
        raw_directory: str | Path,
        *,
        trace_processing_version: str | None = None,
        wpr_profile: str | None = None,
        trace_coverage_status: str = "unknown",
        trace_loss_status: str = "unknown",
    ) -> EtlAnalysisOutcome:
        manifest, registered, failed = _source_identity(self._store, run_id, source_etl)
        if failed is not None:
            return failed
        assert manifest is not None and registered is not None
        with tempfile.TemporaryDirectory(prefix="perflens-etl-analysis-") as snapshot_directory:
            return self._analyze_registered_export(
                run_id,
                registered,
                raw_directory,
                snapshot_directory,
                trace_processing_version=trace_processing_version,
                wpr_profile=wpr_profile,
                trace_coverage_status=trace_coverage_status,
                trace_loss_status=trace_loss_status,
            )

    def _analyze_registered_export(
        self,
        run_id: str,
        registered: Artifact,
        raw_directory: str | Path,
        snapshot_directory: str | Path,
        *,
        trace_processing_version: str | None,
        wpr_profile: str | None,
        trace_coverage_status: str,
        trace_loss_status: str,
    ) -> EtlAnalysisOutcome:
        if (
            not isinstance(trace_coverage_status, str)
            or trace_coverage_status not in _COVERAGE_STATUSES
            or not isinstance(trace_loss_status, str)
            or trace_loss_status not in _LOSS_STATUSES
        ):
            return skipped_outcome(
                "skipped", "invalid_trace_quality", registered.artifact_id, registered.sha256, run_id=run_id
            )
        try:
            scanned, raw_fingerprint, export_schema_version, extractor_failures = _scan_raw_export(
                raw_directory, snapshot_directory, self._limits
            )
        except _ResourceRejected as exc:
            return skipped_outcome(
                "resource_rejected", exc.reason_code, registered.artifact_id, registered.sha256, run_id=run_id
            )
        except Exception:
            return skipped_outcome(
                "resource_rejected", "raw_read_error", registered.artifact_id, registered.sha256, run_id=run_id
            )

        safe_version = _safe_version(trace_processing_version)
        safe_profile = _safe_profile(wpr_profile)
        # Reuse only when the exact exported bytes and all provenance settings
        # match the prior deterministic result.
        existing = self.load_existing(run_id)
        if existing is not None and existing.source_etl_artifact_id == registered.artifact_id:
            try:
                existing_payload = self._read_payload(existing.artifact) if existing.artifact else None
            except Exception:
                existing_payload = None
            if (
                existing_payload is not None
                and existing_payload.get("source_etl", {}).get("sha256") == registered.sha256
                and existing_payload.get("trace_processing_version") == safe_version
                and existing_payload.get("wpr_profile") == safe_profile
                and existing_payload.get("trace_coverage_status") == trace_coverage_status
                and existing_payload.get("trace_loss_status") == trace_loss_status
                and existing_payload.get("raw_export_fingerprint") == raw_fingerprint
                and existing_payload.get("raw_export_schema_version") == (export_schema_version or "unknown")
            ):
                return existing

        try:
            result = self._analyzer(snapshot_directory)
        except Exception:
            return skipped_outcome(
                "failed", "analysis_failed", registered.artifact_id, registered.sha256, run_id=run_id
            )
        if (
            not isinstance(result, AnalysisResult)
            or type(result.schema_version) is not int
            or result.schema_version != ANALYSIS_RESULT_SCHEMA_VERSION
            or result.analysis_version != ANALYSIS_VERSION
            or result.timestamp_basis != "etl_relative_ns"
        ):
            return skipped_outcome(
                "failed", "unsupported_analyzer_result", registered.artifact_id, registered.sha256, run_id=run_id
            )
        input_quality = _file_quality(scanned, result.quality, extractor_failures)
        candidates = _product_candidates(result, input_quality, trace_coverage_status, trace_loss_status)
        limitations = {"candidate_only", "etl_relative_time"}
        if trace_coverage_status != "complete":
            limitations.add("coverage_unverified")
        if trace_loss_status == "loss_detected":
            limitations.add("loss_detected")
        elif trace_loss_status == "unknown":
            limitations.add("loss_unverified")
        if any(item.status != "available" for item in input_quality):
            limitations.add("input_quality_incomplete")
        payload: dict[str, object] = {
            "format": ETL_ANALYSIS_FORMAT,
            "schema_version": ETL_ANALYSIS_SCHEMA_VERSION,
            "producer": ETL_ANALYSIS_PRODUCER,
            "run_id": run_id,
            "source_etl": {"artifact_id": registered.artifact_id, "sha256": registered.sha256},
            "analyzer_version": ANALYSIS_VERSION,
            "raw_export_schema_version": export_schema_version or "unknown",
            "trace_processing_version": safe_version,
            "wpr_profile": safe_profile,
            "timestamp_basis": "etl_relative_ns",
            "trace_coverage_status": trace_coverage_status,
            "trace_loss_status": trace_loss_status,
            "raw_export_fingerprint": raw_fingerprint,
            "input_quality": _safe_quality_payload(input_quality),
            "candidates": _candidate_payload(candidates),
            "limitation_codes": sorted(limitations),
        }
        try:
            encoded = _dump_payload(payload)
            if len(encoded) > _MAX_STORED_ARTIFACT_BYTES:
                return skipped_outcome(
                    "resource_rejected", "analysis_artifact_size_limit", registered.artifact_id, registered.sha256, run_id=run_id
                )
            artifact = self._store.put(_artifact_for_payload(run_id, encoded), BytesIO(encoded))
            saved_manifest = self._store.read_manifest(run_id)
            outcome = _decode_artifact(
                self._store, artifact, saved_manifest, expected_source_etl=registered
            )
        except (ArtifactStoreError, OSError, ValueError, TypeError):
            return skipped_outcome(
                "failed", "analysis_persist_failed", registered.artifact_id, registered.sha256, run_id=run_id
            )
        if outcome is None:
            return skipped_outcome(
                "failed", "analysis_persist_validation_failed", registered.artifact_id, registered.sha256, run_id=run_id
            )
        return EtlAnalysisOutcome(
            status="analyzed",
            reason_code=None,
            run_id=run_id,
            source_etl_artifact_id=registered.artifact_id,
            source_etl_sha256=registered.sha256,
            artifact=outcome.artifact,
            manifest=saved_manifest,
            candidates=outcome.candidates,
            input_quality=outcome.input_quality,
            limitation_codes=outcome.limitation_codes,
        )

    def _read_payload(self, artifact: Artifact) -> dict[str, Any] | None:
        with self._store.open(artifact) as stream:
            raw = stream.read(_MAX_STORED_ARTIFACT_BYTES + 1)
        if len(raw) > _MAX_STORED_ARTIFACT_BYTES:
            return None
        value = json.loads(raw.decode("ascii"))
        return value if isinstance(value, dict) else None


__all__ = [
    "ETL_ANALYSIS_FORMAT",
    "ETL_ANALYSIS_PRODUCER",
    "ETL_ANALYSIS_SCHEMA_VERSION",
    "EtlAnalysisCandidate",
    "EtlAnalysisLimits",
    "EtlAnalysisOutcome",
    "EtlAnalysisService",
    "EtlInputFileQuality",
    "EtlWithheldClassification",
    "skipped_outcome",
]
