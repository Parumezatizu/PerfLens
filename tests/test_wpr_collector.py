from __future__ import annotations

import subprocess
from pathlib import Path

from perflens.clock_sync import ClockAnchor
from perflens.wpr_collector import WprMemoryCollector, _parse_trace_stat


def _wpr_paths(tmp_path: Path) -> tuple[Path, Path]:
    executable = tmp_path / "wpr.exe"
    executable.write_bytes(b"test executable")
    profile = tmp_path / "StutterLight.wprp"
    profile.write_text("<profile />", encoding="utf-8")
    return executable, profile


def _anchor(label: str) -> tuple[ClockAnchor, int]:
    return ClockAnchor(10_000_000 + len(label), 1_800_000_000_000_000_000 + len(label), 100, label), 10_000_000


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
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=runner, register_exit_cleanup=False)

    handle = collector.start("session")
    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert handle.status == "access_denied"
    assert not handle.started
    assert quality.status == "access_denied"
    assert len(calls) == 2
    assert all("-stop" not in command and "-cancel" not in command for command in calls)


def test_wpr_stop_failure_is_scoped_to_the_owned_instance(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        code = 0 if "-start" in command else 1
        return subprocess.CompletedProcess(command, code, "", "stop failed")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=runner, register_exit_cleanup=False)
    handle = collector.start("session")

    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert quality.status == "stop_retry_failed"
    assert calls[2][-1] == handle.instance_name
    assert all(command[-1] == handle.instance_name for command in calls if "-stop" in command)


def test_wpr_start_timeout_recovers_only_the_exact_named_active_instance(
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
    collector = WprMemoryCollector(
        executable_path=executable,
        profile_path=profile,
        runner=runner,
        register_exit_cleanup=False,
    )

    handle = collector.start("session")
    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert handle.started is True
    assert handle.status == "start_recovered_after_timeout"
    assert calls[0][1:3] == ["-status", "-instancename"]
    assert calls[2][1:3] == ["-status", "-instancename"]
    assert calls[3][1:3] == ["-stop", str((tmp_path / "wpr.etl").resolve())]
    assert calls[3][-1] == handle.instance_name
    assert quality.status == "stopped"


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


def test_wpr_start_timeout_with_unknown_status_keeps_exact_instance_cleanup_armed(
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
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=runner, register_exit_cleanup=False)

    handle = collector.start("session")
    quality = collector.stop(handle, tmp_path / "wpr.etl")

    assert handle.started is True
    assert handle.start_confirmed is False
    assert handle.status == "start_status_indeterminate"
    assert quality.status == "stopped"
    stop_commands = [command for command in calls if "-stop" in command]
    assert len(stop_commands) == 1
    assert stop_commands[0][-1] == handle.instance_name


def test_wpr_refuses_existing_etl_path_without_touching_session(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=runner, register_exit_cleanup=False)
    handle = collector.start("session")
    destination = tmp_path / "existing.etl"
    destination.write_bytes(b"preserve")

    quality = collector.stop(handle, destination)

    assert quality.status == "etl_path_exists"
    assert destination.read_bytes() == b"preserve"
    assert len(calls) == 2


def test_wpr_success_without_etl_is_reported(tmp_path: Path, monkeypatch) -> None:
    executable, profile = _wpr_paths(tmp_path)
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr("perflens.wpr_collector.sys.platform", "win32")
    monkeypatch.setattr("perflens.wpr_collector.query_windows_qpc_anchor", _anchor)
    collector = WprMemoryCollector(executable_path=executable, profile_path=profile, runner=runner, register_exit_cleanup=False)
    handle = collector.start("session")

    quality = collector.stop(handle, tmp_path / "missing.etl")

    assert quality.status == "etl_missing"
    assert quality.stopped is False
    assert len(calls) == 3
