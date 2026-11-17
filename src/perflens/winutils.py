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

CAPTURE_FOCUS_SETTLE_MS = 500


class WindowsStopHotkey:
    """Register a temporary stop hotkey without touching Tk off-thread.

    ``RegisterHotKey`` delivers a message to this helper thread.  The helper
    only places an event on the application's queue; all Tk operations still
    happen in the main thread.  The hotkey exists only during an active
    capture, so PerfLens does not monitor keyboard input outside that period.
    """

    _MOD_CONTROL = 0x0002
    _MOD_SHIFT = 0x0004
    _MOD_NOREPEAT = 0x4000
    _VK_F12 = 0x7B
    _WM_HOTKEY = 0x0312
    _WM_QUIT = 0x0012
    _HOTKEY_ID = 0x504C

    def __init__(self, callback: Any) -> None:
        self._callback = callback
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._registered = False
        self._user32: Any = None

    @property
    def available(self) -> bool:
        """Return whether the hotkey was registered for the current capture."""

        return self._registered

    def start(self) -> bool:
        """Try to register ``Ctrl+Shift+F12``; return false if unavailable."""

        if os.name != "nt" or self._thread is not None:
            return False
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.RegisterHotKey.argtypes = [
                wintypes.HWND,
                ctypes.c_int,
                wintypes.UINT,
                wintypes.UINT,
            ]
            user32.RegisterHotKey.restype = wintypes.BOOL
            user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.UnregisterHotKey.restype = wintypes.BOOL
            user32.GetMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG),
                wintypes.HWND,
                wintypes.UINT,
                wintypes.UINT,
            ]
            user32.GetMessageW.restype = ctypes.c_int
            user32.PostThreadMessageW.argtypes = [
                wintypes.DWORD,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            ]
            user32.PostThreadMessageW.restype = wintypes.BOOL
            self._user32 = user32
        except (AttributeError, OSError):
            self._user32 = None
            return False

        self._ready.clear()
        self._registered = False
        self._thread = threading.Thread(
            target=self._run,
            name="PerfLensStopHotkey",
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=1.0)
        return self._registered

    def stop(self) -> None:
        """Unregister the hotkey and wait briefly for its message thread."""

        thread = self._thread
        if thread is None:
            return
        if self._thread_id is not None and self._user32 is not None:
            try:
                self._user32.PostThreadMessageW(
                    self._thread_id,
                    self._WM_QUIT,
                    0,
                    0,
                )
            except (OSError, ctypes.ArgumentError):
                pass
        thread.join(timeout=1.0)
        self._thread = None
        self._thread_id = None
        self._registered = False

    def _run(self) -> None:
        user32 = self._user32
        if user32 is None:
            self._ready.set()
            return
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentThreadId.argtypes = []
            kernel32.GetCurrentThreadId.restype = wintypes.DWORD
            self._thread_id = int(kernel32.GetCurrentThreadId())
        except (AttributeError, OSError):
            self._ready.set()
            return

        try:
            user32.PeekMessageW = getattr(user32, "PeekMessageW")
            user32.PeekMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG),
                wintypes.HWND,
                wintypes.UINT,
                wintypes.UINT,
                wintypes.UINT,
            ]
            user32.PeekMessageW.restype = wintypes.BOOL
            message = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
            self._registered = bool(
                user32.RegisterHotKey(
                    None,
                    self._HOTKEY_ID,
                    self._MOD_CONTROL | self._MOD_SHIFT | self._MOD_NOREPEAT,
                    self._VK_F12,
                )
            )
        except (AttributeError, OSError, ctypes.ArgumentError):
            self._registered = False
        self._ready.set()
        if not self._registered:
            return

        try:
            message = wintypes.MSG()
            while True:
                result = int(user32.GetMessageW(ctypes.byref(message), None, 0, 0))
                if result <= 0:
                    break
                if message.message == self._WM_HOTKEY:
                    self._callback()
        except (OSError, ctypes.ArgumentError):
            pass
        finally:
            try:
                user32.UnregisterHotKey(None, self._HOTKEY_ID)
            except (OSError, ctypes.ArgumentError):
                pass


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


def is_process_foreground(pid: int) -> bool:
    """Return whether ``pid`` owns the current foreground window."""

    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    return _foreground_process_id() == pid




__all__ = [
    "CAPTURE_FOCUS_SETTLE_MS",
    "WindowsStopHotkey",
    "activate_process_window",
    "is_process_foreground",
]
