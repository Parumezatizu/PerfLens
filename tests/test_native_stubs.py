"""Keep the generated native C++ stub surface in sync with qml/."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_native_stubs_are_generated_from_current_qml() -> None:
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "native" / "generate_stubs.py")],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    generated = result.stdout.replace("\r\n", "\n")
    committed = (REPO_ROOT / "native" / "stubs_generated.h").read_text(
        encoding="utf-8"
    ).replace("\r\n", "\n")
    assert generated == committed
