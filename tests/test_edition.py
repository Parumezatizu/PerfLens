"""Product/developer edition split and the product WPR shelving."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest


def test_source_checkout_defaults_to_developer_edition(monkeypatch) -> None:
    from perflens.edition import current_edition, edition_label, supports_wpr_diagnostics

    monkeypatch.delenv("PERFLENS_EDITION", raising=False)
    assert current_edition() == "developer"
    assert supports_wpr_diagnostics() is True
    assert edition_label() == "PerfLens Developer"


def test_product_edition_hides_wpr_preset_and_defaults_to_presentmon(monkeypatch) -> None:
    from perflens.automation import (
        AutomationError,
        builtin_capture_presets,
        get_capture_preset,
        load_capture_preset,
    )
    from perflens.cli import build_parser
    from perflens.edition import current_edition, edition_label, supports_wpr_diagnostics
    from perflens.settings import Preferences, available_presets, default_preset

    monkeypatch.setenv("PERFLENS_EDITION", "product")
    assert current_edition() == "product"
    assert supports_wpr_diagnostics() is False
    assert edition_label() == "PerfLens"
    assert Preferences().preset == "standard"
    assert Preferences(preset="stutter_light").validated().preset == "standard"
    assert available_presets() == ("standard", "compatibility")
    assert default_preset() == "standard"
    assert tuple(item.preset_id for item in builtin_capture_presets()) == (
        "standard",
        "compatibility",
    )
    with pytest.raises(AutomationError, match="製品版"):
        get_capture_preset("stutter_light")
    assert get_capture_preset("standard").diagnostics_mode == "off"
    assert build_parser().parse_args(["capture", "--pid", "1"]).preset == "standard"

    import json
    from pathlib import Path
    import tempfile

    path = Path(tempfile.mkdtemp()) / "preset.json"
    path.write_text(json.dumps({
        "preset_id": "wpr",
        "label": "WPR",
        "diagnostics_mode": "stutter_light",
    }), encoding="utf-8")
    with pytest.raises(AutomationError, match="製品版"):
        load_capture_preset(path)


def test_product_edition_settings_and_capture_bridge_hide_wpr(qt_app, monkeypatch, tmp_path) -> None:
    from perflens.qml_capture import CaptureBridge
    from perflens.qml_settings import SettingsBridge

    monkeypatch.setenv("PERFLENS_EDITION", "product")
    settings = SettingsBridge(tmp_path / "settings.json").qobject
    assert settings.property("appName") == "PerfLens"
    assert settings.property("preset") == "standard"
    assert [item["id"] for item in settings.property("presetOptions")] == [
        "standard",
        "compatibility",
    ]

    class _Controller:
        def start(self, identity, *, frame_generation="unknown", preset_id="standard", edge_trim_seconds=0.0):
            self.preset_id = preset_id
            return "handle"

        def stop(self, handle, *, timeout_seconds=10.0):
            return None

    controller = _Controller()
    bridge = CaptureBridge(
        lambda: None, None, controller_factory=lambda: controller, prepare_delay_ms=0
    ).qobject
    assert [item["id"] for item in bridge.property("presets")] == ["standard", "compatibility"]
    assert bridge.property("presetIndex") == 0


def test_developer_edition_keeps_wpr_preset_and_branding(qt_app, monkeypatch, tmp_path) -> None:
    from perflens.qml_capture import CaptureBridge
    from perflens.qml_settings import SettingsBridge

    monkeypatch.setenv("PERFLENS_EDITION", "developer")
    settings = SettingsBridge(tmp_path / "settings.json").qobject
    assert settings.property("appName") == "PerfLens Developer"
    assert settings.property("preset") == "stutter_light"
    assert [item["id"] for item in settings.property("presetOptions")] == [
        "standard",
        "compatibility",
        "stutter_light",
    ]
    bridge = CaptureBridge(
        lambda: None, None, controller_factory=lambda: None, prepare_delay_ms=0
    ).qobject
    assert [item["id"] for item in bridge.property("presets")] == [
        "standard",
        "compatibility",
        "stutter_light",
    ]
    assert bridge.property("presetIndex") == 2


def test_product_session_rejects_wpr_diagnostics_before_capture(monkeypatch, tmp_path) -> None:
    from perflens.automation import CapturePreset
    from perflens.processes import ProcessIdentity
    from perflens.session import SessionError, SessionOrchestrator

    monkeypatch.setenv("PERFLENS_EDITION", "product")
    identity = ProcessIdentity(
        4321, "game.exe", r"C:\Games\game.exe", datetime(2026, 1, 1, tzinfo=timezone.utc)
    )

    class _Provider:
        def validate_identity(self, identity) -> bool:
            return True

    class _Collector:
        def start(self, request):
            pytest.fail("product edition must not start WPR capture")

    orchestrator = SessionOrchestrator(
        tmp_path / "sessions",
        _Provider(),
        _Collector(),
        capture_preset=CapturePreset("stutter_light", "WPR", diagnostics_mode="stutter_light"),
    )
    with pytest.raises(SessionError, match="製品版"):
        orchestrator.start(identity)


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6.QtCore")
    from PySide6.QtGui import QGuiApplication

    with pytest.MonkeyPatch.context() as env:
        env.setenv("QT_QPA_PLATFORM", "offscreen")
        env.setenv("QT_QUICK_BACKEND", "software")
        env.setenv("PERFLENS_REDUCED_MOTION", "1")
        yield QGuiApplication.instance() or QGuiApplication([])
