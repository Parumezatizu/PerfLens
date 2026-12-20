"""Small command-line entry point for the first end-to-end PerfLens flow."""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

from .automation import (
    AutomationError,
    build_run_export,
    get_capture_preset,
    load_capture_preset,
    load_threshold_rules,
    write_json_export,
    write_text_export,
)
from .artifact_store import ArtifactStoreError, FilesystemArtifactStore
from .bundle import BundleError, PresentMonBundle, load_presentmon_bundle
from .collector import CaptureError, PresentMonCliCollector
from .csv_import import CsvImportError, import_csv_run
from .reanalysis import ReanalysisResult
from .presentation import (
    AnalysisPresentation,
    PresentationError,
    analyze_capture_file,
    analyze_capture_file_with_data,
    build_demo_presentation,
)
from .analysis import AnalysisResult
from .diagnostics import detect_frame_generation_alternation, frame_generation_consistency_note
from .edition import edition_label, supports_wpr_diagnostics
from .settings import default_preset
from .events import (
    EventAnswersError,
    compute_gameplay_performance,
    extract_stall_episodes,
    frames_from_capture,
    pending_questions,
    read_answers_file,
    read_extraction_context,
)
from .models import CaptureData
from .processes import ProcessCandidate, ProcessDiscoveryError, WindowsProcessProvider
from .session import SessionError, SessionOrchestrator, default_platform_root, default_session_root
from . import __copyright__, __license__, __version__


_FRAME_GENERATION_LABELS = {"on": "有効", "off": "無効", "unknown": "未設定"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="perflens",
        description="ゲームのフレームタイムを計測し、停止後にボトルネックを解析します。",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{edition_label()} {__version__} / {__copyright__} / {__license__} License",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    processes = subparsers.add_parser("processes", help="ゲーム候補のプロセスを表示します")
    processes.add_argument(
        "--all",
        action="store_true",
        help="低スコアのバックグラウンドプロセスも表示します",
    )

    capture = subparsers.add_parser("capture", help="プロセスを計測して停止後に解析します")
    capture.add_argument("--pid", type=int, help="対象PID。省略すると候補から選択します")
    capture.add_argument(
        "--presentmon",
        type=Path,
        help="開発用のPresentMon実行ファイル。配布版では内包されたファイルを自動検出します",
    )
    capture.add_argument(
        "--session-root",
        type=Path,
        default=None,
        help="セッション保存先（Windows既定: %%LOCALAPPDATA%%\\PerfLens\\sessions）",
    )
    capture.add_argument(
        "--platform-root",
        type=Path,
        default=None,
        help="Run/Artifact保存先（Windows既定: %%LOCALAPPDATA%%\\PerfLens\\platform）",
    )
    preset_help = (
        "組み込みCapturePreset（standard=軽量 / compatibility=旧環境 / "
        "stutter_light=WPR診断・開発版のみ）"
        if supports_wpr_diagnostics()
        else "組み込みCapturePreset（standard=軽量 / compatibility=旧環境）"
    )
    capture.add_argument(
        "--preset",
        default=default_preset(),
        help=preset_help,
    )
    capture.add_argument(
        "--preset-file",
        type=Path,
        default=None,
        help="カスタムCapturePresetのJSONファイル（--presetと併用不可）",
    )
    capture.add_argument(
        "--frame-generation",
        choices=("on", "off"),
        default=None,
        help="フレーム生成（DLSS FG/FSR FG等）の有効/無効。結果表示と比較警告に使います",
    )
    export = subparsers.add_parser("export", help="保存済みRunをRawなしのJSONへ書き出します")
    export.add_argument("--run-id", required=True, help="書き出すRun ID")
    export.add_argument("--output", type=Path, required=True, help="出力JSONファイル")
    export.add_argument(
        "--platform-root",
        type=Path,
        default=None,
        help="Run/Artifact保存先（Windows既定: %%LOCALAPPDATA%%\\PerfLens\\platform）",
    )
    export.add_argument(
        "--rules",
        type=Path,
        default=None,
        help="閾値ルールJSON（評価だけを行い、外部コマンドは実行しません）",
    )
    analyze = subparsers.add_parser(
        "analyze",
        help="PresentMon形式のCSVを読み込んで解析します（ゲーム不要）",
    )
    analyze.add_argument("csv", nargs="?", type=Path, help="解析するCSVファイル")
    analyze.add_argument(
        "--demo",
        action="store_true",
        help="内蔵サンプルデータを解析します（CSV不要）",
    )
    analyze.add_argument("--json", type=Path, default=None, help="結果JSONの保存先")
    analyze.add_argument("--markdown", type=Path, default=None, help="結果レポートの保存先")
    analyze.add_argument(
        "--save-run",
        action="store_true",
        help="CSVをRaw Runとして保存し、履歴・比較で開けるようにします",
    )
    analyze.add_argument(
        "--event-answers",
        type=Path,
        default=None,
        help="イベント回答JSON（GUIで保存）を指定すると、確認済みロード区間を除いた通常プレイ性能も表示します",
    )
    gui_parser = subparsers.add_parser("gui", help="デスクトップ画面を起動します")
    gui_parser.add_argument(
        "--toolkit",
        choices=("tk", "dpg", "qml", "pocket", "b"),
        default="pocket",
        help="UI実装の選択（既定: pocket。PySide6未導入時はtkへフォールバック）",
    )
    return parser


def _qt_available() -> bool:
    """Whether the optional Qt Quick runtime can be imported.

    The pocket shell is the provisional default UI, but it stays optional so
    source installs and the Tk-based Windows bundle keep working without
    PySide6.
    """

    try:
        return importlib.util.find_spec("PySide6") is not None
    except (ImportError, ValueError):
        return False


def _effective_toolkit(toolkit: str) -> str:
    """Fall back to Tk when the default Qt Quick runtime is unavailable."""

    if toolkit == "pocket" and not _qt_available():
        return "tk"
    return toolkit


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        if args.command == "export":
            return _export(args.run_id, args.output, args.platform_root, args.rules)
        if args.command == "analyze":
            return _analyze(args.csv, args.demo, args.json, args.markdown, args.save_run, args.event_answers)
        if args.command == "gui":
            toolkit = _effective_toolkit(args.toolkit)
            if toolkit != args.toolkit:
                print(
                    "PySide6が見つからないためTk画面で起動します"
                    "（python -m pip install PySide6 で既定のpocket画面が使えます）。",
                    file=sys.stderr,
                )
            if args.toolkit in ("qml", "b") and not _qt_available():
                print(
                    "QML画面にはPySide6が必要です: python -m pip install PySide6",
                    file=sys.stderr,
                )
                return 1
            if toolkit == "dpg":
                from .dpg_app import run_dpg_gui

                return run_dpg_gui()
            if toolkit == "qml":
                from .qml_app import run_qml_gui

                return run_qml_gui()
            if toolkit == "b":
                from .qml_app import run_qml_gui

                return run_qml_gui(shell="PerfLens.qml")
            if toolkit == "pocket":
                from .qml_app import run_qml_gui

                return run_qml_gui(pocket=True)
            from .gui import run_gui

            return run_gui()
        provider = WindowsProcessProvider()
        if args.command == "processes":
            return _list_processes(provider, args.all)
        if args.command == "capture":
            return _capture(
                provider,
                args.pid,
                args.presentmon,
                args.session_root,
                args.platform_root,
                args.preset,
                args.preset_file,
                args.frame_generation,
            )
    except (
        AutomationError,
        BundleError,
        CsvImportError,
        PresentationError,
        ProcessDiscoveryError,
        CaptureError,
        SessionError,
        RuntimeError,
    ) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 2
    return 2


def _analyze(
    csv_path: Path | None,
    demo: bool,
    json_path: Path | None,
    markdown_path: Path | None,
    save_run: bool = False,
    event_answers_path: Path | None = None,
) -> int:
    if demo:
        if csv_path is not None:
            raise AutomationError("CSV指定と--demoは併用できません")
        if save_run:
            raise AutomationError("--save-runはCSV指定時だけ使用できます")
        if event_answers_path is not None:
            raise AutomationError("--event-answersはCSV指定時だけ使用できます")
        presentation = build_demo_presentation()
    else:
        if csv_path is None:
            raise AutomationError("解析するCSVを指定するか、--demoを使ってください")
        presentation, capture, analysis = analyze_capture_file_with_data(csv_path)
        _print_stall_episodes(capture, analysis, event_answers_path)
    _print_presentation(presentation)
    if save_run and csv_path is not None:
        manifest = import_csv_run(
            FilesystemArtifactStore(default_platform_root()),
            csv_path,
        )
        print(f"\n保存済みRun: {manifest.run.run_id}")
    protected = (default_platform_root(), default_session_root())
    if json_path is not None:
        json_protected = protected if csv_path is None else (*protected, csv_path)
        destination = write_json_export(json_path, presentation.to_dict(), protected_roots=json_protected)
        print(f"\nJSON: {destination}")
    if markdown_path is not None:
        markdown_protected = protected if csv_path is None else (*protected, csv_path)
        destination = write_text_export(
            markdown_path,
            presentation.to_markdown(),
            protected_roots=markdown_protected,
        )
        print(f"レポート: {destination}")
    return 0


def _print_stall_episodes(
    capture: CaptureData,
    analysis: AnalysisResult,
    event_answers_path: Path | None,
) -> None:
    """Print observed stall episodes and optional user-confirmed gameplay stats.

    Episodes are observations, never causes. Gameplay statistics appear only
    when the answers file confirms loading intervals; nothing is auto-excluded.
    """

    episodes = extract_stall_episodes(
        frames_from_capture(capture),
        stall_threshold_ms=analysis.summary.stutter_threshold_ms,
    )
    answers: tuple = ()
    if event_answers_path is not None:
        try:
            answers = read_answers_file(event_answers_path)
        except EventAnswersError as exc:
            raise AutomationError(f"イベント回答を読み込めません: {exc}") from exc
        context = read_extraction_context(event_answers_path.parent)
        stored_threshold = context.get("stall_threshold_ms") if context else None
        if (
            isinstance(stored_threshold, (int, float))
            and abs(float(stored_threshold) - analysis.summary.stutter_threshold_ms) > 1e-9
        ):
            print(
                "注意: 回答ファイルの抽出条件が現在の解析と異なるため、回答を無視します。"
                "GUIで再回答してください。"
            )
            return
    if not episodes:
        print("停止イベント候補: ありません")
        return
    print(f"停止イベント候補: {len(episodes)}件（原因の特定ではなく、確認する区間です）")
    for episode in episodes[:8]:
        print(f"  {episode.episode_id}: {episode.evidence[0]}")
        for extra in episode.evidence[1:]:
            print(f"    {extra}")
    if len(episodes) > 8:
        print(f"  ...他{len(episodes) - 8}件")
    if pending_questions(episodes, answers):
        print(
            "確認の候補が残っています。GUIの結果画面でロードかどうかを確認すると、"
            "通常プレイ性能も表示できます。"
        )
    if event_answers_path is None:
        return
    gameplay = compute_gameplay_performance(capture, episodes, answers)
    if gameplay is None:
        print("通常プレイ性能: 確認されたロード区間がないため、元の統計がそのまま適用されます")
        return
    if gameplay.summary is None:
        print(f"通常プレイ性能: {gameplay.note}")
        for interval in gameplay.excluded_intervals:
            print(
                f"  除外: {interval.start_seconds:.1f}〜{interval.end_seconds:.1f}秒 "
                f"({interval.episode_id}、根拠: {interval.basis})"
            )
        return
    summary = gameplay.summary
    print(
        f"通常プレイ性能（確認済みロード{len(gameplay.excluded_intervals)}区間・"
        f"{gameplay.excluded_frame_count}フレームを除く）:"
    )
    print(f"  平均FPS: {summary.average_fps:.2f}")
    print(f"  1% Low: {summary.one_percent_low_fps:.2f} FPS")
    print(f"  95%フレーム時間: {summary.frame_time_p95_ms:.2f} ms")
    for interval in gameplay.excluded_intervals:
        print(
            f"  除外: {interval.start_seconds:.1f}〜{interval.end_seconds:.1f}秒 "
            f"({interval.episode_id}、根拠: {interval.basis})"
        )


def _print_presentation(presentation: AnalysisPresentation) -> None:
    print(f"対象: {presentation.source_label}")
    print(f"判定: {presentation.title}（確信度: {presentation.confidence_label}）")
    print(presentation.summary)
    print()
    for metric in presentation.metrics:
        print(f"  {metric.label:<12} {metric.display:>8} {metric.unit}")
    if presentation.recommendations:
        print("\n次に試すこと:")
        for item in presentation.recommendations:
            print(f"  - {item}")
    if presentation.limitations:
        print("\n注意点:")
        for item in presentation.limitations[:5]:
            print(f"  - {item}")
    if presentation.notes:
        print("\n補足:")
        for item in presentation.notes:
            print(f"  - {item}")
    if presentation.warnings:
        print("\n警告:")
        for item in presentation.warnings[:5]:
            print(f"  - {item}")


def _list_processes(provider: WindowsProcessProvider, include_all: bool) -> int:
    candidates = provider.list_candidates(include_low_confidence=include_all)
    if not candidates:
        print("計測候補のプロセスが見つかりませんでした。--allも試してください。")
        return 1
    print("番号  スコア  PID     プロセス                         ウィンドウ")
    for index, candidate in enumerate(candidates, start=1):
        title = candidate.window_title or "-"
        print(
            f"{index:>4}  {candidate.score:>5}  {candidate.identity.pid:>6}  "
            f"{candidate.identity.name:<32}  {title}"
        )
        print(f"      理由: {', '.join(candidate.reasons) or '候補条件なし'}")
    return 0


def _capture(
    provider: WindowsProcessProvider,
    pid: int | None,
    presentmon_path: Path | None,
    session_root: Path | None,
    platform_root: Path | None = None,
    preset_name: str | None = None,
    preset_file: Path | None = None,
    frame_generation: str | None = None,
) -> int:
    frame_generation = frame_generation or "unknown"
    preset_name = preset_name or default_preset()
    # An explicit PID is an intentional user choice, so include low-score
    # candidates for that lookup while keeping automatic selection restricted
    # to the normal game-candidate threshold.
    candidates = provider.list_candidates(include_low_confidence=pid is not None)
    candidate = _select_candidate(candidates, pid)
    if candidate is None:
        raise SessionError("指定PIDに一致するプロセスが見つかりません")
    bundle: PresentMonBundle | None = None
    if presentmon_path is None:
        bundle = _find_bundled_presentmon()
        collector = PresentMonCliCollector(
            bundle.executable_path,
            expected_sha256=bundle.sha256,
            component_version=bundle.version,
            upstream_tag=bundle.upstream_tag,
            upstream_commit=bundle.commit,
        )
    else:
        collector = PresentMonCliCollector(presentmon_path)
    if preset_file is not None:
        if preset_name != default_preset():
            raise AutomationError("--preset-fileと--presetは併用できません")
        preset = load_capture_preset(preset_file)
    else:
        preset = get_capture_preset(preset_name)
    orchestrator = SessionOrchestrator(
        session_root or default_session_root(),
        provider,
        collector,
        platform_store=FilesystemArtifactStore(platform_root or default_platform_root()),
        capture_preset=preset,
    )
    from .processes import format_process_label

    handle = orchestrator.start_candidate(
        candidate,
        frame_generation=frame_generation,
        window_title=candidate.window_title,
    )
    print(f"計測中: {format_process_label(candidate.identity.name, candidate.identity.executable_path, candidate.window_title)} (PID {candidate.identity.pid})")
    print("EnterまたはCtrl+Cで計測を終了します。ゲームの操作を続けてください。")
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        print()
    result = orchestrator.stop(handle)
    summary = result.analysis.summary
    print(f"計測完了: {result.paths.directory}")
    print(f"CapturePreset: {preset.preset_id}")
    print(f"フレーム生成(FG): {_FRAME_GENERATION_LABELS.get(frame_generation, frame_generation)}")
    print(f"リアルタイムスタッター候補: {len(result.artifact.stutter_candidates)}件")
    if result.wpr_quality is not None:
        print(f"WPR Light: {result.wpr_quality.status}")
        if result.wpr_quality.etl_path:
            print(f"ETL: {result.wpr_quality.etl_path} ({result.wpr_quality.etl_size_bytes} bytes)")
    if result.etw_correlation is not None:
        print(f"ETW相関: {result.etw_correlation.status} ({len(result.etw_correlation.candidates)}件)")
        for event in result.etw_correlation.candidates[:3]:
            print(f"  candidate #{event.sequence}: confidence={event.confidence}; {', '.join(event.supporting_evidence) or 'ETW evidence not found'}")
    print(f"平均FPS: {summary.average_fps:.2f}")
    print(f"フレームタイム p95: {summary.frame_time_p95_ms:.2f} ms")
    print(f"診断: {result.diagnostic.title}（確信度: {result.diagnostic.confidence}）")
    alternation_detected, alternation_lag1 = detect_frame_generation_alternation(
        sample.gpu_busy_ms for sample in result.capture.samples
    )
    if alternation_lag1 is None:
        print("FG照合: データ不足のため自動判定を省略しました")
    else:
        consistency = frame_generation_consistency_note(frame_generation, alternation_detected)
        if consistency is not None:
            print(f"FG照合: {consistency}")
    for limitation in result.diagnostic.limitations:
        print(f"注意: {limitation}")
    for warning in result.warnings:
        print(f"警告: {warning}", file=sys.stderr)
    print(f"元CSV: {result.paths.capture_path}")
    print(f"AI詳細分析文: {result.paths.ai_prompt_path}")
    if result.platform_manifest is not None:
        print(f"Platform Run: {result.platform_manifest.run.run_id}")
    return 0


def _export(
    run_id: str,
    output: Path,
    platform_root: Path | None,
    rules_path: Path | None,
) -> int:
    from .reanalysis import ReanalysisService

    store = FilesystemArtifactStore(platform_root or default_platform_root())
    result = ReanalysisService(store).analyze(run_id)
    rules = load_threshold_rules(rules_path) if rules_path is not None else ()
    episode_facts, gameplay_facts = _run_event_facts(store, result)
    payload = build_run_export(
        result, rules=rules, episode_facts=episode_facts, gameplay_facts=gameplay_facts
    )
    # Protect the legacy session root too: exports must never land inside a
    # Raw/Platform store, whichever layout the Run came from.
    destination = write_json_export(
        output, payload, protected_roots=(store.root, default_session_root())
    )
    print(f"JSON export: {destination}")
    print(f"Run ID: {run_id}")
    print(f"閾値ルール: {len(rules)}件")
    return 0


def _run_event_facts(
    store: FilesystemArtifactStore, result: ReanalysisResult
) -> tuple[list[dict[str, object]] | None, dict[str, object] | None]:
    """Episodes + user-confirmed gameplay for one stored Run, if answered."""

    from .events import (
        engine_stutter_threshold_ms,
        episodes_to_json,
        extract_stall_episodes,
        frames_from_capture,
        gameplay_capture_from_dataset,
        gameplay_to_json,
        read_answers,
    )

    if not isinstance(result, ReanalysisResult):
        return None, None
    try:
        answers = read_answers(store.answers_path(result.manifest.run.run_id))
        if not answers:
            return None, None
        capture = gameplay_capture_from_dataset(result.dataset)
        if capture is None:
            return None, None
        threshold = engine_stutter_threshold_ms(result.report)
        if threshold is None:
            return None, None
        episodes = extract_stall_episodes(
            frames_from_capture(capture), stall_threshold_ms=threshold
        )
        gameplay = compute_gameplay_performance(capture, episodes, answers)
    except (EventAnswersError, ArtifactStoreError, OSError, ValueError):
        return None, None
    facts = episodes_to_json(episodes)
    stats = gameplay_to_json(gameplay, answers) if gameplay is not None else None
    return facts, stats


def _select_candidate(
    candidates: tuple[ProcessCandidate, ...], pid: int | None
) -> ProcessCandidate | None:
    if pid is not None:
        return next((candidate for candidate in candidates if candidate.identity.pid == pid), None)
    if not candidates:
        return None
    _list_processes_from_candidates(candidates)
    try:
        selected = int(input("計測する番号: ").strip())
    except (EOFError, KeyboardInterrupt, ValueError):
        raise SessionError("プロセス選択がキャンセルされました") from None
    if not 1 <= selected <= len(candidates):
        raise SessionError("プロセス番号が範囲外です")
    return candidates[selected - 1]


def _list_processes_from_candidates(candidates: tuple[ProcessCandidate, ...]) -> None:
    print("計測候補:")
    for index, candidate in enumerate(candidates, start=1):
        title = candidate.window_title or "-"
        print(
            f"  {index}. {candidate.identity.name} "
            f"(PID {candidate.identity.pid}, score {candidate.score}) - {title}"
        )


def _find_bundled_presentmon() -> PresentMonBundle:
    package_directory = Path(__file__).resolve().parent
    candidates = (
        package_directory / "components" / "presentmon",
        package_directory.parent / "components" / "presentmon",
        package_directory.parent.parent / "components" / "presentmon",
        Path(sys.executable).resolve().parent / "components" / "presentmon",
    )
    for directory in candidates:
        if (directory / "manifest.json").is_file():
            return load_presentmon_bundle(directory).verify(require_trusted=True)
    raise CaptureError(
        "検証済みの内包PresentMonが見つかりません。配布版を使用するか、開発時は--presentmonを指定してください"
    )
