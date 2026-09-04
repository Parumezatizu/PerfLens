"""Verification of the PresentMon component shipped with PerfLens."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


_MAX_MANIFEST_BYTES = 128 * 1024
_SHA256_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")
_COMMIT_PATTERN = re.compile(r"^[0-9a-fA-F]{40}$")

_TRUSTED_COMPONENTS: dict[tuple[str, str], dict[str, str]] = {
    ("2.5.1", "x86_64"): {
        "upstream_tag": "v2.5.1",
        "commit": "3e06c7dcb922e411bae38503b51ab501be61c37f",
        "source_url": "https://github.com/GameTechDev/PresentMon/releases/download/v2.5.1/PresentMon-2.5.1-x64.exe",
        "sha256": "9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191",
        "license_sha256": "4c949341b1893c8c6ad82f7fb4eedf622cd1fd9c22a9af8f19b2dac19d1947b6",
        "third_party_sha256": "e039937f1a2fc2eb8f24a25b4229551a5a8056026d2da878507e20269eb56267",
    }
}


class BundleError(RuntimeError):
    """Raised when an embedded collector package is incomplete or untrusted."""


@dataclass(frozen=True, slots=True)
class PresentMonBundle:
    """A manifest-backed PresentMon distribution contained by PerfLens."""

    root_directory: Path
    executable_path: Path
    version: str
    upstream_tag: str
    commit: str
    source_url: str
    architecture: str
    sha256: str
    license_sha256: str
    third_party_sha256: str
    license_path: Path
    third_party_path: Path

    def verify(self, *, require_trusted: bool = False) -> "PresentMonBundle":
        """Verify the executable digest and required redistribution notices."""

        if not self.executable_path.is_file():
            raise BundleError(f"PresentMon実行ファイルが見つかりません: {self.executable_path}")
        for notice_path, label in (
            (self.license_path, "LICENSE.txt"),
            (self.third_party_path, "THIRD_PARTY.txt"),
        ):
            if not notice_path.is_file():
                raise BundleError(f"PresentMonの{label}が見つかりません: {notice_path}")
        actual = _sha256(self.executable_path)
        if actual.casefold() != self.sha256.casefold():
            raise BundleError(
                f"PresentMonのSHA-256が一致しません: expected={self.sha256}, actual={actual}"
            )
        for path, expected, label in (
            (self.license_path, self.license_sha256, "LICENSE.txt"),
            (self.third_party_path, self.third_party_sha256, "THIRD_PARTY.txt"),
        ):
            actual_notice_hash = _sha256(path)
            if actual_notice_hash.casefold() != expected.casefold():
                raise BundleError(
                    f"PresentMonの{label} SHA-256が一致しません: "
                    f"expected={expected}, actual={actual_notice_hash}"
                )
        if require_trusted:
            trusted = _TRUSTED_COMPONENTS.get((self.version, self.architecture))
            if trusted is None or any(
                getattr(self, key) != expected for key, expected in trusted.items()
            ):
                raise BundleError(
                    "PresentMonのマニフェストがPerfLensの信頼済みコンポーネント記録と一致しません"
                )
        return self


def load_presentmon_bundle(root_directory: str | Path) -> PresentMonBundle:
    """Load and validate a relative-path PresentMon manifest."""

    try:
        root = Path(root_directory).expanduser().resolve()
        manifest_path = root / "manifest.json"
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        raise BundleError(f"PresentMonのマニフェストパスが不正です: {exc}") from exc
    if not root.is_dir():
        raise BundleError(f"PresentMonの配布ディレクトリがありません: {root}")
    try:
        if manifest_path.stat().st_size > _MAX_MANIFEST_BYTES:
            raise BundleError("PresentMonのマニフェストが大きすぎます")
        content = manifest_path.read_text(encoding="utf-8-sig")
        value = json.loads(content, parse_constant=_reject_nonfinite)
    except BundleError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise BundleError(f"PresentMonのマニフェストを読み取れません: {manifest_path}: {exc}") from exc
    if not isinstance(value, dict):
        raise BundleError("PresentMonのマニフェストの最上位はobjectである必要があります")
    if value.get("schema_version") != 1:
        raise BundleError("PresentMonのマニフェストschema_versionが未対応です")

    executable_path = _manifest_path(root, value, "executable")
    license_path = _manifest_path(root, value, "license")
    third_party_path = _manifest_path(root, value, "third_party")
    version = _required_text(value, "version")
    upstream_tag = _required_text(value, "upstream_tag")
    commit = _required_text(value, "commit")
    source_url = _required_text(value, "source_url")
    architecture = _required_text(value, "architecture")
    sha256 = _required_text(value, "sha256")
    if not _COMMIT_PATTERN.fullmatch(commit):
        raise BundleError("PresentMonのcommitは40桁の16進数である必要があります")
    if not source_url.startswith("https://"):
        raise BundleError("PresentMonのsource_urlはhttps://である必要があります")
    if not _SHA256_PATTERN.fullmatch(sha256):
        raise BundleError("PresentMonのsha256は64桁の16進数である必要があります")
    license_sha256 = _required_text(value, "license_sha256")
    third_party_sha256 = _required_text(value, "third_party_sha256")
    if not _SHA256_PATTERN.fullmatch(license_sha256):
        raise BundleError("PresentMonのlicense_sha256は64桁の16進数である必要があります")
    if not _SHA256_PATTERN.fullmatch(third_party_sha256):
        raise BundleError("PresentMonのthird_party_sha256は64桁の16進数である必要があります")
    return PresentMonBundle(
        root_directory=root,
        executable_path=executable_path,
        version=version,
        upstream_tag=upstream_tag,
        commit=commit,
        source_url=source_url,
        architecture=architecture,
        sha256=sha256,
        license_sha256=license_sha256,
        third_party_sha256=third_party_sha256,
        license_path=license_path,
        third_party_path=third_party_path,
    )


def _manifest_path(root: Path, value: dict[str, Any], key: str) -> Path:
    raw = value.get(key)
    if not isinstance(raw, str) or not raw.strip():
        raise BundleError(f"PresentMonのマニフェストに{key}がありません")
    try:
        requested = Path(raw)
    except (OSError, RuntimeError, ValueError) as exc:
        raise BundleError(f"PresentMonの{key}パスが不正です: {exc}") from exc
    if requested.is_absolute():
        raise BundleError(f"PresentMonの{key}には相対パスが必要です")
    try:
        resolved = (root / requested).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise BundleError(f"PresentMonの{key}パスを解決できません: {exc}") from exc
    if not resolved.is_relative_to(root):
        raise BundleError(f"PresentMonの{key}が配布ディレクトリ外を指しています")
    return resolved


def _required_text(value: dict[str, Any], key: str) -> str:
    item = value.get(key)
    if not isinstance(item, str) or not item.strip():
        raise BundleError(f"PresentMonのマニフェストに{key}がありません")
    return item.strip()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise BundleError(f"PresentMonのハッシュを計算できません: {path}: {exc}") from exc
    return digest.hexdigest()


def _reject_nonfinite(value: str) -> None:
    raise ValueError(f"非有限値は使用できません: {value}")


__all__ = ["BundleError", "PresentMonBundle", "load_presentmon_bundle"]
