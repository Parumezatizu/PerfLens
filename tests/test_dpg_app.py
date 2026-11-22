"""Regression tests for the Dear PyGui front end.

Dear PyGui is not installed on Linux/CI, so these tests exercise the pure
per-frame logic with a fake DPG module.
"""

from __future__ import annotations

import time
import types

from perflens import dpg_app


class _FakeDpg:
    def __init__(self) -> None:
        self.values: dict[str, object] = {}

    def does_item_exist(self, tag: str) -> bool:
        return tag == "__elapsed__"

    def set_value(self, tag: str, value: object) -> None:
        self.values[tag] = value


def test_tick_measuring_uses_capture_start_float(monkeypatch) -> None:
    app = object.__new__(dpg_app.DpgApp)
    app._screen = "measuring"
    app._capture = types.SimpleNamespace()
    app._handle = object()
    app._capture_started_monotonic = time.monotonic() - 65
    fake = _FakeDpg()
    monkeypatch.setattr(dpg_app, "_dpg", lambda: fake)

    app._tick()

    assert "__elapsed__" in fake.values
    assert "1:05" in str(fake.values["__elapsed__"])
