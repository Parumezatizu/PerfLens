"""Stamp the actual build toolchain versions into the Windows dist tree.

PyInstaller bundles whatever interpreter it runs under, so the SBOM's fixed
runtime versions are only trustworthy if the build environment is checked.
``build_windows.ps1`` runs this right after PyInstaller, and
``validate_windows_package.py --dist`` compares the stamped versions against
``EXPECTED_BUNDLED_VERSIONS``. A future Python/Tcl-Tk/PyInstaller upgrade
fails validation loudly instead of silently shipping a wrong SBOM.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: stamp_build_info.py <dist-dir>", file=sys.stderr)
        return 2
    dist = Path(argv[1])
    if not dist.is_dir():
        print(f"dist directory is missing: {dist}", file=sys.stderr)
        return 1
    try:
        import tkinter
    except ImportError as exc:
        print(f"tkinter is unavailable in the build interpreter: {exc}", file=sys.stderr)
        return 1
    try:
        interpreter = tkinter.Tcl()
        # TclVersion/TkVersion only carry major.minor; the patch level needs
        # a live interpreter query (verified 8.6.15 on the build machine).
        tcl_version = str(interpreter.eval("info patchlevel"))
        interpreter.eval("package require Tk")
        tk_version = str(interpreter.eval("set tk_patchLevel"))
    except Exception as exc:
        print(f"cannot determine Tcl/Tk patch levels: {exc}", file=sys.stderr)
        return 1
    try:
        import PyInstaller
    except ImportError as exc:
        print(f"PyInstaller is unavailable in the build interpreter: {exc}", file=sys.stderr)
        return 1
    info = {
        "python_version": sys.version.split()[0],
        "tcl_version": tcl_version,
        "tk_version": tk_version,
        "pyinstaller_version": str(PyInstaller.__version__),
    }
    (dist / "build-info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"OK: stamped {dist / 'build-info.json'}: {info}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
