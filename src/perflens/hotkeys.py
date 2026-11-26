"""Global hotkey parsing and Windows registration.

The parser is deliberately platform independent so it can be tested on
Linux.  :class:`WindowsHotkeyListener` registers one or more hotkeys on a
dedicated message thread; off Windows ``start`` reports every hotkey as
unregistered instead of raising.
"""

from __future__ import annotations

import ctypes
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012

_MODIFIERS: dict[str, int] = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "alt": MOD_ALT,
    "win": MOD_WIN,
    "windows": MOD_WIN,
    "super": MOD_WIN,
    "meta": MOD_WIN,
}

_MODIFIER_LABELS: tuple[tuple[int, str], ...] = (
    (MOD_CONTROL, "Ctrl"),
    (MOD_SHIFT, "Shift"),
    (MOD_ALT, "Alt"),
    (MOD_WIN, "Win"),
)


def _build_keys() -> dict[str, tuple[int, str, str]]:
    keys: dict[str, tuple[int, str, str]] = {}
    for number in range(1, 25):
        keys[f"f{number}"] = (0x6F + number, f"F{number}", f"f{number}")
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        keys[letter.lower()] = (ord(letter), letter, letter.lower())
    for digit in "0123456789":
        keys[digit] = (ord(digit), digit, digit)
    special = {
        "space": (0x20, "Space"),
        "tab": (0x09, "Tab"),
        "enter": (0x0D, "Enter"),
        "insert": (0x2D, "Insert"),
        "delete": (0x2E, "Delete"),
        "home": (0x24, "Home"),
        "end": (0x23, "End"),
        "pageup": (0x21, "PageUp"),
        "pagedown": (0x22, "PageDown"),
        "left": (0x25, "Left"),
        "right": (0x27, "Right"),
        "up": (0x26, "Up"),
        "down": (0x28, "Down"),
    }
    for token, (vk, display) in special.items():
        keys[token] = (vk, display, token)
    return keys


_KEYS = _build_keys()


class HotkeyError(ValueError):
    """Raised when a hotkey string cannot be parsed."""


@dataclass(frozen=True)
class Hotkey:
    """One parsed global hotkey."""

    modifiers: int
    vk: int
    key_name: str
    key_token: str

    @property
    def label(self) -> str:
        parts = [label for mask, label in _MODIFIER_LABELS if self.modifiers & mask]
        parts.append(self.key_name)
        return " + ".join(parts)

    @property
    def canonical(self) -> str:
        parts = [label.lower() for mask, label in _MODIFIER_LABELS if self.modifiers & mask]
        parts.append(self.key_token)
        return "+".join(parts)


def parse_hotkey(text: str) -> Hotkey:
    """Parse ``Ctrl+Shift+F11`` style text into a :class:`Hotkey`."""

    if not isinstance(text, str):
        raise HotkeyError("ホットキーは文字列で指定してください")
    tokens = [token.strip().lower() for token in text.split("+")]
    if len(tokens) < 2 or any(not token for token in tokens):
        raise HotkeyError("ホットキーは「修飾キー + キー」の形式で指定してください")
    *modifier_tokens, key_token = tokens
    modifiers = 0
    for token in modifier_tokens:
        modifier = _MODIFIERS.get(token)
        if modifier is None:
            raise HotkeyError(f"不明な修飾キーです: {token}")
        modifiers |= modifier
    if not modifiers & (MOD_CONTROL | MOD_ALT | MOD_WIN):
        raise HotkeyError("Ctrl・Alt・Win のいずれかを含めてください")
    key = _KEYS.get(key_token)
    if key is None:
        raise HotkeyError(f"不明なキーです: {key_token}")
    vk, display, canonical = key
    return Hotkey(modifiers=modifiers, vk=vk, key_name=display, key_token=canonical)


class WindowsHotkeyListener:
    """Register hotkeys on a message thread and dispatch their callbacks.

    Registration happens only on Windows; elsewhere every entry is reported
    as unregistered.  Callbacks run on the listener thread, so UI code should
    marshal them to its own event loop.
    """

    def __init__(self) -> None:
        self._entries: dict[int, tuple[Hotkey, Callable[[], None]]] = {}
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._registered: dict[int, bool] = {}
        self._user32: Any = None

    @property
    def registered(self) -> dict[int, bool]:
        return dict(self._registered)

    def add(self, hotkey_id: int, text: str, callback: Callable[[], None]) -> Hotkey:
        """Add a hotkey before :meth:`start`; returns the parsed hotkey."""

        if hotkey_id in self._entries:
            raise ValueError(f"ホットキーIDが重複しています: {hotkey_id}")
        hotkey = parse_hotkey(text)
        self._entries[hotkey_id] = (hotkey, callback)
        return hotkey

    def start(self) -> dict[int, bool]:
        """Try to register every added hotkey; returns id -> registered."""

        self._registered = {hotkey_id: False for hotkey_id in self._entries}
        if os.name != "nt" or self._thread is not None or not self._entries:
            return dict(self._registered)
        try:
            self._user32 = self._bind_user32()
        except (AttributeError, OSError):
            return dict(self._registered)

        self._ready.clear()
        self._registered = {}
        self._thread = threading.Thread(
            target=self._run,
            name="PerfLensHotkeys",
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=1.5)
        if not self._ready.is_set():
            self.stop()
        return dict(self._registered) or {hotkey_id: False for hotkey_id in self._entries}

    def stop(self) -> None:
        """Unregister every hotkey and wait briefly for the thread."""

        thread = self._thread
        if thread is None:
            return
        if self._thread_id is not None and self._user32 is not None:
            try:
                self._user32.PostThreadMessageW(
                    self._thread_id,
                    _WM_QUIT,
                    0,
                    0,
                )
            except (OSError, ctypes.ArgumentError):
                pass
        thread.join(timeout=1.0)
        self._thread = None
        self._thread_id = None
        self._registered = {}
        self._user32 = None

    @staticmethod
    def _bind_user32() -> Any:
        from ctypes import wintypes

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
        user32.PeekMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.PeekMessageW.restype = wintypes.BOOL
        return user32

    def _run(self) -> None:
        from ctypes import wintypes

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

        registered: dict[int, bool] = {}
        try:
            # Create the thread message queue before registering.
            message = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
            for hotkey_id, (hotkey, _callback) in self._entries.items():
                registered[hotkey_id] = bool(
                    user32.RegisterHotKey(
                        None,
                        hotkey_id,
                        hotkey.modifiers | MOD_NOREPEAT,
                        hotkey.vk,
                    )
                )
        except (AttributeError, OSError, ctypes.ArgumentError):
            registered = {hotkey_id: False for hotkey_id in self._entries}
        self._registered = registered
        self._ready.set()
        if not any(registered.values()):
            return

        try:
            message = wintypes.MSG()
            while True:
                result = int(user32.GetMessageW(ctypes.byref(message), None, 0, 0))
                if result <= 0:
                    break
                if message.message == _WM_HOTKEY:
                    entry = self._entries.get(int(message.wParam))
                    if entry is not None:
                        try:
                            entry[1]()
                        except Exception:
                            # A UI callback must not kill the message loop.
                            pass
        except (OSError, ctypes.ArgumentError):
            pass
        finally:
            for hotkey_id, ok in registered.items():
                if ok:
                    try:
                        user32.UnregisterHotKey(None, hotkey_id)
                    except (OSError, ctypes.ArgumentError):
                        pass
