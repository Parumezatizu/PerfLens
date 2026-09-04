from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from perflens.bundle import BundleError, load_presentmon_bundle


def _write_bundle(root: Path, *, sha256: str | None = None) -> Path:
    root.mkdir()
    executable = root / "PresentMon.exe"
    executable.write_bytes(b"fake presentmon")
    (root / "LICENSE.txt").write_text("MIT", encoding="utf-8")
    (root / "THIRD_PARTY.txt").write_text("third party", encoding="utf-8")
    digest = sha256 or hashlib.sha256(executable.read_bytes()).hexdigest()
    license_digest = hashlib.sha256((root / "LICENSE.txt").read_bytes()).hexdigest()
    third_party_digest = hashlib.sha256((root / "THIRD_PARTY.txt").read_bytes()).hexdigest()
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "version": "2.5.1",
                "upstream_tag": "v2.5.1",
                "commit": "0123456789abcdef0123456789abcdef01234567",
                "source_url": "https://github.com/GameTechDev/PresentMon/releases/tag/v2.5.1",
                "architecture": "x86_64",
                "sha256": digest,
                "license_sha256": license_digest,
                "third_party_sha256": third_party_digest,
                "executable": "PresentMon.exe",
                "license": "LICENSE.txt",
                "third_party": "THIRD_PARTY.txt",
            }
        ),
        encoding="utf-8",
    )
    return root


def test_load_and_verify_presentmon_bundle(tmp_path: Path) -> None:
    bundle = load_presentmon_bundle(_write_bundle(tmp_path / "presentmon")).verify()

    assert bundle.version == "2.5.1"
    assert bundle.executable_path.name == "PresentMon.exe"
    assert bundle.license_path.name == "LICENSE.txt"


def test_checked_in_presentmon_component_matches_its_manifest() -> None:
    root = Path(__file__).parents[1] / "src" / "perflens" / "components" / "presentmon"

    bundle = load_presentmon_bundle(root).verify(require_trusted=True)

    assert bundle.version == "2.5.1"
    assert bundle.architecture == "x86_64"


def test_trusted_verification_rejects_self_signed_test_manifest(tmp_path: Path) -> None:
    bundle = load_presentmon_bundle(_write_bundle(tmp_path / "presentmon"))

    with pytest.raises(BundleError, match="信頼済み"):
        bundle.verify(require_trusted=True)


def test_bundle_rejects_tampered_executable(tmp_path: Path) -> None:
    root = _write_bundle(tmp_path / "presentmon")
    (root / "PresentMon.exe").write_bytes(b"tampered")

    with pytest.raises(BundleError, match="SHA-256"):
        load_presentmon_bundle(root).verify()


def test_bundle_rejects_missing_notice(tmp_path: Path) -> None:
    root = _write_bundle(tmp_path / "presentmon")
    (root / "THIRD_PARTY.txt").unlink()

    with pytest.raises(BundleError, match="THIRD_PARTY"):
        load_presentmon_bundle(root).verify()


@pytest.mark.parametrize(
    "field",
    [
        "executable",
        "license",
        "third_party",
        "version",
        "upstream_tag",
        "commit",
        "source_url",
        "architecture",
        "sha256",
        "license_sha256",
        "third_party_sha256",
    ],
)
def test_bundle_rejects_missing_manifest_fields(tmp_path: Path, field: str) -> None:
    root = _write_bundle(tmp_path / "presentmon")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    del manifest[field]
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(BundleError):
        load_presentmon_bundle(root)


def test_bundle_rejects_manifest_path_traversal(tmp_path: Path) -> None:
    root = _write_bundle(tmp_path / "presentmon")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    manifest["license"] = "../outside.txt"
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(BundleError, match="外"):
        load_presentmon_bundle(root)
