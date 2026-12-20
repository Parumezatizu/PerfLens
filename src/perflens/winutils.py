"""Shared Windows helpers for the desktop UIs (Tkinter and Dear PyGui).

Foreground activation, foreground checks, and the temporary global stop
hotkey are UI-toolkit agnostic: they only post plain callbacks/booleans.
"""

from __future__ import annotations

import ctypes
import os
import threading
from ctypes import wintypes
from typing import Any

from .hotkeys import WindowsHotkeyListener

CAPTURE_FOCUS_SETTLE_MS = 500


class WindowsStopHotkey:
    """Compatibility wrapper for the temporary Ctrl+Shift+F12 stop hotkey.

    The registration itself lives in :class:`perflens.hotkeys.WindowsHotkeyListener`
    so the new Qt Quick frontend can register start and stop hotkeys together.
    """

    _HOTKEY_ID = 0x504C

    def __init__(self, callback: Any) -> None:
        self._listener = WindowsHotkeyListener()
        self._listener.add(self._HOTKEY_ID, "ctrl+shift+f12", callback)
        self._registered = False

    @property
    def available(self) -> bool:
        """Return whether the hotkey was registered for the current capture."""

        return self._registered

    def start(self) -> bool:
        """Try to register ``Ctrl+Shift+F12``; return false if unavailable."""

        if os.name != "nt":
            return False
        self._registered = bool(self._listener.start().get(self._HOTKEY_ID, False))
        return self._registered

    def stop(self) -> None:
        """Unregister the hotkey and wait briefly for its message thread."""

        self._listener.stop()
        self._registered = False


def activate_process_window(pid: int) -> bool:
    """Return focus once to a visible top-level window owned by ``pid``.

    This adapter is deliberately best-effort.  Windows foreground-lock rules,
    exclusive fullscreen games, or anti-cheat software may refuse activation.
    No exception is allowed to affect the capture session.
    """

    if os.name != "nt" or isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
    except (AttributeError, OSError):
        return False

    found: wintypes.HWND | None = None

    def callback(hwnd: wintypes.HWND, _lparam: wintypes.LPARAM) -> bool:
        nonlocal found
        if not user32.IsWindowVisible(hwnd):
            return True
        process_id = wintypes.DWORD()
        if not user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id)):
            return True
        if int(process_id.value) == pid:
            found = hwnd
            return False
        return True

    try:
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        callback_function = callback_type(callback)
        if not user32.EnumWindows(callback_function, 0) or found is None:
            return False
        if user32.IsIconic(found):
            user32.ShowWindow(found, 9)  # SW_RESTORE
        return bool(user32.SetForegroundWindow(found))
    except (AttributeError, OSError, ctypes.ArgumentError):
        return False


def _foreground_process_id() -> int | None:
    """Return the current foreground PID when Win32 makes it available."""

    if os.name != "nt":
        return None
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        process_id = wintypes.DWORD()
        if not user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id)):
            return None
        return int(process_id.value) or None
    except (AttributeError, OSError, ctypes.ArgumentError):
        return None


def foreground_process_id() -> int | None:
    """Return the current foreground PID when Win32 makes it available."""

    return _foreground_process_id()


def query_qpc_ticks() -> int | None:
    """Read the Windows QueryPerformanceCounter value as raw ticks."""

    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.QueryPerformanceCounter.argtypes = [ctypes.POINTER(ctypes.c_longlong)]
        kernel32.QueryPerformanceCounter.restype = wintypes.BOOL
        value = ctypes.c_longlong()
        if not kernel32.QueryPerformanceCounter(ctypes.byref(value)):
            return None
        return int(value.value)
    except (AttributeError, OSError, ctypes.ArgumentError):
        return None


def is_process_foreground(pid: int) -> bool:
    """Return whether ``pid`` owns the current foreground window."""

    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    return _foreground_process_id() == pid


__all__ = [
    "CAPTURE_FOCUS_SETTLE_MS",
    "WindowsStopHotkey",
    "activate_process_window",
    "foreground_process_id",
    "is_process_foreground",
    "query_qpc_ticks",
]
