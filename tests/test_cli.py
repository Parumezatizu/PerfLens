from __future__ import annotations

from perflens.cli import _find_bundled_presentmon, build_parser


def test_parser_exposes_process_capture_and_gui_commands() -> None:
    parser = build_parser()

    assert parser.parse_args(["processes"]).command == "processes"
    assert parser.parse_args(["capture", "--pid", "42"]).command == "capture"
    assert parser.parse_args(["capture", "--preset", "compatibility"]).preset == "compatibility"
    assert parser.parse_args(["export", "--run-id", "run:1", "--output", "out.json"]).command == "export"
    assert parser.parse_args(["gui"]).command == "gui"


def test_bundled_presentmon_is_resolved_and_verified() -> None:
    bundle = _find_bundled_presentmon()

    assert bundle.version == "2.5.1"
    assert bundle.executable_path.name == "PresentMon.exe"


def test_gui_module_import_does_not_require_tkinter_at_import_time() -> None:
    from perflens.gui import PerfLensApp, run_gui

    assert PerfLensApp is not None
    assert run_gui is not None
