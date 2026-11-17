from __future__ import annotations

import json
from pathlib import Path

from perflens.cli import _find_bundled_presentmon, build_parser, main


def test_parser_exposes_process_capture_and_gui_commands() -> None:
    parser = build_parser()

    assert parser.parse_args(["processes"]).command == "processes"
    assert parser.parse_args(["capture", "--pid", "42"]).command == "capture"
    assert parser.parse_args(["capture", "--preset", "compatibility"]).preset == "compatibility"
    assert parser.parse_args(["export", "--run-id", "run:1", "--output", "out.json"]).command == "export"
    assert parser.parse_args(["analyze", "capture.csv"]).command == "analyze"
    assert parser.parse_args(["analyze", "--demo"]).demo is True
    assert parser.parse_args(["gui"]).command == "gui"


def test_analyze_demo_prints_a_report(capsys) -> None:
    assert main(["analyze", "--demo"]) == 0

    output = capsys.readouterr().out
    assert "サンプルデータ" in output
    assert "平均FPS" in output
    assert "次に試すこと" in output


def test_analyze_writes_json_and_markdown(tmp_path: Path, capsys) -> None:
    json_path = tmp_path / "report.json"
    markdown_path = tmp_path / "report.md"

    assert main(["analyze", "--demo", "--json", str(json_path), "--markdown", str(markdown_path)]) == 0

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["kind"] == "sample"
    assert "# PerfLens 解析レポート" in markdown_path.read_text(encoding="utf-8")
    assert capsys.readouterr().out


def test_analyze_requires_a_csv_or_demo(capsys) -> None:
    assert main(["analyze"]) == 2
    assert "CSV" in capsys.readouterr().err


def test_bundled_presentmon_is_resolved_and_verified() -> None:
    bundle = _find_bundled_presentmon()

    assert bundle.version == "2.5.1"
    assert bundle.executable_path.name == "PresentMon.exe"


def test_gui_module_import_does_not_require_tkinter_at_import_time() -> None:
    from perflens.gui import PerfLensApp, run_gui

    assert PerfLensApp is not None
    assert run_gui is not None


def test_analyze_can_save_a_csv_as_a_history_run(monkeypatch, tmp_path: Path, capsys) -> None:
    import perflens.cli as cli
    from perflens.artifact_store import FilesystemArtifactStore

    platform_root = tmp_path / "platform"
    monkeypatch.setattr(cli, "default_platform_root", lambda: platform_root)
    fixture = Path(__file__).parent / "fixtures" / "presentmon_v2.csv"

    assert main(["analyze", str(fixture), "--save-run"]) == 0

    output = capsys.readouterr().out
    assert "保存済みRun:" in output
    assert len(FilesystemArtifactStore(platform_root).list_manifests()) == 1


def test_capture_accepts_frame_generation_flag() -> None:
    from perflens.cli import _FRAME_GENERATION_LABELS, build_parser

    assert _FRAME_GENERATION_LABELS == {"on": "有効", "off": "無効", "unknown": "未設定"}
    parser = build_parser()
    assert parser.parse_args(["capture", "--pid", "1", "--frame-generation", "on"]).frame_generation == "on"
    assert parser.parse_args(["capture", "--pid", "1"]).frame_generation is None


def test_analyze_refuses_to_overwrite_its_source_csv(tmp_path: Path) -> None:
    source = tmp_path / "capture.csv"
    source.write_text("FrameTime,ProcessID\n16,1\n17,1\n", encoding="utf-8")

    assert main(["analyze", str(source), "--json", str(source)]) == 2
    # The source CSV must be untouched: still the original two-row input.
    assert source.read_text(encoding="utf-8") == "FrameTime,ProcessID\n16,1\n17,1\n"


def test_analyze_reports_stall_episodes_and_applies_event_answers(tmp_path: Path, capsys) -> None:
    from perflens.analysis import AnalysisPipeline
    from perflens.csv_reader import CsvReader
    from perflens.events import (
        EventAnswer,
        current_timestamp,
        extract_stall_episodes,
        frames_from_capture,
        write_answer,
    )

    rows = ["FrameTime,ProcessID"] + ["16.6,1"] * 300 + ["501.6,1"] + ["16.6,1"] * 300
    source = tmp_path / "capture.csv"
    source.write_text("\n".join(rows) + "\n", encoding="utf-8")

    assert main(["analyze", str(source)]) == 0
    output = capsys.readouterr().out
    assert "停止イベント候補" in output
    assert "原因の特定ではなく" in output

    capture = CsvReader().read(source)
    threshold = AnalysisPipeline().run(capture).summary.stutter_threshold_ms
    episodes = extract_stall_episodes(frames_from_capture(capture), stall_threshold_ms=threshold)
    assert len(episodes) == 1
    answers_dir = tmp_path / "answers"
    write_answer(answers_dir, EventAnswer(episodes[0].episode_id, "loading", current_timestamp()))

    assert (
        main(["analyze", str(source), "--event-answers", str(answers_dir / "event_answers.json")])
        == 0
    )
    answered = capsys.readouterr().out
    assert "通常プレイ性能" in answered
    assert "user-confirmed-loading" in answered

    assert main(["analyze", str(source), "--json", str(source)]) == 2


def test_analyze_missing_event_answers_is_an_error_not_silence(tmp_path: Path) -> None:
    rows = ["FrameTime,ProcessID"] + ["16.6,1"] * 300 + ["501.6,1"] + ["16.6,1"] * 300
    source = tmp_path / "capture.csv"
    source.write_text("\n".join(rows) + "\n", encoding="utf-8")

    assert main(["analyze", str(source), "--event-answers", str(tmp_path / "nope.json")]) == 2
