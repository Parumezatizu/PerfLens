"""Persistence of deterministic JSON artifacts produced by reanalysis."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from io import BytesIO
from typing import Any, Mapping

from .artifact_store import FilesystemArtifactStore, RunManifest
from .domain import AnalysisReport, Artifact, Environment, NormalizedDataset
from .reanalysis import ReanalysisResult, ReanalysisService


class DerivedArtifactError(RuntimeError):
    """Raised when a derived artifact cannot be built or persisted."""


@dataclass(frozen=True, slots=True)
class DerivedArtifactResult:
    """The manifest and the two immutable artifacts produced for a Run."""

    manifest: RunManifest
    normalized: Artifact
    analysis: Artifact
    reanalysis: ReanalysisResult | None = None


_NORMALIZED_FORMAT = "perflens.normalized-dataset"
_ANALYSIS_FORMAT = "perflens.analysis-report"
_SCHEMA_VERSION = "1"
_PRODUCER = "perflens-derived-artifacts-v1"


def _json_value(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return value


def _dump(payload: Mapping[str, object]) -> bytes:
    try:
        return json.dumps(
            _json_value(payload),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise DerivedArtifactError("Derived Artifactを決定論的JSONへ変換できません") from exc


def _artifact(run_id: str, role: str, fmt: str, payload: bytes) -> Artifact:
    digest = hashlib.sha256(payload).hexdigest()
    run_digest = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:16]
    artifact_id = f"artifact:{role}:{run_digest}:{_SCHEMA_VERSION}:{digest}"
    return Artifact(
        artifact_id=artifact_id,
        run_id=run_id,
        role=role,
        source=fmt,
        uri="artifacts/" + ("0" * 64) + ".bin",
        content_type="application/json",
        producer=_PRODUCER,
        schema_version=_SCHEMA_VERSION,
    )


class DerivedArtifactService:
    """Run reanalysis and persist its normalized dataset and report."""

    def __init__(self, store: FilesystemArtifactStore) -> None:
        if not hasattr(store, "read_manifest") or not hasattr(store, "open") or not hasattr(store, "put"):
            raise TypeError("storeはread_manifest、open、putを提供する必要があります")
        self._store = store

    def persist(
        self, run_id: str, environment: Environment | None = None
    ) -> DerivedArtifactResult:
        created: list[Artifact] = []
        original_ids: set[str] = set()
        try:
            original_manifest = self._store.read_manifest(run_id)
            original_ids = set(original_manifest.run.artifact_ids)
            result = ReanalysisService(self._store).analyze(run_id, environment=environment)
            normalized_payload = _dump({
                "format": _NORMALIZED_FORMAT,
                "schema_version": _SCHEMA_VERSION,
                "dataset_schema_version": result.dataset.schema_version,
                "run_id": result.dataset.run_id,
                "source_artifact_ids": result.dataset.source_artifact_ids,
                "samples": tuple(asdict(item) for item in result.dataset.samples),
                "events": tuple(asdict(item) for item in result.dataset.events),
            })
            analysis_payload = _dump({
                "format": _ANALYSIS_FORMAT,
                "schema_version": _SCHEMA_VERSION,
                "run_id": result.report.run_id,
                "engine_version": result.report.engine_version,
                "definition_version": result.report.definition_version,
                "derived_metrics": tuple(asdict(item) for item in result.report.derived_metrics),
                "events": tuple(asdict(item) for item in result.report.events),
                "limitations": result.report.limitations,
            })
            normalized_candidate = _artifact(run_id, "normalized", _NORMALIZED_FORMAT, normalized_payload)
            normalized = self._store.put(
                normalized_candidate,
                BytesIO(normalized_payload),
            )
            if normalized_candidate.artifact_id not in original_ids:
                created.append(normalized)
            analysis_candidate = _artifact(run_id, "analysis", _ANALYSIS_FORMAT, analysis_payload)
            analysis = self._store.put(
                analysis_candidate,
                BytesIO(analysis_payload),
            )
            if analysis_candidate.artifact_id not in original_ids:
                created.append(analysis)
            manifest = self._store.read_manifest(run_id)
            return DerivedArtifactResult(manifest, normalized, analysis, result)
        except DerivedArtifactError:
            self._rollback(created)
            raise
        except Exception as exc:
            try:
                self._rollback(created)
            except DerivedArtifactError as rollback_error:
                raise rollback_error from exc
            raise DerivedArtifactError(f"Derived Artifactを保存できません: {run_id}") from exc

    def _rollback(self, artifacts: list[Artifact]) -> None:
        for artifact in reversed(artifacts):
            try:
                self._store.remove_derived_artifact(artifact)
            except Exception as exc:
                raise DerivedArtifactError("失敗したDerived Artifact保存をロールバックできません") from exc


__all__ = ["DerivedArtifactError", "DerivedArtifactResult", "DerivedArtifactService"]
