"""Console-independent stop request for the currently held PresentMon child."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Callable, Protocol


_HWND_MESSAGE = -3
_WM_QUIT = 0x0012
_MAX_WINDOWS = 64


class PresentMonStopAdapter(Protocol):
    """Request graceful child shutdown, returning false when unavailable."""

    def request_stop(self, process: object) -> bool:
        ...


def _load_user32() -> object:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowExW.argtypes = [
        wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
    ]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.PostMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]
    user32.PostMessageW.restype = wintypes.BOOL
    return user32


class WindowsPresentMonStopAdapter:
    """Post upstream's quit message only to this live Popen child's window.

    PresentMon v2.5.1 uses a message-only window even without a console. Its
    main loop handles WM_QUIT by stopping its trace and draining output. Window
    names alone cannot identify our child, so each candidate requires its PID
    to match the still-live process whose handle the collector retains.
    """

    def __init__(self, *, user32_loader: Callable[[], object] | None = None) -> None:
        self._user32_loader = user32_loader or _load_user32

    def request_stop(self, process: object) -> bool:
        try:
            pid = getattr(process, "pid", None)
            if isinstance(pid, bool) or not isinstance(pid, int) or not 0 < pid <= 0xFFFFFFFF:
                return False
            if process.poll() is not None:  # type: ignore[attr-defined]
                return False
            user32 = self._user32_loader()
            previous = None
            seen: set[int] = set()
            for _ in range(_MAX_WINDOWS):
                window = user32.FindWindowExW(  # type: ignore[attr-defined]
                    _HWND_MESSAGE, previous, "PresentMon", "PresentMonWnd",
                )
                if not window or window in seen:
                    return False
                seen.add(window)
                previous = window
                window_pid = wintypes.DWORD()
                thread_id = user32.GetWindowThreadProcessId(  # type: ignore[attr-defined]
                    window, ctypes.byref(window_pid),
                )
                if not thread_id or window_pid.value != pid:
                    continue
                # Recheck before posting: an exited child must not be targeted
                # through a window/PID that Windows may have reused.
                if process.poll() is not None:  # type: ignore[attr-defined]
                    return False
                return bool(user32.PostMessageW(window, _WM_QUIT, 0, 0))  # type: ignore[attr-defined]
        except (AttributeError, OSError, TypeError, ValueError, ctypes.ArgumentError):
            # Startup readiness, desktop isolation and UIPI can make the
            # window route unavailable. The collector retains its signal path.
            return False
        return False
