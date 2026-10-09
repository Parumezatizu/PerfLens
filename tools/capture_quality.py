"""Fail-closed validation for saved Phase B capture evidence.

The validator reads sampler JSON, Run Manifests, status/quality Artifacts, CSV,
profile, and ETL files only. It never creates an ArtifactStore or changes input
data. Every file read has an explicit size bound.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
from pathlib import Path
from typing import Any, Callable

from perflens.clock_sync import ClockAnchor, ClockAlignment, fit_qpc_utc_alignment


MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_STATUS_ARTIFACT_BYTES = 4 * 1024 * 1024
MAX_PROFILE_BYTES = 4 * 1024 * 1024
MAX_CSV_BYTES = 64 * 1024 * 1024
DEFAULT_MAX_ETL_VERIFY_BYTES = 1024 * 1024 * 1024
MAX_ETL_VERIFY_BYTES = 16 * 1024 * 1024 * 1024
MAX_QPC_VALUE = (1 << 63) - 1
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_CAPTURE_ID = re.compile(r"^[0-9a-f]{32}$")
_ARTIFACT_URI = re.compile(r"^artifacts/[0-9a-f]{64}\.bin$")
_WPR_INSTANCE_NAME = re.compile(r"^PerfLens-[A-Za-z0-9_-]{8,64}$")


class EvidenceError(ValueError):
    def __init__(self, code: str, *, status: str = "invalid") -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON value: {value}")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _strict_json_bytes(raw: bytes) -> Any:
    return json.loads(
        raw.decode("utf-8-sig"),
        object_pairs_hook=_unique_object,
        parse_constant=_reject_constant,
    )


def _regular_file(path: Path, *, maximum_bytes: int) -> tuple[int, int, int]:
    try:
        info = path.lstat()
    except OSError as exc:
        raise EvidenceError("evidence_file_unavailable", status="unknown") from exc
    if path.is_symlink() or not path.is_file():
        raise EvidenceError("evidence_file_not_regular")
    if info.st_size < 0:
        raise EvidenceError("evidence_file_size_invalid")
    if info.st_size > maximum_bytes:
        raise EvidenceError("evidence_file_exceeds_validation_limit", status="partial")
    return info.st_size, info.st_mtime_ns, getattr(info, "st_ino", 0)


def _read_bounded(path: Path, *, maximum_bytes: int) -> bytes:
    before = _regular_file(path, maximum_bytes=maximum_bytes)
    try:
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if (opened.st_size, opened.st_mtime_ns, getattr(opened, "st_ino", 0)) != before:
                raise EvidenceError("evidence_file_changed_before_read")
            raw = stream.read(maximum_bytes + 1)
        after = path.stat()
    except OSError as exc:
        raise EvidenceError("evidence_file_unreadable", status="unknown") from exc
    if len(raw) > maximum_bytes:
        raise EvidenceError("evidence_file_exceeds_validation_limit", status="partial")
    if (len(raw), after.st_mtime_ns, getattr(after, "st_ino", 0)) != before:
        raise EvidenceError("evidence_file_changed_during_read")
    return raw


def _hash_file(path: Path, *, maximum_bytes: int) -> tuple[int, str]:
    expected = _regular_file(path, maximum_bytes=maximum_bytes)
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if (opened.st_size, opened.st_mtime_ns, getattr(opened, "st_ino", 0)) != expected:
                raise EvidenceError("evidence_file_changed_before_read")
            while chunk := stream.read(1024 * 1024):
                size += len(chunk)
                if size > maximum_bytes:
                    raise EvidenceError("evidence_file_exceeds_validation_limit", status="partial")
                digest.update(chunk)
        after = path.stat()
    except EvidenceError:
        raise
    except OSError as exc:
        raise EvidenceError("evidence_file_unreadable", status="unknown") from exc
    if (size, after.st_mtime_ns, getattr(after, "st_ino", 0)) != expected:
        raise EvidenceError("evidence_file_changed_during_read")
    return size, digest.hexdigest()


def _artifact_path(root: Path, run_id: str, artifact: dict[str, Any]) -> Path:
    artifact_id = artifact.get("artifact_id")
    uri = artifact.get("uri")
    if not isinstance(artifact_id, str) or not artifact_id:
        raise EvidenceError("artifact_id_missing")
    expected_uri = f"artifacts/{hashlib.sha256(artifact_id.encode('utf-8')).hexdigest()}.bin"
    if not isinstance(uri, str) or _ARTIFACT_URI.fullmatch(uri) is None or uri != expected_uri:
        raise EvidenceError("artifact_uri_invalid")
    run_directory = root / "runs" / hashlib.sha256(run_id.encode("utf-8")).hexdigest()
    artifact_directory = run_directory / "artifacts"
    if run_directory.is_symlink() or artifact_directory.is_symlink():
        raise EvidenceError("artifact_store_path_is_symlink")
    path = run_directory / uri
    if path.is_symlink():
        raise EvidenceError("artifact_path_is_symlink")
    try:
        resolved_root = root.resolve(strict=True)
        resolved_parent = path.parent.resolve(strict=True)
        resolved_path = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise EvidenceError("artifact_file_unavailable", status="unknown") from exc
    if not resolved_parent.is_relative_to(resolved_root) or resolved_path.parent != resolved_parent:
        raise EvidenceError("artifact_path_outside_store")
    return path


def _verify_artifact(
    root: Path,
    run_id: str,
    artifact: dict[str, Any],
    *,
    maximum_bytes: int,
) -> tuple[Path, int, str]:
    size = artifact.get("size_bytes")
    expected_sha = artifact.get("sha256")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise EvidenceError("artifact_size_invalid")
    if not isinstance(expected_sha, str) or _SHA256.fullmatch(expected_sha.lower()) is None:
        raise EvidenceError("artifact_sha256_invalid")
    path = _artifact_path(root, run_id, artifact)
    actual_size, actual_sha = _hash_file(path, maximum_bytes=maximum_bytes)
    if actual_size != size:
        raise EvidenceError("artifact_size_mismatch")
    if actual_sha != expected_sha.lower():
        raise EvidenceError("artifact_sha256_mismatch")
    return path, actual_size, actual_sha


def _read_verified_artifact_snapshot(
    root: Path,
    run_id: str,
    artifact: dict[str, Any],
    *,
    maximum_bytes: int,
) -> tuple[Path, int, str, bytes]:
    """Return a bounded byte snapshot only after validating its manifest identity."""

    size = artifact.get("size_bytes")
    expected_sha = artifact.get("sha256")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise EvidenceError("artifact_size_invalid")
    if not isinstance(expected_sha, str) or _SHA256.fullmatch(expected_sha.lower()) is None:
        raise EvidenceError("artifact_sha256_invalid")
    path = _artifact_path(root, run_id, artifact)
    raw = _read_bounded(path, maximum_bytes=maximum_bytes)
    actual_size = len(raw)
    actual_sha = hashlib.sha256(raw).hexdigest()
    if actual_size != size:
        raise EvidenceError("artifact_size_mismatch")
    if actual_sha != expected_sha.lower():
        raise EvidenceError("artifact_sha256_mismatch")
    return path, actual_size, actual_sha, raw


def _load_manifest(root_value: str | Path | None, run_id: str | None) -> tuple[Path, dict[str, Any]]:
    if not isinstance(run_id, str) or not run_id:
        raise EvidenceError("run_id_missing", status="unknown")
    if root_value is None:
        raise EvidenceError("artifact_root_not_provided", status="unknown")
    root_path = Path(root_value).expanduser()
    if root_path.is_symlink():
        raise EvidenceError("artifact_root_is_symlink")
    try:
        root = root_path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise EvidenceError("artifact_root_unavailable", status="unknown") from exc
    runs_directory = root / "runs"
    if not root.is_dir() or runs_directory.is_symlink() or not runs_directory.is_dir():
        raise EvidenceError("artifact_root_invalid")
    run_directory = runs_directory / hashlib.sha256(run_id.encode("utf-8")).hexdigest()
    if run_directory.is_symlink():
        raise EvidenceError("run_manifest_directory_is_symlink")
    if not run_directory.is_dir():
        raise EvidenceError("run_manifest_unavailable", status="unknown")
    try:
        if run_directory.resolve(strict=True).parent != runs_directory.resolve(strict=True):
            raise EvidenceError("run_manifest_directory_outside_store")
    except (OSError, RuntimeError) as exc:
        raise EvidenceError("run_manifest_unavailable", status="unknown") from exc
    manifest_path = run_directory / "run.manifest.json"
    if manifest_path.is_symlink():
        raise EvidenceError("run_manifest_is_symlink")
    try:
        manifest = _strict_json_bytes(_read_bounded(manifest_path, maximum_bytes=MAX_MANIFEST_BYTES))
    except EvidenceError:
        raise
    except (UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise EvidenceError("run_manifest_invalid") from exc
    if not isinstance(manifest, dict) or str(manifest.get("schema_version")) not in {"1", "2"}:
        raise EvidenceError("run_manifest_schema_unsupported")
    run = manifest.get("run")
    artifacts = manifest.get("artifacts")
    if not isinstance(run, dict) or run.get("run_id") != run_id:
        raise EvidenceError("run_manifest_id_mismatch")
    if not isinstance(artifacts, list) or not isinstance(run.get("artifact_ids"), list):
        raise EvidenceError("run_manifest_artifacts_invalid")
    ids = [row.get("artifact_id") for row in artifacts if isinstance(row, dict)]
    declared_ids = run["artifact_ids"]
    if (
        len(ids) != len(artifacts)
        or any(not isinstance(item, str) for item in ids)
        or any(not isinstance(item, str) for item in declared_ids)
        or len(ids) != len(set(ids))
        or len(declared_ids) != len(set(declared_ids))
        or set(ids) != set(declared_ids)
    ):
        raise EvidenceError("run_manifest_artifact_index_mismatch")
    for artifact in artifacts:
        if artifact.get("run_id") != run_id:
            raise EvidenceError("artifact_run_id_mismatch")
        _artifact_path(root, run_id, artifact)
    run_state = run.get("state")
    if not isinstance(run_state, str) or run_state not in {"collected", "analyzed"}:
        raise EvidenceError("run_not_complete")
    return root, manifest


def _select_one(artifacts: list[dict[str, Any]], *, role: str, source: str, content_type: str) -> dict[str, Any]:
    found = [
        item for item in artifacts
        if item.get("role") == role and item.get("source") == source and item.get("content_type") == content_type
    ]
    if len(found) != 1:
        raise EvidenceError("artifact_missing" if not found else "artifact_ambiguous", status="unknown" if not found else "invalid")
    return found[0]


def _read_json_artifact(
    root: Path, run_id: str, artifact: dict[str, Any], *, maximum_bytes: int = MAX_STATUS_ARTIFACT_BYTES,
) -> dict[str, Any]:
    path, expected_size, expected_sha = _verify_artifact(
        root, run_id, artifact, maximum_bytes=maximum_bytes
    )
    try:
        raw = _read_bounded(path, maximum_bytes=maximum_bytes)
        if len(raw) != expected_size or hashlib.sha256(raw).hexdigest() != expected_sha:
            raise EvidenceError("status_artifact_changed_after_hash")
        value = _strict_json_bytes(raw)
    except EvidenceError:
        raise
    except (UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise EvidenceError("status_artifact_json_invalid") from exc
    if not isinstance(value, dict):
        raise EvidenceError("status_artifact_not_object")
    return value


def _anchors(value: Any) -> tuple[ClockAnchor, ...]:
    if not isinstance(value, list):
        return ()
    result: list[ClockAnchor] = []
    for row in value:
        if not isinstance(row, dict) or "uncertainty_ns" not in row:
            return ()
        try:
            anchor = ClockAnchor(
                row["source_ticks"], row["reference_ns"], row["uncertainty_ns"], row.get("label", "sample")
            )
        except (KeyError, TypeError, ValueError):
            return ()
        if any(value > MAX_QPC_VALUE for value in (anchor.source_ticks, anchor.reference_ns, anchor.uncertainty_ns)):
            return ()
        result.append(anchor)
    return tuple(result)


def _fit_alignment(anchors: tuple[ClockAnchor, ...], frequency: Any) -> ClockAlignment | None:
    if (
        isinstance(frequency, bool) or not isinstance(frequency, int)
        or frequency <= 0 or frequency > MAX_QPC_VALUE
    ):
        return None
    try:
        result = fit_qpc_utc_alignment(anchors, frequency)
    except (OverflowError, TypeError, ValueError):
        return None
    return result if result.valid else None


def _status(status: str, reasons: list[str], **details: Any) -> dict[str, Any]:
    return {"status": status, "reason_codes": list(dict.fromkeys(reasons)), **details}


def _combine_statuses(*values: str) -> str:
    if any(value == "invalid" for value in values):
        return "invalid"
    if values and all(value == "valid" for value in values):
        return "valid"
    if all(value == "unknown" for value in values):
        return "unknown"
    return "partial"


def _sampler_qpc_window(document: dict[str, Any]) -> tuple[int, int, int] | None:
    clock = document.get("clock")
    if not isinstance(clock, dict) or clock.get("source") != "windows_qpc":
        return None
    frequency = clock.get("qpc_frequency")
    start = clock.get("measurement_window_start_ticks")
    stop = clock.get("measurement_window_stop_ticks")
    if (
        isinstance(frequency, bool) or not isinstance(frequency, int) or frequency <= 0
        or frequency > MAX_QPC_VALUE
        or isinstance(start, bool) or not isinstance(start, int) or start < 0
        or start > MAX_QPC_VALUE
        or isinstance(stop, bool) or not isinstance(stop, int) or stop <= start
        or stop > MAX_QPC_VALUE
    ):
        return None
    return frequency, start, stop


def _sampler_window(document: dict[str, Any]) -> tuple[ClockAlignment, int, int] | None:
    qpc_window = _sampler_qpc_window(document)
    if qpc_window is None:
        return None
    frequency, start, stop = qpc_window
    clock = document.get("clock")
    if not isinstance(clock, dict):
        return None
    alignment = _fit_alignment(_anchors(clock.get("anchors")), frequency)
    if alignment is None:
        return None
    try:
        if alignment.map_ticks(stop) <= alignment.map_ticks(start):
            return None
    except ValueError:
        return None
    return alignment, start, stop


def _sampler_qpc_quality(document: dict[str, Any]) -> dict[str, Any]:
    window = _sampler_qpc_window(document)
    if window is None:
        return _status("partial", ["sampler_qpc_window_unavailable"])
    frequency, start, stop = window
    samples = document.get("samples")
    if not isinstance(samples, list) or not samples or any(not isinstance(item, dict) for item in samples):
        return _status("invalid", ["sampler_qpc_samples_invalid"])
    raw_ticks = [sample.get("qpc_ticks") for sample in samples]
    if any(value is None for value in raw_ticks):
        return _status("partial", ["sampler_qpc_sample_timestamps_unavailable"])
    if any(
        isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_QPC_VALUE
        for value in raw_ticks
    ):
        return _status("invalid", ["sampler_qpc_sample_timestamp_invalid"])
    ticks = [int(value) for value in raw_ticks]
    if (
        any(left >= right for left, right in zip(ticks, ticks[1:]))
        or ticks[0] <= start
        or ticks[-1] != stop
    ):
        return _status("invalid", ["sampler_qpc_sample_timestamps_inconsistent"])
    tolerance_seconds = 2.1e-6
    previous_ticks = start
    previous_elapsed = 0.0
    for sample, sample_ticks in zip(samples, ticks, strict=True):
        elapsed = sample.get("elapsed_seconds")
        interval = sample.get("counter_interval_seconds")
        if (
            isinstance(elapsed, bool) or not isinstance(elapsed, (int, float))
            or not math.isfinite(float(elapsed))
            or isinstance(interval, bool) or not isinstance(interval, (int, float))
            or not math.isfinite(float(interval))
        ):
            return _status("invalid", ["sampler_qpc_sample_timing_invalid"])
        qpc_elapsed = (sample_ticks - start) / frequency
        qpc_interval = (sample_ticks - previous_ticks) / frequency
        if (
            abs(qpc_elapsed - float(elapsed)) > tolerance_seconds
            or abs(qpc_interval - float(interval)) > tolerance_seconds
            or float(elapsed) <= previous_elapsed
        ):
            return _status("invalid", ["sampler_qpc_sample_timing_mismatch"])
        previous_ticks = sample_ticks
        previous_elapsed = float(elapsed)
    return _status("valid", [], sample_count=len(samples), qpc_frequency=frequency)


def _validate_wpr_session_binding(quality: dict[str, Any], status_data: dict[str, Any]) -> None:
    diagnostics = status_data.get("diagnostics")
    if not isinstance(diagnostics, dict):
        raise EvidenceError("wpr_session_diagnostics_unavailable", status="partial")
    instance_name = quality.get("instance_name")
    diagnostics_instance = diagnostics.get("instance_name")
    if instance_name is None or diagnostics_instance is None:
        raise EvidenceError("wpr_instance_binding_unavailable", status="partial")
    if (
        not isinstance(instance_name, str) or _WPR_INSTANCE_NAME.fullmatch(instance_name) is None
        or not isinstance(diagnostics_instance, str)
        or _WPR_INSTANCE_NAME.fullmatch(diagnostics_instance) is None
    ):
        raise EvidenceError("wpr_instance_name_invalid")
    if instance_name != diagnostics_instance:
        raise EvidenceError("wpr_instance_name_mismatch")
    for field in (
        "status", "started", "stopped", "start_confirmed", "profile", "profile_sha256",
        "etl_path", "etl_size_bytes", "etl_sha256", "events_lost", "events_lost_status",
        "lost_buffers", "lost_buffers_status", "qpc_frequency", "clock_anchors",
    ):
        if field not in quality or field not in diagnostics:
            raise EvidenceError("wpr_session_quality_binding_incomplete", status="partial")
        if quality[field] != diagnostics[field]:
            raise EvidenceError("wpr_session_quality_mismatch")
    for field in ("start_error", "stop_error"):
        if quality.get(field) != diagnostics.get(field):
            raise EvidenceError("wpr_session_quality_mismatch")


def _scan_csv_qpc(csv_bytes: bytes, qpc_range: tuple[int, int] | None = None) -> dict[str, Any]:
    if len(csv_bytes) > MAX_CSV_BYTES:
        raise EvidenceError("evidence_file_exceeds_validation_limit", status="partial")
    first: int | None = None
    last: int | None = None
    count = 0
    in_order = True
    window_count = 0
    start, stop = qpc_range if qpc_range is not None else (None, None)
    try:
        with io.TextIOWrapper(io.BytesIO(csv_bytes), encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            headers = reader.fieldnames
            if not headers or len({name.casefold() for name in headers}) != len(headers):
                raise EvidenceError("csv_header_invalid")
            qpc_names = [name for name in headers if name.casefold() == "cpustartqpc"]
            qpc_name = qpc_names[0] if len(qpc_names) == 1 else None
            previous: int | None = None
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise EvidenceError("csv_row_shape_invalid")
                if qpc_name is None:
                    count += 1
                    continue
                raw_qpc = row.get(qpc_name, "")
                raw_qpc = raw_qpc.strip() if isinstance(raw_qpc, str) else ""
                if len(raw_qpc) > 19 or re.fullmatch(r"[0-9]+", raw_qpc) is None:
                    raise EvidenceError("csv_qpc_value_invalid")
                ticks = int(raw_qpc)
                if ticks > MAX_QPC_VALUE:
                    raise EvidenceError("csv_qpc_value_invalid")
                if previous is not None and ticks < previous:
                    in_order = False
                previous = ticks
                if first is None:
                    first = ticks
                last = ticks
                count += 1
                if start is not None and stop is not None and start <= ticks <= stop:
                    window_count += 1
    except EvidenceError:
        raise
    except (UnicodeError, csv.Error) as exc:
        raise EvidenceError("csv_parse_failed") from exc
    if count == 0:
        raise EvidenceError("csv_has_no_rows")
    if qpc_name is None:
        raise EvidenceError("csv_qpc_column_missing", status="unknown")
    return {
        "size_bytes": len(csv_bytes),
        "first_qpc_ticks": first,
        "last_qpc_ticks": last,
        "row_count": count,
        "timestamps_monotonic": in_order,
        "window_row_count": window_count,
    }


def validate_run_evidence(
    document: dict[str, Any],
    *,
    frame_csv: Path | None = None,
    artifact_root: str | Path | None = None,
    wpr_profile: str | Path | None = None,
    max_etl_verify_bytes: int = DEFAULT_MAX_ETL_VERIFY_BYTES,
    _csv_snapshot_sink: Callable[[bytes], None] | None = None,
) -> dict[str, Any]:
    """Validate sampler completeness, Run association, WPR facts, and clock alignment."""

    if (
        isinstance(max_etl_verify_bytes, bool)
        or not isinstance(max_etl_verify_bytes, int)
        or not 1 <= max_etl_verify_bytes <= MAX_ETL_VERIFY_BYTES
    ):
        raise ValueError(f"max_etl_verify_bytes must be between 1 and {MAX_ETL_VERIFY_BYTES}")

    run_id = document.get("run_id") if isinstance(document.get("run_id"), str) else None
    capture_id = document.get("capture_id")
    if capture_id is None:
        capture_identity = _status("partial", ["capture_id_unavailable"])
    elif not isinstance(capture_id, str) or _CAPTURE_ID.fullmatch(capture_id) is None:
        capture_identity = _status("invalid", ["capture_id_invalid"])
    else:
        capture_identity = _status("valid", [], capture_id=capture_id)
    sample_count = len(document.get("samples", [])) if isinstance(document.get("samples"), list) else 0
    if document.get("capture_status") == "interrupted":
        capture = _status("invalid", ["capture_interrupted"])
    elif document.get("capture_status") != "complete":
        capture = _status("unknown", ["capture_completion_unrecorded"])
    elif document.get("sample_count") != sample_count:
        capture = _status("invalid", ["capture_sample_count_mismatch"])
    else:
        duration = document.get("requested_duration_seconds")
        interval_ms = document.get("sample_interval_milliseconds")
        planned_count = None
        if (
            isinstance(duration, int) and not isinstance(duration, bool) and duration > 0
            and isinstance(interval_ms, int) and not isinstance(interval_ms, bool) and interval_ms > 0
        ):
            nominal = interval_ms / 1000.0
            planned_count = int(duration / nominal)
            if duration - planned_count * nominal >= 1.0:
                planned_count += 1
        if planned_count != sample_count:
            capture = _status("invalid", ["capture_sample_plan_incomplete"], sample_count=sample_count)
        else:
            qpc_quality = _sampler_qpc_quality(document)
            capture = _status(
                qpc_quality["status"], qpc_quality["reason_codes"],
                sample_count=sample_count,
                qpc_timestamps=qpc_quality["status"],
                qpc_frequency=qpc_quality.get("qpc_frequency"),
            )

    manifest_status = _status("unknown", ["run_manifest_not_checked"])
    csv_status = _status("unknown", ["frame_csv_not_provided"] if frame_csv is None else ["run_manifest_not_checked"])
    wpr_status = _status("unknown", ["not_a_wpr_condition"])
    frame_alignment = _status("unknown", ["clock_anchors_unavailable"])
    wpr_window = _status("unknown", ["wpr_clock_anchors_unavailable"])
    crop_qpc: tuple[int, int] | None = None
    pdh_window_utc: tuple[int, int] | None = None
    artifacts: list[dict[str, Any]] = []
    root: Path | None = None
    run: dict[str, Any] | None = None
    run_manifest: dict[str, Any] | None = None
    status_data: dict[str, Any] | None = None
    quality_data: dict[str, Any] | None = None
    pm_artifact: dict[str, Any] | None = None
    wpr_artifact: dict[str, Any] | None = None
    stored_csv_path: Path | None = None
    stored_csv_snapshot: bytes | None = None
    verified_csv_snapshot: bytes | None = None

    try:
        root, run_manifest = _load_manifest(artifact_root, run_id)
        run = run_manifest["run"]
        artifacts = run_manifest["artifacts"]
        status_artifact = _select_one(
            artifacts, role="status", source="legacy-session", content_type="application/json"
        )
        status_data = _read_json_artifact(root, run_id or "", status_artifact)
        session_id = status_data.get("session_id")
        if not isinstance(session_id, str) or run_id != f"legacy:{session_id}":
            raise EvidenceError("run_status_session_id_mismatch")
        session_state = status_data.get("state")
        if session_state is None:
            raise EvidenceError("session_completion_status_unavailable", status="partial")
        if session_state != "completed":
            raise EvidenceError("session_not_completed")
        capture_artifact = status_data.get("artifact")
        if not isinstance(capture_artifact, dict):
            raise EvidenceError("presentmon_capture_metadata_missing", status="unknown")
        returncode = capture_artifact.get("returncode")
        forced_termination = capture_artifact.get("forced_termination")
        if isinstance(returncode, bool) or not isinstance(returncode, int):
            raise EvidenceError("presentmon_returncode_unavailable", status="partial")
        if returncode != 0:
            raise EvidenceError("presentmon_capture_incomplete")
        if forced_termination is True:
            raise EvidenceError("presentmon_capture_incomplete")
        if forced_termination is not False:
            raise EvidenceError("presentmon_termination_status_unavailable", status="partial")
        pm_artifact = _select_one(
            artifacts, role="raw_capture", source="presentmon", content_type="text/csv"
        )
        stored_csv_path, _stored_size, _stored_sha, stored_csv_snapshot = _read_verified_artifact_snapshot(
            root, run_id, pm_artifact, maximum_bytes=MAX_CSV_BYTES
        )
        manifest_status = _status("valid", [], run_id=run_id, run_state=run.get("state"))
    except EvidenceError as exc:
        manifest_status = _status(exc.status, [exc.code], run_id=run_id)

    if root is None or run_id is None or pm_artifact is None or stored_csv_path is None:
        csv_status = _status("unknown", ["csv_run_artifact_unverified"], run_id=run_id)
    else:
        try:
            if stored_csv_snapshot is None:
                raise EvidenceError("csv_artifact_snapshot_unavailable", status="unknown")
            stored_size = len(stored_csv_snapshot)
            stored_sha = hashlib.sha256(stored_csv_snapshot).hexdigest()
            input_size, input_sha = stored_size, stored_sha
            if frame_csv is not None:
                if frame_csv.is_symlink():
                    raise EvidenceError("frame_csv_is_symlink")
                try:
                    same_file = frame_csv.resolve(strict=True) == stored_csv_path.resolve(strict=True)
                except (OSError, RuntimeError) as exc:
                    raise EvidenceError("frame_csv_unavailable", status="unknown") from exc
                if same_file:
                    verified_csv_snapshot = stored_csv_snapshot
                else:
                    verified_csv_snapshot = _read_bounded(frame_csv, maximum_bytes=MAX_CSV_BYTES)
                input_size = len(verified_csv_snapshot)
                input_sha = hashlib.sha256(verified_csv_snapshot).hexdigest()
                if input_size != stored_size or input_sha != stored_sha:
                    raise EvidenceError("frame_csv_does_not_match_run_artifact")
            else:
                verified_csv_snapshot = stored_csv_snapshot
            csv_status = _status(
                "valid", [], artifact_id=pm_artifact.get("artifact_id"), size_bytes=input_size,
                sha256=input_sha, run_id=run_id,
                csv_path_source="provided_file" if frame_csv is not None else "registered_artifact",
            )
        except EvidenceError as exc:
            csv_status = _status(exc.status, [exc.code], run_id=run_id)

    sampler_window = _sampler_window(document)
    if sampler_window is not None:
        sampler_alignment, start_ticks, stop_ticks = sampler_window
        pdh_window_utc = (sampler_alignment.map_ticks(start_ticks), sampler_alignment.map_ticks(stop_ticks))
        if pdh_window_utc[1] <= pdh_window_utc[0]:
            frame_alignment = _status("invalid", ["pdh_utc_window_not_increasing"])
        elif csv_status["status"] == "valid" and root is not None and run_id is not None and status_data is not None:
            artifact_capture = status_data.get("artifact")
            capture_frequency = artifact_capture.get("qpc_frequency") if isinstance(artifact_capture, dict) else None
            pm_alignment = _fit_alignment(
                _anchors(artifact_capture.get("clock_anchors")) if isinstance(artifact_capture, dict) else (),
                capture_frequency,
            )
            if pm_alignment is None:
                frame_alignment = _status("unknown", ["presentmon_qpc_utc_alignment_unavailable"])
            else:
                try:
                    frame_ticks = (
                        pm_alignment.unmap_reference_ns(pdh_window_utc[0]),
                        pm_alignment.unmap_reference_ns(pdh_window_utc[1]),
                    )
                    if frame_ticks[1] <= frame_ticks[0]:
                        raise EvidenceError("mapped_frame_window_not_increasing")
                    if verified_csv_snapshot is None:
                        raise EvidenceError("frame_csv_unavailable", status="unknown")
                    csv_scan = _scan_csv_qpc(verified_csv_snapshot, frame_ticks)
                    first_qpc, last_qpc = csv_scan["first_qpc_ticks"], csv_scan["last_qpc_ticks"]
                    if not isinstance(first_qpc, int) or not isinstance(last_qpc, int) or not csv_scan["row_count"]:
                        raise EvidenceError("frame_csv_has_no_qpc_rows", status="unknown")
                    first_utc, last_utc = pm_alignment.map_ticks(first_qpc), pm_alignment.map_ticks(last_qpc)
                    start_utc, stop_utc = pdh_window_utc
                    start_gap_ns = first_utc - start_utc
                    stop_gap_ns = last_utc - stop_utc
                    uncertainty_ns = (sampler_alignment.maximum_residual_ns or 0) + (pm_alignment.maximum_residual_ns or 0)
                    crop_qpc = frame_ticks
                    intersects = csv_scan["window_row_count"] > 0
                    if not csv_scan["timestamps_monotonic"]:
                        frame_alignment = _status(
                            "invalid", ["frame_csv_qpc_not_monotonic"],
                            pdh_window_utc_ns={"start": start_utc, "stop": stop_utc},
                            csv_start_offset_ms=start_gap_ns / 1_000_000,
                            csv_stop_offset_ms=stop_gap_ns / 1_000_000,
                            uncertainty_ms=uncertainty_ns / 1_000_000,
                            rows_in_pdh_window=csv_scan["window_row_count"],
                            csv_total_row_count=csv_scan["row_count"],
                            csv_first_qpc_ticks=first_qpc,
                            csv_last_qpc_ticks=last_qpc,
                            crop_qpc_ticks={"start": crop_qpc[0], "stop": crop_qpc[1]},
                        )
                    elif not intersects:
                        frame_alignment = _status(
                            "invalid", ["frame_csv_outside_pdh_window"],
                            pdh_window_utc_ns={"start": start_utc, "stop": stop_utc},
                            csv_start_offset_ms=start_gap_ns / 1_000_000,
                            csv_stop_offset_ms=stop_gap_ns / 1_000_000,
                            uncertainty_ms=uncertainty_ns / 1_000_000,
                            rows_in_pdh_window=csv_scan["window_row_count"],
                            csv_total_row_count=csv_scan["row_count"],
                            csv_first_qpc_ticks=first_qpc,
                            csv_last_qpc_ticks=last_qpc,
                            crop_qpc_ticks={"start": crop_qpc[0], "stop": crop_qpc[1]},
                        )
                        crop_qpc = None
                    elif start_gap_ns > uncertainty_ns or stop_gap_ns < -uncertainty_ns:
                        frame_alignment = _status(
                            "partial", ["frame_csv_does_not_cover_full_pdh_window"],
                            pdh_window_utc_ns={"start": start_utc, "stop": stop_utc},
                            csv_start_offset_ms=start_gap_ns / 1_000_000,
                            csv_stop_offset_ms=stop_gap_ns / 1_000_000,
                            uncertainty_ms=uncertainty_ns / 1_000_000,
                            rows_in_pdh_window=csv_scan["window_row_count"],
                            csv_total_row_count=csv_scan["row_count"],
                            csv_first_qpc_ticks=first_qpc,
                            csv_last_qpc_ticks=last_qpc,
                            crop_qpc_ticks={"start": crop_qpc[0], "stop": crop_qpc[1]},
                        )
                    else:
                        frame_alignment = _status(
                            "valid", [],
                            pdh_window_utc_ns={"start": start_utc, "stop": stop_utc},
                            csv_start_offset_ms=start_gap_ns / 1_000_000,
                            csv_stop_offset_ms=stop_gap_ns / 1_000_000,
                            uncertainty_ms=uncertainty_ns / 1_000_000,
                            rows_in_pdh_window=csv_scan["window_row_count"],
                            csv_total_row_count=csv_scan["row_count"],
                            csv_first_qpc_ticks=first_qpc,
                            csv_last_qpc_ticks=last_qpc,
                            crop_qpc_ticks={"start": crop_qpc[0], "stop": crop_qpc[1]},
                        )
                except EvidenceError as exc:
                    frame_alignment = _status(exc.status, [exc.code])
        else:
            frame_alignment = _status("unknown", ["run_manifest_or_frame_csv_unavailable"])
    else:
        frame_alignment = _status("unknown", ["sampler_qpc_utc_alignment_unavailable"])

    if document.get("condition") == "presentmon_wpr":
        if root is None or run_id is None or run_manifest is None:
            wpr_status = _status("unknown", ["wpr_run_manifest_unavailable"], run_id=run_id)
            wpr_window = _status("unknown", ["wpr_run_manifest_unavailable"])
        else:
            try:
                quality_artifact = _select_one(
                    artifacts, role="status", source="wpr", content_type="application/json"
                )
                quality_data = _read_json_artifact(root, run_id, quality_artifact)
                started = quality_data.get("started")
                stopped = quality_data.get("stopped")
                quality_status = quality_data.get("status")
                if started is False:
                    raise EvidenceError("wpr_start_failed")
                if not isinstance(started, bool):
                    raise EvidenceError("wpr_start_status_unavailable", status="partial")
                if stopped is False or (
                    isinstance(quality_status, str)
                    and quality_status in {
                        "stop_failed", "stop_failed_session_inactive", "stop_retry_failed",
                        "etl_missing", "etl_empty", "etl_unreadable", "etl_path_raced",
                        "etl_recovery_link_failed",
                    }
                ):
                    raise EvidenceError("wpr_stop_failed")
                if (
                    stopped is not True
                    or not isinstance(quality_status, str)
                    or quality_status not in {"stopped", "stopped_after_retry"}
                ):
                    raise EvidenceError("wpr_stop_status_unavailable", status="partial")
                start_confirmed = quality_data.get("start_confirmed")
                if start_confirmed is False:
                    raise EvidenceError("wpr_start_confirmation_failed")
                if start_confirmed is not True:
                    raise EvidenceError("wpr_start_confirmation_missing", status="partial")
                if quality_data.get("stop_error") or quality_data.get("start_error"):
                    raise EvidenceError("wpr_lifecycle_error")
                expected_profile = (
                    Path(wpr_profile) if wpr_profile is not None else
                    Path(__file__).resolve().parents[1] / "src/perflens/components/wpr/StutterLight.wprp"
                )
                if expected_profile.is_symlink():
                    raise EvidenceError("wpr_profile_is_symlink")
                _profile_size, profile_sha = _hash_file(expected_profile, maximum_bytes=MAX_PROFILE_BYTES)
                recorded_profile = quality_data.get("profile")
                recorded_profile_sha = quality_data.get("profile_sha256")
                if recorded_profile is None or recorded_profile_sha is None:
                    raise EvidenceError("wpr_profile_metadata_unavailable", status="partial")
                if recorded_profile != expected_profile.name:
                    raise EvidenceError("wpr_profile_name_mismatch")
                if not isinstance(recorded_profile_sha, str) or _SHA256.fullmatch(recorded_profile_sha.lower()) is None:
                    raise EvidenceError("wpr_profile_sha256_invalid")
                if recorded_profile_sha.lower() != profile_sha:
                    raise EvidenceError("wpr_profile_sha256_mismatch")
                etl_size = quality_data.get("etl_size_bytes")
                etl_sha = quality_data.get("etl_sha256")
                if not isinstance(quality_data.get("etl_path"), str) or not quality_data["etl_path"].strip():
                    raise EvidenceError("wpr_etl_path_unrecorded", status="partial")
                if etl_size is None or etl_sha is None:
                    raise EvidenceError("wpr_etl_metadata_unavailable", status="partial")
                if isinstance(etl_size, bool) or not isinstance(etl_size, int) or etl_size < 0:
                    raise EvidenceError("wpr_etl_size_invalid")
                if not isinstance(etl_sha, str) or _SHA256.fullmatch(etl_sha.lower()) is None:
                    raise EvidenceError("wpr_etl_sha256_invalid")
                for field, status_field, expected_status in (
                    ("events_lost", "events_lost_status", None),
                    ("lost_buffers", "lost_buffers_status", "measured_by_xperf_tracestats"),
                ):
                    value = quality_data.get(field)
                    evidence_status = quality_data.get(status_field)
                    if isinstance(value, bool) or not isinstance(value, int):
                        raise EvidenceError(f"{field}_unavailable", status="partial")
                    if value < 0:
                        raise EvidenceError(f"{field}_negative")
                    if field == "events_lost" and (
                        not isinstance(evidence_status, str)
                        or evidence_status not in {"reported_by_wpr_cli", "measured_by_xperf_tracestats"}
                    ):
                        raise EvidenceError("events_lost_measurement_unverified", status="partial")
                    if expected_status is not None and evidence_status != expected_status:
                        raise EvidenceError(f"{field}_measurement_unverified", status="partial")
                    if value > 0:
                        raise EvidenceError(f"{field}_nonzero")
                _validate_wpr_session_binding(quality_data, status_data or {})
                try:
                    wpr_artifact = _select_one(
                        artifacts, role="raw_capture", source="wpr", content_type="application/x-etl"
                    )
                except EvidenceError as exc:
                    if exc.code == "artifact_missing":
                        raise EvidenceError("wpr_etl_artifact_missing") from exc
                    raise
                artifact_sha = wpr_artifact.get("sha256")
                if (
                    etl_size != wpr_artifact.get("size_bytes")
                    or not isinstance(artifact_sha, str)
                    or etl_sha.lower() != artifact_sha.lower()
                ):
                    raise EvidenceError("wpr_etl_artifact_mismatch")
                _etl_path, _actual_size, _actual_sha = _verify_artifact(
                    root, run_id, wpr_artifact, maximum_bytes=max_etl_verify_bytes
                )
                if etl_size <= 0:
                    raise EvidenceError("wpr_etl_empty")
                wpr_status = _status(
                    "valid", [], etl_artifact_id=wpr_artifact.get("artifact_id"),
                    etl_size_bytes=etl_size, etl_sha256=etl_sha.lower(),
                    instance_name=quality_data.get("instance_name"),
                    profile=expected_profile.name, profile_sha256=profile_sha,
                    started=quality_data.get("started"), stopped=quality_data.get("stopped"),
                    start_confirmed=quality_data.get("start_confirmed"),
                    events_lost=quality_data.get("events_lost"),
                    events_lost_status=quality_data.get("events_lost_status"),
                    lost_buffers=quality_data.get("lost_buffers"),
                    lost_buffers_status=quality_data.get("lost_buffers_status"),
                    wpr_quality_status=quality_status,
                )
                if sampler_window is None:
                    wpr_window = _status("unknown", ["sampler_qpc_utc_alignment_unavailable"])
                else:
                    wpr_frequency = quality_data.get("qpc_frequency")
                    anchors = _anchors(quality_data.get("clock_anchors"))
                    wpr_alignment = _fit_alignment(anchors, wpr_frequency)
                    start_anchor = next((item for item in anchors if item.label in {"wpr_started", "wpr_start_verified_after_timeout"}), None)
                    stop_anchor = next((item for item in anchors if item.label == "wpr_stop_requested"), None)
                    if wpr_alignment is None or start_anchor is None or stop_anchor is None:
                        wpr_window = _status("unknown", ["wpr_capture_window_anchors_unavailable"])
                    else:
                        _pdh_alignment, _start_ticks, _stop_ticks = sampler_window
                        start_utc = wpr_alignment.map_ticks(start_anchor.source_ticks)
                        stop_utc = wpr_alignment.map_ticks(stop_anchor.source_ticks)
                        pdh_start, pdh_stop = pdh_window_utc or (0, 0)
                        tolerance = (wpr_alignment.maximum_residual_ns or 0) + (_pdh_alignment.maximum_residual_ns or 0)
                        if stop_utc < start_utc:
                            wpr_window = _status("invalid", ["wpr_window_not_increasing"])
                        elif start_utc > pdh_start + tolerance or stop_utc < pdh_stop - tolerance:
                            wpr_window = _status(
                                "invalid", ["wpr_did_not_cover_pdh_window"],
                                wpr_window_utc_ns={"start": start_utc, "stop_requested": stop_utc},
                                pdh_window_utc_ns={"start": pdh_start, "stop": pdh_stop},
                                uncertainty_ms=tolerance / 1_000_000,
                            )
                        else:
                            wpr_window = _status(
                                "valid", [],
                                wpr_window_utc_ns={"start": start_utc, "stop_requested": stop_utc},
                                pdh_window_utc_ns={"start": pdh_start, "stop": pdh_stop},
                                uncertainty_ms=tolerance / 1_000_000,
                            )
            except EvidenceError as exc:
                wpr_status = _status(exc.status, [exc.code], run_id=run_id)
                if exc.status == "unknown":
                    wpr_window = _status("unknown", [exc.code])
    elif document.get("condition") != "presentmon_wpr":
        wpr_status = _status("valid", ["not_applicable"])

    if document.get("condition") == "presentmon_wpr":
        aggregate = _combine_statuses(
            capture["status"], capture_identity["status"], manifest_status["status"], csv_status["status"],
            wpr_status["status"], wpr_window["status"], frame_alignment["status"],
        )
    elif document.get("condition") == "presentmon_only":
        aggregate = _combine_statuses(
            capture["status"], capture_identity["status"], manifest_status["status"],
            csv_status["status"], frame_alignment["status"]
        )
    else:
        aggregate = _combine_statuses(capture["status"], capture_identity["status"])
    reasons = capture["reason_codes"] + capture_identity["reason_codes"]
    reasons += manifest_status["reason_codes"] + csv_status["reason_codes"]
    if document.get("condition") == "presentmon_wpr":
        reasons += (
            wpr_status["reason_codes"] + wpr_window["reason_codes"]
            + frame_alignment["reason_codes"]
        )
    elif document.get("condition") == "presentmon_only":
        reasons += frame_alignment["reason_codes"]
    if _csv_snapshot_sink is not None and csv_status["status"] == "valid" and verified_csv_snapshot is not None:
        _csv_snapshot_sink(verified_csv_snapshot)
    return {
        "status": aggregate,
        "reason_codes": list(dict.fromkeys(reasons)),
        "capture_completeness": capture,
        "capture_identity": capture_identity,
        "run_manifest": manifest_status,
        "csv_artifact": csv_status,
        "wpr": wpr_status,
        "wpr_window_alignment": wpr_window,
        "frame_window_alignment": frame_alignment,
        "pdh_window_utc_ns": ({"start": pdh_window_utc[0], "stop": pdh_window_utc[1]} if pdh_window_utc else None),
        "frame_window_qpc_ticks": ({"start": crop_qpc[0], "stop": crop_qpc[1]} if crop_qpc else None),
        "run_id": run_id,
    }


__all__ = [
    "DEFAULT_MAX_ETL_VERIFY_BYTES",
    "MAX_ETL_VERIFY_BYTES",
    "validate_run_evidence",
]
