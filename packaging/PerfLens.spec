# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Windows GUI distribution.

The data files are listed individually on purpose.  PresentMon is an
executable component, but PerfLens accesses it as a package data file so the
runtime lookup remains at ``perflens/components/presentmon``.
"""

from pathlib import Path
import os


EDITION = os.environ.get("PERFLENS_EDITION", "product").strip().lower()
if EDITION not in {"product", "developer"}:
    raise ValueError(f"Unsupported PERFLENS_EDITION: {EDITION!r}")
IS_DEVELOPER_EDITION = EDITION == "developer"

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

if IS_DEVELOPER_EDITION:
    for filename in WPR_FILES:
        path = WPR_ROOT / filename
        if not path.is_file():
            raise FileNotFoundError(f"Required WPR profile is missing: {path}")

EDITION_MARKER = REPOSITORY_ROOT / "packaging" / f"edition-{EDITION}.json"
if not EDITION_MARKER.is_file():
    raise FileNotFoundError(f"Required edition marker is missing: {EDITION_MARKER}")

NOTICE_FILE = REPOSITORY_ROOT / "NOTICE.md"
if not NOTICE_FILE.is_file():
    raise FileNotFoundError(f"Required packaging notice is missing: {NOTICE_FILE}")

# Verbatim license snapshots checked to exist in the repository. The first
# four ship with the distribution (see below); the TraceProcessing EULA and
# .NET notices document components that are NOT part of a redistributable
# package. The extractor is available only in an explicitly named developer
# onedir build, so only provenance records ship.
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
    "licenses/pyside6/LICENSE.LGPLv3",
    "licenses/pyside6/GPL-3.0.txt",
    "licenses/pyside6/QT-NOTICE.txt",
    "licenses/pyside6/SOURCE.txt",
    "licenses/openssl/LICENSE.txt",
    "licenses/openssl/SOURCE.txt",
    "licenses/zlib/LICENSE.txt",
    "licenses/zlib/SOURCE.txt",
    "licenses/sqlite/PUBLIC-DOMAIN.txt",
    "licenses/sqlite/SOURCE.txt",
    "licenses/libffi/LICENSE.txt",
    "licenses/libffi/SOURCE.txt",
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
    "licenses/pyside6/LICENSE.LGPLv3",
    "licenses/pyside6/GPL-3.0.txt",
    "licenses/pyside6/QT-NOTICE.txt",
    "licenses/pyside6/SOURCE.txt",
    "licenses/openssl/LICENSE.txt",
    "licenses/openssl/SOURCE.txt",
    "licenses/zlib/LICENSE.txt",
    "licenses/zlib/SOURCE.txt",
    "licenses/sqlite/PUBLIC-DOMAIN.txt",
    "licenses/sqlite/SOURCE.txt",
    "licenses/libffi/LICENSE.txt",
    "licenses/libffi/SOURCE.txt",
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

ICON_FILE = REPOSITORY_ROOT / "assets/perflens.ico"
if not ICON_FILE.is_file():
    raise FileNotFoundError(f"Required application icon is missing: {ICON_FILE}")

datas = [
    (str(PRESENTMON_ROOT / filename), "perflens/components/presentmon")
    for filename in PRESENTMON_FILES
]
datas.append((str(EDITION_MARKER), "."))
if IS_DEVELOPER_EDITION:
    datas.extend(
        (str(WPR_ROOT / filename), "perflens/components/wpr")
        for filename in WPR_FILES
    )
TRACEPROCESSING_PUBLISH_ROOT = (
    REPOSITORY_ROOT / "tools" / "wpr_etl" / "windows" / "publish" / "win-x64"
)
INCLUDE_TRACEPROCESSING = os.environ.get("PERFLENS_INCLUDE_TRACEPROCESSING") == "1"
if INCLUDE_TRACEPROCESSING and not IS_DEVELOPER_EDITION:
    raise ValueError("PERFLENS_INCLUDE_TRACEPROCESSING is only allowed in the developer edition")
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
datas.append((str(ICON_FILE), "assets"))
# The project LICENSE ships in the onedir tree (so direct folder
# distribution still carries the MIT notice) and is re-installed by the
# Inno Setup script as licenses\PerfLens\LICENSE.txt (the wildcard copy is
# excluded there to keep the repository the single source of truth).
datas.append((str(LICENSE_FILE), "licenses/PerfLens"))
datas.extend(
    (str(REPOSITORY_ROOT / relative), str(Path(relative).parent).replace("\\", "/"))
    for relative in DISTRIBUTED_LICENSE_FILES
)

QML_ROOT = REPOSITORY_ROOT / "qml"
if not (QML_ROOT / "PerfLens.qml").is_file():
    raise FileNotFoundError(f"Required B shell QML is missing: {QML_ROOT / 'PerfLens.qml'}")

# The B shell needs the Qt Quick Controls/Dialogs/Layouts/Window modules. Ship
# the QML module tree explicitly so a frozen build does not depend on a
# machine-level Qt installation; the launcher points QML2_IMPORT_PATH here.
import PySide6  # noqa: E402  (resolved from the build environment)

PYSIDE_QML_ROOT = Path(PySide6.__file__).resolve().parent / "qml"
if not PYSIDE_QML_ROOT.is_dir():
    raise FileNotFoundError(f"PySide6 QML modules are missing: {PYSIDE_QML_ROOT}")
EXCLUDED_GPL_QML_PREFIXES = (
    ("QtQuick", "VirtualKeyboard"),
    ("QtCharts",),
    ("QtGraphs",),
    ("QtDataVisualization",),
)
datas.append((str(QML_ROOT), "qml"))
for qml_file in PYSIDE_QML_ROOT.rglob("*"):
    if not qml_file.is_file():
        continue
    rel = qml_file.relative_to(PYSIDE_QML_ROOT)
    if any(rel.parts[: len(prefix)] == prefix for prefix in EXCLUDED_GPL_QML_PREFIXES):
        continue
    dest_dir = ("PySide6/qml/" + rel.parent.as_posix()) if rel.parent != Path(".") else "PySide6/qml"
    datas.append((str(qml_file), dest_dir))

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
    icon=str(ICON_FILE),
    uac_admin=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    contents_directory=".",
)

APPLICATION_DIRECTORY_NAME = "PerfLens-Developer" if IS_DEVELOPER_EDITION else "PerfLens"

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    a.zipfiles,
    a.zipped_data,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APPLICATION_DIRECTORY_NAME,
)
