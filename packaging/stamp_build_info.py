"""Stamp the actual build toolchain versions into the Windows dist tree.

PyInstaller bundles whatever interpreter it runs under, so the SBOM's fixed
runtime versions are only trustworthy if the build environment is checked.
``build_windows.ps1`` runs this right after PyInstaller, and
``validate_windows_package.py --dist`` compares the stamped versions against
``EXPECTED_BUNDLED_VERSIONS``. A future Python/Tcl-Tk/PyInstaller upgrade
fails validation loudly instead of silently shipping a wrong SBOM.

Tcl/Tk versions are read from the library scripts PyInstaller just collected
(``_tcl_data/init.tcl`` pins ``package require -exact Tcl x.y.z`` and
``_tk_data/pkgIndex.tcl`` pins ``package ifneeded Tk x.y.z``): those measure
what is actually shipped, need no GUI or DLL loading, and work even with the
Store-edition CPython whose Tk DLL cannot load out of its sandbox (and whose
DLL version resources are stale at 8.6.2).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_TCL_PATTERN = re.compile(r"^package require -exact Tcl (\d+\.\d+\.\d+)\s*$", re.MULTILINE)
_TK_PATTERN = re.compile(r"package ifneeded Tk (\d+\.\d+\.\d+)")


def _pinned_version(path: Path, pattern: "re.Pattern[str]", label: str) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(f"cannot read {label} script {path}: {exc}") from exc
    match = pattern.search(text)
    if match is None:
        raise RuntimeError(f"cannot find a pinned version in {label} script {path}")
    return match.group(1)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: stamp_build_info.py <dist-dir>", file=sys.stderr)
        return 2
    dist = Path(argv[1])
    if not dist.is_dir():
        print(f"dist directory is missing: {dist}", file=sys.stderr)
        return 1
    try:
        import PyInstaller
        import PySide6
        import shiboken6
        from PySide6.QtCore import qVersion
    except ImportError as exc:
        print(f"a build dependency is unavailable in the build interpreter: {exc}", file=sys.stderr)
        return 1
    try:
        info = {
            "python_version": sys.version.split()[0],
            "tcl_version": _pinned_version(dist / "_tcl_data" / "init.tcl", _TCL_PATTERN, "Tcl"),
            "tk_version": _pinned_version(dist / "_tk_data" / "pkgIndex.tcl", _TK_PATTERN, "Tk"),
            "pyinstaller_version": str(PyInstaller.__version__),
            "pyside6_version": str(PySide6.__version__),
            "shiboken6_version": str(shiboken6.__version__),
            "qt_version": str(qVersion()),
        }
    except RuntimeError as exc:
        print(f"cannot determine build toolchain versions: {exc}", file=sys.stderr)
        return 1
    (dist / "build-info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"OK: stamped {dist / 'build-info.json'}: {info}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
