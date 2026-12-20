"""Simple, focus-conscious Tkinter desktop flow for PerfLens.

The GUI is intentionally a thin client of :mod:`perflens.session`.  It owns
presentation state and Windows focus behavior, while capture, persistence,
and analysis remain in the existing platform-independent contracts.
"""

from __future__ import annotations

import ctypes
import math
import os
import queue
import threading
from collections.abc import Mapping
from ctypes import wintypes
from datetime import datetime, time as datetime_time
from pathlib import Path
from time import monotonic
from typing import Any, Literal

from .artifact_store import ArtifactStoreError, FilesystemArtifactStore, RunManifest
from . import __copyright__, __license__, __version__
from .analysis import AnalysisResult
from .ai_export import AiPromptError, generate_reanalysis_ai_prompt
from .catalog import CatalogError, SQLiteCatalog
from .automation import (
    AutomationError,
    CapturePreset,
    build_comparison_export,
    build_run_export,
    builtin_capture_presets,
    write_json_export,
    write_text_export,
)
from .bundle import BundleError
from .cli import _find_bundled_presentmon
from .comparison import ComparisonInput, DeterministicComparisonEngine
from .collector import CaptureError, PresentMonCliCollector
from .csv_import import CsvImportError, import_csv_run
from .etl_analysis import EtlAnalysisOutcome, skipped_outcome
from .etl_analysis_history import EtlHistoryAnalysisService
from .processes import (
    ProcessCandidate,
    ProcessDiscoveryError,
    WindowsProcessProvider,
    combine_display_label,
    format_process_label,
)
from .diagnostics import detect_frame_generation_alternation, frame_generation_consistency_note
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
from .presentation import (
    AnalysisPresentation,
    analyze_capture_file,
    analyze_capture_file_with_data,
    build_demo_presentation,
    build_presentation,
)
from .reanalysis import ReanalysisResult, ReanalysisService
from .session import (
    SessionError,
    SessionHandle,
    SessionOrchestrator,
    SessionResult,
    default_platform_root,
    default_session_root,
)
from .visualization import (
    ComparisonView,
    FrameTimeView,
    SessionBrowserItem,
    VisualizationError,
    build_comparison_view,
    filter_session_browser,
    build_session_browser,
)


_FADE_START_ALPHA = 0.55
_FADE_STEPS = 8
_FADE_INTERVAL_MS = 18
_COUNT_UP_STEPS = 10
_COUNT_UP_INTERVAL_MS = 55
_CHART_REVEAL_STEPS = (0.35, 0.7, 1.0)
_CHART_REVEAL_INTERVAL_MS = 90


def _ease_out_cubic(progress: float) -> float:
    """Easing for count-up animations: fast start, soft landing."""

    clamped = min(1.0, max(0.0, progress))
    return 1.0 - (1.0 - clamped) ** 3


def _count_up_texts(value: float | int | None, steps: int = _COUNT_UP_STEPS) -> tuple[str, ...]:
    """Build the displayed strings of a count-up animation.

    The last frame is always the exact static display text so the animation
    never leaves a rounded-off value on screen. Non-numeric values yield a
    single "--" frame (no animation).
    """

    if isinstance(value, bool) or value is None:
        return ("--",)
    if isinstance(value, int):
        if value < 0:
            return ("--",)
        return tuple(str(max(0, round(value * _ease_out_cubic((index + 1) / steps)))) for index in range(steps - 1)) + (str(value),)
    try:
        target = float(value)
    except (TypeError, ValueError):
        return ("--",)
    if not math.isfinite(target) or target < 0:
        return ("--",)
    frames = tuple(f"{max(0.0, target * _ease_out_cubic((index + 1) / steps)):.1f}" for index in range(steps - 1))
    return frames + (f"{target:.1f}",)


def _pulse_dots(tick: int) -> str:
    """Cycling dots for the measuring indicator (0-based tick)."""

    return ("." * ((tick % 3) + 1)) if tick >= 0 else ""

UiState = Literal["selecting", "preparing", "capturing", "analyzing", "results"]

_CAPTURE_FOCUS_SETTLE_MS = 500

_COLORS = {
    "background": "#0b1220",
    "surface": "#131f36",
    "surface_alt": "#1a2742",
    "surface_hover": "#22324f",
    "stripe": "#16233c",
    "border": "#2c425f",
    "text": "#edf4ff",
    "muted": "#93a9c7",
    "accent": "#65d6c4",
    "accent_hover": "#8be8d8",
    "accent_text": "#07151a",
    "warning": "#f1c76b",
    "danger": "#ff8c8c",
    "blue": "#82b7ff",
}
_FONT = "Yu Gothic UI"

_PRESET_LABELS = {
    "standard": "軽量（PresentMon）",
    "compatibility": "旧環境（簡易メトリクス）",
    "stutter_light": "WPR診断（ETW/ETL）",
}
_CANDIDATE_REASON_LABELS = {
    "foreground window": "最前面のウィンドウ",
    "visible window": "表示中のウィンドウ",
    "window title available": "ウィンドウ名あり",
    "executable outside Windows system directory": "Windowsシステム外の実行ファイル",
    "Windows system directory": "Windowsシステム内",
    "executable path unavailable": "実行ファイルの場所を取得できません",
    "system process": "システムプロセス",
    "PerfLens process": "PerfLens自身",
    "PresentMon process": "PresentMon",
    "resident/background process": "常駐・バックグラウンド",
}

_ETL_EVIDENCE_LABELS = {
    "cpu_idle_spike": "システムCPU idle増加",
    "disk_io": "ディスクI/O",
    "dpc_isr": "DPC/ISR",
    "flush_io": "Flush I/O",
    "game_cpu_drop": "対象プロセスのCPU低下",
    "hard_fault_burst": "ハードフォルト集中",
    "pagefile_fault": "ページファイルのフォルト",
    "pagefile_read": "ページファイルの読み込み",
    "ready_latency": "スレッドReady遅延",
    "thread_one_lcpu": "1論理CPU相当の占有",
}
_ETL_LIMITATION_LABELS = {
    "candidate_only": "候補であり、原因の確定ではありません",
    "etl_relative_time": "時刻はETL開始基準で、PresentMonとの時刻対応は未確立です",
    "coverage_unverified": "循環ETLの保持範囲を検証できません",
    "loss_unverified": "イベント損失が未検証です",
    "loss_detected": "ETLにイベント損失が記録されています",
    "input_quality_incomplete": "入力データに欠落・空・不完全なファイルがあります",
}
_ETL_REASON_LABELS = {
    "history_cancelled": "履歴選択が変わったため中止しました",
    "history_run_ineligible": "完了済みRunではありません",
    "source_etl_unavailable": "Runに利用可能なETL Artifactがありません",
    "source_etl_ambiguous": "Runに複数のETL Artifactがあり選択できません",
    "source_etl_metadata_missing": "ETLのサイズまたはハッシュ情報がありません",
    "etl_size_limit": "ETLが製品解析のサイズ上限を超えています",
    "extractor_unavailable": "TraceProcessing抽出器を利用できません",
    "extractor_platform_unavailable": "ETL再抽出はWindowsでのみ利用できます",
    "target_identity_unavailable": "Runの対象プロセス名を確認できません",
    "scratch_directory_unavailable": "一時作業領域を利用できません",
    "scratch_space_insufficient": "一時作業領域の空き容量が不足しています",
    "source_etl_integrity_mismatch": "ETL Artifactの整合性を確認できません",
    "extractor_resource_limit": "安全なメモリ余裕がないため抽出を見送りました",
    "extractor_output_limit": "抽出データが製品解析のサイズ上限を超えています",
    "extractor_timeout": "ETL抽出が時間上限に達しました",
    "extractor_failed": "ETLを再抽出できませんでした",
    "history_io_failed": "履歴ETL解析の読み書きに失敗しました",
    "loss_detected": "ETLにイベント損失が記録されています",
    "run_manifest_unavailable": "Run情報を読み込めません",
    "analysis_failed": "ETL分類を作成できませんでした",
    "raw_read_error": "TraceProcessingの出力を読み込めません",
    "analysis_persist_failed": "ETL分類を保存できません",
}

_HELP_SECTIONS: tuple[tuple[str, str], ...] = (
    (
        "h1",
        "PerfLensでできること\n",
    ),
    (
        "body",
        "PerfLensは、PCゲームのフレーム時間を記録し、平均FPSだけでは見えない"
        "「引っかかり」やCPU/GPUの偏りを、計測後のデータから説明するツールです。"
        "ゲームを自動で判定したり、原因を断定したりはしません。結果は傾向と確認の手がかりとして使ってください。\n\n",
    ),
    ("h2", "いちばん短い使い方\n"),
    (
        "body",
        "1. ゲームを起動する\n"
        "2. PerfLensの一覧からゲームを選ぶ\n"
        "3. 「計測を開始」を押す（PerfLensは自動で最小化されます）\n"
        "4. ゲームを30〜120秒ほど普段どおり操作する\n"
        "5. Ctrl+Shift+F12 で停止する（ゲームにフォーカスしたまま）\n"
        "6. 表示された結果と「次に試すこと」を確認する\n\n",
    ),
    ("h2", "ゲームを計測できないとき\n"),
    (
        "body",
        "・ゲームが一覧にない: ゲームを起動してから「候補を更新」を押し、"
        "「低信頼候補も表示」を有効にしてください。\n"
        "・全画面ゲーム: 一度ウィンドウモードにすると見つかりやすくなります。\n"
        "・Linux: ゲームの自動計測はWindows専用です。PresentMon形式のCSVがある場合は"
        "「CSVを解析」を使ってください。\n"
        "・ゲームがない: 「サンプルで試す」で画面と判定の流れを確認できます。\n\n",
    ),
    ("h2", "計測のコツ\n"),
    (
        "body",
        "・同じ場面、同じ設定、同じ時間帯で計測すると比較しやすくなります。\n"
        "・設定を変えるときは1つだけ変えます。\n"
        "・短すぎる計測（数秒）は判定が不安定になります。\n"
        "・計測中にPerfLensの画面へ戻すと、ゲームのフォーカスが変わり結果に影響することがあります。\n"
        "・アンチチートや権限制限で情報が取れないゲームがあります。その場合は結果に注意点が表示されます。\n\n",
    ),
    ("h2", "結果の読み方\n"),
    (
        "body",
        "・平均FPS: 計測区間の平均。高いほど滑らかです。\n"
        "・1% Low: 最も重い1%のフレームだけで見たFPS。平均との差が大きいほど引っかかりがあります。\n"
        "・95%フレーム時間: 全体の95%がこの時間以内に描画された目安。小さいほど安定しています。\n"
        "・スタッター候補: 通常より極端に長いフレーム。原因の確定ではありません。\n"
        "・確信度: 高・中・低。データの量と質から見た、判定の自信の目安です。\n"
        "・「次に試すこと」: 結果から考えられる確認手順です。すべてを一度に変えず、1つずつ試してください。\n\n",
    ),
    ("h2", "CSVだけを解析する\n"),
    (
        "body",
        "PresentMonなどで保存したCSVを「CSVを解析」から読み込めます。ゲームの計測は行わず、"
        "保存済みデータの解析だけを行います。対応する列は MsBetweenPresents、FrameTime、"
        "MsBetweenDisplayChange などです。CPU/GPU使用率やBusy(ms)があると判定が詳しくなります。\n\n",
    ),
    ("h2", "保存済みの計測\n"),
    (
        "body",
        "「保存済みの計測」から過去のRunを開き、再解析・比較・JSON書き出しができます。"
        "元CSVは残るため、解析ルールを改善した後でも再解析できます。\n"
        "保存先はWindowsでは %LOCALAPPDATA%\\PerfLens、Linuxでは"
        " ~/.local/share/PerfLens です。\n\n",
    ),
    ("h2", "プライバシー\n"),
    (
        "body",
        "PerfLensは解析をすべてこのPC内で行います。自動アップロードやAPIキーは不要です。"
        "AI分析文は、ユーザーがコピーして任意のAIへ貼り付けるための文章です。"
        "実行ファイルのフルパスなど、個人情報になり得る値は既定では含めません。\n\n",
    ),
    ("h2", "困ったとき\n"),
    (
        "body",
        "・「計測を開始」が押せない: 一覧から対象を選んでいるか確認してください。\n"
        "・停止できない: タスクバーからPerfLensを戻し、「計測終了・解析」を押してください。\n"
        "・結果が空/エラー: ゲーム側のアンチチートや、CSVの列名・文字コードを確認してください。\n"
        "・前回と比べたい: まず同じ設定で再計測し、「保存済みの計測」から2件を比較します。\n"
        "・さらに詳しい説明: 配布元の docs/MANUAL_JA.md を参照してください。\n",
    ),
    (
        "muted",
        "\nF1: このヘルプ  ·  F5: 候補を更新  ·  Ctrl+O: CSVを開く  ·  Esc: 計測停止\n",
    ),
    (
        "muted",
        f"\nPerfLens {__version__}  ·  {__copyright__}  ·  {__license__} License\n"
        "同梱コンポーネントの著作権表示は NOTICE.md と licenses/ を参照してください。\n",
    ),
)


def _frame_generation_result_note(attributes: object) -> str | None:
    """Return the results-screen FG note, or None when FG is not on."""

    if not isinstance(attributes, Mapping):
        return None
    if attributes.get("frame_generation") != "on":
        return None
    return (
        "フレーム生成（FG）が有効です。平均FPSには生成フレームが含まれます。"
        "1% Lowと95%フレーム時間の落差も確認してください。"
    )


def _event_gameplay_json(event_state: dict[str, Any] | None) -> dict[str, object] | None:
    """Build the gameplay JSON for AI/export handoffs, if answers confirm loading."""

    if not isinstance(event_state, dict) or not event_state.get("answers"):
        return None
    try:
        gameplay = compute_gameplay_performance(
            event_state["capture"], event_state["episodes"], event_state["answers"]
        )
    except (ValueError, KeyError, TypeError):
        return None
    if gameplay is None:
        return None
    result = gameplay_to_json(gameplay, event_state["answers"])
    return dict(result) if result is not None else None


def _live_event_payloads(
    event_state: dict[str, Any] | None,
) -> tuple[dict[str, object] | None, dict[str, object] | None]:
    """Build (episodes_json, gameplay_json) for the live results screen."""

    if not isinstance(event_state, dict):
        return None, None
    episodes = event_state.get("episodes") or ()
    episodes_json = episodes_to_json(episodes) if episodes else None
    return episodes_json, _event_gameplay_json(event_state)


def _rebuild_session_prompt(
    session_root: Path,
    result: SessionResult,
    gameplay: Mapping[str, object] | None,
    episodes: Mapping[str, object] | None = None,
) -> str:
    """Regenerate the session AI prompt with user-confirmed gameplay stats."""

    from .ai_export import AiAnalysisPromptBuilder
    from .status_reader import StatusReader

    try:
        status_values = StatusReader(session_root).read(
            f"{result.paths.session_id}/status.json"
        ).values
    except Exception:
        status_values = None
    process = status_values.get("process", {}) if isinstance(status_values, dict) else {}
    pid = process.get("pid") if isinstance(process, dict) else None
    name = process.get("name") if isinstance(process, dict) else None
    return AiAnalysisPromptBuilder().build(
        result.capture,
        result.analysis,
        result.diagnostic,
        artifact=result.artifact,
        status_values=status_values,
        session_id=result.paths.session_id,
        process_name=name if isinstance(name, str) else None,
        pid=pid if isinstance(pid, int) else None,
        gameplay=gameplay,
        episodes=episodes,
    )


def _history_event_facts(
    store: FilesystemArtifactStore | None, reanalysis: ReanalysisResult | None
) -> tuple[list[dict[str, object]] | None, dict[str, object] | None, str | None]:
    """Episodes + user-confirmed gameplay for a history Run, if answered.

    Returns (episodes_json, gameplay_json, note). A note is set when stored
    answers exist but cannot be applied (e.g. the extraction threshold
    changed since they were recorded); callers must show it instead of
    silently ignoring the answers.
    """

    if store is None or reanalysis is None:
        return None, None, None
    try:
        run_dir = store.answers_path(reanalysis.manifest.run.run_id).parent
        answers = read_answers(run_dir)
        if not answers:
            return None, None, None
        capture = gameplay_capture_from_dataset(reanalysis.dataset)
        if capture is None:
            return None, None, None
        threshold = engine_stutter_threshold_ms(reanalysis.report)
        if threshold is None:
            return None, None, None
        context = read_extraction_context(run_dir)
        stored_threshold = context.get("stall_threshold_ms") if context else None
        if (
            stored_threshold is not None
            and isinstance(stored_threshold, (int, float))
            and abs(float(stored_threshold) - threshold) > 1e-9
        ):
            return (
                None,
                None,
                "保存済みの回答は抽出条件が変わったため適用しませんでした（再回答してください）。",
            )
        episodes = extract_stall_episodes(
            frames_from_capture(capture), stall_threshold_ms=threshold
        )
        gameplay = compute_gameplay_performance(capture, episodes, answers)
    except (EventAnswersError, ArtifactStoreError, OSError, ValueError):
        return None, None, None
    facts = episodes_to_json(episodes)
    stats = gameplay_to_json(gameplay, answers) if gameplay is not None else None
    if stats is None:
        labels = {answer.label for answer in answers}
        if labels and labels <= {"skipped"}:
            return (
                facts,
                None,
                "確認はスキップされました。未確認の区間が残っているため、"
                "全体統計を通常プレイ性能とは断定しません。",
            )
        if labels and labels <= {"gameplay"}:
            return (
                facts,
                None,
                "確認済み：すべてプレイ中の事象として記録されました。"
                "全体統計が通常プレイ性能です。",
            )
    return facts, stats, None


def _history_gameplay_text(
    event_facts: tuple[object, object, str | None] | None,
) -> str:
    """Render confirmed-loading gameplay stats for one history Run.

    Read-only: history never asks questions (see the results screen).
    Takes the precomputed worker facts; computation never runs on Tk.
    """

    if event_facts is None:
        return ""
    _episodes, gameplay, note = event_facts
    if note is not None:
        return note
    if _episodes is None and gameplay is None:
        return ""
    if gameplay is None:
        return "通常プレイ性能: ロード区間の申告なし（全体統計が通常プレイ性能です）"
    if not isinstance(gameplay, dict) or gameplay.get("status") != "ok":
        reason = gameplay.get("note", "") if isinstance(gameplay, dict) else ""
        return str(reason) or "通常プレイ性能を計算できませんでした。"
    excluded = gameplay.get("excluded_intervals")
    lines = [
        "通常プレイ性能（確認済みロード"
        f"{len(excluded) if isinstance(excluded, list) else 0}区間・"
        f"{gameplay.get('excluded_frame_count')}フレームを除く）: "
        f"平均FPS {gameplay.get('average_fps'):.2f} / "
        f"1% Low {gameplay.get('one_percent_low_fps'):.2f} FPS / "
        f"p95 {gameplay.get('frame_time_p95_ms'):.2f} ms",
    ]
    for interval in excluded if isinstance(excluded, list) else []:
        lines.append(
            f"・除外: {format_offset(interval['start_seconds'])}〜"
            f"{format_offset(interval['end_seconds'])} "
            f"（{interval['episode_id']}、根拠: {interval['basis']}）"
        )
    return "\n".join(lines)


def _etl_analysis_summary(outcome: EtlAnalysisOutcome | None) -> str:
    """Format only bounded, validated ETL-analysis codes for the GUI."""

    if outcome is None:
        return ""
    status_label = {
        "analyzed": "解析済み",
        "reused": "保存済み結果を再利用",
        "skipped": "解析をスキップ",
        "unavailable": "利用不可",
        "resource_rejected": "資源上限により見送り",
        "failed": "解析失敗",
    }.get(outcome.status, "利用不可")
    if outcome.status not in {"analyzed", "reused"}:
        reason = _ETL_REASON_LABELS.get(outcome.reason_code or "", "理由の詳細はありません")
        return f"ETL詳細解析: {status_label}。{reason}。"

    limitations = [
        _ETL_LIMITATION_LABELS[code]
        for code in outcome.limitation_codes
        if code in _ETL_LIMITATION_LABELS
    ]
    coverage = "未検証" if "coverage_unverified" in outcome.limitation_codes else "完全"
    if "loss_detected" in outcome.limitation_codes:
        loss = "損失あり"
    elif "loss_unverified" in outcome.limitation_codes:
        loss = "未検証"
    else:
        loss = "検証済みゼロ"
    lines = [f"ETL詳細解析: {status_label} · coverage {coverage} · loss {loss}"]
    if outcome.source_etl_artifact_id:
        lines.append(f"入力ETL Artifact: {outcome.source_etl_artifact_id}")
    if outcome.candidates:
        confidence_labels = {
            "high": "高",
            "medium": "中",
            "low": "低",
            "unknown": "不明",
        }
        for candidate in outcome.candidates[:5]:
            try:
                start = candidate.start_rel_ns / 1_000_000_000
                stop = candidate.stop_rel_ns / 1_000_000_000
                interval = f"{start:.3f}–{stop:.3f} s"
            except (OverflowError, TypeError, ValueError):
                interval = "時刻不明"
            product_confidence = confidence_labels.get(candidate.product_confidence, "不明")
            if candidate.product_confidence == "unknown":
                product_confidence += "（分類保留）" if candidate.withheld else "（原因未特定）"
            line = (
                f"• {candidate.category} (analyzer {candidate.analyzer_category}), "
                f"{interval}, 製品分類確信度 {product_confidence}、"
                f"解析器出力の確信度 {confidence_labels.get(candidate.analyzer_confidence, '不明')}"
            )
            evidence = [
                _ETL_EVIDENCE_LABELS[code]
                for code in candidate.evidence_codes
                if code in _ETL_EVIDENCE_LABELS
            ][:4]
            if evidence:
                line += "\n  根拠: " + "、".join(evidence)
            if candidate.withheld:
                withheld = ", ".join(
                    f"{item.category} ({_ETL_REASON_LABELS.get(item.reason_code, '条件不足')})"
                    for item in candidate.withheld[:4]
                )
                line += "\n  未提示の分類: " + withheld
            lines.append(line)
    else:
        lines.append("候補はありません。")

    incomplete = [
        item.filename for item in outcome.input_quality
        if item.status != "available"
    ]
    if incomplete:
        lines.append("入力の欠落・空・不完全: " + ", ".join(incomplete[:4]))
    if limitations:
        lines.append("制約: " + "。".join(limitations[:5]) + "。")
    return "\n".join(lines)


def run_gui(session_root: str | Path | None = None) -> int:
    """Run the optional Tkinter desktop UI."""

    try:
        import tkinter as tk
        from tkinter import filedialog
        from tkinter import messagebox
        from tkinter import ttk
    except ImportError as exc:
        raise RuntimeError("Tkinterが利用できないためGUIを起動できません") from exc

    _enable_windows_dpi_awareness()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise RuntimeError(
            "GUIを起動できません。ディスプレイに接続できる環境で実行してください"
            f"（{exc}）"
        ) from exc
    try:
        scaling = root.winfo_fpixels("1i") / 72.0
        if scaling > 1.0:
            root.tk.call("tk", "scaling", scaling)
    except tk.TclError:
        pass
    PerfLensApp(
        root,
        session_root or default_session_root(),
        tk=tk,
        filedialog=filedialog,
        messagebox=messagebox,
        ttk=ttk,
    )
    root.mainloop()
    return 0


def _enable_windows_dpi_awareness() -> None:
    """Ask Windows for per-monitor DPI awareness before Tk chooses a scale."""

    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            pass


from .winutils import (
    CAPTURE_FOCUS_SETTLE_MS as _CAPTURE_FOCUS_SETTLE_MS,
    WindowsStopHotkey as _WindowsStopHotkey,
    activate_process_window as _activate_process_window,
    is_process_foreground as _is_process_foreground,
)


class PerfLensApp:
    """A presentation layer around the platform-independent session core."""

    def __init__(
        self,
        root: Any,
        session_root: str | Path | None,
        *,
        tk: Any,
        filedialog: Any,
        messagebox: Any,
        ttk: Any,
    ) -> None:
        self.root = root
        self._tk = tk
        self._filedialog = filedialog
        self._messagebox = messagebox
        self._ttk = ttk
        self._session_root = Path(session_root or default_session_root()).expanduser()
        self._provider: WindowsProcessProvider | None = None
        self._candidates: dict[str, ProcessCandidate] = {}
        self._all_candidates: tuple[ProcessCandidate, ...] = ()
        self._process_request_token = 0
        self._filter_after_id: Any = None
        self._orchestrator: SessionOrchestrator | None = None
        self._handle: SessionHandle | None = None
        self._last_result: SessionResult | None = None
        self._last_presentation: AnalysisPresentation | None = None
        self._help_window: Any = None
        self._worker_events: queue.Queue[tuple[str, object]] = queue.Queue()
        self._state: UiState = "selecting"
        self._capture_started_monotonic: float | None = None
        self._capture_clock_after_id: Any = None
        self._capture_start_after_id: Any = None
        self._worker_poll_after_id: Any = None
        self._analysis_watchdog_after_id: Any = None
        self._chart_redraw_after_id: Any = None
        self._fade_after_id: Any = None
        self._metric_animation_after_id: Any = None
        self._chart_animation_after_id: Any = None
        self._pulse_tick = 0
        self._csv_import_running = False
        self._capture_pid: int | None = None
        self._pending_candidate: ProcessCandidate | None = None
        self._frame_generation_touched = False
        self._capture_focus_warning: str | None = None
        self._event_state: dict[str, Any] | None = None
        self._event_question_frame: Any = None
        self._event_question_text: Any = None
        self._event_gameplay_frame: Any = None
        self._event_gameplay_text: Any = None
        self._result_output_base_text = ""
        self._save_ai_prompt_button: Any = None
        self._capture_presets: dict[str, CapturePreset] = {
            preset.preset_id: preset for preset in builtin_capture_presets()
        }
        self._capture_preset_display: dict[str, str] = {
            _PRESET_LABELS.get(preset.preset_id, preset.label): preset.preset_id
            for preset in self._capture_presets.values()
        }
        self._capture_preset_var: Any = None
        self._history_window: Any = None
        self._history_tree: Any = None
        self._history_items: dict[str, SessionBrowserItem] = {}
        self._history_all_items: tuple[SessionBrowserItem, ...] = ()
        self._history_application_var: Any = None
        self._history_state_var: Any = None
        self._history_started_after_var: Any = None
        self._history_started_before_var: Any = None
        self._history_open_button: Any = None
        self._history_export_button: Any = None
        self._history_ai_prompt_button: Any = None
        self._history_ai_prompt_save_button: Any = None
        self._history_compare_button: Any = None
        self._history_frame_time_canvas: Any = None
        self._history_frame_time_summary: Any = None
        self._history_loading_run_id: str | None = None
        self._history_event_facts_result: tuple[object, object, str | None] | None = None
        self._history_loading_run_ids: tuple[str, ...] | None = None
        self._history_reanalysis: ReanalysisResult | None = None
        self._history_etl_analysis: EtlAnalysisOutcome | None = None
        self._history_etl_cancel_event: threading.Event | None = None
        self._history_catalog: SQLiteCatalog | None = None
        self._history_catalog_ready = False
        self._history_skipped_count = 0
        self._history_store: FilesystemArtifactStore | None = None
        self._history_selected_run_id: str | None = None
        self._history_selected_run_ids: tuple[str, ...] = ()
        self._history_request_token = 0
        self._comparison_window: Any = None
        self._comparison_summary: Any = None
        self._comparison_detail: Any = None
        self._comparison_tree: Any = None
        self._comparison_save_button: Any = None
        self._comparison_view: ComparisonView | None = None
        self._comparison_detail_base_text = ""
        self._stop_hotkey = _WindowsStopHotkey(
            lambda: self._worker_events.put(("stop_hotkey", None))
        )

        root.title("PerfLens  /  PCゲーム性能解析")
        root.geometry("1200x820")
        root.minsize(980, 680)
        root.protocol("WM_DELETE_WINDOW", self._close)
        root.bind("<Escape>", self._on_escape)
        root.bind("<F5>", self._on_refresh_key)
        root.bind("<F1>", self._on_help_key)
        root.bind("<Control-o>", self._on_open_csv_key)
        root.bind("<Prior>", self._on_result_page_up)
        root.bind("<Next>", self._on_result_page_down)
        self._configure_style()
        self._build_widgets()
        self._center_window()
        self._initialize_provider()
        # Worker threads only enqueue completed results.  All Tk calls stay in
        # this main event-loop callback, including error handling.
        self._worker_poll_after_id = root.after(50, self._poll_worker_events)
        try:
            root.after_idle(self._fade_in)
        except self._tk.TclError:
            pass

    def _configure_style(self) -> None:
        style = self._ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except self._tk.TclError:
            pass
        style.configure(
            ".",
            background=_COLORS["background"],
            foreground=_COLORS["text"],
            font=(_FONT, 10),
        )
        style.configure("App.TFrame", background=_COLORS["background"])
        style.configure(
            "Card.TFrame",
            background=_COLORS["surface"],
            borderwidth=1,
            bordercolor=_COLORS["border"],
            relief="flat",
        )
        style.configure("Inset.TFrame", background=_COLORS["surface_alt"])
        style.configure(
            "Brand.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["accent"],
            font=(_FONT, 19, "bold"),
        )
        style.configure(
            "Subtitle.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "PageTitle.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["text"],
            font=(_FONT, 22, "bold"),
        )
        style.configure(
            "Body.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["muted"],
            font=(_FONT, 10),
        )
        style.configure(
            "CardTitle.TLabel",
            background=_COLORS["surface"],
            foreground=_COLORS["text"],
            font=(_FONT, 11, "bold"),
        )
        style.configure(
            "CardBody.TLabel",
            background=_COLORS["surface"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "InsetBody.TLabel",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["text"],
            font=(_FONT, 10),
        )
        style.configure(
            "InsetSubtitle.TLabel",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "CardValue.TLabel",
            background=_COLORS["surface"],
            foreground=_COLORS["text"],
            font=(_FONT, 20, "bold"),
        )
        style.configure(
            "MetricUnit.TLabel",
            background=_COLORS["surface"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "StepActive.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["accent"],
            font=(_FONT, 9, "bold"),
        )
        style.configure(
            "StepDone.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["blue"],
            font=(_FONT, 9),
        )
        style.configure(
            "StepIdle.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "Status.TLabel",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["accent"],
            padding=(10, 5),
            font=(_FONT, 9, "bold"),
        )
        style.configure(
            "Primary.TButton",
            background=_COLORS["accent"],
            foreground=_COLORS["accent_text"],
            borderwidth=0,
            focusthickness=0,
            padding=(18, 10),
            font=(_FONT, 10, "bold"),
        )
        style.map(
            "Primary.TButton",
            background=[
                ("disabled", _COLORS["border"]),
                ("pressed", _COLORS["accent"]),
                ("active", _COLORS["accent_hover"]),
            ],
            foreground=[("disabled", _COLORS["muted"])],
            relief=[("pressed", "sunken")],
        )
        style.configure(
            "Secondary.TButton",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["text"],
            borderwidth=0,
            focusthickness=0,
            padding=(14, 9),
        )
        style.map(
            "Secondary.TButton",
            background=[
                ("disabled", _COLORS["surface"]),
                ("pressed", _COLORS["border"]),
                ("active", _COLORS["surface_hover"]),
            ],
            foreground=[("disabled", _COLORS["muted"])],
            relief=[("pressed", "sunken")],
        )
        style.configure(
            "Treeview",
            background=_COLORS["surface"],
            fieldbackground=_COLORS["surface"],
            foreground=_COLORS["text"],
            borderwidth=0,
            bordercolor=_COLORS["surface"],
            lightcolor=_COLORS["surface"],
            darkcolor=_COLORS["surface"],
            rowheight=36,
            font=(_FONT, 9),
        )
        style.configure(
            "Treeview.Heading",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["muted"],
            borderwidth=0,
            relief="flat",
            padding=(10, 6),
            font=(_FONT, 9, "bold"),
        )
        style.map(
            "Treeview",
            background=[("selected", "#1e4a5c")],
            foreground=[("selected", _COLORS["text"])],
        )
        style.configure(
            "Tool.TCheckbutton",
            background=_COLORS["background"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.map(
            "Tool.TCheckbutton",
            background=[("active", _COLORS["background"])],
            foreground=[("active", _COLORS["text"])],
        )
        style.configure(
            "Search.TEntry",
            fieldbackground=_COLORS["surface_alt"],
            foreground=_COLORS["text"],
            insertcolor=_COLORS["text"],
            borderwidth=1,
            bordercolor=_COLORS["border"],
            lightcolor=_COLORS["border"],
            darkcolor=_COLORS["border"],
            padding=(8, 5),
        )
        style.configure(
            "Scan.Horizontal.TProgressbar",
            background=_COLORS["accent"],
            troughcolor=_COLORS["surface_alt"],
            borderwidth=0,
            lightcolor=_COLORS["accent"],
            darkcolor=_COLORS["accent"],
        )
        style.map(
            "Search.TEntry",
            bordercolor=[("focus", _COLORS["accent"])],
            lightcolor=[("focus", _COLORS["accent"])],
            darkcolor=[("focus", _COLORS["accent"])],
        )
        style.configure(
            "Vertical.TScrollbar",
            background=_COLORS["surface_alt"],
            troughcolor=_COLORS["background"],
            bordercolor=_COLORS["background"],
            lightcolor=_COLORS["surface_alt"],
            darkcolor=_COLORS["surface_alt"],
            arrowcolor=_COLORS["muted"],
            borderwidth=0,
            gripcount=0,
            width=14,
        )
        style.map(
            "Vertical.TScrollbar",
            background=[("disabled", _COLORS["surface_alt"]), ("active", _COLORS["border"])],
            troughcolor=[("disabled", _COLORS["background"])],
            arrowcolor=[("disabled", _COLORS["muted"])],
        )
        style.configure(
            "TCombobox",
            fieldbackground=_COLORS["surface_alt"],
            background=_COLORS["surface_alt"],
            foreground=_COLORS["text"],
            arrowcolor=_COLORS["text"],
            selectbackground=_COLORS["surface_hover"],
            selectforeground=_COLORS["text"],
            bordercolor=_COLORS["surface_alt"],
            lightcolor=_COLORS["surface_alt"],
            darkcolor=_COLORS["surface_alt"],
            padding=(6, 4),
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", _COLORS["surface_alt"]), ("focus", _COLORS["surface_alt"])],
            foreground=[("readonly", _COLORS["text"])],
            background=[("readonly", _COLORS["surface_alt"])],
            bordercolor=[("focus", _COLORS["accent"])],
            lightcolor=[("focus", _COLORS["accent"])],
            darkcolor=[("focus", _COLORS["accent"])],
            selectbackground=[("readonly", _COLORS["surface_alt"])],
            selectforeground=[("readonly", _COLORS["text"])],
        )
        self.root.option_add("*TCombobox*Listbox.background", _COLORS["surface_alt"])
        self.root.option_add("*TCombobox*Listbox.foreground", _COLORS["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", _COLORS["surface_hover"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", _COLORS["text"])
        self.root.option_add("*TButton.cursor", "hand2")
        self.root.option_add("*TCheckbutton.cursor", "hand2")
        style.configure(
            "GuideTitle.TLabel",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["text"],
            font=(_FONT, 10, "bold"),
        )
        style.configure(
            "GuideStep.TLabel",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["accent"],
            font=(_FONT, 13, "bold"),
        )
        style.configure(
            "GuideBody.TLabel",
            background=_COLORS["surface_alt"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "Hint.TLabel",
            background=_COLORS["surface"],
            foreground=_COLORS["muted"],
            font=(_FONT, 9),
        )
        style.configure(
            "Warn.TLabel",
            background=_COLORS["background"],
            foreground=_COLORS["warning"],
            font=(_FONT, 9),
        )
        style.configure(
            "AccentBody.TLabel",
            background=_COLORS["surface"],
            foreground=_COLORS["accent"],
            font=(_FONT, 9, "bold"),
        )

    def _build_widgets(self) -> None:
        shell = self._ttk.Frame(self.root, style="App.TFrame", padding=(30, 24, 30, 22))
        shell.pack(fill="both", expand=True)

        header = self._ttk.Frame(shell, style="App.TFrame")
        header.pack(fill="x", pady=(0, 22))
        brand = self._ttk.Frame(header, style="App.TFrame")
        brand.pack(side="left")
        self._ttk.Label(brand, text="PERFLENS", style="Brand.TLabel").pack(anchor="w")
        self._ttk.Label(
            brand,
            text="PCゲームのフレーム体験を、計測から見える化まで",
            style="Subtitle.TLabel",
        ).pack(anchor="w", pady=(2, 0))
        self._header_status = self._ttk.Label(header, text="READY", style="Status.TLabel")
        self._header_status.pack(side="right", anchor="n")
        help_button = self._ttk.Button(
            header,
            text="使い方  F1",
            command=self._open_help_window,
            style="Secondary.TButton",
        )
        help_button.pack(side="right", anchor="n", padx=(0, 10))

        self._steps = self._build_stepper(shell)
        self._content = self._ttk.Frame(shell, style="App.TFrame")
        self._content.pack(fill="both", expand=True)

        self._pages: dict[str, Any] = {}
        self._build_selection_page()
        self._build_capture_page()
        self._build_results_page()

        footer = self._ttk.Frame(shell, style="App.TFrame")
        footer.pack(fill="x", pady=(18, 0))
        self._status = self._ttk.Label(footer, text="準備中", style="Subtitle.TLabel")
        self._status.pack(side="left")
        self._ttk.Label(
            footer,
            text="計測中はリアルタイム解析を行いません  ·  F1 使い方  ·  Ctrl+O CSV  ·  F5 更新  ·  Esc 停止",
            style="Subtitle.TLabel",
        ).pack(side="right")
        self._set_state("selecting")

    def _build_stepper(self, parent: Any) -> dict[str, tuple[Any, Any]]:
        stepper = self._ttk.Frame(parent, style="App.TFrame")
        stepper.pack(fill="x", pady=(0, 20))
        labels = (
            ("selecting", "01", "対象を選択"),
            ("capturing", "02", "計測"),
            ("results", "03", "結果を確認"),
        )
        steps: dict[str, tuple[Any, Any]] = {}
        for index, (state, number, title) in enumerate(labels):
            block = self._ttk.Frame(stepper, style="App.TFrame")
            block.pack(side="left", fill="x", expand=True)
            number_label = self._ttk.Label(block, text=number, style="StepIdle.TLabel")
            number_label.pack(side="left")
            title_label = self._ttk.Label(block, text=f"  {title}", style="StepIdle.TLabel")
            title_label.pack(side="left")
            steps[state] = (number_label, title_label)
            if index < len(labels) - 1:
                self._ttk.Label(
                    stepper,
                    text="────",
                    style="StepIdle.TLabel",
                ).pack(side="left", padx=(6, 12))
        return steps

    def _build_selection_page(self) -> None:
        outer = self._ttk.Frame(self._content, style="App.TFrame")
        self._pages["selecting"] = outer
        canvas = self._tk.Canvas(
            outer,
            background=_COLORS["background"],
            highlightthickness=0,
            borderwidth=0,
            takefocus=1,
        )
        scrollbar = self._ttk.Scrollbar(
            outer, orient="vertical", command=canvas.yview, style="Vertical.TScrollbar"
        )
        canvas.configure(yscrollcommand=scrollbar.set)
        # The action bar stays fixed below the scroll area so the primary
        # action is visible even with many candidates.  It must be packed
        # before the canvas so it spans the full width.
        selection_card = self._ttk.Frame(outer, style="Inset.TFrame", padding=(14, 11))
        selection_card.pack(side="bottom", fill="x", pady=(12, 0))
        self._selection_card = selection_card
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        page = self._ttk.Frame(canvas, style="App.TFrame")
        page_window = canvas.create_window((0, 0), window=page, anchor="nw")
        page.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(page_window, width=max(event.width, 1)),
        )
        self._selection_canvas = canvas
        self._selection_body = page

        self._ttk.Label(
            page,
            text="計測するゲームを選択" if os.name == "nt" else "CSVを解析する",
            style="PageTitle.TLabel",
        ).pack(anchor="w")
        self._ttk.Label(
            page,
            text=(
                "起動中のゲームを一覧から選ぶだけです。ゲームがなくても、CSVの解析とサンプル表示を試せます。"
                if os.name == "nt"
                else "PresentMon形式のCSVを解析できます。Windowsではゲームを自動検出して計測できます。"
            ),
            style="Body.TLabel",
        ).pack(anchor="w", pady=(5, 12))

        guide = self._ttk.Frame(page, style="Inset.TFrame", padding=(16, 12))
        guide.pack(fill="x", pady=(0, 12))
        guide_left = self._ttk.Frame(guide, style="Inset.TFrame")
        guide_left.pack(side="left", fill="x", expand=True)
        self._ttk.Label(guide_left, text="はじめての方へ", style="GuideTitle.TLabel").pack(anchor="w")
        steps = self._ttk.Frame(guide_left, style="Inset.TFrame")
        steps.pack(anchor="w", pady=(6, 0))
        guide_steps = (
            (("1", "ゲームを起動"), ("2", "候補を選ぶ"), ("3", "計測開始"))
            if os.name == "nt"
            else (("1", "CSVを用意"), ("2", "CSVを解析"), ("3", "結果を確認"))
        )
        for number, label in guide_steps:
            self._ttk.Label(steps, text=number, style="GuideStep.TLabel").pack(side="left")
            self._ttk.Label(steps, text=f"  {label}", style="GuideBody.TLabel").pack(
                side="left", padx=(0, 18)
            )
        self._ttk.Label(
            guide_left,
            text=(
                "計測中はこの画面が最小化されます。ゲームを操作し、Ctrl+Shift+F12 で停止します。"
                if os.name == "nt"
                else "解析はこのPC内で完結します。レポートはMarkdownで保存できます。"
            ),
            style="GuideBody.TLabel",
        ).pack(anchor="w", pady=(6, 0))
        guide_actions = self._ttk.Frame(guide, style="Inset.TFrame")
        guide_actions.pack(side="right", padx=(14, 0))
        self._ttk.Button(
            guide_actions,
            text="使い方を見る",
            command=self._open_help_window,
            style="Secondary.TButton",
        ).pack(side="left", padx=(0, 6))
        self._open_csv_button = self._ttk.Button(
            guide_actions,
            text="CSVを解析",
            command=self._open_csv_file,
            style="Secondary.TButton",
        )
        self._open_csv_button.pack(side="left", padx=(0, 6))
        self._demo_button = self._ttk.Button(
            guide_actions,
            text="サンプルで試す",
            command=self._open_sample,
            style="Secondary.TButton",
        )
        self._demo_button.pack(side="left")

        toolbar = self._ttk.Frame(page, style="App.TFrame")
        toolbar.pack(fill="x", pady=(0, 8))
        self._candidate_count = self._ttk.Label(toolbar, text="候補を確認中…", style="Body.TLabel")
        self._candidate_count.pack(side="left")
        self._scan_progress: Any = self._ttk.Progressbar(
            toolbar,
            style="Scan.Horizontal.TProgressbar",
            mode="indeterminate",
            length=110,
        )
        self._candidate_filter_var = self._tk.StringVar(value="")
        self._ttk.Entry(
            toolbar,
            textvariable=self._candidate_filter_var,
            width=22,
            style="Search.TEntry",
        ).pack(side="right", padx=(8, 0))
        self._candidate_filter_var.trace_add("write", self._on_candidate_filter_changed)
        self._ttk.Label(toolbar, text="検索", style="Body.TLabel").pack(side="right")
        self._include_low_confidence_var = self._tk.BooleanVar(value=True)
        self._ttk.Checkbutton(
            toolbar,
            text="低信頼候補も表示",
            variable=self._include_low_confidence_var,
            command=self._refresh,
            style="Tool.TCheckbutton",
        ).pack(side="right", padx=(0, 12))
        self._refresh_button = self._ttk.Button(
            toolbar,
            text="候補を更新",
            command=self._refresh,
            style="Secondary.TButton",
        )
        self._refresh_button.pack(side="right")
        self._history_button = self._ttk.Button(
            toolbar,
            text="保存済みの計測",
            command=self._open_history_browser,
            style="Secondary.TButton",
        )
        self._history_button.pack(side="right", padx=(8, 0))

        self._selection_message = self._ttk.Label(
            page,
            text="",
            style="Warn.TLabel",
            wraplength=860,
            justify="left",
        )
        self._selection_message.pack(anchor="w", pady=(0, 6))

        table_card = self._ttk.Frame(page, style="Card.TFrame", padding=8)
        table_card.pack(fill="both", expand=True)
        self._table_card = table_card
        columns = ("name", "pid", "window", "score", "reasons")
        self._tree = self._ttk.Treeview(
            table_card,
            columns=columns,
            show="headings",
            selectmode="browse",
            height=6,
        )
        headings = {
            "name": "プロセス",
            "pid": "PID",
            "window": "ウィンドウ",
            "score": "ゲームらしさ",
            "reasons": "判定理由",
        }
        widths = {"name": 190, "pid": 75, "window": 280, "score": 92, "reasons": 340}
        for column in columns:
            self._tree.heading(column, text=headings[column])
            self._tree.column(column, width=widths[column], anchor="w", stretch=column != "pid")
        self._tree.bind("<<TreeviewSelect>>", self._on_candidate_selected)
        scrollbar = self._ttk.Scrollbar(
            table_card, orient="vertical", command=self._tree.yview, style="Vertical.TScrollbar"
        )
        self._tree.configure(yscrollcommand=scrollbar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        selection_card = self._selection_card
        self._selected_game = self._ttk.Label(
            selection_card,
            text="候補を選択すると、ここに対象プロセスが表示されます",
            style="InsetBody.TLabel",
        )
        self._selected_game.pack(side="left", fill="x", expand=True)
        preset_box = self._ttk.Frame(selection_card, style="Inset.TFrame")
        preset_box.pack(side="right", padx=(12, 10))
        self._ttk.Label(preset_box, text="計測設定", style="InsetSubtitle.TLabel").pack(side="left", padx=(0, 6))
        preset_values = tuple(self._capture_preset_display)
        self._capture_preset_var = self._tk.StringVar(value=preset_values[0])
        self._ttk.Combobox(
            preset_box,
            textvariable=self._capture_preset_var,
            values=preset_values,
            state="readonly",
            width=19,
        ).pack(side="left")
        self._frame_generation_var = self._tk.BooleanVar(value=False)
        self._ttk.Checkbutton(
            preset_box,
            text="FG有効",
            variable=self._frame_generation_var,
            # Explicit user interaction only: trace_add would also fire if Tk
            # ever writes the variable on widget creation.
            command=lambda: setattr(self, "_frame_generation_touched", True),
            style="Tool.TCheckbutton",
        ).pack(side="left", padx=(10, 0))
        self._start_button = self._ttk.Button(
            selection_card,
            text="計測を開始",
            command=self._start,
            style="Primary.TButton",
            state="disabled",
        )
        self._start_button.pack(side="right")

        self._ttk.Label(
            page,
            text="「ゲームらしさ」はウィンドウや実行ファイルの信号による並び順で、ゲームであることを保証しません。全画面ゲームは「低信頼候補も表示」で見つかることがあります。",
            style="Subtitle.TLabel",
            wraplength=900,
        ).pack(anchor="w", pady=(9, 0))
        self._build_offline_card(page)
        self._bind_wheel(canvas, page)

    def _build_offline_card(self, page: Any) -> None:
        """Explain the CSV-only path on platforms without process discovery."""

        card = self._ttk.Frame(page, style="Card.TFrame", padding=(26, 24))
        self._ttk.Label(card, text="このOSではゲームの自動計測を利用できません", style="CardTitle.TLabel").pack(anchor="w")
        self._ttk.Label(
            card,
            text=(
                "ゲームのプロセス検出とPresentMonによるライブ計測はWindows専用です。"
                "Linuxでは、PresentMon形式のCSVを読み込んで同じ解析画面を使えます。"
                "ゲームがなくてもサンプルで操作を確認できます。"
            ),
            style="CardBody.TLabel",
            wraplength=820,
            justify="left",
        ).pack(anchor="w", pady=(8, 12))
        self._ttk.Label(
            card,
            text=(
                "この画面でできること\n"
                "・CSVを解析する: PresentMon形式のCSVから、FPS・フレーム時間・負荷を解析\n"
                "・サンプルで試す: 合成データで結果画面と判定の流れを確認\n"
                "・保存済みの計測: 過去のRunの再解析、2件比較、レポート出力"
            ),
            style="CardBody.TLabel",
            wraplength=820,
            justify="left",
        ).pack(anchor="w", pady=(0, 16))
        actions = self._ttk.Frame(card, style="Card.TFrame")
        actions.pack(anchor="w")
        self._ttk.Button(
            actions,
            text="CSVを解析する",
            command=self._open_csv_file,
            style="Primary.TButton",
        ).pack(side="left")
        self._ttk.Button(
            actions,
            text="サンプルで試す",
            command=self._open_sample,
            style="Secondary.TButton",
        ).pack(side="left", padx=(10, 0))
        self._ttk.Button(
            actions,
            text="使い方を見る",
            command=self._open_help_window,
            style="Secondary.TButton",
        ).pack(side="left", padx=(10, 0))
        self._offline_card = card

    def _build_capture_page(self) -> None:
        page = self._ttk.Frame(self._content, style="App.TFrame")
        self._pages["capturing"] = page

        self._ttk.Label(page, text="計測中", style="PageTitle.TLabel").pack(anchor="w")
        self._ttk.Label(
            page,
            text="この画面は自動で最小化されます。ゲームに戻り、普段どおり操作してください。",
            style="Body.TLabel",
        ).pack(anchor="w", pady=(5, 16))

        card = self._ttk.Frame(page, style="Card.TFrame", padding=(30, 26))
        card.pack(fill="both", expand=True)
        self._capture_process = self._ttk.Label(card, text="", style="CardTitle.TLabel")
        self._capture_process.pack(anchor="w")
        self._capture_state = self._ttk.Label(card, text="計測中", style="CardValue.TLabel")
        self._capture_state.pack(anchor="w", pady=(26, 2))
        self._capture_elapsed = self._ttk.Label(
            card,
            text="00:00",
            style="CardValue.TLabel",
            font=(_FONT, 34, "bold"),
        )
        self._capture_elapsed.pack(anchor="w")
        self._ttk.Label(
            card,
            text="経過時間の目安: 30〜120秒。短すぎると判定が不安定になります。",
            style="CardBody.TLabel",
        ).pack(anchor="w", pady=(2, 0))
        self._capture_message = self._ttk.Label(
            card,
            text="ゲームの操作を続け、再現したい場面を十分に記録してください。",
            style="CardBody.TLabel",
            wraplength=820,
        )
        self._capture_message.pack(anchor="w", pady=(24, 0))

        shortcut = self._ttk.Frame(card, style="Inset.TFrame", padding=(16, 13))
        shortcut.pack(fill="x", pady=(24, 0))
        self._capture_shortcut = self._ttk.Label(
            shortcut,
            text="停止: Ctrl + Shift + F12  （ゲームにフォーカスしたまま）",
            style="InsetBody.TLabel",
        )
        self._capture_shortcut.pack(anchor="w")
        self._ttk.Label(
            shortcut,
            text="ショートカットが使えない場合は、タスクバーからPerfLensを戻して「計測終了」を押してください。その操作でゲームのフォーカスが変わるため、結果に影響する場合があります。",
            style="InsetSubtitle.TLabel",
            wraplength=820,
        ).pack(anchor="w", pady=(5, 0))

        actions = self._ttk.Frame(page, style="App.TFrame")
        actions.pack(fill="x", pady=(14, 0))
        self._stop_button = self._ttk.Button(
            actions,
            text="計測終了・解析",
            command=self._stop,
            style="Primary.TButton",
        )
        self._stop_button.pack(side="right")

    def _build_results_page(self) -> None:
        page = self._ttk.Frame(self._content, style="App.TFrame")
        self._pages["results"] = page

        # The result page is long on small screens, so it lives inside a
        # scrollable canvas instead of relying on a fixed 720 px height.
        canvas = self._tk.Canvas(
            page,
            background=_COLORS["background"],
            highlightthickness=0,
            borderwidth=0,
        )
        scrollbar = self._ttk.Scrollbar(
            page, orient="vertical", command=canvas.yview, style="Vertical.TScrollbar"
        )
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        body = self._ttk.Frame(canvas, style="App.TFrame")
        body_window = canvas.create_window((0, 0), window=body, anchor="nw")
        body.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(body_window, width=max(event.width, 1)),
        )
        self._bind_wheel(canvas, body)
        self._result_canvas = canvas
        self._result_body = body

        header = self._ttk.Frame(body, style="App.TFrame")
        header.pack(fill="x")
        self._ttk.Label(header, text="解析結果", style="PageTitle.TLabel").pack(side="left")
        self._result_confidence = self._ttk.Label(header, text="", style="Status.TLabel")
        self._result_confidence.pack(side="right", padx=(0, 18))
        self._result_source = self._ttk.Label(
            body,
            text="",
            style="Body.TLabel",
            wraplength=900,
            justify="left",
        )
        self._result_source.pack(anchor="w", pady=(4, 12))

        verdict = self._ttk.Frame(body, style="Card.TFrame", padding=(20, 16))
        verdict.pack(fill="x")
        self._result_diagnosis = self._ttk.Label(verdict, text="--", style="CardTitle.TLabel")
        self._result_diagnosis.pack(anchor="w")
        self._result_summary = self._ttk.Label(
            verdict,
            text="",
            style="CardBody.TLabel",
            wraplength=860,
            justify="left",
        )
        self._result_summary.pack(anchor="w", pady=(6, 0))

        event_question = self._ttk.Frame(body, style="Card.TFrame", padding=(14, 12))
        self._event_question_frame = event_question
        self._ttk.Label(event_question, text="停止区間の確認（最大3件・スキップ可）", style="CardTitle.TLabel").pack(anchor="w")
        self._event_question_text = self._ttk.Label(
            event_question,
            text="",
            style="CardBody.TLabel",
            wraplength=860,
            justify="left",
        )
        self._event_question_text.pack(anchor="w", pady=(6, 0))
        question_actions = self._ttk.Frame(event_question, style="Card.TFrame")
        question_actions.pack(fill="x", pady=(8, 0))
        self._event_answer_buttons: dict[str, Any] = {}
        for label, text in (
            ("loading", "ロード・エリア移動だった"),
            ("gameplay", "プレイ中のカクつき"),
            ("skipped", "わからない / スキップ"),
        ):
            button = self._ttk.Button(
                question_actions,
                text=text,
                style="Secondary.TButton",
                command=lambda value=label: self._answer_event(value),
            )
            button.pack(side="left", padx=(0, 8))
            self._event_answer_buttons[label] = button
        self._ttk.Button(
            question_actions,
            text="閉じる",
            style="Secondary.TButton",
            command=self._dismiss_event_questions,
        ).pack(side="right")

        event_gameplay = self._ttk.Frame(body, style="Card.TFrame", padding=(14, 12))
        self._event_gameplay_frame = event_gameplay
        self._ttk.Label(event_gameplay, text="通常プレイ性能", style="CardTitle.TLabel").pack(anchor="w")
        self._event_gameplay_text = self._ttk.Label(
            event_gameplay,
            text="",
            style="CardBody.TLabel",
            wraplength=860,
            justify="left",
        )
        self._event_gameplay_text.pack(anchor="w", pady=(6, 0))

        recommend = self._ttk.Frame(body, style="Inset.TFrame", padding=(16, 13))
        recommend.pack(fill="x", pady=(12, 0))
        self._ttk.Label(recommend, text="次に試すこと", style="GuideTitle.TLabel").pack(anchor="w")
        self._recommendations_label = self._ttk.Label(
            recommend,
            text="",
            style="InsetBody.TLabel",
            wraplength=860,
            justify="left",
        )
        self._recommendations_label.pack(anchor="w", pady=(5, 0))

        self._metrics_frame = self._ttk.Frame(body, style="App.TFrame")
        self._metrics_frame.pack(fill="x", pady=(12, 0))
        self._result_metric_vars: dict[str, Any] = {}

        chart = self._ttk.Frame(body, style="Card.TFrame", padding=(14, 12))
        chart.pack(fill="x", pady=(12, 0))
        chart_header = self._ttk.Frame(chart, style="Card.TFrame")
        chart_header.pack(fill="x")
        self._ttk.Label(chart_header, text="フレームタイム推移", style="CardTitle.TLabel").pack(side="left")
        self._frame_time_summary = self._ttk.Label(
            chart_header,
            text="",
            style="InsetSubtitle.TLabel",
        )
        self._frame_time_summary.pack(side="right")
        self._frame_time_canvas = self._tk.Canvas(
            chart,
            height=170,
            background=_COLORS["surface"],
            highlightthickness=0,
            borderwidth=0,
        )
        self._frame_time_canvas.pack(fill="x", pady=(10, 0))
        self._frame_time_canvas.bind("<Configure>", self._redraw_last_chart)
        self._ttk.Label(
            chart,
            text="赤い点はスタッター候補、黄色い破線は95%フレーム時間です。",
            style="Hint.TLabel",
        ).pack(anchor="w", pady=(6, 0))

        details = self._ttk.Frame(body, style="Card.TFrame", padding=(14, 12))
        details.pack(fill="x", pady=(12, 0))
        self._ttk.Label(details, text="根拠と注意点", style="CardTitle.TLabel").pack(anchor="w")
        self._result_detail = self._ttk.Label(
            details,
            text="",
            style="CardBody.TLabel",
            wraplength=860,
            justify="left",
        )
        self._result_detail.pack(fill="x", pady=(6, 0))

        output = self._ttk.Frame(body, style="Inset.TFrame", padding=(12, 10))
        output.pack(fill="x", pady=(12, 0))
        self._result_output = self._ttk.Label(
            output,
            text="",
            style="InsetSubtitle.TLabel",
            wraplength=860,
            justify="left",
        )
        self._result_output.pack(fill="x", anchor="w")
        output_actions = self._ttk.Frame(output, style="Inset.TFrame")
        output_actions.pack(fill="x", anchor="w", pady=(8, 0))
        self._save_report_button = self._ttk.Button(
            output_actions,
            text="レポート保存",
            command=self._save_report_markdown,
            style="Secondary.TButton",
            state="disabled",
        )
        self._save_report_button.pack(side="left", padx=(0, 8))
        self._save_as_run_button = self._ttk.Button(
            output_actions,
            text="計測として保存",
            command=self._save_csv_as_run,
            style="Secondary.TButton",
            state="disabled",
        )
        self._save_as_run_button.pack(side="left", padx=(0, 8))
        self._copy_prompt_button = self._ttk.Button(
            output_actions,
            text="AI分析文をコピー",
            command=self._copy_ai_prompt,
            style="Secondary.TButton",
            state="disabled",
        )
        self._copy_prompt_button.pack(side="left", padx=(0, 8))
        self._save_ai_prompt_button = self._ttk.Button(
            output_actions,
            text="AI分析文を保存",
            command=self._save_ai_prompt,
            style="Secondary.TButton",
            state="disabled",
        )
        self._save_ai_prompt_button.pack(side="left", padx=(0, 8))
        self._save_summary_button = self._ttk.Button(
            output_actions,
            text="概要JSONを保存",
            command=self._save_summary_json,
            style="Secondary.TButton",
            state="disabled",
        )
        self._save_summary_button.pack(side="left", padx=(0, 8))
        self._open_folder_button = self._ttk.Button(
            output_actions,
            text="フォルダーを開く",
            command=self._open_session_folder,
            style="Secondary.TButton",
            state="disabled",
        )
        self._open_folder_button.pack(side="left")

        actions = self._ttk.Frame(body, style="App.TFrame")
        actions.pack(fill="x", pady=(14, 18))
        self._new_capture_button = self._ttk.Button(
            actions,
            text="新しい計測へ",
            command=self._new_capture,
            style="Primary.TButton",
        )
        self._new_capture_button.pack(side="right")

    def _bind_wheel(self, canvas: Any, body: Any) -> None:
        """Allow wheel scrolling while the pointer is over any result widget."""

        def on_wheel(event: Any) -> str:
            delta = -1 if getattr(event, "delta", 0) > 0 else 1
            canvas.yview_scroll(delta * 3, "units")
            return "break"

        def on_wheel_up(_event: Any) -> str:
            canvas.yview_scroll(-3, "units")
            return "break"

        def on_wheel_down(_event: Any) -> str:
            canvas.yview_scroll(3, "units")
            return "break"

        def bind_recursive(widget: Any) -> None:
            widget.bind("<MouseWheel>", on_wheel)
            widget.bind("<Button-4>", on_wheel_up)
            widget.bind("<Button-5>", on_wheel_down)
            for child in widget.winfo_children():
                bind_recursive(child)

        bind_recursive(body)

    def _metric_card(
        self,
        parent: Any,
        title: str,
        key: str,
        unit: str,
        *,
        value: str = "--",
        hint: str = "",
    ) -> None:
        card = self._ttk.Frame(parent, style="Card.TFrame", padding=(14, 11))
        card.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self._ttk.Label(card, text=title, style="CardBody.TLabel").pack(anchor="w")
        value_label = self._ttk.Label(card, text=value, style="CardValue.TLabel")
        value_label.pack(anchor="w", pady=(3, 0))
        self._ttk.Label(card, text=unit, style="MetricUnit.TLabel").pack(anchor="w")
        if hint:
            self._ttk.Label(
                card,
                text=hint,
                style="Hint.TLabel",
                wraplength=190,
                justify="left",
            ).pack(anchor="w", pady=(6, 0))
        self._result_metric_vars[key] = value_label

    def _render_metrics(self, presentation: AnalysisPresentation) -> None:
        for child in self._metrics_frame.winfo_children():
            child.destroy()
        self._result_metric_vars = {}
        for metric in presentation.metrics:
            self._metric_card(
                self._metrics_frame,
                metric.label,
                metric.key,
                metric.unit,
                value=metric.display,
                hint=metric.hint,
            )
        self._bind_wheel(self._result_canvas, self._result_body)

    def _initialize_provider(self) -> None:
        try:
            self._provider = WindowsProcessProvider()
        except ProcessDiscoveryError as exc:
            if os.name != "nt":
                message = (
                    "このOSではゲームプロセスの自動検出は利用できません。"
                    "「CSVを解析」でPresentMon形式のCSVを読み込むか、「サンプルで試す」で画面を確認できます。"
                )
            else:
                message = f"プロセス一覧を取得できません。Windowsの権限と環境を確認してください。\n{exc}"
            self._set_status("プロセス自動検出は利用できません")
            self._show_selection_error("" if os.name != "nt" else message)
            self._candidate_count.configure(text="プロセス自動検出: 利用不可")
            self._refresh_button.configure(state="disabled")
            self._start_button.configure(state="disabled")
            try:
                if os.name != "nt":
                    self._table_card.pack_forget()
                    self._selection_card.pack_forget()
                    self._offline_card.pack(
                        fill="both", expand=True, after=self._selection_message
                    )
            except (AttributeError, self._tk.TclError):
                pass
            return
        self._refresh()

    def _set_scanning(self, active: bool) -> None:
        """Show or hide the indeterminate candidate-scan indicator."""

        progress = getattr(self, "_scan_progress", None)
        if progress is None:
            return
        try:
            if active:
                progress.pack(side="left", padx=(10, 0))
                progress.start(12)
            else:
                progress.stop()
                progress.pack_forget()
        except self._tk.TclError:
            pass

    def _refresh(self) -> None:
        if self._provider is None or self._handle is not None or self._state != "selecting":
            return
        self._process_request_token += 1
        token = self._process_request_token
        if self._filter_after_id is not None:
            try:
                self.root.after_cancel(self._filter_after_id)
            except self._tk.TclError:
                pass
            self._filter_after_id = None
        self._refresh_button.configure(state="disabled")
        self._candidate_count.configure(text="候補を確認中…")
        self._set_scanning(True)
        include_low = bool(self._include_low_confidence_var.get())
        worker = threading.Thread(
            target=self._list_candidates_worker,
            args=(token, include_low),
            name="PerfLensProcessList",
            daemon=True,
        )
        worker.start()

    def _list_candidates_worker(self, token: int, include_low: bool) -> None:
        try:
            candidates = self._provider.list_candidates(include_low_confidence=include_low) if self._provider else ()
        except Exception as exc:
            self._worker_events.put(("candidates_failed", (token, exc)))
        else:
            self._worker_events.put(("candidates_succeeded", (token, candidates)))

    def _finish_candidates(self, token: int, candidates: tuple[ProcessCandidate, ...]) -> None:
        if token != self._process_request_token or self._state != "selecting":
            return
        self._refresh_button.configure(state="normal")
        self._set_scanning(False)
        self._all_candidates = tuple(
            candidate
            for candidate in candidates
            if not any(
                reason in {"system process", "PerfLens process", "PresentMon process"}
                for reason in candidate.reasons
            )
            and candidate.score >= 0
        )
        self._apply_candidate_filter()
        if not self._all_candidates:
            self._show_selection_error(
                "候補が見つかりません。ゲームを起動してから「候補を更新」を押してください。"
            )
        else:
            self._show_result("")
            self._selected_game.configure(
                text="候補を選択すると、ここに対象プロセスが表示されます",
                foreground=_COLORS["muted"],
            )
            self._start_button.configure(state="disabled")
        self._set_status(f"候補を更新しました  ·  {len(self._all_candidates)}件")

    def _finish_candidates_failed(self, token: int, error: BaseException) -> None:
        if token != self._process_request_token:
            return
        self._refresh_button.configure(state="normal")
        self._set_scanning(False)
        self._set_status("プロセス一覧を取得できませんでした")
        self._show_selection_error(str(error))

    def _on_candidate_filter_changed(self, *_args: Any) -> None:
        if self._state != "selecting":
            return
        if self._filter_after_id is not None:
            try:
                self.root.after_cancel(self._filter_after_id)
            except self._tk.TclError:
                pass
        self._filter_after_id = self.root.after(150, self._apply_candidate_filter)

    def _apply_candidate_filter(self) -> None:
        """Render the cached process list without re-enumerating Windows."""

        self._filter_after_id = None
        query = self._candidate_filter_var.get().strip().casefold()
        candidates = tuple(
            candidate
            for candidate in self._all_candidates
            if not query
            or query in candidate.identity.name.casefold()
            or query in (candidate.window_title or "").casefold()
        )
        for item in self._tree.get_children():
            self._tree.delete(item)
        self._candidates.clear()
        self._tree.tag_configure("low-confidence", foreground=_COLORS["warning"])
        self._tree.tag_configure("stripe", background=_COLORS["stripe"])
        for index, candidate in enumerate(candidates):
            item_id = f"candidate-{index}"
            identity = candidate.identity
            tags = ["stripe"] if index % 2 else []
            if candidate.score < 50:
                tags.append("low-confidence")
            self._tree.insert(
                "",
                "end",
                iid=item_id,
                values=(
                    identity.name,
                    identity.pid,
                    candidate.window_title or "-",
                    candidate.score,
                    ", ".join(
                        _CANDIDATE_REASON_LABELS.get(reason, reason)
                        for reason in candidate.reasons
                    ),
                ),
                tags=tuple(tags),
            )
            self._candidates[item_id] = candidate
        if query:
            self._candidate_count.configure(
                text=f"検索結果  {len(candidates)} / {len(self._all_candidates)}件"
            )
        else:
            self._candidate_count.configure(text=f"計測候補  {len(candidates)}件")
        self._start_button.configure(state="disabled")

    def _on_candidate_selected(self, _event: Any = None) -> None:
        selection = self._tree.selection()
        candidate = self._candidates.get(selection[0]) if selection else None
        if candidate is None:
            self._start_button.configure(state="disabled")
            return
        identity = candidate.identity
        window = candidate.window_title or "ウィンドウ情報なし"
        label = format_process_label(identity.name, identity.executable_path, candidate.window_title)
        self._selected_game.configure(
            text=f"選択中  {label}  ·  PID {identity.pid}  ·  {window}",
            foreground=_COLORS["text"],
        )
        self._start_button.configure(state="normal")

    def _start(self) -> None:
        if self._state != "selecting" or self._handle is not None:
            return
        selection = self._tree.selection()
        candidate = self._candidates.get(selection[0]) if selection else None
        if candidate is None:
            self._messagebox.showinfo("PerfLens", "計測するゲーム候補を選択してください")
            return
        if self._provider is None:
            return
        selected_display = self._capture_preset_var.get() if self._capture_preset_var is not None else ""
        preset_id = self._capture_preset_display.get(selected_display, "")
        preset = self._capture_presets.get(preset_id)
        if preset is None:
            self._messagebox.showerror("計測を開始できません", "計測設定が不正です")
            return
        if self._history_window is not None:
            self._close_history_browser()
        if self._help_window is not None:
            self._close_help_window()
        try:
            bundle = _find_bundled_presentmon()
            collector = PresentMonCliCollector(
                bundle.executable_path,
                expected_sha256=bundle.sha256,
                component_version=bundle.version,
                upstream_tag=bundle.upstream_tag,
                upstream_commit=bundle.commit,
            )
            platform_store = FilesystemArtifactStore(default_platform_root())
            self._orchestrator = SessionOrchestrator(
                self._session_root,
                self._provider,
                collector,
                platform_store=platform_store,
                capture_preset=preset,
            )
        except (ArtifactStoreError, BundleError, CaptureError, SessionError, OSError, ValueError) as exc:
            self._orchestrator = None
            self._handle = None
            self._messagebox.showerror("計測を開始できません", str(exc))
            self._set_status("準備完了")
            return

        self._capture_pid = candidate.identity.pid
        self._pending_candidate = candidate
        self._capture_focus_warning = None
        self._capture_started_monotonic = None
        self._refresh_button.configure(state="disabled")
        self._start_button.configure(state="disabled")
        self._capture_process.configure(
            text=(
                f"{format_process_label(candidate.identity.name, candidate.identity.executable_path, candidate.window_title)}"
                f"  ·  PID {candidate.identity.pid}"
            ),
        )
        self._capture_state.configure(text="計測準備中")
        self._capture_message.configure(
            text="PerfLensを隠してゲームへフォーカスを戻しています。安定後に計測を開始します。"
        )
        self._stop_button.configure(state="disabled")
        self._set_state("preparing")
        self._set_status("ゲームへフォーカスを戻しています…")
        if not self._stop_hotkey.start():
            self._capture_focus_warning = (
                "停止用グローバルホットキーを登録できませんでした。"
                "停止時にGUIへ戻すとフォーカス遷移の影響が残る可能性があります。"
            )
            self._capture_shortcut.configure(
                text="停止: タスクバーからPerfLensを戻して停止ボタンを押してください。"
            )
        else:
            self._capture_shortcut.configure(
                text="停止: Ctrl + Shift + F12  （ゲームにフォーカスしたまま）"
            )

        # Activate the game while PerfLens is still the foreground process so
        # Windows foreground-lock rules are most likely to allow it. Minimize
        # PerfLens afterwards, leaving a taskbar fallback if the global key is
        # unavailable, and keep the UI transition outside the capture window.
        if not _activate_process_window(candidate.identity.pid):
            focus_warning = (
                "ゲームウィンドウのフォーカスを確認できませんでした。"
                "計測開始後もゲームにフォーカスがあることを確認してください。"
            )
            self._capture_focus_warning = (
                f"{self._capture_focus_warning} {focus_warning}"
                if self._capture_focus_warning
                else focus_warning
            )
        try:
            self.root.iconify()
        except self._tk.TclError as exc:
            self._finish_failed(RuntimeError(f"PerfLensを最小化できません: {exc}"))
            return
        self._capture_start_after_id = self.root.after(
            _CAPTURE_FOCUS_SETTLE_MS,
            self._start_capture_after_focus,
        )

    def _start_capture_after_focus(self) -> None:
        """Start PresentMon only after the game has had time to regain focus."""

        self._capture_start_after_id = None
        if self._state != "preparing" or self._orchestrator is None:
            return
        candidate = self._pending_candidate
        if candidate is None:
            self._finish_failed(RuntimeError("計測対象が準備状態から失われました"))
            return
        if not _is_process_foreground(candidate.identity.pid):
            focus_warning = (
                "計測開始直前にゲームのフォーカスを確認できませんでした。"
                "この結果はフォーカス遷移の影響を含む可能性があります。"
            )
            self._capture_focus_warning = (
                f"{self._capture_focus_warning} {focus_warning}"
                if self._capture_focus_warning
                else focus_warning
            )
        try:
            touched = bool(self._frame_generation_touched)
            fg_on = bool(self._frame_generation_var.get()) if touched else False
            frame_generation = ("on" if fg_on else "off") if touched else "unknown"
        except Exception:
            frame_generation = "unknown"
        try:
            self._handle = self._orchestrator.start_candidate(
                candidate,
                frame_generation=frame_generation,
            )
        except (BundleError, CaptureError, SessionError, OSError, ValueError) as exc:
            self._finish_failed(exc)
            return

        try:
            self._capture_started_monotonic = monotonic()
            self._pulse_tick = 0
            self._cancel_animation_timers()
            self._capture_state.configure(text="計測中")
            self._capture_message.configure(
                text="ゲームの操作を続け、再現したい場面を十分に記録してください。"
            )
            self._stop_button.configure(state="normal")
            self._set_state("capturing")
            self._set_status(f"計測中  ·  {candidate.identity.name}")
            self._schedule_capture_clock()
        except Exception as exc:
            # The collector is already running. Route through the failure path
            # so it is stopped instead of leaving an orphaned PresentMon.
            self._finish_failed(exc)

    def _schedule_capture_clock(self) -> None:
        if self._state != "capturing" or self._capture_started_monotonic is None:
            return
        elapsed = max(0, int(monotonic() - self._capture_started_monotonic))
        minutes, seconds = divmod(elapsed, 60)
        hours, minutes = divmod(minutes, 60)
        value = f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"
        self._capture_elapsed.configure(text=value)
        try:
            self._capture_state.configure(text=f"計測中{_pulse_dots(self._pulse_tick)}")
        except self._tk.TclError:
            pass
        self._pulse_tick += 1
        self._capture_clock_after_id = self.root.after(1000, self._schedule_capture_clock)

    def _stop(self) -> None:
        orchestrator = self._orchestrator
        handle = self._handle
        if orchestrator is None or handle is None or self._state != "capturing":
            return
        self._stop_hotkey.stop()
        self._cancel_capture_timers()
        self._cancel_animation_timers()
        self._stop_button.configure(state="disabled")
        self._capture_state.configure(text="停止して解析中…")
        self._capture_message.configure(
            text="PresentMonを停止し、CSVの読み込みと解析を行っています。しばらくお待ちください。"
        )
        self._set_state("analyzing")
        self._set_status("PresentMonを停止し、CSVを解析しています…")
        self._schedule_analysis_watchdog()
        worker = threading.Thread(
            target=self._finish_capture,
            args=(orchestrator, handle),
            name="PerfLensAnalysis",
            daemon=True,
        )
        worker.start()

    def _finish_capture(self, orchestrator: SessionOrchestrator, handle: SessionHandle) -> None:
        try:
            result = orchestrator.stop(handle)
        except BaseException as exc:
            self._worker_events.put(("failed", exc))
        else:
            self._worker_events.put(("succeeded", result))

    def _poll_worker_events(self) -> None:
        """Deliver worker results from Tk's event loop thread."""

        try:
            while True:
                try:
                    event, value = self._worker_events.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._dispatch_worker_event(event, value)
                except Exception as exc:
                    # A view-model or widget error must not stop the poller and
                    # strand the UI in ANALYZING forever.
                    self._finish_failed(exc)
        finally:
            try:
                self._worker_poll_after_id = self.root.after(50, self._poll_worker_events)
            except self._tk.TclError:
                self._worker_poll_after_id = None

    def _dispatch_worker_event(self, event: str, value: object) -> None:
        """Apply one worker event; exceptions are handled by the poller."""

        if event == "stop_hotkey":
            if self._state == "capturing":
                self._stop()
            elif self._state == "preparing":
                self._cancel_preparing_capture()
        elif event == "succeeded" and isinstance(value, SessionResult):
            self._finish_succeeded(value)
        elif event == "history_succeeded" and isinstance(value, tuple) and len(value) in {3, 4, 5, 6}:
            run_id, token, view = value[:3]
            reanalysis = value[3] if len(value) >= 4 else None
            etl_analysis = value[4] if len(value) >= 5 else None
            event_facts = value[5] if len(value) == 6 else None
            if (
                isinstance(run_id, str)
                and isinstance(token, int)
                and isinstance(view, FrameTimeView)
                and (reanalysis is None or isinstance(reanalysis, ReanalysisResult))
                and (etl_analysis is None or isinstance(etl_analysis, EtlAnalysisOutcome))
            ):
                if token == self._history_request_token:
                    self._history_etl_cancel_event = None
                self._finish_history_succeeded(run_id, token, view, reanalysis, etl_analysis, event_facts)
            else:
                self._finish_history_failed(
                    run_id if isinstance(run_id, str) else "",
                    token if isinstance(token, int) else -1,
                    RuntimeError("履歴workerの結果が不正です"),
                )
        elif event == "history_failed" and isinstance(value, tuple) and len(value) == 3:
            run_id, token, error = value
            self._finish_history_failed(
                run_id if isinstance(run_id, str) else "",
                token if isinstance(token, int) else -1,
                error if isinstance(error, BaseException) else RuntimeError("履歴workerのエラーが不正です"),
            )
        elif event == "history_comparison_succeeded" and isinstance(value, tuple) and len(value) == 3:
            run_ids, token, view = value
            if (
                isinstance(run_ids, tuple)
                and len(run_ids) == 2
                and all(isinstance(run_id, str) for run_id in run_ids)
                and isinstance(token, int)
                and isinstance(view, ComparisonView)
            ):
                self._finish_history_comparison_succeeded(run_ids, token, view)
            else:
                self._finish_history_comparison_failed(
                    run_ids if isinstance(run_ids, tuple) else (),
                    token if isinstance(token, int) else -1,
                    RuntimeError("比較workerの結果が不正です"),
                )
        elif event == "history_comparison_failed" and isinstance(value, tuple) and len(value) == 3:
            run_ids, token, error = value
            self._finish_history_comparison_failed(
                run_ids if isinstance(run_ids, tuple) else (),
                token if isinstance(token, int) else -1,
                error if isinstance(error, BaseException) else RuntimeError("比較workerのエラーが不正です"),
            )
        elif event == "failed" and isinstance(value, BaseException):
            self._finish_failed(value)
        elif event == "presentation_succeeded" and isinstance(value, tuple) and len(value) == 3:
            presentation, capture, analysis = value
            if isinstance(presentation, AnalysisPresentation):
                self._finish_presentation(presentation, capture, analysis)
            else:
                self._finish_failed(RuntimeError("解析結果の形式が不正です"))
        elif event == "presentation_succeeded" and isinstance(value, AnalysisPresentation):
            self._finish_presentation(value)
        elif event == "presentation_failed" and isinstance(value, BaseException):
            self._finish_failed(value)
        elif event == "candidates_succeeded" and isinstance(value, tuple) and len(value) == 2:
            token, candidates = value
            if isinstance(token, int) and isinstance(candidates, tuple):
                self._finish_candidates(token, candidates)
        elif event == "candidates_failed" and isinstance(value, tuple) and len(value) == 2:
            token, error = value
            if isinstance(token, int) and isinstance(error, BaseException):
                self._finish_candidates_failed(token, error)
        elif event == "csv_import_succeeded" and isinstance(value, RunManifest):
            self._finish_csv_import(value)
        elif event == "csv_import_failed" and isinstance(value, BaseException):
            self._finish_csv_import_failed(value)
        else:
            self._finish_failed(RuntimeError("GUI worker returned an invalid result"))

    def _finish_succeeded(self, result: SessionResult) -> None:
        self._cancel_analysis_watchdog()
        self._restore_window()
        self._last_result = result
        self._register_history_manifest(result.platform_manifest)
        warnings = list(result.warnings)
        if self._capture_focus_warning:
            warnings.append(self._capture_focus_warning)
        extra_detail = ""
        if result.etw_correlation is not None:
            extra_detail += f"\n\nETW停止後相関: {result.etw_correlation.status}"
            for event in result.etw_correlation.candidates[:5]:
                extra_detail += (
                    f"\n・候補 #{event.sequence}: {event.frame_time_ms:.1f} ms, "
                    f"確信度 {event.confidence}"
                )
                extra_detail += "\n  " + (
                    "; ".join(event.supporting_evidence)
                    if event.supporting_evidence else "相関windowに根拠なし"
                )
            if result.etw_correlation.limitations:
                extra_detail += "\n制約: " + "; ".join(result.etw_correlation.limitations[:2])
        etl_detail = _etl_analysis_summary(result.etl_analysis)
        if etl_detail:
            extra_detail += "\n\n" + etl_detail
        application = (
            result.platform_manifest.environment.application_name
            if result.platform_manifest is not None and result.platform_manifest.environment is not None
            else result.paths.session_id
        )
        manifest_display = result.platform_manifest.environment.attributes.get("display_name") if (
            result.platform_manifest is not None and result.platform_manifest.environment is not None
        ) else None
        application = combine_display_label(application, manifest_display)
        notes: list[str] = []
        attributes = (
            result.platform_manifest.environment.attributes
            if result.platform_manifest is not None and result.platform_manifest.environment is not None
            else None
        )
        fg_note = _frame_generation_result_note(attributes)
        if fg_note is not None:
            notes.append(fg_note)
        frame_generation = "unknown"
        if isinstance(attributes, Mapping):
            recorded = attributes.get("frame_generation")
            if recorded in ("on", "off"):
                frame_generation = recorded
        alternation_detected, alternation_lag1 = detect_frame_generation_alternation(
            sample.gpu_busy_ms for sample in result.capture.samples
        )
        # lag1 None means the check was unavailable (too few/constant samples),
        # not a disagreement with the declaration: skip silently instead of
        # warning.
        if alternation_lag1 is not None:
            consistency = frame_generation_consistency_note(frame_generation, alternation_detected)
            if consistency is not None:
                if frame_generation == "unknown":
                    notes.append(consistency)
                else:
                    warnings.append(consistency)
        presentation = build_presentation(
            result.capture,
            result.analysis,
            result.diagnostic,
            source_label=application,
            warnings=tuple(warnings),
            notes=tuple(notes),
            path=result.paths.capture_path,
            kind="session",
        )
        self._setup_event_state(
            result.capture,
            result.analysis.summary.stutter_threshold_ms,
            result.paths.directory,
        )
        self._render_presentation(
            presentation,
            session_result=result,
            extra_detail=extra_detail,
        )
        self._set_state("results")
        self._set_status("解析完了")
        self._handle = None
        self._orchestrator = None
        self._capture_pid = None
        self._pending_candidate = None
        self._capture_focus_warning = None
        self._refresh_button.configure(state="normal")

    def _render_presentation(
        self,
        presentation: AnalysisPresentation,
        *,
        session_result: SessionResult | None = None,
        extra_detail: str = "",
    ) -> None:
        self._last_presentation = presentation
        self._result_diagnosis.configure(text=presentation.title)
        self._result_summary.configure(text=presentation.summary)
        self._result_confidence.configure(text=f"確信度  {presentation.confidence_label}")
        self._result_source.configure(
            text=(
                f"対象: {presentation.source_label}  ·  "
                f"グラフ {presentation.shown_samples:,}点 / 全{presentation.total_samples:,}フレーム"
            )
        )
        self._render_metrics(presentation)
        self._animate_metrics(presentation)
        recommendations = "\n".join(f"・{item}" for item in presentation.recommendations)
        self._recommendations_label.configure(text=recommendations or "追加の提案はありません。")
        detail_parts: list[str] = []
        if presentation.evidence:
            detail_parts.append("根拠:\n" + "\n".join(f"・{item}" for item in presentation.evidence))
        if presentation.limitations:
            detail_parts.append("注意点:\n" + "\n".join(f"・{item}" for item in presentation.limitations))
        if presentation.notes:
            detail_parts.append("補足:\n" + "\n".join(f"・{item}" for item in presentation.notes))
        if presentation.warnings:
            detail_parts.append("警告:\n" + "\n".join(f"・{item}" for item in presentation.warnings))
        if extra_detail:
            detail_parts.append(extra_detail.strip())
        self._result_detail.configure(
            text="\n\n".join(detail_parts) or "追加の根拠はありません。"
        )
        self._animate_chart(presentation)
        self._fade_in()
        if session_result is not None:
            prompt_exists = session_result.paths.ai_prompt_path.is_file()
            prompt_text = (
                f"AI詳細分析文  {session_result.paths.ai_prompt_path}"
                if prompt_exists
                else "AI詳細分析文  作成できませんでした（警告を参照）"
            )
            self._result_output_base_text = (
                f"CSV  {session_result.paths.capture_path}\n{prompt_text}"
            )
            self._copy_prompt_button.configure(state="normal" if prompt_exists else "disabled")
            self._save_ai_prompt_button.configure(state="normal" if prompt_exists else "disabled")
            self._save_summary_button.configure(
                state="normal" if session_result.platform_reanalysis is not None else "disabled"
            )
            self._open_folder_button.configure(state="normal")
            self._save_as_run_button.configure(state="disabled", text="計測として保存")
        else:
            source = presentation.path.name if presentation.path is not None else "サンプル"
            self._result_output_base_text = (
                f"解析元: {source}\n"
                "この解析は保存済みの計測ではありません。必要な場合はレポートを保存してください。"
            )
            self._copy_prompt_button.configure(state="disabled")
            self._save_ai_prompt_button.configure(state="disabled")
            self._save_summary_button.configure(state="disabled")
            self._open_folder_button.configure(state="disabled")
            self._save_as_run_button.configure(
                state=(
                    "normal"
                    if presentation.kind == "csv"
                    and presentation.path is not None
                    and presentation.path.is_file()
                    else "disabled"
                ),
                text="計測として保存",
            )
        self._result_output.configure(text=self._result_output_base_text)
        self._save_report_button.configure(state="normal")
        try:
            self._result_canvas.yview_moveto(0)
            self.root.after_idle(self._redraw_last_chart)
        except self._tk.TclError:
            pass

    def _setup_event_state(
        self,
        capture: CaptureData,
        threshold_ms: float,
        answers_dir: Path | None,
    ) -> None:
        """Prepare stall episodes and stored answers for the results screen."""

        try:
            episodes = extract_stall_episodes(
                frames_from_capture(capture),
                stall_threshold_ms=threshold_ms,
            )
        except ValueError:
            episodes = ()
        answers: list[EventAnswer] = []
        load_note: str | None = None
        if answers_dir is not None:
            try:
                context = read_extraction_context(answers_dir)
                stored_threshold = context.get("stall_threshold_ms") if context else None
                if (
                    stored_threshold is not None
                    and isinstance(stored_threshold, (int, float))
                    and abs(float(stored_threshold) - threshold_ms) > 1e-9
                ):
                    load_note = (
                        "抽出条件が変わったため、保存済みの回答は無視しました"
                        "（再回答してください）。"
                    )
                else:
                    answers = list(read_answers(answers_dir))
                write_extraction_context(answers_dir, threshold_ms)
            except EventAnswersError as exc:
                load_note = f"イベント回答を読み込めませんでした: {exc}"
        self._event_state = {
            "episodes": episodes,
            "answers": answers,
            "answers_dir": answers_dir,
            "capture": capture,
            "load_note": load_note,
            "dismissed": False,
        }
        self._refresh_event_cards()

    def _refresh_event_cards(self) -> None:
        """Show the pending question and the gameplay card for the results."""

        state = self._event_state
        if (
            state is None
            or self._event_question_frame is None
            or self._event_gameplay_frame is None
        ):
            return
        episodes = state["episodes"]
        answers = state["answers"]
        questions = pending_questions(episodes, answers)
        if questions and not state["dismissed"]:
            episode = questions[0]
            lines = [question_text(episode, 1, len(questions))]
            lines.extend(episode.evidence)
            lines.append("回答しなくても解析は完了しています。スキップできます。")
            if state["load_note"] is not None:
                lines.append(state["load_note"])
            self._event_question_text.configure(text="\n".join(lines))
            self._event_question_frame.pack(fill="x", pady=(12, 0))
        else:
            try:
                self._event_question_frame.pack_forget()
            except self._tk.TclError:
                pass
        gameplay = None
        if answers:
            try:
                gameplay = compute_gameplay_performance(state["capture"], episodes, answers)
            except ValueError:
                gameplay = None
        if gameplay is not None and gameplay.summary is not None:
            summary = gameplay.summary
            lines = [
                f"平均FPS: {summary.average_fps:.2f}  ·  "
                f"1% Low: {summary.one_percent_low_fps:.2f} FPS  ·  "
                f"95%フレーム時間: {summary.frame_time_p95_ms:.2f} ms",
                f"対象 {gameplay.included_frame_count}フレーム "
                f"（{gameplay.excluded_frame_count}フレームを除外）",
            ]
            for interval in gameplay.excluded_intervals:
                lines.append(
                    f"・除外: {format_offset(interval.start_seconds)}〜"
                    f"{format_offset(interval.end_seconds)} "
                    f"（根拠: {interval.basis}）"
                )
            lines.append(gameplay.note)
            self._event_gameplay_text.configure(text="\n".join(lines))
            self._event_gameplay_frame.pack(fill="x", pady=(12, 0))
        elif gameplay is not None:
            self._event_gameplay_text.configure(text=gameplay.note)
            self._event_gameplay_frame.pack(fill="x", pady=(12, 0))
        elif answers:
            labels = {answer.label for answer in answers}
            if labels <= {"skipped"}:
                message = (
                    "確認はスキップされました。未確認の区間が残っているため、"
                    "全体統計を通常プレイ性能とは断定しません。"
                )
            else:
                message = (
                    "確認済み：すべてプレイ中の事象として記録されました。"
                    "全体統計が通常プレイ性能です。"
                )
            self._event_gameplay_text.configure(text=message)
            self._event_gameplay_frame.pack(fill="x", pady=(12, 0))
        else:
            try:
                self._event_gameplay_frame.pack_forget()
            except self._tk.TclError:
                pass

    def _answer_event(self, label: str) -> None:
        """Record one user answer and advance to the next question."""

        state = self._event_state
        if state is None:
            return
        questions = pending_questions(state["episodes"], state["answers"])
        if not questions:
            return
        episode = questions[0]
        try:
            answer = EventAnswer(episode.episode_id, label, current_timestamp())
        except ValueError as exc:
            self._set_status(f"回答を記録できません: {exc}")
            return
        state["answers"].append(answer)
        answers_dir = state["answers_dir"]
        if answers_dir is not None:
            try:
                write_answer(answers_dir, answer)
            except EventAnswersError as exc:
                self._set_status(f"回答の保存に失敗しました: {exc}")
                state["answers"].pop()
                return
        self._mirror_answer_to_run_dir(answer)
        self._refresh_event_cards()
        remaining = pending_questions(state["episodes"], state["answers"])
        if remaining:
            self._set_status("回答を記録しました。次の確認があります。")
        else:
            self._set_status("回答を記録しました。通常プレイ性能を更新しました。")

    def _dismiss_event_questions(self) -> None:
        """Hide the question card for this results view (answers are kept)."""

        state = self._event_state
        if state is None:
            return
        state["dismissed"] = True
        try:
            if self._event_question_frame is not None:
                self._event_question_frame.pack_forget()
        except self._tk.TclError:
            pass

    def _mirror_answer_to_run_dir(self, answer: EventAnswer) -> None:
        """Also persist answers next to the platform Run, when one exists.

        Live captures become history Runs; history detail reads answers from
        the run directory, so answers are dual-written while the results
        screen knows both locations.
        """

        result = self._last_result
        manifest = result.platform_manifest if result is not None else None
        if manifest is None:
            return
        try:
            target = self._platform_store().answers_path(manifest.run.run_id)
            write_answer(target.parent, answer)
        except (EventAnswersError, ArtifactStoreError, OSError, ValueError) as exc:
            self._set_status(f"履歴側への回答保存に失敗しました: {exc}")

    def _redraw_last_chart(self, _event: Any = None) -> None:
        if self._last_presentation is None:
            return
        if self._chart_redraw_after_id is not None:
            try:
                self.root.after_cancel(self._chart_redraw_after_id)
            except self._tk.TclError:
                pass
        self._chart_redraw_after_id = self.root.after(80, self._draw_last_chart_now)

    def _draw_last_chart_now(self) -> None:
        self._chart_redraw_after_id = None
        presentation = self._last_presentation
        if presentation is None:
            return
        try:
            self._draw_presentation_canvas(
                self._frame_time_canvas,
                self._frame_time_summary,
                presentation,
            )
        except self._tk.TclError:
            pass

    def _draw_frame_time_view(self, view: FrameTimeView | None) -> None:
        """Render a bounded post-capture view; never run this during capture."""

        self._draw_frame_time_canvas(self._frame_time_canvas, self._frame_time_summary, view)

    def _draw_presentation_canvas(
        self,
        canvas: Any,
        summary_label: Any,
        presentation: AnalysisPresentation,
        *,
        reveal: float = 1.0,
    ) -> None:
        canvas.delete("all")
        if not presentation.points:
            summary_label.configure(text="グラフに表示できるフレームがありません")
            return
        visible = presentation.points
        if reveal < 1.0:
            shown = max(1, math.ceil(len(presentation.points) * reveal))
            visible = presentation.points[:shown]
        width = max(int(canvas.winfo_width()), 820)
        height = max(int(canvas.winfo_height()), 170)
        left, top, right, bottom = 48, 14, 16, 24
        plot_width = max(width - left - right, 1)
        plot_height = max(height - top - bottom, 1)
        values = [point.frame_time_ms for point in presentation.points]
        minimum = min(values)
        maximum = max(values)
        if math.isclose(minimum, maximum):
            minimum = max(0.0, minimum - 1.0)
            maximum += 1.0
        else:
            padding = (maximum - minimum) * 0.08
            minimum = max(0.0, minimum - padding)
            maximum += padding

        def point_xy(index: int, value: float) -> tuple[float, float]:
            x = left + (plot_width * index / max(len(visible) - 1, 1))
            ratio = (value - minimum) / max(maximum - minimum, 1e-9)
            return x, top + plot_height * (1.0 - ratio)

        for ratio in (0.0, 0.5, 1.0):
            y = top + plot_height * ratio
            canvas.create_line(left, y, width - right, y, fill=_COLORS["border"], width=1)
        canvas.create_text(left - 8, top, anchor="e", text=f"{maximum:.1f}", fill=_COLORS["muted"], font=(_FONT, 8))
        canvas.create_text(left - 8, top + plot_height, anchor="e", text=f"{minimum:.1f}", fill=_COLORS["muted"], font=(_FONT, 8))
        coordinates = [
            coordinate
            for index, point in enumerate(visible)
            for coordinate in point_xy(index, point.frame_time_ms)
        ]
        if len(coordinates) >= 4:
            canvas.create_line(*coordinates, fill=_COLORS["accent"], width=2, smooth=False)
        for index, point in enumerate(visible):
            if not point.stutter_candidate:
                continue
            x, y = point_xy(index, point.frame_time_ms)
            canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=_COLORS["danger"], outline="")
        if reveal >= 1.0 and presentation.frame_time_p95_ms is not None:
            p95_y = point_xy(0, min(maximum, max(minimum, presentation.frame_time_p95_ms)))[1]
            canvas.create_line(
                left,
                p95_y,
                width - right,
                p95_y,
                fill=_COLORS["warning"],
                dash=(4, 3),
                width=1,
            )
        summary_label.configure(
            text=(
                f"{presentation.total_samples:,} フレーム  /  "
                f"95% {presentation.frame_time_p95_ms:.1f} ms  /  "
                f"スタッター候補 {presentation.stutter_count} 件"
            )
            if presentation.frame_time_p95_ms is not None
            else f"{presentation.total_samples:,} フレーム"
        )
        first = visible[0].time_seconds
        last = visible[-1].time_seconds
        canvas.create_text(
            left,
            height - 8,
            anchor="w",
            text=f"{first:.1f} s",
            fill=_COLORS["muted"],
            font=(_FONT, 8),
        )
        canvas.create_text(
            width - right,
            height - 8,
            anchor="e",
            text=f"{last:.1f} s",
            fill=_COLORS["muted"],
            font=(_FONT, 8),
        )

    def _draw_frame_time_canvas(self, canvas: Any, summary_label: Any, view: FrameTimeView | None) -> None:
        """Render one immutable view into a supplied, already-created Canvas."""

        canvas.delete("all")
        if view is None or not view.points:
            summary_label.configure(text="保存済みの可視化データがありません")
            canvas.create_text(
                18,
                78,
                anchor="w",
                text="フレームタイムのread modelを表示できませんでした。基本統計は利用できます。",
                fill=_COLORS["muted"],
                font=(_FONT, 9),
            )
            return

        width = max(int(canvas.winfo_width()), 760)
        height = max(int(canvas.winfo_height()), 156)
        left, top, right, bottom = 44, 14, 16, 26
        plot_width = max(width - left - right, 1)
        plot_height = max(height - top - bottom, 1)
        values = tuple(point.frame_time_ms for point in view.points)
        minimum = min(values)
        maximum = max(values)
        if math.isclose(minimum, maximum):
            minimum = max(0.0, minimum - 1.0)
            maximum += 1.0
        else:
            padding = (maximum - minimum) * 0.08
            minimum = max(0.0, minimum - padding)
            maximum += padding

        def point_xy(index: int, value: float) -> tuple[float, float]:
            x = left + (plot_width * index / max(len(view.points) - 1, 1))
            ratio = (value - minimum) / max(maximum - minimum, 1e-9)
            return x, top + plot_height * (1.0 - ratio)

        for ratio in (0.0, 0.5, 1.0):
            y = top + plot_height * ratio
            canvas.create_line(left, y, width - right, y, fill=_COLORS["border"], width=1)
        canvas.create_text(
            left - 8,
            top,
            anchor="e",
            text=f"{maximum:.1f}",
            fill=_COLORS["muted"],
            font=(_FONT, 8),
        )
        canvas.create_text(
            left - 8,
            top + plot_height,
            anchor="e",
            text=f"{minimum:.1f}",
            fill=_COLORS["muted"],
            font=(_FONT, 8),
        )
        coordinates = [coordinate for index, point in enumerate(view.points) for coordinate in point_xy(index, point.frame_time_ms)]
        if len(coordinates) >= 4:
            canvas.create_line(*coordinates, fill=_COLORS["accent"], width=2, smooth=False)
        for index, point in enumerate(view.points):
            if not point.stutter_candidate:
                continue
            x, y = point_xy(index, point.frame_time_ms)
            canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=_COLORS["danger"], outline="")
        if view.frame_time_p95_ms is not None:
            p95_y = point_xy(0, min(maximum, max(minimum, view.frame_time_p95_ms)))[1]
            canvas.create_line(
                left,
                p95_y,
                width - right,
                p95_y,
                fill=_COLORS["warning"],
                dash=(4, 3),
                width=1,
            )
        summary_label.configure(
            text=f"{view.total_samples:,} samples  /  p95 {view.frame_time_p95_ms:.1f} ms"
            if view.frame_time_p95_ms is not None
            else f"{view.total_samples:,} samples"
        )

    def _abandon_capture(self, *, stop: bool) -> None:
        """Release the live handle, stopping an owned collector in the background."""

        orchestrator = self._orchestrator
        handle = self._handle
        self._handle = None
        self._orchestrator = None
        if not stop or orchestrator is None or handle is None:
            return
        worker = threading.Thread(
            target=self._stop_abandoned_capture,
            args=(orchestrator, handle),
            name="PerfLensAbandonCapture",
            daemon=True,
        )
        worker.start()

    @staticmethod
    def _stop_abandoned_capture(orchestrator: SessionOrchestrator, handle: SessionHandle) -> None:
        try:
            orchestrator.stop(handle)
        except Exception:
            # The UI has already returned to the selection page; a stop error
            # must not crash the daemon thread or hide the original failure.
            pass

    def _finish_failed(self, error: BaseException) -> None:
        self._cancel_analysis_watchdog()
        needs_stop = self._state in {"preparing", "capturing"}
        self._stop_hotkey.stop()
        self._cancel_capture_timers()
        self._cancel_animation_timers()
        self._restore_window()
        self._set_state("selecting")
        self._set_status("計測または解析に失敗しました")
        self._show_selection_error(str(error))
        self._abandon_capture(stop=needs_stop)
        self._capture_pid = None
        self._pending_candidate = None
        self._capture_focus_warning = None
        self._refresh_button.configure(state="normal")
        self._start_button.configure(state="disabled")
        if self._save_summary_button is not None:
            self._save_summary_button.configure(state="disabled")
        if self._save_ai_prompt_button is not None:
            self._save_ai_prompt_button.configure(state="disabled")
        if self._copy_prompt_button is not None:
            self._copy_prompt_button.configure(state="disabled")
        if self._save_report_button is not None:
            self._save_report_button.configure(state="disabled")
        if self._open_folder_button is not None:
            self._open_folder_button.configure(state="disabled")
        if self._save_as_run_button is not None:
            self._save_as_run_button.configure(state="disabled", text="計測として保存")

    def _new_capture(self) -> None:
        self._last_result = None
        self._last_presentation = None
        if self._save_summary_button is not None:
            self._save_summary_button.configure(state="disabled")
        if self._save_ai_prompt_button is not None:
            self._save_ai_prompt_button.configure(state="disabled")
        if self._copy_prompt_button is not None:
            self._copy_prompt_button.configure(state="disabled")
        if self._save_report_button is not None:
            self._save_report_button.configure(state="disabled")
        if self._open_folder_button is not None:
            self._open_folder_button.configure(state="disabled")
        if self._save_as_run_button is not None:
            self._save_as_run_button.configure(state="disabled", text="計測として保存")
        self._show_selection_error("")
        self._set_state("selecting")
        self._set_status("次の計測対象を選択してください")
        self._refresh()

    def _open_history_browser(self) -> None:
        """Show manifest-backed history without opening Raw or CSV data."""

        if self._state != "selecting":
            return
        if self._history_window is not None:
            try:
                self._history_window.deiconify()
                self._history_window.lift()
            except self._tk.TclError:
                self._history_window = None
            else:
                self._refresh_history_browser()
                return

        window = self._tk.Toplevel(self.root)
        window.title("保存済みの計測  /  PerfLens")
        window.geometry("820x620")
        window.minsize(680, 500)
        window.transient(self.root)
        self._history_window = window

        shell = self._ttk.Frame(window, style="App.TFrame", padding=(18, 16))
        shell.pack(fill="both", expand=True)
        header = self._ttk.Frame(shell, style="App.TFrame")
        header.pack(fill="x", pady=(0, 10))
        self._ttk.Label(header, text="保存済みの計測", style="PageTitle.TLabel").pack(side="left")
        self._ttk.Button(
            header,
            text="↻ 更新",
            command=self._refresh_history_browser,
            style="Secondary.TButton",
        ).pack(side="right")
        self._history_open_button = self._ttk.Button(
            header,
            text="再解析して表示",
            command=self._open_selected_history,
            style="Primary.TButton",
            state="disabled",
        )
        self._history_open_button.pack(side="right", padx=(0, 8))
        self._history_export_button = self._ttk.Button(
            header,
            text="Run JSONを保存",
            command=self._save_history_run_json,
            style="Secondary.TButton",
            state="disabled",
        )
        self._history_export_button.pack(side="right", padx=(0, 8))
        self._history_ai_prompt_button = self._ttk.Button(
            header,
            text="AI分析文をコピー",
            command=self._copy_history_ai_prompt,
            style="Secondary.TButton",
            state="disabled",
        )
        self._history_ai_prompt_button.pack(side="right", padx=(0, 8))
        self._history_ai_prompt_save_button = self._ttk.Button(
            header,
            text="AI分析文を保存",
            command=self._save_history_ai_prompt,
            style="Secondary.TButton",
            state="disabled",
        )
        self._history_ai_prompt_save_button.pack(side="right", padx=(0, 8))
        self._history_compare_button = self._ttk.Button(
            header,
            text="2件を比較",
            command=self._compare_selected_history,
            style="Secondary.TButton",
            state="disabled",
        )
        self._history_compare_button.pack(side="right", padx=(0, 8))
        self._history_status = self._ttk.Label(
            shell,
            text="Run manifestから読み込みます。CSVは開きません。",
            style="Body.TLabel",
        )
        self._history_status.pack(anchor="w", pady=(0, 10))

        filters = self._ttk.Frame(shell, style="App.TFrame")
        filters.pack(fill="x", pady=(0, 10))
        self._history_application_var = self._tk.StringVar(value="")
        self._ttk.Label(filters, text="アプリ", style="Body.TLabel").pack(side="left")
        self._ttk.Entry(
            filters,
            textvariable=self._history_application_var,
            width=16,
            style="Search.TEntry",
        ).pack(side="left", padx=(5, 12))
        self._history_state_var = self._tk.StringVar(value="すべて")
        self._ttk.Label(filters, text="状態", style="Body.TLabel").pack(side="left")
        self._ttk.Combobox(
            filters,
            textvariable=self._history_state_var,
            values=("すべて", "planned", "collecting", "collected", "normalized", "analyzed", "failed"),
            state="readonly",
            width=13,
        ).pack(side="left", padx=(5, 12))
        self._history_started_after_var = self._tk.StringVar(value="")
        self._ttk.Label(filters, text="開始日", style="Body.TLabel").pack(side="left")
        self._ttk.Entry(
            filters,
            textvariable=self._history_started_after_var,
            width=11,
            style="Search.TEntry",
        ).pack(side="left", padx=(5, 4))
        self._ttk.Label(filters, text="〜", style="Body.TLabel").pack(side="left")
        self._history_started_before_var = self._tk.StringVar(value="")
        self._ttk.Entry(
            filters,
            textvariable=self._history_started_before_var,
            width=11,
            style="Search.TEntry",
        ).pack(side="left", padx=(4, 12))
        self._ttk.Button(
            filters,
            text="適用",
            command=self._apply_history_filters,
            style="Secondary.TButton",
        ).pack(side="right")
        self._ttk.Button(
            filters,
            text="クリア",
            command=self._clear_history_filters,
            style="Secondary.TButton",
        ).pack(side="right", padx=(0, 6))

        card = self._ttk.Frame(shell, style="Card.TFrame", padding=8)
        card.pack(fill="both", expand=True)
        columns = ("application", "state", "started", "artifacts", "run_id")
        tree = self._ttk.Treeview(card, columns=columns, show="headings", selectmode="extended")
        headings = {
            "application": "アプリケーション",
            "state": "状態",
            "started": "開始時刻",
            "artifacts": "Artifact",
            "run_id": "Run ID",
        }
        widths = {"application": 190, "state": 92, "started": 165, "artifacts": 72, "run_id": 245}
        for column in columns:
            tree.heading(column, text=headings[column])
            tree.column(column, width=widths[column], anchor="w", stretch=column in {"application", "run_id"})
        tree.bind("<<TreeviewSelect>>", self._on_history_selected)
        scrollbar = self._ttk.Scrollbar(card, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self._history_tree = tree

        self._history_detail = self._ttk.Label(
            shell,
            text="一覧から計測を選ぶと、Runの保存状態を表示します。",
            style="InsetBody.TLabel",
            wraplength=760,
        )
        self._history_detail.pack(fill="x", pady=(10, 0), padx=2)
        chart_header = self._ttk.Frame(shell, style="App.TFrame")
        chart_header.pack(fill="x", pady=(12, 0))
        self._ttk.Label(chart_header, text="フレームタイム推移", style="Body.TLabel").pack(side="left")
        self._history_frame_time_summary = self._ttk.Label(
            chart_header,
            text="履歴を選んで再解析してください",
            style="Subtitle.TLabel",
        )
        self._history_frame_time_summary.pack(side="right")
        self._history_frame_time_canvas = self._tk.Canvas(
            shell,
            height=156,
            background=_COLORS["surface"],
            highlightthickness=0,
            borderwidth=0,
        )
        self._history_frame_time_canvas.pack(fill="x", pady=(7, 0))
        window.protocol("WM_DELETE_WINDOW", self._close_history_browser)
        self._refresh_history_browser()

    def _open_comparison_window(self, baseline_run_id: str, target_run_id: str) -> None:
        """Create the comparison renderer without exposing Raw artifacts."""

        if self._comparison_window is not None:
            self._close_comparison_window()
        window = self._tk.Toplevel(self.root)
        window.title("Run比較  /  PerfLens")
        window.geometry("900x600")
        window.minsize(720, 460)
        window.transient(self.root)
        self._comparison_window = window

        shell = self._ttk.Frame(window, style="App.TFrame", padding=(18, 16))
        shell.pack(fill="both", expand=True)
        header = self._ttk.Frame(shell, style="App.TFrame")
        header.pack(fill="x", pady=(0, 8))
        self._ttk.Label(header, text="Runを比較", style="PageTitle.TLabel").pack(side="left")
        self._comparison_summary = self._ttk.Label(
            header,
            text="比較を準備しています…",
            style="Status.TLabel",
        )
        self._comparison_summary.pack(side="right")
        self._comparison_save_button = self._ttk.Button(
            header,
            text="比較JSONを保存",
            command=self._save_comparison_json,
            style="Secondary.TButton",
            state="disabled",
        )
        self._comparison_save_button.pack(side="right", padx=(0, 10))
        self._comparison_detail = self._ttk.Label(
            shell,
            text=(
                f"Baseline: {baseline_run_id}\n"
                f"Target: {target_run_id}\n"
                "Raw Runをworkerで再解析し、決定論的な比較結果を作成しています。"
            ),
            style="InsetBody.TLabel",
            wraplength=840,
            justify="left",
        )
        self._comparison_detail.pack(fill="x", pady=(0, 12), padx=2)
        self._comparison_detail_base_text = (
            f"Baseline: {baseline_run_id}\n"
            f"Target: {target_run_id}\n"
            "Raw Runをworkerで再解析し、決定論的な比較結果を作成しています。"
        )

        card = self._ttk.Frame(shell, style="Card.TFrame", padding=8)
        card.pack(fill="both", expand=True)
        columns = ("metric", "baseline", "target", "delta", "relative", "unit")
        tree = self._ttk.Treeview(card, columns=columns, show="headings", selectmode="browse")
        headings = {
            "metric": "指標",
            "baseline": "Baseline",
            "target": "Target",
            "delta": "差分",
            "relative": "相対差",
            "unit": "単位 / 定義",
        }
        widths = {"metric": 190, "baseline": 105, "target": 105, "delta": 105, "relative": 105, "unit": 170}
        for column in columns:
            tree.heading(column, text=headings[column])
            tree.column(column, width=widths[column], anchor="w", stretch=column in {"metric", "unit"})
        scrollbar = self._ttk.Scrollbar(card, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self._comparison_tree = tree
        window.protocol("WM_DELETE_WINDOW", self._close_comparison_window)

    def _close_comparison_window(self) -> None:
        window = self._comparison_window
        self._comparison_window = None
        self._comparison_summary = None
        self._comparison_detail = None
        self._comparison_tree = None
        self._comparison_save_button = None
        self._comparison_view = None
        self._comparison_detail_base_text = ""
        self._cancel_history_etl_request()
        self._history_request_token += 1
        if self._history_compare_button is not None:
            self._history_compare_button.configure(
                state="normal"
                if len(self._history_selected_run_ids) == 2
                and all(
                    self._history_items.get(run_id) is not None
                    and self._history_items[run_id].has_raw_capture
                    for run_id in self._history_selected_run_ids
                )
                else "disabled"
            )
        if window is not None:
            try:
                window.destroy()
            except self._tk.TclError:
                pass

    def _cancel_history_etl_request(self) -> None:
        event = getattr(self, "_history_etl_cancel_event", None)
        if event is not None:
            event.set()
        self._history_etl_cancel_event = None

    def _close_history_browser(self) -> None:
        window = self._history_window
        self._history_window = None
        self._close_comparison_window()
        self._history_tree = None
        self._history_items.clear()
        self._history_all_items = ()
        self._history_application_var = None
        self._history_state_var = None
        self._history_started_after_var = None
        self._history_started_before_var = None
        self._history_open_button = None
        self._history_export_button = None
        self._history_ai_prompt_button = None
        self._history_ai_prompt_save_button = None
        self._history_compare_button = None
        self._history_frame_time_canvas = None
        self._history_frame_time_summary = None
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_reanalysis = None
        self._history_etl_analysis = None
        self._history_selected_run_id = None
        self._history_selected_run_ids = ()
        self._cancel_history_etl_request()
        self._history_request_token += 1
        if window is not None:
            try:
                window.destroy()
            except self._tk.TclError:
                pass

    def _refresh_history_browser(self) -> None:
        tree = self._history_tree
        if tree is None:
            return
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_reanalysis = None
        self._history_etl_analysis = None
        self._history_selected_run_id = None
        self._history_selected_run_ids = ()
        self._cancel_history_etl_request()
        self._history_request_token += 1
        if self._comparison_window is not None:
            self._close_comparison_window()
        if self._history_open_button is not None:
            self._history_open_button.configure(state="disabled")
        if self._history_export_button is not None:
            self._history_export_button.configure(state="disabled")
        if self._history_ai_prompt_button is not None:
            self._history_ai_prompt_button.configure(state="disabled")
        if self._history_ai_prompt_save_button is not None:
            self._history_ai_prompt_save_button.configure(state="disabled")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="disabled")
        if self._history_status is not None:
            self._history_status.configure(text="履歴を読み込み中…")
            try:
                self.root.update_idletasks()
            except self._tk.TclError:
                pass
        try:
            manifests = self._load_history_manifests()
            items = build_session_browser(manifests)
        except (ArtifactStoreError, CatalogError, OSError, ValueError, VisualizationError) as exc:
            self._history_all_items = ()
            self._history_items.clear()
            for item in tree.get_children():
                tree.delete(item)
            self._history_status.configure(text=f"履歴を読み込めません: {exc}")
            if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
                self._draw_frame_time_canvas(
                    self._history_frame_time_canvas,
                    self._history_frame_time_summary,
                    None,
                )
            return
        self._history_all_items = items
        self._apply_history_filters()

    def _platform_store(self) -> FilesystemArtifactStore:
        if self._history_store is None:
            self._history_store = FilesystemArtifactStore(default_platform_root())
        return self._history_store

    def _load_history_manifests(self) -> tuple[RunManifest, ...]:
        """Load history from the metadata catalog, rebuilding it from manifests when needed."""

        platform_root = default_platform_root()
        store = self._platform_store()
        catalog = self._history_catalog
        if catalog is None:
            try:
                catalog = SQLiteCatalog(platform_root / "catalog.sqlite")
                self._history_catalog = catalog
            except CatalogError:
                self._history_catalog = None
                manifests, skipped = store.list_manifests_lenient(limit=10000)
                self._history_skipped_count = skipped
                return manifests

        try:
            manifests = catalog.list_manifests(limit=10000)
            catalog_count = catalog.count_runs()
        except CatalogError:
            manifests = ()
            catalog_count = -1
        disk_count = store.count_run_directories()
        if manifests and catalog_count == disk_count:
            self._history_catalog_ready = True
            self._history_skipped_count = 0
            return manifests

        manifests, skipped = store.list_manifests_lenient(limit=10000)
        self._history_skipped_count = skipped
        try:
            catalog.rebuild(manifests)
        except CatalogError:
            self._history_catalog_ready = False
        else:
            self._history_catalog_ready = True
        return manifests

    def _register_history_manifest(self, manifest: RunManifest | None) -> None:
        """Keep an initialized history catalog current after a successful capture."""

        if manifest is None or self._history_catalog is None or not self._history_catalog_ready:
            return
        try:
            self._history_catalog.register_manifest(manifest)
        except CatalogError:
            self._history_catalog_ready = False

    def _apply_history_filters(self) -> None:
        """Render a filtered manifest projection and invalidate old selection work."""

        tree = self._history_tree
        if tree is None:
            return
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_reanalysis = None
        self._history_etl_analysis = None
        self._history_selected_run_id = None
        self._history_selected_run_ids = ()
        self._cancel_history_etl_request()
        self._history_request_token += 1
        if self._comparison_window is not None:
            self._close_comparison_window()
        if self._history_open_button is not None:
            self._history_open_button.configure(state="disabled")
        if self._history_export_button is not None:
            self._history_export_button.configure(state="disabled")
        if self._history_ai_prompt_button is not None:
            self._history_ai_prompt_button.configure(state="disabled")
        if self._history_ai_prompt_save_button is not None:
            self._history_ai_prompt_save_button.configure(state="disabled")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="disabled")
        try:
            application_query = self._history_application_var.get() if self._history_application_var is not None else ""
            state_value = self._history_state_var.get() if self._history_state_var is not None else "すべて"
            started_after = self._parse_history_date(
                self._history_started_after_var.get() if self._history_started_after_var is not None else "",
            )
            started_before = self._parse_history_date(
                self._history_started_before_var.get() if self._history_started_before_var is not None else "",
                end_of_day=True,
            )
            filtered = filter_session_browser(
                self._history_all_items,
                application_query=application_query,
                state=None if state_value in {"", "すべて"} else state_value,
                started_after=started_after,
                started_before=started_before,
            )
        except (ValueError, VisualizationError) as exc:
            self._history_items.clear()
            for item in tree.get_children():
                tree.delete(item)
            self._history_status.configure(text=f"絞り込み条件が不正です: {exc}  ·  一覧をクリアしました")
            self._history_detail.configure(text="日付はYYYY-MM-DD形式で入力してください。条件を修正して再度適用してください。")
            if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
                self._draw_frame_time_canvas(
                    self._history_frame_time_canvas,
                    self._history_frame_time_summary,
                    None,
                )
            return

        for item in tree.get_children():
            tree.delete(item)
        self._history_items = {item.run_id: item for item in filtered}
        tree.tag_configure("stripe", background=_COLORS["stripe"])
        for index, item in enumerate(filtered):
            started = item.started_at.astimezone().strftime("%Y-%m-%d %H:%M") if item.started_at else "-"
            tree.insert(
                "",
                "end",
                iid=item.run_id,
                values=(item.application_name, item.state, started, item.artifact_count, item.run_id),
                tags=("stripe",) if index % 2 else (),
            )
        self._history_status.configure(
            text=(
                f"表示 {len(filtered)} / {len(self._history_all_items)}件  ·  "
                "manifestのみ読み込み"
                + (f"  ·  読込不可 {self._history_skipped_count}件" if self._history_skipped_count else "")
            )
        )
        self._history_detail.configure(text="一覧から計測を選ぶと、Runの保存状態を表示します。")
        if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
            self._draw_frame_time_canvas(
                self._history_frame_time_canvas,
                self._history_frame_time_summary,
                None,
            )

    def _clear_history_filters(self) -> None:
        for variable in (
            self._history_application_var,
            self._history_started_after_var,
            self._history_started_before_var,
        ):
            if variable is not None:
                variable.set("")
        if self._history_state_var is not None:
            self._history_state_var.set("すべて")
        self._apply_history_filters()

    @staticmethod
    def _parse_history_date(value: str, *, end_of_day: bool = False) -> datetime | None:
        if not isinstance(value, str):
            raise ValueError("日付は文字列で指定してください")
        normalized = value.strip()
        if not normalized:
            return None
        try:
            day = datetime.strptime(normalized, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError("日付はYYYY-MM-DD形式で指定してください") from exc
        local_timezone = datetime.now().astimezone().tzinfo
        return datetime.combine(
            day,
            datetime_time.max if end_of_day else datetime_time.min,
            tzinfo=local_timezone,
        )

    def _on_history_selected(self, _event: Any = None) -> None:
        tree = self._history_tree
        if tree is None:
            return
        selection = tuple(tree.selection())
        selected = tuple(
            item for item in (self._history_items.get(run_id) for run_id in selection) if item is not None
        )
        new_ids = tuple(item.run_id for item in selected)
        if (
            new_ids == self._history_selected_run_ids
            and (self._history_loading_run_id is not None or self._history_loading_run_ids)
        ):
            return
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_reanalysis = None
        self._history_etl_analysis = None
        self._history_selected_run_ids = tuple(item.run_id for item in selected)
        self._history_selected_run_id = selected[0].run_id if len(selected) == 1 else None
        self._cancel_history_etl_request()
        self._history_request_token += 1
        if self._comparison_window is not None:
            self._close_comparison_window()
        history_export_button = getattr(self, "_history_export_button", None)
        if not selected:
            self._history_selected_run_id = None
            if self._history_open_button is not None:
                self._history_open_button.configure(state="disabled")
            if history_export_button is not None:
                history_export_button.configure(state="disabled")
            history_ai_prompt_button = getattr(self, "_history_ai_prompt_button", None)
            if history_ai_prompt_button is not None:
                history_ai_prompt_button.configure(state="disabled")
            history_ai_prompt_save_button = getattr(self, "_history_ai_prompt_save_button", None)
            if history_ai_prompt_save_button is not None:
                history_ai_prompt_save_button.configure(state="disabled")
            if self._history_compare_button is not None:
                self._history_compare_button.configure(state="disabled")
            return

        can_open = len(selected) == 1 and selected[0].has_raw_capture
        can_compare = len(selected) == 2 and all(item.has_raw_capture for item in selected)
        if self._history_open_button is not None:
            self._history_open_button.configure(state="normal" if can_open else "disabled")
        if history_export_button is not None:
            history_export_button.configure(state="disabled")
        history_ai_prompt_button = getattr(self, "_history_ai_prompt_button", None)
        if history_ai_prompt_button is not None:
            history_ai_prompt_button.configure(state="disabled")
        history_ai_prompt_save_button = getattr(self, "_history_ai_prompt_save_button", None)
        if history_ai_prompt_save_button is not None:
            history_ai_prompt_save_button.configure(state="disabled")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="normal" if can_compare else "disabled")
        if len(selected) == 1:
            item = selected[0]
            environment = item.environment_id or "なし"
            machine = item.machine_id or "なし"
            self._history_detail.configure(
                text=(
                    f"{item.application_name}  ·  状態 {item.state}  ·  "
                    f"Artifact {item.artifact_count}件  ·  Raw {'あり' if item.has_raw_capture else 'なし'}  ·  "
                    f"Analysis {'あり' if item.has_analysis else 'なし'}  ·  Environment {environment}  ·  Machine {machine}\n"
                    f"Run ID: {item.run_id}"
                )
            )
        else:
            names = " / ".join(item.application_name for item in selected)
            self._history_detail.configure(
                text=(
                    f"{len(selected)}件を選択中: {names}\n"
                    "2件選択時は、開始時刻の古いRunをBaseline、新しいRunをTargetとして比較します。"
                )
            )

    def _open_selected_history(self) -> None:
        tree = self._history_tree
        if tree is None:
            return
        selection = tuple(tree.selection())
        item = self._history_items.get(selection[0]) if len(selection) == 1 else None
        if item is None or not item.has_raw_capture:
            return
        if self._history_loading_run_id is not None or self._history_loading_run_ids:
            self._history_status.configure(text="前の再解析が終わるまでお待ちください")
            return
        self._cancel_history_etl_request()
        self._history_request_token += 1
        self._history_reanalysis = None
        self._history_etl_analysis = None
        if self._history_export_button is not None:
            self._history_export_button.configure(state="disabled")
        if self._history_ai_prompt_button is not None:
            self._history_ai_prompt_button.configure(state="disabled")
        if self._history_ai_prompt_save_button is not None:
            self._history_ai_prompt_save_button.configure(state="disabled")
        request_token = self._history_request_token
        cancellation_event = threading.Event()
        self._history_etl_cancel_event = cancellation_event
        self._history_loading_run_id = item.run_id
        self._history_loading_run_ids = (item.run_id,)
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="disabled")
        if self._history_open_button is not None:
            self._history_open_button.configure(state="disabled")
        self._history_status.configure(text=f"{item.application_name} を再解析しています…")
        self._history_detail.configure(
            text="Raw Runと保存済みETLをworkerで再解析しています。抽出器の処理は履歴選択変更で中止します。"
        )
        if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
            self._draw_frame_time_canvas(
                self._history_frame_time_canvas,
                self._history_frame_time_summary,
                None,
            )
        worker = threading.Thread(
            target=self._load_history_run,
            args=(item.run_id, request_token, cancellation_event),
            name="PerfLensHistoryAnalysis",
            daemon=True,
        )
        worker.start()

    def _compare_selected_history(self) -> None:
        tree = self._history_tree
        if tree is None:
            return
        selection = tuple(tree.selection())
        selected = tuple(
            item for item in (self._history_items.get(run_id) for run_id in selection) if item is not None
        )
        if len(selected) != 2 or not all(item.has_raw_capture for item in selected):
            return
        if self._history_loading_run_id is not None or self._history_loading_run_ids:
            self._history_status.configure(text="前の再解析が終わるまでお待ちください")
            return
        run_ids = self._comparison_run_ids(selected)
        self._history_selected_run_ids = run_ids
        self._history_selected_run_id = None
        self._history_loading_run_id = None
        self._history_loading_run_ids = run_ids
        self._cancel_history_etl_request()
        self._history_etl_analysis = None
        self._open_comparison_window(*run_ids)
        self._history_request_token += 1
        request_token = self._history_request_token
        self._history_status.configure(text="2つのRunを比較しています…")
        if self._history_open_button is not None:
            self._history_open_button.configure(state="disabled")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="disabled")
        worker = threading.Thread(
            target=self._load_history_comparison,
            args=(run_ids, request_token),
            name="PerfLensHistoryComparison",
            daemon=True,
        )
        worker.start()

    @staticmethod
    def _comparison_run_ids(items: tuple[SessionBrowserItem, ...]) -> tuple[str, str]:
        """Choose a deterministic Baseline (old) and Target (new) pair."""

        if len(items) != 2:
            raise ValueError("比較対象は2件必要です")
        ordered = sorted(
            items,
            key=lambda item: (
                item.started_at.timestamp() if item.started_at is not None else float("-inf"),
                item.run_id,
            ),
        )
        return ordered[0].run_id, ordered[1].run_id

    def _load_history_run(
        self,
        run_id: str,
        request_token: int,
        cancellation_event: threading.Event | None = None,
    ) -> None:
        try:
            from .visualization import build_frame_time_view

            store = self._platform_store()
            result = ReanalysisService(store).analyze(run_id)
            view = build_frame_time_view(result.manifest, result.dataset, result.report)
            try:
                etl_analysis = EtlHistoryAnalysisService(store).analyze(
                    run_id,
                    cancellation_event=cancellation_event,
                )
            except Exception:
                etl_analysis = skipped_outcome("failed", "analysis_failed", run_id=run_id)
            # Event facts are computed here (worker thread), not on the Tk
            # thread: Answer JSON is tiny but episode extraction plus the
            # gameplay recompute scale with frame count.
            event_facts: tuple[object, object, str | None] | None = None
            try:
                facts = _history_event_facts(store, result)
                if facts[0] is not None or facts[1] is not None or facts[2] is not None:
                    event_facts = facts
            except Exception:
                event_facts = None
        except Exception as exc:
            self._worker_events.put(("history_failed", (run_id, request_token, exc)))
        else:
            self._worker_events.put(("history_succeeded", (run_id, request_token, view, result, etl_analysis, event_facts)))

    def _load_history_comparison(self, run_ids: tuple[str, str], request_token: int) -> None:
        try:
            store = self._platform_store()
            service = ReanalysisService(store)
            inputs: list[ComparisonInput] = []
            for run_id in run_ids:
                result = service.analyze(run_id)
                inputs.append(
                    ComparisonInput(
                        result.manifest.run,
                        result.manifest.environment,
                        result.manifest.machine,
                        result.report,
                    )
                )
            comparison = DeterministicComparisonEngine().compare(inputs[0], inputs[1])
            view = build_comparison_view(comparison)
        except Exception as exc:
            self._worker_events.put(("history_comparison_failed", (run_ids, request_token, exc)))
        else:
            self._worker_events.put(("history_comparison_succeeded", (run_ids, request_token, view)))

    def _finish_history_succeeded(
        self,
        run_id: str,
        request_token: int,
        view: FrameTimeView,
        reanalysis: ReanalysisResult | None = None,
        etl_analysis: EtlAnalysisOutcome | None = None,
        event_facts: tuple[object, object, str | None] | None = None,
    ) -> None:
        if (
            self._history_loading_run_id != run_id
            or self._history_selected_run_id != run_id
            or self._history_request_token != request_token
        ):
            return
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_event_facts_result = event_facts
        self._history_reanalysis = reanalysis
        self._history_etl_analysis = etl_analysis
        if self._history_window is None or self._history_tree is None:
            return
        item = self._history_items.get(run_id)
        if item is None:
            return
        if self._history_open_button is not None:
            self._history_open_button.configure(state="normal")
        history_export_button = getattr(self, "_history_export_button", None)
        if history_export_button is not None:
            history_export_button.configure(state="normal" if reanalysis is not None else "disabled")
        history_ai_prompt_button = getattr(self, "_history_ai_prompt_button", None)
        if history_ai_prompt_button is not None:
            history_ai_prompt_button.configure(state="normal" if reanalysis is not None else "disabled")
        history_ai_prompt_save_button = getattr(self, "_history_ai_prompt_save_button", None)
        if history_ai_prompt_save_button is not None:
            history_ai_prompt_save_button.configure(state="normal" if reanalysis is not None else "disabled")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(
                state="normal"
                if len(self._history_selected_run_ids) == 2
                and all(
                    self._history_items.get(run_id) is not None
                    and self._history_items[run_id].has_raw_capture
                    for run_id in self._history_selected_run_ids
                )
                else "disabled"
            )
        self._history_status.configure(text=f"{item.application_name} の再解析が完了しました")
        detail = (
            f"Run ID: {run_id}  ·  {view.total_samples:,} samples  ·  "
            f"p95 {view.frame_time_p95_ms:.1f} ms"
            if view.frame_time_p95_ms is not None
            else f"Run ID: {run_id}  ·  {view.total_samples:,} samples"
        )
        manifest = getattr(reanalysis, "manifest", None)
        environment = getattr(manifest, "environment", None)
        if reanalysis is not None and environment is not None:
            history_fg = environment.attributes.get("frame_generation")
            if history_fg == "on":
                detail += "\nフレーム生成（FG）: 有効（平均FPSには生成フレームが含まれます）"
            elif history_fg == "off":
                detail += "\nフレーム生成（FG）: 無効"
        etl_detail = _etl_analysis_summary(etl_analysis)
        if etl_detail:
            detail += "\n\n" + etl_detail
        gameplay_detail = _history_gameplay_text(event_facts)
        if gameplay_detail:
            detail += "\n\n" + gameplay_detail
        self._history_detail.configure(text=detail)
        if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
            self._draw_frame_time_canvas(
                self._history_frame_time_canvas,
                self._history_frame_time_summary,
                view,
            )

    def _finish_history_comparison_succeeded(
        self,
        run_ids: tuple[str, str],
        request_token: int,
        view: ComparisonView,
    ) -> None:
        if (
            self._history_loading_run_ids != run_ids
            or self._history_selected_run_ids != run_ids
            or self._history_request_token != request_token
        ):
            return
        self._history_loading_run_ids = None
        self._comparison_view = view
        if self._history_window is None or self._comparison_window is None or self._comparison_tree is None:
            return
        baseline = self._history_items.get(view.baseline_run_id)
        target = self._history_items.get(view.target_run_id)
        if baseline is None or target is None:
            return
        for item in self._comparison_tree.get_children():
            self._comparison_tree.delete(item)
        self._comparison_tree.tag_configure("stripe", background=_COLORS["stripe"])
        for index, metric in enumerate(view.metrics):
            self._comparison_tree.insert(
                "",
                "end",
                values=(
                    metric.key,
                    self._format_comparison_value(metric.baseline_value),
                    self._format_comparison_value(metric.target_value),
                    self._format_comparison_value(metric.delta),
                    self._format_comparison_relative(metric.relative_delta),
                    f"{metric.unit} / {metric.definition_version}",
                ),
                tags=("stripe",) if index % 2 else (),
            )
        if self._comparison_summary is not None:
            self._comparison_summary.configure(
                text="比較可能" if view.compatible else "比較注意 / 非互換",
                foreground=_COLORS["accent"] if view.compatible else _COLORS["warning"],
            )
        warning_text = ""
        if view.warnings:
            warning_text = "\n警告:\n" + "\n".join(
                f"{'⚠' if warning.blocking else '・'} {warning.code}: {warning.message}"
                for warning in view.warnings
            )
        self._comparison_detail_base_text = (
            f"Baseline  {baseline.application_name}  ({view.baseline_run_id})\n"
            f"Target    {target.application_name}  ({view.target_run_id})\n"
            f"{len(view.metrics)} metrics  ·  定義・単位・証拠を保持した比較結果"
            f"{warning_text}"
        )
        self._comparison_detail.configure(text=self._comparison_detail_base_text)
        if self._comparison_save_button is not None:
            self._comparison_save_button.configure(state="normal")
        self._history_status.configure(text="Run比較が完了しました")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="normal")

    def _finish_history_comparison_failed(
        self,
        run_ids: tuple[str, ...],
        request_token: int,
        error: BaseException,
    ) -> None:
        if (
            self._history_loading_run_ids != run_ids
            or self._history_selected_run_ids != run_ids
            or self._history_request_token != request_token
        ):
            return
        self._history_loading_run_ids = None
        self._comparison_view = None
        if self._comparison_save_button is not None:
            self._comparison_save_button.configure(state="disabled")
        if self._comparison_window is None:
            return
        if self._comparison_summary is not None:
            self._comparison_summary.configure(text="比較に失敗しました", foreground=_COLORS["danger"])
        if self._comparison_detail is not None:
            self._comparison_detail.configure(text=f"Run比較を完了できませんでした。\n{error}")
        self._history_status.configure(text="Run比較に失敗しました")
        if self._history_compare_button is not None:
            self._history_compare_button.configure(state="normal")

    @staticmethod
    def _format_comparison_value(value: int | float | None) -> str:
        if value is None:
            return "—"
        return f"{float(value):.3f}" if abs(float(value)) < 100 else f"{float(value):.1f}"

    @staticmethod
    def _format_comparison_relative(value: float | None) -> str:
        if value is None:
            return "—"
        return f"{value * 100:+.2f}%"

    def _finish_history_failed(self, run_id: str, request_token: int, error: BaseException) -> None:
        if (
            self._history_loading_run_id != run_id
            or self._history_selected_run_id != run_id
            or self._history_request_token != request_token
        ):
            return
        self._history_loading_run_id = None
        self._history_loading_run_ids = None
        self._history_reanalysis = None
        self._history_etl_analysis = None
        if request_token == self._history_request_token:
            self._history_etl_cancel_event = None
        if self._history_window is None:
            return
        if self._history_open_button is not None:
            self._history_open_button.configure(state="normal")
        if self._history_export_button is not None:
            self._history_export_button.configure(state="disabled")
        history_ai_prompt_button = getattr(self, "_history_ai_prompt_button", None)
        if history_ai_prompt_button is not None:
            history_ai_prompt_button.configure(state="disabled")
        history_ai_prompt_save_button = getattr(self, "_history_ai_prompt_save_button", None)
        if history_ai_prompt_save_button is not None:
            history_ai_prompt_save_button.configure(state="disabled")
        self._history_status.configure(text="履歴の再解析に失敗しました")
        self._history_detail.configure(text=f"Run ID: {run_id}\n{error}")
        if self._history_frame_time_canvas is not None and self._history_frame_time_summary is not None:
            self._draw_frame_time_canvas(
                self._history_frame_time_canvas,
                self._history_frame_time_summary,
                None,
            )

    def _copy_ai_prompt(self) -> None:
        result = self._last_result
        if result is None:
            return
        try:
            episodes_json, gameplay = _live_event_payloads(getattr(self, "_event_state", None))
            if gameplay is not None or episodes_json is not None:
                try:
                    prompt = _rebuild_session_prompt(
                        self._session_root, result, gameplay, episodes_json
                    )
                except (AiPromptError, OSError, UnicodeError, ValueError, self._tk.TclError):
                    prompt = result.paths.ai_prompt_path.read_text(encoding="utf-8")
            else:
                prompt = result.paths.ai_prompt_path.read_text(encoding="utf-8")
            self.root.clipboard_clear()
            self.root.clipboard_append(prompt)
            self._set_status("AI分析文をクリップボードへコピーしました")
        except (OSError, UnicodeError, self._tk.TclError) as exc:
            self._messagebox.showerror("コピーできません", str(exc))

    def _save_ai_prompt(self) -> None:
        """Save the completed session's existing AI handoff without reading Raw."""

        result = self._last_result
        if result is None:
            self._messagebox.showinfo(
                "AI分析文を保存できません",
                "計測結果がないため、AI分析文を保存できません。",
            )
            return
        try:
            prompt_path = result.paths.ai_prompt_path
            if prompt_path.is_symlink() or not prompt_path.is_file():
                raise OSError("AI分析文ファイルが通常のファイルではありません")
            episodes_json, gameplay = _live_event_payloads(getattr(self, "_event_state", None))
            if gameplay is not None or episodes_json is not None:
                try:
                    prompt = _rebuild_session_prompt(
                        self._session_root, result, gameplay, episodes_json
                    )
                except (AiPromptError, OSError, UnicodeError, ValueError, self._tk.TclError):
                    prompt = prompt_path.read_text(encoding="utf-8")
            else:
                prompt = prompt_path.read_text(encoding="utf-8")
            selected = self._filedialog.asksaveasfilename(
                parent=self.root,
                title="PerfLens AI分析文を保存",
                defaultextension=".md",
                filetypes=(
                    ("Markdownファイル", "*.md"),
                    ("テキストファイル", "*.txt"),
                    ("すべてのファイル", "*.*"),
                ),
                initialfile=f"{result.paths.session_id}-ai-analysis.md",
            )
        except (OSError, UnicodeError, self._tk.TclError) as exc:
            self._messagebox.showerror("AI分析文を保存できません", str(exc))
            return
        if not isinstance(selected, str) or not selected.strip():
            return
        try:
            output = write_text_export(
                selected,
                prompt,
                protected_roots=(default_platform_root(), self._session_root, result.paths.directory),
            )
        except (AutomationError, OSError, TypeError, UnicodeError, ValueError) as exc:
            self._messagebox.showerror("AI分析文を保存できません", str(exc))
            return
        self._set_status(f"AI分析文を保存しました  ·  {output}")
        base_text = getattr(self, "_result_output_base_text", "")
        self._result_output.configure(text=f"{base_text}\nAI分析文  {output}")

    def _save_summary_json(self) -> None:
        """Save the completed Run's bounded, Raw-free summary from the GUI."""

        result = self._last_result
        reanalysis = result.platform_reanalysis if result is not None else None
        if result is None or reanalysis is None:
            self._messagebox.showinfo(
                "概要JSONを保存できません",
                "Platform解析結果がないため、Raw-free概要JSONを作成できません。",
            )
            return
        try:
            selected = self._filedialog.asksaveasfilename(
                parent=self.root,
                title="PerfLens概要JSONを保存",
                defaultextension=".json",
                filetypes=(("JSONファイル", "*.json"), ("すべてのファイル", "*.*")),
                initialfile=f"{result.paths.session_id}-summary.json",
            )
        except (OSError, self._tk.TclError) as exc:
            self._messagebox.showerror("保存先を選べません", str(exc))
            return
        if not isinstance(selected, str) or not selected.strip():
            return
        try:
            episode_facts, gameplay_facts = _live_event_payloads(
                getattr(self, "_event_state", None)
            )
            payload = build_run_export(
                reanalysis, episode_facts=episode_facts, gameplay_facts=gameplay_facts
            )
            output = write_json_export(
                selected,
                payload,
                protected_roots=(default_platform_root(), self._session_root, result.paths.directory),
            )
        except (AutomationError, OSError, TypeError, ValueError) as exc:
            self._messagebox.showerror("概要JSONを保存できません", str(exc))
            return
        self._set_status(f"概要JSONを保存しました  ·  {output}")
        base_text = getattr(self, "_result_output_base_text", "")
        suffix = f"\n概要JSON  {output}"
        self._result_output.configure(text=f"{base_text}{suffix}")

    def _save_history_run_json(self) -> None:
        """Save a worker-produced historical Run result without rereading Raw."""

        reanalysis = getattr(self, "_history_reanalysis", None)
        if reanalysis is None:
            self._messagebox.showinfo(
                "Run JSONを保存できません",
                "単一Runの再解析が完了していないため、Run JSONを作成できません。",
            )
            return
        try:
            selected = self._filedialog.asksaveasfilename(
                parent=self.root,
                title="PerfLens Run JSONを保存",
                defaultextension=".json",
                filetypes=(("JSONファイル", "*.json"), ("すべてのファイル", "*.*")),
                initialfile="perflens-run-summary.json",
            )
        except (OSError, self._tk.TclError) as exc:
            self._messagebox.showerror("保存先を選べません", str(exc))
            return
        if not isinstance(selected, str) or not selected.strip():
            return
        try:
            stored = getattr(self, "_history_event_facts_result", None)
            episode_facts = stored[0] if stored is not None else None
            gameplay_facts = stored[1] if stored is not None else None
            payload = build_run_export(
                reanalysis, episode_facts=episode_facts, gameplay_facts=gameplay_facts
            )
            output = write_json_export(
                selected,
                payload,
                protected_roots=(default_platform_root(), self._session_root),
            )
        except (AutomationError, OSError, TypeError, ValueError) as exc:
            self._messagebox.showerror("Run JSONを保存できません", str(exc))
            return
        self._set_status(f"Run JSONを保存しました  ·  {output}")
        history_status = getattr(self, "_history_status", None)
        if history_status is not None:
            history_status.configure(text=f"Run JSONを保存しました  ·  {output}")

    def _copy_history_ai_prompt(self) -> None:
        """Copy a source-neutral historical Run prompt without rereading Raw."""

        reanalysis = getattr(self, "_history_reanalysis", None)
        if reanalysis is None:
            self._messagebox.showinfo(
                "AI分析文をコピーできません",
                "単一Runの再解析が完了していないため、AI分析文を作成できません。",
            )
            return
        try:
            stored = getattr(self, "_history_event_facts_result", None)
            episode_facts = stored[0] if stored is not None else None
            gameplay_facts = stored[1] if stored is not None else None
            prompt = generate_reanalysis_ai_prompt(
                reanalysis, gameplay=gameplay_facts, episodes=episode_facts
            )
            self.root.clipboard_clear()
            self.root.clipboard_append(prompt)
        except (AiPromptError, OSError, UnicodeError, self._tk.TclError) as exc:
            self._messagebox.showerror("AI分析文をコピーできません", str(exc))
            return
        self._set_status("履歴RunのAI分析文をクリップボードへコピーしました")

    def _save_history_ai_prompt(self) -> None:
        """Save a historical Run prompt without rereading Raw or CSV."""

        reanalysis = getattr(self, "_history_reanalysis", None)
        if reanalysis is None:
            self._messagebox.showinfo(
                "AI分析文を保存できません",
                "単一Runの再解析が完了していないため、AI分析文を保存できません。",
            )
            return
        try:
            selected = self._filedialog.asksaveasfilename(
                parent=self.root,
                title="PerfLens AI分析文を保存",
                defaultextension=".md",
                filetypes=(
                    ("Markdownファイル", "*.md"),
                    ("テキストファイル", "*.txt"),
                    ("すべてのファイル", "*.*"),
                ),
                initialfile="perflens-ai-analysis.md",
            )
        except (OSError, self._tk.TclError) as exc:
            self._messagebox.showerror("保存先を選べません", str(exc))
            return
        if not isinstance(selected, str) or not selected.strip():
            return
        try:
            stored = getattr(self, "_history_event_facts_result", None)
            episode_facts = stored[0] if stored is not None else None
            gameplay_facts = stored[1] if stored is not None else None
            prompt = generate_reanalysis_ai_prompt(
                reanalysis, gameplay=gameplay_facts, episodes=episode_facts
            )
            output = write_text_export(
                selected,
                prompt,
                protected_roots=(default_platform_root(), self._session_root),
            )
        except (
            AiPromptError,
            AutomationError,
            OSError,
            TypeError,
            UnicodeError,
            ValueError,
        ) as exc:
            self._messagebox.showerror("AI分析文を保存できません", str(exc))
            return
        self._set_status(f"履歴RunのAI分析文を保存しました  ·  {output}")
        history_status = getattr(self, "_history_status", None)
        if history_status is not None:
            history_status.configure(text=f"AI分析文を保存しました  ·  {output}")

    def _save_comparison_json(self) -> None:
        """Save the current validated comparison view without opening Raw Storage."""

        view = getattr(self, "_comparison_view", None)
        if view is None:
            self._messagebox.showinfo(
                "比較JSONを保存できません",
                "比較が完了していないため、比較JSONを作成できません。",
            )
            return
        try:
            selected = self._filedialog.asksaveasfilename(
                parent=self.root,
                title="PerfLens比較JSONを保存",
                defaultextension=".json",
                filetypes=(("JSONファイル", "*.json"), ("すべてのファイル", "*.*")),
                initialfile="perflens-comparison-summary.json",
            )
        except (OSError, self._tk.TclError) as exc:
            self._messagebox.showerror("保存先を選べません", str(exc))
            return
        if not isinstance(selected, str) or not selected.strip():
            return
        try:
            payload = build_comparison_export(view)
            output = write_json_export(
                selected,
                payload,
                protected_roots=(default_platform_root(), self._session_root),
            )
        except (AutomationError, OSError, TypeError, ValueError) as exc:
            self._messagebox.showerror("比較JSONを保存できません", str(exc))
            return
        self._set_status(f"比較JSONを保存しました  ·  {output}")
        base_text = getattr(self, "_comparison_detail_base_text", "")
        self._comparison_detail.configure(text=f"{base_text}\n比較JSON  {output}")

    def _open_session_folder(self) -> None:
        result = self._last_result
        if result is None:
            return
        try:
            if os.name == "nt":
                os.startfile(str(result.paths.directory))  # type: ignore[attr-defined]
            else:
                self._messagebox.showinfo(
                    "PerfLens",
                    f"セッション保存先:\n{result.paths.directory}",
                )
        except OSError as exc:
            self._messagebox.showerror("フォルダーを開けません", str(exc))

    def _open_csv_file(self) -> None:
        """Analyze one external PresentMon-compatible CSV (works on every OS)."""

        if self._state not in {"selecting", "results"}:
            return
        try:
            selected = self._filedialog.askopenfilename(
                parent=self.root,
                title="解析するCSVを選択",
                filetypes=(("CSVファイル", "*.csv"), ("すべてのファイル", "*.*")),
            )
        except (AttributeError, OSError, self._tk.TclError):
            return
        if not selected:
            return
        self._start_csv_analysis(Path(selected))

    def _start_csv_analysis(self, path: Path) -> None:
        if self._handle is not None:
            self._messagebox.showinfo("PerfLens", "計測中はCSVを読み込めません")
            return
        self._cancel_capture_timers()
        self._stop_hotkey.stop()
        self._capture_process.configure(text=path.name)
        self._capture_state.configure(text="CSVを解析中")
        self._capture_elapsed.configure(text="--:--")
        self._capture_message.configure(
            text="CSVを読み込み、フレームタイムと負荷を解析しています。大きなファイルでは少し待ってください。"
        )
        self._capture_shortcut.configure(text="ゲームの計測は行っていません。")
        self._stop_button.configure(state="disabled")
        self._set_state("analyzing")
        self._set_status(f"CSVを解析しています  ·  {path.name}")
        self._schedule_analysis_watchdog()
        worker = threading.Thread(
            target=self._analyze_csv_worker,
            args=(path,),
            name="PerfLensCsvAnalysis",
            daemon=True,
        )
        worker.start()

    def _analyze_csv_worker(self, path: Path) -> None:
        try:
            presentation, capture, analysis = analyze_capture_file_with_data(path)
        except BaseException as exc:
            self._worker_events.put(("presentation_failed", exc))
        else:
            self._worker_events.put(("presentation_succeeded", (presentation, capture, analysis)))

    def _finish_presentation(
        self,
        presentation: AnalysisPresentation,
        capture: CaptureData | None = None,
        analysis: AnalysisResult | None = None,
    ) -> None:
        self._cancel_analysis_watchdog()
        self._restore_window()
        if self._help_window is not None:
            self._close_help_window()
        self._last_result = None
        if capture is not None and analysis is not None:
            self._setup_event_state(
                capture,
                analysis.summary.stutter_threshold_ms,
                None,
            )
        else:
            self._event_state = None
            for frame in (self._event_question_frame, self._event_gameplay_frame):
                if frame is not None:
                    try:
                        frame.pack_forget()
                    except self._tk.TclError:
                        pass
        self._render_presentation(presentation)
        self._set_state("results")
        self._set_status(
            f"解析完了  ·  {presentation.total_samples:,}フレーム  ·  {presentation.title}"
        )
        self._refresh_button.configure(state="normal")
        try:
            self.root.after_idle(lambda: self._result_canvas.yview_moveto(0))
        except self._tk.TclError:
            pass

    def _open_sample(self) -> None:
        if self._state not in {"selecting", "results"} or self._handle is not None:
            return
        try:
            presentation = build_demo_presentation()
        except Exception as exc:
            self._messagebox.showerror("サンプルを表示できません", str(exc))
            return
        self._finish_presentation(presentation)

    def _save_csv_as_run(self) -> None:
        presentation = self._last_presentation
        if (
            presentation is None
            or presentation.kind != "csv"
            or presentation.path is None
            or self._csv_import_running
        ):
            return
        self._csv_import_running = True
        self._save_as_run_button.configure(state="disabled", text="保存しています…")
        self._set_status("CSVを保存済みの計測へ追加しています…")
        worker = threading.Thread(
            target=self._import_csv_worker,
            args=(presentation.path,),
            name="PerfLensCsvImport",
            daemon=True,
        )
        worker.start()

    def _import_csv_worker(self, path: Path) -> None:
        try:
            manifest = import_csv_run(self._platform_store(), path)
        except BaseException as exc:
            self._worker_events.put(("csv_import_failed", exc))
        else:
            self._worker_events.put(("csv_import_succeeded", manifest))

    def _finish_csv_import(self, manifest: RunManifest) -> None:
        self._csv_import_running = False
        self._save_as_run_button.configure(state="disabled", text="保存済み")
        self._history_catalog_ready = False
        self._set_status("保存済みの計測に追加しました")
        self._carry_event_answers_to_run(manifest.run.run_id)
        try:
            run_dir = self._platform_store().answers_path(manifest.run.run_id).parent
        except (ArtifactStoreError, OSError, ValueError):
            run_dir = None
        state = getattr(self, "_event_state", None)
        if isinstance(state, dict) and run_dir is not None:
            # Later answers go straight to the saved Run: the results screen
            # keeps working after save-as-run instead of silently dropping
            # new answers.
            state["answers_dir"] = run_dir
        if self._history_window is not None:
            self._refresh_history_browser()
        self._result_output.configure(
            text=(
                f"{self._result_output_base_text}\n"
                f"保存済みRun: {manifest.run.run_id}"
            )
        )

    def _finish_csv_import_failed(self, error: BaseException) -> None:
        self._csv_import_running = False
        self._save_as_run_button.configure(state="normal", text="計測として保存")
        self._set_status("CSVを保存済みの計測へ追加できませんでした")
        self._messagebox.showerror("保存できません", str(error))

    def _carry_event_answers_to_run(self, run_id: str) -> None:
        """Persist in-memory event answers next to a freshly saved Run.

        CSV results keep answers in memory only (there is no session
        directory); saving as Run is what makes them durable and visible
        from history.
        """

        state = self._event_state
        if state is None or not state["answers"]:
            return
        try:
            target = self._platform_store().answers_path(run_id)
        except (ArtifactStoreError, OSError, ValueError) as exc:
            self._set_status(f"回答の保存に失敗しました: {exc}")
            return
        for answer in state["answers"]:
            try:
                write_answer(target.parent, answer)
            except EventAnswersError as exc:
                self._set_status(f"回答の保存に失敗しました: {exc}")
                return
        self._set_status("回答も保存済みの計測へ引き継ぎました")

    def _save_report_markdown(self) -> None:
        presentation = self._last_presentation
        if presentation is None:
            return
        try:
            selected = self._filedialog.asksaveasfilename(
                parent=self.root,
                title="解析レポートを保存",
                defaultextension=".md",
                initialfile="PerfLens-report.md",
                filetypes=(("Markdown", "*.md"), ("テキスト", "*.txt")),
            )
        except (AttributeError, OSError, self._tk.TclError):
            return
        if not selected:
            return
        try:
            # Never let the report replace its own source: for CSV imports
            # presentation.path is the imported file, for sessions it already
            # sits inside the protected session root.
            protected = (default_platform_root(), self._session_root)
            source_path = getattr(presentation, "path", None)
            if source_path is not None:
                protected = (*protected, source_path)
            destination = write_text_export(
                Path(selected),
                presentation.to_markdown(),
                protected_roots=protected,
            )
        except Exception as exc:
            self._messagebox.showerror("レポートを保存できません", str(exc))
            return
        self._set_status(f"レポートを保存しました  ·  {destination}")

    def _center_window(self) -> None:
        try:
            self.root.update_idletasks()
            scale = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
            self._ui_scale = scale
            screen_width = self.root.winfo_screenwidth()
            screen_height = self.root.winfo_screenheight()
            width = min(int(1200 * scale), max(900, screen_width - 60))
            height = min(int(820 * scale), max(620, screen_height - 100))
            min_width = min(int(980 * scale), width)
            min_height = min(int(680 * scale), height)
            self.root.minsize(min_width, min_height)
            x = max(0, (screen_width - width) // 2)
            y = max(0, (screen_height - height) // 3)
            self.root.geometry(f"{width}x{height}+{x}+{y}")
        except self._tk.TclError:
            pass

    def _open_help_window(self) -> None:
        if self._state in {"preparing", "capturing", "analyzing"}:
            self._set_status("計測中はヘルプを開けません。停止後に確認してください")
            return
        if self._help_window is not None:
            try:
                self._help_window.deiconify()
                self._help_window.lift()
                return
            except self._tk.TclError:
                self._help_window = None
        window = self._tk.Toplevel(self.root)
        window.title("PerfLens の使い方")
        window.geometry("880x720")
        window.minsize(680, 520)
        window.transient(self.root)
        self._help_window = window
        shell = self._ttk.Frame(window, style="App.TFrame", padding=(18, 16))
        shell.pack(fill="both", expand=True)
        header = self._ttk.Frame(shell, style="App.TFrame")
        header.pack(fill="x", pady=(0, 10))
        self._ttk.Label(header, text="PerfLens の使い方", style="PageTitle.TLabel").pack(side="left")
        self._ttk.Button(
            header,
            text="CSVを解析",
            command=self._open_csv_file,
            style="Secondary.TButton",
        ).pack(side="right")
        self._ttk.Button(
            header,
            text="サンプルで試す",
            command=self._open_sample,
            style="Secondary.TButton",
        ).pack(side="right", padx=(0, 8))
        text = self._tk.Text(
            shell,
            wrap="word",
            background=_COLORS["surface"],
            foreground=_COLORS["text"],
            selectbackground="#1e4a5c",
            selectforeground=_COLORS["text"],
            insertbackground=_COLORS["accent"],
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            font=(_FONT, 10),
            padx=18,
            pady=14,
            spacing1=2,
            spacing3=4,
        )
        scrollbar = self._ttk.Scrollbar(
            shell, orient="vertical", command=text.yview, style="Vertical.TScrollbar"
        )
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y", pady=(0, 0))
        text.pack(side="left", fill="both", expand=True)
        text.tag_configure("h1", font=(_FONT, 14, "bold"), foreground=_COLORS["accent"], spacing1=10, spacing3=6)
        text.tag_configure("h2", font=(_FONT, 11, "bold"), foreground=_COLORS["text"], spacing1=8, spacing3=3)
        text.tag_configure("body", font=(_FONT, 10), foreground=_COLORS["text"], lmargin1=4, lmargin2=4)
        text.tag_configure("muted", font=(_FONT, 9), foreground=_COLORS["muted"], lmargin1=4, lmargin2=4)
        for tag, content in _HELP_SECTIONS:
            text.insert("end", content, tag)
        text.configure(state="disabled")
        window.protocol("WM_DELETE_WINDOW", self._close_help_window)

    def _close_help_window(self) -> None:
        if self._help_window is None:
            return
        try:
            self._help_window.destroy()
        except self._tk.TclError:
            pass
        self._help_window = None

    def _on_help_key(self, _event: Any = None) -> str:
        self._open_help_window()
        return "break"

    def _on_open_csv_key(self, _event: Any = None) -> str:
        self._open_csv_file()
        return "break"

    def _on_result_page_up(self, _event: Any = None) -> str | None:
        if self._state != "results":
            return None
        self._result_canvas.yview_scroll(-1, "pages")
        return "break"

    def _on_result_page_down(self, _event: Any = None) -> str | None:
        if self._state != "results":
            return None
        self._result_canvas.yview_scroll(1, "pages")
        return "break"

    def _on_escape(self, _event: Any = None) -> str | None:
        if self._state == "capturing":
            self._stop()
            return "break"
        if self._state == "preparing":
            self._cancel_preparing_capture()
            return "break"
        return None

    def _on_refresh_key(self, _event: Any = None) -> str:
        self._refresh()
        return "break"

    def _set_state(self, state: UiState) -> None:
        self._state = state
        page_state = "capturing" if state in {"preparing", "capturing", "analyzing"} else state
        for name, page in self._pages.items():
            page.pack_forget()
            if name == page_state:
                page.pack(fill="both", expand=True)
        if state in {"selecting", "results"}:
            # Cosmetic entrance only; navigation must never depend on it.
            try:
                self._fade_in()
            except Exception:
                pass

        order = {
            "selecting": 0,
            "preparing": 1,
            "capturing": 1,
            "analyzing": 1,
            "results": 2,
        }
        current = order[state]
        for name, (number_label, title_label) in self._steps.items():
            step_index = order[name]
            if step_index == current:
                style = "StepActive.TLabel"
            elif step_index < current:
                style = "StepDone.TLabel"
            else:
                style = "StepIdle.TLabel"
            number_label.configure(style=style)
            title_label.configure(style=style)
        self._header_status.configure(
            text={
                "selecting": "READY",
                "preparing": "PREPARING",
                "capturing": "CAPTURING",
                "analyzing": "ANALYZING",
                "results": "COMPLETE",
            }[state]
        )

    def _cancel_capture_timers(self) -> None:
        for attribute in (
            "_capture_clock_after_id",
            "_capture_start_after_id",
        ):
            after_id = getattr(self, attribute)
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except self._tk.TclError:
                    pass
                setattr(self, attribute, None)
        self._capture_started_monotonic = None

    def _cancel_animation_timers(self) -> None:
        """Stop in-flight UI animations (fade, count-up, chart reveal)."""

        for attribute in (
            "_fade_after_id",
            "_metric_animation_after_id",
            "_chart_animation_after_id",
        ):
            after_id = getattr(self, attribute, None)
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except self._tk.TclError:
                    pass
                setattr(self, attribute, None)

    def _fade_in(self) -> None:
        """Fade the main window in quickly after a screen switch."""

        self._cancel_animation_timers()
        try:
            self.root.attributes("-alpha", _FADE_START_ALPHA)
        except self._tk.TclError:
            return
        self._fade_after_id = self.root.after(_FADE_INTERVAL_MS, self._fade_step)

    def _fade_step(self) -> None:
        self._fade_after_id = None
        try:
            current = float(self.root.attributes("-alpha"))
        except (self._tk.TclError, TypeError, ValueError):
            return
        step = (1.0 - _FADE_START_ALPHA) / _FADE_STEPS
        nxt = min(1.0, current + step)
        try:
            self.root.attributes("-alpha", nxt)
        except self._tk.TclError:
            return
        if nxt < 1.0:
            try:
                self._fade_after_id = self.root.after(_FADE_INTERVAL_MS, self._fade_step)
            except self._tk.TclError:
                self._fade_after_id = None

    def _animate_metrics(self, presentation: AnalysisPresentation) -> None:
        """Count metric numbers up with an ease-out; ends on exact values."""

        try:
            if self._metric_animation_after_id is not None:
                self.root.after_cancel(self._metric_animation_after_id)
        except self._tk.TclError:
            pass
        self._metric_animation_after_id = None
        jobs: list[tuple[Any, tuple[str, ...]]] = []
        for metric in presentation.metrics:
            label = self._result_metric_vars.get(metric.key)
            if label is None:
                continue
            frames = _count_up_texts(metric.value)
            try:
                label.configure(text=frames[0])
            except self._tk.TclError:
                continue
            if len(frames) > 1:
                jobs.append((label, frames))
        if jobs:
            self._metric_animation_after_id = self.root.after(
                _COUNT_UP_INTERVAL_MS, lambda: self._animate_metrics_step(jobs, 1)
            )

    def _animate_metrics_step(
        self, jobs: list[tuple[Any, tuple[str, ...]]], step: int
    ) -> None:
        self._metric_animation_after_id = None
        pending = False
        for label, frames in jobs:
            if step < len(frames):
                try:
                    label.configure(text=frames[step])
                except self._tk.TclError:
                    continue
                pending = True
        if pending:
            try:
                self._metric_animation_after_id = self.root.after(
                    _COUNT_UP_INTERVAL_MS,
                    lambda: self._animate_metrics_step(jobs, step + 1),
                )
            except self._tk.TclError:
                self._metric_animation_after_id = None

    def _animate_chart(self, presentation: AnalysisPresentation) -> None:
        """Reveal the frame-time chart progressively, ending on the full draw."""

        try:
            if self._chart_animation_after_id is not None:
                self.root.after_cancel(self._chart_animation_after_id)
        except self._tk.TclError:
            pass
        self._chart_animation_after_id = None
        self._draw_presentation_canvas(
            self._frame_time_canvas,
            self._frame_time_summary,
            presentation,
            reveal=_CHART_REVEAL_STEPS[0],
        )
        self._chart_animation_after_id = self.root.after(
            _CHART_REVEAL_INTERVAL_MS,
            lambda: self._animate_chart_step(presentation, 1),
        )

    def _animate_chart_step(self, presentation: AnalysisPresentation, step: int) -> None:
        self._chart_animation_after_id = None
        try:
            self._draw_presentation_canvas(
                self._frame_time_canvas,
                self._frame_time_summary,
                presentation,
                reveal=_CHART_REVEAL_STEPS[step],
            )
        except self._tk.TclError:
            return
        if step + 1 < len(_CHART_REVEAL_STEPS):
            try:
                self._chart_animation_after_id = self.root.after(
                    _CHART_REVEAL_INTERVAL_MS,
                    lambda: self._animate_chart_step(presentation, step + 1),
                )
            except self._tk.TclError:
                self._chart_animation_after_id = None

    def _schedule_analysis_watchdog(self) -> None:
        self._cancel_analysis_watchdog()
        self._analysis_watchdog_after_id = self.root.after(15000, self._on_analysis_slow)

    def _cancel_analysis_watchdog(self) -> None:
        after_id = self._analysis_watchdog_after_id
        if after_id is None:
            return
        try:
            self.root.after_cancel(after_id)
        except self._tk.TclError:
            pass
        self._analysis_watchdog_after_id = None

    def _on_analysis_slow(self) -> None:
        self._analysis_watchdog_after_id = None
        if self._state != "analyzing":
            return
        self._set_status("解析に時間がかかっています。大きなCSVの場合は完了までお待ちください")

    def _cancel_preparing_capture(self) -> None:
        """Cancel the hidden pre-capture phase without creating a session."""

        if self._state != "preparing":
            return
        self._stop_hotkey.stop()
        self._cancel_capture_timers()
        self._abandon_capture(stop=True)
        self._pending_candidate = None
        self._capture_pid = None
        self._capture_focus_warning = None
        self._restore_window()
        self._set_state("selecting")
        self._set_status("計測準備をキャンセルしました")
        self._refresh_button.configure(state="normal")
        self._start_button.configure(state="disabled")

    def _restore_window(self) -> None:
        try:
            self.root.deiconify()
            self.root.state("normal")
        except self._tk.TclError:
            pass

    def _set_status(self, message: str) -> None:
        self._status.configure(text=message)

    def _show_selection_error(self, message: str) -> None:
        self._show_result(message)

    def _show_result(self, message: str) -> None:
        # Keep a compact message area on the selection page instead of opening
        # a modal dialog for every empty list or recoverable error.
        if hasattr(self, "_selection_message"):
            self._selection_message.configure(text=message)

    def _close(self) -> None:
        if self._state == "capturing":
            self._messagebox.showinfo("PerfLens", "計測中です。先に計測を終了してください")
            return
        if self._state == "analyzing":
            self._messagebox.showinfo("PerfLens", "解析中です。完了までお待ちください")
            return
        if self._state == "preparing":
            self._cancel_preparing_capture()
        elif self._handle is not None:
            # Inconsistent state from an earlier UI error: stop the collector
            # rather than silently leaving it running.
            self._abandon_capture(stop=True)
        self._stop_hotkey.stop()
        if self._history_window is not None:
            self._close_history_browser()
        if self._help_window is not None:
            self._close_help_window()
        if self._history_catalog is not None:
            self._history_catalog.close()
            self._history_catalog = None
            self._history_catalog_ready = False
        if self._worker_poll_after_id is not None:
            try:
                self.root.after_cancel(self._worker_poll_after_id)
            except self._tk.TclError:
                pass
            self._worker_poll_after_id = None
        self.root.destroy()


__all__ = ["PerfLensApp", "run_gui"]
