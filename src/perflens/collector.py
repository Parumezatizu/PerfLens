"""Cross-platform lifecycle wrapper for an embedded PresentMon CLI."""

from __future__ import annotations

import hashlib
import csv
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol

from .clock_sync import ClockAnchor, ClockSyncError, query_windows_qpc_anchor
from .processes import ProcessIdentity
from .stutter_detector import StutterCandidate, StutterDetector
from .windows_presentmon import PresentMonStopAdapter, WindowsPresentMonStopAdapter


_MAX_OUTPUT_CHARS = 64 * 1024
_FORCE_TERMINATION_TIMEOUT_SECONDS = 1.0
_WINDOWS_CREATE_NEW_PROCESS_GROUP = 0x00000200
_PRESENTMON_LOST_EVENTS = re.compile(
    r"\b([\d][\d,]*)\s+ETW events?\s+(?:were\s+)?lost\b",
    re.IGNORECASE,
)


class CaptureError(RuntimeError):
    """Raised when a PresentMon capture cannot be started or stopped safely."""


@dataclass(frozen=True, slots=True)
class CaptureRequest:
    """Immutable configuration for one PresentMon capture."""

    process_identity: ProcessIdentity
    output_path: Path
    v2_metrics: bool = True
    terminate_on_process_exit: bool = True
    session_name: str | None = None
    preset_id: str = "standard"
    preset_label: str = "軽量（PresentMon）"
    diagnostics_mode: str = "off"
    live_stutter_detection: bool = False
    frame_generation: str = "unknown"
    edge_trim_seconds: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.process_identity, ProcessIdentity):
            raise TypeError("process_identityはProcessIdentityである必要があります")
        if not isinstance(self.v2_metrics, bool):
            raise TypeError("v2_metricsはboolである必要があります")
        if not isinstance(self.terminate_on_process_exit, bool):
            raise TypeError("terminate_on_process_exitはboolである必要があります")
        if not isinstance(self.live_stutter_detection, bool):
            raise TypeError("live_stutter_detectionはboolである必要があります")
        if not isinstance(self.frame_generation, str) or self.frame_generation not in {"on", "off", "unknown"}:
            raise ValueError("frame_generationはon/off/unknownである必要があります")
        if (
            isinstance(self.edge_trim_seconds, bool)
            or not isinstance(self.edge_trim_seconds, (int, float))
            or not math.isfinite(self.edge_trim_seconds)
            or self.edge_trim_seconds < 0
            or self.edge_trim_seconds > 600
        ):
            raise ValueError("edge_trim_secondsは0〜600の有限値である必要があります")
        if not isinstance(self.diagnostics_mode, str) or self.diagnostics_mode not in {"off", "stutter_light"}:
            raise ValueError("diagnostics_modeはoffまたはstutter_lightである必要があります")
        if not isinstance(self.preset_id, str) or not self.preset_id.strip() or len(self.preset_id) > 64:
            raise ValueError("preset_idは1..64文字の文字列である必要があります")
        if any(ord(character) < 0x20 or ord(character) == 0x7F for character in self.preset_id):
            raise ValueError("preset_idに制御文字は使用できません")
        if not isinstance(self.preset_label, str) or not self.preset_label.strip() or len(self.preset_label) > 128:
            raise ValueError("preset_labelは1..128文字の文字列である必要があります")
        if any(ord(character) < 0x20 or ord(character) == 0x7F for character in self.preset_label):
            raise ValueError("preset_labelに制御文字は使用できません")
        if self.session_name is not None:
            if not isinstance(self.session_name, str) or not self.session_name.strip():
                raise ValueError("session_nameは空でない文字列またはNoneである必要があります")
            if len(self.session_name) > 128 or any(
                ord(character) < 0x20 or ord(character) == 0x7F
                for character in self.session_name
            ):
                raise ValueError("session_nameは1..128文字の制御文字なし文字列である必要があります")
        try:
            output_path = Path(self.output_path).expanduser().resolve()
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            raise ValueError(f"output_pathを解決できません: {exc}") from exc
        if output_path.exists() and output_path.is_dir():
            raise ValueError("output_pathにはファイルパスを指定してください")
        object.__setattr__(self, "output_path", output_path)
        if self.session_name is None:
            object.__setattr__(
                self,
                "session_name",
                f"PerfLens-{self.process_identity.pid}-{uuid.uuid4().hex}",
            )
        else:
            object.__setattr__(self, "session_name", self.session_name.strip())
        object.__setattr__(self, "preset_id", self.preset_id.strip())
        object.__setattr__(self, "preset_label", self.preset_label.strip())


@dataclass(frozen=True, slots=True)
class CaptureArtifact:
    """Result and bounded process output for one completed capture."""

    output_path: Path
    returncode: int | None
    started_at: datetime
    ended_at: datetime
    forced_termination: bool = False
    stderr: str = ""
    stdout: str = ""
    stutter_candidates: tuple[StutterCandidate, ...] = ()
    live_quality: "LiveCaptureQuality | None" = None
    qpc_frequency: int | None = None
    clock_anchors: tuple[ClockAnchor, ...] = ()


@dataclass(frozen=True, slots=True)
class LiveCaptureQuality:
    """Bounded facts about the live CSV tee and candidate detector."""

    status: str
    rows_seen: int
    valid_timing_rows: int
    invalid_timing_rows: int
    candidates_retained: int
    candidates_dropped: int
    first_sample_qpc: int | None
    timing_column: str | None
    qpc_column: str | None
    process_column: str | None
    error: str | None = None
    presentmon_events_lost: int | None = None
    presentmon_event_loss_status: str = "not_reported"


@dataclass(frozen=True, slots=True)
class CaptureHandle:
    """Opaque handle returned by a successful collector start."""

    request: CaptureRequest
    started_at: datetime
    process: object
    stdout_stream: object | None = None
    stderr_stream: object | None = None
    live_state: object | None = None


class CaptureBackend(Protocol):
    """Backend contract shared by CLI and future direct PresentMon adapters."""

    def start(self, request: CaptureRequest) -> CaptureHandle:
        ...

    def stop(
        self, handle: CaptureHandle, timeout_seconds: float = 10.0
    ) -> CaptureArtifact:
        ...


PopenFactory = Callable[..., object]


class _LiveCsvPump:
    """Tee PresentMon's single stdout stream to raw CSV and a tiny detector."""

    _MAX_RETAINED_CANDIDATES = 8192
    _MAX_CLOCK_ANCHORS = 256

    def __init__(
        self,
        *,
        output_stream: object,
        stdout_stream: object | None,
        process_id: int,
        qpc_frequency: int | None,
        initial_anchor: ClockAnchor | None,
    ) -> None:
        self._output_stream = output_stream
        self._stdout_stream = stdout_stream
        self._process_id = process_id
        self.qpc_frequency = qpc_frequency
        self._detector = StutterDetector()
        self._detector.set_frequency(qpc_frequency)
        self._candidates: list[StutterCandidate] = []
        self._candidate_drops = 0
        self._rows_seen = 0
        self._valid_rows = 0
        self._invalid_rows = 0
        self._first_sample_qpc: int | None = None
        self._timing_column: str | None = None
        self._qpc_column: str | None = None
        self._process_column: str | None = None
        self._timing_index: int | None = None
        self._qpc_index: int | None = None
        self._process_index: int | None = None
        self._error: str | None = None
        self._status = "starting"
        self._anchors: list[ClockAnchor] = [initial_anchor] if initial_anchor is not None else []
        self._last_clock_sample = time.monotonic()
        self._thread = threading.Thread(target=self._run, name="PerfLensPresentMonTee", daemon=True)

    @property
    def candidates(self) -> tuple[StutterCandidate, ...]:
        return tuple(self._candidates)

    @property
    def clock_anchors(self) -> tuple[ClockAnchor, ...]:
        return tuple(self._anchors)

    def start(self) -> None:
        if self._stdout_stream is None:
            raise CaptureError("PresentMon live stdout pipeがありません")
        self._thread.start()

    def finish(self) -> None:
        self._thread.join(timeout=5.0)
        if self._thread.is_alive():
            raise CaptureError("PresentMon live CSV readerが停止しません")
        try:
            anchor, frequency = query_windows_qpc_anchor("presentmon_stop")
            if self.qpc_frequency is None:
                self.qpc_frequency = frequency
            if frequency == self.qpc_frequency:
                self._anchors.append(anchor)
        except ClockSyncError:
            pass

    def quality(self) -> LiveCaptureQuality:
        return LiveCaptureQuality(
            status=self._status,
            rows_seen=self._rows_seen,
            valid_timing_rows=self._valid_rows,
            invalid_timing_rows=self._invalid_rows,
            candidates_retained=len(self._candidates),
            candidates_dropped=self._candidate_drops,
            first_sample_qpc=self._first_sample_qpc,
            timing_column=self._timing_column,
            qpc_column=self._qpc_column,
            process_column=self._process_column,
            error=self._error,
        )

    def _run(self) -> None:
        header: list[str] | None = None
        output_bytes = 0
        last_flush = time.monotonic()
        try:
            while True:
                line = self._stdout_stream.readline()  # type: ignore[attr-defined]
                if line in (b"", "", None):
                    break
                if isinstance(line, str):
                    raw_line = line.encode("utf-8")
                    decoded_line = line
                elif isinstance(line, bytes):
                    raw_line = line
                    decoded_line = line.decode("utf-8-sig", errors="replace")
                else:
                    self._fail("PresentMon stdoutから未対応のデータ型を受け取りました")
                    continue

                try:
                    self._output_stream.write(raw_line)  # type: ignore[attr-defined]
                    output_bytes += len(raw_line)
                except Exception as exc:
                    self._fail(f"raw CSVを書き込めません: {type(exc).__name__}")

                try:
                    fields = next(csv.reader([decoded_line]))
                except (csv.Error, StopIteration):
                    self._rows_seen += 1
                    self._invalid_rows += 1
                    continue
                if header is None:
                    header = fields
                    self._configure_columns(header)
                    continue
                self._rows_seen += 1
                self._observe_row(header, fields)

                now = time.monotonic()
                if output_bytes >= 256 * 1024 or now - last_flush >= 2.0:
                    try:
                        self._output_stream.flush()  # type: ignore[attr-defined]
                    except Exception as exc:
                        self._fail(f"raw CSVをflushできません: {type(exc).__name__}")
                    output_bytes = 0
                    last_flush = now
                if now - self._last_clock_sample >= 30.0:
                    self._add_clock_anchor("presentmon_periodic")
                    self._last_clock_sample = now
        except Exception as exc:
            self._fail(f"PresentMon stdout reader failed: {type(exc).__name__}")
        finally:
            try:
                self._output_stream.flush()  # type: ignore[attr-defined]
                os.fsync(self._output_stream.fileno())  # type: ignore[attr-defined]
            except Exception as exc:
                self._fail(f"raw CSVを確定できません: {type(exc).__name__}")
            try:
                self._output_stream.close()  # type: ignore[attr-defined]
            except Exception:
                pass
            try:
                self._stdout_stream.close()  # type: ignore[attr-defined]
            except Exception:
                pass
            if header is None:
                self._status = "no_csv_header"
                if self._error is None:
                    self._error = "PresentMon stdoutにCSV headerがありません"
            elif self._timing_column is None or self._qpc_column is None:
                self._status = "unsupported_csv_schema"
            elif self._error is None:
                self._status = "available"
            else:
                self._status = "partial"

    def _configure_columns(self, header: list[str]) -> None:
        by_name = {name.strip().casefold(): name for name in header}
        # PresentMon v2.5.1's stdout profile emits FrameTime (rather than the
        # MsBetweenPresents name used by its compatibility CSV mode).
        self._timing_column = by_name.get("msbetweenpresents") or by_name.get("frametime")
        self._qpc_column = by_name.get("cpustartqpc")
        self._process_column = by_name.get("processid")
        indices = {name.strip().casefold(): index for index, name in enumerate(header)}
        self._timing_index = indices.get("msbetweenpresents")
        if self._timing_index is None:
            self._timing_index = indices.get("frametime")
        self._qpc_index = indices.get("cpustartqpc")
        self._process_index = indices.get("processid")
        if self._timing_column is None or self._qpc_column is None:
            self._fail("PresentMon CSVにMsBetweenPresentsまたはCPUStartQPC列がありません")

    def _observe_row(self, header: list[str], fields: list[str]) -> None:
        if self._timing_column is None or self._qpc_column is None:
            return
        assert self._timing_index is not None and self._qpc_index is not None
        try:
            frame_text = fields[self._timing_index].strip()
            qpc_text = fields[self._qpc_index].strip()
            frame_time = float(frame_text)
            qpc_ticks = int(qpc_text)
            row_pid = self._process_id
            if self._process_index is not None:
                pid_text = fields[self._process_index].strip()
                if pid_text:
                    row_pid = int(pid_text)
            if row_pid != self._process_id:
                return
            candidate = self._detector.observe(
                frame_time,
                qpc_ticks=qpc_ticks,
                process_id=row_pid,
            )
            if math.isfinite(frame_time) and 0.1 <= frame_time <= 1000.0:
                self._valid_rows += 1
                if self._first_sample_qpc is None:
                    self._first_sample_qpc = qpc_ticks
            else:
                self._invalid_rows += 1
            if candidate is not None:
                if len(self._candidates) < self._MAX_RETAINED_CANDIDATES:
                    self._candidates.append(candidate)
                else:
                    self._candidate_drops += 1
        except (IndexError, ValueError, OverflowError):
            self._invalid_rows += 1

    def _add_clock_anchor(self, label: str) -> None:
        try:
            anchor, frequency = query_windows_qpc_anchor(label)
        except ClockSyncError:
            return
        if self.qpc_frequency is None:
            self.qpc_frequency = frequency
            self._detector.set_frequency(frequency)
        if frequency == self.qpc_frequency and len(self._anchors) < self._MAX_CLOCK_ANCHORS:
            self._anchors.append(anchor)

    def _fail(self, message: str) -> None:
        if self._error is None:
            self._error = message[:512]


class PresentMonCliCollector:
    """Start and stop a fixed PresentMon executable without invoking a shell."""

    def __init__(
        self,
        executable_path: str | Path,
        *,
        popen_factory: PopenFactory | None = None,
        expected_sha256: str | None = None,
        component_version: str | None = None,
        upstream_tag: str | None = None,
        upstream_commit: str | None = None,
        stop_adapter: PresentMonStopAdapter | None = None,
    ) -> None:
        try:
            resolved_executable = Path(executable_path).expanduser().resolve()
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            raise ValueError(f"PresentMon実行ファイルのパスを解決できません: {exc}") from exc
        if not resolved_executable.is_file():
            raise ValueError(
                f"PresentMon実行ファイルが通常ファイルではありません: {resolved_executable}"
            )
        if popen_factory is not None and not callable(popen_factory):
            raise TypeError("popen_factoryはcallableである必要があります")
        if expected_sha256 is not None and (
            not isinstance(expected_sha256, str)
            or not re.fullmatch(
                r"[0-9a-fA-F]{64}", expected_sha256
            )
        ):
            raise ValueError("expected_sha256は64桁の16進数である必要があります")
        for name, value in (
            ("component_version", component_version),
            ("upstream_tag", upstream_tag),
            ("upstream_commit", upstream_commit),
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name}は空でない文字列またはNoneである必要があります")

        self._executable_path = resolved_executable
        self._popen_factory = popen_factory if popen_factory is not None else subprocess.Popen
        self._expected_sha256 = expected_sha256.casefold() if expected_sha256 else None
        self._component_version = component_version
        self._upstream_tag = upstream_tag
        self._upstream_commit = upstream_commit
        self._active_handle: CaptureHandle | None = None
        self._stop_adapter = stop_adapter
        if self._stop_adapter is None and sys.platform == "win32" and popen_factory is None:
            self._stop_adapter = WindowsPresentMonStopAdapter()

    @property
    def executable_path(self) -> Path:
        """The resolved executable path used for every spawned process."""

        return self._executable_path

    @property
    def expected_sha256(self) -> str | None:
        """Expected executable digest, if the package supplied one."""

        return self._expected_sha256

    @property
    def component_version(self) -> str | None:
        return self._component_version

    @property
    def upstream_tag(self) -> str | None:
        return self._upstream_tag

    @property
    def upstream_commit(self) -> str | None:
        return self._upstream_commit

    def verify_executable(self) -> None:
        """Verify the pinned executable digest when one was configured."""

        if self._expected_sha256 is None:
            return
        digest = hashlib.sha256()
        try:
            with self._executable_path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError as exc:
            raise CaptureError(
                f"PresentMon実行ファイルを検証できません: {self._executable_path}: {exc}"
            ) from exc
        actual = digest.hexdigest()
        if actual != self._expected_sha256:
            raise CaptureError(
                f"PresentMonのSHA-256が一致しません: expected={self._expected_sha256}, actual={actual}"
            )

    def build_command(self, request: CaptureRequest) -> list[str]:
        """Build the exact, shell-free PresentMon argument vector."""

        self._validate_request(request)
        command = [
            str(self._executable_path),
            "--process_id",
            str(request.process_identity.pid),
        ]
        if request.live_stutter_detection:
            command.extend(("--output_stdout", "--qpc_time"))
        else:
            command.extend(("--output_file", str(request.output_path)))
        command.extend(("--session_name", request.session_name))
        command.append("--no_console_stats")
        if request.v2_metrics:
            command.append("--v2_metrics")
        if request.terminate_on_process_exit:
            command.append("--terminate_on_proc_exit")
        return command

    def start(self, request: CaptureRequest) -> CaptureHandle:
        """Create the output directory and start exactly one CLI process."""

        if self._active_handle is not None:
            raise CaptureError("このcollectorでは既にcaptureが実行中です")
        self.verify_executable()
        command = self.build_command(request)
        output_path = request.output_path
        if output_path == self._executable_path:
            raise CaptureError("出力ファイルにPresentMon実行ファイルを指定できません")
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise CaptureError(f"出力ディレクトリを作成できません: {output_path.parent}") from exc

        started_at = _utcnow()
        stdout_stream = None
        stderr_stream = None
        raw_stream = None
        qpc_anchor: ClockAnchor | None = None
        qpc_frequency: int | None = None
        live_state: _LiveCsvPump | None = None
        process: object | None = None
        try:
            if request.live_stutter_detection:
                if output_path.exists():
                    raise CaptureError(f"raw captureの出力先が既に存在します: {output_path}")
                raw_stream = output_path.open("xb", buffering=64 * 1024)
                try:
                    qpc_anchor, qpc_frequency = query_windows_qpc_anchor("presentmon_start")
                except ClockSyncError:
                    # Live timing remains useful without ETW synchronization.
                    # The missing QPC mapping is explicit and correlation will
                    # remain unavailable instead of using receiver wall time.
                    qpc_anchor = None
                stdout_stream = subprocess.PIPE
            stderr_stream = tempfile.TemporaryFile(mode="w+b")
            process = self._popen_factory(
                command,
                shell=False,
                executable=str(self._executable_path),
                stdout=stdout_stream,
                stderr=stderr_stream,
                creationflags=self._creationflags(),
            )
            if request.live_stutter_detection:
                live_state = _LiveCsvPump(
                    output_stream=raw_stream,
                    stdout_stream=getattr(process, "stdout", None),
                    process_id=request.process_identity.pid,
                    qpc_frequency=qpc_frequency,
                    initial_anchor=qpc_anchor,
                )
                live_state.start()
        except Exception as exc:
            if process is not None:
                _terminate_process_best_effort(process)
            owns_raw_output = raw_stream is not None
            _close_stream(raw_stream)
            _close_stream(stdout_stream)
            _close_stream(stderr_stream)
            if owns_raw_output:
                try:
                    output_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise CaptureError(f"PresentMonを起動できません: {exc}") from exc

        handle = CaptureHandle(
            request=request,
            started_at=started_at,
            process=process,
            stdout_stream=stdout_stream,
            stderr_stream=stderr_stream,
            live_state=live_state,
        )
        self._active_handle = handle
        return handle

    def stop(
        self, handle: CaptureHandle, timeout_seconds: float = 10.0
    ) -> CaptureArtifact:
        """Interrupt one active CLI process and return its bounded result."""

        timeout = _validate_timeout(timeout_seconds)
        if not isinstance(handle, CaptureHandle):
            raise CaptureError("CaptureHandleが必要です")
        active_handle = self._active_handle
        if active_handle is None:
            raise CaptureError("停止対象のcaptureがありません")
        if handle is not active_handle:
            raise CaptureError("このcollectorで開始したCaptureHandleではありません")

        process = handle.process
        try:
            # PresentMon may have exited because the selected game closed.
            # In that case collect its completed pipes instead of turning a
            # usable capture into an error or touching the game process.
            if _poll_process(process) is None:
                try:
                    if not self._request_window_stop(process):
                        process.send_signal(self._stop_signal())
                except Exception as exc:
                    # The child may have exited between poll() and send_signal().
                    # Only fail if it is still running; otherwise collect its
                    # completed output below.
                    if _poll_process(process) is None:
                        _terminate_process_best_effort(process)
                        raise CaptureError(f"PresentMonへ停止シグナルを送れません: {exc}") from exc

            live_state = handle.live_state
            if isinstance(live_state, _LiveCsvPump):
                try:
                    process.wait(timeout=timeout)
                    forced_termination = False
                except subprocess.TimeoutExpired:
                    forced_termination = True
                    try:
                        process.terminate()
                        process.wait(timeout=_FORCE_TERMINATION_TIMEOUT_SECONDS)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    except Exception as exc:
                        raise CaptureError(f"PresentMonを停止できません: {exc}") from exc
                except Exception as exc:
                    _terminate_process_best_effort(process)
                    raise CaptureError(f"PresentMonの終了を待機できません: {exc}") from exc
                live_state.finish()
                stdout = b""
                stderr = _read_stream(handle.stderr_stream)
            else:
                try:
                    stdout, stderr = process.communicate(timeout=timeout)
                    forced_termination = False
                except subprocess.TimeoutExpired as timeout_error:
                    forced_termination = True
                    stdout, stderr = self._force_terminate(process, timeout_error)
                except Exception as exc:
                    _terminate_process_best_effort(process)
                    raise CaptureError(f"PresentMonの終了を待機できません: {exc}") from exc

            ended_at = _utcnow()
            captured_stdout = _captured_output(stdout, handle.stdout_stream)
            captured_stderr = _captured_output(stderr, handle.stderr_stream)
            stderr_text = _bounded_text(captured_stderr)
            live_quality = live_state.quality() if isinstance(live_state, _LiveCsvPump) else None
            if live_quality is not None:
                lost_events = _presentmon_lost_events(stderr_text)
                live_quality = replace(
                    live_quality,
                    presentmon_events_lost=lost_events,
                    presentmon_event_loss_status=(
                        "reported_by_presentmon_stderr" if lost_events is not None else "not_reported"
                    ),
                )
            return CaptureArtifact(
                output_path=handle.request.output_path,
                returncode=_returncode(process),
                started_at=handle.started_at,
                ended_at=ended_at,
                forced_termination=forced_termination,
                stderr=stderr_text,
                stdout=_bounded_text(captured_stdout),
                stutter_candidates=live_state.candidates if isinstance(live_state, _LiveCsvPump) else (),
                live_quality=live_quality,
                qpc_frequency=live_state.qpc_frequency if isinstance(live_state, _LiveCsvPump) else None,
                clock_anchors=live_state.clock_anchors if isinstance(live_state, _LiveCsvPump) else (),
            )
        finally:
            _close_stream(handle.stdout_stream)
            _close_stream(handle.stderr_stream)
            self._active_handle = None

    @staticmethod
    def _validate_request(request: CaptureRequest) -> None:
        if not isinstance(request, CaptureRequest):
            raise TypeError("requestはCaptureRequestである必要があります")
        try:
            request.process_identity.__post_init__()
        except (AttributeError, ValueError) as exc:
            raise ValueError(f"process_identityが不正です: {exc}") from exc
        if not request.output_path.is_absolute():
            raise ValueError("output_pathは絶対パスである必要があります")
        if request.output_path.exists() and request.output_path.is_dir():
            raise ValueError("output_pathにはファイルパスを指定してください")

    def _request_window_stop(self, process: object) -> bool:
        if self._stop_adapter is None:
            return False
        try:
            return self._stop_adapter.request_stop(process)
        except Exception:
            # An optional adapter failure must not bypass the existing child
            # signal, wait and termination lifecycle.
            return False

    @staticmethod
    def _creationflags() -> int:
        if os.name != "nt":
            return 0
        return getattr(
            subprocess,
            "CREATE_NEW_PROCESS_GROUP",
            _WINDOWS_CREATE_NEW_PROCESS_GROUP,
        )

    @staticmethod
    def _stop_signal() -> int:
        if os.name == "nt":
            return getattr(signal, "CTRL_BREAK_EVENT", signal.SIGINT)
        return signal.SIGINT

    @staticmethod
    def _force_terminate(
        process: object, timeout_error: subprocess.TimeoutExpired
    ) -> tuple[object, object]:
        partial_stdout = getattr(timeout_error, "stdout", None)
        partial_stderr = getattr(timeout_error, "stderr", None)
        try:
            process.terminate()
        except Exception:
            # A process may have exited between communicate and terminate.
            pass
        try:
            stdout, stderr = process.communicate(
                timeout=_FORCE_TERMINATION_TIMEOUT_SECONDS
            )
            return _prefer_output(stdout, partial_stdout), _prefer_output(stderr, partial_stderr)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except Exception as exc:
                raise CaptureError(f"PresentMonを強制終了できません: {exc}") from exc
            try:
                stdout, stderr = process.communicate()
            except Exception as exc:
                raise CaptureError(f"PresentMonの強制終了を回収できません: {exc}") from exc
            return _prefer_output(stdout, partial_stdout), _prefer_output(stderr, partial_stderr)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _validate_timeout(timeout_seconds: float) -> float:
    if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)):
        raise ValueError("timeout_secondsは有限の正数である必要があります")
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("timeout_secondsは有限の正数である必要があります")
    return float(timeout_seconds)


def _poll_process(process: object) -> int | None:
    try:
        return process.poll()
    except Exception as exc:
        raise CaptureError(f"PresentMonプロセスの状態を取得できません: {exc}") from exc


def _returncode(process: object) -> int | None:
    value = getattr(process, "returncode", None)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    polled = _poll_process(process)
    return polled if isinstance(polled, int) and not isinstance(polled, bool) else None


def _prefer_output(current: object, partial: object) -> object:
    if current is None or current == "" or current == b"":
        return partial if partial is not None else current
    return current


def _captured_output(returned: object, stream: object | None) -> object:
    """Prefer the non-blocking temporary-file log, falling back to fake Popen output."""

    stream_output = _read_stream(stream)
    if stream_output not in (None, "", b""):
        return stream_output
    return returned


def _read_stream(stream: object | None) -> object:
    if stream is None:
        return None
    try:
        stream.seek(0)  # type: ignore[attr-defined]
        return stream.read(_MAX_OUTPUT_CHARS + 1)  # type: ignore[attr-defined]
    except (OSError, AttributeError, TypeError, ValueError):
        return None


def _close_stream(stream: object | None) -> None:
    if stream is None:
        return
    try:
        stream.close()  # type: ignore[attr-defined]
    except (OSError, AttributeError, TypeError, ValueError):
        pass


def _terminate_process_best_effort(process: object) -> None:
    """Stop only the collector child after an unexpected stop failure."""

    try:
        if _poll_process(process) is not None:
            return
        process.terminate()
    except Exception:
        return
    try:
        process.communicate(timeout=_FORCE_TERMINATION_TIMEOUT_SECONDS)
        return
    except Exception:
        pass
    try:
        process.kill()
    except Exception:
        return
    try:
        process.communicate()
    except Exception:
        pass


def _bounded_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        if value.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = value.decode("utf-16", errors="replace")
        else:
            sample = value[:4096]
            odd_nuls = sample[1::2].count(0)
            even_nuls = sample[0::2].count(0)
            if odd_nuls > max(2, len(sample) // 8) and odd_nuls > even_nuls * 2:
                # PresentMon's redirected Windows diagnostics may be UTF-16LE
                # even though stdout CSV is UTF-8/ASCII.
                text = value.decode("utf-16-le", errors="replace")
            else:
                text = value.decode("utf-8-sig", errors="replace")
    elif isinstance(value, str):
        text = value
    else:
        text = str(value)
    return text[:_MAX_OUTPUT_CHARS]


def _presentmon_lost_events(stderr: str) -> int | None:
    match = _PRESENTMON_LOST_EVENTS.search(stderr)
    if match is None:
        return None
    value = match.group(1)
    if "," in value and re.fullmatch(r"\d{1,3}(?:,\d{3})+", value) is None:
        return None
    try:
        return int(value.replace(",", ""))
    except ValueError:
        return None


__all__ = [
    "CaptureArtifact",
    "CaptureBackend",
    "CaptureError",
    "CaptureHandle",
    "CaptureRequest",
    "PresentMonCliCollector",
    "ProcessIdentity",
]
