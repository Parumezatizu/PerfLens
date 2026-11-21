from __future__ import annotations

import inspect
import queue
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import perflens.gui as gui
from perflens.comparison import ComparisonWarning, MetricComparison
from perflens.visualization import ComparisonView, FrameTimePoint, FrameTimeView, SessionBrowserItem


def test_gui_methods_declare_self() -> None:
    """Tkinter のメソッドは self を受け取る。self 抜けは呼び出し時に TypeError になる。"""

    for name, member in vars(gui.PerfLensApp).items():
        if isinstance(member, (staticmethod, classmethod)) or not inspect.isfunction(member):
            continue
        parameters = list(inspect.signature(member).parameters)
        assert parameters, f"PerfLensApp.{name} has no parameters"
        assert parameters[0] == "self", f"PerfLensApp.{name} is missing self"


def test_process_focus_adapter_is_noop_off_windows(monkeypatch) -> None:
    monkeypatch.setattr(gui.os, "name", "posix")

    assert gui._activate_process_window(1234) is False


def test_stop_hotkey_is_not_registered_off_windows(monkeypatch) -> None:
    monkeypatch.setattr(gui.os, "name", "posix")
    hotkey = gui._WindowsStopHotkey(lambda: None)

    assert hotkey.start() is False
    assert hotkey.available is False
    hotkey.stop()


def test_etl_summary_shows_confirmed_loss_and_source_artifact_reference() -> None:
    outcome = SimpleNamespace(
        status="analyzed",
        reason_code=None,
        source_etl_artifact_id="artifact:wpr:source-1",
        candidates=(),
        input_quality=(),
        limitation_codes=("candidate_only", "loss_detected"),
    )

    summary = gui._etl_analysis_summary(outcome)

    assert "loss 損失あり" in summary
    assert "artifact:wpr:source-1" in summary


def test_etl_summary_handles_unrepresentably_large_event_times() -> None:
    candidate = SimpleNamespace(
        start_rel_ns=10**1000,
        stop_rel_ns=10**1000,
        category="unknown",
        analyzer_category="unknown",
        confidence="low",
        analyzer_confidence="low",
        product_confidence="unknown",
        evidence_codes=(),
        withheld=(),
    )
    outcome = SimpleNamespace(
        status="analyzed",
        reason_code=None,
        source_etl_artifact_id=None,
        candidates=(candidate,),
        input_quality=(),
        limitation_codes=("candidate_only",),
    )

    summary = gui._etl_analysis_summary(outcome)

    assert "時刻不明" in summary


def test_etl_summary_separates_product_confidence_from_analyzer_hypothesis() -> None:
    candidate = SimpleNamespace(
        start_rel_ns=1_000_000_000,
        stop_rel_ns=2_000_000_000,
        category="unknown",
        analyzer_category="A",
        confidence="high",
        analyzer_confidence="high",
        product_confidence="unknown",
        evidence_codes=("thread_one_lcpu",),
        withheld=(SimpleNamespace(category="A", reason_code="negative_evidence_incomplete"),),
    )
    outcome = SimpleNamespace(
        status="analyzed",
        reason_code=None,
        source_etl_artifact_id=None,
        candidates=(candidate,),
        input_quality=(),
        limitation_codes=("candidate_only", "input_quality_incomplete"),
    )

    summary = gui._etl_analysis_summary(outcome)

    assert "製品分類確信度 不明（分類保留）" in summary
    assert "解析器出力の確信度 高" in summary
    assert "未提示の分類: A" in summary


def test_save_summary_json_uses_raw_free_export_and_protects_local_roots(monkeypatch, tmp_path: Path) -> None:
    selected = tmp_path / "summary.json"
    calls: dict[str, object] = {}

    class _FileDialog:
        def asksaveasfilename(self, **kwargs):
            calls["dialog"] = kwargs
            return str(selected)

    class _MessageBox:
        def showerror(self, title, message):
            calls["error"] = (title, message)

        def showinfo(self, title, message):
            calls["info"] = (title, message)

    def fake_build(result, **kwargs):
        calls["reanalysis"] = result
        calls["event_kwargs"] = kwargs
        return {"raw": {"raw_bytes_embedded": False}}

    def fake_write(path, payload, *, protected_roots):
        calls["write"] = (path, payload, tuple(protected_roots))
        return Path(path)

    monkeypatch.setattr(gui, "build_run_export", fake_build)
    monkeypatch.setattr(gui, "write_json_export", fake_write)
    reanalysis = object()
    session_directory = tmp_path / "sessions" / "session-1"
    app = SimpleNamespace(
        _last_result=SimpleNamespace(
            platform_reanalysis=reanalysis,
            paths=SimpleNamespace(session_id="session-1", directory=session_directory),
        ),
        _filedialog=_FileDialog(),
        _messagebox=_MessageBox(),
        _tk=SimpleNamespace(TclError=RuntimeError),
        root=object(),
        _session_root=tmp_path / "sessions",
        _set_status=lambda value: calls.__setitem__("status", value),
        _result_output=SimpleNamespace(configure=lambda **kwargs: calls.__setitem__("output", kwargs)),
    )

    gui.PerfLensApp._save_summary_json(app)

    assert calls["reanalysis"] is reanalysis
    assert calls["write"][0] == str(selected)
    assert tmp_path / "sessions" in calls["write"][2]
    assert calls["write"][2][-1] == session_directory
    assert "概要JSONを保存しました" in calls["status"]


def test_save_summary_json_refuses_v0_only_result_without_opening_dialog() -> None:
    calls: list[tuple[str, str]] = []

    class _MessageBox:
        def showinfo(self, title, message):
            calls.append((title, message))

    app = SimpleNamespace(
        _last_result=SimpleNamespace(platform_reanalysis=None),
        _messagebox=_MessageBox(),
    )

    gui.PerfLensApp._save_summary_json(app)

    assert calls and "Platform解析結果がない" in calls[0][1]


def test_save_current_ai_prompt_reuses_session_prompt_and_protects_session_root(
    monkeypatch, tmp_path: Path
) -> None:
    selected = tmp_path / "prompt.md"
    prompt_path = tmp_path / "sessions" / "session-1" / "ai_analysis_prompt.md"
    prompt_path.parent.mkdir(parents=True)
    prompt_path.write_text("# PerfLens\n## 結論\nテスト\n", encoding="utf-8")
    calls: dict[str, object] = {}

    class _FileDialog:
        def asksaveasfilename(self, **kwargs):
            calls["dialog"] = kwargs
            return str(selected)

    class _MessageBox:
        def showerror(self, title, message):
            calls["error"] = (title, message)

        def showinfo(self, title, message):
            calls["info"] = (title, message)

    def fake_write(path, text, *, protected_roots):
        calls["write"] = (path, text, tuple(protected_roots))
        return Path(path)

    monkeypatch.setattr(gui, "write_text_export", fake_write)
    session_directory = prompt_path.parent
    app = SimpleNamespace(
        _last_result=SimpleNamespace(
            paths=SimpleNamespace(
                session_id="session-1",
                ai_prompt_path=prompt_path,
                directory=session_directory,
            )
        ),
        _filedialog=_FileDialog(),
        _messagebox=_MessageBox(),
        _tk=SimpleNamespace(TclError=RuntimeError),
        root=object(),
        _session_root=tmp_path / "sessions",
        _set_status=lambda value: calls.__setitem__("status", value),
        _result_output_base_text="結果",
        _result_output=SimpleNamespace(configure=lambda **kwargs: calls.__setitem__("output", kwargs)),
    )

    gui.PerfLensApp._save_ai_prompt(app)

    assert calls["write"][0] == str(selected)
    assert calls["write"][1] == "# PerfLens\n## 結論\nテスト\n"
    assert session_directory in calls["write"][2]
    assert "AI分析文を保存しました" in calls["status"]


def test_save_current_ai_prompt_requires_result_without_opening_dialog() -> None:
    calls: list[tuple[str, str]] = []

    class _MessageBox:
        def showinfo(self, title, message):
            calls.append((title, message))

    app = SimpleNamespace(_last_result=None, _messagebox=_MessageBox())

    gui.PerfLensApp._save_ai_prompt(app)

    assert calls and "計測結果がない" in calls[0][1]


def test_history_manifest_loader_rebuilds_once_then_uses_catalog(monkeypatch, tmp_path: Path) -> None:
    manifest = object()
    calls: dict[str, object] = {"store_list": 0, "rebuild": 0, "catalog_list": 0}

    class _Store:
        def __init__(self, root):
            calls["root"] = root

        def list_manifests_lenient(self, limit=1000):
            calls["store_list"] += 1
            return (manifest,), 0

        def count_run_directories(self):
            return 1

    class _Catalog:
        def __init__(self, path):
            calls["catalog_path"] = path
            self.rebuilt = False

        def rebuild(self, manifests):
            calls["rebuild"] += 1
            self.rebuilt = True
            calls["rebuilt"] = tuple(manifests)

        def list_manifests(self, limit=10000):
            calls["catalog_list"] += 1
            return (manifest,) if self.rebuilt else ()

        def count_runs(self):
            return 1 if self.rebuilt else 0

    monkeypatch.setattr(gui, "default_platform_root", lambda: tmp_path / "platform")
    monkeypatch.setattr(gui, "FilesystemArtifactStore", _Store)
    monkeypatch.setattr(gui, "SQLiteCatalog", _Catalog)
    app = SimpleNamespace(
        _history_catalog=None,
        _history_catalog_ready=False,
        _history_skipped_count=0,
        _history_store=None,
        _platform_store=lambda: _Store(tmp_path / "platform"),
    )

    assert gui.PerfLensApp._load_history_manifests(app) == (manifest,)
    assert gui.PerfLensApp._load_history_manifests(app) == (manifest,)
    assert calls["store_list"] == 1
    assert calls["rebuild"] == 1
    assert calls["catalog_list"] == 2


def test_save_comparison_json_uses_validated_view_and_protects_managed_roots(
    monkeypatch, tmp_path: Path
) -> None:
    selected = tmp_path / "comparison.json"
    calls: dict[str, object] = {}

    class _FileDialog:
        def asksaveasfilename(self, **kwargs):
            calls["dialog"] = kwargs
            return str(selected)

    class _MessageBox:
        def showerror(self, title, message):
            calls["error"] = (title, message)

        def showinfo(self, title, message):
            calls["info"] = (title, message)

    view = ComparisonView(
        "run:baseline",
        "run:target",
        True,
        (MetricComparison("average_fps", "fps", "run", "1", 60.0, 72.0, 12.0, 0.2, (), ()),),
        (),
    )

    def fake_build(value):
        calls["view"] = value
        return {"raw": {"raw_bytes_embedded": False}}

    def fake_write(path, payload, *, protected_roots):
        calls["write"] = (path, payload, tuple(protected_roots))
        return Path(path)

    monkeypatch.setattr(gui, "build_comparison_export", fake_build)
    monkeypatch.setattr(gui, "write_json_export", fake_write)
    app = SimpleNamespace(
        _comparison_view=view,
        _filedialog=_FileDialog(),
        _messagebox=_MessageBox(),
        _tk=SimpleNamespace(TclError=RuntimeError),
        root=object(),
        _session_root=tmp_path / "sessions",
        _set_status=lambda value: calls.__setitem__("status", value),
        _comparison_detail_base_text="comparison details",
        _comparison_detail=SimpleNamespace(configure=lambda **kwargs: calls.__setitem__("detail", kwargs)),
    )

    gui.PerfLensApp._save_comparison_json(app)

    assert calls["view"] is view
    assert calls["write"][0] == str(selected)
    assert tmp_path / "sessions" in calls["write"][2]
    assert "比較JSONを保存しました" in calls["status"]


def test_history_run_json_uses_worker_result_and_protects_managed_roots(
    monkeypatch, tmp_path: Path
) -> None:
    selected = tmp_path / "run.json"
    calls: dict[str, object] = {}

    class _FileDialog:
        def asksaveasfilename(self, **kwargs):
            calls["dialog"] = kwargs
            return str(selected)

    class _MessageBox:
        def showerror(self, title, message):
            calls["error"] = (title, message)

        def showinfo(self, title, message):
            calls["info"] = (title, message)

    reanalysis = object()

    def fake_build(value, **kwargs):
        calls["reanalysis"] = value
        calls["event_kwargs"] = kwargs
        return {"raw": {"raw_bytes_embedded": False}}

    def fake_write(path, payload, *, protected_roots):
        calls["write"] = (path, payload, tuple(protected_roots))
        return Path(path)

    monkeypatch.setattr(gui, "build_run_export", fake_build)
    monkeypatch.setattr(gui, "write_json_export", fake_write)
    status = SimpleNamespace(configure=lambda **kwargs: calls.__setitem__("history_status", kwargs))
    app = SimpleNamespace(
        _history_reanalysis=reanalysis,
        _filedialog=_FileDialog(),
        _messagebox=_MessageBox(),
        _tk=SimpleNamespace(TclError=RuntimeError),
        root=object(),
        _session_root=tmp_path / "sessions",
        _history_status=status,
        _set_status=lambda value: calls.__setitem__("status", value),
    )

    gui.PerfLensApp._save_history_run_json(app)

    assert calls["reanalysis"] is reanalysis
    assert calls["event_kwargs"] == {"episode_facts": None, "gameplay_facts": None}
    assert calls["write"][0] == str(selected)
    assert tmp_path / "sessions" in calls["write"][2]
    assert "Run JSONを保存しました" in calls["status"]


def test_history_ai_prompt_uses_retained_reanalysis_without_raw_access(monkeypatch) -> None:
    calls: dict[str, object] = {}

    class _Root:
        def clipboard_clear(self):
            calls["cleared"] = True

        def clipboard_append(self, value):
            calls["prompt"] = value

    class _MessageBox:
        def showerror(self, title, message):
            calls["error"] = (title, message)

        def showinfo(self, title, message):
            calls["info"] = (title, message)

    reanalysis = object()
    monkeypatch.setattr(gui, "generate_reanalysis_ai_prompt", lambda value, **kwargs: calls.__setitem__("input", (value, kwargs)) or "# prompt")
    app = SimpleNamespace(
        _history_reanalysis=reanalysis,
        root=_Root(),
        _messagebox=_MessageBox(),
        _tk=SimpleNamespace(TclError=RuntimeError),
        _set_status=lambda value: calls.__setitem__("status", value),
    )

    gui.PerfLensApp._copy_history_ai_prompt(app)

    assert calls["input"][0] is reanalysis
    assert calls["input"][1] == {"gameplay": None, "episodes": None}
    assert calls["cleared"] is True
    assert calls["prompt"] == "# prompt"
    assert "AI分析文をクリップボードへコピーしました" in calls["status"]
    assert "error" not in calls


def test_history_ai_prompt_save_uses_retained_reanalysis_and_text_writer(
    monkeypatch, tmp_path: Path
) -> None:
    selected = tmp_path / "prompt.md"
    calls: dict[str, object] = {}

    class _FileDialog:
        def asksaveasfilename(self, **kwargs):
            calls["dialog"] = kwargs
            return str(selected)

    class _MessageBox:
        def showerror(self, title, message):
            calls["error"] = (title, message)

        def showinfo(self, title, message):
            calls["info"] = (title, message)

    reanalysis = object()

    def fake_prompt(value, **kwargs):
        calls["reanalysis"] = value
        calls["event_kwargs"] = kwargs
        return "# prompt"

    def fake_write(path, text, *, protected_roots):
        calls["write"] = (path, text, tuple(protected_roots))
        return Path(path)

    monkeypatch.setattr(gui, "generate_reanalysis_ai_prompt", fake_prompt)
    monkeypatch.setattr(gui, "write_text_export", fake_write)
    status = SimpleNamespace(configure=lambda **kwargs: calls.__setitem__("history_status", kwargs))
    app = SimpleNamespace(
        _history_reanalysis=reanalysis,
        _filedialog=_FileDialog(),
        _messagebox=_MessageBox(),
        _tk=SimpleNamespace(TclError=RuntimeError),
        root=object(),
        _session_root=tmp_path / "sessions",
        _history_status=status,
        _set_status=lambda value: calls.__setitem__("status", value),
    )

    gui.PerfLensApp._save_history_ai_prompt(app)

    assert calls["reanalysis"] is reanalysis
    assert calls["write"][0] == str(selected)
    assert calls["write"][1] == "# prompt"
    assert tmp_path / "sessions" in calls["write"][2]
    assert "AI分析文を保存しました" in calls["status"]


def test_history_ai_prompt_save_requires_current_reanalysis() -> None:
    calls: dict[str, object] = {}

    class _FileDialog:
        def asksaveasfilename(self, **kwargs):
            raise AssertionError("再解析結果がない場合は保存ダイアログを開かない")

    class _MessageBox:
        def showinfo(self, title, message):
            calls["info"] = (title, message)

        def showerror(self, title, message):
            calls["error"] = (title, message)

    app = SimpleNamespace(
        _history_reanalysis=None,
        _filedialog=_FileDialog(),
        _messagebox=_MessageBox(),
        _tk=SimpleNamespace(TclError=RuntimeError),
        root=object(),
    )

    gui.PerfLensApp._save_history_ai_prompt(app)

    assert "info" in calls
    assert "error" not in calls


def test_history_run_reanalysis_enables_export_only_after_success() -> None:
    class _Tree:
        def get_children(self):
            return ()

    class _Widget:
        def __init__(self):
            self.calls = []

        def configure(self, **kwargs):
            self.calls.append(kwargs)

    item = SessionBrowserItem(
        "run:history", "analyzed", "APEX", "1.0", None, None, "machine:1", "env:1", 1, True, True
    )
    export_button = _Widget()
    ai_save_button = _Widget()
    app = SimpleNamespace(
        _history_loading_run_id="run:history",
        _history_loading_run_ids=("run:history",),
        _history_selected_run_id="run:history",
        _history_selected_run_ids=("run:history",),
        _history_request_token=1,
        _history_window=object(),
        _history_tree=_Tree(),
        _history_items={"run:history": item},
        _history_open_button=None,
        _history_export_button=export_button,
        _history_ai_prompt_button=None,
        _history_ai_prompt_save_button=ai_save_button,
        _history_compare_button=None,
        _history_status=_Widget(),
        _history_detail=_Widget(),
        _history_frame_time_canvas=None,
        _history_frame_time_summary=None,
    )
    reanalysis = object()

    gui.PerfLensApp._finish_history_succeeded(
        app,
        "run:history",
        1,
        FrameTimeView("run:history", (), 0, False, None, None, None),
        reanalysis,
    )

    assert app._history_reanalysis is reanalysis
    assert export_button.calls[-1] == {"state": "normal"}
    assert ai_save_button.calls[-1] == {"state": "normal"}


def test_history_worker_event_accepts_legacy_and_etl_payloads(monkeypatch) -> None:
    class _FakeReanalysis:
        pass

    class _FakeEtlOutcome:
        pass

    class _Root:
        def after(self, _delay, _callback):
            return "poll-id"

    events = [
        ("history_succeeded", ("run:old", 1, FrameTimeView("run:old", (), 0, False, None, None, None))),
        (
            "history_succeeded",
            ("run:new", 2, FrameTimeView("run:new", (), 0, False, None, None, None), _FakeReanalysis()),
        ),
        (
            "history_succeeded",
            (
                "run:etl",
                3,
                FrameTimeView("run:etl", (), 0, False, None, None, None),
                _FakeReanalysis(),
                _FakeEtlOutcome(),
            ),
        ),
    ]
    calls = []
    app = SimpleNamespace(
        _worker_events=queue.Queue(),
        root=_Root(),
        _tk=SimpleNamespace(TclError=RuntimeError),
        _worker_poll_after_id=None,
        _history_request_token=3,
        _history_etl_cancel_event=None,
        _poll_worker_events=lambda: None,
        _dispatch_worker_event=lambda event, value: gui.PerfLensApp._dispatch_worker_event(
            app, event, value
        ),
        _finish_failed=lambda value: calls.append(("failed", value)),
        _finish_history_succeeded=lambda *args: calls.append(args),
        _finish_history_failed=lambda *args: calls.append(("failed", *args)),
    )
    for event in events:
        app._worker_events.put(event)
    monkeypatch.setattr(gui, "ReanalysisResult", _FakeReanalysis)
    monkeypatch.setattr(gui, "EtlAnalysisOutcome", _FakeEtlOutcome)

    gui.PerfLensApp._poll_worker_events(app)

    assert len(calls) == 3
    assert calls[0][0:3] == ("run:old", 1, events[0][1][2])
    assert calls[0][3] is None
    assert calls[1][0:3] == ("run:new", 2, events[1][1][2])
    assert isinstance(calls[1][3], _FakeReanalysis)
    assert calls[2][0:3] == ("run:etl", 3, events[2][1][2])
    assert isinstance(calls[2][3], _FakeReanalysis)
    assert isinstance(calls[2][4], _FakeEtlOutcome)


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
        _history_compare_button=None,
        _history_detail=label,
        _history_selected_run_id="run:history",
        _history_selected_run_ids=(),
        _history_request_token=1,
        _history_loading_run_id=None,
        _history_loading_run_ids=None,
        _comparison_window=None,
        _history_etl_cancel_event=None,
    )
    app._cancel_history_etl_request = lambda: gui.PerfLensApp._cancel_history_etl_request(app)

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


def test_stale_history_comparison_result_is_ignored() -> None:
    app = SimpleNamespace(
        _history_loading_run_ids=("run:a", "run:b"),
        _history_selected_run_ids=("run:c", "run:d"),
        _history_request_token=2,
        _comparison_view="current",
    )
    view = ComparisonView("run:a", "run:b", True, (), ())

    gui.PerfLensApp._finish_history_comparison_succeeded(app, ("run:a", "run:b"), 1, view)

    assert app._history_loading_run_ids == ("run:a", "run:b")
    assert app._comparison_view == "current"


def test_comparison_pair_uses_old_run_as_baseline_deterministically() -> None:
    old = SessionBrowserItem(
        "run:old", "analyzed", "APEX", None, datetime(2026, 1, 1, tzinfo=timezone.utc), None,
        None, None, 1, True, True,
    )
    new = SessionBrowserItem(
        "run:new", "analyzed", "APEX", None, datetime(2026, 1, 2, tzinfo=timezone.utc), None,
        None, None, 1, True, True,
    )

    assert gui.PerfLensApp._comparison_run_ids((new, old)) == ("run:old", "run:new")


def test_history_date_parser_accepts_day_bounds() -> None:
    start = gui.PerfLensApp._parse_history_date("2026-09-08")
    end = gui.PerfLensApp._parse_history_date("2026-09-08", end_of_day=True)

    assert start is not None and end is not None
    assert start.tzinfo is not None and end > start
    assert start.strftime("%Y-%m-%d") == "2026-09-08"


def test_history_date_parser_rejects_invalid_text() -> None:
    import pytest

    with pytest.raises(ValueError):
        gui.PerfLensApp._parse_history_date("2026/09/08")


def test_stale_history_comparison_failure_is_ignored() -> None:
    app = SimpleNamespace(
        _history_loading_run_ids=("run:a", "run:b"),
        _history_selected_run_ids=("run:c", "run:d"),
        _history_request_token=2,
    )

    gui.PerfLensApp._finish_history_comparison_failed(
        app, ("run:a", "run:b"), 1, RuntimeError("old failure")
    )

    assert app._history_loading_run_ids == ("run:a", "run:b")


def test_history_comparison_worker_reanalyzes_both_runs_before_comparing(monkeypatch) -> None:
    class _Queue:
        def __init__(self) -> None:
            self.events = []

        def put(self, item) -> None:
            self.events.append(item)

    class _Service:
        def __init__(self, store) -> None:
            self.store = store

        def analyze(self, run_id):
            return SimpleNamespace(
                manifest=SimpleNamespace(
                    run=SimpleNamespace(run_id=run_id),
                    environment=f"env:{run_id}",
                    machine=f"machine:{run_id}",
                ),
                report=f"report:{run_id}",
            )

    class _Engine:
        def compare(self, baseline, target):
            assert baseline.run.run_id == "run:a"
            assert target.run.run_id == "run:b"
            assert baseline.report == "report:run:a"
            assert target.report == "report:run:b"
            return object()

    queue = _Queue()
    view = ComparisonView("run:a", "run:b", True, (), ())
    monkeypatch.setattr(gui, "FilesystemArtifactStore", lambda root: object())
    monkeypatch.setattr(gui, "default_platform_root", lambda: "platform")
    monkeypatch.setattr(gui, "ReanalysisService", _Service)
    monkeypatch.setattr(gui, "DeterministicComparisonEngine", _Engine)
    monkeypatch.setattr(gui, "build_comparison_view", lambda result: view)

    gui.PerfLensApp._load_history_comparison(
        SimpleNamespace(_worker_events=queue, _platform_store=lambda: object()),
        ("run:a", "run:b"),
        7,
    )

    assert queue.events == [("history_comparison_succeeded", (("run:a", "run:b"), 7, view))]


def test_history_comparison_worker_reports_one_run_failure(monkeypatch) -> None:
    class _Queue:
        def __init__(self) -> None:
            self.events = []

        def put(self, item) -> None:
            self.events.append(item)

    class _Service:
        def __init__(self, store) -> None:
            pass

        def analyze(self, run_id):
            if run_id == "run:b":
                raise RuntimeError("raw artifact unavailable")
            return SimpleNamespace(
                manifest=SimpleNamespace(run=SimpleNamespace(run_id=run_id), environment=None, machine=None),
                report=f"report:{run_id}",
            )

    queue = _Queue()
    monkeypatch.setattr(gui, "FilesystemArtifactStore", lambda root: object())
    monkeypatch.setattr(gui, "default_platform_root", lambda: "platform")
    monkeypatch.setattr(gui, "ReanalysisService", _Service)

    gui.PerfLensApp._load_history_comparison(
        SimpleNamespace(_worker_events=queue, _platform_store=lambda: object()),
        ("run:a", "run:b"),
        9,
    )

    event, payload = queue.events[0]
    assert event == "history_comparison_failed"
    assert payload[0:2] == (("run:a", "run:b"), 9)
    assert "raw artifact unavailable" in str(payload[2])


def test_open_csv_file_hands_the_selected_path_to_the_worker(monkeypatch, tmp_path: Path) -> None:
    selected = tmp_path / "capture.csv"
    selected.write_text("x", encoding="utf-8")
    calls: dict[str, object] = {}

    class _FileDialog:
        def askopenfilename(self, **kwargs):
            calls["dialog"] = kwargs
            return str(selected)

    app = SimpleNamespace(
        _state="selecting",
        _filedialog=_FileDialog(),
        _tk=SimpleNamespace(TclError=RuntimeError),
        root=object(),
        _start_csv_analysis=lambda path: calls.__setitem__("path", path),
    )

    gui.PerfLensApp._open_csv_file(app)

    assert calls["path"] == selected
    assert "CSV" in str(calls["dialog"])


def test_save_report_markdown_writes_the_presentation(monkeypatch, tmp_path: Path) -> None:
    selected = tmp_path / "report.md"
    calls: dict[str, object] = {}

    class _FileDialog:
        def asksaveasfilename(self, **kwargs):
            calls["dialog"] = kwargs
            return str(selected)

    class _MessageBox:
        def showerror(self, title, message):
            calls["error"] = (title, message)

    class _Presentation:
        def to_markdown(self):
            return "# PerfLens 解析レポート\n"

    app = SimpleNamespace(
        _last_presentation=_Presentation(),
        _filedialog=_FileDialog(),
        _messagebox=_MessageBox(),
        _tk=SimpleNamespace(TclError=RuntimeError),
        root=object(),
        _session_root=tmp_path / "sessions",
        _set_status=lambda value: calls.__setitem__("status", value),
    )
    monkeypatch.setattr(gui, "default_platform_root", lambda: tmp_path / "platform")

    gui.PerfLensApp._save_report_markdown(app)

    assert selected.read_text(encoding="utf-8").startswith("# PerfLens")
    assert "レポートを保存しました" in str(calls["status"])


def test_dispatch_worker_event_routes_presentation_results() -> None:
    from perflens.presentation import build_demo_presentation

    calls: dict[str, object] = {}
    app = SimpleNamespace(
        _finish_presentation=lambda value: calls.__setitem__("presentation", value),
        _finish_failed=lambda value: calls.__setitem__("failed", value),
    )
    presentation = build_demo_presentation()

    gui.PerfLensApp._dispatch_worker_event(app, "presentation_succeeded", presentation)

    assert calls["presentation"] is presentation
    assert "failed" not in calls


def test_dispatch_worker_event_rejects_unknown_results() -> None:
    calls: dict[str, object] = {}
    app = SimpleNamespace(
        _finish_presentation=lambda value: calls.__setitem__("presentation", value),
        _finish_failed=lambda value: calls.__setitem__("failed", value),
    )

    gui.PerfLensApp._dispatch_worker_event(app, "unknown", object())

    assert "failed" in calls


def test_frame_generation_result_note_only_when_on() -> None:
    assert gui._frame_generation_result_note({"frame_generation": "on"}) is not None
    assert "生成フレーム" in (gui._frame_generation_result_note({"frame_generation": "on"}) or "")
    assert gui._frame_generation_result_note({"frame_generation": "off"}) is None
    assert gui._frame_generation_result_note({"frame_generation": "unknown"}) is None
    assert gui._frame_generation_result_note({}) is None
    assert gui._frame_generation_result_note(None) is None
    assert gui._frame_generation_result_note("on") is None


def test_save_report_markdown_refuses_to_overwrite_its_source(monkeypatch, tmp_path: Path) -> None:
    source = tmp_path / "capture.csv"
    source.write_text("FrameTime,ProcessID\n16,1\n", encoding="utf-8")
    calls: dict[str, object] = {}

    class _FileDialog:
        def asksaveasfilename(self, **kwargs):
            return str(source)

    class _MessageBox:
        def showerror(self, title, message):
            calls["error"] = (title, message)

    class _Presentation:
        path = source

        def to_markdown(self):
            return "# PerfLens 解析レポート\n"

    app = SimpleNamespace(
        _last_presentation=_Presentation(),
        _filedialog=_FileDialog(),
        _messagebox=_MessageBox(),
        _tk=SimpleNamespace(TclError=RuntimeError),
        root=object(),
        _session_root=tmp_path / "sessions",
        _set_status=lambda value: calls.__setitem__("status", value),
    )
    monkeypatch.setattr(gui, "default_platform_root", lambda: tmp_path / "platform")

    gui.PerfLensApp._save_report_markdown(app)

    assert "error" in calls
    assert source.read_text(encoding="utf-8") == "FrameTime,ProcessID\n16,1\n"


def test_mirror_answer_writes_a_readable_file_not_a_directory(tmp_path: Path) -> None:
    from perflens.artifact_store import FilesystemArtifactStore
    from perflens.events import EventAnswer, current_timestamp, read_answers

    store = FilesystemArtifactStore(tmp_path / "platform")
    answer = EventAnswer("ep-000001-0001", "loading", current_timestamp())
    app = SimpleNamespace(
        _last_result=SimpleNamespace(
            platform_manifest=SimpleNamespace(run=SimpleNamespace(run_id="run:mirror"))
        ),
        _platform_store=lambda: store,
        _set_status=lambda value: None,
    )

    gui.PerfLensApp._mirror_answer_to_run_dir(app, answer)

    target = store.answers_path("run:mirror")
    assert target.is_file()
    assert read_answers(target.parent) == (answer,)


def test_csv_import_save_switches_later_answers_to_the_run(tmp_path: Path) -> None:
    from perflens import events as events_module
    from perflens.artifact_store import FilesystemArtifactStore, RunManifest
    from perflens.domain import Environment, Machine, Run

    from datetime import datetime, timezone

    store = FilesystemArtifactStore(tmp_path / "platform")
    started = datetime(2026, 11, 17, tzinfo=timezone.utc)
    run = Run("run:csv", state="analyzed", started_at=started, ended_at=started,
              environment_id="env:1", machine_id="m:1", collector_id="c",
              schema_version="1", artifact_ids=())
    manifest = RunManifest("2", run, (), Environment("env:1", "g", "1"),
                           Machine("m:1", "windows", "c", "g", 1, "o", "1"))

    saved = {}

    class _Button:
        def configure(self, **kwargs):
            saved.update(kwargs)

    app = SimpleNamespace(
        _csv_import_running=True,
        _save_as_run_button=_Button(),
        _history_catalog_ready=False,
        _set_status=lambda value: None,
        _platform_store=lambda: store,
        _carry_event_answers_to_run=lambda run_id: gui.PerfLensApp._carry_event_answers_to_run(app, run_id),
        _result_output_base_text="",
        _result_output=SimpleNamespace(configure=lambda **kwargs: None),
        _history_window=None,
        _event_state={"episodes": (), "answers": [
            events_module.EventAnswer("ep-1", "loading", events_module.current_timestamp()),
        ], "dismissed": False},
    )

    gui.PerfLensApp._finish_csv_import(app, manifest)

    state = app._event_state
    assert state["answers_dir"] == store.answers_path("run:csv").parent
    assert (store.answers_path("run:csv")).is_file()


def test_setup_event_state_ignores_answers_from_other_extraction(tmp_path: Path) -> None:
    from perflens.events import EventAnswer, current_timestamp, write_answer, write_extraction_context

    write_extraction_context(tmp_path, 30.0)
    write_answer(tmp_path, EventAnswer("ep-1", "loading", current_timestamp()))

    from perflens.models import CaptureData, DetectedColumns, FrameSample
    samples = tuple(FrameSample(index, 16.6, index * 0.016) for index in range(300))
    columns = DetectedColumns(frame_time="FrameTime", frame_time_unit="milliseconds")
    capture = CaptureData(tmp_path / "capture.csv", columns, samples)

    app = SimpleNamespace(
        _event_state=None,
        _event_question_frame=None,
        _event_gameplay_frame=None,
        _set_status=lambda value: None,
        _refresh_event_cards=lambda: gui.PerfLensApp._refresh_event_cards(app),
    )
    gui.PerfLensApp._setup_event_state(app, capture, 60.0, tmp_path)

    assert app._event_state["answers"] == []
    assert "再回答" in (app._event_state["load_note"] or "")


def test_count_up_texts_end_on_exact_display() -> None:
    from perflens.gui import _count_up_texts, _ease_out_cubic, _pulse_dots

    assert _ease_out_cubic(0.0) == 0.0
    assert _ease_out_cubic(1.0) == 1.0
    assert 0.0 < _ease_out_cubic(0.5) < 1.0

    frames = _count_up_texts(133)
    assert frames[-1] == "133"
    assert all(frame.isdigit() or frame == "0" for frame in frames)
    assert _count_up_texts(21.02)[-1] == "21.0"
    assert _count_up_texts(None) == ("--",)
    assert _count_up_texts(float("nan")) == ("--",)
    assert _count_up_texts(True) == ("--",)

    assert _pulse_dots(0) == "."
    assert _pulse_dots(2) == "..."
    assert _pulse_dots(3) == "."
