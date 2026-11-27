"""Environment screening for non-CPU/GPU causes."""

from __future__ import annotations

from pathlib import Path

import pytest

from perflens.environment import (
    BackgroundProcess,
    EnvironmentSnapshot,
    _parse_windows_probe_json,
    classify_environment,
    collect_environment,
)

_GIB = 1024 ** 3


def _codes(snapshot: EnvironmentSnapshot) -> list[str]:
    return [finding.code for finding in classify_environment(snapshot)]


def test_multiple_causes_are_reported_together_and_ordered() -> None:
    snapshot = EnvironmentSnapshot(
        platform="test",
        memory_total_bytes=16 * _GIB,
        memory_available_bytes=512 * 1024 ** 2,  # 3.1%
        session_drive="C:",
        session_drive_total_bytes=500 * _GIB,
        session_drive_free_bytes=10 * _GIB,  # 2%
        session_drive_rotational=True,
        used_session_drive_for_game=True,
        on_ac_power=False,
        battery_percent=40,
        power_scheme="省電力",
        cpu_temperature_c=92.0,
        cpu_current_mhz=1200.0,
        cpu_max_mhz=4000.0,
        cpu_busy_percent=80.0,
        background_processes=(
            BackgroundProcess("chrome.exe", 40.0, 5 * _GIB),
            BackgroundProcess("discord.exe", 5.0, 1 * _GIB),
        ),
    )

    findings = classify_environment(snapshot)
    codes = [finding.code for finding in findings]

    assert "MEMORY_LOW" in codes
    assert "DISK_FREE_LOW" in codes
    assert "ON_BATTERY" in codes
    assert "POWER_SAVER" in codes
    assert "THERMAL_HIGH" in codes
    assert "CPU_CLOCK_LIMITED" in codes
    assert "BACKGROUND_LOAD" in codes
    assert "GAME_DRIVE_FALLBACK" in codes
    assert "SESSION_DRIVE_HDD" in codes
    assert codes[0] == "DISK_FREE_LOW" or findings[0].severity == "error"
    severities = [finding.severity for finding in findings]
    assert severities == sorted(severities, key={"error": 0, "warn": 1, "info": 2}.get)
    background = next(finding for finding in findings if finding.code == "BACKGROUND_LOAD")
    assert "chrome.exe" in background.detail
    assert background.params["top_memory_gb"] == 5.0


def test_missing_data_produces_no_findings() -> None:
    assert classify_environment(EnvironmentSnapshot(platform="test")) == ()


def test_fallback_only_adds_a_note_not_a_false_hdd_claim() -> None:
    snapshot = EnvironmentSnapshot(
        platform="test",
        session_drive="D:",
        session_drive_total_bytes=100 * _GIB,
        session_drive_free_bytes=50 * _GIB,
        session_drive_rotational=False,
        used_session_drive_for_game=True,
    )

    findings = classify_environment(snapshot)

    codes = [finding.code for finding in findings]
    assert codes == ["GAME_DRIVE_FALLBACK"]
    assert findings[0].severity == "info"
    assert "ゲームの実行ファイルを取得できなかった" in findings[0].detail


def test_healthy_environment_is_quiet() -> None:
    snapshot = EnvironmentSnapshot(
        platform="test",
        memory_total_bytes=32 * _GIB,
        memory_available_bytes=16 * _GIB,
        session_drive="C:",
        session_drive_total_bytes=1000 * _GIB,
        session_drive_free_bytes=500 * _GIB,
        session_drive_rotational=False,
        on_ac_power=True,
        battery_percent=80,
        power_scheme="バランス",
        cpu_temperature_c=55.0,
        cpu_current_mhz=3900.0,
        cpu_max_mhz=4000.0,
        cpu_busy_percent=80.0,
        background_processes=(BackgroundProcess("explorer.exe", 1.0, 200 * 1024 ** 2),),
    )

    assert classify_environment(snapshot) == ()


def test_payload_contains_no_paths_or_text_leaks() -> None:
    snapshot = EnvironmentSnapshot(
        platform="test",
        session_drive="C:",
        used_session_drive_for_game=True,
    )
    report = collect_environment(probe=lambda *_: snapshot)
    payload = report.to_payload()

    assert payload["platform"] == "test"
    assert payload["findings"]
    serialized = str(payload)
    assert "/home/" not in serialized
    assert "C:\\Users" not in serialized


def test_windows_probe_json_parser_handles_single_objects() -> None:
    parsed = _parse_windows_probe_json(
        '{"cpu":{"CurrentClockSpeed":800,"MaxClockSpeed":4000},'
        '"thermal":[3132],'
        '"procs":{"Name":"chrome.exe","IDProcess":22,"PercentProcessorTime":30,"WorkingSet":1073741824}}',
        11,
    )

    assert parsed["current_mhz"] == 800.0
    assert parsed["max_mhz"] == 4000.0
    assert parsed["temperature_c"] == pytest.approx(40.05, abs=0.01)
    assert parsed["background"][0].name == "chrome.exe"


def test_probe_smoke() -> None:
    import sys

    report = collect_environment(session_root=Path.cwd(), cpu_busy_percent=50.0)

    assert report.platform == ("windows" if sys.platform == "win32" else "linux")
    assert isinstance(report.findings, tuple)


def test_background_cpu_heavy_process_survives_the_memory_sort() -> None:
    import json

    processes = [
        {"Name": f"app{i}", "IDProcess": 100 + i, "PercentProcessorTime": 0,
         "WorkingSet": 500_000_000 + i}
        for i in range(10)
    ]
    processes.append(
        {"Name": "cpu_hog", "IDProcess": 999, "PercentProcessorTime": 80,
         "WorkingSet": 10_000_000}
    )
    parsed = _parse_windows_probe_json(
        json.dumps({"cpu": {}, "thermal": [], "procs": processes}), 1
    )

    names = [process.name for process in parsed["background"]]
    assert "cpu_hog" in names


def test_cpu_only_background_process_is_reported() -> None:
    snapshot = EnvironmentSnapshot(
        platform="test",
        background_processes=(BackgroundProcess("encoder.exe", 45.0, 200 * 1024 ** 2),),
    )

    findings = classify_environment(snapshot)

    assert [finding.code for finding in findings] == ["BACKGROUND_LOAD"]
    assert findings[0].params["top_cpu"] == 45.0


def test_silent_vendor_scheme_is_reported() -> None:
    snapshot = EnvironmentSnapshot(platform="test", power_scheme="静音モード")

    findings = classify_environment(snapshot)

    assert [finding.code for finding in findings] == ["POWER_SAVER"]
