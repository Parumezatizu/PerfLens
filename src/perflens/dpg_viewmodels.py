"""Pure view-model helpers for the Dear PyGui frontend (no widgets here).

These functions turn analysis results into friendly, game-player-oriented
Japanese copy. They are UI-toolkit agnostic and fully unit-tested.
"""

from __future__ import annotations


def verdict_tone(kind: str, confidence: str) -> tuple[str, str]:
    """Map a diagnostic kind to a big friendly title and a subtitle.

    Never asserts a root cause; "check" wording always points at the next
    thing to look at, not at a decided culprit.
    """

    titles = {
        "GPU": ("グラフィックが重めかも", "GPUまわりの負荷が高そうです。画質設定を見直してみましょう。"),
        "CPU": ("CPUが忙しそうです", "ゲーム以外のアプリを閉じると変わるかもしれません。"),
        "MIXED": ("CPUもGPUも忙しめ", "まず画質を1段下げて、もう一度計測してみましょう。"),
        "FRAME_PACING": ("カクつきのリズムが乱れています", "一定間隔で引っかかる感じはありませんか？設定の見直しが効くかもしれません。"),
        "FPS_LIMIT": ("FPS上限がかかっているかも", "CPU/GPUには余裕がありそうです。ゲーム内のFPS上限やV-Sync、ドライバ設定を確認してみましょう。"),
        "UNDETERMINED": ("はっきりした原因はつかめませんでした", "データ不足かもしれません。同じ場面でもう一度計測してみましょう。"),
    }
    title, subtitle = titles.get(kind, titles["UNDETERMINED"])
    if confidence == "LOW":
        subtitle += "（データが少なめなので、確信は低めです）"
    return title, subtitle


def format_fps(value: float | None) -> str:
    """Format an FPS number for a big display, with an explicit unknown."""

    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    import math as _math

    if not _math.isfinite(number) or number < 0:
        return "—"
    return f"{number:.0f}" if number >= 100 else f"{number:.1f}"


def format_ms(value: float | None) -> str:
    """Format a millisecond number for display, with an explicit unknown."""

    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    import math as _math

    if not _math.isfinite(number) or number < 0:
        return "—"
    return f"{number:.1f}"


def game_status_badge(is_foreground: bool, is_visible: bool, window_title: str | None) -> str:
    """Describe where the game seems to be, in player-friendly words."""

    if is_foreground:
        return "プレイ中"
    if is_visible:
        return "ウィンドウ表示中"
    if window_title:
        return "バックグラウンド"
    return "確認できません"


def gameplay_headline(included: int, excluded: int) -> str:
    """One-line summary of the gameplay-only recomputation."""

    if excluded <= 0:
        return f"通常プレイ性能（{included}フレーム）"
    return f"ロード{excluded}フレームを除いた実力（{included}フレーム）"


def history_empty_message(has_catalog: bool) -> str:
    """Friendly empty-state copy for the history screen."""

    if has_catalog:
        return "条件に合う計測がありません。絞り込みを変えてみてください。"
    return "まだ保存済みの計測がありません。計測が終わったら「計測として保存」してみましょう。"


__all__ = [
    "format_fps",
    "format_ms",
    "game_status_badge",
    "gameplay_headline",
    "history_empty_message",
    "verdict_tone",
]
