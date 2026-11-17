"""Unit tests for the DPG dialog helpers.

Dear PyGui is not installed on Linux/CI and the widgets cannot be rendered
headless, so these tests cover only the pure helpers plus the CSV worker's
queue contract (the worker never touches the GUI).
"""

from __future__ import annotations

import builtins
import queue
from datetime import datetime
from pathlib import Path

import pytest

import perflens.presentation as presentation
from perflens import dpg_dialogs


class _FakeApp:
    """Minimal stand-in for DpgApp: an event queue and two GUI methods."""

    def __init__(self) -> None:
        self._events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.status: list[str] = []
        self.errors: list[tuple[str, str]] = []

    def _set_status(self, text: str) -> None:
        self.status.append(text)

    def _show_error(self, title: str, message: str) -> None:
        self.errors.append((title, message))


def test_extension_suffix_normalizes_dialog_filters() -> None:
    assert dpg_dialogs.extension_suffix("*.md") == ".md"
    assert dpg_dialogs.extension_suffix(".csv") == ".csv"
    assert dpg_dialogs.extension_suffix("json") == ".json"
    assert dpg_dialogs.extension_suffix("  *.JSON ") == ".JSON"
    assert dpg_dialogs.extension_suffix(".*") == ".*"
    assert dpg_dialogs.extension_suffix("") == ""
    assert dpg_dialogs.extension_suffix("*") == ""


def test_default_save_name_is_stamped_and_suffixed() -> None:
    now = datetime(2026, 11, 17, 18, 30)
    assert dpg_dialogs.default_save_name("*.md", now=now) == "PerfLens-20261117-1830.md"
    assert dpg_dialogs.default_save_name(".json", now=now) == "PerfLens-20261117-1830.json"
    assert dpg_dialogs.default_save_name("", now=now) == "PerfLens-20261117-1830"
    # A real timestamp is used when none is injected.
    assert dpg_dialogs.default_save_name("*.md").startswith("PerfLens-")


def test_with_extension_only_fills_a_missing_extension() -> None:
    assert dpg_dialogs.with_extension("C:/out/report", "*.md") == "C:/out/report.md"
    assert dpg_dialogs.with_extension("C:\\out\\report", "*.md") == "C:\\out\\report.md"
    # An extension the player typed is kept as-is (no "report.txt.md").
    assert dpg_dialogs.with_extension("C:/out/report.txt", "*.md") == "C:/out/report.txt"
    assert dpg_dialogs.with_extension("C:/out/report.MD", "*.md") == "C:/out/report.MD"
    assert dpg_dialogs.with_extension("report", "") == "report"
    assert dpg_dialogs.with_extension("", "*.md") == ""


def test_picked_path_handles_selection_and_cancel() -> None:
    assert dpg_dialogs.picked_path({"file_path_name": "C:/a/b.csv"}) == "C:/a/b.csv"
    assert dpg_dialogs.picked_path({"file_path_name": "  C:/a/b.csv  "}) == "C:/a/b.csv"
    assert dpg_dialogs.picked_path({"file_path_name": "", "file_name": ""}) is None
    assert dpg_dialogs.picked_path({"file_path_name": "C:/a/b.csv", "cancelled": True}) is None
    assert dpg_dialogs.picked_path({"file_name": "b.csv", "current_path": "C:/a"}) == str(
        Path("C:/a") / "b.csv"
    )
    assert dpg_dialogs.picked_path(None) is None
    assert dpg_dialogs.picked_path("C:/a/b.csv") is None


def test_help_copy_stays_plain_and_short() -> None:
    sections = dpg_dialogs.HELP_SECTIONS
    assert sections
    assert len(sections) <= 25
    text = "".join(body for _kind, body in sections)
    for jargon in ("ETL", "Run", "正規化", "presentmon", "PresentMon"):
        assert jargon not in text
    # The guide has to answer the five things a player actually wonders about.
    for topic in ("計測", "結果", "履歴", "フレーム生成", "場面"):
        assert topic in text
    # Headings are visually distinct from body copy.
    assert any(kind == "heading" for kind, _text in sections)


def test_csv_worker_reports_success_on_the_event_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _FakeApp()
    calls: list[str] = []

    def fake_analyze(path: str) -> tuple[str, str, str]:
        calls.append(path)
        return ("presentation", "capture", "analysis")

    monkeypatch.setattr(presentation, "analyze_capture_file_with_data", fake_analyze)

    dpg_dialogs._analyze_csv_worker(app, "C:/a/b.csv")

    assert calls == ["C:/a/b.csv"]
    assert app._events.get_nowait() == ("csv_done", ("presentation", "capture", "analysis"))
    assert app.status == [] and app.errors == []


def test_csv_worker_reports_failure_on_the_event_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _FakeApp()
    boom = presentation.PresentationError("CSVを解析できません: テスト")

    def failing_analyze(path: str) -> tuple[str, str, str]:
        raise boom

    monkeypatch.setattr(presentation, "analyze_capture_file_with_data", failing_analyze)

    dpg_dialogs._analyze_csv_worker(app, "C:/a/b.csv")

    event, value = app._events.get_nowait()
    assert event == "csv_failed"
    assert value is boom
    assert app.errors == []


def test_dpg_helper_raises_a_japanese_error_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name.startswith("dearpygui"):
            raise ImportError("dearpygui is not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(RuntimeError) as excinfo:
        dpg_dialogs._dpg()
    assert "Dear PyGui" in str(excinfo.value)
    assert "pip install dearpygui" in str(excinfo.value)
