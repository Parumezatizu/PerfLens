"""Read-only process discovery for the QML preview."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from ctypes import wintypes
from pathlib import PureWindowsPath
from typing import Callable

from .processes import (
    ProcessCandidate, ProcessIdentity, WindowsProcessProvider, display_name_for_executable,
)

_EXCLUDED_REASONS = {"system process", "PerfLens process", "PresentMon process"}
# Match the provider's confident threshold: hidden/background processes without
# a visible or foreground window fall below this and should not clutter the
# game picker. (A visible window outside system directories scores >= 95.)
_MIN_CANDIDATE_SCORE = 50


def _monitor_filling_pids(pids: set[int]) -> set[int]:
    """Best-effort geometry hint, not detection of a game's display mode.

    Use the client area so an ordinary maximized window's frame/title bar
    doesn't count. Both rectangles use the calling thread's Win32 coordinates.
    """

    class MonitorInfo(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD), ("monitor", wintypes.RECT),
            ("work", wintypes.RECT), ("flags", wintypes.DWORD),
        ]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    signatures = {
        "EnumWindows": ([callback_type, wintypes.LPARAM], wintypes.BOOL),
        "GetWindowThreadProcessId": ([wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
        "IsWindowVisible": ([wintypes.HWND], wintypes.BOOL),
        "IsIconic": ([wintypes.HWND], wintypes.BOOL),
        "GetClientRect": ([wintypes.HWND, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL),
        "ClientToScreen": ([wintypes.HWND, ctypes.POINTER(wintypes.POINT)], wintypes.BOOL),
        "MonitorFromWindow": ([wintypes.HWND, wintypes.DWORD], wintypes.HANDLE),
        "GetMonitorInfoW": ([wintypes.HANDLE, ctypes.POINTER(MonitorInfo)], wintypes.BOOL),
    }
    for name, (argtypes, restype) in signatures.items():
        function = getattr(user32, name)
        function.argtypes, function.restype = argtypes, restype

    found: set[int] = set()

    @callback_type
    def visit(hwnd, _lparam):
        pid = wintypes.DWORD()
        if not user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
            return True
        if pid.value not in pids or pid.value in found:
            return True
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        rect, origin = wintypes.RECT(), wintypes.POINT()
        info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
        monitor = user32.MonitorFromWindow(hwnd, 0)  # MONITOR_DEFAULTTONULL
        if (monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info))
                and user32.GetClientRect(hwnd, ctypes.byref(rect))
                and user32.ClientToScreen(hwnd, ctypes.byref(origin))):
            area = info.monitor
            if (origin.x, origin.y, origin.x + rect.right, origin.y + rect.bottom) == (
                area.left, area.top, area.right, area.bottom
            ):
                found.add(pid.value)
        return True

    return found if user32.EnumWindows(visit, 0) else set()


def _ordered_rows(
    candidates: tuple[ProcessCandidate, ...],
    monitor_filling: Callable[[set[int]], set[int]],
) -> list[tuple[ProcessIdentity, str]]:
    own_pid = os.getpid()
    eligible = [
        candidate for candidate in candidates
        if candidate.identity.pid != own_pid
        and candidate.score >= _MIN_CANDIDATE_SCORE
        and _EXCLUDED_REASONS.isdisjoint(candidate.reasons)
    ]
    filling = monitor_filling({c.identity.pid for c in eligible if c.is_visible})
    # Stable partition: all ties retain the provider's score/PID order.
    eligible.sort(key=lambda c: c.identity.pid not in filling)
    rows = []
    for candidate in eligible:
        identity = candidate.identity
        # Follow Tk's friendly-name preference without appending the executable.
        product = display_name_for_executable(identity.executable_path)
        title = " ".join((candidate.window_title or "").split())
        if title.casefold() == identity.name.casefold():
            title = ""
        rows.append((identity, product or title or PureWindowsPath(identity.name).stem))
    return rows


def _read_windows_games() -> list[tuple[ProcessIdentity, str]]:
    # Only show confident, window-backed candidates; hidden helpers and
    # background apps are omitted so the picker stays usable.
    candidates = WindowsProcessProvider().list_candidates(include_low_confidence=False)

    def monitor_filling(pids: set[int]) -> set[int]:
        if not pids:
            return set()
        try:
            return _monitor_filling_pids(pids)
        except (OSError, AttributeError):
            # The provider already returned candidates; ranking is optional.
            return set()

    return _ordered_rows(candidates, monitor_filling)


class GamesBridge:
    """Own the game list model and selection, without controlling capture."""

    def __init__(
        self, read: Callable[[], list[tuple[ProcessIdentity, str]]] | None = None
    ) -> None:
        from PySide6.QtCore import (
            QAbstractListModel, QByteArray, QModelIndex, Property, QRunnable, QThreadPool,
            Qt, Signal, Slot,
        )

        if read is None and sys.platform == "win32":
            read = _read_windows_games

        class _ScanJob(QRunnable):
            def __init__(self, scan, done):
                super().__init__()
                self.scan = scan
                self.done = done

            def run(self) -> None:
                try:
                    rows = self.scan()
                except Exception:
                    logging.getLogger(__name__).exception("Game candidate scan failed")
                    rows = None
                self.done.emit(rows)

        class _Games(QAbstractListModel):
            stateChanged = Signal()
            selectionChanged = Signal()
            _scanDone = Signal(object)
            _row_role = Qt.ItemDataRole.UserRole + 1
            _exe_role = Qt.ItemDataRole.UserRole + 2
            _pid_role = Qt.ItemDataRole.UserRole + 3
            _path_role = Qt.ItemDataRole.UserRole + 4

            def __init__(self) -> None:
                super().__init__()
                self._rows: list[tuple[ProcessIdentity, str]] = []
                self._candidates: list[tuple[ProcessIdentity, str]] = []
                self._query = ""
                self._state = "idle" if read is not None else "unsupported"
                self._selected = -1
                self._pool = QThreadPool(self)
                self._scanDone.connect(self._finish_scan, Qt.ConnectionType.QueuedConnection)

            def roleNames(self):
                return {
                    self._row_role: QByteArray(b"gameLabel"),
                    self._exe_role: QByteArray(b"exeName"),
                    self._pid_role: QByteArray(b"processId"),
                    self._path_role: QByteArray(b"executablePath"),
                }

            def rowCount(self, parent=QModelIndex()) -> int:
                return 0 if parent.isValid() else len(self._rows)

            def data(self, index, role=Qt.ItemDataRole.DisplayRole):
                if not index.isValid() or not 0 <= index.row() < len(self._rows):
                    return None
                identity, label = self._rows[index.row()]
                if role in (self._row_role, Qt.ItemDataRole.DisplayRole):
                    return label
                if role == self._exe_role:
                    return identity.name
                if role == self._pid_role:
                    return identity.pid
                if role == self._path_role:
                    return identity.executable_path or ""
                return None

            state = Property(str, lambda self: self._state, notify=stateChanged)
            can_refresh = Property(bool, lambda self: self._state not in ("unsupported", "loading"),
                                   notify=stateChanged)
            selected_row = Property(int, lambda self: self._selected, notify=selectionChanged)

            @Property(str, notify=stateChanged)
            def status(self) -> str:
                return {
                    "idle": "",
                    "unsupported": "ゲーム候補の自動検出は Windows のみ利用できます。",
                    "loading": "検索中…",
                    "empty": "0件。ゲームを起動してから候補を更新してください。",
                    "error": "取得失敗。候補を更新して再試行してください。",
                    "ready": f"{len(self._rows)}件の候補",
                }[self._state]

            @Property(str, notify=selectionChanged)
            def selected_label(self) -> str:
                return self._rows[self._selected][1] if self._selected >= 0 else ""

            @Property(str, notify=selectionChanged)
            def selected_exe(self) -> str:
                return self._rows[self._selected][0].name if self._selected >= 0 else ""

            @Property(int, notify=selectionChanged)
            def selected_pid(self) -> int:
                return self._rows[self._selected][0].pid if self._selected >= 0 else 0

            @Property(str, notify=selectionChanged)
            def selected_path(self) -> str:
                if self._selected < 0:
                    return ""
                return self._rows[self._selected][0].executable_path or ""

            @Slot(int)
            def select(self, row: int) -> None:
                if self._state == "ready" and 0 <= row < len(self._rows) and row != self._selected:
                    self._selected = row
                    self.selectionChanged.emit()

            @Slot()
            def refresh(self) -> None:
                if not self.can_refresh or read is None:
                    return
                self._candidates = []
                self._state = "loading"
                self._selected = -1
                self._replace_rows([])
                self.selectionChanged.emit()
                self.stateChanged.emit()
                self._pool.start(_ScanJob(read, self._scanDone))

            def _replace_rows(self, rows) -> None:
                if rows or self._rows:
                    self.beginResetModel()
                    self._rows = rows
                    self.endResetModel()

            @Slot(object)
            def _finish_scan(self, rows) -> None:
                self._state = "error" if rows is None else "ready" if rows else "empty"
                self._candidates = rows or []
                self._apply_filter()

            @Slot(str)
            def filterCandidates(self, text: str) -> None:
                query = text.strip().casefold()
                if query != self._query:
                    self._query = query
                    self._apply_filter()

            def _apply_filter(self) -> None:
                # Keep the visible model, keyboard selection and OS hotkey target in sync.
                selected = self._rows[self._selected] if self._selected >= 0 else None
                rows = self._candidates
                if self._query:
                    rows = [
                        (identity, label) for identity, label in rows
                        if self._query in label.casefold() or self._query in identity.name.casefold()
                        or self._query in str(identity.pid)
                    ]
                self._selected = rows.index(selected) if selected in rows else -1
                self._replace_rows(rows)
                self.selectionChanged.emit()
                self.stateChanged.emit()

        self.qobject = _Games()

    @property
    def selected_identity(self) -> ProcessIdentity | None:
        row = self.qobject.selected_row
        return self.qobject._rows[row][0] if row >= 0 else None

    def wait_for_scan(self, timeout_ms: int = 5000) -> bool:
        return self.qobject._pool.waitForDone(timeout_ms)
