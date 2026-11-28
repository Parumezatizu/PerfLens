"""Non-CPU/GPU environment screening for measured sessions.

The screener collects a small, bounded snapshot of the machine (memory, disk
free space, drive type, power source, power profile, temperature, CPU clocks
and background processes) and turns it into zero or more findings.  It never
changes settings and never fails a capture: every probe is best effort and
unavailable values simply produce no finding.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

Severity = Literal["error", "warn", "info"]

_GIB = 1024 ** 3
_MEMORY_WARN = 0.10
_MEMORY_ERROR = 0.05
_DISK_WARN_PERCENT = 0.10
_DISK_WARN_BYTES = 10 * _GIB
_DISK_ERROR_PERCENT = 0.05
_DISK_ERROR_BYTES = 5 * _GIB
_THERMAL_WARN_C = 80.0
_THERMAL_ERROR_C = 90.0
_CLOCK_RATIO = 0.70
_CLOCK_MIN_CPU_PERCENT = 30.0
_BACKGROUND_CPU = 20.0
_BACKGROUND_MEMORY = 3 * _GIB
_BACKGROUND_LIMIT = 3


@dataclass(frozen=True, slots=True)
class BackgroundProcess:
    name: str
    cpu_percent: float | None = None
    memory_bytes: int | None = None


@dataclass(frozen=True, slots=True)
class EnvironmentSnapshot:
    platform: str
    memory_total_bytes: int | None = None
    memory_available_bytes: int | None = None
    pagefile_total_bytes: int | None = None
    pagefile_available_bytes: int | None = None
    game_drive: str | None = None
    game_drive_total_bytes: int | None = None
    game_drive_free_bytes: int | None = None
    game_drive_rotational: bool | None = None
    session_drive: str | None = None
    session_drive_total_bytes: int | None = None
    session_drive_free_bytes: int | None = None
    session_drive_rotational: bool | None = None
    used_session_drive_for_game: bool = False
    on_ac_power: bool | None = None
    battery_percent: int | None = None
    power_scheme: str | None = None
    platform_profile: str | None = None
    cpu_temperature_c: float | None = None
    cpu_temperature_source: str | None = None
    cpu_performance_percent: float | None = None
    cpu_load_percent: float | None = None
    thermal_events: int = 0
    cpu_current_mhz: float | None = None
    cpu_max_mhz: float | None = None
    cpu_busy_percent: float | None = None
    background_processes: tuple[BackgroundProcess, ...] = ()
    unavailable: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EnvironmentFinding:
    code: str
    severity: Severity
    title: str
    detail: str
    recommendation: str
    params: dict[str, Any] = field(default_factory=dict)

    def to_payload(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "title": self.title,
            "detail": self.detail,
            "recommendation": self.recommendation,
            "params": _safe_params(self.params),
        }


@dataclass(frozen=True, slots=True)
class EnvironmentReport:
    findings: tuple[EnvironmentFinding, ...]
    platform: str
    collected_at: str
    snapshot: EnvironmentSnapshot

    @property
    def has_findings(self) -> bool:
        return bool(self.findings)

    def to_payload(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "collected_at": self.collected_at,
            "findings": [finding.to_payload() for finding in self.findings],
        }


def _safe_params(params: dict[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in params.items():
        if isinstance(value, bool):
            safe[key] = value
        elif isinstance(value, (int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                continue
            safe[key] = value
        elif isinstance(value, str):
            safe[key] = value[:160]
    return safe


def _gb(value: int | None) -> float | None:
    return None if value is None else round(value / _GIB, 1)


def _add(
    findings: list[EnvironmentFinding],
    code: str,
    severity: Severity,
    title: str,
    detail: str,
    recommendation: str,
    **params: Any,
) -> None:
    findings.append(
        EnvironmentFinding(code, severity, title, detail, recommendation, params)
    )


def classify_environment(snapshot: EnvironmentSnapshot) -> tuple[EnvironmentFinding, ...]:
    """Return every applicable finding, ordered error > warn > info."""

    findings: list[EnvironmentFinding] = []

    total = snapshot.memory_total_bytes
    available = snapshot.memory_available_bytes
    if total and total > 0 and available is not None:
        ratio = available / total
        if ratio < _MEMORY_ERROR:
            severity: Severity = "error"
        elif ratio < _MEMORY_WARN:
            severity = "warn"
        else:
            severity = None  # type: ignore[assignment]
        if severity:
            _add(
                findings,
                "MEMORY_LOW",
                severity,
                "メモリの空きが少ない",
                f"物理メモリの空きが{ratio * 100.0:.1f}%（{_gb(available)}GB / {_gb(total)}GB）です。",
                "常駐アプリやブラウザのタブを閉じてから再計測してください。",
                free_percent=round(ratio * 100.0, 1),
                free_gb=_gb(available),
                total_gb=_gb(total),
            )

    pagefile_available = snapshot.pagefile_available_bytes
    if (
        pagefile_available is not None
        and (snapshot.pagefile_total_bytes or 0) > 0
        and pagefile_available < 2 * _GIB
    ):
        _add(
            findings,
            "PAGEFILE_LOW",
            "warn",
            "ページファイルの空きが少ない",
            f"ページファイルの空きが{_gb(pagefile_available)}GBです。",
            "メモリを大量に使うアプリを閉じ、必要ならページファイルを確認してください。",
            free_gb=_gb(pagefile_available),
        )

    if snapshot.game_drive and snapshot.game_drive_free_bytes is not None:
        drive = snapshot.game_drive
        free_bytes = snapshot.game_drive_free_bytes
        total_bytes = snapshot.game_drive_total_bytes
    elif snapshot.session_drive and snapshot.session_drive_free_bytes is not None:
        drive = snapshot.session_drive
        free_bytes = snapshot.session_drive_free_bytes
        total_bytes = snapshot.session_drive_total_bytes
    else:
        drive = None
        free_bytes = None
        total_bytes = None
    if drive and total_bytes and total_bytes > 0 and free_bytes is not None:
        ratio = free_bytes / total_bytes
        if ratio < _DISK_ERROR_PERCENT or free_bytes < _DISK_ERROR_BYTES:
            severity = "error"
        elif ratio < _DISK_WARN_PERCENT or free_bytes < _DISK_WARN_BYTES:
            severity = "warn"
        else:
            severity = None  # type: ignore[assignment]
        if severity:
            _add(
                findings,
                "DISK_FREE_LOW",
                severity,
                "ディスクの空きが少ない",
                f"{drive} の空きが{ratio * 100.0:.1f}%（{_gb(free_bytes)}GB / {_gb(total_bytes)}GB）です。",
                "不要なファイルを削除するか、別ドライブへ移動してください。",
                drive=drive,
                free_percent=round(ratio * 100.0, 1),
                free_gb=_gb(free_bytes),
                total_gb=_gb(total_bytes),
            )

    if snapshot.game_drive and snapshot.game_drive_rotational is True:
        _add(
            findings,
            "GAME_ON_HDD",
            "warn",
            "ゲームがHDD上にある",
            f"ゲームのドライブ {snapshot.game_drive} はHDD（回転式）です。",
            "SSDへ移すと、読み込みやシェーダー準備の引っかかりが減る可能性があります。",
            drive=snapshot.game_drive,
        )
    elif (
        snapshot.used_session_drive_for_game
        and snapshot.session_drive_rotational is True
        and snapshot.session_drive
    ):
        _add(
            findings,
            "SESSION_DRIVE_HDD",
            "info",
            "保存先がHDD上にある",
            f"ゲームの場所を取得できなかったため、保存先 {snapshot.session_drive}（HDD）を確認しました。",
            "ゲームを起動した状態で再計測すると、ゲームのドライブを確認できます。",
            drive=snapshot.session_drive,
        )

    if snapshot.used_session_drive_for_game and snapshot.session_drive:
        _add(
            findings,
            "GAME_DRIVE_FALLBACK",
            "info",
            "ゲームの場所を取得できず保存先で代替",
            f"ゲームの実行ファイルを取得できなかったため、{snapshot.session_drive}（保存先）を確認しました。",
            "ゲームを起動した状態で再計測すると、より正確に確認できます。",
            drive=snapshot.session_drive,
        )

    if snapshot.on_ac_power is False:
        battery = snapshot.battery_percent
        _add(
            findings,
            "ON_BATTERY",
            "error",
            "バッテリー駆動になっている",
            "AC電源に接続されていません"
            + (f"（残量{battery}%）。" if battery is not None else "。"),
            "電源に接続してから再計測してください。ノートPCはバッテリー時に性能が制限されます。",
            battery_percent=battery,
        )

    scheme = (snapshot.power_scheme or "").strip()
    profile = (snapshot.platform_profile or "").strip().lower()
    scheme_lower = scheme.lower()
    power_saver_terms = (
        "power saver", "省電力", "battery saver", "quiet", "silent",
        "低電力", "静音", "クワイエット",
    )
    if profile in {"low-power", "quiet", "silent"} or any(
        term in scheme_lower for term in power_saver_terms
    ):
        _add(
            findings,
            "POWER_SAVER",
            "warn",
            "省電力・静音モードになっている",
            f"電源プラン/プロファイルが「{scheme or profile}」です。",
            "「高性能」または「バランス」に切り替えて再計測してください。",
            scheme=scheme or profile,
        )

    temperature = snapshot.cpu_temperature_c
    if temperature is not None:
        if temperature >= _THERMAL_ERROR_C:
            _add(
                findings,
                "THERMAL_HIGH",
                "error",
                "サーマルスロットの可能性",
                f"CPU温度が{temperature:.0f}℃まで上がっています。",
                "冷却を確保し、温度が下がってから再計測してください。",
                temperature_c=round(temperature, 1),
            )
        elif temperature >= _THERMAL_WARN_C:
            _add(
                findings,
                "THERMAL_WARN",
                "warn",
                "CPU温度が高い",
                f"CPU温度が{temperature:.0f}℃です。",
                "冷却を確認し、必要なら計測を短く分けてください。",
                temperature_c=round(temperature, 1),
            )

    current = snapshot.cpu_current_mhz
    maximum = snapshot.cpu_max_mhz
    busy = snapshot.cpu_busy_percent if snapshot.cpu_busy_percent is not None else snapshot.cpu_load_percent
    performance = snapshot.cpu_performance_percent
    if (
        performance is not None
        and busy is not None
        and busy >= 50.0
        and performance < 90.0
    ):
        _add(
            findings,
            "CPU_THROTTLE",
            "warn",
            "CPUがベースクロックを下回っている",
            f"CPU使用率{busy:.0f}%で、性能が定格の{performance:.0f}%まで低下しています。",
            "冷却と電源プランを確認し、温度が下がってから再計測してください。",
            performance_percent=round(performance, 1),
            cpu_percent=round(busy, 1),
        )
    elif (
        current is not None and maximum is not None and maximum > 0
        and busy is not None and busy >= _CLOCK_MIN_CPU_PERCENT
    ):
        ratio = current / maximum
        if ratio < _CLOCK_RATIO:
            _add(
                findings,
                "CPU_CLOCK_LIMITED",
                "warn",
                "CPUが定格より低いクロックで動作",
                f"計測中のCPU使用率は{busy:.0f}%で、現在{current:.0f}MHz（最大{maximum:.0f}MHz、{ratio * 100.0:.0f}%）。",
                "電源プラン・冷却・バッテリー駆動を確認してください。",
                ratio_percent=round(ratio * 100.0),
                current_mhz=round(current),
                max_mhz=round(maximum),
                cpu_percent=round(busy, 1),
            )

    if snapshot.thermal_events > 0:
        _add(
            findings,
            "THERMAL_THROTTLE_EVENT",
            "warn",
            "WindowsがCPUの周波数制限を記録している",
            f"過去30分に熱/電力によるCPU制限イベントが{snapshot.thermal_events}件あります。",
            "冷却と電源プランを確認してください。温度が取れないPCでも、このイベントで熱制限を検知できます。",
            events=snapshot.thermal_events,
        )

    hot = [
        process
        for process in snapshot.background_processes
        if (process.cpu_percent or 0.0) >= _BACKGROUND_CPU
        or (process.memory_bytes or 0) >= _BACKGROUND_MEMORY
    ]
    if hot:
        hot.sort(key=lambda p: ((p.memory_bytes or 0), (p.cpu_percent or 0.0)), reverse=True)
        top = hot[:_BACKGROUND_LIMIT]
        names = "、".join(process.name for process in top)
        first = top[0]
        detail = f"{names} がCPU/メモリを使用しています"
        if first.cpu_percent is not None or first.memory_bytes is not None:
            detail += "（例: " + first.name
            if first.cpu_percent is not None:
                detail += f" CPU {first.cpu_percent:.0f}%"
            if first.memory_bytes is not None:
                detail += f" / メモリ {_gb(first.memory_bytes)}GB"
            detail += "）。"
        _add(
            findings,
            "BACKGROUND_LOAD",
            "warn",
            "バックグラウンドがリソースを使用",
            detail,
            "不要な常駐アプリ・ブラウザ・配信ソフトを終了して再計測してください。",
            processes=names,
            top_cpu=round(first.cpu_percent, 1) if first.cpu_percent is not None else None,
            top_memory_gb=_gb(first.memory_bytes),
        )

    if snapshot.platform == "windows" and snapshot.cpu_temperature_c is None:
        _add(
            findings,
            "TEMPERATURE_UNAVAILABLE",
            "info",
            "CPU温度はこのPCでは公開されていません",
            "ファームウェアが温度を公開していないため、数値の温度は取得できませんでした。",
            "CPUクロック制限とWindowsの熱イベントで代替します。"
            "数値も見たい場合だけ、HWiNFOの共有メモリか"
            "LibreHardwareMonitorを任意で使えます（必須ではありません）。",
        )

    rank = {"error": 0, "warn": 1, "info": 2}
    findings.sort(key=lambda item: (rank[item.severity], item.code))
    return tuple(findings)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_path(value: Any) -> Path | None:
    if value is None:
        return None
    try:
        return Path(value)
    except (OSError, TypeError, ValueError):
        return None


_HWINFO_SIGNATURE = 0x53695748  # "HWiS"
_HWINFO_HEADER = struct.Struct("<IIIqIIIIII")  # 44 bytes, Pack=1
_HWINFO_SENSOR_SIZE = 264
_HWINFO_READING_SIZE = 316


def _decode_hwinfo_string(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("cp1252", errors="replace").strip()


def _parse_hwinfo_memory(data: bytes) -> float | None:
    """Return the hottest CPU temperature from an HWiNFO SENS_SM2 section."""

    if len(data) < _HWINFO_HEADER.size:
        return None
    try:
        (
            signature, version, _revision, _poll_time,
            sensor_offset, sensor_size, sensor_count,
            reading_offset, reading_size, reading_count,
        ) = _HWINFO_HEADER.unpack_from(data, 0)
    except struct.error:
        return None
    if signature != _HWINFO_SIGNATURE or version < 2:
        return None
    if (
        sensor_size < _HWINFO_SENSOR_SIZE
        or reading_size < _HWINFO_READING_SIZE
        or sensor_count > 4096
        or reading_count > 65536
    ):
        return None
    if (
        sensor_offset + sensor_size * sensor_count > len(data)
        or reading_offset + reading_size * reading_count > len(data)
    ):
        return None

    sensors: list[str] = []
    for index in range(sensor_count):
        base = sensor_offset + index * sensor_size
        sensors.append(_decode_hwinfo_string(data[base + 8:base + 136]))

    hottest: float | None = None
    for index in range(reading_count):
        base = reading_offset + index * reading_size
        reading_type = struct.unpack_from("<I", data, base)[0]
        sensor_index = struct.unpack_from("<I", data, base + 4)[0]
        if reading_type != 1 or sensor_index >= len(sensors):
            continue  # 1 = temperature
        label = _decode_hwinfo_string(data[base + 12:base + 140])
        unit = _decode_hwinfo_string(data[base + 268:base + 284])
        value = struct.unpack_from("<d", data, base + 284)[0]
        if "c" not in unit.lower() or not math.isfinite(value):
            continue
        if not -40.0 <= value <= 150.0:
            continue
        sensor_name = sensors[sensor_index]
        if "cpu" not in sensor_name.lower() and "cpu" not in label.lower():
            continue
        hottest = value if hottest is None else max(hottest, value)
    return hottest


def _hwinfo_temperature(name: str = "Global\\HWiNFO_SENS_SM2") -> float | None:
    """Read HWiNFO's Shared Memory Support section (Windows only)."""

    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return None

    class MEMORY_BASIC_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BaseAddress", ctypes.c_void_p),
            ("AllocationBase", ctypes.c_void_p),
            ("AllocationProtect", wintypes.DWORD),
            ("Alignment1", wintypes.DWORD),
            ("RegionSize", ctypes.c_size_t),
            ("State", wintypes.DWORD),
            ("Protect", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("Alignment2", wintypes.DWORD),
        ]

    kernel32 = ctypes.windll.kernel32
    kernel32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.OpenFileMappingW.restype = wintypes.HANDLE
    kernel32.MapViewOfFile.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t,
    ]
    kernel32.MapViewOfFile.restype = ctypes.c_void_p
    kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    kernel32.UnmapViewOfFile.restype = wintypes.BOOL
    kernel32.VirtualQuery.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(MEMORY_BASIC_INFORMATION), ctypes.c_size_t,
    ]
    kernel32.VirtualQuery.restype = ctypes.c_size_t
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    FILE_MAP_READ = 0x0004
    handle = kernel32.OpenFileMappingW(FILE_MAP_READ, False, name)
    if not handle:
        return None
    view = None
    try:
        view = kernel32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, 0)
        if not view:
            return None
        info = MEMORY_BASIC_INFORMATION()
        if not kernel32.VirtualQuery(view, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        size = min(int(info.RegionSize), 64 * 1024 * 1024)
        if size < _HWINFO_HEADER.size:
            return None
        return _parse_hwinfo_memory(ctypes.string_at(view, size))
    finally:
        if view:
            kernel32.UnmapViewOfFile(view)
        kernel32.CloseHandle(handle)


def _probe_windows(identity: Any, session_root: Path | None, cpu_busy: float | None) -> EnvironmentSnapshot:
    unavailable: list[str] = []
    game_path = getattr(identity, "executable_path", None) if identity is not None else None
    if not game_path and identity is not None:
        game_path = _windows_process_path(int(getattr(identity, "pid", 0) or 0))
    game = _safe_path(game_path)
    session_drive = session_root.drive if session_root is not None else None
    game_drive = game.drive if game is not None else None
    used_fallback = not game_drive and bool(session_drive)
    target_drive = game_drive or session_drive

    memory_total = memory_available = page_total = page_available = None
    try:
        status = _windows_memory_status()
        memory_total = status["total"]
        memory_available = status["available"]
        page_total = status["page_total"]
        page_available = status["page_available"]
    except Exception:
        unavailable.append("memory")

    game_total = game_free = session_total = session_free = None
    if target_drive:
        try:
            total, free = _windows_disk_space(target_drive)
            if game_drive and target_drive == game_drive:
                game_total, game_free = total, free
            else:
                session_total, session_free = total, free
        except Exception:
            unavailable.append("disk")

    game_rot = _windows_rotational(game_drive) if game_drive else None
    session_rot = _windows_rotational(session_drive) if session_drive and session_drive != game_drive else game_rot
    if (game_drive and game_rot is None) or (session_drive and session_rot is None):
        unavailable.append("drive_type")

    on_ac, battery = None, None
    try:
        on_ac, battery = _windows_power_status()
    except Exception:
        unavailable.append("power")

    scheme = None
    try:
        scheme = _windows_power_scheme()
    except Exception:
        unavailable.append("power_scheme")

    current_mhz = max_mhz = None
    temperature = None
    temperature_source = None
    performance = None
    load_percent = None
    thermal_events = 0
    background: tuple[BackgroundProcess, ...] = ()
    try:
        probe = _windows_powershell_probe(int(getattr(identity, "pid", 0) or 0) if identity else 0)
        current_mhz = probe.get("current_mhz")
        max_mhz = probe.get("max_mhz")
        temperature = probe.get("temperature_c")
        temperature_source = "wmi" if temperature is not None else None
        performance = probe.get("cpu_performance_percent")
        load_percent = probe.get("cpu_load_percent")
        thermal_events = int(probe.get("thermal_events") or 0)
        background = probe.get("background", ())
    except Exception:
        unavailable.append("wmi")
    try:
        hwinfo_temperature = _hwinfo_temperature()
    except Exception:
        hwinfo_temperature = None
    if hwinfo_temperature is not None:
        temperature = hwinfo_temperature
        temperature_source = "hwinfo"

    return EnvironmentSnapshot(
        platform="windows",
        memory_total_bytes=memory_total,
        memory_available_bytes=memory_available,
        pagefile_total_bytes=page_total,
        pagefile_available_bytes=page_available,
        game_drive=game_drive,
        game_drive_total_bytes=game_total,
        game_drive_free_bytes=game_free,
        game_drive_rotational=game_rot,
        session_drive=session_drive,
        session_drive_total_bytes=session_total,
        session_drive_free_bytes=session_free,
        session_drive_rotational=session_rot,
        used_session_drive_for_game=used_fallback,
        on_ac_power=on_ac,
        battery_percent=battery,
        power_scheme=scheme,
        platform_profile=None,
        cpu_temperature_c=temperature,
        cpu_temperature_source=temperature_source,
        cpu_performance_percent=performance,
        cpu_load_percent=load_percent,
        thermal_events=thermal_events,
        cpu_current_mhz=current_mhz,
        cpu_max_mhz=max_mhz,
        cpu_busy_percent=cpu_busy,
        background_processes=background,
        unavailable=tuple(unavailable),
    )


def _windows_memory_status() -> dict[str, int]:
    import ctypes
    from ctypes import wintypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
    kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL
    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("GlobalMemoryStatusEx failed")
    return {
        "total": int(status.ullTotalPhys),
        "available": int(status.ullAvailPhys),
        "page_total": int(status.ullTotalPageFile),
        "page_available": int(status.ullAvailPageFile),
    }


def _windows_disk_space(drive: str) -> tuple[int, int]:
    import ctypes
    from ctypes import wintypes

    free = ctypes.c_ulonglong()
    total = ctypes.c_ulonglong()
    root = drive if drive.endswith("\\") else drive + "\\"
    kernel32 = ctypes.windll.kernel32
    kernel32.GetDiskFreeSpaceExW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.POINTER(ctypes.c_ulonglong),
        ctypes.POINTER(ctypes.c_ulonglong),
        ctypes.c_void_p,
    ]
    kernel32.GetDiskFreeSpaceExW.restype = wintypes.BOOL
    if not kernel32.GetDiskFreeSpaceExW(
        ctypes.c_wchar_p(root),
        ctypes.byref(free),
        ctypes.byref(total),
        None,
    ):
        raise OSError("GetDiskFreeSpaceExW failed")
    return int(total.value), int(free.value)


def _windows_rotational(drive: str) -> bool | None:
    import ctypes

    try:
        from ctypes import wintypes
    except Exception:
        return None

    class STORAGE_PROPERTY_QUERY(ctypes.Structure):
        _fields_ = [("PropertyId", ctypes.c_int), ("QueryType", ctypes.c_int), ("AdditionalParameters", ctypes.c_byte * 1)]

    class STORAGE_DEVICE_SEEK_PENALTY_DESCRIPTOR(ctypes.Structure):
        _fields_ = [
            ("Version", wintypes.DWORD),
            ("Size", wintypes.DWORD),
            ("IncursSeekPenalty", wintypes.BOOLEAN),
        ]

    volume = "\\\\.\\" + drive
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateFileW.argtypes = [
        ctypes.c_wchar_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.DeviceIoControl.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    kernel32.DeviceIoControl.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.CreateFileW(
        ctypes.c_wchar_p(volume), 0, 0x1 | 0x2, None, 3, 0, None
    )
    if not handle or handle == wintypes.HANDLE(-1).value:
        return None
    try:
        query = STORAGE_PROPERTY_QUERY()
        query.PropertyId = 7  # StorageDeviceSeekPenaltyProperty
        query.QueryType = 0
        descriptor = STORAGE_DEVICE_SEEK_PENALTY_DESCRIPTOR()
        descriptor.Version = 1
        descriptor.Size = ctypes.sizeof(descriptor)
        returned = wintypes.DWORD(0)
        control = 0x2D1400  # IOCTL_STORAGE_QUERY_PROPERTY
        ok = kernel32.DeviceIoControl(
            handle,
            control,
            ctypes.byref(query),
            ctypes.sizeof(query),
            ctypes.byref(descriptor),
            ctypes.sizeof(descriptor),
            ctypes.byref(returned),
            None,
        )
        if not ok:
            return None
        return bool(descriptor.IncursSeekPenalty)
    finally:
        kernel32.CloseHandle(handle)


def _windows_power_status() -> tuple[bool | None, int | None]:
    import ctypes
    from ctypes import wintypes

    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", wintypes.BYTE),
            ("BatteryFlag", wintypes.BYTE),
            ("BatteryLifePercent", wintypes.BYTE),
            ("Reserved1", wintypes.BYTE),
            ("BatteryLifeTime", wintypes.DWORD),
            ("BatteryFullLifeTime", wintypes.DWORD),
        ]

    kernel32 = ctypes.windll.kernel32
    kernel32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(SYSTEM_POWER_STATUS)]
    kernel32.GetSystemPowerStatus.restype = wintypes.BOOL
    status = SYSTEM_POWER_STATUS()
    if not kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        raise OSError("GetSystemPowerStatus failed")
    on_ac = None
    if status.ACLineStatus in (0, 1):
        on_ac = bool(status.ACLineStatus)
    battery = int(status.BatteryLifePercent) if status.BatteryLifePercent <= 100 else None
    return on_ac, battery


def _windows_power_scheme() -> str | None:
    try:
        completed = subprocess.run(
            ["powercfg", "/getactivescheme"],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = (completed.stdout or "").strip()
    if not text:
        return None
    match = re.search(r"\(([^)]*)\)\s*$", text)
    return match.group(1).strip() if match else text[:120]


def _windows_process_path(pid: int) -> str | None:
    if pid <= 0:
        return None
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return None
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    process = kernel32.OpenProcess(0x1000, False, pid)
    if not process:
        return None
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(
            process, 0, buffer, ctypes.byref(size)
        ):
            return None
        return buffer.value or None
    finally:
        kernel32.CloseHandle(process)


_WINDOWS_PROBE_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1 CurrentClockSpeed,MaxClockSpeed
$acpi = @(Get-CimInstance -Namespace root/WMI -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction SilentlyContinue | ForEach-Object { $_.CurrentTemperature })
$monitor = @()
foreach ($ns in @('root/LibreHardwareMonitor', 'root/OpenHardwareMonitor')) {
  $monitor += @(Get-CimInstance -Namespace $ns -ClassName Sensor -ErrorAction SilentlyContinue |
    Where-Object { $_.SensorType -eq 'Temperature' } | ForEach-Object { $_.Value })
}
$procs = @(Get-CimInstance Win32_PerfFormattedData_PerfProc_Process |
  Where-Object { $_.Name -notmatch '^(_Total|Idle|System|Memory Compression)$' } |
  Select-Object Name,IDProcess,PercentProcessorTime,WorkingSet)
$perf = Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -ErrorAction SilentlyContinue |
  Where-Object { $_.Name -eq '_Total' } | Select-Object -First 1
$thermalEvents = @(Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='Microsoft-Windows-Kernel-Processor-Power'; StartTime=(Get-Date).AddMinutes(-30)} -ErrorAction SilentlyContinue |
  Where-Object { $_.Id -in 37,38 })
[pscustomobject]@{
  cpu = $cpu; acpi = $acpi; monitor = $monitor; procs = $procs
  perf = @{ time = $perf.PercentProcessorTime; performance = $perf.PercentProcessorPerformance }
  thermal_events = $thermalEvents.Count
} | ConvertTo-Json -Depth 4 -Compress
"""


def _parse_windows_probe_json(text: str, game_pid: int) -> dict[str, Any]:
    """Parse the bounded PowerShell probe; tolerate missing pieces."""

    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    cpu = data.get("cpu") if isinstance(data.get("cpu"), dict) else {}
    current = _as_float(cpu.get("CurrentClockSpeed"))
    maximum = _as_float(cpu.get("MaxClockSpeed"))
    raw_acpi = data.get("acpi", data.get("thermal"))
    temperatures: list[float] = []
    for value in raw_acpi if isinstance(raw_acpi, list) else [raw_acpi]:
        number = _as_float(value)
        if number is not None and number > 1000:
            temperatures.append(number / 10.0 - 273.15)
    raw_monitor = data.get("monitor")
    for value in raw_monitor if isinstance(raw_monitor, list) else [raw_monitor]:
        number = _as_float(value)
        if number is not None and -40.0 <= number <= 150.0:
            temperatures.append(number)
    raw_processes = data.get("procs")
    if isinstance(raw_processes, dict):
        raw_processes = [raw_processes]
    if not isinstance(raw_processes, list):
        raw_processes = []
    processes: list[BackgroundProcess] = []
    for item in raw_processes:
        if not isinstance(item, dict):
            continue
        pid = _as_float(item.get("IDProcess"))
        if pid is not None and game_pid and int(pid) == game_pid:
            continue
        name = str(item.get("Name") or "").strip()[:80]
        if not name:
            continue
        processes.append(
            BackgroundProcess(
                name=name,
                cpu_percent=_as_float(item.get("PercentProcessorTime")),
                memory_bytes=int(_as_float(item.get("WorkingSet")) or 0) or None,
            )
        )
    # Keep both memory-heavy and CPU-heavy processes; a single memory sort
    # would drop a CPU-consuming background app with a small working set.
    by_memory = sorted(
        processes, key=lambda p: (p.memory_bytes or 0), reverse=True
    )[:8]
    by_cpu = sorted(
        processes, key=lambda p: (p.cpu_percent or 0.0), reverse=True
    )[:8]
    merged: list[BackgroundProcess] = []
    seen: set[tuple[str, float | None, int | None]] = set()
    for process in by_memory + by_cpu:
        key = (process.name, process.cpu_percent, process.memory_bytes)
        if key not in seen:
            seen.add(key)
            merged.append(process)
    perf = data.get("perf") if isinstance(data.get("perf"), dict) else {}
    performance = _as_float(perf.get("performance"))
    load = _as_float(perf.get("time"))
    return {
        "current_mhz": current,
        "max_mhz": maximum,
        "temperature_c": max(temperatures) if temperatures else None,
        "cpu_performance_percent": performance,
        "cpu_load_percent": load,
        "thermal_events": int(_as_float(data.get("thermal_events")) or 0),
        "background": tuple(merged[:16]),
    }


def _windows_powershell_probe(game_pid: int) -> dict[str, Any]:
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_PROBE_SCRIPT],
        capture_output=True,
        text=True,
        timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return _parse_windows_probe_json(completed.stdout or "", game_pid)


def _as_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _probe_linux(identity: Any, session_root: Path | None, cpu_busy: float | None) -> EnvironmentSnapshot:
    unavailable: list[str] = []
    game_path = getattr(identity, "executable_path", None) if identity is not None else None
    if not game_path and identity is not None:
        game_path = _linux_process_path(int(getattr(identity, "pid", 0) or 0))
    game = _safe_path(game_path)
    game_drive = _linux_mount_for(game) if game is not None else None
    session_drive = _linux_mount_for(session_root) if session_root is not None else None
    used_fallback = not game_drive and bool(session_drive)
    target = game_drive or session_drive

    memory_total = memory_available = page_total = page_available = None
    try:
        memory_total, memory_available, page_total, page_available = _linux_memory()
    except Exception:
        unavailable.append("memory")

    game_total = game_free = session_total = session_free = None
    game_rot = session_rot = None
    if target is not None:
        try:
            total, free = _linux_disk_space(target)
            if game_drive and target == game_drive:
                game_total, game_free = total, free
            else:
                session_total, session_free = total, free
        except Exception:
            unavailable.append("disk")
    if game_drive is not None:
        game_rot = _linux_rotational(game_drive)
    if session_drive is not None:
        session_rot = _linux_rotational(session_drive)
    if target is not None and (game_rot is None if game_drive else session_rot is None):
        unavailable.append("drive_type")

    on_ac, battery = None, None
    try:
        on_ac, battery = _linux_power()
    except Exception:
        unavailable.append("power")

    profile = None
    try:
        profile = _linux_platform_profile()
    except Exception:
        unavailable.append("platform_profile")

    temperature = None
    try:
        temperature = _linux_temperature()
    except Exception:
        unavailable.append("thermal")

    current_mhz = max_mhz = None
    try:
        current_mhz, max_mhz = _linux_cpu_mhz()
    except Exception:
        unavailable.append("cpu_clock")

    background: tuple[BackgroundProcess, ...] = ()
    try:
        background = _linux_background_processes(
            int(getattr(identity, "pid", 0) or 0) if identity is not None else 0
        )
    except Exception:
        unavailable.append("background")

    return EnvironmentSnapshot(
        platform="linux",
        memory_total_bytes=memory_total,
        memory_available_bytes=memory_available,
        pagefile_total_bytes=page_total,
        pagefile_available_bytes=page_available,
        game_drive=game_drive,
        game_drive_total_bytes=game_total,
        game_drive_free_bytes=game_free,
        game_drive_rotational=game_rot,
        session_drive=session_drive,
        session_drive_total_bytes=session_total,
        session_drive_free_bytes=session_free,
        session_drive_rotational=session_rot,
        used_session_drive_for_game=used_fallback,
        on_ac_power=on_ac,
        battery_percent=battery,
        power_scheme=None,
        platform_profile=profile,
        cpu_temperature_c=temperature,
        cpu_temperature_source=temperature_source,
        cpu_performance_percent=performance,
        cpu_load_percent=load_percent,
        thermal_events=thermal_events,
        cpu_current_mhz=current_mhz,
        cpu_max_mhz=max_mhz,
        cpu_busy_percent=cpu_busy,
        background_processes=background,
        unavailable=tuple(unavailable),
    )


def _linux_process_path(pid: int) -> str | None:
    if pid <= 0:
        return None
    try:
        return os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return None


def _linux_memory() -> tuple[int, int, int | None, int | None]:
    values: dict[str, int] = {}
    with open("/proc/meminfo", encoding="utf-8") as stream:
        for line in stream:
            key, _, rest = line.partition(":")
            numbers = rest.split()
            if numbers:
                try:
                    values[key.strip()] = int(numbers[0]) * 1024
                except ValueError:
                    pass
    total = values.get("MemTotal", 0)
    available = values.get("MemAvailable", values.get("MemFree", 0))
    swap_total = values.get("SwapTotal")
    swap_free = values.get("SwapFree")
    return total, available, swap_total, swap_free


def _linux_mount_for(path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        resolved = path.resolve()
    except OSError:
        return None
    best: tuple[int, str] = (-1, "")
    try:
        with open("/proc/mounts", encoding="utf-8") as stream:
            for line in stream:
                parts = line.split()
                if len(parts) < 2:
                    continue
                mount = parts[1].replace("\\040", " ")
                if str(resolved) == mount or str(resolved).startswith(mount.rstrip("/") + "/"):
                    if len(mount) > best[0]:
                        best = (len(mount), mount)
    except OSError:
        return None
    return best[1] or None


def _linux_disk_space(mount: str) -> tuple[int, int]:
    usage = shutil.disk_usage(mount)
    return int(usage.total), int(usage.free)


def _linux_rotational(mount: str) -> bool | None:
    try:
        with open("/proc/mounts", encoding="utf-8") as stream:
            for line in stream:
                parts = line.split()
                if len(parts) >= 2 and parts[1].replace("\\040", " ") == mount:
                    device = os.path.basename(parts[0])
                    base = re.sub(r"p?\d+$", "", device)
                    path = Path("/sys/block", base, "queue", "rotational")
                    return path.read_text(encoding="utf-8").strip() == "1"
    except OSError:
        pass
    return None


def _linux_power() -> tuple[bool | None, int | None]:
    on_ac = None
    battery = None
    root = Path("/sys/class/power_supply")
    if not root.is_dir():
        return None, None
    for entry in root.iterdir():
        try:
            kind = (entry / "type").read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
        if kind == "mains":
            try:
                online = (entry / "online").read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if online in ("0", "1"):
                on_ac = online == "1"
        elif kind == "battery":
            try:
                capacity = (entry / "capacity").read_text(encoding="utf-8").strip()
                if capacity.isdigit():
                    battery = int(capacity)
            except OSError:
                pass
    return on_ac, battery


def _linux_platform_profile() -> str | None:
    path = Path("/sys/firmware/acpi/platform_profile")
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _linux_temperature() -> float | None:
    temperatures: list[float] = []
    for path in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            temperatures.append(int(path.read_text(encoding="utf-8").strip()) / 1000.0)
        except (OSError, ValueError):
            pass
    return max(temperatures) if temperatures else None


def _linux_cpu_mhz() -> tuple[float | None, float | None]:
    current: list[float] = []
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as stream:
            for line in stream:
                if line.lower().startswith("cpu mhz"):
                    value = _as_float(line.split(":", 1)[1].strip())
                    if value:
                        current.append(value)
    except OSError:
        pass
    maximum = None
    try:
        maximum = int(Path("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq").read_text().strip()) / 1000.0
    except (OSError, ValueError):
        pass
    return (max(current) if current else None), maximum


def _linux_background_processes(game_pid: int) -> tuple[BackgroundProcess, ...]:
    def read_once() -> dict[int, tuple[str, float, int]]:
        rows: dict[int, tuple[str, float, int]] = {}
        ticks = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid == game_pid:
                continue
            try:
                stat = (entry / "stat").read_text(encoding="utf-8")
            except OSError:
                continue
            fields = stat.rsplit(")", 1)
            if len(fields) != 2:
                continue
            name = fields[0].split("(", 1)[-1][:80]
            parts = fields[1].split()
            if len(parts) < 15:
                continue
            try:
                cpu_ticks = float(parts[11]) + float(parts[12])
            except (IndexError, ValueError):
                continue
            try:
                status = (entry / "status").read_text(encoding="utf-8")
                rss = next(
                    int(line.split()[1]) * 1024
                    for line in status.splitlines()
                    if line.startswith("VmRSS:")
                )
            except (OSError, StopIteration, ValueError):
                rss = 0
            rows[pid] = (name, cpu_ticks, rss)
        return rows

    first = read_once()
    time.sleep(0.4)
    second = read_once()
    elapsed = 0.4
    ticks = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    processes: list[BackgroundProcess] = []
    for pid, (name, cpu_ticks, rss) in second.items():
        previous = first.get(pid)
        if previous is None:
            continue
        cpu_delta = max(0.0, cpu_ticks - previous[1])
        percent = cpu_delta / (elapsed * ticks) * 100.0
        processes.append(BackgroundProcess(name=name, cpu_percent=percent, memory_bytes=rss))
    by_memory = sorted(processes, key=lambda p: (p.memory_bytes or 0), reverse=True)[:8]
    by_cpu = sorted(processes, key=lambda p: (p.cpu_percent or 0.0), reverse=True)[:8]
    merged: list[BackgroundProcess] = []
    seen: set[tuple[str, float | None, int | None]] = set()
    for process in by_memory + by_cpu:
        key = (process.name, process.cpu_percent, process.memory_bytes)
        if key not in seen:
            seen.add(key)
            merged.append(process)
    return tuple(merged[:16])


Probe = Callable[[Any, Path | None, float | None], EnvironmentSnapshot]


def collect_environment(
    *,
    identity: Any = None,
    session_root: Path | str | None = None,
    cpu_busy_percent: float | None = None,
    probe: Probe | None = None,
) -> EnvironmentReport:
    """Collect and classify the environment; never raises for probe failures."""

    root = _safe_path(session_root)
    busy = _as_float(cpu_busy_percent)
    if probe is not None:
        snapshot = probe(identity, root, busy)
    elif os.name == "nt":
        try:
            snapshot = _probe_windows(identity, root, busy)
        except Exception:
            snapshot = EnvironmentSnapshot(platform="windows", cpu_busy_percent=busy)
    else:
        try:
            snapshot = _probe_linux(identity, root, busy)
        except Exception:
            snapshot = EnvironmentSnapshot(platform=sys.platform, cpu_busy_percent=busy)
    findings = classify_environment(snapshot)
    return EnvironmentReport(
        findings=findings,
        platform=snapshot.platform,
        collected_at=_now(),
        snapshot=snapshot,
    )
