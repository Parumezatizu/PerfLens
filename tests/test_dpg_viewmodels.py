"""Unit tests for DPG theme font selection and friendly view-models."""

from __future__ import annotations

from perflens.dpg_theme import find_jp_font
from perflens.dpg_viewmodels import (
    format_fps,
    format_ms,
    game_status_badge,
    gameplay_headline,
    history_empty_message,
    verdict_tone,
)


def test_find_jp_font_prefers_yu_gothic() -> None:
    files = [
        "C:\\Windows\\Fonts\\segoeui.ttf",
        "C:\\Windows\\Fonts\\meiryo.ttc",
        "C:\\Windows\\Fonts\\YuGothR.ttc",
    ]
    assert find_jp_font(files) == "C:\\Windows\\Fonts\\YuGothR.ttc"


def test_find_jp_font_falls_back_and_handles_none() -> None:
    assert find_jp_font(["C:\\Windows\\Fonts\\segoeui.ttf"]) is None
    assert find_jp_font([]) is None


def test_verdict_tone_never_asserts_a_cause() -> None:
    for kind in ("GPU", "CPU", "MIXED", "FRAME_PACING", "UNDETERMINED", "???"):
        title, subtitle = verdict_tone(kind, "HIGH")
        assert title
        assert subtitle
        assert "確定" not in title + subtitle
    low_title, low_subtitle = verdict_tone("GPU", "LOW")
    assert "低め" in low_subtitle
    assert low_title == verdict_tone("GPU", "HIGH")[0]


def test_format_numbers_show_unknown_explicitly() -> None:
    assert format_fps(132.82) == "133"
    assert format_fps(21.02) == "21.0"
    assert format_fps(None) == "—"
    assert format_fps(float("nan")) == "—"
    assert format_fps(-1.0) == "—"
    assert format_ms(16.63) == "16.6"
    assert format_ms(None) == "—"


def test_game_status_badge_words() -> None:
    assert game_status_badge(True, True, "Game") == "プレイ中"
    assert game_status_badge(False, True, "Game") == "ウィンドウ表示中"
    assert game_status_badge(False, False, "Game") == "バックグラウンド"
    assert game_status_badge(False, False, None) == "確認できません"


def test_gameplay_headline_words() -> None:
    assert "除いた実力" in gameplay_headline(9000, 45)
    assert "45" not in gameplay_headline(9000, 0)


def test_history_empty_message_guides_next_step() -> None:
    assert "保存" in history_empty_message(False)
    assert "絞り込み" in history_empty_message(True)
