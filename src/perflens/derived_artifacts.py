"""Persistence of deterministic JSON artifacts produced by reanalysis."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, replace
from io import BytesIO
from pathlib import Path
from typing import Any, Mapping

from .analysis import AnalysisResult
from .analysis_engine import DeterministicAnalysisEngine
from .artifact_store import FilesystemArtifactStore, RunManifest
from .domain import AnalysisReport, Artifact, Environment, NormalizedDataset
from .models import CaptureData
from .normalizer import PresentMonNormalizer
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


def _dump(payload: Mapping[str, object]) -> bytes:
    # ``asdict`` already converts nested dataclasses and tuples; json handles
    # the remaining dict/list/tuple/str/number values directly. Walking the
    # payload again used to duplicate a multi-megabyte normalized dataset in
    # memory for every Run.
    try:
        return json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise DerivedArtifactError("Derived Artifactを決定論的JSONへ変換できません") from exc


def _artifact(run_id: str, role: str, fmt: str, digest: str) -> Artifact:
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


def _write_normalized_json(path: Path, result: ReanalysisResult) -> str:
    """Stream the normalized dataset to disk and return its SHA-256.

    A long capture used to be materialized as one tuple of sample dicts, one
    JSON string, and one bytes object. Streaming keeps only one sample dict
    alive at a time while preserving the same JSON document shape.
    """

    digest = hashlib.sha256()
    try:
        with path.open("wb") as stream:
            def write(text: str) -> None:
                data = text.encode("utf-8")
                digest.update(data)
                stream.write(data)

            write('{"format":' + json.dumps(_NORMALIZED_FORMAT))
            write(',"schema_version":' + json.dumps(_SCHEMA_VERSION))
            write(',"dataset_schema_version":' + json.dumps(result.dataset.schema_version))
            write(',"run_id":' + json.dumps(result.dataset.run_id))
            write(',"source_artifact_ids":' + json.dumps(result.dataset.source_artifact_ids))
            write(',"samples":[')
            for index, sample in enumerate(result.dataset.samples):
                if index:
                    write(",")
                write(json.dumps(
                    asdict(sample),
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ))
            write('],"events":[')
            for index, event in enumerate(result.dataset.events):
                if index:
                    write(",")
                write(json.dumps(
                    asdict(event),
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ))
            write(']}')
    except (OSError, TypeError, ValueError, UnicodeError) as exc:
        raise DerivedArtifactError("Derived Artifactを決定論的JSONへ変換できません") from exc
    return digest.hexdigest()


class DerivedArtifactService:
    """Run reanalysis and persist its normalized dataset and report."""

    def __init__(self, store: FilesystemArtifactStore) -> None:
        if not hasattr(store, "read_manifest") or not hasattr(store, "open") or not hasattr(store, "put"):
            raise TypeError("storeはread_manifest、open、putを提供する必要があります")
        self._store = store

    def persist_capture(
        self, manifest: RunManifest, capture: CaptureData, analysis: AnalysisResult, digest: str
    ) -> DerivedArtifactResult:
        """Reuse only a completed session whose stored raw bytes match the analyzed CSV."""
        raw = [a for a in manifest.artifacts if a.role == "raw_capture" and a.source == "presentmon"]
        if len(raw) != 1 or not digest or raw[0].sha256 != digest:
            raise DerivedArtifactError("計測後にCSVが変更されたため解析結果を保存できません")
        dataset = PresentMonNormalizer().from_capture(manifest.run, raw[0], capture)
        # Raw frame IDs survive edge trimming. Report events address dataset positions.
        if analysis.stutter_candidates and manifest.environment and manifest.environment.attributes.get("edge_trim_seconds"):
            wanted = {item.frame_index for item in analysis.stutter_candidates}
            positions = {s.frame_index: i for i, s in enumerate(capture.samples) if s.frame_index in wanted}
            analysis = replace(analysis, stutter_candidates=tuple(
                replace(item, frame_index=positions[item.frame_index]) for item in analysis.stutter_candidates
            ))
        report = DeterministicAnalysisEngine().build_report(manifest.run, dataset, analysis)
        return self._persist(manifest.run.run_id, None, ReanalysisResult(manifest, dataset, report))

    def persist(
        self, run_id: str, environment: Environment | None = None
    ) -> DerivedArtifactResult:
        return self._persist(run_id, environment, None)

    def _persist(
        self, run_id: str, environment: Environment | None, prepared: ReanalysisResult | None
    ) -> DerivedArtifactResult:
        created: list[Artifact] = []
        original_ids: set[str] = set()
        try:
            original_manifest = self._store.read_manifest(run_id)
            original_ids = set(original_manifest.run.artifact_ids)
            if prepared is not None and prepared.manifest != original_manifest:
                raise DerivedArtifactError("解析中にRunが変更されました")
            result = prepared or ReanalysisService(self._store).analyze(run_id, environment=environment)
            normalized_digest: str | None = None
            temporary_path: Path | None = None
            fd, temporary_name = tempfile.mkstemp(
                prefix=".normalized-",
                suffix=".json",
                dir=self._store.root,
            )
            os.close(fd)
            temporary_path = Path(temporary_name)
            try:
                normalized_digest = _write_normalized_json(temporary_path, result)
                normalized_candidate = _artifact(
                    run_id, "normalized", _NORMALIZED_FORMAT, normalized_digest
                )
                with temporary_path.open("rb") as stream:
                    normalized = self._store.put(normalized_candidate, stream)
            finally:
                if temporary_path is not None:
                    try:
                        temporary_path.unlink()
                    except OSError:
                        pass
            if normalized_candidate.artifact_id not in original_ids:
                created.append(normalized)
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
            analysis_candidate = _artifact(
                run_id,
                "analysis",
                _ANALYSIS_FORMAT,
                hashlib.sha256(analysis_payload).hexdigest(),
            )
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
