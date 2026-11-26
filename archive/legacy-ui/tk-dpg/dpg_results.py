"""Results screen for the Dear PyGui frontend (friendly, game-first copy).

One renderer serves live captures, CSV imports, demos, and history runs
through a shared :class:`ResultView`.  Event questions, gameplay stats, the
chart, AI handoffs, and exports all build on ``events.py`` primitives.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .ai_export import AiAnalysisPromptBuilder, AiPromptError, generate_reanalysis_ai_prompt
from .analysis import AnalysisPipeline
from .automation import write_text_export
from .diagnostics import BottleneckAnalyzer, detect_frame_generation_alternation
from .events import (
    EventAnswer,
    EventAnswersError,
    compute_gameplay_performance,
    current_timestamp,
    engine_stutter_threshold_ms,
    episodes_to_json,
    extract_stall_episodes,
    format_offset,
    frames_from_capture,
    gameplay_capture_from_dataset,
    gameplay_to_json,
    pending_questions,
    question_text,
    read_answers,
    read_extraction_context,
    write_answer,
    write_extraction_context,
)
from .models import CaptureData
from .presentation import AnalysisPresentation
from .reanalysis import ReanalysisResult
from .session import SessionResult, default_platform_root
from .dpg_viewmodels import format_fps, format_ms, verdict_tone


@dataclass
class ResultView:
    """Everything the results screen needs, from any capture source."""

    presentation: AnalysisPresentation
    capture: CaptureData | None
    threshold_ms: float
    kind: str
    answers_dir: Path | None
    title: str
    session_result: SessionResult | None = None
    reanalysis: ReanalysisResult | None = None


def view_from_session(result: SessionResult) -> ResultView:
    """Build a results view from a finished live capture."""

    return ResultView(
        presentation=_presentation_for_session(result),
        capture=result.capture,
        threshold_ms=result.analysis.summary.stutter_threshold_ms,
        kind=result.diagnostic.kind,
        answers_dir=result.paths.directory,
        title="計測おつかれさま",
        session_result=result,
    )


def _presentation_for_session(result: SessionResult) -> AnalysisPresentation:
    from .presentation import build_presentation

    return build_presentation(
        result.capture,
        result.analysis,
        result.diagnostic,
        source_label="この計測",
        warnings=tuple(result.warnings),
        path=result.paths.capture_path,
        kind="session",
    )


def view_from_csv(
    presentation: AnalysisPresentation, capture: CaptureData, threshold_ms: float
) -> ResultView:
    """Build a results view from an analyzed CSV (answers stay in memory)."""

    kind = BottleneckAnalyzer().analyze(capture).kind
    return ResultView(
        presentation=presentation,
        capture=capture,
        threshold_ms=threshold_ms,
        kind=kind,
        answers_dir=None,
        title="CSVの解析結果",
    )


def view_from_reanalysis(reanalysis: ReanalysisResult) -> ResultView | None:
    """Build a results view from a stored history Run (read-only answers)."""

    from .presentation import build_presentation

    capture = gameplay_capture_from_dataset(reanalysis.dataset)
    if capture is None:
        return None
    threshold = engine_stutter_threshold_ms(reanalysis.report)
    if threshold is None:
        return None
    diagnostic = BottleneckAnalyzer().analyze(capture)
    presentation = build_presentation(
        capture,
        AnalysisPipeline().run(capture),
        diagnostic,
        source_label=reanalysis.manifest.run.run_id,
        kind="history",
    )
    try:
        from .artifact_store import FilesystemArtifactStore

        store = FilesystemArtifactStore(default_platform_root())
        answers_dir = store.answers_path(reanalysis.manifest.run.run_id).parent
    except Exception:
        answers_dir = None
    return ResultView(
        presentation=presentation,
        capture=capture,
        threshold_ms=threshold,
        kind=diagnostic.kind,
        answers_dir=answers_dir,
        title="保存済みの計測",
        reanalysis=reanalysis,
    )


def show_results_for_session(app: Any, result: SessionResult) -> None:
    """Render a finished live capture (called on the DPG thread)."""

    _render(app, view_from_session(result))


def show_results_for_csv(app: Any, presentation: AnalysisPresentation, capture: CaptureData, threshold_ms: float) -> None:
    """Render an analyzed CSV (called on the DPG thread)."""

    _render(app, view_from_csv(presentation, capture, threshold_ms))


def show_results_for_presentation(app: Any, presentation: AnalysisPresentation, kind: str = "sample") -> None:
    """Render a demo/sample presentation without events or gameplay."""

    _render(
        app,
        ResultView(
            presentation=presentation,
            capture=None,
            threshold_ms=30.0,
            kind="UNDETERMINED",
            answers_dir=None,
            title="サンプル",
        ),
    )


def show_results_for_reanalysis(app: Any, reanalysis: ReanalysisResult) -> None:
    """Render a stored history Run (answers are read-only here)."""

    view = view_from_reanalysis(reanalysis)
    if view is None:
        app._show_error("履歴を開けません", "フレームデータを復元できませんでした。")
        return
    _render(app, view)


def _event_state_for(app: Any, view: ResultView) -> dict[str, Any]:
    episodes = (
        extract_stall_episodes(frames_from_capture(view.capture), stall_threshold_ms=view.threshold_ms)
        if view.capture is not None
        else ()
    )
    answers: list[EventAnswer] = []
    load_note: str | None = None
    if view.answers_dir is not None:
        try:
            context = read_extraction_context(view.answers_dir)
            stored = context.get("stall_threshold_ms") if context else None
            if stored is not None and abs(float(stored) - view.threshold_ms) > 1e-9:
                load_note = "抽出条件が変わったため、保存済みの回答は無視しました（再回答してください）。"
            else:
                answers = list(read_answers(view.answers_dir))
            write_extraction_context(view.answers_dir, view.threshold_ms)
        except (EventAnswersError, OSError, ValueError) as exc:
            load_note = f"イベント回答を読み込めませんでした: {exc}"
    return {
        "view": view,
        "episodes": episodes,
        "answers": answers,
        "dismissed": False,
        "load_note": load_note,
    }


def _render(app: Any, view: ResultView) -> None:
    from .dpg_theme import PALETTE
    from . import dpg_app as _app_module

    dpg = _app_module._dpg()
    app._clear_root()
    app._screen = "results"
    app._event_state = _event_state_for(app, view)
    presentation = view.presentation
    title, subtitle = verdict_tone(view.kind, str(presentation.confidence_label))
    with dpg.group(parent="__root__"):
        dpg.add_text(view.title, color=PALETTE["muted"])
        dpg.add_text(title, color=PALETTE["accent"])
        dpg.add_text(subtitle, wrap=1100)
        fg_line = _fg_status_line(view)
        if fg_line is not None:
            dpg.add_text(fg_line, color=PALETTE["warning"])
        with dpg.group(horizontal=True):
            _big_number(dpg, "平均FPS", format_fps(_metric(presentation, "average_fps")))
            _big_number(dpg, "1% Low", format_fps(_metric(presentation, "one_percent_low")))
            _big_number(dpg, "95%フレーム", format_ms(_metric(presentation, "p95")) + " ms")
        with dpg.child_window(height=240, border=True):
            _render_chart(dpg, presentation)
        with dpg.collapsing_header(label="根拠と注意点", default_open=False):
            for item in presentation.evidence:
                dpg.add_text(f"・{item}", wrap=1100)
            for item in presentation.limitations:
                dpg.add_text(f"・{item}", wrap=1100, color=PALETTE["muted"])
        with dpg.group(horizontal=True):
            dpg.add_button(label="レポート保存", callback=lambda: _save_report(app))
            dpg.add_button(label="AI文コピー", callback=lambda: _copy_ai_prompt(app))
            if presentation.kind == "csv" and presentation.path is not None:
                dpg.add_button(label="履歴に保存", callback=lambda: _save_as_run(app))
            dpg.add_button(label="最初にもどる", callback=lambda: app.show_home())
    _refresh_gameplay_card(app)
    _maybe_ask_event(app)


def _metric(presentation: AnalysisPresentation, key: str) -> float | None:
    for metric in presentation.metrics:
        if metric.key == key:
            try:
                return float(metric.value)
            except (TypeError, ValueError):
                return None
    return None


def _big_number(dpg: Any, label: str, value: str) -> None:
    from .dpg_theme import PALETTE

    with dpg.child_window(width=220, height=110, border=True):
        dpg.add_text(label, color=PALETTE["muted"])
        dpg.add_text(value)


def _fg_status_line(view: ResultView) -> str | None:
    if view.capture is None:
        return None
    detected, lag1 = detect_frame_generation_alternation(
        sample.gpu_busy_ms for sample in view.capture.samples
    )
    if lag1 is None:
        return None
    if detected:
        return "フレーム生成（FG）のような交互パターンが見られます。FG使用時は平均FPSに生成フレームが含まれます。"
    return None


def _render_chart(dpg: Any, presentation: AnalysisPresentation) -> None:
    points = presentation.points
    if not points:
        dpg.add_text("グラフにできるデータがありません。")
        return
    times = [point.time_seconds for point in points]
    values = [point.frame_time_ms for point in points]
    with dpg.plot(label="フレームタイム推移", height=-1, width=-1):
        dpg.add_plot_axis(dpg.mvXAxis, label="秒")
        with dpg.plot_axis(dpg.mvYAxis, label="ms"):
            dpg.add_line_series(times, values)
            stutters = [
                (point.time_seconds, point.frame_time_ms)
                for point in points
                if point.stutter_candidate
            ]
            if stutters:
                dpg.add_scatter_series(
                    [item[0] for item in stutters],
                    [item[1] for item in stutters],
                    label="スタッター候補",
                )


def _refresh_gameplay_card(app: Any) -> None:
    from . import dpg_app as _app_module

    dpg = _app_module._dpg()
    state = app._event_state
    if state is None:
        return
    if dpg.does_item_exist("__gameplay__"):
        dpg.delete_item("__gameplay__")
    view: ResultView = state["view"]
    if view.capture is None:
        return
    from .events import compute_gameplay_performance, gameplay_to_json

    try:
        gameplay = compute_gameplay_performance(
            view.capture, state["episodes"], state["answers"]
        )
    except ValueError:
        gameplay = None
    if gameplay is None and not state["answers"]:
        return
    with dpg.child_window(tag="__gameplay__", parent="__root__", height=170, border=True):
        if gameplay is not None and gameplay.summary is not None:
            summary = gameplay.summary
            dpg.add_text("ロードを除いた実力")
            dpg.add_text(
                f"平均FPS {format_fps(summary.average_fps)}  ·  "
                f"1% Low {format_fps(summary.one_percent_low_fps)}  ·  "
                f"p95 {format_ms(summary.frame_time_p95_ms)} ms"
            )
            for interval in gameplay.excluded_intervals:
                dpg.add_text(
                    f"・除外: {interval.start_seconds:.0f}〜{interval.end_seconds:.0f}秒 "
                    f"（{interval.episode_id}・{interval.basis}）"
                )
            dpg.add_text(gameplay.note, wrap=1100)
        elif gameplay is not None:
            dpg.add_text("ロードを除いた実力")
            dpg.add_text(gameplay.note, wrap=1100)
        else:
            labels = {answer.label for answer in state["answers"]}
            if labels <= {"skipped"}:
                dpg.add_text("確認はスキップされました。未確認の区間が残っています。")
            else:
                dpg.add_text("確認済み：すべてプレイ中の場面でした。全体が通常プレイ性能です。")


def _maybe_ask_event(app: Any) -> None:
    from .events import pending_questions, question_text
    from . import dpg_app as _app_module

    dpg = _app_module._dpg()
    state = app._event_state
    if state is None or state.get("dismissed"):
        return
    questions = pending_questions(state["episodes"], state["answers"])
    if not questions:
        return
    episode = questions[0]
    if dpg.does_item_exist("__event_modal__"):
        dpg.delete_item("__event_modal__")
    with dpg.window(
        label="ちょっと確認させてください",
        modal=True,
        show=False,
        tag="__event_modal__",
        width=620,
        no_resize=True,
    ):
        dpg.add_text(question_text(episode, 1, len(questions)), wrap=580)
        for evidence in episode.evidence:
            dpg.add_text(evidence, wrap=580)
        dpg.add_text("答えなくても解析は終わっています。スキップできます。")
        with dpg.group(horizontal=True):
            dpg.add_button(
                label="ロード・移動だった",
                callback=lambda: _answer_event(app, "loading"),
            )
            dpg.add_button(
                label="プレイ中のカクつき",
                callback=lambda: _answer_event(app, "gameplay"),
            )
            dpg.add_button(
                label="わからない / スキップ",
                callback=lambda: _answer_event(app, "skipped"),
            )
    dpg.show_item("__event_modal__")


def _answer_event(app: Any, label: str) -> None:
    from .events import pending_questions
    from . import dpg_app as _app_module

    dpg = _app_module._dpg()
    state = app._event_state
    if state is None:
        return
    questions = pending_questions(state["episodes"], state["answers"])
    if not questions:
        if dpg.does_item_exist("__event_modal__"):
            dpg.hide_item("__event_modal__")
        return
    episode = questions[0]
    try:
        answer = EventAnswer(episode.episode_id, label, current_timestamp())
    except ValueError:
        return
    state["answers"].append(answer)
    view: ResultView = state["view"]
    if view.answers_dir is not None:
        try:
            from .events import write_answer

            write_answer(view.answers_dir, answer)
            _mirror_to_run_dir(app, view, answer)
        except Exception:
            app._set_status("回答の保存に失敗しました")
            state["answers"].pop()
            return
    if dpg.does_item_exist("__event_modal__"):
        dpg.hide_item("__event_modal__")
    _refresh_gameplay_card(app)
    _maybe_ask_event(app)


def _mirror_to_run_dir(app: Any, view: ResultView, answer: EventAnswer) -> None:
    manifest = None
    if view.session_result is not None:
        manifest = view.session_result.platform_manifest
    elif view.reanalysis is not None:
        manifest = view.reanalysis.manifest
    if manifest is None:
        return
    try:
        from .artifact_store import FilesystemArtifactStore
        from .session import default_platform_root
        from .events import write_answer

        store = FilesystemArtifactStore(default_platform_root())
        write_answer(store.answers_path(manifest.run.run_id).parent, answer)
    except Exception:
        pass


def _save_report(app: Any) -> None:
    from .automation import write_text_export
    from . import dpg_dialogs as dialogs

    state = app._event_state
    presentation = state["view"].presentation if state else None
    if presentation is None:
        return
    view: ResultView = state["view"]

    def on_pick(path: str) -> None:
        try:
            roots = [default_platform_root()]
            if view.session_result is not None:
                roots.append(view.session_result.paths.directory)
            write_text_export(
                Path(path),
                presentation.to_markdown(),
                protected_roots=tuple(roots),
            )
            app._set_status("レポートを保存しました")
        except Exception as exc:  # noqa: BLE001 - user-facing message
            app._show_error("保存できません", str(exc))

    dialogs.save_file_dialog(app, "レポート保存", "*.md", on_pick)


def _copy_ai_prompt(app: Any) -> None:
    from . import dpg_app as _app_module

    dpg = _app_module._dpg()
    state = app._event_state
    if state is None:
        return
    view: ResultView = state["view"]
    try:
        from .events import episodes_to_json, gameplay_to_json, compute_gameplay_performance

        episodes_json = episodes_to_json(state["episodes"]) if state["episodes"] else None
        gameplay = (
            compute_gameplay_performance(view.capture, state["episodes"], state["answers"])
            if view.capture is not None and state["answers"]
            else None
        )
        gameplay_json = gameplay_to_json(gameplay, state["answers"]) if gameplay else None
        if view.session_result is not None:
            from .ai_export import AiAnalysisPromptBuilder

            prompt = AiAnalysisPromptBuilder().build(
                view.session_result.capture,
                view.session_result.analysis,
                view.session_result.diagnostic,
                artifact=view.session_result.artifact,
                gameplay=gameplay_json,
                episodes=episodes_json,
            )
        elif view.reanalysis is not None:
            from .ai_export import generate_reanalysis_ai_prompt

            prompt = generate_reanalysis_ai_prompt(
                view.reanalysis, gameplay=gameplay_json, episodes=episodes_json
            )
        else:
            return
        dpg.set_clipboard_text(prompt)
        app._set_status("AI文をコピーしました")
    except Exception as exc:  # noqa: BLE001 - user-facing message
        app._show_error("コピーできません", str(exc))


def _save_as_run(app: Any) -> None:
    from .csv_import import import_csv_run
    from .artifact_store import FilesystemArtifactStore
    from .events import write_answer
    from .session import default_platform_root

    state = app._event_state
    if state is None:
        return
    view: ResultView = state["view"]
    path = view.presentation.path
    if path is None:
        return
    try:
        store = FilesystemArtifactStore(default_platform_root())
        manifest = import_csv_run(store, path)
        for answer in state["answers"]:
            try:
                write_answer(store.answers_path(manifest.run.run_id).parent, answer)
            except Exception:
                break
        state["answers_dir"] = store.answers_path(manifest.run.run_id).parent
        app._set_status("履歴に保存しました。回答も引き継がれました。" if state["answers"] else "履歴に保存しました。")
    except Exception as exc:  # noqa: BLE001 - user-facing message
        app._show_error("保存できません", str(exc))
