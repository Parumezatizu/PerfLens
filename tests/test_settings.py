"""Preferences persistence and validation."""

from __future__ import annotations

import json
import os

import pytest

from perflens.settings import (
    DEFAULT_ACCENT,
    DEFAULT_BACKGROUND,
    DEFAULT_FRAME_GENERATION,
    DEFAULT_LANGUAGE,
    DEFAULT_PRESET,
    DEFAULT_START_HOTKEY,
    Preferences,
    default_settings_path,
    load_preferences,
    save_preferences,
)


def test_defaults_match_the_adopted_ui() -> None:
    preferences = Preferences()

    assert preferences.language == DEFAULT_LANGUAGE == "ja"
    assert preferences.accent == DEFAULT_ACCENT == "orange"
    assert preferences.background == DEFAULT_BACKGROUND == "blue"
    assert preferences.preset == DEFAULT_PRESET == "standard"
    assert preferences.frame_generation == DEFAULT_FRAME_GENERATION == "unknown"
    assert preferences.start_hotkey == DEFAULT_START_HOTKEY == "ctrl+shift+f11"
    assert preferences.start_hotkey_enabled is True
    assert preferences.stop_hotkey_enabled is True
    assert preferences.auto_open_results is True


def test_validation_falls_back_for_invalid_values() -> None:
    preferences = Preferences(
        language="fr",
        accent="pink",
        background="plaid",
        preset="turbo",
        frame_generation="maybe",
        start_hotkey="not-a-key",
        start_hotkey_enabled="yes",
        stop_hotkey_enabled=0,
        auto_open_results=None,
    ).validated()

    assert preferences.language == "ja"
    assert preferences.accent == "orange"
    assert preferences.background == "blue"
    assert preferences.preset == "standard"
    assert preferences.frame_generation == "unknown"
    assert preferences.start_hotkey == "ctrl+shift+f11"
    assert preferences.start_hotkey_enabled is True
    assert preferences.stop_hotkey_enabled is True
    assert preferences.auto_open_results is True


def test_start_hotkey_is_stored_canonically() -> None:
    preferences = Preferences(start_hotkey="Ctrl + Alt + K").validated()

    assert preferences.start_hotkey == "ctrl+alt+k"


def test_roundtrip_writes_atomic_json(tmp_path) -> None:
    target = tmp_path / "nested" / "settings.json"
    preferences = Preferences(language="en", background="black", accent="rose", preset="compatibility")

    written = save_preferences(preferences, target)
    loaded = load_preferences(target)

    assert written == target
    assert loaded == preferences.validated()
    assert json.loads(target.read_text(encoding="utf-8"))["language"] == "en"
    assert not list(target.parent.glob(".settings-*"))


def test_load_returns_defaults_for_missing_or_broken_files(tmp_path) -> None:
    assert load_preferences(tmp_path / "missing.json") == Preferences()

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert load_preferences(broken) == Preferences()

    partial = tmp_path / "partial.json"
    partial.write_text(json.dumps({"language": "en", "unknown": 1}), encoding="utf-8")
    loaded = load_preferences(partial)
    assert loaded.language == "en"
    assert loaded.accent == "orange"


def test_from_dict_ignores_non_mapping() -> None:
    assert Preferences.from_dict("nope") == Preferences()


def test_default_settings_path_uses_xdg_config_home(tmp_path, monkeypatch) -> None:
    if os.name == "nt":
        pytest.skip("XDG paths are POSIX-only")
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    assert default_settings_path() == tmp_path / "PerfLens" / "settings.json"


def test_trim_edges_defaults_on_and_roundtrips(tmp_path) -> None:
    assert Preferences().trim_edges is True

    target = tmp_path / "settings.json"
    save_preferences(Preferences(trim_edges=False), target)
    assert load_preferences(target).trim_edges is False


def test_capture_backend_defaults_to_presentmon_and_roundtrips(tmp_path) -> None:
    assert Preferences().capture_backend == "presentmon"

    target = tmp_path / "settings.json"
    save_preferences(Preferences(capture_backend="rtss"), target)
    assert load_preferences(target).capture_backend == "rtss"

    save_preferences(Preferences(capture_backend="bogus"), target)
    assert load_preferences(target).capture_backend == "presentmon"
