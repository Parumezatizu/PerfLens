"""Application service for rebuilding analysis from immutable raw Runs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import BinaryIO, Protocol

from .analysis_engine import DeterministicAnalysisEngine
from .artifact_store import RunManifest
from .domain import (
    AnalysisReport,
    Artifact,
    DerivedMetric,
    Environment,
    Event,
    NormalizedDataset,
    Run,
    Sample,
)
from .normalizer import PresentMonNormalizer
from .ports import AnalysisEngine, Normalizer


class ReanalysisError(RuntimeError):
    """Raised when a stored Run cannot be analyzed safely."""


class RunArtifactStore(Protocol):
    """Read-only storage boundary required for reanalysis."""

    def read_manifest(self, run_id: str) -> RunManifest:
        ...

    def open(self, artifact: Artifact) -> BinaryIO:
        ...


@dataclass(frozen=True, slots=True)
class ReanalysisResult:
    """The immutable inputs and deterministic output of one reanalysis."""

    manifest: RunManifest
    dataset: NormalizedDataset
    report: AnalysisReport


class ReanalysisService:
    """Connect an existing raw Run to normalization and deterministic analysis."""

    def __init__(
        self,
        store: RunArtifactStore,
        *,
        normalizer: Normalizer | None = None,
        engine: AnalysisEngine | None = None,
    ) -> None:
        if not hasattr(store, "read_manifest") or not hasattr(store, "open"):
            raise TypeError("storeはread_manifestとopenを提供する必要があります")
        self._store = store
        self._normalizer = normalizer or PresentMonNormalizer()
        self._engine = engine or DeterministicAnalysisEngine()

    def analyze(
        self,
        run_id: str,
        *,
        environment: Environment | None = None,
    ) -> ReanalysisResult:
        """Rebuild a report without writing the manifest or raw artifacts."""

        if not isinstance(run_id, str) or not run_id.strip():
            raise ReanalysisError("run_idは空でない文字列である必要があります")
        if environment is not None and not isinstance(environment, Environment):
            raise ReanalysisError("environmentはEnvironmentである必要があります")

        manifest = self._read_manifest(run_id)
        selected_environment = self._select_environment(manifest, environment)

        try:
            dataset = self._normalizer.normalize(
                manifest.run,
                manifest.artifacts,
                self._store,
            )
        except ReanalysisError:
            raise
        except Exception as exc:
            raise ReanalysisError(f"Normalizerによる再解析前処理に失敗しました: {run_id}") from exc
        if not isinstance(dataset, NormalizedDataset):
            raise ReanalysisError("NormalizerがNormalizedDatasetを返しませんでした")
        if dataset.run_id != manifest.run.run_id:
            raise ReanalysisError("Normalizerのdataset.run_idがRunと一致しません")
        try:
            self._validate_dataset_provenance(manifest, dataset)
        except ReanalysisError:
            raise
        except Exception as exc:
            raise ReanalysisError("NormalizedDatasetのprovenanceを検証できません") from exc

        try:
            report = self._engine.analyze(
                manifest.run,
                dataset,
                selected_environment,
            )
        except ReanalysisError:
            raise
        except Exception as exc:
            raise ReanalysisError(f"AnalysisEngineによる再解析に失敗しました: {run_id}") from exc
        if not isinstance(report, AnalysisReport):
            raise ReanalysisError("AnalysisEngineがAnalysisReportを返しませんでした")
        if report.run_id != manifest.run.run_id:
            raise ReanalysisError("AnalysisEngineのreport.run_idがRunと一致しません")
        try:
            self._validate_report_provenance(manifest, report)
        except ReanalysisError:
            raise
        except Exception as exc:
            raise ReanalysisError("AnalysisReportのprovenanceを検証できません") from exc
        return ReanalysisResult(manifest, dataset, report)

    def _read_manifest(self, run_id: str) -> RunManifest:
        try:
            manifest = self._store.read_manifest(run_id)
            if not isinstance(manifest, RunManifest):
                raise ValueError("ArtifactStoreがRunManifestを返しませんでした")
            if not isinstance(manifest.run, Run):
                raise ValueError("manifest.runがRunではありません")
            if manifest.run.run_id != run_id:
                raise ValueError("manifestのRun IDが要求と一致しません")
            if not isinstance(manifest.artifacts, tuple) or not all(
                isinstance(item, Artifact) for item in manifest.artifacts
            ):
                raise ValueError("manifest.artifactsがArtifactのtupleではありません")
            artifact_ids = tuple(item.artifact_id for item in manifest.artifacts)
            if len(artifact_ids) != len(set(artifact_ids)):
                raise ValueError("manifest.artifactsに重複したartifact_idがあります")
            if set(artifact_ids) != set(manifest.run.artifact_ids):
                raise ValueError("manifest.artifactsとRun.artifact_idsが一致しません")
            if any(item.run_id != run_id for item in manifest.artifacts):
                raise ValueError("manifest.artifactのrun_idがRunと一致しません")
            if manifest.environment is not None and (
                not isinstance(manifest.environment, Environment)
                or manifest.environment.environment_id != manifest.run.environment_id
            ):
                raise ValueError("manifest.environmentがRunと一致しません")
            return manifest
        except ReanalysisError:
            raise
        except Exception as exc:
            raise ReanalysisError(f"Run manifestを読み込めません: {run_id}") from exc

    @staticmethod
    def _select_environment(
        manifest: RunManifest,
        requested: Environment | None,
    ) -> Environment:
        snapshot = manifest.environment
        selected = requested or snapshot
        if selected is None:
            raise ReanalysisError("再解析に必要なEnvironment snapshotがありません")
        if manifest.run.environment_id != selected.environment_id:
            raise ReanalysisError("Environment IDとRunのenvironment_idが一致しません")
        if snapshot is not None and snapshot != selected:
            raise ReanalysisError("指定されたEnvironmentがmanifest snapshotと一致しません")
        return selected

    @staticmethod
    def _validate_dataset_provenance(
        manifest: RunManifest,
        dataset: NormalizedDataset,
    ) -> None:
        artifact_ids = {artifact.artifact_id for artifact in manifest.artifacts}
        source_ids = dataset.source_artifact_ids
        if not source_ids:
            raise ReanalysisError("NormalizedDatasetにsource_artifact_idsがありません")
        if len(source_ids) != len(set(source_ids)):
            raise ReanalysisError("NormalizedDatasetのsource_artifact_idsが重複しています")
        if not set(source_ids).issubset(artifact_ids):
            raise ReanalysisError("NormalizedDatasetがmanifest外のArtifactを参照しています")
        if not all(isinstance(item, Sample) for item in dataset.samples):
            raise ReanalysisError("NormalizedDataset.samplesの型が不正です")
        if not all(isinstance(item, Event) for item in dataset.events):
            raise ReanalysisError("NormalizedDataset.eventsの型が不正です")
        for item in (*dataset.samples, *dataset.events):
            if item.run_id != manifest.run.run_id:
                raise ReanalysisError("NormalizedDataset内の参照run_idが一致しません")
            if item.source_artifact_id is not None and item.source_artifact_id not in artifact_ids:
                raise ReanalysisError("NormalizedDataset内にmanifest外のsource Artifact参照があります")

    @staticmethod
    def _validate_report_provenance(
        manifest: RunManifest,
        report: AnalysisReport,
    ) -> None:
        artifact_ids = {artifact.artifact_id for artifact in manifest.artifacts}
        for event in report.events:
            if not isinstance(event, Event) or event.run_id != manifest.run.run_id:
                raise ReanalysisError("AnalysisReport.eventsのrun_idまたは型が不正です")
            if event.source_artifact_id is not None and event.source_artifact_id not in artifact_ids:
                raise ReanalysisError("AnalysisReportがmanifest外のsource Artifactを参照しています")
        event_ids = {event.event_id for event in report.events}
        if len(event_ids) != len(report.events):
            raise ReanalysisError("AnalysisReport.eventsに重複したevent_idがあります")
        for metric in report.derived_metrics:
            if not isinstance(metric, DerivedMetric) or metric.run_id != manifest.run.run_id:
                raise ReanalysisError("AnalysisReport.derived_metricsのrun_idまたは型が不正です")
            if len(metric.evidence_artifact_ids) != len(set(metric.evidence_artifact_ids)):
                raise ReanalysisError("AnalysisReportのevidence Artifact参照が重複しています")
            if len(metric.evidence_event_ids) != len(set(metric.evidence_event_ids)):
                raise ReanalysisError("AnalysisReportのevidence Event参照が重複しています")
            if not set(metric.evidence_artifact_ids).issubset(artifact_ids):
                raise ReanalysisError("AnalysisReportがmanifest外のevidence Artifactを参照しています")
            if not set(metric.evidence_event_ids).issubset(event_ids):
                raise ReanalysisError("AnalysisReportが存在しないevidence Eventを参照しています")


__all__ = ["ReanalysisError", "ReanalysisResult", "ReanalysisService", "RunArtifactStore"]
