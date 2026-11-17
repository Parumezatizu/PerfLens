"""Stamp the actual build toolchain versions into the Windows dist tree.

PyInstaller bundles whatever interpreter it runs under, so the SBOM's fixed
runtime versions are only trustworthy if the build environment is checked.
``build_windows.ps1`` runs this right after PyInstaller, and
``validate_windows_package.py --dist`` compares the stamped versions against
``EXPECTED_BUNDLED_VERSIONS``. A future Python/Tcl-Tk/PyInstaller upgrade
fails validation loudly instead of silently shipping a wrong SBOM.

Tcl/Tk versions are read from the version resources of the DLLs PyInstaller
just collected into the dist tree (what is actually shipped), not from a
live interpreter: Store-edition CPython cannot load tk86t.dll out of its
sandbox, so ``package require Tk`` is not usable here.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _dll_version(path: Path) -> str:
    try:
        import pefile
    except ImportError as exc:
        raise RuntimeError(f"pefile is required to read {path}: {exc}") from exc
    try:
        info = pefile.PE(str(path)).VS_FIXEDFILEINFO[0]
    except Exception as exc:
        raise RuntimeError(f"cannot read version resource of {path}: {exc}") from exc
    ms = int(info.FileVersionMS)
    ls = int(info.FileVersionLS)
    return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}"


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
    except ImportError as exc:
        print(f"PyInstaller is unavailable in the build interpreter: {exc}", file=sys.stderr)
        return 1
    try:
        info = {
            "python_version": sys.version.split()[0],
            "tcl_version": _dll_version(dist / "tcl86t.dll"),
            "tk_version": _dll_version(dist / "tk86t.dll"),
            "pyinstaller_version": str(PyInstaller.__version__),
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
