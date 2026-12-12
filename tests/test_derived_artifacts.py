from __future__ import annotations

import hashlib
import json
from io import BytesIO
from pathlib import Path

import pytest

from perflens.artifact_store import ArtifactStoreError, FilesystemArtifactStore
from perflens.derived_artifacts import DerivedArtifactError, DerivedArtifactService
from perflens.domain import Artifact, Environment, Run


FIXTURES = Path(__file__).parent / "fixtures"


def _stored_run(tmp_path: Path, store_type=FilesystemArtifactStore):
    store = store_type(tmp_path / "store")
    run = Run("run:derived", environment_id="env:apex")
    environment = Environment("env:apex", "Apex Legends")
    artifact_id = "artifact:presentmon"
    artifact = Artifact(artifact_id, run.run_id, "raw_capture", "presentmon",
                        f"artifacts/{hashlib.sha256(artifact_id.encode()).hexdigest()}.bin", "text/csv")
    raw = (FIXTURES / "presentmon_official.csv").read_bytes()
    store.register_run(run, environment=environment)
    raw_artifact = store.put(artifact, BytesIO(raw))
    return store, run, environment, raw_artifact, raw


def test_persist_writes_complete_json_and_is_idempotent(tmp_path: Path) -> None:
    store, run, environment, raw_artifact, raw = _stored_run(tmp_path)
    service = DerivedArtifactService(store)
    first = service.persist(run.run_id, environment)
    before_raw = store.open(raw_artifact).read()
    second = service.persist(run.run_id, environment)

    assert first.reanalysis is not None
    assert first.reanalysis.dataset.run_id == run.run_id
    assert first.reanalysis.report.run_id == run.run_id
    assert second.reanalysis is not None
    assert first.normalized == second.normalized
    assert first.analysis == second.analysis
    assert store.open(raw_artifact).read() == before_raw == raw
    assert len(store.list_for_run(run.run_id)) == 3
    normalized = json.loads(store.open(first.normalized).read())
    analysis = json.loads(store.open(first.analysis).read())
    assert {"format", "schema_version", "run_id", "source_artifact_ids", "samples", "events"} <= normalized.keys()
    assert normalized["dataset_schema_version"] == "presentmon-normalized-v1"
    assert {"format", "schema_version", "run_id", "engine_version", "definition_version", "derived_metrics", "events", "limitations"} <= analysis.keys()
    manifest = store.read_manifest(run.run_id)
    ids = {item.artifact_id for item in manifest.artifacts}
    assert set(normalized["source_artifact_ids"]) <= ids
    assert all(set(metric["evidence_artifact_ids"]) <= ids for metric in analysis["derived_metrics"])
    assert normalized["samples"][0]["values"]["frame_time"] == 16.0
    assert normalized["events"][0]["kind"] == "normalization_quality"
    assert analysis["derived_metrics"][0]["confidence"] in {"high", "unknown"}


def test_missing_environment_is_wrapped(tmp_path: Path) -> None:
    store, run, _environment, _raw_artifact, _raw = _stored_run(tmp_path)
    # Remove the snapshot only through a separately registered run setup.
    bare = FilesystemArtifactStore(tmp_path / "bare")
    bare.register_run(Run(run.run_id))
    with pytest.raises(DerivedArtifactError, match="保存できません"):
        DerivedArtifactService(bare).persist(run.run_id)


def test_invalid_store_is_rejected() -> None:
    with pytest.raises(TypeError):
        DerivedArtifactService(object())  # type: ignore[arg-type]


class FailingDerivedStore(FilesystemArtifactStore):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.successes_before_failure: int | None = None

    def put(self, artifact, source):
        if self.successes_before_failure is not None:
            if self.successes_before_failure == 0:
                self.successes_before_failure = None
                raise OSError("simulated derived write failure")
            self.successes_before_failure -= 1
        return super().put(artifact, source)


class ManifestFailingStore(FilesystemArtifactStore):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.fail_manifest_write = False

    def _write(self, manifest) -> None:
        if self.fail_manifest_write:
            self.fail_manifest_write = False
            raise ArtifactStoreError("simulated manifest write failure")
        super()._write(manifest)


def test_partial_derived_write_is_rolled_back_without_touching_raw(tmp_path: Path) -> None:
    store = FailingDerivedStore(tmp_path / "store")
    run = Run("run:derived-failure", environment_id="env:apex")
    environment = Environment("env:apex", "Apex Legends")
    artifact_id = "artifact:presentmon"
    artifact = Artifact(
        artifact_id,
        run.run_id,
        "raw_capture",
        "presentmon",
        f"artifacts/{hashlib.sha256(artifact_id.encode()).hexdigest()}.bin",
        "text/csv",
    )
    raw = (FIXTURES / "presentmon_official.csv").read_bytes()
    store.register_run(run, environment=environment)
    raw_artifact = store.put(artifact, BytesIO(raw))
    store.successes_before_failure = 1

    with pytest.raises(DerivedArtifactError):
        DerivedArtifactService(store).persist(run.run_id)

    manifest = store.read_manifest(run.run_id)
    assert tuple(item.role for item in manifest.artifacts) == ("raw_capture",)
    assert store.open(raw_artifact).read() == raw


def test_manifest_write_failure_does_not_leave_an_unregistered_derived_file(tmp_path: Path) -> None:
    store, run, _environment, raw_artifact, raw = _stored_run(tmp_path, ManifestFailingStore)
    store.fail_manifest_write = True

    with pytest.raises(DerivedArtifactError):
        DerivedArtifactService(store).persist(run.run_id)

    assert tuple(item.role for item in store.read_manifest(run.run_id).artifacts) == ("raw_capture",)
    assert store.open(raw_artifact).read() == raw
    run_directory = next((store.root / "runs").glob("*"))
    assert tuple((run_directory / "artifacts").glob("*.bin")) == (
        run_directory / "artifacts" / f"{hashlib.sha256(raw_artifact.artifact_id.encode()).hexdigest()}.bin",
    )


def test_session_reuse_rejects_changed_raw_before_writing(tmp_path: Path) -> None:
    from perflens.analysis import AnalysisPipeline
    from perflens.csv_reader import CsvReader

    store, run, _, _, raw = _stored_run(tmp_path)
    manifest = store.read_manifest(run.run_id)
    capture = CsvReader().read_stream(BytesIO(raw))
    analysis = AnalysisPipeline().run(capture)
    with pytest.raises(DerivedArtifactError, match="CSVが変更"):
        DerivedArtifactService(store).persist_capture(manifest, capture, analysis, "0" * 64)
    assert store.read_manifest(run.run_id) == manifest
