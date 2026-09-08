from __future__ import annotations

from types import SimpleNamespace

import perflens.gui as gui
from perflens.visualization import FrameTimePoint, FrameTimeView, SessionBrowserItem


def test_process_focus_adapter_is_noop_off_windows(monkeypatch) -> None:
    monkeypatch.setattr(gui.os, "name", "posix")

    assert gui._activate_process_window(1234) is False


def test_stop_hotkey_is_not_registered_off_windows(monkeypatch) -> None:
    monkeypatch.setattr(gui.os, "name", "posix")
    hotkey = gui._WindowsStopHotkey(lambda: None)

    assert hotkey.start() is False
    assert hotkey.available is False
    hotkey.stop()


class _FakeCanvas:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    def delete(self, *args: object) -> None:
        self.calls.append(("delete", args, {}))

    def create_text(self, *args: object, **kwargs: object) -> None:
        self.calls.append(("text", args, kwargs))

    def create_line(self, *args: object, **kwargs: object) -> None:
        self.calls.append(("line", args, kwargs))

    def create_oval(self, *args: object, **kwargs: object) -> None:
        self.calls.append(("oval", args, kwargs))

    def winfo_width(self) -> int:
        return 0

    def winfo_height(self) -> int:
        return 0


class _FakeLabel:
    def __init__(self) -> None:
        self.text = ""

    def configure(self, **kwargs: object) -> None:
        self.text = str(kwargs["text"])


def test_frame_time_canvas_draws_only_when_explicitly_called() -> None:
    canvas = _FakeCanvas()
    label = _FakeLabel()
    app = SimpleNamespace(_frame_time_canvas=canvas, _frame_time_summary=label)
    app._draw_frame_time_canvas = lambda target, summary, view: gui.PerfLensApp._draw_frame_time_canvas(
        app, target, summary, view
    )

    gui.PerfLensApp._draw_frame_time_view(app, None)
    assert "ありません" in label.text
    empty_call_count = len(canvas.calls)

    view = FrameTimeView(
        "run:gui",
        (
            FrameTimePoint(0, 0, 16.0, (), False),
            FrameTimePoint(1, 16_000_000, 48.0, ("quality",), True),
        ),
        2,
        False,
        16.0,
        48.0,
        48.0,
    )
    gui.PerfLensApp._draw_frame_time_view(app, view)
    assert len(canvas.calls) > empty_call_count
    assert "2 samples" in label.text and "p95 48.0 ms" in label.text


def test_history_selection_formats_only_manifest_metadata() -> None:
    class _Tree:
        def selection(self):
            return ("run:history",)

    label = _FakeLabel()
    app = SimpleNamespace(
        _history_tree=_Tree(),
        _history_items={
            "run:history": SessionBrowserItem(
                "run:history",
                "analyzed",
                "APEX",
                "1.0",
                None,
                None,
                "machine:1",
                "env:1",
                3,
                True,
                True,
            )
        },
        _history_open_button=None,
        _history_detail=label,
        _history_selected_run_id="run:history",
        _history_request_token=1,
        _history_loading_run_id=None,
    )

    gui.PerfLensApp._on_history_selected(app)

    assert "APEX" in label.text
    assert "Raw あり" in label.text and "Analysis あり" in label.text
    assert "capture.csv" not in label.text


def test_stale_history_worker_result_is_ignored() -> None:
    app = SimpleNamespace(
        _history_loading_run_id="run:a",
        _history_selected_run_id="run:b",
        _history_request_token=2,
    )
    view = FrameTimeView("run:a", (), 0, False, None, None, None)

    gui.PerfLensApp._finish_history_succeeded(app, "run:a", 1, view)

    assert app._history_loading_run_id == "run:a"
