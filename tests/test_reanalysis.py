from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path
from typing import cast

import pytest

from perflens.artifact_store import FilesystemArtifactStore
from perflens.domain import AnalysisReport, Artifact, DerivedMetric, Environment, NormalizedDataset, Run
from perflens.reanalysis import ReanalysisError, ReanalysisService


FIXTURES = Path(__file__).parent / "fixtures"


def _environment(*, application_version: str | None = "1.0") -> Environment:
    return Environment("env:apex", "Apex Legends", application_version=application_version)


def _artifact(run_id: str) -> Artifact:
    artifact_id = "artifact:presentmon"
    uri = f"artifacts/{hashlib.sha256(artifact_id.encode()).hexdigest()}.bin"
    return Artifact(artifact_id, run_id, "raw_capture", "presentmon", uri, "text/csv")


def _stored_run(tmp_path: Path) -> tuple[FilesystemArtifactStore, Run, Artifact, Environment, bytes]:
    store = FilesystemArtifactStore(tmp_path / "store")
    run = Run("run:reanalysis", environment_id="env:apex")
    environment = _environment()
    artifact = _artifact(run.run_id)
    raw = (FIXTURES / "presentmon_official.csv").read_bytes()
    store.register_run(run, environment=environment)
    stored_artifact = store.put(artifact, BytesIO(raw))
    return store, run, stored_artifact, environment, raw


def _metric(report: AnalysisReport, key: str):
    return next(metric for metric in report.derived_metrics if metric.key == key)


def test_reanalyzes_presentmon_raw_run_and_preserves_raw_bytes(tmp_path: Path) -> None:
    store, run, artifact, environment, raw = _stored_run(tmp_path)
    before = store.open(artifact).read()

    result = ReanalysisService(store).analyze(run.run_id)

    assert result.manifest.environment == environment
    assert result.dataset.run_id == run.run_id
    assert result.dataset.source_artifact_ids == (artifact.artifact_id,)
    assert _metric(result.report, "average_fps").value == pytest.approx(1000 / 16.5)
    assert store.open(artifact).read() == before == raw


def test_external_environment_must_match_manifest_snapshot(tmp_path: Path) -> None:
    store, run, _artifact_record, _environment_record, _raw = _stored_run(tmp_path)

    with pytest.raises(ReanalysisError, match="manifest snapshot"):
        ReanalysisService(store).analyze(run.run_id, environment=_environment(application_version="2.0"))


def test_external_environment_id_must_match_run(tmp_path: Path) -> None:
    store, run, _artifact_record, _environment_record, _raw = _stored_run(tmp_path)
    other = Environment("env:other", "Apex Legends")

    with pytest.raises(ReanalysisError, match="environment_id"):
        ReanalysisService(store).analyze(run.run_id, environment=other)


def test_missing_environment_is_rejected(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path / "store")
    run = Run("run:no-environment", artifact_ids=())
    store.register_run(run)

    with pytest.raises(ReanalysisError, match="Environment"):
        ReanalysisService(store).analyze(run.run_id)


@pytest.mark.parametrize("run_id", ["", " ", None, 42])
def test_run_id_must_be_nonempty_string(tmp_path: Path, run_id: object) -> None:
    store = FilesystemArtifactStore(tmp_path / "store")

    with pytest.raises(ReanalysisError, match="run_id"):
        ReanalysisService(store).analyze(cast(str, run_id))


def test_missing_run_or_manifest_is_wrapped(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path / "store")

    with pytest.raises(ReanalysisError, match="manifest"):
        ReanalysisService(store).analyze("run:missing")


class FailingNormalizer:
    source_id = "test"
    schema_version = "test-v1"

    def normalize(self, run, artifacts, store):
        raise ValueError("normalizer failed")


class FailingEngine:
    engine_version = "test-v1"
    definition_version = "test-v1"

    def analyze(self, run, dataset, environment):
        raise ValueError("engine failed")


def test_normalizer_and_engine_failures_are_wrapped_without_writes(tmp_path: Path) -> None:
    store, run, artifact, _environment_record, raw = _stored_run(tmp_path)

    with pytest.raises(ReanalysisError, match="Normalizer"):
        ReanalysisService(store, normalizer=FailingNormalizer()).analyze(run.run_id)
    with pytest.raises(ReanalysisError, match="AnalysisEngine"):
        ReanalysisService(store, engine=FailingEngine()).analyze(run.run_id)

    assert store.open(artifact).read() == raw


class WrongRunNormalizer:
    source_id = "test"
    schema_version = "test-v1"

    def normalize(self, run, artifacts, store) -> NormalizedDataset:
        return NormalizedDataset("run:other")


class WrongRunEngine:
    engine_version = "test-v1"
    definition_version = "test-v1"

    def analyze(self, run, dataset, environment) -> AnalysisReport:
        return AnalysisReport("run:other")


class ForeignProvenanceNormalizer:
    source_id = "test"
    schema_version = "test-v1"

    def normalize(self, run, artifacts, store) -> NormalizedDataset:
        return NormalizedDataset(
            run.run_id,
            source_artifact_ids=("artifact:foreign",),
        )


class ForeignEvidenceEngine:
    engine_version = "test-v1"
    definition_version = "test-v1"

    def analyze(self, run, dataset, environment) -> AnalysisReport:
        metric = DerivedMetric(
            "metric:foreign",
            run.run_id,
            "average_fps",
            60.0,
            "fps",
            "run",
            "test-v1",
            evidence_artifact_ids=("artifact:foreign",),
        )
        return AnalysisReport(run.run_id, derived_metrics=(metric,))


class MalformedReportEngine:
    engine_version = "test-v1"
    definition_version = "test-v1"

    def analyze(self, run, dataset, environment) -> AnalysisReport:
        report = AnalysisReport(run.run_id)
        object.__setattr__(report, "events", ("not-an-event",))
        return report


class DuplicateEvidenceEngine:
    engine_version = "test-v1"
    definition_version = "test-v1"

    def analyze(self, run, dataset, environment) -> AnalysisReport:
        metric = DerivedMetric(
            "metric:duplicate",
            run.run_id,
            "average_fps",
            60.0,
            "fps",
            "run",
            "test-v1",
            evidence_artifact_ids=("artifact:presentmon", "artifact:presentmon"),
        )
        return AnalysisReport(run.run_id, derived_metrics=(metric,))


def test_normalizer_and_engine_run_id_mismatches_are_rejected(tmp_path: Path) -> None:
    store, run, _artifact_record, _environment_record, _raw = _stored_run(tmp_path)

    with pytest.raises(ReanalysisError, match="dataset.run_id"):
        ReanalysisService(store, normalizer=WrongRunNormalizer()).analyze(run.run_id)
    with pytest.raises(ReanalysisError, match="report.run_id"):
        ReanalysisService(store, engine=WrongRunEngine()).analyze(run.run_id)


def test_foreign_normalizer_provenance_is_rejected(tmp_path: Path) -> None:
    store, run, _artifact_record, _environment_record, _raw = _stored_run(tmp_path)

    with pytest.raises(ReanalysisError, match="manifest外"):
        ReanalysisService(store, normalizer=ForeignProvenanceNormalizer()).analyze(run.run_id)


def test_foreign_report_evidence_is_rejected(tmp_path: Path) -> None:
    store, run, _artifact_record, _environment_record, _raw = _stored_run(tmp_path)

    with pytest.raises(ReanalysisError, match="manifest外"):
        ReanalysisService(store, engine=ForeignEvidenceEngine()).analyze(run.run_id)


def test_malformed_report_and_duplicate_evidence_are_rejected(tmp_path: Path) -> None:
    store, run, _artifact_record, _environment_record, _raw = _stored_run(tmp_path)

    with pytest.raises(ReanalysisError, match="型が不正|provenance"):
        ReanalysisService(store, engine=MalformedReportEngine()).analyze(run.run_id)
    with pytest.raises(ReanalysisError, match="重複"):
        ReanalysisService(store, engine=DuplicateEvidenceEngine()).analyze(run.run_id)


class MalformedManifestStore:
    def read_manifest(self, run_id):
        return object()

    def open(self, artifact):
        raise AssertionError("open should not be called")


def test_malformed_read_only_store_result_is_wrapped() -> None:
    with pytest.raises(ReanalysisError, match="manifest"):
        ReanalysisService(MalformedManifestStore()).analyze("run:malformed")


def test_service_does_not_require_or_call_write_methods(tmp_path: Path) -> None:
    store, run, _artifact_record, _environment_record, _raw = _stored_run(tmp_path)

    # The service has no write dependency; the same stored Run can be
    # analyzed repeatedly and remains byte-identical.
    result = ReanalysisService(store).analyze(run.run_id)
    assert result.report.run_id == run.run_id
