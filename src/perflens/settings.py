"""Persisted desktop preferences for the Qt Quick frontend.

The file is deliberately small, human readable and tolerant: unknown keys
are ignored, invalid values fall back to defaults, and a broken file never
prevents the application from starting.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .edition import supports_wpr_diagnostics
from .hotkeys import HotkeyError, parse_hotkey

LANGUAGES: tuple[str, ...] = ("ja", "en")
ACCENTS: tuple[str, ...] = ("red", "teal", "blue", "indigo", "purple", "orange", "rose")
BACKGROUNDS: tuple[str, ...] = ("paper", "white", "warm", "cool", "black", "blue")
PRESETS: tuple[str, ...] = ("standard", "compatibility", "stutter_light")
FRAME_GENERATIONS: tuple[str, ...] = ("unknown", "on", "off")


def available_presets() -> tuple[str, ...]:
    """Return selectable presets for the active product/developer edition."""

    if supports_wpr_diagnostics():
        return PRESETS
    return ("standard", "compatibility")


def default_preset() -> str:
    return "stutter_light" if supports_wpr_diagnostics() else "standard"


DEFAULT_LANGUAGE = "ja"
DEFAULT_ACCENT = "red"
DEFAULT_BACKGROUND = "black"
DEFAULT_PRESET = default_preset()
DEFAULT_FRAME_GENERATION = "unknown"
DEFAULT_START_HOTKEY = "ctrl+shift+f11"
CAPTURE_EDGE_TRIM_SECONDS = 5.0
CAPTURE_BACKENDS = ("auto", "presentmon", "rtss")


def _choice(value: Any, allowed: tuple[str, ...], default: str) -> str:
    return value if isinstance(value, str) and value in allowed else default


def _boolean(value: Any, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _hotkey(value: Any, default: str) -> str:
    if not isinstance(value, str):
        return default
    try:
        return parse_hotkey(value).canonical
    except HotkeyError:
        return default


@dataclass(frozen=True)
class Preferences:
    """Application defaults shared by the settings screen and the backend."""

    language: str = DEFAULT_LANGUAGE
    accent: str = DEFAULT_ACCENT
    background: str = DEFAULT_BACKGROUND
    preset: str = field(default_factory=default_preset)
    frame_generation: str = DEFAULT_FRAME_GENERATION
    start_hotkey: str = DEFAULT_START_HOTKEY
    start_hotkey_enabled: bool = True
    stop_hotkey_enabled: bool = True
    auto_open_results: bool = True
    trim_edges: bool = True
    capture_backend: str = "auto"

    def validated(self) -> "Preferences":
        return Preferences(
            language=_choice(self.language, LANGUAGES, DEFAULT_LANGUAGE),
            accent=_choice(self.accent, ACCENTS, DEFAULT_ACCENT),
            background=_choice(self.background, BACKGROUNDS, DEFAULT_BACKGROUND),
            preset=_choice(self.preset, available_presets(), default_preset()),
            frame_generation=_choice(
                self.frame_generation, FRAME_GENERATIONS, DEFAULT_FRAME_GENERATION
            ),
            start_hotkey=_hotkey(self.start_hotkey, DEFAULT_START_HOTKEY),
            start_hotkey_enabled=_boolean(self.start_hotkey_enabled, True),
            stop_hotkey_enabled=_boolean(self.stop_hotkey_enabled, True),
            auto_open_results=_boolean(self.auto_open_results, True),
            trim_edges=_boolean(self.trim_edges, True),
            capture_backend=(
                self.capture_backend
                if self.capture_backend in CAPTURE_BACKENDS
                else "auto"
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self.validated())

    @classmethod
    def from_dict(cls, data: Any) -> "Preferences":
        if not isinstance(data, dict):
            return cls()
        return cls(
            language=data.get("language", DEFAULT_LANGUAGE),
            accent=data.get("accent", DEFAULT_ACCENT),
            background=data.get("background", DEFAULT_BACKGROUND),
            preset=data.get("preset", default_preset()),
            frame_generation=data.get("frame_generation", DEFAULT_FRAME_GENERATION),
            start_hotkey=data.get("start_hotkey", DEFAULT_START_HOTKEY),
            start_hotkey_enabled=data.get("start_hotkey_enabled", True),
            stop_hotkey_enabled=data.get("stop_hotkey_enabled", True),
            auto_open_results=data.get("auto_open_results", True),
            trim_edges=data.get("trim_edges", True),
            capture_backend=data.get("capture_backend", "auto"),
        ).validated()


DEFAULT_PREFERENCES = Preferences()


def default_settings_path() -> Path:
    """Return ``%LOCALAPPDATA%\\PerfLens\\settings.json`` or the XDG equivalent."""

    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "PerfLens" / "settings.json"


def load_preferences(path: Path | str | None = None) -> Preferences:
    """Read preferences, falling back to defaults for any problem."""

    target = Path(path) if path is not None else default_settings_path()
    try:
        raw = target.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return Preferences()
    try:
        data = json.loads(raw)
    except ValueError:
        return Preferences()
    return Preferences.from_dict(data)


def save_preferences(preferences: Preferences, path: Path | str | None = None) -> Path:
    """Atomically write preferences and return the path written."""

    target = Path(path) if path is not None else default_settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(preferences.to_dict(), ensure_ascii=False, indent=2) + "\n"
    handle, temporary = tempfile.mkstemp(
        dir=target.parent, prefix=".settings-", suffix=".json"
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except OSError:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return target
