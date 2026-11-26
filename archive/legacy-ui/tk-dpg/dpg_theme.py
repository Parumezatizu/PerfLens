"""Dear PyGui theme, palette, and font loading for the PerfLens desktop app.

Dear PyGui itself is imported lazily so Linux checkouts and CI (which never
open a window) do not need the package installed.  Only :func:`run_dpg_gui`
and the screen builders touch ``dearpygui``.
"""

from __future__ import annotations

import glob
import os
from typing import Any


PALETTE = {
    "background": (13, 21, 38),
    "panel": (22, 35, 60),
    "card": (27, 42, 71),
    "card_border": (44, 66, 95),
    "accent": (69, 214, 194),
    "accent_hover": (88, 228, 210),
    "accent_text": (7, 21, 26),
    "warning": (241, 199, 107),
    "danger": (255, 140, 140),
    "good": (88, 214, 141),
    "text": (242, 246, 255),
    "muted": (157, 177, 207),
    "plot_line": (101, 214, 196),
    "plot_stutter": (255, 140, 140),
    "plot_grid": (44, 66, 95),
}

FONT_SIZE_BODY = 20
FONT_SIZE_BIG = 40
FONT_SIZE_SMALL = 16

# Yu Gothic ships with Windows 10+; Meiryo/MSGothic cover older setups.
# (Segoe UI is intentionally absent: it has no CJK glyphs.)
_WINDOWS_FONT_CANDIDATES = (
    "YuGothM.ttc",
    "YuGothR.ttc",
    "meiryo.ttc",
    "MSGOTHIC.ttc",
)
_WINDOWS_FONTS_DIR = r"C:\Windows\Fonts"


def find_jp_font(existing_files: list[str] | None = None) -> str | None:
    """Pick a Japanese-capable font file, preferring Yu Gothic on Windows.

    ``existing_files`` is injectable for tests; when omitted, the real
    platform font directory is scanned.  Returns None when nothing suitable
    exists (Dear PyGui then falls back to its embedded font).
    """

    if existing_files is None:
        if os.name != "nt":
            return None
        try:
            existing_files = glob.glob(os.path.join(_WINDOWS_FONTS_DIR, "*.ttc"))
            existing_files += glob.glob(os.path.join(_WINDOWS_FONTS_DIR, "*.ttf"))
        except OSError:
            return None
    # An explicitly provided list is honored on any platform (for tests and
    # for callers that already scanned their own font directories).
    by_name = {
        path.replace("\\", "/").rsplit("/", 1)[-1].lower(): path
        for path in existing_files
    }
    for candidate in _WINDOWS_FONT_CANDIDATES:
        if candidate.lower() in by_name:
            return by_name[candidate.lower()]
    return None


def _dpg() -> Any:
    try:
        import dearpygui.dearpygui as dpg
    except ImportError as exc:
        raise RuntimeError(
            "Dear PyGuiがインストールされていません: pip install dearpygui"
        ) from exc
    return dpg


def build_fonts() -> dict[str, Any]:
    """Create body/big/small fonts with the best available Japanese font.

    Returns an empty dict when no Japanese font is installed; Dear PyGui
    then keeps its embedded default font (only matters on non-Windows
    machines, where the GUI is not the supported path anyway).
    """

    dpg = _dpg()
    path = find_jp_font()
    if path is None:
        return {}
    fonts: dict[str, Any] = {}
    with dpg.font_registry():
        for name, size in (
            ("body", FONT_SIZE_BODY),
            ("big", FONT_SIZE_BIG),
            ("small", FONT_SIZE_SMALL),
        ):
            with dpg.font(path, size) as font:
                pass
            fonts[name] = font
    dpg.bind_font(fonts["body"])
    return fonts


def build_theme() -> Any:
    """Build the game-launcher-like dark theme (rounded, teal accent)."""

    dpg = _dpg()
    with dpg.theme() as theme:
        with dpg.theme_component(dpg.mvAll):
            dpg.add_theme_color(dpg.mvThemeCol_WindowBg, PALETTE["background"])
            dpg.add_theme_color(dpg.mvThemeCol_ChildBg, PALETTE["panel"])
            dpg.add_theme_color(dpg.mvThemeCol_Text, PALETTE["text"])
            dpg.add_theme_color(dpg.mvThemeCol_TextDisabled, PALETTE["muted"])
            dpg.add_theme_color(dpg.mvThemeCol_Border, PALETTE["card_border"])
            dpg.add_theme_color(dpg.mvThemeCol_Button, PALETTE["card"])
            dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, PALETTE["accent_hover"][:3])
            dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, PALETTE["accent"])
            dpg.add_theme_color(dpg.mvThemeCol_FrameBg, PALETTE["card"])
            dpg.add_theme_color(dpg.mvThemeCol_FrameBgHovered, PALETTE["panel"])
            dpg.add_theme_color(dpg.mvThemeCol_FrameBgActive, PALETTE["accent"])
            dpg.add_theme_color(dpg.mvThemeCol_CheckMark, PALETTE["accent"])
            dpg.add_theme_color(dpg.mvThemeCol_Header, PALETTE["card"])
            dpg.add_theme_color(dpg.mvThemeCol_HeaderHovered, PALETTE["panel"])
            dpg.add_theme_color(dpg.mvThemeCol_HeaderActive, PALETTE["accent"])
            dpg.add_theme_color(dpg.mvThemeCol_PlotLines, PALETTE["plot_line"])
            dpg.add_theme_style(dpg.mvStyleVar_FrameRounding, 10)
            dpg.add_theme_style(dpg.mvStyleVar_WindowRounding, 12)
            dpg.add_theme_style(dpg.mvStyleVar_ChildRounding, 10)
            dpg.add_theme_style(dpg.mvStyleVar_GrabRounding, 8)
            dpg.add_theme_style(dpg.mvStyleVar_FramePadding, 12, 8)
            dpg.add_theme_style(dpg.mvStyleVar_ItemSpacing, 10, 10)
    dpg.bind_theme(theme)
    return theme


__all__ = [
    "FONT_SIZE_BIG",
    "FONT_SIZE_BODY",
    "FONT_SIZE_SMALL",
    "PALETTE",
    "build_fonts",
    "build_theme",
    "find_jp_font",
]
