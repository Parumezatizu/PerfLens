"""SettingsBridge: QML-facing preferences, palette and strings."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6.QtCore")

from perflens.qml_settings import SettingsBridge, build_palette
from perflens.settings import Preferences, load_preferences


def bridge(tmp_path) -> SettingsBridge:
    return SettingsBridge(tmp_path / "settings.json")


def test_defaults_expose_the_adopted_theme(tmp_path) -> None:
    settings = bridge(tmp_path)
    obj = settings.qobject
    colors = obj.property("colors")
    strings = obj.property("strings")

    assert obj.property("language") == "ja"
    assert obj.property("accent") == "red"
    assert obj.property("background") == "black"
    assert obj.property("preset") == "stutter_light"
    assert "WPR" in strings["presetDesc.stutter_light"]
    assert "管理者" in strings["presetDesc.stutter_light"]
    assert colors["accent"] == "#DC2626"
    assert colors["bg"] == "#0B0C0E"
    assert colors["dark"] == "1"
    assert strings["settings.title"] == "設定"
    assert strings["result.verdict"] == "GPU側の負荷が高い可能性"


def test_language_switch_updates_strings_and_persists(tmp_path) -> None:
    path = tmp_path / "settings.json"
    settings = SettingsBridge(path)
    obj = settings.qobject

    obj.setLanguage("en")

    assert obj.property("language") == "en"
    assert obj.property("strings")["settings.title"] == "Settings"
    assert load_preferences(path).language == "en"


def test_accent_and_background_rebuild_the_palette(tmp_path) -> None:
    settings = bridge(tmp_path)
    obj = settings.qobject

    obj.setAccent("purple")
    obj.setBackground("paper")

    colors = obj.property("colors")
    assert colors["accent"] == "#7C3AED"
    assert colors["bg"] == "#F6F7F9"
    assert colors["dark"] == "0"
    assert colors["accentText"] == "#7C3AED"
    assert obj.property("isDark") is False


def test_background_options_follow_the_language(tmp_path) -> None:
    settings = bridge(tmp_path)
    obj = settings.qobject

    obj.setLanguage("en")
    labels = [option["label"] for option in obj.property("backgroundOptions")]

    assert labels[0] == "Paper"
    assert labels[-1] == "Dark blue"


def test_start_hotkey_is_validated_and_labelled(tmp_path) -> None:
    settings = bridge(tmp_path)
    obj = settings.qobject

    assert obj.setStartHotkey("Ctrl+Alt+K") is True
    assert obj.property("startHotkey") == "ctrl+alt+k"
    assert obj.property("startHotkeyLabel") == "Ctrl + Alt + K"
    assert obj.setStartHotkey("Shift+F11") is False
    assert obj.property("startHotkey") == "ctrl+alt+k"


def test_toggles_and_reset_persist(tmp_path) -> None:
    path = tmp_path / "settings.json"
    settings = SettingsBridge(path)
    obj = settings.qobject

    obj.setAutoOpenResults(False)
    obj.setStopHotkeyEnabled(False)
    obj.setPreset("compatibility")
    assert load_preferences(path).auto_open_results is False
    assert load_preferences(path).stop_hotkey_enabled is False
    assert load_preferences(path).preset == "compatibility"

    obj.resetDefaults()
    restored = load_preferences(path)
    assert restored == Preferences()
    assert obj.property("accent") == "red"
    assert obj.property("background") == "black"
    assert obj.property("preset") == "stutter_light"


def test_palette_is_deterministic() -> None:
    assert build_palette(Preferences())["accent"] == "#DC2626"


def test_trim_edges_property_and_setter(tmp_path) -> None:
    settings = bridge(tmp_path)
    obj = settings.qobject

    assert obj.property("trimEdges") is True
    obj.setTrimEdges(False)
    assert obj.property("trimEdges") is False
    assert load_preferences(tmp_path / "settings.json").trim_edges is False


def test_version_is_exposed_from_the_package(tmp_path) -> None:
    from perflens import __version__

    settings = bridge(tmp_path)
    assert settings.qobject.property("version") == __version__


def test_capture_backend_property_and_setter(tmp_path) -> None:
    settings = bridge(tmp_path)
    obj = settings.qobject

    assert obj.property("captureBackend") == "auto"
    obj.setCaptureBackend("rtss")
    assert obj.property("captureBackend") == "rtss"
    assert load_preferences(tmp_path / "settings.json").capture_backend == "rtss"
