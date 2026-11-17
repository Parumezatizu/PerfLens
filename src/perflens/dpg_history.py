"""History browser and Run-comparison screens for the Dear PyGui frontend.

The browser lists stored Runs from manifest metadata only, opens one Run by
reanalyzing its Raw artifacts in a worker thread, and offers a deterministic
two-Run comparison.  Dear PyGui is imported lazily through
:mod:`perflens.dpg_app` so Linux checkouts and CI never need the package.
"""

from __future__ import annotations

import itertools
import math
import threading
from datetime import datetime
from typing import Any

from .artifact_store import FilesystemArtifactStore
from .comparison import (
    ComparisonInput,
    ComparisonWarning,
    DeterministicComparisonEngine,
)
from .dpg_theme import PALETTE
from .events import (
    compute_gameplay_performance,
    engine_stutter_threshold_ms,
    episodes_to_json,
    extract_stall_episodes,
    frames_from_capture,
    gameplay_capture_from_dataset,
    gameplay_to_json,
    read_answers,
)
from .reanalysis import ReanalysisResult, ReanalysisService
from .session import default_platform_root
from .visualization import (
    ComparisonView,
    SessionBrowserItem,
    build_comparison_view,
    build_session_browser,
)

# The two Runs the user is lining up for a comparison.  Index 0 is the
# baseline ("これを基準にする"), index 1 the target ("これと比べる").
_compare_pick: list[str] = []

# Run loads are tokenized so a slow, superseded request cannot replace the
# screen the user is looking at now.
_run_token_counter = itertools.count(1)
_latest_run_token = 0


def _dpg() -> Any:
    """Return the lazily imported Dear PyGui module."""

    from . import dpg_app as _app_module

    return _app_module._dpg()


# -- pure view-model helpers (unit-tested on Linux) ----------------------


def comparison_verdict_text(compatible: bool) -> str:
    """One plain-Japanese line saying whether the two Runs can be compared."""

    return "比べられます" if compatible else "単純な比較はできません"


_WARNING_TEXT = {
    "METRICS_MISSING": "くらべられる指標がありませんでした。",
    "METRIC_MISSING": "片方の計測に無い指標があります。",
    "METRIC_DEFINITION_MISMATCH": "指標の定義が違うため、その指標はくらべられません。",
    "METRIC_VALUE_MISSING": "値が欠けている指標があります。",
    "ENVIRONMENT_MISSING": "計測条件の情報が無いため、同じ条件か確認できません（数値は表示します）。",
    "ENVIRONMENT_MISMATCH": "ゲームや画質などの計測条件が違います。",
    "ENVIRONMENT_ID_DIFFERENT": "計測条件のIDは違いますが、条件の値は同じです。",
    "FRAME_GENERATION_MISMATCH": "フレーム生成の設定が違います（平均FPSは片方だけ生成フレームを含みます）。",
    "FRAME_GENERATION_UNKNOWN": "フレーム生成の設定が不明なため、平均FPSは単純にくらべられません。",
    "MACHINE_MISSING": "PC情報が無いため、同じPCか確認できません（数値は表示します）。",
    "MACHINE_ID_MISMATCH": "別のPCで計測された可能性があります。",
    "MACHINE_MISMATCH": "PCの構成が違います。",
}


def comparison_warning_text(warning: ComparisonWarning) -> str:
    """Render one comparison warning as plain Japanese.

    Blocking warnings are prefixed with 【重要】 so the user sees which ones
    make the comparison untrustworthy before reading the table.
    """

    text = _WARNING_TEXT.get(warning.code, warning.message)
    return f"【重要】{text}" if warning.blocking else text


def format_comparison_value(value: int | float | None) -> str:
    """Format a comparison number, keeping an explicit unknown."""

    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    return f"{number:.3f}" if abs(number) < 100 else f"{number:.1f}"


def format_history_date(started_at: datetime | None) -> str:
    """Show a measurement date in local time, or a dash when unknown."""

    if started_at is None:
        return "—"
    try:
        return started_at.astimezone().strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return started_at.strftime("%Y-%m-%d %H:%M")


# -- entry points called by DpgApp ---------------------------------------


def show_history(app: Any) -> None:
    """Open the history browser (called on the DPG thread)."""

    load_and_show(app)


def load_and_show(app: Any) -> None:
    """Show the loading state and start a worker that lists manifests.

    Also used by the comparison screen's "履歴にもどる" button so returning
    always re-reads the store instead of relying on stale in-memory state.
    """

    global _latest_run_token
    _latest_run_token = 0
    app._screen = "history"
    dpg = _dpg()
    app._clear_root()
    with dpg.group(parent="__root__"):
        dpg.add_text("これまでの計測", color=PALETTE["accent"])
        dpg.add_text("保存済みの計測を読み込んでいます…")
        dpg.add_button(label="最初にもどる", callback=lambda: app.show_home())

    def work() -> None:
        try:
            store = FilesystemArtifactStore(default_platform_root())
            manifests, _skipped = store.list_manifests_lenient(limit=10000)
        except Exception as exc:  # noqa: BLE001 - worker reports to the UI
            app._events.put(("history_ready", exc))
        else:
            app._events.put(("history_ready", manifests))

    threading.Thread(target=work, name="PerfLensDpgHistory", daemon=True).start()


def show_browser(app: Any, value: Any) -> None:
    """Render the stored-Run list (called on the DPG thread)."""

    if isinstance(value, BaseException):
        app._show_error("履歴を開けません", str(value))
        app.show_home()
        return
    if not isinstance(value, tuple):
        app._show_error("履歴を開けません", "計測の一覧を読み込めませんでした。")
        app.show_home()
        return
    try:
        items = build_session_browser(value)
    except Exception as exc:  # noqa: BLE001 - manifest problems are UI text
        app._show_error("履歴を開けません", str(exc))
        app.show_home()
        return

    app._screen = "history"
    dpg = _dpg()
    app._clear_root()
    with dpg.group(parent="__root__"):
        dpg.add_text("これまでの計測", color=PALETTE["accent"])
        dpg.add_text("気になる計測をひらくと、そのときの結果を見られます。")
        with dpg.group(horizontal=True):
            dpg.add_button(label="更新", callback=lambda: load_and_show(app))
            dpg.add_button(label="最初にもどる", callback=lambda: app.show_home())
        if not items:
            dpg.add_text(
                "まだ保存済みの計測がありません。計測が終わったら「履歴に保存」してみましょう。",
                wrap=1100,
            )
            return
        dpg.add_text(f"{len(items)}件の計測", tag="__status__", color=PALETTE["muted"])
        with dpg.table(header_row=True, tag="__history_table__", height=420):
            dpg.add_table_column(label="ゲーム")
            dpg.add_table_column(label="日付")
            dpg.add_table_column(label="データ")
            dpg.add_table_column(label="計測ID")
            dpg.add_table_column(label="")
            for item in items:
                _history_row(app, dpg, item)


def _history_row(app: Any, dpg: Any, item: SessionBrowserItem) -> None:
    with dpg.table_row(parent="__history_table__"):
        dpg.add_text(item.application_name)
        dpg.add_text(format_history_date(item.started_at))
        # SessionBrowserItem exposes stored artifact count, not frame count;
        # label it honestly instead of calling it samples.
        dpg.add_text(str(item.artifact_count))
        dpg.add_text(item.run_id)
        if item.has_raw_capture:
            dpg.add_button(
                label="ひらく",
                user_data=item.run_id,
                callback=lambda s, v, u: _open_run(app, u),
            )
        else:
            dpg.add_text("データなし", color=PALETTE["muted"])


def _open_run(app: Any, run_id: str) -> None:
    """Start reanalysis plus event facts for one stored Run."""

    global _latest_run_token
    token = next(_run_token_counter)
    _latest_run_token = token
    app._screen = "history_run"
    app._set_status("計測を読み込んでいます…")

    def work() -> None:
        try:
            store = FilesystemArtifactStore(default_platform_root())
            result = ReanalysisService(store).analyze(run_id)
            facts = _event_facts(store, result)
        except Exception as exc:  # noqa: BLE001 - worker reports to the UI
            app._events.put(("history_run_ready", (run_id, token, exc, None)))
        else:
            app._events.put(("history_run_ready", (run_id, token, result, facts)))

    threading.Thread(target=work, name="PerfLensDpgHistoryRun", daemon=True).start()


def _event_facts(
    store: FilesystemArtifactStore, result: ReanalysisResult
) -> tuple[dict[str, object], dict[str, object] | None, str | None] | None:
    """Episodes plus confirmed-loading gameplay for one reanalyzed Run.

    Runs in the worker because episode extraction and the gameplay recompute
    scale with frame count.  Returns None when the stored data cannot support
    the event questions at all.
    """

    try:
        run_id = result.manifest.run.run_id
        answers = read_answers(store.answers_path(run_id))
        capture = gameplay_capture_from_dataset(result.dataset)
        threshold = engine_stutter_threshold_ms(result.report)
        if capture is None or threshold is None:
            return None
        episodes = extract_stall_episodes(
            frames_from_capture(capture), stall_threshold_ms=threshold
        )
        gameplay = compute_gameplay_performance(capture, episodes, answers)
    except Exception:  # noqa: BLE001 - optional facts must not break the screen
        return None
    stats = gameplay_to_json(gameplay, answers) if gameplay is not None else None
    return episodes_to_json(episodes), stats, None


def show_run(app: Any, value: Any) -> None:
    """Show one stored Run's results plus the comparison affordance."""

    try:
        run_id, token, result, facts = value
    except (TypeError, ValueError):
        app._show_error("計測を開けません", "計測の読み込み結果が不正です。")
        app.show_home()
        return
    if token != _latest_run_token or app._screen != "history_run":
        return
    if isinstance(result, BaseException):
        app._show_error("計測を開けません", str(result))
        app.show_home()
        return
    if not isinstance(result, ReanalysisResult):
        app._show_error("計測を開けません", "計測の読み込み結果が不正です。")
        app.show_home()
        return
    app._history_event_facts_result = facts
    from .dpg_results import show_results_for_reanalysis

    show_results_for_reanalysis(app, result)
    if app._screen == "results":
        _add_compare_controls(app, run_id)


def _add_compare_controls(app: Any, run_id: str) -> None:
    """Append the two-Run comparison buttons below the results screen."""

    dpg = _dpg()
    with dpg.group(parent="__root__", horizontal=True):
        dpg.add_text("2つの計測を見くらべる：", color=PALETTE["muted"])
        dpg.add_button(
            label="これを基準にする",
            user_data=run_id,
            callback=lambda s, v, u: _pick_for_compare(app, u, "baseline"),
        )
        dpg.add_button(
            label="これと比べる",
            user_data=run_id,
            callback=lambda s, v, u: _pick_for_compare(app, u, "target"),
        )
    dpg.add_text(
        _compare_pick_text(),
        tag="__compare_pick__",
        parent="__root__",
        color=PALETTE["muted"],
    )


def _compare_pick_text() -> str:
    if not _compare_pick:
        return "基準とくらべる計測を、それぞれ1つずつ選んでください。"
    return "いま選んでいる計測：" + " と ".join(_compare_pick)


def _refresh_compare_text(app: Any) -> None:
    dpg = _dpg()
    if dpg.does_item_exist("__compare_pick__"):
        dpg.set_value("__compare_pick__", _compare_pick_text())


def _pick_for_compare(app: Any, run_id: str, role: str) -> None:
    """Record a baseline/target pick and start the comparison when both exist."""

    remaining = [item for item in _compare_pick if item != run_id]
    if role == "baseline":
        remaining.insert(0, run_id)
    else:
        remaining.append(run_id)
    _compare_pick[:] = remaining[:2]
    _refresh_compare_text(app)
    if len(_compare_pick) < 2:
        app._set_status("もう1つ計測をえらぶと、くらべられます。")
        return
    baseline_id, target_id = _compare_pick
    _start_comparison(app, baseline_id, target_id)


def _start_comparison(app: Any, baseline_id: str, target_id: str) -> None:
    """Reanalyze both Runs and compare them in a worker thread."""

    app._set_status("2つの計測をくらべています…")

    def work() -> None:
        try:
            store = FilesystemArtifactStore(default_platform_root())
            service = ReanalysisService(store)
            inputs: list[ComparisonInput] = []
            for run_id in (baseline_id, target_id):
                result = service.analyze(run_id)
                inputs.append(
                    ComparisonInput(
                        result.manifest.run,
                        result.manifest.environment,
                        result.manifest.machine,
                        result.report,
                    )
                )
            comparison = DeterministicComparisonEngine().compare(
                inputs[0], inputs[1]
            )
            view = build_comparison_view(comparison)
        except Exception as exc:  # noqa: BLE001 - worker reports to the UI
            app._events.put(("compare_ready", exc))
        else:
            app._events.put(("compare_ready", view))

    threading.Thread(target=work, name="PerfLensDpgCompare", daemon=True).start()


def show_compare(app: Any, value: Any) -> None:
    """Render the comparison screen (called on the DPG thread)."""

    if isinstance(value, BaseException):
        app._show_error("くらべられません", str(value))
        app.show_home()
        return
    if not isinstance(value, ComparisonView):
        app._show_error("くらべられません", "比較の結果が不正です。")
        app.show_home()
        return

    app._screen = "compare"
    dpg = _dpg()
    app._clear_root()
    with dpg.group(parent="__root__"):
        dpg.add_text("2つの計測のくらべ方", color=PALETTE["accent"])
        dpg.add_text(
            comparison_verdict_text(value.compatible),
            color=PALETTE["good"] if value.compatible else PALETTE["warning"],
        )
        dpg.add_text(
            f"基準：{value.baseline_run_id}",
            wrap=1100,
            color=PALETTE["muted"],
        )
        dpg.add_text(
            f"くらべる：{value.target_run_id}",
            wrap=1100,
            color=PALETTE["muted"],
        )
        if value.metrics:
            with dpg.table(header_row=True, tag="__compare_table__", height=360):
                dpg.add_table_column(label="指標")
                dpg.add_table_column(label="基準")
                dpg.add_table_column(label="くらべる")
                dpg.add_table_column(label="差")
                for metric in value.metrics:
                    with dpg.table_row(parent="__compare_table__"):
                        dpg.add_text(f"{metric.key}（{metric.unit}）")
                        dpg.add_text(format_comparison_value(metric.baseline_value))
                        dpg.add_text(format_comparison_value(metric.target_value))
                        dpg.add_text(format_comparison_value(metric.delta))
        else:
            dpg.add_text("くらべられる指標がありませんでした。")
        if value.warnings:
            dpg.add_text("気をつけてほしいこと", color=PALETTE["warning"])
            for warning in value.warnings:
                dpg.add_text(
                    comparison_warning_text(warning),
                    wrap=1100,
                    color=PALETTE["danger"] if warning.blocking else PALETTE["muted"],
                )
        with dpg.group(horizontal=True):
            dpg.add_button(label="履歴にもどる", callback=lambda: load_and_show(app))
            dpg.add_button(label="最初にもどる", callback=lambda: app.show_home())


__all__ = [
    "comparison_verdict_text",
    "comparison_warning_text",
    "format_comparison_value",
    "format_history_date",
    "load_and_show",
    "show_browser",
    "show_compare",
    "show_history",
    "show_run",
]
