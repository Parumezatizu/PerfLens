"""Bounded WPR Memory-mode lifecycle adapter; never stops an unowned session."""

from __future__ import annotations

import atexit
import hashlib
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

from .clock_sync import ClockAnchor, ClockSyncError, query_windows_qpc_anchor


_SYSTEM_BUFFER_SIZE_KB = 256
_SYSTEM_BUFFER_COUNT = 128
_PROFILE_RELATIVE = Path("src") / "perflens" / "components" / "wpr" / "StutterLight.wprp"
_INSTANCE_PATTERN = re.compile(r"^PerfLens-[A-Za-z0-9_-]{8,64}$")
_OUTPUT_LIMIT = 4096
_LOGGER_OUTPUT_LIMIT = 1024 * 1024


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
    ) -> None:
        self._executable_path = Path(executable_path) if executable_path is not None else None
        self._profile_path = Path(profile_path) if profile_path is not None else _default_profile_path()
        self._runner = runner or subprocess.run
        self._register_exit_cleanup = register_exit_cleanup
        self._exit_cleanup_callbacks: dict[str, Callable[[], None]] = {}

    @property
    def profile_path(self) -> Path:
        return self._profile_path

    def start(self, session_id: str, *, cleanup_etl_path: str | Path | None = None) -> WprCaptureHandle:
        instance_name = f"PerfLens-{uuid.uuid4().hex}"
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_idは空でない文字列である必要があります")
        if sys.platform != "win32":
            return self._unavailable(instance_name, "platform_unavailable", "WPRはWindowsでのみ利用できます")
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
            return self._unavailable(instance_name, "wpr_unavailable", "wpr.exeを起動できません", profile, profile_hash)
        except subprocess.TimeoutExpired:
            status_text = self._query_instance_status(executable, instance_name)
            if status_text is not None and _status_is_recording(status_text):
                try:
                    anchor, frequency = query_windows_qpc_anchor("wpr_start_verified_after_timeout")
                    if qpc_frequency is None:
                        qpc_frequency = frequency
                    if frequency == qpc_frequency:
                        anchors.append(anchor)
                except ClockSyncError:
                    pass
                handle = WprCaptureHandle(
                    instance_name, profile, profile_hash, True,
                    "start_recovered_after_timeout",
                    "WPR start command timed out; the exact named instance was confirmed active",
                    anchors[-1].reference_ns if anchors else None,
                    (time.monotonic() - started) * 1000,
                    qpc_frequency, tuple(anchors), wpr_version,
                )
                measured, buffer_status, probe_ms = self._read_live_buffer_memory(instance_name)
                handle = WprCaptureHandle(
                    handle.instance_name, handle.profile_path, handle.profile_sha256,
                    handle.started, handle.status, handle.message, handle.started_at_utc_ns,
                    handle.start_elapsed_ms, handle.qpc_frequency, handle.clock_anchors,
                    handle.wpr_version, True, measured, buffer_status, probe_ms,
                )
                return self._register_owned_handle(executable, handle, cleanup_etl_path)
            if status_text is None:
                # The generated UUID instance name can only refer to the start
                # request above. Keep ownership and stop that exact name later
                # even though WPR could not confirm the timed-out command.
                try:
                    anchor, frequency = query_windows_qpc_anchor("wpr_start_indeterminate")
                    if qpc_frequency is None:
                        qpc_frequency = frequency
                    if frequency == qpc_frequency:
                        anchors.append(anchor)
                except ClockSyncError:
                    pass
                handle = WprCaptureHandle(
                    instance_name, profile, profile_hash, True,
                    "start_status_indeterminate",
                    "WPR start timed out and the exact instance status could not be queried; scoped stop/exit cleanup remains armed",
                    anchors[-1].reference_ns if anchors else None,
                    (time.monotonic() - started) * 1000,
                    qpc_frequency, tuple(anchors), wpr_version,
                    start_confirmed=False,
                )
                return self._register_owned_handle(executable, handle, cleanup_etl_path)
            return self._unavailable(
                instance_name, "start_timeout",
                "WPR start timed out and its unique instance is not recording",
                profile, profile_hash, wpr_version,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return self._unavailable(instance_name, "start_failed", f"WPR startに失敗しました: {type(exc).__name__}", profile, profile_hash)
        elapsed_ms = (time.monotonic() - started) * 1000
        output = _result_text(result)
        if result.returncode != 0:
            status = "access_denied" if _is_access_denied(output) else "start_failed"
            message = _summary(output) or f"wpr.exeが終了コード{result.returncode}を返しました"
            return WprCaptureHandle(
                instance_name, profile, profile_hash, False, status, message,
                None, elapsed_ms, qpc_frequency, tuple(anchors), wpr_version,
                start_confirmed=False,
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
        )
        measured, buffer_status, probe_ms = self._read_live_buffer_memory(instance_name)
        handle = WprCaptureHandle(
            handle.instance_name, handle.profile_path, handle.profile_sha256,
            handle.started, handle.status, handle.message, handle.started_at_utc_ns,
            handle.start_elapsed_ms, handle.qpc_frequency, handle.clock_anchors,
            handle.wpr_version, handle.start_confirmed, measured, buffer_status, probe_ms,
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
        status_text = self._query_instance_status(executable, handle.instance_name)
        if status_text is not None and not _status_is_recording(status_text):
            callback = self._exit_cleanup_callbacks.pop(handle.instance_name, None)
            if callback is not None:
                atexit.unregister(callback)
            return self._quality(handle, status="stop_failed_session_inactive", stop_elapsed_ms=(time.monotonic() - started) * 1000,
                                 message=f"{reason}; exact instance is no longer recording")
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
        temporary = cleanup_path or Path.cwd() / f"PerfLens-aborted-{handle.instance_name}.etl"
        try:
            if temporary.exists():
                temporary = temporary.with_name(f"{temporary.stem}-{uuid.uuid4().hex[:8]}{temporary.suffix}")
            temporary.parent.mkdir(parents=True, exist_ok=True)
            command = [
                str(executable), "-stop", str(temporary), "PerfLens exit cleanup",
                "-instancename", handle.instance_name,
            ]
            self._runner(command, shell=False, capture_output=True, text=True, timeout=10.0, check=False)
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
            events_lost, events_lost_status, message, duration_ms, clock_anchors,
            handle.wpr_version, handle.measured_buffer_memory_bytes,
            handle.buffer_memory_status, lost_buffers, lost_buffers_status,
            handle.start_confirmed, handle.buffer_probe_elapsed_ms,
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


def _parse_events_lost(value: str) -> int | None:
    match = re.search(r"events?\s+lost\s*[:=]\s*(\d+)", value, re.IGNORECASE)
    return int(match.group(1)) if match else None


def _status_is_recording(value: str) -> bool:
    normalized = value.casefold()
    return "wpr recording is in progress" in normalized or "wpr is recording" in normalized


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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


__all__ = ["WprCaptureHandle", "WprCaptureQuality", "WprMemoryCollector"]
