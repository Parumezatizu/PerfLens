import hashlib
import os
import signal
import subprocess
from pathlib import Path

import pytest

import perflens.collector as collector_module
from perflens.collector import (
    CaptureArtifact,
    CaptureError,
    CaptureHandle,
    CaptureRequest,
    PresentMonCliCollector,
)
from perflens.processes import ProcessIdentity


class FakeProcess:
    def __init__(
        self,
        *,
        stdout: str = "",
        stderr: str = "",
        returncode: int = 0,
        timeout_once: bool = False,
        timeout_twice: bool = False,
    ) -> None:
        self.stdout_value = stdout
        self.stderr_value = stderr
        self.returncode = None
        self.final_returncode = returncode
        self.timeout_once = timeout_once
        self.timeout_twice = timeout_twice
        self.send_signals: list[int] = []
        self.communicate_timeouts: list[float | None] = []
        self.terminate_called = False
        self.kill_called = False

    def poll(self) -> int | None:
        return self.returncode

    def send_signal(self, value: int) -> None:
        self.send_signals.append(value)

    def communicate(self, timeout: float | None = None) -> tuple[str, str]:
        self.communicate_timeouts.append(timeout)
        if self.timeout_once:
            self.timeout_once = False
            raise subprocess.TimeoutExpired(
                "PresentMon", timeout, output="partial", stderr="partial"
            )
        if self.timeout_twice and self.terminate_called and not self.kill_called:
            self.timeout_twice = False
            raise subprocess.TimeoutExpired("PresentMon", timeout, output="after-term")
        self.returncode = self.final_returncode
        return self.stdout_value, self.stderr_value

    def terminate(self) -> None:
        self.terminate_called = True

    def kill(self) -> None:
        self.kill_called = True


@pytest.fixture
def executable(tmp_path: Path) -> Path:
    path = tmp_path / "PresentMon.exe"
    path.write_text("fake executable", encoding="utf-8")
    return path


def make_request(tmp_path: Path, **kwargs: object) -> CaptureRequest:
    return CaptureRequest(
        process_identity=ProcessIdentity(4321, "game.exe"),
        output_path=tmp_path / "nested" / "capture.csv",
        **kwargs,
    )


def test_build_command_preserves_required_order_and_absolute_output(
    executable: Path, tmp_path: Path
) -> None:
    collector = PresentMonCliCollector(executable)
    request = make_request(tmp_path)

    assert collector.build_command(request) == [
        str(executable.resolve()),
        "--process_id",
        "4321",
        "--output_file",
        str((tmp_path / "nested" / "capture.csv").resolve()),
        "--session_name",
        request.session_name,
        "--no_console_stats",
        "--v2_metrics",
        "--terminate_on_proc_exit",
    ]


def test_build_command_omits_disabled_flags(executable: Path, tmp_path: Path) -> None:
    collector = PresentMonCliCollector(executable)
    request = make_request(tmp_path, v2_metrics=False, terminate_on_process_exit=False)

    command = collector.build_command(request)
    assert command[command.index("--output_file") + 1] == str(
        (tmp_path / "nested" / "capture.csv").resolve()
    )
    assert "--v2_metrics" not in command
    assert "--terminate_on_proc_exit" not in command


def test_start_uses_shell_false_and_creates_output_parent(
    executable: Path, tmp_path: Path
) -> None:
    calls: list[tuple[list[str], dict[str, object]]] = []
    process = FakeProcess()

    def factory(command: list[str], **kwargs: object) -> FakeProcess:
        calls.append((command, kwargs))
        return process

    collector = PresentMonCliCollector(executable, popen_factory=factory)
    request = make_request(tmp_path)
    handle = collector.start(request)

    assert handle.process is process
    assert request.output_path.parent.is_dir()
    assert calls[0][1]["shell"] is False
    assert calls[0][1]["stdout"] is not subprocess.PIPE
    assert calls[0][1]["stderr"] is not subprocess.PIPE
    expected_creationflags = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        if os.name == "nt"
        else 0
    )
    assert calls[0][1]["creationflags"] == expected_creationflags
    assert calls[0][1]["executable"] == str(executable.resolve())


def test_start_uses_windows_process_group_flag_when_platform_is_windows(
    executable: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = FakeProcess()
    captured: dict[str, object] = {}
    collector = PresentMonCliCollector(
        executable,
        popen_factory=lambda command, **kwargs: captured.update(kwargs) or process,
    )
    request = make_request(tmp_path)
    monkeypatch.setattr(collector_module.os, "name", "nt")

    collector.start(request)

    assert captured["creationflags"] == getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
    )


def test_normal_stop_sends_sigint_and_returns_artifact(
    executable: Path, tmp_path: Path
) -> None:
    process = FakeProcess(stdout="normal stdout", stderr="normal stderr")
    collector = PresentMonCliCollector(
        executable, popen_factory=lambda *args, **kwargs: process
    )
    handle = collector.start(make_request(tmp_path))

    artifact = collector.stop(handle)

    assert isinstance(artifact, CaptureArtifact)
    expected_signal = (
        getattr(signal, "CTRL_BREAK_EVENT", signal.SIGINT)
        if os.name == "nt"
        else signal.SIGINT
    )
    assert process.send_signals == [expected_signal]
    assert process.terminate_called is False
    assert artifact.returncode == 0
    assert artifact.forced_termination is False
    assert artifact.stdout == "normal stdout"
    assert artifact.stderr == "normal stderr"
    assert artifact.ended_at >= artifact.started_at


def test_stop_timeout_terminates_only_child_and_limits_output(
    executable: Path, tmp_path: Path
) -> None:
    process = FakeProcess(
        stdout="x" * (collector_module._MAX_OUTPUT_CHARS + 100),
        stderr="y" * (collector_module._MAX_OUTPUT_CHARS + 100),
        timeout_once=True,
    )
    collector = PresentMonCliCollector(
        executable, popen_factory=lambda *args, **kwargs: process
    )
    handle = collector.start(make_request(tmp_path))

    artifact = collector.stop(handle, timeout_seconds=0.1)

    assert artifact.forced_termination is True
    assert process.terminate_called is True
    assert process.kill_called is False
    assert len(artifact.stdout) <= collector_module._MAX_OUTPUT_CHARS
    assert len(artifact.stderr) <= collector_module._MAX_OUTPUT_CHARS


def test_stop_timeout_kills_if_terminate_does_not_finish(
    executable: Path, tmp_path: Path
) -> None:
    process = FakeProcess(timeout_once=True, timeout_twice=True)
    collector = PresentMonCliCollector(
        executable, popen_factory=lambda *args, **kwargs: process
    )
    handle = collector.start(make_request(tmp_path))

    artifact = collector.stop(handle)

    assert artifact.forced_termination is True
    assert process.terminate_called is True
    assert process.kill_called is True


def test_popen_failure_is_capture_error(executable: Path, tmp_path: Path) -> None:
    def factory(*args: object, **kwargs: object) -> object:
        raise OSError("cannot execute")

    collector = PresentMonCliCollector(executable, popen_factory=factory)

    with pytest.raises(CaptureError, match="起動できません"):
        collector.start(make_request(tmp_path))


def test_double_start_is_rejected(executable: Path, tmp_path: Path) -> None:
    process = FakeProcess()
    calls = 0

    def factory(*args: object, **kwargs: object) -> FakeProcess:
        nonlocal calls
        calls += 1
        return process

    collector = PresentMonCliCollector(executable, popen_factory=factory)
    collector.start(make_request(tmp_path))

    with pytest.raises(CaptureError, match="既にcapture"):
        collector.start(make_request(tmp_path / "second"))
    assert calls == 1


def test_stop_rejects_not_started_wrong_handle_and_second_stop(
    executable: Path, tmp_path: Path
) -> None:
    process = FakeProcess()
    collector = PresentMonCliCollector(
        executable, popen_factory=lambda *args, **kwargs: process
    )
    request = make_request(tmp_path)

    with pytest.raises(CaptureError, match="停止対象"):
        collector.stop(CaptureHandle(request, collector_module._utcnow(), process))

    handle = collector.start(request)
    other = CaptureHandle(request, handle.started_at, process)
    with pytest.raises(CaptureError, match="このcollector"):
        collector.stop(other)
    collector.stop(handle)
    with pytest.raises(CaptureError, match="停止対象"):
        collector.stop(handle)


def test_stop_collects_already_exited_process_without_signaling_game(
    executable: Path, tmp_path: Path
) -> None:
    process = FakeProcess()
    process.returncode = 7
    collector = PresentMonCliCollector(
        executable, popen_factory=lambda *args, **kwargs: process
    )
    handle = collector.start(make_request(tmp_path))

    artifact = collector.stop(handle)

    assert artifact.returncode == 0
    assert process.send_signals == []


@pytest.mark.parametrize("pid", [0, -1, True, 1.5])
def test_process_identity_requires_positive_integer(pid: object) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        ProcessIdentity(pid, "game.exe")  # type: ignore[arg-type]


def test_invalid_executable_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="通常ファイル"):
        PresentMonCliCollector(tmp_path / "missing.exe")
    with pytest.raises(ValueError, match="通常ファイル"):
        PresentMonCliCollector(tmp_path)


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), True])
def test_invalid_timeout_is_rejected(
    executable: Path, tmp_path: Path, timeout: object
) -> None:
    process = FakeProcess()
    collector = PresentMonCliCollector(
        executable, popen_factory=lambda *args, **kwargs: process
    )
    handle = collector.start(make_request(tmp_path))

    with pytest.raises(ValueError, match="timeout_seconds"):
        collector.stop(handle, timeout)  # type: ignore[arg-type]

    # Invalid timeout does not consume the active handle.
    collector.stop(handle)


def test_capture_request_normalizes_output_path(tmp_path: Path) -> None:
    request = CaptureRequest(
        ProcessIdentity(1, "game.exe"), tmp_path / "a" / ".." / "capture.csv"
    )

    assert request.output_path == (tmp_path / "capture.csv").resolve()
    assert request.session_name is not None
    assert request.session_name.startswith("PerfLens-1-")


def test_capture_request_rejects_invalid_session_name(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="session_name"):
        CaptureRequest(
            ProcessIdentity(1, "game.exe"),
            tmp_path / "capture.csv",
            session_name="bad\nname",
        )


def test_expected_executable_sha256_is_verified_before_start(
    executable: Path, tmp_path: Path
) -> None:
    digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    process = FakeProcess()
    collector = PresentMonCliCollector(
        executable,
        expected_sha256=digest,
        popen_factory=lambda *args, **kwargs: process,
    )

    handle = collector.start(make_request(tmp_path))
    collector.stop(handle)


def test_expected_executable_sha256_rejects_tampering(
    executable: Path, tmp_path: Path
) -> None:
    collector = PresentMonCliCollector(
        executable,
        expected_sha256="0" * 64,
        popen_factory=lambda *args, **kwargs: FakeProcess(),
    )

    with pytest.raises(CaptureError, match="SHA-256"):
        collector.start(make_request(tmp_path))
