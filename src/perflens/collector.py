"""Cross-platform lifecycle wrapper for an embedded PresentMon CLI."""

from __future__ import annotations

import hashlib
import math
import os
import re
import signal
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol

from .processes import ProcessIdentity


_MAX_OUTPUT_CHARS = 64 * 1024
_FORCE_TERMINATION_TIMEOUT_SECONDS = 1.0
_WINDOWS_CREATE_NEW_PROCESS_GROUP = 0x00000200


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
    preset_label: str = "標準（v2メトリクス）"

    def __post_init__(self) -> None:
        if not isinstance(self.process_identity, ProcessIdentity):
            raise TypeError("process_identityはProcessIdentityである必要があります")
        if not isinstance(self.v2_metrics, bool):
            raise TypeError("v2_metricsはboolである必要があります")
        if not isinstance(self.terminate_on_process_exit, bool):
            raise TypeError("terminate_on_process_exitはboolである必要があります")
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


@dataclass(frozen=True, slots=True)
class CaptureHandle:
    """Opaque handle returned by a successful collector start."""

    request: CaptureRequest
    started_at: datetime
    process: object
    stdout_stream: object | None = None
    stderr_stream: object | None = None


class CaptureBackend(Protocol):
    """Backend contract shared by CLI and future direct PresentMon adapters."""

    def start(self, request: CaptureRequest) -> CaptureHandle:
        ...

    def stop(
        self, handle: CaptureHandle, timeout_seconds: float = 10.0
    ) -> CaptureArtifact:
        ...


PopenFactory = Callable[..., object]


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
            "--output_file",
            str(request.output_path),
            "--session_name",
            request.session_name,
        ]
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
        try:
            stdout_stream = tempfile.TemporaryFile(mode="w+b")
            stderr_stream = tempfile.TemporaryFile(mode="w+b")
            process = self._popen_factory(
                command,
                shell=False,
                executable=str(self._executable_path),
                stdout=stdout_stream,
                stderr=stderr_stream,
                creationflags=self._creationflags(),
            )
        except Exception as exc:
            _close_stream(stdout_stream)
            _close_stream(stderr_stream)
            raise CaptureError(f"PresentMonを起動できません: {exc}") from exc

        handle = CaptureHandle(
            request=request,
            started_at=started_at,
            process=process,
            stdout_stream=stdout_stream,
            stderr_stream=stderr_stream,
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
                    process.send_signal(self._stop_signal())
                except Exception as exc:
                    # The child may have exited between poll() and send_signal().
                    # Only fail if it is still running; otherwise collect its
                    # completed output below.
                    if _poll_process(process) is None:
                        _terminate_process_best_effort(process)
                        raise CaptureError(f"PresentMonへ停止シグナルを送れません: {exc}") from exc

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
            return CaptureArtifact(
                output_path=handle.request.output_path,
                returncode=_returncode(process),
                started_at=handle.started_at,
                ended_at=ended_at,
                forced_termination=forced_termination,
                stderr=_bounded_text(captured_stderr),
                stdout=_bounded_text(captured_stdout),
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
        text = value.decode("utf-8", errors="replace")
    elif isinstance(value, str):
        text = value
    else:
        text = str(value)
    return text[:_MAX_OUTPUT_CHARS]


__all__ = [
    "CaptureArtifact",
    "CaptureBackend",
    "CaptureError",
    "CaptureHandle",
    "CaptureRequest",
    "PresentMonCliCollector",
    "ProcessIdentity",
]
