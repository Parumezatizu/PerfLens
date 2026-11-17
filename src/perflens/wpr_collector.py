"""Bounded WPR Memory-mode lifecycle adapter; never stops an unowned session."""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from dataclasses import replace as dataclass_replace

from .clock_sync import ClockAnchor, ClockSyncError, query_windows_qpc_anchor
from .wpr_ownership import (
    WprOwnershipRecord,
    current_machine_id,
    current_process_identity,
    current_user_id,
    probe_process_identity,
    read_record,
    recovery_claim,
    replace_record,
    write_record_exclusive,
)


_SYSTEM_BUFFER_SIZE_KB = 256
_SYSTEM_BUFFER_COUNT = 128
_PROFILE_RELATIVE = Path("src") / "perflens" / "components" / "wpr" / "StutterLight.wprp"
_INSTANCE_PATTERN = re.compile(r"^PerfLens-[A-Za-z0-9_-]{8,64}$")
_OUTPUT_LIMIT = 4096
_LOGGER_OUTPUT_LIMIT = 1024 * 1024
_RECOVERY_GRACE_SECONDS = 60
_RECOVERY_RECORD_NAME = "wpr_recovery.json"
_RECOVERY_ETL_NAME = "wpr_aborted.etl"


@dataclass(frozen=True, slots=True)
class WprCaptureHandle:
    """Token for the unique WPR instance requested by this adapter."""

    instance_name: str
    profile_path: Path
    profile_sha256: str
    started: bool
    status: str
    message: str | None
    started_at_utc_ns: int | None
    start_elapsed_ms: float | None
    qpc_frequency: int | None
    clock_anchors: tuple[ClockAnchor, ...]
    wpr_version: str | None = None
    start_confirmed: bool = True
    measured_buffer_memory_bytes: int | None = None
    buffer_memory_status: str = "configured_capacity_only"
    buffer_probe_elapsed_ms: float | None = None
    ownership_record_path: Path | None = None


@dataclass(frozen=True, slots=True)
class WprRecoveryOutcome:
    """Observable result of one fail-closed stale-owner recovery check."""

    session_id: str
    instance_name: str | None
    status: str
    etl_path: str | None = None
    etl_size_bytes: int | None = None
    etl_sha256: str | None = None
    message: str | None = None


@dataclass(frozen=True, slots=True)
class WprCaptureQuality:
    """Persistable WPR collection quality and Raw ETL facts."""

    status: str
    started: bool
    stopped: bool
    instance_name: str
    profile: str
    profile_sha256: str | None
    logging_mode: str
    system_buffer_size_kb: int
    system_buffer_count: int
    reserved_buffer_bytes: int
    start_elapsed_ms: float | None
    stop_elapsed_ms: float | None
    etl_path: str | None
    etl_size_bytes: int | None
    etl_sha256: str | None
    events_lost: int | None
    events_lost_status: str
    message: str | None = None
    capture_duration_ms: float | None = None
    clock_anchors: tuple[ClockAnchor, ...] = ()
    wpr_version: str | None = None
    measured_buffer_memory_bytes: int | None = None
    buffer_memory_status: str = "configured_capacity_only"
    lost_buffers: int | None = None
    lost_buffers_status: str = "unknown"
    start_confirmed: bool = True
    buffer_probe_elapsed_ms: float | None = None
    qpc_frequency: int | None = None


Runner = Callable[..., subprocess.CompletedProcess[str]]


class WprMemoryCollector:
    """Start one named, bounded WPR session and stop only that owned instance."""

    def __init__(
        self,
        *,
        executable_path: str | Path | None = None,
        profile_path: str | Path | None = None,
        runner: Runner | None = None,
        register_exit_cleanup: bool = True,
        recovery_root: str | Path | None = None,
        recovery_grace_seconds: int = _RECOVERY_GRACE_SECONDS,
    ) -> None:
        self._executable_path = Path(executable_path) if executable_path is not None else None
        self._profile_path = Path(profile_path) if profile_path is not None else _default_profile_path()
        self._runner = runner or subprocess.run
        self._register_exit_cleanup = register_exit_cleanup
        self._exit_cleanup_callbacks: dict[str, Callable[[], None]] = {}
        if isinstance(recovery_grace_seconds, bool) or not isinstance(recovery_grace_seconds, int) or recovery_grace_seconds < 0:
            raise ValueError("recovery_grace_secondsは0以上の整数である必要があります")
        if recovery_root is None:
            default_root = _default_recovery_root()
            self._recovery_root = default_root.resolve() if default_root is not None else None
        else:
            self._recovery_root = Path(recovery_root).expanduser().resolve()
        self._recovery_grace_seconds = recovery_grace_seconds
        self.recovery_outcomes = self.recover_stale() if sys.platform == "win32" else ()

    @property
    def profile_path(self) -> Path:
        return self._profile_path

    def recover_stale(self) -> tuple[WprRecoveryOutcome, ...]:
        """Recover only records whose owner identity is provably no longer live."""

        root = self._recovery_root
        if sys.platform != "win32" or root is None or not root.is_dir() or _is_reparse_point(root):
            return ()
        executable = self._resolve_executable()
        outcomes: list[WprRecoveryOutcome] = []
        try:
            children = tuple(root.iterdir())
        except OSError:
            return (WprRecoveryOutcome("", None, "recovery_root_unavailable"),)
        for session_directory in children:
            if not session_directory.is_dir() or _is_reparse_point(session_directory):
                continue
            record_path = session_directory / _RECOVERY_RECORD_NAME
            if not record_path.exists() and not record_path.is_symlink():
                continue
            outcomes.append(self._recover_one(executable, root, record_path))
        return tuple(outcomes)

    def _ownership_record_path(
        self,
        session_id: str,
        cleanup_etl_path: str | Path | None,
        ownership_record_path: str | Path | None,
    ) -> Path | None:
        if ownership_record_path is not None:
            path = Path(ownership_record_path).expanduser().resolve()
        elif cleanup_etl_path is not None:
            path = Path(cleanup_etl_path).expanduser().resolve().with_name(_RECOVERY_RECORD_NAME)
        elif self._recovery_root is not None:
            path = self._recovery_root / session_id / _RECOVERY_RECORD_NAME
        else:
            return None
        if path.name != _RECOVERY_RECORD_NAME or path.parent.name != session_id:
            raise ValueError("WPR ownership record must be inside its matching session directory")
        if self._recovery_root is not None and not path.parent.is_relative_to(self._recovery_root):
            raise ValueError("WPR ownership record is outside the configured recovery root")
        if cleanup_etl_path is not None:
            cleanup = Path(cleanup_etl_path).expanduser().resolve()
            if cleanup.name != _RECOVERY_ETL_NAME or cleanup.parent != path.parent:
                raise ValueError("WPR recovery ETL must be the fixed artifact beside its ownership record")
        return path

    @staticmethod
    def _update_ownership_record(
        path: Path | None,
        *,
        state: str,
        recovery_status: str | None = None,
        recovery_completed_utc_ns: int | None = None,
        recovery_etl_size_bytes: int | None = None,
        recovery_etl_sha256: str | None = None,
        recovery_message: str | None = None,
    ) -> None:
        if path is None or not path.exists() or path.is_symlink():
            return
        try:
            record = read_record(path)
            updated = dataclass_replace(
                record,
                state=state,
                recovery_status=recovery_status,
                recovery_completed_utc_ns=recovery_completed_utc_ns,
                recovery_etl_size_bytes=recovery_etl_size_bytes,
                recovery_etl_sha256=recovery_etl_sha256,
                recovery_message=recovery_message,
            )
            replace_record(path, updated)
        except (OSError, TypeError, ValueError):
            # A record write failure must not broaden WPR ownership or turn an
            # otherwise usable PresentMon capture into a fatal error.
            return

    @staticmethod
    def _remove_ownership_record(path: Path | None) -> None:
        if path is None or path.is_symlink():
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def _recover_one(
        self,
        executable: Path | None,
        root: Path,
        record_path: Path,
    ) -> WprRecoveryOutcome:
        try:
            record = read_record(record_path)
        except (OSError, UnicodeError, TypeError, ValueError, json.JSONDecodeError) as exc:
            return WprRecoveryOutcome(record_path.parent.name, None, "malformed_record", message=type(exc).__name__)
        if not record_path.parent.resolve().is_relative_to(root.resolve()):
            return WprRecoveryOutcome(record.session_id, record.instance_name, "record_outside_root")
        if record.state == "recovered":
            etl_path = record_path.parent / _RECOVERY_ETL_NAME
            if _is_reparse_point(etl_path) or not etl_path.is_file():
                return WprRecoveryOutcome(
                    record.session_id, record.instance_name, "recovered_artifact_missing",
                    str(etl_path), message="recorded recovery ETL is missing or is a reparse point",
                )
            try:
                size = etl_path.stat().st_size
                digest = _sha256(etl_path)
            except OSError as exc:
                return WprRecoveryOutcome(
                    record.session_id, record.instance_name, "recovered_artifact_unreadable",
                    str(etl_path), message=type(exc).__name__,
                )
            if size <= 0 or size != record.recovery_etl_size_bytes or digest != record.recovery_etl_sha256:
                return WprRecoveryOutcome(
                    record.session_id, record.instance_name, "recovered_artifact_invalid",
                    str(etl_path), size, digest,
                    "recovery ETL does not match the persisted size and SHA-256",
                )
            return WprRecoveryOutcome(
                record.session_id, record.instance_name, "already_recovered",
                str(etl_path), size, digest,
                record.recovery_message,
            )
        if record.state == "inactive":
            return WprRecoveryOutcome(record.session_id, record.instance_name, "already_inactive")
        if record.state not in {"recording", "recovery_failed"}:
            return WprRecoveryOutcome(
                record.session_id, record.instance_name, "ownership_not_confirmed",
                message=f"ownership record state {record.state!r} does not prove a successful WPR start",
            )
        try:
            if record.machine_id != current_machine_id() or record.user_id != current_user_id():
                return WprRecoveryOutcome(record.session_id, record.instance_name, "ownership_context_mismatch")
        except OSError as exc:
            return WprRecoveryOutcome(record.session_id, record.instance_name, "ownership_context_unavailable", message=type(exc).__name__)

        age_ns = time.time_ns() - record.created_utc_ns
        if age_ns < self._recovery_grace_seconds * 1_000_000_000:
            return WprRecoveryOutcome(record.session_id, record.instance_name, "within_stale_grace")
        owner_probe = probe_process_identity(record.owner_pid)
        if owner_probe.status == "present" and owner_probe.creation_filetime == record.owner_creation_filetime:
            return WprRecoveryOutcome(record.session_id, record.instance_name, "owner_still_active")
        if owner_probe.status == "unknown":
            return WprRecoveryOutcome(
                record.session_id, record.instance_name, "owner_identity_unavailable",
                message=f"process probe error {owner_probe.error_code}",
            )
        if owner_probe.status == "present" and owner_probe.creation_filetime is None:
            return WprRecoveryOutcome(record.session_id, record.instance_name, "owner_identity_unavailable")

        lock_path = record_path.with_name(record_path.name + ".lock")
        try:
            with recovery_claim(lock_path) as claimed:
                if not claimed:
                    return WprRecoveryOutcome(record.session_id, record.instance_name, "recovery_in_progress")
                # Re-read and re-check immediately before querying or stopping
                # WPR so concurrent starts cannot act on stale assumptions.
                locked_record = read_record(record_path)
                ownership_identity = (
                    "session_id", "instance_name", "owner_pid", "owner_creation_filetime",
                    "created_utc_ns", "machine_id", "user_id", "profile_sha256",
                )
                if any(getattr(locked_record, name) != getattr(record, name) for name in ownership_identity):
                    return WprRecoveryOutcome(record.session_id, record.instance_name, "ownership_record_changed")
                record = locked_record
                owner_probe = probe_process_identity(record.owner_pid)
                if owner_probe.status == "present" and owner_probe.creation_filetime == record.owner_creation_filetime:
                    return WprRecoveryOutcome(record.session_id, record.instance_name, "owner_still_active")
                if owner_probe.status == "unknown" or (
                    owner_probe.status == "present" and owner_probe.creation_filetime is None
                ):
                    return WprRecoveryOutcome(record.session_id, record.instance_name, "owner_identity_unavailable")
                if executable is None:
                    return WprRecoveryOutcome(record.session_id, record.instance_name, "wpr_unavailable")
                state = self._query_instance_state(executable, record.instance_name)
                if state == "inactive":
                    self._update_ownership_record(
                        record_path, state="inactive", recovery_status="wpr_instance_not_active",
                        recovery_completed_utc_ns=time.time_ns(),
                    )
                    return WprRecoveryOutcome(record.session_id, record.instance_name, "inactive")
                if state != "active":
                    return WprRecoveryOutcome(
                        record.session_id, record.instance_name, "wpr_ownership_unverified",
                        message="WPR status and exact xperf logger did not jointly confirm the instance",
                    )

                etl_path = record_path.parent / _RECOVERY_ETL_NAME
                if _is_reparse_point(etl_path) or etl_path.exists():
                    return WprRecoveryOutcome(record.session_id, record.instance_name, "recovery_output_exists")
                # A second exact logger check narrows the race between status
                # inspection and the scoped stop request.
                if self._query_instance_state(executable, record.instance_name) != "active":
                    return WprRecoveryOutcome(record.session_id, record.instance_name, "wpr_state_changed")
                command = [
                    str(executable), "-stop", str(etl_path), "PerfLens stale owner recovery",
                    "-instancename", record.instance_name,
                ]
                try:
                    result = self._runner(
                        command, shell=False, capture_output=True, text=True,
                        timeout=60.0, check=False,
                    )
                except (OSError, subprocess.SubprocessError) as exc:
                    message = f"scoped WPR recovery stop failed: {type(exc).__name__}"
                    self._update_ownership_record(
                        record_path, state="recovery_failed", recovery_status="recovery_stop_failed",
                        recovery_completed_utc_ns=time.time_ns(), recovery_message=message,
                    )
                    return WprRecoveryOutcome(record.session_id, record.instance_name, "recovery_stop_failed", message=message)
                if result.returncode != 0 or not etl_path.is_file() or _is_reparse_point(etl_path):
                    message = _summary(_result_text(result)) or f"WPR recovery returned exit code {result.returncode} without a valid ETL"
                    self._update_ownership_record(
                        record_path, state="recovery_failed", recovery_status="recovery_output_invalid",
                        recovery_completed_utc_ns=time.time_ns(), recovery_message=message,
                    )
                    return WprRecoveryOutcome(record.session_id, record.instance_name, "recovery_output_invalid", message=message)
                size = etl_path.stat().st_size
                if size <= 0:
                    etl_path.unlink(missing_ok=True)
                    message = "WPR recovery produced an empty ETL"
                    self._update_ownership_record(
                        record_path, state="recovery_failed", recovery_status="recovery_output_invalid",
                        recovery_completed_utc_ns=time.time_ns(), recovery_message=message,
                    )
                    return WprRecoveryOutcome(record.session_id, record.instance_name, "recovery_output_invalid", message=message)
                digest = _sha256(etl_path)
                message = _summary(_result_text(result))
                self._update_ownership_record(
                    record_path, state="recovered", recovery_status="stopped_stale_owned_instance",
                    recovery_completed_utc_ns=time.time_ns(), recovery_etl_size_bytes=size,
                    recovery_etl_sha256=digest, recovery_message=message,
                )
                return WprRecoveryOutcome(
                    record.session_id, record.instance_name, "recovered", str(etl_path), size, digest, message,
                )
        except (OSError, ValueError, TypeError) as exc:
            return WprRecoveryOutcome(record.session_id, record.instance_name, "recovery_deferred", message=type(exc).__name__)

    def _query_instance_state(self, executable: Path, instance_name: str) -> str:
        status_text = self._query_instance_status(executable, instance_name)
        if status_text is None:
            return "unknown"
        recording = _status_is_recording(status_text)
        not_recording = _status_is_not_recording(status_text)
        if recording == not_recording:
            return "unknown"
        xperf = self._resolve_xperf_executable()
        if xperf is None:
            return "unknown"
        try:
            result = self._runner(
                [str(xperf), "-loggers"], shell=False,
                capture_output=True, text=True, timeout=8.0, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return "unknown"
        output = "\n".join(
            value for value in (getattr(result, "stdout", ""), getattr(result, "stderr", ""))
            if isinstance(value, str)
        )
        if result.returncode != 0 or len(output) > _LOGGER_OUTPUT_LIMIT:
            return "unknown"
        exact_logger = _has_exact_wpr_logger(output, instance_name)
        if recording and exact_logger:
            return "active"
        if not_recording and not exact_logger:
            return "inactive"
        return "unknown"

    def _verify_handle_ownership(self, executable: Path, handle: WprCaptureHandle) -> str:
        """Require this process's confirmed start record and exact live logger before stop."""

        record_path = handle.ownership_record_path
        if record_path is not None:
            if _is_reparse_point(record_path) or not record_path.is_file():
                return "ownership_unverified"
            try:
                record = read_record(record_path)
                owner = current_process_identity()
                if owner is None or (
                    record.instance_name != handle.instance_name
                    or record.state != "recording"
                    or record.owner_pid != owner.pid
                    or record.owner_creation_filetime != owner.creation_filetime
                    or record.profile_sha256 != handle.profile_sha256
                    or record.machine_id != current_machine_id()
                    or record.user_id != current_user_id()
                ):
                    return "ownership_unverified"
            except (OSError, TypeError, ValueError, json.JSONDecodeError):
                return "ownership_unverified"
        return self._query_instance_state(executable, handle.instance_name)

    def start(
        self,
        session_id: str,
        *,
        cleanup_etl_path: str | Path | None = None,
        ownership_record_path: str | Path | None = None,
    ) -> WprCaptureHandle:
        instance_name = f"PerfLens-{uuid.uuid4().hex}"
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_idは空でない文字列である必要があります")
        if sys.platform != "win32":
            return self._unavailable(instance_name, "platform_unavailable", "WPRはWindowsでのみ利用できます")
        self.recovery_outcomes = tuple(dict.fromkeys((*self.recovery_outcomes, *self.recover_stale())))
        executable = self._resolve_executable()
        if executable is None:
            return self._unavailable(instance_name, "wpr_unavailable", "Windows Performance Recorder (wpr.exe)が見つかりません")
        try:
            profile = self._profile_path.expanduser().resolve(strict=True)
            if not profile.is_file() or profile.is_symlink():
                raise OSError("profile is not a regular file")
            profile_hash = _sha256(profile)
        except (OSError, RuntimeError, ValueError) as exc:
            return self._unavailable(instance_name, "profile_unavailable", f"StutterLight profileを読み取れません: {type(exc).__name__}")

        # A random instance name narrows collisions but does not prove
        # ownership. Confirm the exact name is unused before writing intent or
        # asking WPR to start it; unknown status degrades to PresentMon-only.
        preflight_state = self._query_instance_state(executable, instance_name)
        if preflight_state != "inactive":
            return self._unavailable(
                instance_name,
                "instance_state_unverified",
                f"WPRの一意instanceが開始前にinactiveと検証できませんでした（{preflight_state}）",
                profile,
                profile_hash,
            )

        record_path = self._ownership_record_path(session_id, cleanup_etl_path, ownership_record_path)
        ownership: WprOwnershipRecord | None = None
        if record_path is not None:
            owner = current_process_identity()
            if owner is None:
                return self._unavailable(
                    instance_name,
                    "owner_identity_unavailable",
                    "WPR ownershipを検証する現在processのcreation timeを取得できません",
                    profile,
                    profile_hash,
                )
            try:
                ownership = WprOwnershipRecord(
                    session_id=session_id,
                    instance_name=instance_name,
                    owner_pid=owner.pid,
                    owner_creation_filetime=owner.creation_filetime,
                    created_utc_ns=time.time_ns(),
                    machine_id=current_machine_id(),
                    user_id=current_user_id(),
                    profile_sha256=profile_hash,
                    state="starting",
                )
                write_record_exclusive(record_path, ownership)
            except (OSError, TypeError, ValueError) as exc:
                return self._unavailable(
                    instance_name,
                    "ownership_record_unavailable",
                    f"WPR開始前にownership recordを保存できません: {type(exc).__name__}",
                    profile,
                    profile_hash,
                )

        wpr_version = self._probe_version(executable, instance_name)

        anchors: list[ClockAnchor] = []
        qpc_frequency: int | None = None
        try:
            anchor, qpc_frequency = query_windows_qpc_anchor("wpr_start_requested")
            anchors.append(anchor)
        except ClockSyncError:
            pass
        command = [
            str(executable),
            "-start",
            f"{profile}!StutterLight.light",
            "-instancename",
            instance_name,
        ]
        started = time.monotonic()
        try:
            result = self._runner(
                command,
                shell=False,
                capture_output=True,
                text=True,
                timeout=20.0,
                check=False,
            )
        except FileNotFoundError:
            self._remove_ownership_record(record_path)
            return self._unavailable(instance_name, "wpr_unavailable", "wpr.exeを起動できません", profile, profile_hash)
        except subprocess.TimeoutExpired:
            status_text = self._query_instance_status(executable, instance_name)
            if status_text is not None and _status_is_recording(status_text):
                self._update_ownership_record(record_path, state="start_indeterminate")
                return self._unavailable(
                    instance_name, "start_indeterminate",
                    "WPR start timed out while the exact name appeared active; ownership was not confirmed, so it was left untouched",
                    profile, profile_hash, wpr_version,
                )
            if status_text is None:
                self._update_ownership_record(record_path, state="start_indeterminate")
                return self._unavailable(
                    instance_name, "start_indeterminate",
                    "WPR start timed out and exact-instance status was unavailable; no automatic stop was attempted",
                    profile, profile_hash, wpr_version,
                )
            self._remove_ownership_record(record_path)
            return self._unavailable(
                instance_name, "start_timeout",
                "WPR start timed out and the exact instance is not recording",
                profile, profile_hash, wpr_version,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            self._remove_ownership_record(record_path)
            return self._unavailable(instance_name, "start_failed", f"WPR startに失敗しました: {type(exc).__name__}", profile, profile_hash)
        elapsed_ms = (time.monotonic() - started) * 1000
        output = _result_text(result)
        if result.returncode != 0:
            status = "access_denied" if _is_access_denied(output) else "start_failed"
            message = _summary(output) or f"wpr.exeが終了コード{result.returncode}を返しました"
            conflict_hint = _kernel_logger_conflict_hint(output)
            if conflict_hint is not None:
                message = f"{message} {conflict_hint}"
            if status == "access_denied":
                self._remove_ownership_record(record_path)
                return WprCaptureHandle(
                    instance_name, profile, profile_hash, False, status, message,
                    None, elapsed_ms, qpc_frequency, tuple(anchors), wpr_version,
                    start_confirmed=False,
                )
            observed = self._query_instance_state(executable, instance_name)
            if observed == "inactive":
                self._remove_ownership_record(record_path)
                return WprCaptureHandle(
                    instance_name, profile, profile_hash, False, status, message,
                    None, elapsed_ms, qpc_frequency, tuple(anchors), wpr_version,
                    start_confirmed=False,
                )
            self._update_ownership_record(record_path, state="start_indeterminate")
            return self._unavailable(
                instance_name,
                "start_indeterminate",
                f"WPR start returned {status}; exact-instance state is {observed}, and ownership was not confirmed",
                profile,
                profile_hash,
                wpr_version,
            )
        try:
            anchor, frequency = query_windows_qpc_anchor("wpr_started")
            if qpc_frequency is None:
                qpc_frequency = frequency
            if frequency == qpc_frequency:
                anchors.append(anchor)
        except ClockSyncError:
            pass
        handle = WprCaptureHandle(
            instance_name, profile, profile_hash, True, "started", None,
            anchors[-1].reference_ns if anchors else None,
            elapsed_ms, qpc_frequency, tuple(anchors), wpr_version,
            ownership_record_path=record_path,
        )
        self._update_ownership_record(record_path, state="recording")
        measured, buffer_status, probe_ms = self._read_live_buffer_memory(instance_name)
        handle = WprCaptureHandle(
            handle.instance_name, handle.profile_path, handle.profile_sha256,
            handle.started, handle.status, handle.message, handle.started_at_utc_ns,
            handle.start_elapsed_ms, handle.qpc_frequency, handle.clock_anchors,
            handle.wpr_version, handle.start_confirmed, measured, buffer_status, probe_ms,
            handle.ownership_record_path,
        )
        return self._register_owned_handle(executable, handle, cleanup_etl_path)

    def stop(self, handle: WprCaptureHandle, etl_path: str | Path) -> WprCaptureQuality:
        if not isinstance(handle, WprCaptureHandle):
            raise TypeError("handleはWprCaptureHandleである必要があります")
        if not handle.started:
            return self._quality(handle, status=handle.status, message=handle.message)
        if not _INSTANCE_PATTERN.fullmatch(handle.instance_name):
            raise ValueError("WPR instance nameがこのcollectorの所有形式ではありません")
        destination = Path(etl_path).expanduser().resolve()
        if destination.exists():
            return self._quality(handle, status="etl_path_exists", message="ETL出力先が既に存在するため上書きしません")
        executable = self._resolve_executable()
        if executable is None:
            return self._quality(handle, status="wpr_unavailable_at_stop", message="WPRが停止時に見つかりません")
        ownership_state = self._verify_handle_ownership(executable, handle)
        if ownership_state != "active":
            if ownership_state == "inactive":
                self._update_ownership_record(
                    handle.ownership_record_path, state="inactive",
                    recovery_status="instance_inactive_before_stop",
                    recovery_completed_utc_ns=time.time_ns(),
                )
                callback = self._exit_cleanup_callbacks.pop(handle.instance_name, None)
                if callback is not None:
                    atexit.unregister(callback)
                return self._quality(
                    handle, status="stop_instance_inactive",
                    message="正確なWPR instanceは既にinactiveでした。停止コマンドは実行していません。",
                )
            return self._quality(
                handle, status="stop_ownership_unverified",
                message="WPR所有権とexact logger状態を確認できず、foreign session保護のため停止しませんでした。",
            )
        command = [
            str(executable),
            "-stop",
            str(destination),
            "PerfLens StutterLight capture",
            "-instancename",
            handle.instance_name,
        ]
        started = time.monotonic()
        stop_anchors: list[ClockAnchor] = []
        try:
            anchor, frequency = query_windows_qpc_anchor("wpr_stop_requested")
            if handle.qpc_frequency == frequency:
                stop_anchors.append(anchor)
        except ClockSyncError:
            pass
        try:
            result = self._runner(
                command,
                shell=False,
                capture_output=True,
                text=True,
                timeout=60.0,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return self._retry_timed_out_stop(executable, handle, destination, command, started, tuple(stop_anchors))
        except (OSError, subprocess.SubprocessError) as exc:
            return self._retry_owned_stop(
                executable, handle, destination, command, started, tuple(stop_anchors),
                f"WPR stop invocation failed: {type(exc).__name__}",
            )
        elapsed_ms = (time.monotonic() - started) * 1000
        output = _result_text(result)
        if result.returncode != 0:
            return self._retry_failed_stop(executable, handle, destination, command, started, tuple(stop_anchors), output, result.returncode)
        cleanup_callback = self._exit_cleanup_callbacks.pop(handle.instance_name, None)
        if cleanup_callback is not None:
            atexit.unregister(cleanup_callback)
        self._remove_ownership_record(handle.ownership_record_path)
        try:
            anchor, frequency = query_windows_qpc_anchor("wpr_stop_completed")
            if handle.qpc_frequency == frequency:
                stop_anchors.append(anchor)
        except ClockSyncError:
            pass
        if not destination.is_file() or destination.is_symlink():
            return self._quality(handle, status="etl_missing", stop_elapsed_ms=elapsed_ms, message="WPR stopは成功しましたがETLがありません", clock_anchors=tuple(stop_anchors))
        try:
            size = destination.stat().st_size
            if size <= 0:
                return self._quality(handle, status="etl_empty", stop_elapsed_ms=elapsed_ms, etl_path=destination, etl_size_bytes=0, message="WPRが空のETLを生成しました", clock_anchors=tuple(stop_anchors))
            digest = _sha256(destination)
        except OSError as exc:
            return self._quality(handle, status="etl_unreadable", stop_elapsed_ms=elapsed_ms, message=f"ETLを検証できません: {type(exc).__name__}")
        cli_events_lost = _parse_events_lost(output)
        events_lost = cli_events_lost
        lost_buffers: int | None = None
        events_lost_status = "reported_by_wpr_cli" if cli_events_lost is not None else "unavailable_xperf_not_found"
        lost_buffers_status = "unavailable_xperf_not_found"
        trace_stats = self._read_trace_stats(destination)
        if trace_stats is not None:
            measured_events, lost_buffers, stats_status = trace_stats
            if measured_events is not None:
                events_lost = measured_events
                events_lost_status = stats_status
            if lost_buffers is not None:
                lost_buffers_status = stats_status
        return self._quality(
            handle,
            status="stopped",
            stopped=True,
            stop_elapsed_ms=elapsed_ms,
            etl_path=destination,
            etl_size_bytes=size,
            etl_sha256=digest,
            events_lost=events_lost,
            events_lost_status=events_lost_status,
            message=_summary(output),
            clock_anchors=tuple(stop_anchors),
            lost_buffers=lost_buffers,
            lost_buffers_status=lost_buffers_status,
        )

    def _register_owned_handle(
        self, executable: Path, handle: WprCaptureHandle, cleanup_etl_path: str | Path | None
    ) -> WprCaptureHandle:
        if self._register_exit_cleanup:
            cleanup_path = Path(cleanup_etl_path).expanduser().resolve() if cleanup_etl_path is not None else None
            callback = lambda: self._cleanup_owned_session(executable, handle, cleanup_path)
            self._exit_cleanup_callbacks[handle.instance_name] = callback
            atexit.register(callback)
        return handle

    def _read_live_buffer_memory(self, instance_name: str) -> tuple[int | None, str, float | None]:
        executable = self._resolve_xperf_executable()
        if executable is None:
            return None, "xperf_unavailable", None
        started = time.monotonic()
        try:
            result = self._runner(
                [str(executable), "-loggers"], shell=False, capture_output=True,
                text=True, timeout=8.0, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None, "xperf_logger_query_failed", (time.monotonic() - started) * 1000
        elapsed = (time.monotonic() - started) * 1000
        output = "\n".join(
            value for value in (getattr(result, "stdout", ""), getattr(result, "stderr", ""))
            if isinstance(value, str)
        )
        if len(output) > _LOGGER_OUTPUT_LIMIT:
            return None, "xperf_logger_output_exceeded_limit", elapsed
        if result.returncode != 0:
            return None, "xperf_logger_query_failed", elapsed
        measured = _parse_logger_buffer_memory(output, instance_name)
        return (
            (measured, "measured_by_xperf_logger_query", elapsed)
            if measured is not None
            else (None, "owned_logger_buffer_unavailable", elapsed)
        )

    def _retry_timed_out_stop(
        self, executable: Path, handle: WprCaptureHandle, destination: Path,
        command: list[str], started: float, prior_anchors: tuple[ClockAnchor, ...],
    ) -> WprCaptureQuality:
        return self._retry_owned_stop(executable, handle, destination, command, started, prior_anchors,
                                      "first WPR stop timed out")

    def _retry_failed_stop(
        self, executable: Path, handle: WprCaptureHandle, destination: Path,
        command: list[str], started: float, prior_anchors: tuple[ClockAnchor, ...],
        output: str, returncode: int,
    ) -> WprCaptureQuality:
        detail = _summary(output) or f"wpr.exeが終了コード{returncode}を返しました"
        return self._retry_owned_stop(executable, handle, destination, command, started, prior_anchors,
                                      f"first WPR stop failed: {detail}")

    def _retry_owned_stop(
        self, executable: Path, handle: WprCaptureHandle, destination: Path,
        command: list[str], started: float, prior_anchors: tuple[ClockAnchor, ...], reason: str,
    ) -> WprCaptureQuality:
        """Retry only the generated instance, writing first to a private recovery path."""
        instance_state = self._verify_handle_ownership(executable, handle)
        if instance_state == "inactive":
            callback = self._exit_cleanup_callbacks.pop(handle.instance_name, None)
            if callback is not None:
                atexit.unregister(callback)
            self._remove_ownership_record(handle.ownership_record_path)
            return self._quality(handle, status="stop_failed_session_inactive", stop_elapsed_ms=(time.monotonic() - started) * 1000,
                                 message=f"{reason}; exact instance is no longer recording")
        if instance_state != "active":
            return self._quality(
                handle, status="stop_ownership_unverified",
                stop_elapsed_ms=(time.monotonic() - started) * 1000,
                message=f"{reason}; exact WPR ownership could not be revalidated, so retry stop was withheld",
            )
        recovery = destination.with_name(f".{destination.stem}.{uuid.uuid4().hex}.recovery{destination.suffix}")
        retry = list(command)
        retry[retry.index("-stop") + 1] = str(recovery)
        try:
            result = self._runner(retry, shell=False, capture_output=True, text=True, timeout=60.0, check=False)
        except (OSError, subprocess.SubprocessError):
            return self._quality(handle, status="stop_retry_failed", stop_elapsed_ms=(time.monotonic() - started) * 1000,
                                 message=f"{reason}; scoped stop retry failed, exit cleanup remains armed")
        retry_output = _result_text(result)
        if result.returncode != 0 or not recovery.is_file() or recovery.is_symlink() or recovery.stat().st_size <= 0:
            recovery.unlink(missing_ok=True)
            return self._quality(handle, status="stop_retry_failed", stop_elapsed_ms=(time.monotonic() - started) * 1000,
                                 events_lost=_parse_events_lost(retry_output),
                                 message=f"{reason}; scoped stop retry did not produce an ETL; exit cleanup remains armed")
        if destination.exists():
            recovery.unlink(missing_ok=True)
            return self._quality(handle, status="etl_path_raced", stop_elapsed_ms=(time.monotonic() - started) * 1000,
                                 message="ETL出力先がstop retry中に作成されたため上書きしません")
        try:
            os.link(recovery, destination)
        except FileExistsError:
            recovery.unlink(missing_ok=True)
            return self._quality(handle, status="etl_path_raced", stop_elapsed_ms=(time.monotonic() - started) * 1000,
                                 message="ETL出力先がstop retry中に作成されたため上書きしません")
        except OSError as exc:
            recovery.unlink(missing_ok=True)
            return self._quality(handle, status="etl_recovery_link_failed", stop_elapsed_ms=(time.monotonic() - started) * 1000,
                                 message=f"retry ETLを安全に確定できません: {type(exc).__name__}")
        recovery.unlink(missing_ok=True)
        callback = self._exit_cleanup_callbacks.pop(handle.instance_name, None)
        if callback is not None:
            atexit.unregister(callback)
        self._remove_ownership_record(handle.ownership_record_path)
        stop_anchors = list(prior_anchors)
        try:
            anchor, frequency = query_windows_qpc_anchor("wpr_stop_retry_completed")
            if handle.qpc_frequency == frequency:
                stop_anchors.append(anchor)
        except ClockSyncError:
            pass
        try:
            size = destination.stat().st_size
            digest = _sha256(destination)
        except OSError as exc:
            return self._quality(handle, status="etl_unreadable", stop_elapsed_ms=(time.monotonic() - started) * 1000,
                                 etl_path=destination, message=f"retry ETLを検証できません: {type(exc).__name__}")
        stats = self._read_trace_stats(destination)
        events_lost, lost_buffers, stat_status = stats if stats else (None, None, "unavailable_xperf_not_found")
        return self._quality(
            handle, status="stopped_after_retry", stopped=True,
            stop_elapsed_ms=(time.monotonic() - started) * 1000,
            etl_path=destination, etl_size_bytes=size, etl_sha256=digest,
            events_lost=events_lost, events_lost_status=stat_status,
            message=f"{reason}; WPR stopped by exact-instance retry",
            clock_anchors=tuple(stop_anchors), lost_buffers=lost_buffers,
            lost_buffers_status=stat_status,
        )

    def _cleanup_owned_session(
        self, executable: Path, handle: WprCaptureHandle, cleanup_path: Path | None
    ) -> None:
        """Save this process's named session on normal interpreter shutdown."""

        if not handle.started:
            return
        if self._verify_handle_ownership(executable, handle) != "active":
            return
        temporary = cleanup_path or Path.cwd() / f"PerfLens-aborted-{handle.instance_name}.etl"
        try:
            if temporary.exists():
                temporary = temporary.with_name(f"{temporary.stem}-{uuid.uuid4().hex[:8]}{temporary.suffix}")
            temporary.parent.mkdir(parents=True, exist_ok=True)
            command = [
                str(executable), "-stop", str(temporary), "PerfLens exit cleanup",
                "-instancename", handle.instance_name,
            ]
            result = self._runner(command, shell=False, capture_output=True, text=True, timeout=10.0, check=False)
            if (
                result.returncode == 0
                and temporary.is_file()
                and not _is_reparse_point(temporary)
                and self._query_instance_state(executable, handle.instance_name) == "inactive"
            ):
                self._remove_ownership_record(handle.ownership_record_path)
        except Exception:
            # Shutdown cleanup is best effort; the normal session path persists
            # its exact failure in WPR quality metadata.
            pass

    def _resolve_executable(self) -> Path | None:
        candidate = self._executable_path
        if candidate is not None:
            return candidate if candidate.is_file() else None
        found = shutil.which("wpr.exe") or shutil.which("wpr")
        if found:
            return Path(found)
        if sys.platform == "win32":
            for root_name in ("ProgramFiles(x86)", "ProgramFiles"):
                root = os.environ.get(root_name)
                if root:
                    candidate = Path(root) / "Windows Kits" / "10" / "Windows Performance Toolkit" / "wpr.exe"
                    if candidate.is_file():
                        return candidate
        return None

    @staticmethod
    def _resolve_xperf_executable() -> Path | None:
        if os.name == "nt":
            found = shutil.which("xperf.exe") or shutil.which("xperf")
            if found:
                return Path(found)
            for root_name in ("ProgramFiles(x86)", "ProgramFiles"):
                root = os.environ.get(root_name)
                if root:
                    candidate = Path(root) / "Windows Kits" / "10" / "Windows Performance Toolkit" / "xperf.exe"
                    if candidate.is_file():
                        return candidate
        return None

    def _probe_version(self, executable: Path, instance_name: str) -> str | None:
        """Read WPR's version banner without changing any trace session."""

        output = self._query_instance_status(executable, instance_name)
        if output is None:
            return None
        match = re.search(
            r"Windows Performance Recorder Version\s+([^\r\n]+)",
            output,
            re.IGNORECASE,
        )
        return match.group(1).strip()[:128] if match else None

    def _query_instance_status(self, executable: Path, instance_name: str) -> str | None:
        try:
            result = self._runner(
                [str(executable), "-status", "-instancename", instance_name],
                shell=False,
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        return _result_text(result)

    def _read_trace_stats(self, etl_path: Path) -> tuple[int | None, int | None, str] | None:
        executable = self._resolve_xperf_executable()
        if executable is None:
            return None
        try:
            result = self._runner(
                [str(executable), "-i", str(etl_path), "-a", "tracestats"],
                shell=False,
                capture_output=True,
                text=True,
                timeout=60.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        output = _result_text(result)
        events = _parse_trace_stat(output, "Events")
        buffers = _parse_trace_stat(output, "Buffers")
        if events is None and buffers is None:
            return None
        return events, buffers, "measured_by_xperf_tracestats"

    @staticmethod
    def _unavailable(
        instance: str,
        status: str,
        message: str,
        profile: Path | None = None,
        profile_hash: str | None = None,
        wpr_version: str | None = None,
    ) -> WprCaptureHandle:
        return WprCaptureHandle(
            instance, profile or _default_profile_path(), profile_hash or "", False,
            status, message, None, None, None, (), wpr_version,
            start_confirmed=False,
        )

    @staticmethod
    def _quality(
        handle: WprCaptureHandle,
        *,
        status: str,
        stopped: bool = False,
        stop_elapsed_ms: float | None = None,
        etl_path: Path | None = None,
        etl_size_bytes: int | None = None,
        etl_sha256: str | None = None,
        events_lost: int | None = None,
        events_lost_status: str = "unknown",
        message: str | None = None,
        clock_anchors: tuple[ClockAnchor, ...] = (),
        lost_buffers: int | None = None,
        lost_buffers_status: str = "unknown",
    ) -> WprCaptureQuality:
        stop_anchor = next((item for item in clock_anchors if item.label == "wpr_stop_requested"), None)
        if stop_anchor is None and clock_anchors:
            stop_anchor = clock_anchors[-1]
        start_anchor = next(
            (item for item in reversed(handle.clock_anchors)
             if item.label in {"wpr_started", "wpr_start_verified_after_timeout"}),
            None,
        )
        duration_ms = None
        if start_anchor is not None and stop_anchor is not None:
            duration_ms = max(0.0, (stop_anchor.source_ticks - start_anchor.source_ticks) * 1000 / (handle.qpc_frequency or 1))
        return WprCaptureQuality(
            status, handle.started, stopped, handle.instance_name,
            handle.profile_path.name, handle.profile_sha256 or None, "memory_circular",
            _SYSTEM_BUFFER_SIZE_KB, _SYSTEM_BUFFER_COUNT,
            _SYSTEM_BUFFER_SIZE_KB * 1024 * _SYSTEM_BUFFER_COUNT,
            handle.start_elapsed_ms, stop_elapsed_ms,
            str(etl_path) if etl_path else None, etl_size_bytes, etl_sha256,
            events_lost, events_lost_status, message, duration_ms,
            tuple(dict.fromkeys((*handle.clock_anchors, *clock_anchors))),
            handle.wpr_version, handle.measured_buffer_memory_bytes,
            handle.buffer_memory_status, lost_buffers, lost_buffers_status,
            handle.start_confirmed, handle.buffer_probe_elapsed_ms, handle.qpc_frequency,
        )


def _default_profile_path() -> Path:
    if getattr(__import__("sys"), "frozen", False):
        import sys

        return Path(sys.executable).resolve().parent / "perflens" / "components" / "wpr" / "StutterLight.wprp"
    repository_root = Path(__file__).resolve().parents[2]
    return repository_root / _PROFILE_RELATIVE


def _result_text(result: subprocess.CompletedProcess[str]) -> str:
    return "\n".join(
        value for value in (getattr(result, "stdout", ""), getattr(result, "stderr", ""))
        if isinstance(value, str) and value
    )[:_OUTPUT_LIMIT]


def _summary(value: str) -> str | None:
    clean = " ".join(value.split())
    return clean[:512] if clean else None


def _is_access_denied(value: str) -> bool:
    normalized = value.casefold()
    return any(token in normalized for token in ("access is denied", "access denied", "elevat", "administrator privilege"))


def _kernel_logger_conflict_hint(value: str) -> str | None:
    """Return user guidance when another session holds the NT Kernel Logger.

    WPR enables its SystemCollector through the shared kernel logger. When a
    foreign session (vendor monitor, forgotten logman/xperf command, another
    recorder) already owns it with incompatible flags, wpr.exe fails with
    0xc5585011 "Failed to enable the policy to profile system performance".
    The raw message names no owner, so translate it into an actionable hint.
    PerfLens never stops the foreign session itself.
    """

    normalized = value.casefold()
    if "0xc5585011" not in normalized and "failed to enable the policy" not in normalized:
        return None
    return (
        "NT Kernel Loggerを他の記録セッションが使用中のため、高詳細（WPR）を開始できません。"
        "心当たりの記録ツール（他社の計測ソフト、logman/xperfの残骸など）を終了するか、"
        "管理者ターミナルで `logman query -ets` で所有者を確認し、不要なら "
        "`logman stop \"NT Kernel Logger\" -ets` で停止してから再計測してください。"
        "PresentMonの通常計測は継続できます。"
    )


def _parse_events_lost(value: str) -> int | None:
    match = re.search(r"events?\s+lost\s*[:=]\s*(\d+)", value, re.IGNORECASE)
    return int(match.group(1)) if match else None


def _status_is_recording(value: str) -> bool:
    normalized = value.casefold()
    return "wpr recording is in progress" in normalized or "wpr is recording" in normalized


def _status_is_not_recording(value: str) -> bool:
    normalized = value.casefold()
    return bool(
        re.search(r"\bwpr\s+is\s+not\s+recording\b", normalized)
        or re.search(r"\bwpr\s+is\s+not\s+currently\s+recording\b", normalized)
    )


def _has_exact_wpr_logger(value: str, instance_name: str) -> bool:
    expected = f"WPR_initiated_{instance_name}_WPR System Collector"
    for line in value.splitlines():
        match = re.match(r"\s*(?:Logger\s+Name|LoggerName)\s*:\s*(.*?)\s*$", line, re.IGNORECASE)
        if match is not None and match.group(1).strip() == expected:
            return True
    return False


def _parse_trace_stat(value: str, item: str) -> int | None:
    match = re.search(
        rf"(?:Total\s+)?#\s*Lost\s+{re.escape(item)}\s*:\s*(\d+)",
        value,
        re.IGNORECASE,
    )
    return int(match.group(1)) if match else None


def _parse_logger_buffer_memory(value: str, instance_name: str) -> int | None:
    """Measure only the system logger block owned by this exact WPR instance."""

    expected = f"WPR_initiated_{instance_name}_WPR System Collector"
    blocks = re.split(r"(?im)(?=^\s*(?:Logger\s+Name|LoggerName)\s*:)", value)
    for block in blocks:
        name = re.search(r"(?im)^\s*(?:Logger\s+Name|LoggerName)\s*:\s*(.*?)\s*$", block)
        if name is None or name.group(1).strip() != expected:
            continue
        buffer_size = re.search(r"(?im)^\s*Buffer\s+Size\s*:\s*(\d+)\s*$", block)
        buffer_count = re.search(r"(?im)^\s*Number\s+of\s+Buffers\s*:\s*(\d+)\s*$", block)
        if buffer_size is None or buffer_count is None:
            return None
        size_kb = int(buffer_size.group(1))
        count = int(buffer_count.group(1))
        if not (1 <= size_kb <= 1024 * 1024 and 1 <= count <= 1_000_000):
            return None
        return size_kb * 1024 * count
    return None


def _is_reparse_point(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    return path.is_symlink() or bool(attributes & 0x400)


def _default_recovery_root() -> Path | None:
    if os.name != "nt":
        return None
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return None
    return Path(local_app_data) / "PerfLens" / "sessions"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


__all__ = ["WprCaptureHandle", "WprCaptureQuality", "WprMemoryCollector", "WprRecoveryOutcome"]
