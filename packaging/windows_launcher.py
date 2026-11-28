"""GUI entry point used by the Windows PyInstaller bundle."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _prepare_qml_environment() -> None:
    """Point the frozen QML engine at the bundled PySide6 QML modules."""

    if not getattr(sys, "frozen", False):
        return
    base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    qml_root = base / "PySide6" / "qml"
    if qml_root.is_dir():
        os.environ["QML2_IMPORT_PATH"] = str(qml_root)
        os.environ["QML_IMPORT_PATH"] = str(qml_root)


_prepare_qml_environment()

from perflens.qml_app import run_qml_gui  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(run_qml_gui(pocket=True))
