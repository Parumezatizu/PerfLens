"""Read-only process discovery for the QML preview."""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from typing import Callable

from .processes import ProcessCandidate, ProcessIdentity, WindowsProcessProvider

_EXCLUDED_REASONS = {"system process", "PerfLens process", "PresentMon process"}
_REASON_LABELS = {
    "foreground window": "最前面",
    "visible window": "表示中",
    "window title available": "ウィンドウ名あり",
    "executable outside Windows system directory": "システム外の実行ファイル",
    "Windows system directory": "Windowsシステム内",
    "executable path unavailable": "実行ファイルの場所を取得できません",
    "resident/background process": "常駐・バックグラウンド",
}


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
) -> list[tuple[ProcessIdentity, dict[str, str]]]:
    # Preserve the Tk exclusions and keep its low-confidence fallback visible.
    eligible = [
        candidate for candidate in candidates
        if candidate.score >= 0 and _EXCLUDED_REASONS.isdisjoint(candidate.reasons)
    ]
    filling = monitor_filling({c.identity.pid for c in eligible if c.is_visible})
    # Stable partition: all ties retain the provider's score/PID order.
    eligible.sort(key=lambda c: c.identity.pid not in filling)
    rows = []
    for candidate in eligible:
        identity = candidate.identity
        details = []
        if candidate.score < 50:
            details.append("低確信度")
        if identity.pid in filling:
            details.append("画面全体を覆うウィンドウ")
        details.extend(_REASON_LABELS.get(reason, reason) for reason in candidate.reasons)
        rows.append((identity, {
            "label": f"{identity.name}  ·  PID {identity.pid}",
            "title": candidate.window_title or "",
            "detail": "  ·  ".join(details),
        }))
    return rows


def _read_windows_games() -> list[tuple[ProcessIdentity, dict[str, str]]]:
    candidates = WindowsProcessProvider().list_candidates(include_low_confidence=True)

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
        self, read: Callable[[], list[tuple[ProcessIdentity, dict[str, str]]]] | None = None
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

            def __init__(self) -> None:
                super().__init__()
                self._rows: list[tuple[ProcessIdentity, dict[str, str]]] = []
                self._state = "idle" if read is not None else "unsupported"
                self._selected = -1
                self._pool = QThreadPool(self)
                self._scanDone.connect(self._finish_scan, Qt.ConnectionType.QueuedConnection)

            def roleNames(self):
                return {self._row_role: QByteArray(b"game")}

            def rowCount(self, parent=QModelIndex()) -> int:
                return 0 if parent.isValid() else len(self._rows)

            def data(self, index, role=Qt.ItemDataRole.DisplayRole):
                if index.isValid() and 0 <= index.row() < len(self._rows):
                    labels = self._rows[index.row()][1]
                    if role == self._row_role:
                        return labels
                    if role == Qt.ItemDataRole.DisplayRole:
                        return labels["label"]
                return None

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
                return self._rows[self._selected][1]["label"] if self._selected >= 0 else ""

            @Slot(int)
            def select(self, row: int) -> None:
                if self._state == "ready" and 0 <= row < len(self._rows) and row != self._selected:
                    self._selected = row
                    self.selectionChanged.emit()

            @Slot()
            def refresh(self) -> None:
                if not self.can_refresh or read is None:
                    return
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
                self._replace_rows(rows or [])
                self.stateChanged.emit()

        self.qobject = _Games()

    @property
    def selected_identity(self) -> ProcessIdentity | None:
        row = self.qobject.selected_row
        return self.qobject._rows[row][0] if row >= 0 else None

    def wait_for_scan(self, timeout_ms: int = 5000) -> bool:
        return self.qobject._pool.waitForDone(timeout_ms)
