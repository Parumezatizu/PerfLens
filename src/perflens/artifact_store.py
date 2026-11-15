"""Local, source-neutral storage for immutable Run artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

from .domain import Artifact, Environment, Machine, Run


class ArtifactStoreError(RuntimeError):
    """Raised when a manifest, reference, or artifact operation is invalid."""


@dataclass(frozen=True, slots=True)
class RunManifest:
    schema_version: str
    run: Run
    artifacts: tuple[Artifact, ...] = ()
    environment: Environment | None = None
    machine: Machine | None = None


_CANONICAL_URI = re.compile(r"^artifacts/[0-9a-f]{64}\.bin$")


def _json_value(value: object) -> object:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    return value


def _run_to_json(run: Run) -> dict[str, object]:
    return _json_value(asdict(run))  # type: ignore[return-value]


def _artifact_to_json(artifact: Artifact) -> dict[str, object]:
    return _json_value(asdict(artifact))  # type: ignore[return-value]


def _parse_run(data: object) -> Run:
    if not isinstance(data, dict):
        raise ArtifactStoreError("manifest.runがオブジェクトではありません")
    values = dict(data)
    for key in ("started_at", "ended_at"):
        if values.get(key) is not None:
            try:
                values[key] = datetime.fromisoformat(values[key])
            except (TypeError, ValueError) as exc:
                raise ArtifactStoreError(f"manifestの{key}が不正です") from exc
    try:
        values["artifact_ids"] = tuple(values.get("artifact_ids", ()))
        return Run(**values)
    except (TypeError, ValueError) as exc:
        raise ArtifactStoreError("manifest.runの検証に失敗しました") from exc


def _parse_artifact(data: object) -> Artifact:
    if not isinstance(data, dict):
        raise ArtifactStoreError("manifest.artifactがオブジェクトではありません")
    try:
        return Artifact(**data)
    except (TypeError, ValueError) as exc:
        raise ArtifactStoreError("manifest.artifactの検証に失敗しました") from exc


def _parse_environment(data: object) -> Environment | None:
    if data is None:
        return None
    if not isinstance(data, dict):
        raise ArtifactStoreError("manifest.environmentが不正です")
    try:
        return Environment(**data)
    except (TypeError, ValueError) as exc:
        raise ArtifactStoreError("manifest.environmentの検証に失敗しました") from exc


def _parse_machine(data: object) -> Machine | None:
    if data is None:
        return None
    if not isinstance(data, dict):
        raise ArtifactStoreError("manifest.machineが不正です")
    try:
        return Machine(**data)
    except (TypeError, ValueError) as exc:
        raise ArtifactStoreError("manifest.machineの検証に失敗しました") from exc


class FilesystemArtifactStore:
    """Persist immutable artifacts below a root without trusting URI paths."""

    _SCHEMA_VERSION = "2"
    _READABLE_SCHEMA_VERSIONS = {"1", "2"}

    def __init__(self, root_directory: Path | str) -> None:
        try:
            self.root = Path(root_directory).expanduser().resolve()
            self.root.mkdir(parents=True, exist_ok=True)
            self._runs_root = self.root / "runs"
            self._runs_root.mkdir(parents=True, exist_ok=True)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise ArtifactStoreError(f"ArtifactStoreの保存先を準備できません: {root_directory!s}") from exc
        if self.root.is_symlink() or self._runs_root.is_symlink() or not self._runs_root.is_dir():
            raise ArtifactStoreError("ArtifactStoreの保存先が安全なディレクトリではありません")

    def _run_dir(self, run_id: str) -> Path:
        if not isinstance(run_id, str) or not run_id:
            raise ArtifactStoreError("run_idが不正です")
        return self._runs_root / hashlib.sha256(run_id.encode("utf-8")).hexdigest()

    def _manifest_path(self, run_id: str) -> Path:
        return self._run_dir(run_id) / "run.manifest.json"

    @staticmethod
    def _canonical_uri(uri: object) -> str:
        if not isinstance(uri, str) or _CANONICAL_URI.fullmatch(uri) is None:
            raise ArtifactStoreError("artifact URIがcanonical形式ではありません")
        return uri

    @staticmethod
    def _expected_uri(artifact_id: str) -> str:
        return f"artifacts/{hashlib.sha256(artifact_id.encode('utf-8')).hexdigest()}.bin"

    def _artifact_path(self, artifact: Artifact) -> Path:
        uri = self._canonical_uri(artifact.uri)
        if uri != self._expected_uri(artifact.artifact_id):
            raise ArtifactStoreError("artifact URIとartifact_idが一致しません")
        run_directory = self._run_dir(artifact.run_id)
        artifact_directory = run_directory / "artifacts"
        if run_directory.is_symlink() or artifact_directory.is_symlink():
            raise ArtifactStoreError("artifactの保存先にsymlinkが含まれています")
        path = run_directory / uri
        if path.is_symlink():
            raise ArtifactStoreError("artifact pathがsymlinkです")
        try:
            resolved = path.resolve(strict=False)
            if not resolved.is_relative_to(self.root) or resolved.parent != artifact_directory.resolve():
                raise ArtifactStoreError("artifact pathがStore外です")
        except (OSError, RuntimeError) as exc:
            raise ArtifactStoreError("artifact pathを検証できません") from exc
        return path

    @staticmethod
    def _same_run_metadata(left: Run, right: Run) -> bool:
        return replace(left, artifact_ids=()) == replace(right, artifact_ids=())

    def _validate_manifest(self, manifest: RunManifest) -> None:
        if not isinstance(manifest, RunManifest) or manifest.schema_version not in self._READABLE_SCHEMA_VERSIONS:
            raise ArtifactStoreError("manifestのschema_versionが不正です")
        if manifest.environment is not None and manifest.run.environment_id != manifest.environment.environment_id:
            raise ArtifactStoreError("environment snapshotとRunのIDが不一致です")
        if manifest.machine is not None and manifest.run.machine_id != manifest.machine.machine_id:
            raise ArtifactStoreError("machine snapshotとRunのIDが不一致です")
        artifact_ids = [item.artifact_id for item in manifest.artifacts]
        if len(set(artifact_ids)) != len(artifact_ids):
            raise ArtifactStoreError("manifestのartifact_idが重複しています")
        if set(artifact_ids) != set(manifest.run.artifact_ids):
            raise ArtifactStoreError("manifestのRun.artifact_idsとartifactsが一致しません")
        for artifact in manifest.artifacts:
            if artifact.run_id != manifest.run.run_id:
                raise ArtifactStoreError("artifactのrun_idが不一致です")
            if self._canonical_uri(artifact.uri) != self._expected_uri(artifact.artifact_id):
                raise ArtifactStoreError("artifact URIとartifact_idが一致しません")

    def _read_path(self, path: Path, expected_run_id: str | None = None) -> RunManifest:
        try:
            if path.is_symlink():
                raise ArtifactStoreError("manifest pathがsymlinkです")
            with path.open(encoding="utf-8") as stream:
                data = json.load(stream)
            if not isinstance(data, dict) or data.get("schema_version") not in self._READABLE_SCHEMA_VERSIONS:
                raise ArtifactStoreError("manifestのschema_versionが不正です")
            raw_artifacts = data.get("artifacts", ())
            if not isinstance(raw_artifacts, (list, tuple)):
                raise ArtifactStoreError("manifest.artifactsが配列ではありません")
            artifacts = tuple(_parse_artifact(item) for item in raw_artifacts)
            version = str(data["schema_version"])
            environment = _parse_environment(data.get("environment"))
            machine = _parse_machine(data.get("machine"))
            manifest = RunManifest(version, _parse_run(data.get("run")), artifacts, environment, machine)
            if expected_run_id is not None and manifest.run.run_id != expected_run_id:
                raise ArtifactStoreError("manifestのID整合性が不正です")
            self._validate_manifest(manifest)
            return manifest
        except ArtifactStoreError:
            raise
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
            raise ArtifactStoreError(f"manifestを読み込めません: {path}") from exc

    def _read(self, run_id: str) -> RunManifest:
        return self._read_path(self._manifest_path(run_id), run_id)

    def _write(self, manifest: RunManifest) -> None:
        directory = self._run_dir(manifest.run.run_id)
        if directory.exists() and directory.is_symlink():
            raise ArtifactStoreError("Runの保存先がsymlinkです")
        directory.mkdir(parents=True, exist_ok=True)
        payload = {"schema_version": manifest.schema_version, "run": _run_to_json(manifest.run),
                   "artifacts": [_artifact_to_json(item) for item in manifest.artifacts],
                   "environment": _json_value(asdict(manifest.environment)) if manifest.environment else None,
                   "machine": _json_value(asdict(manifest.machine)) if manifest.machine else None}
        fd, temporary = tempfile.mkstemp(prefix=".manifest-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._manifest_path(manifest.run.run_id))
        except (OSError, TypeError, ValueError) as exc:
            raise ArtifactStoreError("manifestを保存できません") from exc
        finally:
            if os.path.exists(temporary):
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def register_run(
        self,
        run: Run,
        artifacts: tuple[Artifact, ...] = (),
        *,
        environment: Environment | None = None,
        machine: Machine | None = None,
    ) -> RunManifest:
        if not isinstance(run, Run) or not isinstance(artifacts, tuple):
            raise ArtifactStoreError("Runとartifactsの型が不正です")
        if not all(isinstance(item, Artifact) for item in artifacts):
            raise ArtifactStoreError("artifactsにArtifact以外の値があります")
        if environment is not None and not isinstance(environment, Environment):
            raise ArtifactStoreError("environmentの型が不正です")
        if machine is not None and not isinstance(machine, Machine):
            raise ArtifactStoreError("machineの型が不正です")
        if environment is not None and run.environment_id != environment.environment_id:
            raise ArtifactStoreError("environment snapshotとRunのIDが不一致です")
        if machine is not None and run.machine_id != machine.machine_id:
            raise ArtifactStoreError("machine snapshotとRunのIDが不一致です")
        if any(item.run_id != run.run_id for item in artifacts):
            raise ArtifactStoreError("artifactのrun_idがRunと一致しません")
        if len({item.artifact_id for item in artifacts}) != len(artifacts):
            raise ArtifactStoreError("artifact_idが重複しています")
        for item in artifacts:
            self._canonical_uri(item.uri)
        artifact_ids = tuple(dict.fromkeys((*run.artifact_ids, *(item.artifact_id for item in artifacts))))
        normalized_run = replace(run, artifact_ids=artifact_ids)
        try:
            existing = self._read(run.run_id)
        except ArtifactStoreError:
            if self._manifest_path(run.run_id).exists():
                raise
            existing = None
        if existing is not None:
            if not self._same_run_metadata(existing.run, normalized_run):
                raise ArtifactStoreError("既存Runのメタデータが衝突しています")
            if (
                environment is not None
                and existing.environment is not None
                and existing.environment != environment
            ):
                raise ArtifactStoreError("既存Environment snapshotの内容が衝突しています")
            if (
                machine is not None
                and existing.machine is not None
                and existing.machine != machine
            ):
                raise ArtifactStoreError("既存Machine snapshotの内容が衝突しています")
            provided_ids = {item.artifact_id for item in artifacts}
            if not (set(run.artifact_ids) - set(existing.run.artifact_ids)).issubset(provided_ids):
                raise ArtifactStoreError("既存Runにないartifact_idが指定されています")
            known = {item.artifact_id: item for item in existing.artifacts}
            merged = list(existing.artifacts)
            for item in artifacts:
                if item.artifact_id in known and known[item.artifact_id] != item:
                    raise ArtifactStoreError("既存artifactのメタデータが衝突しています")
                if item.artifact_id not in known:
                    merged.append(item)
            merged_run = replace(
                existing.run,
                artifact_ids=tuple(dict.fromkeys((*existing.run.artifact_ids, *(item.artifact_id for item in artifacts)))),
            )
            merged_manifest = RunManifest(
                self._SCHEMA_VERSION,
                merged_run,
                tuple(merged),
                environment if environment is not None else existing.environment,
                machine if machine is not None else existing.machine,
            )
            self._validate_manifest(merged_manifest)
            if merged_manifest != existing:
                self._write(merged_manifest)
            return merged_manifest
        manifest = RunManifest(self._SCHEMA_VERSION, normalized_run, artifacts, environment, machine)
        self._validate_manifest(manifest)
        self._write(manifest)
        return manifest

    def read_manifest(self, run_id: str) -> RunManifest:
        return self._read(run_id)

    def list_manifests(self, limit: int = 1000) -> tuple[RunManifest, ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10000:
            raise ArtifactStoreError("manifest一覧のlimitが不正です")
        manifests: list[RunManifest] = []
        try:
            entries = sorted(self._runs_root.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            raise ArtifactStoreError("Run一覧を読み込めません") from exc
        for directory in entries:
            if directory.is_symlink():
                raise ArtifactStoreError("Runの保存先にsymlinkが含まれています")
            if not directory.is_dir() or re.fullmatch(r"[0-9a-f]{64}", directory.name) is None:
                continue
            manifest_path = directory / "run.manifest.json"
            if not manifest_path.exists() and not manifest_path.is_symlink():
                continue
            if manifest_path.is_symlink():
                raise ArtifactStoreError("manifest pathがsymlinkです")
            manifest = self._read_path(manifest_path)
            expected_directory = hashlib.sha256(manifest.run.run_id.encode("utf-8")).hexdigest()
            if expected_directory != directory.name:
                raise ArtifactStoreError("manifestのrun_idと保存先hashが不一致です")
            manifests.append(manifest)
        return tuple(sorted(manifests, key=lambda item: (
            -(item.run.started_at.timestamp() if item.run.started_at is not None else float("-inf")),
            item.run.run_id,
        ))[:limit])

    def put(self, artifact: Artifact, source: BinaryIO) -> Artifact:
        if not isinstance(artifact, Artifact) or not hasattr(source, "read"):
            raise ArtifactStoreError("artifactまたはsourceの型が不正です")
        try:
            manifest = self._read(artifact.run_id)
        except ArtifactStoreError as exc:
            raise ArtifactStoreError("put前にRunをregisterしてください") from exc
        existing = next((item for item in manifest.artifacts if item.artifact_id == artifact.artifact_id), None)
        relative_uri = self._expected_uri(artifact.artifact_id)
        canonical_artifact = replace(artifact, uri=relative_uri, size_bytes=None, sha256=None)
        path = self._artifact_path(canonical_artifact)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".artifact-", dir=path.parent)
        digest = hashlib.sha256()
        size = 0
        placed_new_file = False
        try:
            with os.fdopen(fd, "wb") as target:
                while chunk := source.read(1024 * 1024):
                    if not isinstance(chunk, bytes):
                        raise ArtifactStoreError("source.read()はbytesを返す必要があります")
                    target.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
                target.flush()
                os.fsync(target.fileno())
            actual_digest = digest.hexdigest()
            if artifact.sha256 is not None and artifact.sha256.lower() != actual_digest:
                raise ArtifactStoreError("宣言されたsha256と内容が一致しません")
            if artifact.size_bytes is not None and artifact.size_bytes != size:
                raise ArtifactStoreError("宣言されたsize_bytesと内容が一致しません")
            if existing is not None:
                same_metadata = all(
                    getattr(existing, name) == getattr(artifact, name)
                    for name in ("run_id", "role", "source", "content_type", "producer", "schema_version")
                )
                if not same_metadata or existing.sha256 != actual_digest or existing.size_bytes != size:
                    raise ArtifactStoreError("既存artifactの内容またはメタデータが衝突しています")
                existing_path = self._artifact_path(existing)
                if existing_path.is_symlink():
                    raise ArtifactStoreError("既存artifact pathがsymlinkです")
                if existing_path.is_file():
                    _verify_artifact_file(existing_path, existing)
                else:
                    os.replace(temporary, existing_path)
                return existing
            canonical = replace(artifact, uri=relative_uri, size_bytes=size, sha256=actual_digest)
            if path.exists() or path.is_symlink():
                if not path.is_file() or _file_digest(path) != actual_digest:
                    raise ArtifactStoreError("artifact内容は上書きできません")
            else:
                os.replace(temporary, path)
                placed_new_file = True
            updated_run = replace(
                manifest.run,
                artifact_ids=tuple(dict.fromkeys((*manifest.run.artifact_ids, canonical.artifact_id))),
            )
            self._write(RunManifest(self._SCHEMA_VERSION, updated_run, manifest.artifacts + (canonical,), manifest.environment, manifest.machine))
            return canonical
        except (ArtifactStoreError, OSError, ValueError, AttributeError) as exc:
            if placed_new_file:
                try:
                    if path.is_file() and not path.is_symlink():
                        path.unlink()
                except OSError:
                    pass
            if isinstance(exc, ArtifactStoreError):
                raise
            raise ArtifactStoreError("artifactを保存できません") from exc
        finally:
            if os.path.exists(temporary):
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def remove_derived_artifact(self, artifact: Artifact) -> None:
        """Remove one newly-created derived artifact during a failed batch.

        Raw artifacts are intentionally outside this narrow rollback operation.
        The manifest is updated before the exact derived file is unlinked, so
        a cleanup failure can leave an unreachable derived file but never a
        Run manifest that references a missing raw or derived input.
        """
        if not isinstance(artifact, Artifact) or artifact.role not in {"normalized", "analysis"}:
            raise ArtifactStoreError("ロールバック対象はnormalizedまたはanalysis artifactに限られます")
        manifest = self._read(artifact.run_id)
        registered = next((item for item in manifest.artifacts if item.artifact_id == artifact.artifact_id), None)
        if registered is None:
            return
        if registered != artifact:
            raise ArtifactStoreError("ロールバック対象artifactのメタデータが一致しません")
        path = self._artifact_path(registered)
        if path.is_symlink():
            raise ArtifactStoreError("ロールバック対象artifact pathがsymlinkです")
        if path.is_file():
            _verify_artifact_file(path, registered)
        elif path.exists():
            raise ArtifactStoreError("ロールバック対象artifact pathが通常ファイルではありません")
        updated_artifacts = tuple(item for item in manifest.artifacts if item.artifact_id != artifact.artifact_id)
        updated_run = replace(
            manifest.run,
            artifact_ids=tuple(item for item in manifest.run.artifact_ids if item != artifact.artifact_id),
        )
        self._write(
            RunManifest(
                self._SCHEMA_VERSION,
                updated_run,
                updated_artifacts,
                manifest.environment,
                manifest.machine,
            )
        )
        try:
            if path.exists() or path.is_symlink():
                path.unlink()
        except OSError as exc:
            raise ArtifactStoreError("Derived Artifactのファイルをロールバックできません") from exc

    def open(self, artifact: Artifact) -> BinaryIO:
        try:
            manifest = self._read(artifact.run_id)
        except ArtifactStoreError as exc:
            raise ArtifactStoreError("Run manifestがありません") from exc
        registered = next((item for item in manifest.artifacts if item.artifact_id == artifact.artifact_id), None)
        if registered is None or registered != artifact:
            raise ArtifactStoreError("未登録または非canonicalなartifactです")
        path = self._artifact_path(artifact)
        try:
            resolved = path.resolve(strict=True)
            if resolved.parent != path.parent.resolve() or path.is_symlink() or not path.is_file():
                raise ArtifactStoreError("artifact pathが安全ではありません")
            _verify_artifact_file(resolved, registered)
            stream = resolved.open("rb")
            return stream
        except ArtifactStoreError:
            raise
        except OSError as exc:
            raise ArtifactStoreError("artifactを開けません") from exc

    def list_for_run(self, run_id: str) -> tuple[Artifact, ...]:
        return self._read(run_id).artifacts


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_artifact_file(path: Path, artifact: Artifact) -> None:
    if artifact.size_bytes is None or artifact.sha256 is None:
        raise ArtifactStoreError("artifactに完全な整合性情報がありません")
    try:
        if path.stat().st_size != artifact.size_bytes or _file_digest(path) != artifact.sha256:
            raise ArtifactStoreError("artifactの内容がmanifestのSHA-256またはサイズと一致しません")
    except OSError as exc:
        raise ArtifactStoreError("artifactの整合性を確認できません") from exc


__all__ = ["ArtifactStoreError", "FilesystemArtifactStore", "RunManifest"]
