"""Small command-line entry point for the first end-to-end PerfLens flow."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .artifact_store import FilesystemArtifactStore
from .bundle import BundleError, PresentMonBundle, load_presentmon_bundle
from .collector import CaptureError, PresentMonCliCollector
from .processes import ProcessCandidate, ProcessDiscoveryError, WindowsProcessProvider
from .session import SessionError, SessionOrchestrator, default_platform_root, default_session_root


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="perflens",
        description="ゲームのフレームタイムを計測し、停止後にボトルネックを解析します。",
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
    subparsers.add_parser("gui", help="デスクトップ画面を起動します")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        provider = WindowsProcessProvider()
        if args.command == "processes":
            return _list_processes(provider, args.all)
        if args.command == "capture":
            return _capture(provider, args.pid, args.presentmon, args.session_root, args.platform_root)
        if args.command == "gui":
            from .gui import run_gui

            return run_gui()
    except (BundleError, ProcessDiscoveryError, CaptureError, SessionError, RuntimeError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 2
    return 2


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
) -> int:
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
    orchestrator = SessionOrchestrator(
        session_root or default_session_root(),
        provider,
        collector,
        platform_store=FilesystemArtifactStore(platform_root or default_platform_root()),
    )
    handle = orchestrator.start_candidate(candidate)
    print(f"計測中: {candidate.identity.name} (PID {candidate.identity.pid})")
    print("EnterまたはCtrl+Cで計測を終了します。ゲームの操作を続けてください。")
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        print()
    result = orchestrator.stop(handle)
    summary = result.analysis.summary
    print(f"計測完了: {result.paths.directory}")
    print(f"平均FPS: {summary.average_fps:.2f}")
    print(f"フレームタイム p95: {summary.frame_time_p95_ms:.2f} ms")
    print(f"診断: {result.diagnostic.title}（確信度: {result.diagnostic.confidence}）")
    for limitation in result.diagnostic.limitations:
        print(f"注意: {limitation}")
    for warning in result.warnings:
        print(f"警告: {warning}", file=sys.stderr)
    print(f"元CSV: {result.paths.capture_path}")
    print(f"AI詳細分析文: {result.paths.ai_prompt_path}")
    if result.platform_manifest is not None:
        print(f"Platform Run: {result.platform_manifest.run.run_id}")
    return 0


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
