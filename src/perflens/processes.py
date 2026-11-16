"""Process discovery primitives for PerfLens.

The public model and scoring function are platform independent.  The Windows
provider loads Win32 libraries only when it is instantiated on Windows so the
module can also be imported by development and test environments on Linux.
"""

from __future__ import annotations

import ctypes
import platform
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol, runtime_checkable

from ctypes import wintypes


class ProcessDiscoveryError(RuntimeError):
    """Raised when process discovery cannot be performed safely."""


# Directory names that describe packaging layouts rather than the product
# itself.  They are skipped when deriving a human-readable product label from
# an executable path (e.g. ".../Wuthering Waves Game/Client/Binaries/Win64").
_NON_PRODUCT_DIR_NAMES = frozenset({
    "bin", "binaries", "win64", "win32", "x64", "x86", "arm64", "client",
    "game", "games", "usr", "desktop", "program files", "program files (x86)",
    "system32", "windows", "users",
})


def display_name_for_executable(executable_path: str | None) -> str | None:
    """Derive a product-like label from an install path, if one is evident.

    Returns ``None`` when no directory above the executable looks like a
    product name.  This is a display hint only; it never asserts that the
    process is a game.
    """

    if not isinstance(executable_path, str) or not executable_path.strip():
        return None
    text = executable_path.strip().replace("/", "\\")
    parts = [part for part in text.split("\\") if part and part != "."]
    if len(parts) < 2:
        return None
    if ".." in parts:
        # Never derive a product name from a non-canonical path.
        return None
    for depth in range(1, min(6, len(parts))):
        candidate = parts[-(depth + 1)]
        if candidate.endswith(":"):
            break
        if candidate.casefold() in _NON_PRODUCT_DIR_NAMES:
            continue
        if len(candidate) < 3:
            continue
        return candidate
    return None


def format_process_label(
    name: str,
    executable_path: str | None = None,
    window_title: str | None = None,
) -> str:
    """Format a recognizable process label without claiming game identity.

    Prefers the install-directory product name, then the window title, and
    always keeps the executable name so the label stays traceable.
    """

    display = display_name_for_executable(executable_path)
    if display is None and isinstance(window_title, str) and window_title.strip():
        title = " ".join(window_title.split())
        display = title[:48] + ("…" if len(title) > 48 else "")
    return combine_display_label(name, display)


def combine_display_label(application_name: str, display_name: str | None) -> str:
    """Combine a friendly label with the executable name for traceability."""

    if (
        isinstance(display_name, str)
        and display_name.strip()
        and display_name.strip() != application_name
    ):
        return f"{display_name.strip()}（{application_name}）"
    return application_name


@dataclass(frozen=True, slots=True)
class ProcessIdentity:
    """Stable-enough identity data used to validate a discovered process.

    ``started_at`` is preferred over PID alone because Windows can reuse a PID
    after a process exits.  The timestamp and executable path are optional when
    Windows denies access to the corresponding process information.
    """

    pid: int
    name: str
    executable_path: str | None = None
    started_at: datetime | None = None

    def __post_init__(self) -> None:
        """Validate the fields that are required for identity comparisons."""

        if isinstance(self.pid, bool) or not isinstance(self.pid, int) or self.pid <= 0:
            raise ValueError("pid must be a positive integer")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name must be a non-empty string")
        if self.executable_path is not None and not isinstance(self.executable_path, str):
            raise TypeError("executable_path must be a string or None")
        if self.started_at is not None and not isinstance(self.started_at, datetime):
            raise TypeError("started_at must be a datetime or None")


@dataclass(frozen=True, slots=True)
class ProcessCandidate:
    """A process identity enriched with window signals and a heuristic score."""

    identity: ProcessIdentity
    window_title: str | None
    is_visible: bool
    is_foreground: bool
    score: int
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        """Reject malformed candidate values at the API boundary."""

        if not isinstance(self.identity, ProcessIdentity):
            raise TypeError("identity must be a ProcessIdentity")
        if self.window_title is not None and not isinstance(self.window_title, str):
            raise TypeError("window_title must be a string or None")
        if not isinstance(self.is_visible, bool) or not isinstance(self.is_foreground, bool):
            raise TypeError("window visibility flags must be bool values")
        if isinstance(self.score, bool) or not isinstance(self.score, int):
            raise TypeError("score must be an integer")
        if not isinstance(self.reasons, tuple) or not all(
            isinstance(reason, str) for reason in self.reasons
        ):
            raise TypeError("reasons must be a tuple of strings")


@runtime_checkable
class ProcessProvider(Protocol):
    """Interface implemented by process collectors used by PerfLens."""

    def list_candidates(
        self, include_low_confidence: bool = False
    ) -> tuple[ProcessCandidate, ...]:
        """Return process candidates ordered by score and then PID."""

    def validate_identity(self, identity: ProcessIdentity) -> bool:
        """Return whether the supplied identity still refers to the same process."""


_MIN_CONFIDENT_SCORE = 50
_START_TIME_TOLERANCE_SECONDS = 0.5
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TH32CS_SNAPPROCESS = 0x00000002
_ERROR_NO_MORE_FILES = 18
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

_SYSTEM_PROCESS_NAMES = frozenset(
    {
        "idle",
        "system",
        "system idle process",
        "registry",
        "smss",
        "csrss",
        "wininit",
        "services",
        "lsass",
        "svchost",
        "winlogon",
        "dwm",
        "fontdrvhost",
        "conhost",
        "runtimebroker",
        "searchindexer",
        "spoolsv",
        "taskhostw",
    }
)
_RESIDENT_NAME_PARTS = (
    "service",
    "tray",
    "updater",
    "helper",
    "launcher",
    "background",
    "agent",
    "daemon",
    "overlay",
    "resident",
)


def _name_token(value: str) -> str:
    """Return a case-insensitive process-name token without an exe suffix."""

    token = value.strip().casefold()
    if token.endswith(".exe"):
        token = token[:-4]
    return token


def _path_token(value: str) -> str:
    """Normalize common Windows path spelling differences for comparisons."""

    token = value.strip().replace("/", "\\").casefold()
    if token.startswith("\\\\?\\"):
        token = token[4:]
    return token.rstrip("\\")


def _is_windows_system_path(path: str) -> bool:
    """Return whether a path appears to be below a Windows system directory."""

    token = _path_token(path)
    return bool(
        re.match(r"^[a-z]:\\windows(?:\\|$)", token)
        or re.match(r"^\\windows(?:\\|$)", token)
        or re.match(r"^[a-z]:\\winnt(?:\\|$)", token)
    )


def score_process_candidate(
    name: str,
    executable_path: str | None,
    window_title: str | None,
    is_visible: bool,
    is_foreground: bool,
) -> tuple[int, tuple[str, ...]]:
    """Score a process using explainable, platform-independent heuristics.

    The score is only a ranking signal; it does not claim that a process is a
    game.  Visible and foreground windows receive positive signals, while
    operating-system, PerfLens, PresentMon, and common resident-process names
    receive penalties.  A non-system executable path is also a positive signal.
    """

    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a non-empty string")

    score = 10
    reasons: list[str] = []
    name_token = _name_token(name)
    path_token = _path_token(executable_path) if executable_path else ""

    if is_foreground:
        score += 50
        reasons.append("foreground window")
    if is_visible:
        score += 35
        reasons.append("visible window")
    if window_title and window_title.strip():
        score += 10
        reasons.append("window title available")

    if executable_path and not _is_windows_system_path(executable_path):
        score += 15
        reasons.append("executable outside Windows system directory")
    elif executable_path:
        score -= 25
        reasons.append("Windows system directory")
    else:
        reasons.append("executable path unavailable")

    if name_token in _SYSTEM_PROCESS_NAMES:
        score -= 100
        reasons.append("system process")
    if "perflens" in name_token or "perflens" in path_token:
        score -= 90
        reasons.append("PerfLens process")
    if "presentmon" in name_token or "presentmon" in path_token:
        score -= 90
        reasons.append("PresentMon process")
    if any(part in name_token for part in _RESIDENT_NAME_PARTS):
        score -= 35
        reasons.append("resident/background process")

    return score, tuple(reasons)


def _sort_candidates(candidates: list[ProcessCandidate]) -> tuple[ProcessCandidate, ...]:
    """Return candidates ordered by score descending and PID ascending."""

    return tuple(sorted(candidates, key=lambda candidate: (-candidate.score, candidate.identity.pid)))


class _PROCESSENTRY32W(ctypes.Structure):
    """ctypes representation of the Win32 PROCESSENTRY32W structure."""

    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


@dataclass(frozen=True, slots=True)
class _WindowDetails:
    """Best window information observed for a process ID."""

    title: str | None
    is_visible: bool
    is_foreground: bool


@dataclass(frozen=True, slots=True)
class _ProcessRecord:
    """Internal process data collected before scoring."""

    identity: ProcessIdentity
    window: _WindowDetails


def _filetime_to_datetime(filetime: wintypes.FILETIME) -> datetime:
    """Convert a Windows FILETIME value to an aware UTC datetime."""

    ticks = (int(filetime.dwHighDateTime) << 32) | int(filetime.dwLowDateTime)
    unix_seconds = ticks / 10_000_000 - 11_644_473_600
    try:
        return datetime.fromtimestamp(unix_seconds, tz=timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise ProcessDiscoveryError("Windows returned an invalid process start time") from exc


def _datetime_as_utc(value: datetime) -> datetime:
    """Treat naive timestamps as UTC and convert aware timestamps to UTC."""

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _same_start_time(left: datetime, right: datetime) -> bool:
    """Compare process start times while allowing API conversion rounding."""

    difference = abs((_datetime_as_utc(left) - _datetime_as_utc(right)).total_seconds())
    return difference <= _START_TIME_TOLERANCE_SECONDS


def _same_executable_path(left: str, right: str) -> bool:
    """Compare executable paths case-insensitively with slash normalization."""

    return _path_token(left) == _path_token(right)


class WindowsProcessProvider:
    """Discover and score Windows processes using documented Win32 APIs.

    Instantiating this provider on a non-Windows host raises
    :class:`ProcessDiscoveryError`.  Access failures for an individual
    process's executable path or start time are represented as ``None`` and do
    not discard the rest of the process list.
    """

    def __init__(self, *, minimum_score: int = _MIN_CONFIDENT_SCORE) -> None:
        """Create a provider with the score threshold for normal listings."""

        if platform.system() != "Windows":
            raise ProcessDiscoveryError(
                "WindowsProcessProvider is available only on Windows"
            )
        if isinstance(minimum_score, bool) or not isinstance(minimum_score, int):
            raise TypeError("minimum_score must be an integer")
        self._minimum_score = minimum_score
        self._kernel32, self._user32 = self._load_win32_libraries()
        self._configure_win32_signatures()

    @staticmethod
    def _load_win32_libraries() -> tuple[ctypes.CDLL, ctypes.CDLL]:
        """Load Win32 libraries lazily so importing on Linux remains safe."""

        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            user32 = ctypes.WinDLL("user32", use_last_error=True)
        except (AttributeError, OSError) as exc:
            raise ProcessDiscoveryError("Win32 libraries could not be loaded") from exc
        return kernel32, user32

    def _configure_win32_signatures(self) -> None:
        """Set ctypes signatures for the Win32 calls used by the provider."""

        kernel32 = self._kernel32
        user32 = self._user32

        kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.Process32FirstW.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_PROCESSENTRY32W),
        ]
        kernel32.Process32FirstW.restype = wintypes.BOOL
        kernel32.Process32NextW.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_PROCESSENTRY32W),
        ]
        kernel32.Process32NextW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
        ]
        kernel32.GetProcessTimes.restype = wintypes.BOOL

        user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = wintypes.HWND

    @staticmethod
    def _is_invalid_handle(handle: wintypes.HANDLE) -> bool:
        """Return whether a Win32 handle is null or INVALID_HANDLE_VALUE."""

        value = getattr(handle, "value", handle)
        return value in (None, 0, _INVALID_HANDLE_VALUE)

    def _enumerate_process_entries(self) -> list[tuple[int, str]]:
        """Enumerate process IDs and image names from a Toolhelp snapshot."""

        snapshot = self._kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if self._is_invalid_handle(snapshot):
            error = ctypes.get_last_error()
            raise ProcessDiscoveryError(
                f"CreateToolhelp32Snapshot failed (Win32 error {error})"
            )

        entries: list[tuple[int, str]] = []
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            if not self._kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
                error = ctypes.get_last_error()
                if error == _ERROR_NO_MORE_FILES:
                    return entries
                raise ProcessDiscoveryError(
                    f"Process32FirstW failed (Win32 error {error})"
                )

            while True:
                pid = int(entry.th32ProcessID)
                name = str(entry.szExeFile).strip()
                if pid > 0 and name:
                    entries.append((pid, name))
                if self._kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    continue
                error = ctypes.get_last_error()
                if error not in (0, _ERROR_NO_MORE_FILES):
                    raise ProcessDiscoveryError(
                        f"Process32NextW failed (Win32 error {error})"
                    )
                break
        finally:
            self._kernel32.CloseHandle(snapshot)
        return entries

    def _query_process_details(
        self, pid: int
    ) -> tuple[str | None, datetime | None]:
        """Query optional path and creation time for one process ID."""

        handle = self._kernel32.OpenProcess(
            _PROCESS_QUERY_LIMITED_INFORMATION,
            False,
            pid,
        )
        if self._is_invalid_handle(handle):
            return None, None

        executable_path: str | None = None
        started_at: datetime | None = None
        try:
            buffer = ctypes.create_unicode_buffer(32_768)
            length = wintypes.DWORD(len(buffer))
            if self._kernel32.QueryFullProcessImageNameW(
                handle,
                0,
                buffer,
                ctypes.byref(length),
            ):
                executable_path = buffer.value[: length.value]

            creation_time = wintypes.FILETIME()
            exit_time = wintypes.FILETIME()
            kernel_time = wintypes.FILETIME()
            user_time = wintypes.FILETIME()
            if self._kernel32.GetProcessTimes(
                handle,
                ctypes.byref(creation_time),
                ctypes.byref(exit_time),
                ctypes.byref(kernel_time),
                ctypes.byref(user_time),
            ):
                try:
                    started_at = _filetime_to_datetime(creation_time)
                except ProcessDiscoveryError:
                    started_at = None
        finally:
            self._kernel32.CloseHandle(handle)
        return executable_path, started_at

    def _enumerate_windows(self) -> dict[int, _WindowDetails]:
        """Collect the best visible/foreground window details per process."""

        foreground_hwnd = self._user32.GetForegroundWindow()
        foreground_pid: int | None = None
        if foreground_hwnd:
            foreground_pid_value = wintypes.DWORD()
            if self._user32.GetWindowThreadProcessId(
                foreground_hwnd,
                ctypes.byref(foreground_pid_value),
            ):
                foreground_pid = int(foreground_pid_value.value)

        windows: dict[int, _WindowDetails] = {}

        def callback(hwnd: wintypes.HWND, _lparam: wintypes.LPARAM) -> bool:
            pid_value = wintypes.DWORD()
            if not self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_value)):
                return True
            pid = int(pid_value.value)
            if pid <= 0:
                return True

            title_length = int(self._user32.GetWindowTextLengthW(hwnd))
            title: str | None = None
            if title_length > 0:
                title_buffer = ctypes.create_unicode_buffer(title_length + 1)
                written = self._user32.GetWindowTextW(
                    hwnd,
                    title_buffer,
                    len(title_buffer),
                )
                if written > 0:
                    title = title_buffer.value

            details = _WindowDetails(
                title=title,
                is_visible=bool(self._user32.IsWindowVisible(hwnd)),
                is_foreground=pid == foreground_pid,
            )
            previous = windows.get(pid)
            if previous is None or self._window_rank(details) > self._window_rank(previous):
                windows[pid] = details
            return True

        try:
            callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            callback_function = callback_type(callback)
            self._user32.EnumWindows(callback_function, 0)
        except (AttributeError, OSError) as exc:
            raise ProcessDiscoveryError("EnumWindows could not be called") from exc
        return windows

    @staticmethod
    def _window_rank(details: _WindowDetails) -> tuple[int, int, int]:
        """Rank window details so foreground and visible windows win ties."""

        return (
            int(details.is_foreground),
            int(details.is_visible),
            int(bool(details.title)),
        )

    def _current_records(self) -> list[_ProcessRecord]:
        """Collect process identities and best-known window details."""

        windows = self._enumerate_windows()
        records: list[_ProcessRecord] = []
        for pid, name in self._enumerate_process_entries():
            executable_path, started_at = self._query_process_details(pid)
            identity = ProcessIdentity(
                pid=pid,
                name=name,
                executable_path=executable_path,
                started_at=started_at,
            )
            records.append(
                _ProcessRecord(
                    identity=identity,
                    window=windows.get(
                        pid,
                        _WindowDetails(title=None, is_visible=False, is_foreground=False),
                    ),
                )
            )
        return records

    def list_candidates(
        self, include_low_confidence: bool = False
    ) -> tuple[ProcessCandidate, ...]:
        """Return scored Windows processes in descending score order.

        Processes below the configured confidence threshold are omitted unless
        ``include_low_confidence`` is true.  A metadata access failure only
        makes the corresponding identity field ``None``.
        """

        records = self._current_records()
        candidates: list[ProcessCandidate] = []
        for record in records:
            score, reasons = score_process_candidate(
                record.identity.name,
                record.identity.executable_path,
                record.window.title,
                record.window.is_visible,
                record.window.is_foreground,
            )
            candidate = ProcessCandidate(
                identity=record.identity,
                window_title=record.window.title,
                is_visible=record.window.is_visible,
                is_foreground=record.window.is_foreground,
                score=score,
                reasons=reasons,
            )
            if include_low_confidence or score >= self._minimum_score:
                candidates.append(candidate)
        return _sort_candidates(candidates)

    def validate_identity(self, identity: ProcessIdentity) -> bool:
        """Validate PID, name, path, and available start time for one process.

        When Windows denies both optional metadata queries, fall back to a
        PID-plus-image-name check.  This is weaker than path/start-time matching
        but keeps protected or anti-cheat game processes selectable; callers run
        this validation immediately before launching the collector.
        """

        if not isinstance(identity, ProcessIdentity):
            return False
        for pid, name in self._enumerate_process_entries():
            if pid != identity.pid:
                continue
            executable_path, started_at = self._query_process_details(pid)
            if _name_token(name) != _name_token(identity.name):
                return False
            if identity.executable_path is None and identity.started_at is None:
                # Toolhelp still exposes the PID/name for some protected
                # processes even when OpenProcess metadata is unavailable.
                return True
            if identity.executable_path is not None:
                if executable_path is None:
                    return False
                if not _same_executable_path(identity.executable_path, executable_path):
                    return False
            if identity.started_at is not None:
                if started_at is None:
                    return False
                if not _same_start_time(identity.started_at, started_at):
                    return False
            return True
        return False


__all__ = [
    "ProcessCandidate",
    "ProcessDiscoveryError",
    "ProcessIdentity",
    "ProcessProvider",
    "WindowsProcessProvider",
    "combine_display_label",
    "display_name_for_executable",
    "format_process_label",
    "score_process_candidate",
]
