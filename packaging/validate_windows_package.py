"""Static and post-build checks for the Windows PerfLens distribution.

This checker intentionally uses only the Python standard library so it can be
run on Linux before a Windows build is available.  With ``--dist`` it also
checks the generated onedir tree and the four required PresentMon files.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


REQUIRED_PRESENTMON_FILES = {
    "PresentMon.exe": "executable",
    "LICENSE.txt": "license",
    "THIRD_PARTY.txt": "third_party",
    "manifest.json": None,
}
PRESENTMON_RELATIVE_PATH = Path("perflens") / "components" / "presentmon"
WPR_RELATIVE_PATH = Path("perflens") / "components" / "wpr"
WPR_PROFILE_NAME = "StutterLight.wprp"
TRACEPROCESSING_RELATIVE_PATH = WPR_RELATIVE_PATH / "WprEtlExtractor.exe"
TRACEPROCESSING_PUBLISH_RELATIVE_PATH = Path("tools") / "wpr_etl" / "windows" / "publish"
QML_RELATIVE_PATH = Path("qml")
PYSIDE_QML_RELATIVE_PATH = Path("PySide6") / "qml"
REQUIRED_QT_QML_MODULES = {
    # Direct imports in the application QML tree. QtQuick's built-in module
    # uses a versioned directory in some PySide builds.
    "QtQml": ((Path("QtQml/qmldir"), "QtQml"),),
    "QtQml.Models": ((Path("QtQml/Models/qmldir"), "QtQml.Models"),),
    "QtQml.WorkerScript": ((Path("QtQml/WorkerScript/qmldir"), "QtQml.WorkerScript"),),
    "QtQuick": (
        (Path("QtQuick.2/qmldir"), "QtQuick"),
        (Path("QtQuick/qmldir"), "QtQuick"),
    ),
    "QtQuick.Controls": ((Path("QtQuick/Controls/qmldir"), "QtQuick.Controls"),),
    "QtQuick.Dialogs": ((Path("QtQuick/Dialogs/qmldir"), "QtQuick.Dialogs"),),
    "QtQuick.Layouts": ((Path("QtQuick/Layouts/qmldir"), "QtQuick.Layouts"),),
    "QtQuick.Window": ((Path("QtQuick/Window/qmldir"), "QtQuick.Window"),),
    # Runtime modules used by the default Basic Controls style and Dialogs.
    "QtQuick.Controls.Basic": (
        (Path("QtQuick/Controls/Basic/qmldir"), "QtQuick.Controls.Basic"),
    ),
    "QtQuick.Templates": (
        (Path("QtQuick/Templates/qmldir"), "QtQuick.Templates"),
    ),
    "QtQuick.Controls.impl": ((Path("QtQuick/Controls/impl/qmldir"), "QtQuick.Controls.impl"),),
    "QtQuick.Dialogs.quickimpl": (
        (Path("QtQuick/Dialogs/quickimpl/qmldir"), "QtQuick.Dialogs.quickimpl"),
    ),
}
SHA256_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")


class ValidationError(RuntimeError):
    """Raised when a source or generated package is incomplete."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="PerfLens repository root (default: inferred from this script)",
    )
    parser.add_argument(
        "--dist",
        type=Path,
        help="Generated onedir directory, e.g. dist/windows/PerfLens",
    )
    parser.add_argument(
        "--edition",
        choices=("product", "developer"),
        default=None,
        help="Bundle edition to validate (default: product, or developer with --developer-build)",
    )
    parser.add_argument(
        "--developer-build",
        action="store_true",
        help="Explicitly validate a developer onedir containing the TraceProcessing extractor",
    )
    args = parser.parse_args(argv)
    if args.developer_build and args.dist is None:
        parser.error("--developer-build requires --dist")
    edition = args.edition or ("developer" if args.developer_build else "product")
    if args.developer_build and edition != "developer":
        parser.error("--developer-build requires the developer edition")

    repo_root = args.repo_root.expanduser().resolve()
    try:
        validate_source_tree(repo_root)
        validate_pyinstaller_spec(repo_root)
        validate_installer_script(repo_root)
        validate_version_consistency(repo_root)
        validate_license_groundwork(repo_root)
        validate_sbom(repo_root)
        if args.dist is not None:
            validate_distribution(
                repo_root,
                args.dist.expanduser().resolve(),
                edition=edition,
                allow_developer_traceprocessing=args.developer_build,
            )
    except ValidationError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    print("OK: source assets, PyInstaller spec, and Inno Setup definition are consistent")
    if args.dist is not None:
        label = "developer bundle" if args.developer_build else f"{edition} bundle"
        print(f"OK: {label} verified: {args.dist.expanduser().resolve()}")
    return 0


def validate_version_consistency(repo_root: Path) -> None:
    """Keep pyproject, perflens.__version__, Inno Setup, and the build in sync."""

    pyproject = repo_root / "pyproject.toml"
    installers = (
        repo_root / "packaging" / "installer" / "PerfLens.iss",
        repo_root / "packaging" / "installer" / "PerfLens-Developer.iss",
    )
    build_script = repo_root / "packaging" / "build_windows.ps1"
    try:
        version = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise ValidationError(f"pyproject.tomlのversionを読み取れません: {pyproject}") from exc
    build_text = _read_text(build_script)
    for installer in installers:
        installer_text = _read_text(installer)
        installer_match = re.search(r'#define\s+MyAppVersion\s+"([^"]+)"', installer_text)
        if installer_match is None:
            raise ValidationError(f"インストーラーのversionを検出できません: {installer}")
        if installer_match.group(1) != version:
            raise ValidationError(
                f"versionが一致しません: pyproject={version}, {installer.name}={installer_match.group(1)}"
            )
    build_versions = re.findall(
        r"PerfLens(?:-Developer)?-Setup-([0-9A-Za-z.+-]+)\.exe", build_text
    )
    if not build_versions or any(item != version for item in build_versions):
        raise ValidationError(
            "ビルドスクリプトのインストーラーversionが一致しません: "
            f"pyproject={version}, build={build_versions}"
        )
    init_match = re.search(
        r'^__version__\s*=\s*"([^"]+)"',
        _read_text(repo_root / "src" / "perflens" / "__init__.py"),
        re.MULTILINE,
    )
    if init_match is None:
        raise ValidationError("src/perflens/__init__.py に __version__ が見つかりません")
    if init_match.group(1) != version:
        raise ValidationError(
            f"versionが一致しません: pyproject={version}, __init__={init_match.group(1)}"
        )


def validate_source_tree(repo_root: Path) -> None:
    presentmon_root = repo_root / "src" / "perflens" / "components" / "presentmon"
    if not presentmon_root.is_dir():
        raise ValidationError(f"PresentMon source directory is missing: {presentmon_root}")

    manifest_path = presentmon_root / "manifest.json"
    manifest = _read_manifest(manifest_path)
    for filename, manifest_key in REQUIRED_PRESENTMON_FILES.items():
        path = presentmon_root / filename
        if not path.is_file():
            raise ValidationError(f"Required PresentMon file is missing: {path}")
        if manifest_key is not None:
            expected_hash = manifest.get(
                "sha256" if manifest_key == "executable" else f"{manifest_key}_sha256"
            )
            if not isinstance(expected_hash, str) or not SHA256_PATTERN.fullmatch(expected_hash):
                raise ValidationError(
                    f"PresentMon manifest has no valid hash for {manifest_key}: {manifest_path}"
                )
            actual_hash = _sha256(path)
            if actual_hash.casefold() != expected_hash.casefold():
                raise ValidationError(
                    f"PresentMon hash mismatch for {path.name}: expected {expected_hash}, "
                    f"actual {actual_hash}"
                )

    notice_path = repo_root / "NOTICE.md"
    if not notice_path.is_file():
        raise ValidationError(f"Packaging notice is missing: {notice_path}")
    _validate_wpr_profile(repo_root / "src" / "perflens" / "components" / "wpr" / WPR_PROFILE_NAME)
    _application_qml_files(repo_root)


def _application_qml_files(repo_root: Path) -> tuple[Path, ...]:
    """Return the complete QML tree packaged by the PyInstaller spec."""

    qml_root = repo_root / QML_RELATIVE_PATH
    entry_point = qml_root / "PerfLens.qml"
    if not entry_point.is_file():
        raise ValidationError(f"Required B shell QML entry point is missing: {entry_point}")
    files = tuple(sorted(path for path in qml_root.rglob("*.qml") if path.is_file()))
    if not files:
        raise ValidationError(f"Application QML tree is empty: {qml_root}")
    return files


def _application_qt_imports(repo_root: Path) -> set[str]:
    imports: set[str] = set()
    for qml_file in _application_qml_files(repo_root):
        for line in _read_text(qml_file).splitlines():
            tokens = line.strip().split()
            if len(tokens) >= 2 and tokens[0] == "import" and tokens[1].startswith("Qt"):
                imports.add(tokens[1])
    return imports


def _validate_qml_modules(distribution_root: Path) -> None:
    module_root = distribution_root / PYSIDE_QML_RELATIVE_PATH
    if not module_root.is_dir():
        raise ValidationError(f"Generated bundle is missing PySide6 QML modules: {module_root}")

    excluded_gpl_qml_dirs = (
        Path("QtQuick/VirtualKeyboard"),
        Path("QtCharts"),
        Path("QtGraphs"),
        Path("QtDataVisualization"),
    )
    for rel in excluded_gpl_qml_dirs:
        if (module_root / rel).exists():
            raise ValidationError(
                f"Generated bundle includes GPL-only Qt QML module excluded by LGPLv3 policy: {rel.as_posix()}"
            )

    for module, candidates in REQUIRED_QT_QML_MODULES.items():
        found = next(
            ((module_root / relative, declared_module)
             for relative, declared_module in candidates
             if (module_root / relative).is_file()),
            None,
        )
        if found is None:
            expected = module_root / candidates[0][0]
            raise ValidationError(
                f"Generated bundle is missing Qt QML import module {module}: {expected}"
            )
        qmldir, declared_module = found
        qmldir_text = _read_text(qmldir)
        if not qmldir_text.strip():
            raise ValidationError(f"Generated Qt QML module has an empty qmldir: {qmldir}")
        module_declaration = re.search(r"(?m)^[ \t]*module[ \t]+([^ \t\r\n#]+)[ \t]*$", qmldir_text)
        if module_declaration is None or module_declaration.group(1) != declared_module:
            raise ValidationError(
                f"Generated Qt QML module has an invalid qmldir declaration for "
                f"{declared_module}: {qmldir}"
            )
        for plugin in re.finditer(
            r"(?m)^[ \t]*(?:optional[ \t]+)?plugin[ \t]+([^ \t\r\n#]+)"
            r"(?:[ \t]+([^ \t\r\n#]+))?[ \t]*(?:#.*)?$",
            qmldir_text,
        ):
            plugin_name, plugin_subdir = plugin.groups()
            plugin_root = qmldir.parent / plugin_subdir if plugin_subdir else qmldir.parent
            plugin_path = plugin_root / f"{plugin_name}.dll"
            if not plugin_path.is_file():
                raise ValidationError(
                    f"Generated Qt QML module {module} is missing its plugin DLL: {plugin_path}"
                )


def _validate_application_qml(repo_root: Path, distribution_root: Path) -> None:
    unexpected_imports = _application_qt_imports(repo_root) - REQUIRED_QT_QML_MODULES.keys()
    if unexpected_imports:
        raise ValidationError(
            "Application QML imports modules not covered by packaging validation: "
            f"{sorted(unexpected_imports)}"
        )
    for source in _application_qml_files(repo_root):
        relative = source.relative_to(repo_root / QML_RELATIVE_PATH)
        repo_relative = (QML_RELATIVE_PATH / relative).as_posix()
        dist_relative = (QML_RELATIVE_PATH / relative).as_posix()
        _verify_dist_copy(
            distribution_root,
            repo_root,
            repo_relative,
            dist_relative,
            label=f"application QML {relative.as_posix()}",
        )
    _validate_qml_modules(distribution_root)


# Verbatim license snapshots that must exist in the repository, mapped to the
# exact SHA-256 each file must have. The mapping is explicit (not "hash found
# anywhere in SOURCE.txt") because some provenance files record several
# hashes (e.g. licenses/tcltk/SOURCE.txt covers both Tcl and Tk terms).
LICENSE_SNAPSHOT_HASHES = {
    "licenses/python/LICENSE.cpython": (
        "3b2f81fe21d181c499c59a256c8e1968455d6689d269aa85373bfb6af41da3bf"
    ),
    "licenses/pyinstaller/COPYING.txt": (
        "dcf75fdb959db1e3b41c0f8505069d2ece781b5ec6b3d0a4d30975cfc6580245"
    ),
    "licenses/tcltk/tcl-license.terms": (
        "c0a69a2bfd757361ec7e6143973b103c90409316b49e9c88db26ad6388e79f16"
    ),
    "licenses/tcltk/tk-license.terms": (
        "2cde822b93ca16ae535c954b7dfe658b4ad10df2a193628d1b358f1765e8b198"
    ),
    "licenses/TraceProcessing/traceprocessing-eula.rtf": (
        "c48361e15bad453ee90f62fc7755f5e1a4ee98083e6d341a01ce43e6b1747260"
    ),
    "licenses/dotnet/LICENSE.txt": (
        "d7a68596ab69b06f51ca278a6545148e4269a9381c26d597c13df5d88e08cf5b"
    ),
    "licenses/dotnet/THIRD-PARTY-NOTICES.txt": (
        "b60b2912da28eaa6518593c9e2efb5334ee062d3c42e80d8fdfa806b3dc52977"
    ),
    "licenses/openssl/LICENSE.txt": (
        "7d5450cb2d142651b8afa315b5f238efc805dad827d91ba367d8516bc9d49e7a"
    ),
    "licenses/zlib/LICENSE.txt": (
        "845efc77857d485d91fb3e0b884aaa929368c717ae8186b66fe1ed2495753243"
    ),
    "licenses/sqlite/PUBLIC-DOMAIN.txt": (
        "999ed9834cc55d4698d3a4a754ff8428f981fbb8cdb56f8a566756960f75f9be"
    ),
    "licenses/libffi/LICENSE.txt": (
        "d5699fa516968e3a1550e6c902b7441c78856f2603d61bedd0b0662a26655366"
    ),
    "licenses/pyside6/LICENSE.LGPLv3": (
        "e3a994d82e644b03a792a930f574002658412f62407f5fee083f2555c5f23118"
    ),
    "licenses/pyside6/GPL-3.0.txt": (
        "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986"
    ),
    "licenses/pyside6/QT-NOTICE.txt": (
        "1b590fb9e321d43f53c03d08b8d598c7a35e6ce42bdab0cef185246c2828f87f"
    ),
}

# Component versions the SBOM must report. Kept here (not imported from the
# generator) so the validator is an independent oracle; bump together with
# licenses/*/SOURCE.txt and packaging/generate_sbom.py.
EXPECTED_BUNDLED_VERSIONS = {
    "python": "3.12.10",
    "tcl": "8.6.15",
    "tk": "8.6.15",
    "pyinstaller": "6.22.2",
    "PresentMon": "2.5.1",
}

EXPECTED_QML_VERSIONS = {
    "pyside6": "6.10.3",
    "shiboken6": "6.10.3",
    "qt": "6.10.3",
}


def validate_license_groundwork(repo_root: Path) -> None:
    """Check the project license, pyproject metadata, and license snapshots."""

    license_path = repo_root / "LICENSE"
    if not license_path.is_file():
        raise ValidationError(f"Project license is missing: {license_path}")
    license_text = _read_text(license_path)
    if "MIT License" not in license_text or "Copyright (c) 2026 parumezatizu" not in license_text:
        raise ValidationError(f"Project license is not the expected MIT text: {license_path}")

    try:
        project = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise ValidationError(f"pyproject.toml project table is unreadable: {exc}") from exc
    project_license = project.get("license")
    if not isinstance(project_license, dict) or project_license.get("text") != "MIT":
        raise ValidationError(
            "pyproject.toml [project] license must declare MIT "
            f"(got {project_license!r}); keep it in sync with LICENSE"
        )

    for relative, expected_hash in LICENSE_SNAPSHOT_HASHES.items():
        snapshot = repo_root / relative
        if not snapshot.is_file():
            raise ValidationError(f"License snapshot is missing: {snapshot}")
        actual = _sha256(snapshot)
        if actual.casefold() != expected_hash.casefold():
            raise ValidationError(
                f"License snapshot hash mismatch for {snapshot}: expected {expected_hash}, "
                f"actual {actual}"
            )
        provenance = snapshot.parent / "SOURCE.txt"
        if not provenance.is_file():
            raise ValidationError(f"License snapshot provenance is missing: {provenance}")
        if expected_hash.casefold() not in _read_text(provenance).casefold():
            raise ValidationError(
                f"License snapshot hash is not recorded in provenance: {snapshot} "
                f"(expected {expected_hash})"
            )


def validate_sbom(repo_root: Path) -> None:
    """Check the generated CycloneDX SBOM against the repo's component records."""

    sbom_path = repo_root / "packaging" / "sbom.cdx.json"
    if not sbom_path.is_file():
        raise ValidationError(f"SBOM is missing (run packaging/generate_sbom.py): {sbom_path}")
    try:
        sbom = json.loads(sbom_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValidationError(f"SBOM is not valid JSON: {sbom_path}") from exc

    if sbom.get("bomFormat") != "CycloneDX" or sbom.get("specVersion") != "1.5":
        raise ValidationError(f"SBOM is not a CycloneDX 1.5 document: {sbom_path}")
    metadata_component = sbom.get("metadata", {}).get("component", {})
    pyproject_version = tomllib.loads(
        (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]["version"]
    if metadata_component.get("version") != pyproject_version:
        raise ValidationError(
            "SBOM metadata component version does not match pyproject.toml: "
            f"{metadata_component.get('version')!r} != {pyproject_version!r}"
        )
    if metadata_component.get("licenses") != [{"license": {"id": "MIT"}}]:
        raise ValidationError("SBOM metadata component does not declare the MIT license")

    components = {str(c.get("name")): c for c in sbom.get("components", []) if isinstance(c, dict)}
    for name, expected_version in EXPECTED_BUNDLED_VERSIONS.items():
        component = components.get(name)
        if not isinstance(component, dict):
            raise ValidationError(f"SBOM is missing the bundled {name} component: {sbom_path}")
        if str(component.get("version")) != expected_version:
            raise ValidationError(
                f"SBOM component {name} version {component.get('version')!r} does not match "
                f"the expected bundled version {expected_version!r} "
                "(bump EXPECTED_BUNDLED_VERSIONS, licenses/*/SOURCE.txt, and "
                "packaging/generate_sbom.py together)"
            )
        provenance = {
            "python": "licenses/python/SOURCE.txt",
            "tcl": "licenses/tcltk/SOURCE.txt",
            "tk": "licenses/tcltk/SOURCE.txt",
            "pyinstaller": "licenses/pyinstaller/SOURCE.txt",
            "PresentMon": "src/perflens/components/presentmon/manifest.json",
        }[name]
        if expected_version not in _read_text(repo_root / provenance):
            raise ValidationError(
                f"SBOM component {name} version {expected_version!r} is not recorded "
                f"in provenance: {provenance}"
            )

    qml_components = {"PySide6": "pyside6", "shiboken6": "shiboken6", "Qt": "qt"}
    for component_name, key in qml_components.items():
        component = components.get(component_name)
        expected_version = EXPECTED_QML_VERSIONS[key]
        if not isinstance(component, dict):
            raise ValidationError(f"SBOM is missing the bundled {component_name} component: {sbom_path}")
        if str(component.get("version")) != expected_version:
            raise ValidationError(
                f"SBOM component {component_name} version {component.get('version')!r} does not "
                f"match the expected bundled version {expected_version!r}"
            )
    if EXPECTED_QML_VERSIONS["pyside6"] not in _read_text(repo_root / "licenses" / "pyside6" / "SOURCE.txt"):
        raise ValidationError("PySide6 version is not recorded in licenses/pyside6/SOURCE.txt")

    manifest = _read_manifest(repo_root / "src" / "perflens" / "components" / "presentmon" / "manifest.json")
    presentmon = components.get("PresentMon")
    if not isinstance(presentmon, dict):
        raise ValidationError(f"SBOM is missing the PresentMon component: {sbom_path}")
    sbom_hash = str((presentmon.get("hashes") or [{}])[0].get("content", "")).lower()
    if sbom_hash != str(manifest["sha256"]).lower():
        raise ValidationError(
            "SBOM PresentMon hash does not match the component manifest: "
            f"{sbom_hash} != {manifest['sha256']}"
        )

    # The 2026-11-17 human decision keeps the TraceProcessing extractor and the
    # .NET runtime pack out of distributions; the SBOM must say so explicitly.
    for name in ("Microsoft.Windows.EventTracing.Processing.All", "Microsoft.NETCore.App.Runtime.win-x64"):
        component = components.get(name)
        if not isinstance(component, dict):
            raise ValidationError(f"SBOM is missing the excluded {name} component: {sbom_path}")
        if component.get("scope") != "excluded":
            raise ValidationError(
                f"SBOM component {name} must declare scope 'excluded' (opt-in, not distributed)"
            )


def validate_pyinstaller_spec(repo_root: Path) -> None:
    spec_path = repo_root / "packaging" / "PerfLens.spec"
    launcher_path = repo_root / "packaging" / "windows_launcher.py"
    spec_text = _read_text(spec_path)
    launcher_text = _read_text(launcher_path)

    _parse_python(spec_path, spec_text)
    _parse_python(launcher_path, launcher_text)

    required_spec_tokens = (
        "windows_launcher.py",
        "PresentMon.exe",
        "LICENSE.txt",
        "THIRD_PARTY.txt",
        "manifest.json",
        "perflens/components/presentmon",
        "StutterLight.wprp",
        "perflens/components/wpr",
        "PERFLENS_EDITION",
        "IS_DEVELOPER_EDITION",
        "edition-",
        "PERFLENS_INCLUDE_TRACEPROCESSING",
        "PerfLens-Developer",
        "win-x64",
        "WprEtlExtractor.exe",
        "rglob",
        "PySide6/qml",
        "NOTICE.md",
        "LICENSE.cpython",
        "COPYING.txt",
        "tcl-license.terms",
        "tk-license.terms",
        "DISTRIBUTED_LICENSE_FILES",
        "licenses/PerfLens",
        "Analysis(",
        "COLLECT(",
        'console=False',
        'icon=str(ICON_FILE)',
        'assets/perflens.ico',
        'uac_admin=True',
        'contents_directory="."',
    )
    for token in required_spec_tokens:
        if token not in spec_text:
            raise ValidationError(f"PyInstaller spec is missing required token {token!r}")
    for relative in DISTRIBUTED_LICENSE_FILES:
        filename = relative.rsplit("/", 1)[-1]
        if filename not in spec_text:
            raise ValidationError(
                f"PyInstaller spec does not ship distributed license file {relative}"
            )
    if (
        "from perflens.qml_app import run_qml_gui" not in launcher_text
        or "run_qml_gui(pocket=True)" not in launcher_text
    ):
        raise ValidationError(
            "Windows launcher does not invoke the B/pocket QML UI "
            "(perflens.qml_app.run_qml_gui(pocket=True))"
        )
    # The build toolchain itself is pinned; a PyInstaller upgrade changes the
    # embedded bootloader, so it must move together with the SBOM inventory.
    requirements = _read_text(repo_root / "packaging" / "requirements-build.txt")
    expected_pin = f"PyInstaller=={EXPECTED_BUNDLED_VERSIONS['pyinstaller']}"
    if expected_pin not in requirements.replace(" ", ""):
        raise ValidationError(
            f"requirements-build.txt must pin {expected_pin} "
            f"(keep it in sync with EXPECTED_BUNDLED_VERSIONS)"
        )
    # Redistribution groundwork ships with the repo regardless of opt-in;
    # the .iss bundling itself stays gated behind human license decisions.
    for name in ("traceprocessing-eula.rtf", "SOURCE.txt"):
        snapshot = repo_root / "licenses" / "TraceProcessing" / name
        if not snapshot.is_file():
            raise ValidationError(f"TraceProcessing license snapshot is missing: {snapshot}")
    for name in ("LICENSE.txt", "THIRD-PARTY-NOTICES.txt", "SOURCE.txt"):
        notice = repo_root / "licenses" / "dotnet" / name
        if not notice.is_file():
            raise ValidationError(f".NET redistribution notice is missing: {notice}")


def validate_installer_script(repo_root: Path) -> None:
    product_path = repo_root / "packaging" / "installer" / "PerfLens.iss"
    developer_path = repo_root / "packaging" / "installer" / "PerfLens-Developer.iss"
    product_text = _read_text(product_path)
    developer_text = _read_text(developer_path)

    common_tokens = (
        "SourcePath",
        "recursesubdirs",
        "createallsubdirs",
        '\\perflens\\components\\wpr\\*',
        '\\tools\\wpr_etl\\windows\\publish\\*',
        'WprEtlExtractor.*',
        "PresentMon.exe",
        "LICENSE.txt",
        "THIRD_PARTY.txt",
        "manifest.json",
        "NOTICE.md",
        "LicenseFile=",
        r"LicenseFile={#RepoRoot}\LICENSE",
        "AppPublisher=parumezatizu",
        "AppCopyright=Copyright (c) 2026 parumezatizu",
        "licenses\\python\\LICENSE.cpython",
        "licenses\\pyinstaller\\COPYING.txt",
        "licenses\\tcltk\\tcl-license.terms",
        "licenses\\tcltk\\tk-license.terms",
        "licenses\\PerfLens",
        "licenses\\python\\SOURCE.txt",
        "licenses\\pyinstaller\\SOURCE.txt",
        "licenses\\tcltk\\SOURCE.txt",
        "licenses\\pyside6\\LICENSE.LGPLv3",
        "licenses\\pyside6\\GPL-3.0.txt",
        "licenses\\pyside6\\QT-NOTICE.txt",
        "licenses\\pyside6\\SOURCE.txt",
        "licenses\\openssl\\LICENSE.txt",
        "licenses\\zlib\\LICENSE.txt",
        "licenses\\sqlite\\PUBLIC-DOMAIN.txt",
        "licenses\\libffi\\LICENSE.txt",
        "PrivilegesRequired=lowest",
        "ArchitecturesAllowed=x64",
    )
    presentmon_hashes = {
        "9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191",
        "4c949341b1893c8c6ad82f7fb4eedf622cd1fd9c22a9af8f19b2dac19d1947b6",
        "e039937f1a2fc2eb8f24a25b4229551a5a8056026d2da878507e20269eb56267",
        "c087007f4880deb56e04e013e97aadc21aac97bd8db6e6126b00bfe8369a6bca",
    }
    for path, text in ((product_path, product_text), (developer_path, developer_text)):
        for section in ("[Setup]", "[Files]", "[Icons]", "[Run]"):
            if section not in text:
                raise ValidationError(f"Inno Setup script is missing section {section}: {path}")
        for token in common_tokens:
            if token not in text:
                raise ValidationError(f"Inno Setup script is missing required token {token!r}: {path}")
        for digest in presentmon_hashes:
            if digest not in text:
                raise ValidationError(f"Inno Setup script is missing required hash {digest}: {path}")
        if re.search(r"(?i)(?:[A-Z]:\\|/home/|/users/)", text):
            raise ValidationError("Inno Setup script contains an absolute machine-local path")
        if "Name: \"{autodesktop}\\" not in text:
            raise ValidationError(f"Inno Setup script does not create a desktop shortcut: {path}")

    product_tokens = (
        "dist\\windows\\PerfLens",
        "OutputBaseFilename=PerfLens-Setup-{#MyAppVersion}",
        'Name: "{autodesktop}\\PerfLens"',
        "DefaultDirName={localappdata}\\Programs\\PerfLens",
    )
    for token in product_tokens:
        if token not in product_text:
            raise ValidationError(f"Product installer is missing required token {token!r}")
    if "StutterLight.wprp" in product_text:
        raise ValidationError("Product installer must not ship the WPR profile")
    if "Source: \"{#DistRoot}\\perflens\\components\\wpr\\StutterLight.wprp\"" in product_text:
        raise ValidationError("Product installer must not copy WPR files")

    developer_tokens = (
        "dist\\windows-developer\\PerfLens-Developer",
        "OutputBaseFilename=PerfLens-Developer-Setup-{#MyAppVersion}",
        'Name: "{autodesktop}\\PerfLens Developer"',
        "DefaultDirName={localappdata}\\Programs\\PerfLens Developer",
        'Source: "{#DistRoot}\\perflens\\components\\wpr\\StutterLight.wprp"',
        'DestDir: "{app}\\perflens\\components\\wpr"',
    )
    for token in developer_tokens:
        if token not in developer_text:
            raise ValidationError(f"Developer installer is missing required token {token!r}")


# Third-party license files that must ship in the distribution's licenses\
# directory. This is the authority; validate_pyinstaller_spec requires the
# PyInstaller spec to reference every entry (keep packaging/PerfLens.spec in
# sync; it duplicates this list as DISTRIBUTED_LICENSE_FILES).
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


def _expected_runtime_dll_names() -> tuple[str, ...]:
    """Derive the interpreter DLL names from the pinned bundled versions."""

    python_major, python_minor, *_ = EXPECTED_BUNDLED_VERSIONS["python"].split(".")
    tcl_major, tcl_minor, *_ = EXPECTED_BUNDLED_VERSIONS["tcl"].split(".")
    tk_major, tk_minor, *_ = EXPECTED_BUNDLED_VERSIONS["tk"].split(".")
    return (
        f"python{python_major}{python_minor}.dll",
        f"tcl{tcl_major}{tcl_minor}t.dll",
        f"tk{tk_major}{tk_minor}t.dll",
    )


def _verify_dist_copy(
    distribution_root: Path,
    repo_root: Path,
    repo_relative: str,
    dist_relative: str,
    *,
    label: str,
) -> None:
    """Require a shipped file to be byte-identical to its repository source.

    Source-tree hash checks alone do not prove dist contents; the PyInstaller
    spec could drop a file and the installer wildcard could pick up a stale
    copy. Comparing against the repo file closes both holes at once.
    """

    source = repo_root / repo_relative
    path = distribution_root / Path(*dist_relative.split("/"))
    if not path.is_file():
        raise ValidationError(f"Generated bundle is missing {label}: {path}")
    if _sha256(path).casefold() != _sha256(source).casefold():
        raise ValidationError(f"Generated bundle {label} differs from repository source: {path}")


def validate_distribution(
    repo_root: Path,
    distribution_root: Path,
    *,
    edition: str = "product",
    allow_developer_traceprocessing: bool = False,
) -> None:
    if edition not in {"product", "developer"}:
        raise ValidationError(f"Unknown edition: {edition!r}")
    if allow_developer_traceprocessing and edition != "developer":
        raise ValidationError("TraceProcessing validation is only allowed for the developer edition")
    if not distribution_root.is_dir():
        raise ValidationError(f"Generated distribution directory is missing: {distribution_root}")
    executable = distribution_root / "PerfLens.exe"
    if not executable.is_file():
        raise ValidationError(f"Generated Windows executable is missing: {executable}")

    presentmon_root = distribution_root / PRESENTMON_RELATIVE_PATH
    manifest = _read_manifest(presentmon_root / "manifest.json")
    for filename in REQUIRED_PRESENTMON_FILES:
        path = presentmon_root / filename
        if not path.is_file():
            raise ValidationError(f"Generated bundle is missing: {path}")

    sbom_path = distribution_root / "sbom.cdx.json"
    if not sbom_path.is_file():
        raise ValidationError(f"Generated bundle is missing its SBOM: {sbom_path}")
    project_license = distribution_root / "licenses" / "PerfLens" / "LICENSE"
    if not project_license.is_file():
        raise ValidationError(
            f"Generated bundle is missing the project license: {project_license}"
        )
    # Shipped legal files must be byte-identical to the verified repository
    # sources (major: source-tree checks alone do not prove dist contents).
    _verify_dist_copy(
        distribution_root, repo_root, "LICENSE", "licenses/PerfLens/LICENSE",
        label="project license",
    )
    _verify_dist_copy(
        distribution_root, repo_root, "NOTICE.md", "NOTICE.md", label="packaging notice",
    )
    _verify_dist_copy(
        distribution_root, repo_root, "packaging/sbom.cdx.json", "sbom.cdx.json",
        label="SBOM",
    )
    for relative in DISTRIBUTED_LICENSE_FILES:
        _verify_dist_copy(
            distribution_root, repo_root, relative, relative, label=f"license file {relative}",
        )
    # The interpreter actually bundled must match the pinned SBOM versions
    # (major: the build accepts any $PythonCommand, so check the dist).
    for dll_name in _expected_runtime_dll_names():
        if not (distribution_root / dll_name).is_file():
            raise ValidationError(
                f"Generated bundle is missing the expected runtime {dll_name} "
                f"(bundled interpreter does not match {EXPECTED_BUNDLED_VERSIONS}): "
                f"{distribution_root / dll_name}"
            )
    build_info_path = distribution_root / "build-info.json"
    if not build_info_path.is_file():
        raise ValidationError(
            f"Generated bundle is missing build-info.json "
            f"(run packaging/stamp_build_info.py after PyInstaller): {build_info_path}"
        )
    try:
        build_info = json.loads(build_info_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValidationError(f"Generated build-info.json is not valid JSON: {build_info_path}") from exc
    for key, expected in (
        ("python_version", EXPECTED_BUNDLED_VERSIONS["python"]),
        ("tcl_version", EXPECTED_BUNDLED_VERSIONS["tcl"]),
        ("tk_version", EXPECTED_BUNDLED_VERSIONS["tk"]),
        ("pyinstaller_version", EXPECTED_BUNDLED_VERSIONS["pyinstaller"]),
        ("pyside6_version", EXPECTED_QML_VERSIONS["pyside6"]),
        ("shiboken6_version", EXPECTED_QML_VERSIONS["shiboken6"]),
        ("qt_version", EXPECTED_QML_VERSIONS["qt"]),
    ):
        if build_info.get(key) != expected:
            raise ValidationError(
                f"Generated build-info.json {key} is {build_info.get(key)!r}, expected {expected!r}: "
                f"the build toolchain moved; bump EXPECTED_BUNDLED_VERSIONS, licenses/*/SOURCE.txt, "
                f"and packaging/generate_sbom.py together"
            )

    for filename, manifest_key in REQUIRED_PRESENTMON_FILES.items():
        if manifest_key is None:
            continue
        expected_hash = manifest.get(
            "sha256" if manifest_key == "executable" else f"{manifest_key}_sha256"
        )
        if not isinstance(expected_hash, str):
            raise ValidationError(f"Generated manifest has no hash for {filename}")
        actual_hash = _sha256(presentmon_root / filename)
        if actual_hash.casefold() != expected_hash.casefold():
            raise ValidationError(
                f"Generated bundle hash mismatch for {filename}: expected {expected_hash}, "
                f"actual {actual_hash}"
            )
    marker = distribution_root / f"edition-{edition}.json"
    try:
        marker_payload = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValidationError(f"Generated bundle is missing its edition marker: {marker}") from exc
    if not isinstance(marker_payload, dict) or marker_payload.get("edition") != edition:
        raise ValidationError(f"Generated bundle edition marker is invalid: {marker}")
    other_marker = distribution_root / f"edition-{'developer' if edition == 'product' else 'product'}.json"
    if other_marker.exists():
        raise ValidationError(f"Generated bundle contains a conflicting edition marker: {other_marker}")
    if edition == "product":
        wpr_root = distribution_root / WPR_RELATIVE_PATH
        if wpr_root.exists() and any(wpr_root.iterdir()):
            raise ValidationError(f"Product bundle contains WPR payload: {wpr_root}")
    else:
        _validate_wpr_profile(distribution_root / WPR_RELATIVE_PATH / WPR_PROFILE_NAME)
    _validate_traceprocessing_payload(
        repo_root,
        distribution_root,
        edition=edition,
        developer_build=allow_developer_traceprocessing,
    )
    _validate_application_qml(repo_root, distribution_root)


def _validate_traceprocessing_payload(
    repo_root: Path,
    distribution_root: Path,
    *,
    edition: str = "product",
    developer_build: bool = False,
) -> None:
    extractor = distribution_root / TRACEPROCESSING_RELATIVE_PATH
    wpr_root = extractor.parent
    if developer_build:
        staged = repo_root / TRACEPROCESSING_PUBLISH_RELATIVE_PATH / "win-x64"
        required = ("WprEtlExtractor.exe", "WprEtlExtractor.deps.json",
                    "WprEtlExtractor.runtimeconfig.json", "hostfxr.dll", "hostpolicy.dll")
        for name in required:
            source = staged / name
            if not source.is_file() or source.stat().st_size == 0:
                raise ValidationError(f"Staged TraceProcessing publish output is missing {source}")
        if not any(path.is_file() and path.stat().st_size > 0 for path in (staged / "wpt").rglob("*.dll")):
            raise ValidationError(f"Staged TraceProcessing publish output has no WPT DLLs: {staged / 'wpt'}")
        for source in staged.rglob("*"):
            if source.is_file() and source.suffix.casefold() != ".pdb":
                relative = source.relative_to(staged)
                _verify_dist_copy(
                    wpr_root, staged, relative.as_posix(), relative.as_posix(),
                    label=f"TraceProcessing payload {relative.as_posix()}",
                )
        return

    publish_tree = distribution_root / TRACEPROCESSING_PUBLISH_RELATIVE_PATH
    if publish_tree.exists() or publish_tree.is_symlink():
        raise ValidationError(f"Release bundle contains a TraceProcessing publish tree: {publish_tree}")
    if edition == "developer":
        for path in wpr_root.iterdir():
            if path.name != WPR_PROFILE_NAME:
                raise ValidationError(f"Developer bundle contains unexpected WPR/TraceProcessing payload: {path}")
    for path in distribution_root.rglob("*"):
        name = path.name.casefold()
        if name.startswith(("wpretlextractor.", "microsoft.windows.eventtracing.processing")):
            raise ValidationError(f"Release bundle contains a TraceProcessing payload: {path}")
        if edition == "product" and name == WPR_PROFILE_NAME.casefold():
            raise ValidationError(f"Product bundle contains a WPR profile: {path}")


def _read_manifest(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValidationError(f"Cannot read PresentMon manifest {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValidationError(f"PresentMon manifest must be a JSON object: {path}")
    for filename, manifest_key in REQUIRED_PRESENTMON_FILES.items():
        if manifest_key is not None and not isinstance(
            value.get("sha256" if manifest_key == "executable" else f"{manifest_key}_sha256"),
            str,
        ):
            raise ValidationError(f"PresentMon manifest is missing a hash field: {path}")
    return value


def _validate_wpr_profile(path: Path) -> None:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise ValidationError(f"Cannot read WPR profile {path}: {exc}") from exc
    if root.tag != "WindowsPerformanceRecorder":
        raise ValidationError(f"WPR profile has an unexpected root element: {path}")
    collector = root.find(".//SystemCollector[@Id='StutterLightSystemCollector']")
    size = collector.find("BufferSize") if collector is not None else None
    count = collector.find("Buffers") if collector is not None else None
    if size is None or size.get("Value") != "256" or count is None or count.get("Value") != "128":
        raise ValidationError("StutterLight must keep its bounded 256 KiB × 128 System Collector buffer")
    profiles = root.findall(".//Profile")
    if not {"Memory", "File"}.issubset({item.get("LoggingMode") for item in profiles}):
        raise ValidationError("StutterLight must declare both Memory and File profile variants")
    keywords = {
        item.get("Value")
        for item in root.findall(".//SystemProvider/Keywords/Keyword")
        if item.get("Value")
    }
    required = {"CpuConfig", "ProcessThread", "SampledProfile", "DiskIO", "DiskIOInit", "HardFaults", "DPC", "Interrupt"}
    if not required.issubset(keywords):
        raise ValidationError(f"StutterLight is missing provider keywords: {sorted(required - keywords)}")
    # CSwitch + ReadyThread are the only scheduling keywords allowed. They are
    # required: without them the extractor reports zero context switches and
    # ETL cause classification cannot run (verified 2026-11-17). Buffers stay
    # bounded (256 KiB x 128 circular) and FileIO/stack walking stays off.
    if not {"CSwitch", "ReadyThread"}.issubset(keywords):
        raise ValidationError("StutterLight must enable CSwitch and ReadyThread for ETL cause classification")
    if keywords.intersection({"FileIO", "FileIOInit"}):
        raise ValidationError("StutterLight must not enable detailed file I/O keywords")
    if root.findall(".//Stack") or root.findall(".//StackWalk"):
        raise ValidationError("StutterLight must not enable stack walking")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ValidationError(f"Cannot read packaging file {path}: {exc}") from exc


def _parse_python(path: Path, source: str) -> None:
    try:
        ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        raise ValidationError(f"Python syntax error in {path}: {exc}") from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ValidationError(f"Cannot hash {path}: {exc}") from exc
    return digest.hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())
