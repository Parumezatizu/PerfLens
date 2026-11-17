# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Windows GUI distribution.

The data files are listed individually on purpose.  PresentMon is an
executable component, but PerfLens accesses it as a package data file so the
runtime lookup remains at ``perflens/components/presentmon``.
"""

from pathlib import Path
import os


SPEC_DIRECTORY = Path(
    globals().get("SPECPATH") or Path(__file__).resolve().parent
).resolve()
REPOSITORY_ROOT = SPEC_DIRECTORY.parent
SOURCE_ROOT = REPOSITORY_ROOT / "src"
PRESENTMON_ROOT = SOURCE_ROOT / "perflens" / "components" / "presentmon"
WPR_ROOT = SOURCE_ROOT / "perflens" / "components" / "wpr"
PRESENTMON_FILES = (
    "PresentMon.exe",
    "LICENSE.txt",
    "THIRD_PARTY.txt",
    "manifest.json",
)
WPR_FILES = ("StutterLight.wprp",)

for filename in PRESENTMON_FILES:
    path = PRESENTMON_ROOT / filename
    if not path.is_file():
        raise FileNotFoundError(f"Required PresentMon file is missing: {path}")

for filename in WPR_FILES:
    path = WPR_ROOT / filename
    if not path.is_file():
        raise FileNotFoundError(f"Required WPR profile is missing: {path}")

NOTICE_FILE = REPOSITORY_ROOT / "NOTICE.md"
if not NOTICE_FILE.is_file():
    raise FileNotFoundError(f"Required packaging notice is missing: {NOTICE_FILE}")

# Verbatim license snapshots checked to exist in the repository. The first
# four ship with the distribution (see below); the TraceProcessing EULA and
# .NET notices document components that are NOT distributed (the extractor
# is opt-in and unbundled by human decision), so only their provenance
# records stay in the repository.
REQUIRED_SNAPSHOT_FILES = (
    "licenses/python/LICENSE.cpython",
    "licenses/pyinstaller/COPYING.txt",
    "licenses/tcltk/tcl-license.terms",
    "licenses/tcltk/tk-license.terms",
    "licenses/TraceProcessing/traceprocessing-eula.rtf",
    "licenses/TraceProcessing/SOURCE.txt",
    "licenses/python/SOURCE.txt",
    "licenses/pyinstaller/SOURCE.txt",
    "licenses/tcltk/SOURCE.txt",
    "licenses/dotnet/SOURCE.txt",
)
# Third-party licenses that are part of the executable itself and must ship
# in the distribution's licenses\ directory next to NOTICE.md.
DISTRIBUTED_LICENSE_FILES = (
    "licenses/python/LICENSE.cpython",
    "licenses/pyinstaller/COPYING.txt",
    "licenses/tcltk/tcl-license.terms",
    "licenses/tcltk/tk-license.terms",
    "licenses/python/SOURCE.txt",
    "licenses/pyinstaller/SOURCE.txt",
    "licenses/tcltk/SOURCE.txt",
)
for relative in REQUIRED_SNAPSHOT_FILES:
    if not (REPOSITORY_ROOT / relative).is_file():
        raise FileNotFoundError(f"Required license snapshot is missing: {REPOSITORY_ROOT / relative}")
LICENSE_FILE = REPOSITORY_ROOT / "LICENSE"
if not LICENSE_FILE.is_file():
    raise FileNotFoundError(f"Required project license is missing: {LICENSE_FILE}")
SBOM_FILE = REPOSITORY_ROOT / "packaging" / "sbom.cdx.json"
if not SBOM_FILE.is_file():
    raise FileNotFoundError(
        f"Required SBOM is missing (run packaging/generate_sbom.py first): {SBOM_FILE}"
    )

datas = [
    (str(PRESENTMON_ROOT / filename), "perflens/components/presentmon")
    for filename in PRESENTMON_FILES
]
datas.extend(
    (str(WPR_ROOT / filename), "perflens/components/wpr")
    for filename in WPR_FILES
)
TRACEPROCESSING_PUBLISH_ROOT = REPOSITORY_ROOT / "tools" / "wpr_etl" / "windows" / "publish" / "win-x64"
INCLUDE_TRACEPROCESSING = os.environ.get("PERFLENS_INCLUDE_TRACEPROCESSING") == "1"
if INCLUDE_TRACEPROCESSING and not (TRACEPROCESSING_PUBLISH_ROOT / "WprEtlExtractor.exe").is_file():
    raise FileNotFoundError(
        "TraceProcessing packaging was requested, but the self-contained extractor is missing. "
        "Run tools/wpr_etl/windows/publish-extractor.sh first."
    )
if INCLUDE_TRACEPROCESSING:
    # Preserve the publish tree layout: the extractor resolves its wpt/
    # native dependencies relative to its own directory, so subdirectories
    # must be bundled recursively (a flat file list silently breaks it).
    datas.extend(
        (
            str(path),
            "perflens/components/wpr"
            if path.parent == TRACEPROCESSING_PUBLISH_ROOT
            else f"perflens/components/wpr/{path.parent.relative_to(TRACEPROCESSING_PUBLISH_ROOT).as_posix()}",
        )
        for path in sorted(TRACEPROCESSING_PUBLISH_ROOT.rglob("*"))
        if path.is_file() and path.suffix.casefold() != ".pdb"
    )
datas.append((str(NOTICE_FILE), "."))
datas.append((str(SBOM_FILE), "."))
# The project LICENSE ships in the onedir tree (so direct folder
# distribution still carries the MIT notice) and is re-installed by the
# Inno Setup script as licenses\PerfLens\LICENSE.txt (the wildcard copy is
# excluded there to keep the repository the single source of truth).
datas.append((str(LICENSE_FILE), "licenses/PerfLens"))
datas.extend(
    (str(REPOSITORY_ROOT / relative), str(Path(relative).parent).replace("\\", "/"))
    for relative in DISTRIBUTED_LICENSE_FILES
)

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
