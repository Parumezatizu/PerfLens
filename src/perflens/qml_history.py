"""Saved-Run browsing and comparison for the Qt Quick (pocket) shell.

Run lists come from manifest metadata only. Opening a Run re-analyzes its Raw
CSV in a worker thread; comparison re-analyzes both Runs and uses the
deterministic comparison engine. All work stays off the GUI thread.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from .visualization import ComparisonView, SessionBrowserItem

LOGGER = logging.getLogger(__name__)

# Match the Tk history browser so the pocket UI does not silently drop older
# Runs after 500 entries.
_HISTORY_LIMIT = 10_000

_METRIC_LABELS: dict[str, tuple[str, str]] = {
    "average_fps": ("平均FPS", "FPS"),
    "one_percent_low_fps": ("1% Low", "FPS"),
    "zero_one_percent_low_fps": ("0.1% Low", "FPS"),
    "frame_time_p50_ms": ("50%フレーム時間", "ms"),
    "frame_time_p95_ms": ("95%フレーム時間", "ms"),
    "frame_time_p99_ms": ("99%フレーム時間", "ms"),
    "cpu_busy_average_percent": ("CPU平均", "%"),
    "gpu_busy_average_percent": ("GPU平均", "%"),
    "cpu_busy_average_ms": ("CPU時間", "ms"),
    "gpu_busy_average_ms": ("GPU時間", "ms"),
    "gpu_wait_average_ms": ("GPU待ち", "ms"),
    "frame_count": ("フレーム数", "枚"),
    "stutter_threshold_ms": ("スタッター閾値", "ms"),
}

_HIGHER_IS_BETTER = frozenset({"average_fps", "one_percent_low_fps", "zero_one_percent_low_fps"})
_LOWER_IS_BETTER = frozenset({
    "frame_time_p50_ms",
    "frame_time_p95_ms",
    "frame_time_p99_ms",
    "cpu_busy_average_percent",
    "gpu_busy_average_percent",
    "cpu_busy_average_ms",
    "gpu_busy_average_ms",
    "gpu_wait_average_ms",
    "stutter_threshold_ms",
})


def _format_value(value: int | float | None, unit: str) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    text = f"{number:.1f}" if abs(number) >= 100 else f"{number:.2f}"
    return f"{text} {unit}".strip()


def _delta_text(delta: float | None, unit: str) -> str:
    if delta is None or not math.isfinite(delta):
        return "—"
    sign = "+" if delta > 0 else ""
    text = f"{sign}{delta:.2f}"
    return f"{text} {unit}".strip()


def _tone(key: str, delta: float | None) -> str:
    if delta is None or not math.isfinite(delta) or abs(delta) < 1e-9:
        return "flat"
    if key in _HIGHER_IS_BETTER:
        return "good" if delta > 0 else "bad"
    if key in _LOWER_IS_BETTER:
        return "good" if delta < 0 else "bad"
    return "flat"


def comparison_rows(view: ComparisonView) -> list[dict[str, str]]:
    """Map a deterministic comparison to QML-friendly rows."""

    rows: list[dict[str, str]] = []
    for metric in view.metrics:
        label, unit = _METRIC_LABELS.get(metric.key, (metric.key, metric.unit or ""))
        rows.append({
            "label": label,
            "unit": unit,
            "baseline": _format_value(metric.baseline_value, unit),
            "target": _format_value(metric.target_value, unit),
            "delta": _delta_text(metric.delta, unit),
            "tone": _tone(metric.key, metric.delta),
        })
    return rows


_STATE_LABELS = {
    "complete": "完了",
    "completed": "完了",
    "captured": "計測済み",
    "analyzing": "解析中",
    "failed": "失敗",
    "error": "失敗",
}


def _history_subtitle(item: SessionBrowserItem) -> str:
    from .dpg_history import format_history_date

    date = format_history_date(item.started_at)
    state = (item.state or "").strip()
    label = _STATE_LABELS.get(state.casefold(), state)
    return f"{date} · {label}" if label else date


def _default_browser(
    platform_root: str | Path | None = None,
) -> tuple[tuple[SessionBrowserItem, ...], int]:
    from .artifact_store import FilesystemArtifactStore
    from .session import default_platform_root
    from .visualization import build_session_browser

    store = FilesystemArtifactStore(platform_root or default_platform_root())
    manifests, skipped = store.list_manifests_lenient(limit=_HISTORY_LIMIT)
    items = build_session_browser(manifests)
    ordered = tuple(sorted(
        items,
        key=lambda item: (
            item.started_at.timestamp() if item.started_at is not None else float("-inf"),
            item.run_id,
        ),
        reverse=True,
    ))
    return ordered, skipped


def _default_open(results: Any, run_id: str, platform_root: str | Path | None = None) -> None:
    from .artifact_store import FilesystemArtifactStore
    from .session import default_platform_root

    manifest = FilesystemArtifactStore(platform_root or default_platform_root()).read_manifest(run_id)
    results.load_run(manifest)


def _default_compare(
    run_ids: tuple[str, str], platform_root: str | Path | None = None,
) -> ComparisonView:
    from .artifact_store import FilesystemArtifactStore
    from .comparison import ComparisonInput, DeterministicComparisonEngine
    from .reanalysis import ReanalysisService
    from .session import default_platform_root
    from .visualization import build_comparison_view

    store = FilesystemArtifactStore(platform_root or default_platform_root())
    service = ReanalysisService(store)
    inputs: list[ComparisonInput] = []
    for run_id in run_ids:
        result = service.analyze(run_id)
        inputs.append(ComparisonInput(
            result.manifest.run,
            result.manifest.environment,
            result.manifest.machine,
            result.report,
        ))
    comparison = DeterministicComparisonEngine().compare(inputs[0], inputs[1])
    return build_comparison_view(comparison)


class HistoryBridge:
    """Expose the saved-Run list, opening, and two-Run comparison to QML."""

    def __init__(
        self,
        results: Any,
        *,
        browser_loader: Callable[[], tuple[tuple[SessionBrowserItem, ...], int]] | None = None,
        opener: Callable[[str], None] | None = None,
        comparator: Callable[[tuple[str, str]], ComparisonView] | None = None,
        platform_root: str | Path | None = None,
    ) -> None:
        from PySide6.QtCore import (
            QAbstractListModel,
            QByteArray,
            Property,
            QModelIndex,
            QObject,
            QRunnable,
            QThreadPool,
            Qt,
            Signal,
            Slot,
        )

        results_sink = results
        load_browser = browser_loader or (lambda: _default_browser(platform_root))
        open_run = opener or (
            lambda run_id: _default_open(results_sink, run_id, platform_root)
        )
        compare_runs = comparator or (
            lambda run_ids: _default_compare(run_ids, platform_root)
        )

        class _BrowserJob(QRunnable):
            def __init__(self, loader, done) -> None:
                super().__init__()
                self.loader = loader
                self.done = done

            def run(self) -> None:
                try:
                    items, skipped = self.loader()
                except Exception as exc:
                    LOGGER.exception("History load failed")
                    self.done.emit(None, 0, exc)
                else:
                    self.done.emit(items, skipped, None)

        class _OpenJob(QRunnable):
            def __init__(self, opener, run_id, done) -> None:
                super().__init__()
                self.opener = opener
                self.run_id = run_id
                self.done = done

            def run(self) -> None:
                try:
                    self.opener(self.run_id)
                except Exception as exc:
                    LOGGER.exception("Run open failed")
                    self.done.emit(self.run_id, exc)
                else:
                    self.done.emit(self.run_id, None)

        class _CompareJob(QRunnable):
            def __init__(self, comparator, run_ids, done) -> None:
                super().__init__()
                self.comparator = comparator
                self.run_ids = run_ids
                self.done = done

            def run(self) -> None:
                try:
                    view = self.comparator(self.run_ids)
                except Exception as exc:
                    LOGGER.exception("Comparison failed")
                    self.done.emit(None, exc)
                else:
                    self.done.emit(view, None)

        class _Rows(QAbstractListModel):
            _LABEL = int(Qt.ItemDataRole.UserRole) + 1
            _SUBTITLE = int(Qt.ItemDataRole.UserRole) + 2
            _SELECTED = int(Qt.ItemDataRole.UserRole) + 3
            _RUN_ID = int(Qt.ItemDataRole.UserRole) + 4
            _CAN_OPEN = int(Qt.ItemDataRole.UserRole) + 5

            def __init__(self) -> None:
                super().__init__()
                self._items: list[dict[str, Any]] = []

            def roleNames(self):
                return {
                    self._LABEL: QByteArray(b"label"),
                    self._SUBTITLE: QByteArray(b"detail"),
                    self._SELECTED: QByteArray(b"picked"),
                    self._RUN_ID: QByteArray(b"runId"),
                    self._CAN_OPEN: QByteArray(b"canOpen"),
                }

            def rowCount(self, parent=QModelIndex()) -> int:
                return 0 if parent.isValid() else len(self._items)

            def data(self, index, role=Qt.ItemDataRole.DisplayRole):
                if not index.isValid() or not (0 <= index.row() < len(self._items)):
                    return None
                item = self._items[index.row()]
                if role in (self._LABEL, Qt.ItemDataRole.DisplayRole):
                    return item["label"]
                if role == self._SUBTITLE:
                    return item["detail"]
                if role == self._SELECTED:
                    return item["selected"]
                if role == self._RUN_ID:
                    return item["run_id"]
                if role == self._CAN_OPEN:
                    return item["can_open"]
                return None

            def set_items(self, items: list[dict[str, Any]]) -> None:
                self.beginResetModel()
                self._items = items
                self.endResetModel()

            def set_selected(self, row: int, selected: bool) -> None:
                if 0 <= row < len(self._items):
                    self._items[row]["selected"] = selected
                    index = self.index(row, 0)
                    self.dataChanged.emit(index, index, [self._SELECTED])

            def items(self) -> list[dict[str, Any]]:
                return self._items

        class _Bridge(QObject):
            stateChanged = Signal()
            comparisonChanged = Signal()
            opened = Signal()
            _browserDone = Signal(object, int, object)
            _openDone = Signal(str, object)
            _compareDone = Signal(object, object)

            def __init__(self) -> None:
                super().__init__()
                self._status = ""
                self._browser_status = ""
                self._skipped = 0
                self._busy = False
                self._comparison_visible = False
                self._comparison_compatible = False
                self._comparison_title = ""
                self._comparison_verdict = ""
                self._comparison_warnings = ""
                self._comparison_rows: list[dict[str, str]] = []
                self._pool = QThreadPool(self)
                self._rows = _Rows()
                self._browserDone.connect(self._finish_browser, Qt.ConnectionType.QueuedConnection)
                self._openDone.connect(self._finish_open, Qt.ConnectionType.QueuedConnection)
                self._compareDone.connect(self._finish_compare, Qt.ConnectionType.QueuedConnection)

            @Property(str, notify=stateChanged)
            def status(self) -> str:
                return self._status

            @Property(str, notify=stateChanged)
            def statusMessage(self) -> str:
                # The view already shows the count and localised empty state.
                return "" if self._status == self._browser_status and not self._skipped else self._status

            @Property(bool, notify=stateChanged)
            def busy(self) -> bool:
                return self._busy

            @Property(int, notify=stateChanged)
            def count(self) -> int:
                return self._rows.rowCount()

            @Property(int, notify=stateChanged)
            def selectedCount(self) -> int:
                return sum(1 for item in self._rows.items() if item["selected"])

            @Property(bool, notify=stateChanged)
            def canCompare(self) -> bool:
                return not self._busy and self.selectedCount == 2

            @Property(bool, notify=comparisonChanged)
            def comparisonVisible(self) -> bool:
                return self._comparison_visible

            @Property(bool, notify=comparisonChanged)
            def comparisonCompatible(self) -> bool:
                return self._comparison_compatible

            @Property(str, notify=comparisonChanged)
            def comparisonTitle(self) -> str:
                return self._comparison_title

            @Property(str, notify=comparisonChanged)
            def comparisonVerdict(self) -> str:
                return self._comparison_verdict

            @Property(str, notify=comparisonChanged)
            def comparisonWarnings(self) -> str:
                return self._comparison_warnings

            @Property("QVariantList", notify=comparisonChanged)
            def comparisonRows(self):
                return self._comparison_rows

            @Property(QObject, constant=True)
            def model(self):
                return self._rows

            def _set_status(self, status: str) -> None:
                if status != self._status:
                    self._status = status
                    self.stateChanged.emit()

            def _clear_comparison(self) -> None:
                if not self._comparison_visible and not self._comparison_rows:
                    return
                self._comparison_visible = False
                self._comparison_compatible = False
                self._comparison_title = ""
                self._comparison_verdict = ""
                self._comparison_warnings = ""
                self._comparison_rows = []
                self.comparisonChanged.emit()

            @Slot()
            def refresh(self) -> None:
                if self._busy:
                    return
                self._busy = True
                self._set_status("履歴を読み込んでいます…")
                self._rows.set_items([])
                self._clear_comparison()
                self.stateChanged.emit()
                self._pool.start(_BrowserJob(load_browser, self._browserDone))

            @Slot(object, int, object)
            def _finish_browser(self, items: object, skipped: int, error: object) -> None:
                self._busy = False
                if error is not None:
                    self._rows.set_items([])
                    self._set_status(f"履歴を読み込めません: {error}")
                    self.stateChanged.emit()
                    return
                rows = [
                    {
                        "run_id": item.run_id,
                        "label": item.application_name,
                        "detail": _history_subtitle(item),
                        "selected": False,
                        "can_open": bool(item.has_raw_capture),
                    }
                    for item in (items or ())
                ]
                self._rows.set_items(rows)
                self._skipped = skipped
                suffix = f"（読めない項目 {skipped}件）" if skipped else ""
                self._browser_status = f"{len(rows)}件の履歴{suffix}" if rows or skipped else "履歴はまだありません"
                self._set_status(self._browser_status)
                self.stateChanged.emit()

            @Slot(int)
            def toggle(self, row: int) -> None:
                items = self._rows.items()
                if self._busy or not (0 <= row < len(items)):
                    return
                item = items[row]
                if not item["can_open"]:
                    self._set_status("Rawデータが無いRunは比較できません。")
                    return
                if item["selected"]:
                    self._rows.set_selected(row, False)
                else:
                    if sum(1 for other in items if other["selected"]) >= 2:
                        self._set_status("比較できるのは2件までです。")
                        return
                    self._rows.set_selected(row, True)
                self._set_status(self._browser_status)
                self._clear_comparison()
                self.stateChanged.emit()

            @Slot(int)
            def open(self, row: int) -> None:
                items = self._rows.items()
                if self._busy or not (0 <= row < len(items)):
                    return
                item = items[row]
                if not item["can_open"]:
                    self._set_status("Rawデータが無いため開けません。")
                    return
                self._busy = True
                self._set_status("Runを読み込んでいます…")
                self.stateChanged.emit()
                self._pool.start(_OpenJob(open_run, item["run_id"], self._openDone))

            @Slot(str, object)
            def _finish_open(self, run_id: str, error: object) -> None:
                self._busy = False
                if error is not None:
                    self._set_status(f"Runを開けません: {error}")
                else:
                    self._set_status("")
                    self.opened.emit()
                self.stateChanged.emit()

            @Slot()
            def compare(self) -> None:
                if not self.canCompare:
                    return
                ids = tuple(item["run_id"] for item in self._rows.items() if item["selected"])
                if len(ids) != 2:
                    return
                self._busy = True
                self._set_status("2件のRunを比較しています…")
                self.stateChanged.emit()
                self._pool.start(_CompareJob(compare_runs, (ids[0], ids[1]), self._compareDone))

            @Slot()
            def dismissComparison(self) -> None:
                self._clear_comparison()
                self.stateChanged.emit()

            @Slot(object, object)
            def _finish_compare(self, view: object, error: object) -> None:
                self._busy = False
                if error is not None or view is None:
                    self._set_status(f"比較できません: {error}")
                    self.stateChanged.emit()
                    return
                from .dpg_history import comparison_verdict_text, comparison_warning_text

                rows_by_id = {item["run_id"]: item for item in self._rows.items()}

                def display(run_id: str) -> str:
                    row = rows_by_id.get(run_id)
                    if row is None:
                        return run_id
                    # Same-game Runs need the date to tell them apart.
                    date = str(row.get("detail", "")).split(" · ", 1)[0]
                    return f"{row['label']} ({date})" if date else row["label"]

                self._comparison_title = (
                    f"{display(view.baseline_run_id)} と {display(view.target_run_id)}"
                )
                self._comparison_compatible = bool(view.compatible)
                self._comparison_verdict = comparison_verdict_text(view.compatible)
                self._comparison_warnings = "\n".join(
                    comparison_warning_text(warning) for warning in view.warnings
                )
                self._comparison_rows = comparison_rows(view)
                self._comparison_visible = True
                self._set_status(self._browser_status)
                self.stateChanged.emit()
                self.comparisonChanged.emit()

            def wait_for_work(self, timeout_ms: int = 15000) -> bool:
                return self._pool.waitForDone(timeout_ms)

        self._impl = _Bridge()

    @property
    def qobject(self) -> Any:
        return self._impl

    def wait_for_work(self, timeout_ms: int = 15000) -> bool:
        return self._impl.wait_for_work(timeout_ms)
