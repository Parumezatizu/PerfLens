"""Bounded history re-extraction for the optional WPR ETL analysis."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import threading
from pathlib import Path
from typing import Any

from .artifact_store import ArtifactStoreError, FilesystemArtifactStore, RunManifest
from .domain import Artifact
from .etl_analysis import EtlAnalysisOutcome, EtlAnalysisService, skipped_outcome
from .etw_correlation import TraceProcessingAdapter


_GIB = 1024 * 1024 * 1024
_MIB = 1024 * 1024
_COPY_CHUNK_BYTES = 1024 * 1024
_MAX_METADATA_BYTES = 1024 * 1024
_SAFE_PROCESS_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,127}$")
_SAFE_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")


class EtlHistoryAnalysisService:
    """Reuse or rebuild an ETL analysis from one immutable Run Artifact.

    The only process this service can launch is the configured
    TraceProcessingAdapter. Its private work directory contains the verified
    ETL copy and bounded JSONL output and is removed on every exit path.
    """

    def __init__(
        self,
        store: FilesystemArtifactStore,
        *,
        extractor: TraceProcessingAdapter | None = None,
        analysis_service: EtlAnalysisService | None = None,
        scratch_parent: str | Path | None = None,
        max_etl_bytes: int = _GIB,
        max_output_bytes: int = 32 * _MIB,
        scratch_reserve_bytes: int = 256 * _MIB,
    ) -> None:
        if not isinstance(store, FilesystemArtifactStore):
            raise TypeError("store must be FilesystemArtifactStore")
        for name, value in (
            ("max_etl_bytes", max_etl_bytes),
            ("max_output_bytes", max_output_bytes),
            ("scratch_reserve_bytes", scratch_reserve_bytes),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        self._store = store
        self._extractor = extractor or TraceProcessingAdapter()
        self._analysis = analysis_service or EtlAnalysisService(store)
        self._scratch_parent = Path(scratch_parent) if scratch_parent is not None else None
        self._max_etl_bytes = max_etl_bytes
        self._max_output_bytes = max_output_bytes
        self._scratch_reserve_bytes = scratch_reserve_bytes

    def analyze(
        self,
        run_id: str,
        *,
        cancellation_event: threading.Event | None = None,
    ) -> EtlAnalysisOutcome:
        """Reuse a valid result or safely re-extract one completed Run's ETL."""

        existing = self._analysis.load_existing(run_id)
        if existing is not None:
            return existing
        if cancellation_event is not None and cancellation_event.is_set():
            return skipped_outcome("skipped", "history_cancelled", run_id=run_id)
        try:
            manifest = self._store.read_manifest(run_id)
        except Exception:
            return skipped_outcome("unavailable", "run_manifest_unavailable", run_id=run_id)
        if manifest.run.state != "collected":
            return skipped_outcome("unavailable", "history_run_ineligible", run_id=run_id)

        etl_artifacts = tuple(
            item for item in manifest.artifacts
            if item.role == "raw_capture"
            and item.source == "wpr"
            and item.content_type == "application/x-etl"
        )
        if not etl_artifacts:
            return skipped_outcome("unavailable", "source_etl_unavailable", run_id=run_id)
        if len(etl_artifacts) != 1:
            return skipped_outcome("unavailable", "source_etl_ambiguous", run_id=run_id)
        source_etl = etl_artifacts[0]
        if (
            source_etl.size_bytes is None
            or source_etl.sha256 is None
            or not re.fullmatch(r"[0-9a-f]{64}", source_etl.sha256)
        ):
            return skipped_outcome(
                "unavailable", "source_etl_metadata_missing", source_etl.artifact_id,
                source_etl.sha256, run_id=run_id,
            )
        if source_etl.size_bytes > self._max_etl_bytes:
            return skipped_outcome(
                "resource_rejected", "etl_size_limit", source_etl.artifact_id,
                source_etl.sha256, run_id=run_id,
            )
        if cancellation_event is not None and cancellation_event.is_set():
            return skipped_outcome(
                "skipped", "history_cancelled", source_etl.artifact_id,
                source_etl.sha256, run_id=run_id,
            )
        try:
            extractor_available = bool(self._extractor.available)
        except Exception:
            extractor_available = False
        if not extractor_available:
            return skipped_outcome(
                "unavailable", "extractor_unavailable", source_etl.artifact_id,
                source_etl.sha256, run_id=run_id,
            )

        process_name = _target_process_name(self._store, manifest)
        if process_name is None:
            return skipped_outcome(
                "unavailable", "target_identity_unavailable", source_etl.artifact_id,
                source_etl.sha256, run_id=run_id,
            )
        profile, loss_status = _wpr_quality(
            self._store,
            manifest,
            expected_etl_sha256=source_etl.sha256,
        )

        scratch_parent = self._scratch_parent or Path(tempfile.gettempdir())
        try:
            scratch_info = scratch_parent.stat()
            if not stat.S_ISDIR(scratch_info.st_mode) or scratch_parent.is_symlink():
                raise OSError("unsafe scratch directory")
            free_bytes = shutil.disk_usage(scratch_parent).free
        except OSError:
            return skipped_outcome(
                "unavailable", "scratch_directory_unavailable", source_etl.artifact_id,
                source_etl.sha256, run_id=run_id,
            )
        required_bytes = source_etl.size_bytes + self._max_output_bytes + self._scratch_reserve_bytes
        if free_bytes < required_bytes:
            return skipped_outcome(
                "resource_rejected", "scratch_space_insufficient", source_etl.artifact_id,
                source_etl.sha256, run_id=run_id,
            )

        try:
            with tempfile.TemporaryDirectory(prefix="perflens-etl-history-", dir=scratch_parent) as directory:
                work = Path(directory)
                etl_path = work / "source.etl"
                raw_directory = work / "export"
                raw_directory.mkdir()
                copied = _copy_verified_etl(
                    self._store,
                    source_etl,
                    etl_path,
                    max_bytes=self._max_etl_bytes,
                    cancellation_event=cancellation_event,
                )
                if copied == "cancelled":
                    return skipped_outcome(
                        "skipped", "history_cancelled", source_etl.artifact_id,
                        source_etl.sha256, run_id=run_id,
                    )
                if copied == "too_large":
                    return skipped_outcome(
                        "resource_rejected", "etl_size_limit", source_etl.artifact_id,
                        source_etl.sha256, run_id=run_id,
                    )
                if copied != "verified":
                    return skipped_outcome(
                        "failed", "source_etl_integrity_mismatch", source_etl.artifact_id,
                        source_etl.sha256, run_id=run_id,
                    )
                if cancellation_event is not None and cancellation_event.is_set():
                    return skipped_outcome(
                        "skipped", "history_cancelled", source_etl.artifact_id,
                        source_etl.sha256, run_id=run_id,
                    )
                try:
                    extracted = self._extractor.extract(
                        etl_path,
                        raw_directory,
                        target_executable=process_name,
                        cancellation_event=cancellation_event,
                        max_etl_bytes=self._max_etl_bytes,
                        max_output_bytes=self._max_output_bytes,
                    )
                except Exception:
                    return skipped_outcome(
                        "failed", "extractor_failed", source_etl.artifact_id,
                        source_etl.sha256, run_id=run_id,
                    )
                if extracted.status != "extracted":
                    status = "skipped" if extracted.status == "cancelled" else (
                        "resource_rejected" if extracted.status in {
                            "etl_too_large", "skipped_resource_limit", "output_limit_exceeded",
                        } else "failed"
                    )
                    reason = {
                        "cancelled": "history_cancelled",
                        "etl_too_large": "etl_size_limit",
                        "skipped_resource_limit": "extractor_resource_limit",
                        "output_limit_exceeded": "extractor_output_limit",
                        "timeout": "extractor_timeout",
                        "extractor_unavailable": "extractor_unavailable",
                        "platform_unavailable": "extractor_platform_unavailable",
                    }.get(extracted.status, "extractor_failed")
                    return skipped_outcome(
                        status, reason, source_etl.artifact_id, source_etl.sha256,
                        run_id=run_id,
                    )
                if cancellation_event is not None and cancellation_event.is_set():
                    return skipped_outcome(
                        "skipped", "history_cancelled", source_etl.artifact_id,
                        source_etl.sha256, run_id=run_id,
                    )
                trace_version = trace_processing_version(raw_directory)
                return self._analysis.analyze_export(
                    run_id,
                    source_etl,
                    raw_directory,
                    trace_processing_version=trace_version,
                    wpr_profile=profile,
                    # WPR's product profile is circular; event endpoints do not
                    # prove the oldest retained interval.
                    trace_coverage_status="unknown",
                    trace_loss_status=loss_status,
                )
        except (OSError, ArtifactStoreError):
            return skipped_outcome(
                "failed", "history_io_failed", source_etl.artifact_id,
                source_etl.sha256, run_id=run_id,
            )


def _copy_verified_etl(
    store: FilesystemArtifactStore,
    artifact: Artifact,
    destination: Path,
    *,
    max_bytes: int,
    cancellation_event: threading.Event | None,
) -> str:
    digest = hashlib.sha256()
    total = 0
    try:
        with store.open(artifact) as source, destination.open("xb") as target:
            while chunk := source.read(_COPY_CHUNK_BYTES):
                if cancellation_event is not None and cancellation_event.is_set():
                    return "cancelled"
                total += len(chunk)
                if total > max_bytes or total > (artifact.size_bytes or 0):
                    return "too_large"
                digest.update(chunk)
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())
    except (ArtifactStoreError, OSError):
        return "read_error"
    if (
        total != artifact.size_bytes
        or digest.hexdigest() != artifact.sha256
    ):
        return "integrity_mismatch"
    try:
        info = destination.lstat()
        if not stat.S_ISREG(info.st_mode) or destination.is_symlink():
            return "integrity_mismatch"
    except OSError:
        return "integrity_mismatch"
    return "verified"


def _target_process_name(store: FilesystemArtifactStore, manifest: RunManifest) -> str | None:
    artifacts = tuple(
        item for item in manifest.artifacts
        if item.role == "manifest"
        and item.source == "legacy-session"
        and item.content_type == "application/json"
    )
    if len(artifacts) != 1 or artifacts[0].size_bytes is None or artifacts[0].size_bytes > _MAX_METADATA_BYTES:
        return None
    try:
        with store.open(artifacts[0]) as stream:
            raw = stream.read(_MAX_METADATA_BYTES + 1)
        if len(raw) > _MAX_METADATA_BYTES:
            return None
        payload = json.loads(raw.decode("utf-8-sig"), parse_constant=_reject_json_constant)
    except (ArtifactStoreError, OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return None
    process = payload.get("process") if isinstance(payload, dict) else None
    name = process.get("name") if isinstance(process, dict) else None
    if (
        not isinstance(name, str)
        or not _SAFE_PROCESS_NAME.fullmatch(name)
        or "/" in name
        or "\\" in name
        or ":" in name
    ):
        return None
    return name


def _wpr_quality(
    store: FilesystemArtifactStore,
    manifest: RunManifest,
    *,
    expected_etl_sha256: str,
) -> tuple[str, str]:
    if not re.fullmatch(r"[0-9a-f]{64}", expected_etl_sha256):
        return "unknown", "unknown"
    artifacts = tuple(
        item for item in manifest.artifacts
        if item.role == "status"
        and item.source == "wpr"
        and item.content_type == "application/json"
    )
    if len(artifacts) != 1 or artifacts[0].size_bytes is None or artifacts[0].size_bytes > _MAX_METADATA_BYTES:
        return "unknown", "unknown"
    try:
        with store.open(artifacts[0]) as stream:
            raw = stream.read(_MAX_METADATA_BYTES + 1)
        if len(raw) > _MAX_METADATA_BYTES:
            return "unknown", "unknown"
        payload = json.loads(raw.decode("utf-8-sig"), parse_constant=_reject_json_constant)
    except (ArtifactStoreError, OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return "unknown", "unknown"
    if not isinstance(payload, dict):
        return "unknown", "unknown"
    if payload.get("etl_sha256") != expected_etl_sha256:
        return "unknown", "unknown"
    profile = payload.get("profile")
    safe_profile = profile if isinstance(profile, str) and len(profile) <= 256 else "unknown"
    events_lost = payload.get("events_lost")
    lost_buffers = payload.get("lost_buffers")
    if (
        _positive_integer_or_zero(events_lost) and events_lost > 0
        or _positive_integer_or_zero(lost_buffers) and lost_buffers > 0
    ):
        loss = "loss_detected"
    elif (
        type(events_lost) is int
        and events_lost == 0
        and type(lost_buffers) is int
        and lost_buffers == 0
        and payload.get("events_lost_status") == "measured_by_xperf_tracestats"
        and payload.get("lost_buffers_status") == "measured_by_xperf_tracestats"
    ):
        loss = "verified_zero"
    else:
        loss = "unknown"
    return safe_profile, loss


def trace_processing_version(raw_directory: str | Path) -> str:
    raw_directory = Path(raw_directory)
    metadata = raw_directory / "metadata.json"
    try:
        info = metadata.lstat()
        if not stat.S_ISREG(info.st_mode) or metadata.is_symlink() or info.st_size > _MAX_METADATA_BYTES:
            return "unknown"
        with metadata.open("rb") as stream:
            raw = stream.read(_MAX_METADATA_BYTES + 1)
        if len(raw) > _MAX_METADATA_BYTES:
            return "unknown"
        payload = json.loads(raw.decode("utf-8-sig"), parse_constant=_reject_json_constant)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return "unknown"
    version = payload.get("trace_processing_version") if isinstance(payload, dict) else None
    return version if isinstance(version, str) and _SAFE_VERSION.fullmatch(version) else "unknown"


def _positive_integer_or_zero(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"unsupported JSON constant: {value}")


__all__ = ["EtlHistoryAnalysisService", "trace_processing_version"]
