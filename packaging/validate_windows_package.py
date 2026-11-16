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
import os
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
TRACEPROCESSING_PUBLISH_RELATIVE_PATH = Path("tools") / "wpr_etl" / "windows" / "publish" / "win-x64"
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
    args = parser.parse_args(argv)

    repo_root = args.repo_root.expanduser().resolve()
    try:
        validate_source_tree(repo_root)
        validate_pyinstaller_spec(repo_root)
        validate_installer_script(repo_root)
        validate_version_consistency(repo_root)
        if args.dist is not None:
            validate_distribution(args.dist.expanduser().resolve())
    except ValidationError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    print("OK: source assets, PyInstaller spec, and Inno Setup definition are consistent")
    if args.dist is not None:
        print(f"OK: generated bundle verified: {args.dist.expanduser().resolve()}")
    return 0


def validate_version_consistency(repo_root: Path) -> None:
    """Keep pyproject, Inno Setup, and the build output name in sync."""

    pyproject = repo_root / "pyproject.toml"
    installer = repo_root / "packaging" / "installer" / "PerfLens.iss"
    build_script = repo_root / "packaging" / "build_windows.ps1"
    try:
        version = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise ValidationError(f"pyproject.tomlのversionを読み取れません: {pyproject}") from exc
    installer_text = _read_text(installer)
    build_text = _read_text(build_script)
    installer_match = re.search(r'#define\s+MyAppVersion\s+"([^"]+)"', installer_text)
    build_match = re.search(r"PerfLens-Setup-([0-9A-Za-z.+-]+)\.exe", build_text)
    if installer_match is None or build_match is None:
        raise ValidationError("インストーラーまたはビルドスクリプトのversionを検出できません")
    if not (version == installer_match.group(1) == build_match.group(1)):
        raise ValidationError(
            "versionが一致しません: "
            f"pyproject={version}, iss={installer_match.group(1)}, build={build_match.group(1)}"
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
        "PERFLENS_INCLUDE_TRACEPROCESSING",
        "win-x64",
        "WprEtlExtractor.exe",
        "rglob",
        "NOTICE.md",
        "Analysis(",
        "COLLECT(",
        'console=False',
        'contents_directory="."',
    )
    for token in required_spec_tokens:
        if token not in spec_text:
            raise ValidationError(f"PyInstaller spec is missing required token {token!r}")
    if "from perflens.gui import run_gui" not in launcher_text:
        raise ValidationError("Windows launcher does not invoke perflens.gui.run_gui")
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
    if os.environ.get("PERFLENS_INCLUDE_TRACEPROCESSING") == "1":
        extractor = repo_root / TRACEPROCESSING_PUBLISH_RELATIVE_PATH / "WprEtlExtractor.exe"
        if not extractor.is_file() or extractor.stat().st_size == 0:
            raise ValidationError(
                f"TraceProcessing packaging was requested but the staged extractor is missing: {extractor}"
            )
        wpt_dir = repo_root / TRACEPROCESSING_PUBLISH_RELATIVE_PATH / "wpt"
        if not wpt_dir.is_dir():
            raise ValidationError(
                f"TraceProcessing packaging was requested but the staged wpt/ natives are missing: {wpt_dir}"
            )


def validate_installer_script(repo_root: Path) -> None:
    script_path = repo_root / "packaging" / "installer" / "PerfLens.iss"
    text = _read_text(script_path)
    for section in ("[Setup]", "[Files]", "[Icons]", "[Run]"):
        if section not in text:
            raise ValidationError(f"Inno Setup script is missing section {section}")

    required_tokens = (
        "SourcePath",
        "dist\\windows\\PerfLens",
        "recursesubdirs",
        "createallsubdirs",
        "PresentMon.exe",
        "LICENSE.txt",
        "THIRD_PARTY.txt",
        "manifest.json",
        "NOTICE.md",
        "LicenseFile=",
        "PrivilegesRequired=lowest",
        "ArchitecturesAllowed=x64",
    )
    for token in required_tokens:
        if token not in text:
            raise ValidationError(f"Inno Setup script is missing required token {token!r}")

    # Relative source expressions are expected.  Absolute machine-local paths
    # would make the installer unreproducible on another Windows checkout.
    if re.search(r"(?i)(?:[A-Z]:\\|/home/|/users/)", text):
        raise ValidationError("Inno Setup script contains an absolute machine-local path")

    presentmon_hashes = {
        "9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191",
        "4c949341b1893c8c6ad82f7fb4eedf622cd1fd9c22a9af8f19b2dac19d1947b6",
        "e039937f1a2fc2eb8f24a25b4229551a5a8056026d2da878507e20269eb56267",
        "c087007f4880deb56e04e013e97aadc21aac97bd8db6e6126b00bfe8369a6bca",
    }
    for digest in presentmon_hashes:
        if digest not in text:
            raise ValidationError(f"Inno Setup script is missing required hash {digest}")


def validate_distribution(distribution_root: Path) -> None:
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
    _validate_wpr_profile(distribution_root / WPR_RELATIVE_PATH / WPR_PROFILE_NAME)
    extractor = distribution_root / TRACEPROCESSING_RELATIVE_PATH
    if os.environ.get("PERFLENS_INCLUDE_TRACEPROCESSING") == "1":
        if not extractor.is_file() or extractor.stat().st_size == 0:
            raise ValidationError(f"Requested TraceProcessing extractor is missing from bundle: {extractor}")
    elif extractor.exists():
        raise ValidationError(
            "TraceProcessing extractor appeared in a package without explicit PERFLENS_INCLUDE_TRACEPROCESSING=1 opt-in"
        )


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
