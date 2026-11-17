from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
import time

import pytest

from perflens.clock_sync import ClockAnchor
from perflens.wpr_collector import WprCaptureHandle, WprMemoryCollector, _parse_trace_stat
from perflens.wpr_ownership import (
    ProcessCreationIdentity,
    ProcessProbe,
    WprOwnershipRecord,
    _process_probe_from_filetimes,
    read_record,
    recovery_claim,
    replace_record,
    write_record_exclusive,
)


def _wpr_paths(tmp_path: Path) -> tuple[Path, Path]:
    executable = tmp_path / "wpr.exe"
    executable.write_bytes(b"test executable")
    profile = tmp_path / "StutterLight.wprp"
    profile.write_text("<profile />", encoding="utf-8")
    return executable, profile


def _anchor(label: str) -> tuple[ClockAnchor, int]:
    return ClockAnchor(10_000_000 + len(label), 1_800_000_000_000_000_000 + len(label), 100, label), 10_000_000


@pytest.fixture(autouse=True)
def _isolated_default_recovery_root(monkeypatch, tmp_path: Path) -> None:
    """Keep default-recovery-root tests off the real %LOCALAPPDATA% sessions dir.

    _default_recovery_root() only returns a path on Windows (os.name == "nt"),
    so this fixture only patches there; on other platforms the default root
    is already None and tests run exactly as before. On Windows, without this,
    tests that do not pass an explicit recovery_root would write ownership
    markers into the user's real sessions directory and pollute/fail on
    repeat runs.
    """

    if os.name != "nt":
        return
    root = tmp_path / "default-recovery"
    root.mkdir()
    monkeypatch.setattr("perflens.wpr_collector._default_recovery_root", lambda: root)


def _write_stale_record(
    root: Path, *, created_utc_ns: int | None = None, state: str = "recording",
    recovery_etl_size_bytes: int | None = None, recovery_etl_sha256: str | None = None,
) -> Path:
    session_id = "stale-session"
    session_directory = root / session_id
    session_directory.mkdir(parents=True, exist_ok=True)
    path = session_directory / "wpr_recovery.json"
    record = WprOwnershipRecord(
        session_id=session_id,
        instance_name="PerfLens-" + "a" * 32,
        owner_pid=4242,
        owner_creation_filetime=638_950_000_000_000_000,
        created_utc_ns=created_utc_ns or time.time_ns() - 180_000_000_000,
        machine_id="test-machine-guid",
        user_id="test-domain\\test-user",
        profile_sha256="b" * 64,
        state=state,
        recovery_etl_size_bytes=recovery_etl_size_bytes,
        recovery_etl_sha256=recovery_etl_sha256,
    )
    write_record_exclusive(path, record)
    return path


def _recovery_runner(executable: Path, xperf: Path, *, exact_logger: bool = True, stop_ok: bool = True):
    calls: list[list[str]] = []
    exact = "WPR_initiated_PerfLens-" + "a" * 32 + "_WPR System Collector"

    def runner(command, **kwargs):
        calls.append(command)
        if command[0] == str(xperf):
            logger = exact if exact_logger else "WPR_initiated_Foreign-123_WPR System Collector"
            output = f"Logger Name: {logger}\nBuffer Size: 256\nNumber of Buffers: 128\n"
            return subprocess.CompletedProcess(command, 0, output, "")
        if "-status" in command:
            return subprocess.CompletedProcess(command, 0, "WPR recording is in progress", "")
        if "-stop" in command:
            if stop_ok:
                Path(command[command.index("-stop") + 1]).write_bytes(b"recovered ETL")
                return subprocess.CompletedProcess(command, 0, "WPR stopped", "")
            return subprocess.CompletedProcess(command, 1, "", "stop failed")
        return subprocess.CompletedProcess(command, 0, "", "")

    return runner, calls


def _patch_recovery_host(monkeypatch, owner_probe):
    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.current_machine_id", lambda: "test-machine-guid")
    monkeypatch.setattr("perflens.wpr_collector.current_user_id", lambda: "test-domain\\test-user")
    monkeypatch.setattr("perflens.wpr_collector.probe_process_identity", owner_probe)


def _patch_start_state(monkeypatch, *states: str) -> None:
    values = list(states)

    def query(_self, _executable, _instance_name):
        return values.pop(0) if values else (states[-1] if states else "inactive")

    monkeypatch.setattr(WprMemoryCollector, "_query_instance_state", query)


def _patch_no_xperf_probe(monkeypatch) -> None:
    """Disable the live buffer probe for start/stop call-accounting tests.

    _resolve_xperf_executable() finds the real xperf.exe on Windows machines
    with Windows Kits installed, which would add runner calls these tests do
    not count. Buffer probing has dedicated tests; these tests count only
    start/stop/status calls.
    """

    monkeypatch.setattr(WprMemoryCollector, "_resolve_xperf_executable", staticmethod(lambda: None))


def test_wpr_degrades_on_non_windows_without_running_a_command(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    calls = []
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=lambda *a, **k: calls.append(a))

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "linux")
    handle = collector.start("session")
    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert handle.status == "platform_unavailable"
    assert quality.status == "platform_unavailable"
    assert not calls


def test_wpr_start_stop_uses_unique_owned_instance_and_bounded_profile(tmp_path: Path, monkeypatch) -> None:
    _patch_no_xperf_probe(monkeypatch)
    executable, profile = _wpr_paths(tmp_path)
    calls: list[list[str]] = []

    def runner(command, **kwargs):
        calls.append(command)
        if "-stop" in command:
            Path(command[command.index("-stop") + 1]).write_bytes(b"etl-data")
        stdout = "Windows Performance Recorder Version 10.0.26100 (CoreSystem)" if "-status" in command else ""
        return subprocess.CompletedProcess(command, 0, stdout, "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    _patch_start_state(monkeypatch, "inactive", "active")
    collector = WprMemoryCollector(
        executable_path=executable,
        profile_path=profile,
        runner=runner,
        register_exit_cleanup=False,
    )
    handle = collector.start("session")
    destination = tmp_path / "wpr.etl"
    quality = collector.stop(handle, destination)

    assert handle.started
    assert handle.instance_name.startswith("PerfLens-")
    assert calls[0][1:4] == ["-status", "-instancename", handle.instance_name]
    assert calls[1][1:4] == ["-start", f"{profile.resolve()}!StutterLight.light", "-instancename"]
    assert calls[2][1:3] == ["-stop", str(destination.resolve())]
    assert calls[2][-1] == handle.instance_name
    assert quality.status == "stopped"
    assert quality.etl_size_bytes == len(b"etl-data")
    assert quality.etl_sha256 is not None
    assert quality.reserved_buffer_bytes == 32 * 1024 * 1024
    assert quality.measured_buffer_memory_bytes is None
    assert quality.buffer_memory_status == "xperf_unavailable"
    assert quality.wpr_version == "10.0.26100 (CoreSystem)"
    assert quality.capture_duration_ms is not None
    assert quality.events_lost_status == "unavailable_xperf_not_found"


def test_xperf_trace_statistics_parse_total_loss_counts() -> None:
    stats = "Total # Lost Buffers : 0\nTotal # Lost Events : 0\n"

    assert _parse_trace_stat(stats, "Events") == 0
    assert _parse_trace_stat(stats, "Buffers") == 0


def test_wpr_quality_preserves_qpc_frequency_and_both_capture_boundary_anchors(tmp_path: Path) -> None:
    profile = tmp_path / "StutterLight.wprp"
    requested = ClockAnchor(10, 1_800_000_000_000_000_000, 100, "wpr_start_requested")
    started = ClockAnchor(20, 1_800_000_000_000_000_100, 100, "wpr_started")
    stop_requested = ClockAnchor(120, 1_800_000_000_000_001_100, 100, "wpr_stop_requested")
    stop_completed = ClockAnchor(130, 1_800_000_000_000_001_200, 100, "wpr_stop_completed")
    handle = WprCaptureHandle(
        "PerfLens-test", profile, "a" * 64, True, "started", None,
        requested.reference_ns, 1.0, 10_000_000, (requested, started),
    )

    quality = WprMemoryCollector._quality(
        handle, status="stopped", stopped=True,
        clock_anchors=(stop_requested, stop_completed),
    )

    assert quality.qpc_frequency == 10_000_000
    assert quality.clock_anchors == (requested, started, stop_requested, stop_completed)


def test_wpr_quality_uses_optional_xperf_trace_stats(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    xperf = tmp_path / "xperf.exe"
    xperf.write_bytes(b"test xperf")

    def runner(command, **kwargs):
        if "-stop" in command:
            Path(command[command.index("-stop") + 1]).write_bytes(b"etl-data")
            return subprocess.CompletedProcess(command, 0, "trace saved", "")
        if "-status" in command:
            return subprocess.CompletedProcess(command, 0, "Windows Performance Recorder Version 10.0.26100", "")
        if command[0] == str(xperf):
            stats = "Total # Lost Buffers : 0\nTotal # Lost Events : 0\n"
            return subprocess.CompletedProcess(command, 0, stats, "")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    _patch_start_state(monkeypatch, "inactive", "active")
    monkeypatch.setattr(WprMemoryCollector, "_resolve_xperf_executable", staticmethod(lambda: xperf))
    collector = WprMemoryCollector(
        executable_path=executable,
        profile_path=profile,
        runner=runner,
        register_exit_cleanup=False,
    )
    handle = collector.start("session")

    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert quality.events_lost == 0
    assert quality.lost_buffers == 0
    assert quality.events_lost_status == "measured_by_xperf_tracestats"
    assert quality.lost_buffers_status == "measured_by_xperf_tracestats"


def test_wpr_start_measures_only_the_owned_live_logger_buffer(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    xperf = tmp_path / "xperf.exe"
    xperf.write_bytes(b"test xperf")
    instance = "PerfLens-00000000000000000000000000000000"
    commands: list[list[str]] = []

    def runner(command, **kwargs):
        commands.append(command)
        if "-loggers" in command:
            output = (
                "Logger Name: foreign-session\nBuffer Size: 64\nNumber of Buffers: 16\n\n"
                f"Logger Name: WPR_initiated_{instance}_WPR System Collector\n"
                "Buffer Size: 256\nNumber of Buffers: 128\n"
            )
            return subprocess.CompletedProcess(command, 0, output, "")
        if "-status" in command:
            return subprocess.CompletedProcess(command, 0, "Windows Performance Recorder Version 10.0.26100", "")
        if "-stop" in command:
            Path(command[command.index("-stop") + 1]).write_bytes(b"etl-data")
        if command[0] == str(xperf):
            return subprocess.CompletedProcess(command, 0, "Total # Lost Buffers : 0\nTotal # Lost Events : 0", "")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    _patch_start_state(monkeypatch, "inactive", "active")
    monkeypatch.setattr(WprMemoryCollector, "_resolve_xperf_executable", staticmethod(lambda: xperf))
    monkeypatch.setattr(
        "perflens.wpr_collector.uuid.uuid4",
        lambda: type("Id", (), {"hex": instance.removeprefix("PerfLens-")})(),
    )
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=runner, register_exit_cleanup=False)

    handle = collector.start("session")
    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert handle.measured_buffer_memory_bytes == 32 * 1024 * 1024
    assert handle.buffer_memory_status == "measured_by_xperf_logger_query"
    assert handle.buffer_probe_elapsed_ms is not None
    assert quality.measured_buffer_memory_bytes == 32 * 1024 * 1024
    assert quality.start_confirmed is True
    assert any("-loggers" in command for command in commands)


def test_wpr_access_denied_does_not_claim_ownership_or_stop_session(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 1, "", "Access is denied")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    _patch_start_state(monkeypatch, "inactive")
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=runner, register_exit_cleanup=False)

    handle = collector.start("session")
    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert handle.status == "access_denied"
    assert not handle.started
    assert quality.status == "access_denied"
    assert len(calls) == 2
    assert all("-stop" not in command and "-cancel" not in command for command in calls)


def test_wpr_stop_failure_is_scoped_to_the_owned_instance(tmp_path: Path, monkeypatch) -> None:
    _patch_no_xperf_probe(monkeypatch)
    executable, profile = _wpr_paths(tmp_path)
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        code = 0 if "-start" in command else 1
        return subprocess.CompletedProcess(command, code, "", "stop failed")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    _patch_start_state(monkeypatch, "inactive", "active")
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=runner, register_exit_cleanup=False)
    handle = collector.start("session")

    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert quality.status == "stop_retry_failed"
    assert calls[2][-1] == handle.instance_name
    assert all(command[-1] == handle.instance_name for command in calls if "-stop" in command)


def test_wpr_start_timeout_does_not_claim_an_active_ambiguous_instance(
    tmp_path: Path, monkeypatch
) -> None:
    executable, profile = _wpr_paths(tmp_path)
    calls: list[list[str]] = []

    def runner(command, **kwargs):
        calls.append(command)
        if "-start" in command:
            raise subprocess.TimeoutExpired(command, 20.0)
        if "-status" in command:
            return subprocess.CompletedProcess(command, 0, "WPR recording is in progress...", "")
        if "-stop" in command:
            Path(command[command.index("-stop") + 1]).write_bytes(b"recovered-etl")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    _patch_start_state(monkeypatch, "inactive")
    collector = WprMemoryCollector(
        executable_path=executable,
        profile_path=profile,
        runner=runner,
        register_exit_cleanup=False,
    )

    handle = collector.start("session")
    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert handle.started is False
    assert handle.status == "start_indeterminate"
    assert quality.status == "start_indeterminate"
    assert not any("-stop" in command or "-cancel" in command for command in calls)


def test_wpr_start_timeout_does_not_stop_unverified_or_foreign_instance(
    tmp_path: Path, monkeypatch
) -> None:
    executable, profile = _wpr_paths(tmp_path)
    calls: list[list[str]] = []

    def runner(command, **kwargs):
        calls.append(command)
        if "-start" in command:
            raise subprocess.TimeoutExpired(command, 20.0)
        if "-status" in command:
            text = "WPR is not recording" if len(calls) > 1 else "Windows Performance Recorder Version 10.0"
            return subprocess.CompletedProcess(command, 0, text, "")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    _patch_start_state(monkeypatch, "inactive")
    collector = WprMemoryCollector(
        executable_path=executable,
        profile_path=profile,
        runner=runner,
        register_exit_cleanup=False,
    )

    handle = collector.start("session")
    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert handle.started is False
    assert handle.status == "start_timeout"
    assert quality.status == "start_timeout"
    assert not any("-stop" in command or "-cancel" in command for command in calls)


def test_wpr_refuses_to_start_when_generated_instance_is_not_proven_inactive(
    tmp_path: Path, monkeypatch
) -> None:
    executable, profile = _wpr_paths(tmp_path)
    calls: list[list[str]] = []

    def runner(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "version", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    _patch_start_state(monkeypatch, "active")
    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        recovery_root=tmp_path / "sessions", register_exit_cleanup=False,
    )

    handle = collector.start("session")

    assert handle.started is False
    assert handle.status == "instance_state_unverified"
    assert not any("-start" in command or "-stop" in command for command in calls)
    assert not (tmp_path / "sessions" / "session" / "wpr_recovery.json").exists()


def test_wpr_start_failure_with_active_exact_logger_is_not_claimed_or_stopped(
    tmp_path: Path, monkeypatch
) -> None:
    executable, profile = _wpr_paths(tmp_path)
    root = tmp_path / "sessions"
    root.mkdir()
    calls: list[list[str]] = []

    def runner(command, **kwargs):
        calls.append(command)
        code = 1 if "-start" in command else 0
        return subprocess.CompletedProcess(command, code, "WPR failed", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.current_process_identity", lambda: ProcessCreationIdentity(9999, 123456789))
    monkeypatch.setattr("perflens.wpr_collector.current_machine_id", lambda: "test-machine-guid")
    monkeypatch.setattr("perflens.wpr_collector.current_user_id", lambda: "test-domain\\test-user")
    _patch_start_state(monkeypatch, "inactive", "active")
    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        recovery_root=root, register_exit_cleanup=False,
    )

    handle = collector.start("session")
    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert handle.started is False
    assert handle.status == "start_indeterminate"
    assert quality.status == "start_indeterminate"
    assert read_record(root / "session" / "wpr_recovery.json").state == "start_indeterminate"
    assert not any("-stop" in command or "-cancel" in command for command in calls)


def test_wpr_start_timeout_with_unknown_status_does_not_arm_cleanup(
    tmp_path: Path, monkeypatch
) -> None:
    executable, profile = _wpr_paths(tmp_path)
    calls: list[list[str]] = []

    def runner(command, **kwargs):
        calls.append(command)
        if "-start" in command:
            raise subprocess.TimeoutExpired(command, 20.0)
        if "-status" in command:
            if len(calls) == 1:
                return subprocess.CompletedProcess(command, 0, "Windows Performance Recorder Version 10.0", "")
            return subprocess.CompletedProcess(command, 1, "", "status query unavailable")
        if "-stop" in command:
            Path(command[command.index("-stop") + 1]).write_bytes(b"recovered-etl")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    _patch_start_state(monkeypatch, "inactive")
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=runner, register_exit_cleanup=False)

    handle = collector.start("session")
    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert handle.started is False
    assert handle.start_confirmed is False
    assert handle.status == "start_indeterminate"
    assert quality.status == "start_indeterminate"
    stop_commands = [command for command in calls if "-stop" in command]
    assert stop_commands == []


def test_wpr_refuses_existing_etl_path_without_touching_session(tmp_path: Path, monkeypatch) -> None:
    _patch_no_xperf_probe(monkeypatch)
    executable, profile = _wpr_paths(tmp_path)
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    _patch_start_state(monkeypatch, "inactive")
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=runner, register_exit_cleanup=False)
    handle = collector.start("session")
    destination = tmp_path / "existing.etl"
    destination.write_bytes(b"preserve")

    quality = collector.stop(handle, destination)

    assert quality.status == "etl_path_exists"
    assert destination.read_bytes() == b"preserve"
    assert len(calls) == 2


def test_wpr_success_without_etl_is_reported(tmp_path: Path, monkeypatch) -> None:
    _patch_no_xperf_probe(monkeypatch)
    executable, profile = _wpr_paths(tmp_path)
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    _patch_start_state(monkeypatch, "inactive", "active")
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=runner, register_exit_cleanup=False)
    handle = collector.start("session")

    quality = collector.stop(handle, tmp_path / "missing.etl")

    assert quality.status == "etl_missing"
    assert quality.stopped is False
    assert len(calls) == 3


def test_wpr_writes_ownership_intent_before_start_and_removes_it_after_stop(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    root = tmp_path / "sessions"
    session_directory = root / "session-one"
    session_directory.mkdir(parents=True)
    record_path = session_directory / "wpr_recovery.json"
    etl_path = session_directory / "wpr_aborted.etl"

    def runner(command, **kwargs):
        if "-status" in command:
            return subprocess.CompletedProcess(command, 0, "Windows Performance Recorder Version 10.0.26100; WPR is not recording", "")
        if "-start" in command:
            record = read_record(record_path)
            assert record.state == "starting"
            assert record.owner_pid == 9999
            return subprocess.CompletedProcess(command, 0, "started", "")
        if "-stop" in command:
            Path(command[command.index("-stop") + 1]).write_bytes(b"stopped ETL")
            return subprocess.CompletedProcess(command, 0, "stopped", "")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.current_process_identity", lambda: ProcessCreationIdentity(9999, 123456789))
    monkeypatch.setattr("perflens.wpr_collector.current_machine_id", lambda: "test-machine-guid")
    monkeypatch.setattr("perflens.wpr_collector.current_user_id", lambda: "test-domain\\test-user")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    _patch_start_state(monkeypatch, "inactive", "active")
    monkeypatch.setattr(WprMemoryCollector, "_resolve_xperf_executable", staticmethod(lambda: None))
    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        register_exit_cleanup=False, recovery_root=root,
    )

    handle = collector.start(
        "session-one", cleanup_etl_path=etl_path, ownership_record_path=record_path,
    )
    assert read_record(record_path).state == "recording"
    quality = collector.stop(handle, session_directory / "wpr.etl")

    assert quality.status == "stopped"
    assert not record_path.exists()


def test_recovery_stops_only_stale_owned_exact_logger_and_persists_result(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    root = tmp_path / "sessions"
    record_path = _write_stale_record(root)
    xperf = tmp_path / "xperf.exe"
    xperf.write_bytes(b"xperf")
    runner, calls = _recovery_runner(executable, xperf)
    _patch_recovery_host(monkeypatch, lambda _pid: ProcessProbe("gone", error_code=87))
    monkeypatch.setattr(WprMemoryCollector, "_resolve_xperf_executable", staticmethod(lambda: xperf))

    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        recovery_root=root, recovery_grace_seconds=0,
    )

    outcome = collector.recovery_outcomes[0]
    record = read_record(record_path)
    stop_calls = [call for call in calls if "-stop" in call]
    assert outcome.status == "recovered"
    assert outcome.etl_size_bytes == len(b"recovered ETL")
    assert record.state == "recovered"
    assert record.recovery_etl_sha256 == outcome.etl_sha256
    assert len(stop_calls) == 1
    assert stop_calls[0][-1] == record.instance_name
    assert Path(stop_calls[0][stop_calls[0].index("-stop") + 1]) == record_path.parent / "wpr_aborted.etl"


def test_recovery_preserves_live_owner_and_uses_creation_time_for_pid_reuse(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    root = tmp_path / "sessions"
    record_path = _write_stale_record(root)
    xperf = tmp_path / "xperf.exe"
    xperf.write_bytes(b"xperf")
    runner, calls = _recovery_runner(executable, xperf)
    monkeypatch.setattr(WprMemoryCollector, "_resolve_xperf_executable", staticmethod(lambda: xperf))

    _patch_recovery_host(
        monkeypatch,
        lambda _pid: ProcessProbe("present", 638_950_000_000_000_000),
    )
    live = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        recovery_root=root, recovery_grace_seconds=0,
    )
    assert live.recovery_outcomes[0].status == "owner_still_active"
    assert calls == []

    _patch_recovery_host(
        monkeypatch,
        lambda _pid: ProcessProbe("present", 638_950_000_000_000_001),
    )
    reused = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        recovery_root=root, recovery_grace_seconds=0,
    )
    assert reused.recovery_outcomes[0].status == "recovered"
    assert len([call for call in calls if "-stop" in call]) == 1


def test_recovery_refuses_active_same_name_logger_from_unconfirmed_start_state(
    tmp_path: Path, monkeypatch
) -> None:
    executable, profile = _wpr_paths(tmp_path)
    root = tmp_path / "sessions"
    record_path = _write_stale_record(root, state="starting")
    xperf = tmp_path / "xperf.exe"
    xperf.write_bytes(b"xperf")
    runner, calls = _recovery_runner(executable, xperf)
    _patch_recovery_host(monkeypatch, lambda _pid: ProcessProbe("gone"))
    monkeypatch.setattr(WprMemoryCollector, "_resolve_xperf_executable", staticmethod(lambda: xperf))

    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        recovery_root=root, recovery_grace_seconds=0,
    )

    assert read_record(record_path).state == "starting"
    assert collector.recovery_outcomes[0].status == "ownership_not_confirmed"
    assert calls == []


def test_recovery_validates_already_recovered_etl_bytes(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    root = tmp_path / "sessions"
    record_path = _write_stale_record(
        root, state="recovered", recovery_etl_size_bytes=len(b"valid ETL"),
        recovery_etl_sha256=hashlib.sha256(b"valid ETL").hexdigest(),
    )
    etl = record_path.parent / "wpr_aborted.etl"
    etl.write_bytes(b"valid ETL")
    _patch_recovery_host(monkeypatch, lambda _pid: ProcessProbe("gone"))
    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=lambda *_a, **_k: None,
        recovery_root=root, recovery_grace_seconds=0,
    )

    assert collector.recovery_outcomes[0].status == "already_recovered"
    etl.write_bytes(b"corrupt ETL")
    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=lambda *_a, **_k: None,
        recovery_root=root, recovery_grace_seconds=0,
    )
    assert collector.recovery_outcomes[0].status == "recovered_artifact_invalid"


def test_wpr_normal_stop_requires_the_current_owner_record(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    root = tmp_path / "sessions"
    session_directory = root / "session"
    session_directory.mkdir(parents=True)
    record_path = session_directory / "wpr_recovery.json"
    calls: list[list[str]] = []

    def runner(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "Windows Performance Recorder Version 10.0", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.current_process_identity", lambda: ProcessCreationIdentity(9999, 123456789))
    monkeypatch.setattr("perflens.wpr_collector.current_machine_id", lambda: "test-machine-guid")
    monkeypatch.setattr("perflens.wpr_collector.current_user_id", lambda: "test-domain\\test-user")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    _patch_start_state(monkeypatch, "inactive", "active")
    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        recovery_root=root, register_exit_cleanup=False,
    )

    handle = collector.start("session", ownership_record_path=record_path)
    record = read_record(record_path)
    replace_record(record_path, WprOwnershipRecord(
        session_id=record.session_id,
        instance_name=record.instance_name,
        owner_pid=10000,
        owner_creation_filetime=123456790,
        created_utc_ns=record.created_utc_ns,
        machine_id=record.machine_id,
        user_id=record.user_id,
        profile_sha256=record.profile_sha256,
        state=record.state,
    ))

    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert quality.status == "stop_ownership_unverified"
    assert not any("-stop" in command for command in calls)


def test_recovery_defers_young_unknown_owner_and_malformed_records(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    root = tmp_path / "sessions"
    young_path = _write_stale_record(root, created_utc_ns=time.time_ns())
    _patch_recovery_host(monkeypatch, lambda _pid: ProcessProbe("unknown", error_code=5))
    runner_calls: list[list[str]] = []

    def runner(command, **kwargs):
        runner_calls.append(command)
        return subprocess.CompletedProcess(command, 0, "WPR recording is in progress", "")

    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        recovery_root=root, recovery_grace_seconds=60,
    )
    assert collector.recovery_outcomes[0].status == "within_stale_grace"
    assert runner_calls == []

    malformed_dir = root / "bad-session"
    malformed_dir.mkdir()
    malformed_path = malformed_dir / "wpr_recovery.json"
    malformed_path.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        recovery_root=root, recovery_grace_seconds=0,
    )
    statuses = {outcome.session_id: outcome.status for outcome in collector.recovery_outcomes}
    assert statuses["stale-session"] == "owner_identity_unavailable"
    assert statuses["bad-session"] == "malformed_record"
    assert runner_calls == []
    assert young_path.exists()


def test_recovery_requires_exact_logger_and_degrades_on_stop_failure(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    root = tmp_path / "sessions"
    record_path = _write_stale_record(root)
    xperf = tmp_path / "xperf.exe"
    xperf.write_bytes(b"xperf")
    _patch_recovery_host(monkeypatch, lambda _pid: ProcessProbe("gone"))
    monkeypatch.setattr(WprMemoryCollector, "_resolve_xperf_executable", staticmethod(lambda: xperf))

    foreign_runner, foreign_calls = _recovery_runner(executable, xperf, exact_logger=False)
    foreign = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=foreign_runner,
        recovery_root=root, recovery_grace_seconds=0,
    )
    assert foreign.recovery_outcomes[0].status == "wpr_ownership_unverified"
    assert not any("-stop" in call for call in foreign_calls)

    failing_runner, failing_calls = _recovery_runner(executable, xperf, stop_ok=False)
    failed = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=failing_runner,
        recovery_root=root, recovery_grace_seconds=0,
    )
    outcome = failed.recovery_outcomes[0]
    assert outcome.status == "recovery_output_invalid"
    assert read_record(record_path).state == "recovery_failed"
    assert len([call for call in failing_calls if "-stop" in call]) == 1
    assert not (record_path.parent / "wpr_aborted.etl").exists()


def test_recovery_ignores_foreign_wpr_when_ownership_metadata_is_missing(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    root = tmp_path / "sessions"
    root.mkdir()
    xperf = tmp_path / "xperf.exe"
    xperf.write_bytes(b"xperf")
    calls: list[list[str]] = []

    def runner(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "WPR recording is in progress", "")

    _patch_recovery_host(monkeypatch, lambda _pid: ProcessProbe("gone"))
    monkeypatch.setattr(WprMemoryCollector, "_resolve_xperf_executable", staticmethod(lambda: xperf))
    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        recovery_root=root, recovery_grace_seconds=0,
    )

    assert collector.recovery_outcomes == ()
    assert calls == []


def test_recovery_defers_ownership_record_from_another_machine_or_user(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    root = tmp_path / "sessions"
    _write_stale_record(root)
    calls: list[list[str]] = []
    _patch_recovery_host(monkeypatch, lambda _pid: ProcessProbe("gone"))
    monkeypatch.setattr("perflens.wpr_collector.current_machine_id", lambda: "different-machine")
    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile,
        runner=lambda command, **kwargs: calls.append(command),
        recovery_root=root, recovery_grace_seconds=0,
    )

    assert collector.recovery_outcomes[0].status == "ownership_context_mismatch"
    assert calls == []


def test_recovery_claim_is_exclusive_and_kernel_released(tmp_path: Path) -> None:
    claim_path = tmp_path / "claim.lock"
    with recovery_claim(claim_path) as first:
        assert first
        with recovery_claim(claim_path) as second:
            assert not second
    with recovery_claim(claim_path) as after_release:
        assert after_release


def test_process_probe_uses_exit_filetime_even_when_terminated_process_handle_remains_open() -> None:
    alive = _process_probe_from_filetimes(4242, 638_950_000_000_000_000, 0)
    exited = _process_probe_from_filetimes(4242, 638_950_000_000_000_000, 638_950_000_100_000_000)

    assert alive == ProcessProbe("present", 638_950_000_000_000_000)
    assert exited == ProcessProbe("gone", 638_950_000_000_000_000)


def test_wpr_start_failure_with_held_kernel_logger_points_at_the_conflict(
    tmp_path: Path, monkeypatch
) -> None:
    executable, profile = _wpr_paths(tmp_path)
    output = (
        "Failed to enable the policy to profile system performance. "
        "Profile Id: StutterLight.Light.Memory Error code: 0xc5585011"
    )

    def runner(command, **kwargs):
        return subprocess.CompletedProcess(command, 0xC5585011, "", output)

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    monkeypatch.setattr("perflens.wpr_collector.current_process_identity", lambda: ProcessCreationIdentity(9999, 123456789))
    monkeypatch.setattr("perflens.wpr_collector.current_machine_id", lambda: "test-machine-guid")
    monkeypatch.setattr("perflens.wpr_collector.current_user_id", lambda: "test-domain\\test-user")
    _patch_start_state(monkeypatch, "inactive", "inactive")
    _patch_no_xperf_probe(monkeypatch)
    collector = WprMemoryCollector(
        executable_path=executable, profile_path=profile, runner=runner,
        recovery_root=tmp_path / "sessions", register_exit_cleanup=False,
    )

    handle = collector.start("session")

    assert handle.started is False
    assert handle.status == "start_failed"
    assert "NT Kernel Logger" in (handle.message or "")
    assert "logman" in (handle.message or "")
