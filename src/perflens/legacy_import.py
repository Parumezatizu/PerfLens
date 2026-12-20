"""Read-only importer for the v0 SessionStore layout."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .artifact_store import ArtifactStoreError, FilesystemArtifactStore, RunManifest
from .domain import Artifact, Environment, Run


class LegacyImportError(RuntimeError):
    """Raised when a legacy session cannot be imported safely."""


class LegacySessionImporter:
    """Import one v0 session without modifying its source directory."""

    _FILES = (
        ("capture.csv", "raw_capture", "presentmon", "text/csv"),
        ("wpr.etl", "raw_capture", "wpr", "application/x-etl"),
        ("wpr_aborted.etl", "raw_capture", "wpr", "application/x-etl"),
        ("etw_normalized.jsonl", "normalized", "etw", "application/x-ndjson"),
        ("stutter_candidates.json", "other", "presentmon", "application/json"),
        ("clock_sync.json", "other", "perflens", "application/json"),
        ("foreground_timeline.json", "other", "perflens", "application/json"),
        ("wpr_quality.json", "status", "wpr", "application/json"),
        ("status.json", "status", "legacy-session", "application/json"),
        ("manifest.json", "manifest", "legacy-session", "application/json"),
        ("analysis.json", "analysis", "perflens", "application/json"),
        ("ai_analysis_prompt.md", "prompt", "perflens", "text/markdown"),
    )
    _STATE_MAP = {
        "completed": "collected",
        "failed": "failed",
        "ready": "collecting",
        "capturing": "collecting",
        "stopping": "collecting",
        "analyzing": "collecting",
    }
    _SAFE_PART = re.compile(r"[^A-Za-z0-9._:-]+")

    def __init__(self, target_store: FilesystemArtifactStore) -> None:
        if not isinstance(target_store, FilesystemArtifactStore):
            raise TypeError("target_storeはFilesystemArtifactStoreである必要があります")
        self._target_store = target_store

    def import_session(self, session_directory: str | Path) -> RunManifest:
        source = self._source_directory(session_directory)
        self._reject_overlap(source)
        snapshots = self._snapshot_files(source)
        source_fingerprint = self._fingerprint_files(snapshots)
        manifest_data = self._read_json(snapshots["manifest.json"], "manifest.json")
        status_data = None
        for filename in ("status.json", "analysis.json"):
            if filename in snapshots:
                parsed = self._read_json(snapshots[filename], filename)
                if filename == "status.json":
                    status_data = parsed
        run, environment, producer = self._legacy_run(manifest_data, source)
        self._validate_status(status_data, manifest_data)

        artifacts: list[tuple[Artifact, Path]] = []
        for filename, role, default_source, content_type in self._FILES:
            path = snapshots.get(filename)
            if path is None:
                continue
            artifact_id = self._artifact_id(run.run_id, filename)
            artifact_producer = {
                "wpr": "WprMemoryCollector",
                "etw": "TraceProcessingAdapter",
                "perflens": "PerfLens",
            }.get(default_source, producer)
            artifacts.append(
                (
                    Artifact(
                        artifact_id=artifact_id,
                        run_id=run.run_id,
                        role=role,
                        source=default_source,
                        uri=f"legacy/{filename}",
                        content_type=content_type,
                        producer=artifact_producer,
                        schema_version="legacy-session-v1",
                    ),
                    path,
                )
            )

        target_run_directory = self._target_run_directory(run.run_id)
        target_run_existed = target_run_directory.exists() or target_run_directory.is_symlink()
        self._preflight_existing_run(target_run_directory, run, environment, artifacts)
        try:
            self._target_store.register_run(run, environment=environment)
            for artifact, path in artifacts:
                with path.open("rb") as stream:
                    self._target_store.put(artifact, stream)
            result = self._target_store.read_manifest(run.run_id)
            self._verify_source_unchanged(snapshots, source_fingerprint)
        except LegacyImportError:
            self._rollback_new_run(target_run_directory, target_run_existed)
            raise
        except (ArtifactStoreError, OSError, TypeError, ValueError) as exc:
            self._rollback_new_run(target_run_directory, target_run_existed)
            raise LegacyImportError(f"旧セッションを取り込めません: {source.name}") from exc
        return result

    @staticmethod
    def _source_directory(value: str | Path) -> Path:
        try:
            candidate = Path(value).expanduser()
            if candidate.is_symlink():
                raise LegacyImportError("旧セッションの入力ディレクトリがsymlinkです")
            source = candidate.resolve(strict=True)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise LegacyImportError("旧セッションディレクトリを解決できません") from exc
        if not source.is_dir() or source.is_symlink():
            raise LegacyImportError("旧セッションの入力はディレクトリである必要があります")
        return source

    def _reject_overlap(self, source: Path) -> None:
        target = self._target_store.root.resolve()
        if source == target or source.is_relative_to(target) or target.is_relative_to(source):
            raise LegacyImportError("旧セッションとArtifactStoreの保存先を重ねられません")

    @classmethod
    def _snapshot_files(cls, source: Path) -> dict[str, Path]:
        result: dict[str, Path] = {}
        for filename, _role, _source, _content_type in cls._FILES:
            path = source / filename
            try:
                if not path.exists():
                    continue
                if path.is_symlink() or not path.is_file():
                    raise LegacyImportError(f"旧セッションの{filename}が安全な通常ファイルではありません")
                resolved = path.resolve(strict=True)
                if resolved.parent != source or resolved != path:
                    raise LegacyImportError(f"旧セッションの{filename}が外部を指しています")
                result[filename] = path
            except (OSError, RuntimeError) as exc:
                raise LegacyImportError(f"旧セッションの{filename}を検証できません") from exc
        if "manifest.json" not in result:
            raise LegacyImportError("旧セッションにmanifest.jsonがありません")
        return result

    @staticmethod
    def _read_json(path: Path, label: str) -> dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"), parse_constant=_reject_constant)
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
            raise LegacyImportError(f"{label}のJSONが不正です") from exc
        if not isinstance(value, dict):
            raise LegacyImportError(f"{label}の最上位はobjectである必要があります")
        return value

    @classmethod
    def _legacy_run(cls, data: dict[str, Any], source: Path) -> tuple[Run, Environment, str]:
        if data.get("schema_version") not in (1, "1"):
            raise LegacyImportError("旧manifestのschema_versionは1である必要があります")
        session_id = data.get("session_id")
        if not isinstance(session_id, str) or not session_id.strip():
            raise LegacyImportError("旧manifestのsession_idが不正です")
        process = data.get("process")
        if not isinstance(process, dict):
            raise LegacyImportError("旧manifestのprocessが不正です")
        name = process.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 512:
            raise LegacyImportError("旧manifestのprocess.nameが不正です")
        pid = process.get("pid")
        if isinstance(pid, bool) or not isinstance(pid, int) or not 0 < pid <= 4_294_967_295:
            raise LegacyImportError("旧manifestのprocess.pidが不正です")
        state = data.get("state")
        if state not in cls._STATE_MAP:
            raise LegacyImportError("旧manifestのstateが不正です")
        created = _parse_datetime(data.get("created_at"), "created_at")
        updated = _parse_datetime(data.get("updated_at"), "updated_at")
        started = _parse_datetime(process.get("started_at"), "process.started_at", optional=True) or created
        ended = updated if state in {"completed", "failed"} else None
        if ended is not None and ended < started:
            raise LegacyImportError("旧manifestの時刻順序が不正です")
        capture = data.get("capture")
        if not isinstance(capture, dict):
            raise LegacyImportError("旧manifestのcaptureが不正です")
        output_path = capture.get("output_path")
        if output_path is not None and output_path != "capture.csv":
            raise LegacyImportError("旧manifestのcapture.output_pathが不正です")
        analysis = data.get("analysis")
        if analysis is not None and not isinstance(analysis, dict):
            raise LegacyImportError("旧manifestのanalysisが不正です")
        if isinstance(analysis, dict):
            for key, expected in (("output_path", "analysis.json"), ("ai_prompt_path", "ai_analysis_prompt.md")):
                value = analysis.get(key)
                if value is not None and value != expected:
                    raise LegacyImportError(f"旧manifestのanalysis.{key}が不正です")
        collector = capture.get("collector")
        producer = "presentmon"
        if isinstance(collector, dict):
            candidate = collector.get("name") or collector.get("id")
            if isinstance(candidate, str) and candidate.strip() and len(candidate) <= 128:
                producer = candidate.strip()
        run_id = _stable_id("legacy", session_id)
        environment_id = _stable_id("legacy-env", session_id)
        attributes: dict[str, str] = {"origin": "legacy-session"}
        display_name = process.get("display_name")
        if not (isinstance(display_name, str) and display_name.strip()):
            # Old manifests predate display_name; derive it from the recorded
            # install path so re-imported sessions get friendly labels too.
            from .processes import display_name_for_executable

            display_name = display_name_for_executable(process.get("executable_path"))
        if isinstance(display_name, str) and display_name.strip() and len(display_name) <= 256:
            attributes["display_name"] = display_name.strip()
        frame_generation = capture.get("frame_generation")
        if frame_generation in ("on", "off"):
            attributes["frame_generation"] = frame_generation
        trim = capture.get("edge_trim_seconds", 0)
        if isinstance(trim, bool) or not isinstance(trim, (int, float)) or not 0 <= trim <= 600:
            raise LegacyImportError("旧manifestの除外秒数が不正です")
        if trim:
            attributes["edge_trim_seconds"] = str(float(trim))
        environment = Environment(environment_id, name.strip(), attributes=attributes)
        return (
            Run(
                run_id=run_id,
                state=cls._STATE_MAP[state],
                started_at=started,
                ended_at=ended,
                environment_id=environment.environment_id,
                collector_id=_stable_id("collector", producer),
                schema_version="legacy-session-v1",
            ),
            environment,
            producer,
        )

    @classmethod
    def _validate_status(
        cls,
        status: dict[str, Any] | None,
        manifest: dict[str, Any],
    ) -> None:
        if status is None:
            return
        session_id = manifest["session_id"]
        if status.get("session_id") is not None and status.get("session_id") != session_id:
            raise LegacyImportError("旧statusのsession_idがmanifestと一致しません")
        manifest_state = manifest["state"]
        if status.get("state") is not None and status.get("state") != manifest_state:
            raise LegacyImportError("旧statusのstateがmanifestと一致しません")
        process = status.get("process")
        if process is None:
            return
        if not isinstance(process, dict):
            raise LegacyImportError("旧statusのprocessが不正です")
        manifest_process = manifest["process"]
        if process.get("pid") != manifest_process.get("pid"):
            raise LegacyImportError("旧statusのprocess.pidがmanifestと一致しません")
        if process.get("name") is not None and process.get("name") != manifest_process.get("name"):
            raise LegacyImportError("旧statusのprocess.nameがmanifestと一致しません")

    @classmethod
    def _artifact_id(cls, run_id: str, filename: str) -> str:
        return _stable_id(f"{run_id}-artifact", filename)

    def _target_run_directory(self, run_id: str) -> Path:
        return self._target_store.root / "runs" / hashlib.sha256(run_id.encode("utf-8")).hexdigest()

    def _preflight_existing_run(
        self,
        directory: Path,
        run: Run,
        environment: Environment,
        artifacts: list[tuple[Artifact, Path]],
    ) -> None:
        """Reject partial upgrades before register_run can mutate an existing Run.

        ``FilesystemArtifactStore.register_run`` intentionally supports adding
        artifacts to an existing Run.  That is useful generally, but an import
        must be all-or-nothing: a later source or copy failure must not leave a
        newly discovered optional file attached to an older import.  Existing
        imports are therefore accepted only when their complete known-artifact
        set and metadata already match.
        """
        if not directory.exists() and not directory.is_symlink():
            return
        if directory.is_symlink() or not directory.is_dir():
            raise LegacyImportError("既存Runの保存先が安全なディレクトリではありません")
        manifest_path = directory / "run.manifest.json"
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise LegacyImportError("既存Runのmanifestが見つからないため取り込めません")
        try:
            existing = self._target_store.read_manifest(run.run_id)
        except ArtifactStoreError as exc:
            raise LegacyImportError("既存Runのmanifestを検証できません") from exc
        if existing.schema_version != FilesystemArtifactStore._SCHEMA_VERSION:
            raise LegacyImportError("既存Runのschema_versionを安全に更新できません")
        if replace(existing.run, artifact_ids=()) != replace(run, artifact_ids=()):
            raise LegacyImportError("既存Runのメタデータが衝突しています")
        if existing.environment != environment:
            raise LegacyImportError("既存RunのEnvironment snapshotが衝突しています")
        expected = {artifact.artifact_id: artifact for artifact, _path in artifacts}
        actual = {artifact.artifact_id: artifact for artifact in existing.artifacts}
        if set(actual) != set(expected):
            raise LegacyImportError("既存Runのartifact構成が現在の旧セッションと衝突しています")
        for artifact_id, expected_artifact in expected.items():
            actual_artifact = actual[artifact_id]
            fields = ("run_id", "role", "source", "content_type", "producer", "schema_version")
            if any(getattr(actual_artifact, field) != getattr(expected_artifact, field) for field in fields):
                raise LegacyImportError("既存artifactのメタデータが衝突しています")

    @staticmethod
    def _rollback_new_run(path: Path, existed_before: bool) -> None:
        if existed_before or path.is_symlink() or not path.exists():
            return
        try:
            if path.is_dir():
                shutil.rmtree(path)
        except OSError as exc:
            raise LegacyImportError("取り込み失敗後の一時Runをロールバックできません") from exc

    @staticmethod
    def _fingerprint_files(snapshots: dict[str, Path]) -> dict[str, tuple[int, int, str]]:
        fingerprints: dict[str, tuple[int, int, str]] = {}
        for filename, path in snapshots.items():
            try:
                stat = path.stat()
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    while chunk := stream.read(1024 * 1024):
                        digest.update(chunk)
                fingerprints[filename] = (stat.st_size, stat.st_mtime_ns, digest.hexdigest())
            except OSError as exc:
                raise LegacyImportError(f"旧セッションの{filename}を検証できません") from exc
        return fingerprints

    @staticmethod
    def _verify_source_unchanged(
        snapshots: dict[str, Path],
        before: dict[str, tuple[int, int, str]],
    ) -> None:
        # Fingerprints make the read-only contract observable even when a
        # concurrent writer preserves the file name.
        for filename, path in snapshots.items():
            try:
                if not path.is_file() or path.is_symlink():
                    raise LegacyImportError(f"取り込み中に{filename}が変更されました")
                stat = path.stat()
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    while chunk := stream.read(1024 * 1024):
                        digest.update(chunk)
                if (stat.st_size, stat.st_mtime_ns, digest.hexdigest()) != before[filename]:
                    raise LegacyImportError(f"取り込み中に{filename}が変更されました")
            except OSError as exc:
                raise LegacyImportError(f"取り込み後に{filename}を確認できません") from exc


def _stable_id(prefix: str, value: str) -> str:
    safe = LegacySessionImporter._SAFE_PART.sub("-", value).strip("-._:") or "item"
    candidate = f"{prefix}:{safe}"
    if len(candidate) <= 128:
        return candidate
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"


def _parse_datetime(value: object, label: str, *, optional: bool = False) -> datetime | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip():
        raise LegacyImportError(f"旧manifestの{label}が不正です")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise LegacyImportError(f"旧manifestの{label}が不正です") from exc
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def _reject_constant(value: str) -> None:
    raise ValueError(f"JSONの非有限値は使用できません: {value}")


__all__ = ["LegacyImportError", "LegacySessionImporter"]
