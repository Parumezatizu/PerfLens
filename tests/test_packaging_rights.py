"""Rights/packaging groundwork tests: license, notices, SBOM consistency."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

_SPEC = importlib.util.spec_from_file_location(
    "validate_windows_package", REPO_ROOT / "packaging" / "validate_windows_package.py"
)
assert _SPEC is not None and _SPEC.loader is not None
validate_windows_package = importlib.util.module_from_spec(_SPEC)
sys.modules.setdefault("validate_windows_package", validate_windows_package)
_SPEC.loader.exec_module(validate_windows_package)


def test_project_license_is_expected_mit_text() -> None:
    text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in text
    assert "Copyright (c) 2026 parumezatizu" in text


def test_license_snapshots_match_recorded_hashes() -> None:
    validate_windows_package.validate_license_groundwork(REPO_ROOT)


def test_sbom_matches_component_records() -> None:
    validate_windows_package.validate_sbom(REPO_ROOT)


def test_sbom_generation_is_deterministic() -> None:
    spec = importlib.util.spec_from_file_location(
        "generate_sbom", REPO_ROOT / "packaging" / "generate_sbom.py"
    )
    assert spec is not None and spec.loader is not None
    generate_sbom = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("generate_sbom", generate_sbom)
    spec.loader.exec_module(generate_sbom)

    first = json.dumps(generate_sbom.build_sbom(), ensure_ascii=False, indent=2, sort_keys=True)
    second = json.dumps(generate_sbom.build_sbom(), ensure_ascii=False, indent=2, sort_keys=True)
    assert first == second
    committed = (REPO_ROOT / "packaging" / "sbom.cdx.json").read_text(encoding="utf-8").rstrip("\n")
    assert first == committed


def test_code_version_matches_pyproject() -> None:
    from perflens import __copyright__, __license__, __version__

    version = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    assert __version__ == version
    assert __license__ == "MIT"
    assert __copyright__ == "Copyright (c) 2026 parumezatizu"


def test_installer_license_page_uses_project_license() -> None:
    text = (REPO_ROOT / "packaging" / "installer" / "PerfLens.iss").read_text(encoding="utf-8")
    assert "LicenseFile={#RepoRoot}\\LICENSE" in text
    assert "AppCopyright=Copyright (c) 2026 parumezatizu" in text
    # The license page must not show a bundled component's license as the app license.
    assert "LicenseFile={#PresentMonSource}\\LICENSE.txt" not in text


def test_installer_actually_installs_project_license() -> None:
    """The LicenseFile page alone does not put the text on disk; this entry does."""
    text = (REPO_ROOT / "packaging" / "installer" / "PerfLens.iss").read_text(encoding="utf-8")
    assert 'Source: "{#RepoRoot}\\LICENSE"; DestDir: "{app}\\licenses\\PerfLens"' in text
    assert 'Source: "{#RepoRoot}\\licenses\\python\\SOURCE.txt"' in text
    assert 'Source: "{#RepoRoot}\\licenses\\pyinstaller\\SOURCE.txt"' in text
    assert 'Source: "{#RepoRoot}\\licenses\\tcltk\\SOURCE.txt"' in text


def test_spec_ships_project_license_in_onedir_tree() -> None:
    """Direct folder distribution of dist\\windows\\PerfLens must carry the MIT notice."""
    text = (REPO_ROOT / "packaging" / "PerfLens.spec").read_text(encoding="utf-8")
    assert '(str(LICENSE_FILE), "licenses/PerfLens")' in text


def test_cli_version_reports_license(capsys) -> None:
    from perflens import __copyright__, __license__, __version__
    from perflens.cli import build_parser

    parser = build_parser()
    try:
        parser.parse_args(["--version"])
    except SystemExit as exc:
        assert exc.code == 0
    else:  # pragma: no cover - argparse version action always exits
        raise AssertionError("--version did not exit")
    # The user-facing output itself must carry version/copyright/license,
    # not just the interpolated constants.
    output = capsys.readouterr().out
    assert __version__ in output
    assert "parumezatizu" in output
    assert __license__ in output
    # The version string itself is f-string interpolated from the constants;
    # check the constants carry the decided values (independent of the parser).
    assert __version__ == "0.3.0"
    assert __license__ == "MIT"
    assert __copyright__ == "Copyright (c) 2026 parumezatizu"


def _make_minimal_dist(root: Path, *, edition: str = "product") -> Path:
    """Assemble a dist tree from the real repository files (plus placeholders).

    PresentMon files are the real ones so manifest hash checks pass; the
    executable and runtime DLLs are placeholders because the test asserts
    presence/identity of legal files and version records, not a real build.
    """

    dist = root / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    (dist / "PerfLens.exe").write_bytes(b"placeholder-executable")
    (dist / f"edition-{edition}.json").write_text(
        json.dumps({"edition": edition}) + "\n", encoding="utf-8"
    )
    presentmon = dist / "perflens" / "components" / "presentmon"
    presentmon.mkdir(parents=True)
    for name in ("PresentMon.exe", "LICENSE.txt", "THIRD_PARTY.txt", "manifest.json"):
        shutil.copy(REPO_ROOT / "src" / "perflens" / "components" / "presentmon" / name, presentmon / name)
    if edition == "developer":
        wpr = dist / "perflens" / "components" / "wpr"
        wpr.mkdir(parents=True)
        shutil.copy(
            REPO_ROOT / "src" / "perflens" / "components" / "wpr" / "StutterLight.wprp",
            wpr / "StutterLight.wprp",
        )
    shutil.copytree(REPO_ROOT / "qml", dist / "qml")
    qt_qml = dist / "PySide6" / "qml"
    for candidates in validate_windows_package.REQUIRED_QT_QML_MODULES.values():
        relative, module = candidates[-1]
        qmldir = qt_qml / relative
        qmldir.parent.mkdir(parents=True, exist_ok=True)
        qmldir.write_text(f"module {module}\nplugin testplugin\ndesignersupported\n", encoding="utf-8")
        (qmldir.parent / "testplugin.dll").write_bytes(b"placeholder-QML-plugin")
    (dist / "licenses" / "PerfLens").mkdir(parents=True)
    shutil.copy(REPO_ROOT / "LICENSE", dist / "licenses" / "PerfLens" / "LICENSE")
    shutil.copy(REPO_ROOT / "NOTICE.md", dist / "NOTICE.md")
    shutil.copy(REPO_ROOT / "packaging" / "sbom.cdx.json", dist / "sbom.cdx.json")
    for relative in validate_windows_package.DISTRIBUTED_LICENSE_FILES:
        target = dist / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / relative, target)
    for dll in validate_windows_package._expected_runtime_dll_names():
        (dist / dll).write_bytes(b"placeholder-runtime")
    dist.joinpath("build-info.json").write_text(
        json.dumps(
            {
                "python_version": "3.12.10",
                "tcl_version": "8.6.15",
                "tk_version": "8.6.15",
                "pyinstaller_version": "6.22.2",
                "pyside6_version": "6.10.3",
                "shiboken6_version": "6.10.3",
                "qt_version": "6.10.3",
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return dist


def test_dist_validation_accepts_a_complete_bundle(tmp_path: Path) -> None:
    validate_windows_package.validate_distribution(REPO_ROOT, _make_minimal_dist(tmp_path))


@pytest.mark.parametrize(("relative", "message"), [
    ("qml/PerfLens.qml", "application QML PerfLens.qml"),
    ("qml/BResults.qml", "application QML BResults.qml"),
    ("PySide6/qml/QtQuick/Controls/Basic/qmldir", "Qt QML import module QtQuick.Controls.Basic"),
    ("PySide6/qml/QtQuick/Dialogs/quickimpl/testplugin.dll", "missing its plugin DLL"),
])
def test_dist_validation_rejects_missing_required_qml(tmp_path: Path, relative: str, message: str) -> None:
    dist = _make_minimal_dist(tmp_path)
    (dist / relative).unlink()
    with pytest.raises(validate_windows_package.ValidationError, match=message):
        validate_windows_package.validate_distribution(REPO_ROOT, dist)


@pytest.mark.parametrize("option", [None, "1"])
@pytest.mark.parametrize("relative", [
    "perflens/components/wpr/WprEtlExtractor.exe",
    "perflens/components/wpr/wpt/perf.dll",
    "perflens/components/wpr/hostfxr.dll",
    "tools/wpr_etl/windows/publish/win-x64/runtime.dll",
    "WprEtlExtractor.runtimeconfig.json",
])
def test_release_dist_rejects_traceprocessing_payload(tmp_path: Path, monkeypatch, option, relative: str) -> None:
    if option is None:
        monkeypatch.delenv("PERFLENS_INCLUDE_TRACEPROCESSING", raising=False)
    else:
        monkeypatch.setenv("PERFLENS_INCLUDE_TRACEPROCESSING", option)
    dist = _make_minimal_dist(tmp_path)
    payload = dist / relative
    payload.parent.mkdir(parents=True, exist_ok=True)
    payload.write_bytes(b"developer payload")
    with pytest.raises(validate_windows_package.ValidationError, match="TraceProcessing|WPR"):
        validate_windows_package.validate_distribution(REPO_ROOT, dist)


def test_developer_dist_requires_explicit_validator_option(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PERFLENS_INCLUDE_TRACEPROCESSING", "1")
    dist = _make_minimal_dist(tmp_path, edition="developer")
    assert validate_windows_package.main(["--dist", str(dist), "--edition", "developer"]) == 0
    repo = tmp_path / "repo"
    repo.mkdir()
    for name in ("packaging", "src", "licenses", "qml", "assets"):
        shutil.copytree(REPO_ROOT / name, repo / name)
    for name in ("LICENSE", "NOTICE.md", "pyproject.toml"):
        shutil.copyfile(REPO_ROOT / name, repo / name)
    staged = repo / validate_windows_package.TRACEPROCESSING_PUBLISH_RELATIVE_PATH / "win-x64"
    (staged / "wpt").mkdir(parents=True)
    for name in ("WprEtlExtractor.exe", "WprEtlExtractor.deps.json",
                 "WprEtlExtractor.runtimeconfig.json", "hostfxr.dll", "hostpolicy.dll", "wpt/perf.dll"):
        (staged / name).write_bytes(b"developer payload")
    wpr = dist / validate_windows_package.WPR_RELATIVE_PATH
    shutil.copytree(staged, wpr, dirs_exist_ok=True)
    args = ["--repo-root", str(repo), "--dist", str(dist), "--edition", "developer"]
    assert validate_windows_package.main(args) == 1
    assert validate_windows_package.main([*args, "--developer-build"]) == 0
    for relative in ("hostfxr.dll", "wpt/perf.dll"):
        (wpr / relative).unlink()
        assert validate_windows_package.main([*args, "--developer-build"]) == 1
        shutil.copyfile(staged / relative, wpr / relative)


def test_installer_build_guard_precedes_build_steps(tmp_path: Path, monkeypatch) -> None:
    path = REPO_ROOT / "packaging/build_windows.ps1"
    script = path.read_text(encoding="utf-8")
    guard = 'if ($IncludeTraceProcessing -and $BuildInstaller) {\n    throw '
    assert '$IncludeTraceProcessing = $env:PERFLENS_INCLUDE_TRACEPROCESSING -eq "1"' in script
    assert script.index(guard) < script.index("-m pip install") < script.index("-m PyInstaller")
    validate_windows_package.validate_installer_script(REPO_ROOT)
    if sys.platform == "win32":
        monkeypatch.setenv("PERFLENS_INCLUDE_TRACEPROCESSING", "1")
        result = subprocess.run(
            [
                "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", str(path), "-BuildInstaller",
                "-PythonCommand", str(tmp_path / "unavailable-python.exe"),
            ],
            capture_output=True, text=True, timeout=30,
        )
        assert result.returncode != 0
        assert "-BuildInstaller is not allowed with PERFLENS_INCLUDE_TRACEPROCESSING=1" in result.stderr


def test_dist_validation_rejects_missing_or_corrupted_shipped_files(tmp_path: Path) -> None:
    dist = _make_minimal_dist(tmp_path)
    (dist / "licenses" / "PerfLens" / "LICENSE").unlink()
    with pytest.raises(validate_windows_package.ValidationError):
        validate_windows_package.validate_distribution(REPO_ROOT, dist)

    dist = _make_minimal_dist(tmp_path / "corrupt")
    with (dist / "NOTICE.md").open("a", encoding="utf-8") as stream:
        stream.write("tampered")
    with pytest.raises(validate_windows_package.ValidationError):
        validate_windows_package.validate_distribution(REPO_ROOT, dist)

    dist = _make_minimal_dist(tmp_path / "pyside6-license-missing")
    (dist / "licenses" / "pyside6" / "LICENSE.LGPLv3").unlink()
    with pytest.raises(validate_windows_package.ValidationError, match="pyside6"):
        validate_windows_package.validate_distribution(REPO_ROOT, dist)

    dist = _make_minimal_dist(tmp_path / "gpl-qml-present")
    vkb = dist / "PySide6" / "qml" / "QtQuick" / "VirtualKeyboard"
    vkb.mkdir(parents=True)
    (vkb / "qmldir").write_text("module QtQuick.VirtualKeyboard\n", encoding="utf-8")
    with pytest.raises(validate_windows_package.ValidationError, match="GPL-only"):
        validate_windows_package.validate_distribution(REPO_ROOT, dist)


def test_dist_validation_rejects_toolchain_version_drift(tmp_path: Path) -> None:
    dist = _make_minimal_dist(tmp_path)
    info = json.loads((dist / "build-info.json").read_text(encoding="utf-8"))
    info["python_version"] = "3.13.0"
    (dist / "build-info.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with pytest.raises(validate_windows_package.ValidationError):
        validate_windows_package.validate_distribution(REPO_ROOT, dist)

    dist = _make_minimal_dist(tmp_path / "dll")
    (dist / "python312.dll").unlink()
    with pytest.raises(validate_windows_package.ValidationError):
        validate_windows_package.validate_distribution(REPO_ROOT, dist)


def test_sbom_reports_expected_bundled_versions() -> None:
    """Independent of the validator: pinned runtime versions and MIT root license."""
    sbom = json.loads((REPO_ROOT / "packaging" / "sbom.cdx.json").read_text(encoding="utf-8"))
    components = {c["name"]: c for c in sbom["components"]}
    assert components["python"]["version"] == "3.12.10"
    assert components["tcl"]["version"] == "8.6.15"
    assert components["tk"]["version"] == "8.6.15"
    assert components["pyinstaller"]["version"] == "6.22.2"
    assert components["PresentMon"]["version"] == "2.5.1"
    assert sbom["metadata"]["component"]["licenses"] == [{"license": {"id": "MIT"}}]
    excluded = {c["name"]: c for c in sbom["components"] if c.get("scope") == "excluded"}
    assert set(excluded) == {
        "Microsoft.Windows.EventTracing.Processing.All",
        "Microsoft.NETCore.App.Runtime.win-x64",
    }

def test_qml_does_not_hardcode_the_project_version() -> None:
    version = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    for path in sorted((REPO_ROOT / "qml").rglob("*.qml")):
        text = path.read_text(encoding="utf-8")
        assert f'"{version}"' not in text, f"{path.relative_to(REPO_ROOT)} hardcodes {version}"
        assert f"'{version}'" not in text, f"{path.relative_to(REPO_ROOT)} hardcodes {version}"

def test_windows_bundle_requests_administrator_privileges() -> None:
    text = (REPO_ROOT / "packaging" / "PerfLens.spec").read_text(encoding="utf-8")
    assert "uac_admin=True" in text


def test_product_dist_rejects_wpr_profile(tmp_path: Path) -> None:
    dist = _make_minimal_dist(tmp_path)
    wpr = dist / "perflens" / "components" / "wpr"
    wpr.mkdir(parents=True)
    shutil.copy(
        REPO_ROOT / "src" / "perflens" / "components" / "wpr" / "StutterLight.wprp",
        wpr / "StutterLight.wprp",
    )
    with pytest.raises(validate_windows_package.ValidationError, match="WPR"):
        validate_windows_package.validate_distribution(REPO_ROOT, dist)
