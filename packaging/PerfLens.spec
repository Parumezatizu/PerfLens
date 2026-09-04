# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Windows GUI distribution.

The data files are listed individually on purpose.  PresentMon is an
executable component, but PerfLens accesses it as a package data file so the
runtime lookup remains at ``perflens/components/presentmon``.
"""

from pathlib import Path


SPEC_DIRECTORY = Path(
    globals().get("SPECPATH") or Path(__file__).resolve().parent
).resolve()
REPOSITORY_ROOT = SPEC_DIRECTORY.parent
SOURCE_ROOT = REPOSITORY_ROOT / "src"
PRESENTMON_ROOT = SOURCE_ROOT / "perflens" / "components" / "presentmon"
PRESENTMON_FILES = (
    "PresentMon.exe",
    "LICENSE.txt",
    "THIRD_PARTY.txt",
    "manifest.json",
)

for filename in PRESENTMON_FILES:
    path = PRESENTMON_ROOT / filename
    if not path.is_file():
        raise FileNotFoundError(f"Required PresentMon file is missing: {path}")

NOTICE_FILE = REPOSITORY_ROOT / "NOTICE.md"
if not NOTICE_FILE.is_file():
    raise FileNotFoundError(f"Required packaging notice is missing: {NOTICE_FILE}")

datas = [
    (str(PRESENTMON_ROOT / filename), "perflens/components/presentmon")
    for filename in PRESENTMON_FILES
]
datas.append((str(NOTICE_FILE), "."))

a = Analysis(
    [str(SPEC_DIRECTORY / "windows_launcher.py")],
    pathex=[str(SOURCE_ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PerfLens",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    contents_directory=".",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    a.zipfiles,
    a.zipped_data,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PerfLens",
)
