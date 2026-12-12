from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from perflens.artifact_store import FilesystemArtifactStore
from perflens.legacy_import import LegacyImportError, LegacySessionImporter
from perflens.reanalysis import ReanalysisService


FIXTURE = Path(__file__).parent / "fixtures" / "presentmon_official.csv"


def _write_session(root: Path, *, state: str = "completed", session_id: str = "legacy-session") -> Path:
    root.mkdir()
    manifest = {
        "schema_version": 1,
        "session_id": session_id,
        "state": state,
        "created_at": "2025-01-01T00:00:00",
        "updated_at": "2025-01-01T00:01:00Z",
        "process": {"pid": 1234, "name": "Apex Legends", "started_at": "2025-01-01T00:00:00Z"},
        "capture": {"output_path": "capture.csv", "collector": {"name": "presentmon"}},
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "status.json").write_text(json.dumps({"schema_version": 1, "state": state}), encoding="utf-8")
    (root / "capture.csv").write_bytes(FIXTURE.read_bytes())
    (root / "analysis.json").write_text(json.dumps({"schema_version": 1, "summary": {}}), encoding="utf-8")
    (root / "ai_analysis_prompt.md").write_text("# prompt\n", encoding="utf-8")
    return root


def test_imports_all_known_files_and_reanalyzes_capture(tmp_path: Path) -> None:
    source = _write_session(tmp_path / "legacy")
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in source.iterdir()}
    store = FilesystemArtifactStore(tmp_path / "target")

    manifest = LegacySessionImporter(store).import_session(source)

    assert manifest.run.state == "collected"
    assert manifest.environment is not None
    assert manifest.environment.application_name == "Apex Legends"
    assert {item.role for item in manifest.artifacts} == {"raw_capture", "status", "manifest", "analysis", "prompt"}
    assert all(item.sha256 and item.size_bytes is not None for item in manifest.artifacts)
    result = ReanalysisService(store).analyze(manifest.run.run_id)
    assert result.dataset.samples
    assert all((path.read_bytes(), path.stat().st_mtime_ns) == before[path.name] for path in source.iterdir())


def test_collector_display_name_does_not_change_presentmon_source_boundary(tmp_path: Path) -> None:
    source = _write_session(tmp_path / "legacy")
    data = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    data["capture"]["collector"]["name"] = "PresentMonCliCollector"
    (source / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
    store = FilesystemArtifactStore(tmp_path / "target")

    manifest = LegacySessionImporter(store).import_session(source)

    capture = next(item for item in manifest.artifacts if item.role == "raw_capture")
    assert capture.source == "presentmon"
    assert ReanalysisService(store).analyze(manifest.run.run_id).dataset.samples


def test_import_is_idempotent_and_missing_optional_files_are_allowed(tmp_path: Path) -> None:
    source = _write_session(tmp_path / "legacy")
    (source / "analysis.json").unlink()
    (source / "ai_analysis_prompt.md").unlink()
    store = FilesystemArtifactStore(tmp_path / "target")
    importer = LegacySessionImporter(store)

    first = importer.import_session(source)
    second = importer.import_session(source)

    assert second == first
    assert {item.role for item in second.artifacts} == {"raw_capture", "status", "manifest"}


@pytest.mark.parametrize("field,value", [("schema_version", 2), ("state", "unknown"), ("created_at", "bad")])
def test_rejects_invalid_manifest_fields(tmp_path: Path, field: str, value: object) -> None:
    source = _write_session(tmp_path / "legacy")
    data = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    data[field] = value
    (source / "manifest.json").write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(LegacyImportError):
        LegacySessionImporter(FilesystemArtifactStore(tmp_path / "target")).import_session(source)


def test_rejects_symlink_and_store_overlap(tmp_path: Path) -> None:
    source = _write_session(tmp_path / "legacy")
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    try:
        (source / "status.json").unlink()
        (source / "status.json").symlink_to(outside)
    except OSError:
        pytest.skip("symlink作成権限がありません")
    with pytest.raises(LegacyImportError):
        LegacySessionImporter(FilesystemArtifactStore(tmp_path / "target")).import_session(source)

    with pytest.raises(LegacyImportError):
        LegacySessionImporter(FilesystemArtifactStore(source / "target")).import_session(source)


def test_changed_source_conflicts_on_second_import(tmp_path: Path) -> None:
    source = _write_session(tmp_path / "legacy")
    store = FilesystemArtifactStore(tmp_path / "target")
    importer = LegacySessionImporter(store)
    importer.import_session(source)
    (source / "capture.csv").write_bytes(b"changed")

    with pytest.raises(LegacyImportError):
        importer.import_session(source)


@pytest.mark.parametrize("pid", [0, -1, "1234", True, 4_294_967_296])
def test_rejects_invalid_legacy_pid(tmp_path: Path, pid: object) -> None:
    source = _write_session(tmp_path / "legacy")
    data = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    data["process"]["pid"] = pid
    (source / "manifest.json").write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(LegacyImportError, match="pid"):
        LegacySessionImporter(FilesystemArtifactStore(tmp_path / "target")).import_session(source)


def test_status_process_mismatch_is_rejected(tmp_path: Path) -> None:
    source = _write_session(tmp_path / "legacy")
    (source / "status.json").write_text(
        json.dumps({"schema_version": 1, "state": "completed", "process": {"pid": 99}}),
        encoding="utf-8",
    )

    with pytest.raises(LegacyImportError, match="process.pid"):
        LegacySessionImporter(FilesystemArtifactStore(tmp_path / "target")).import_session(source)


class FailingStore(FilesystemArtifactStore):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.calls = 0

    def put(self, artifact, source):
        self.calls += 1
        if self.calls == 2:
            raise OSError("simulated target failure")
        return super().put(artifact, source)


def test_new_import_rolls_back_target_run_on_partial_failure(tmp_path: Path) -> None:
    source = _write_session(tmp_path / "legacy")
    store = FailingStore(tmp_path / "target")

    with pytest.raises(LegacyImportError):
        LegacySessionImporter(store).import_session(source)

    with pytest.raises(Exception):
        store.read_manifest("legacy:legacy-session")
    assert not tuple((store.root / "runs").glob("*"))


def test_existing_import_rejects_partial_optional_artifact_upgrade(tmp_path: Path) -> None:
    source = _write_session(tmp_path / "legacy")
    (source / "analysis.json").unlink()
    store = FilesystemArtifactStore(tmp_path / "target")
    importer = LegacySessionImporter(store)
    initial = importer.import_session(source)

    (source / "analysis.json").write_text(json.dumps({"schema_version": 1}), encoding="utf-8")

    with pytest.raises(LegacyImportError, match="artifact構成"):
        importer.import_session(source)

    current = store.read_manifest(initial.run.run_id)
    assert current == initial
    assert {item.role for item in current.artifacts} == {"raw_capture", "status", "manifest", "prompt"}


def test_import_carries_display_name_and_frame_generation_into_environment(tmp_path: Path) -> None:
    source = _write_session(tmp_path / "legacy")
    data = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    data["process"]["display_name"] = "Wuthering Waves Game"
    data["process"]["window_title"] = "Wuthering Waves"
    data["capture"]["frame_generation"] = "on"
    (source / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
    store = FilesystemArtifactStore(tmp_path / "target")

    manifest = LegacySessionImporter(store).import_session(source)

    assert manifest.environment is not None
    assert manifest.environment.attributes["display_name"] == "Wuthering Waves Game"
    assert manifest.environment.attributes["frame_generation"] == "on"


def test_import_tolerates_manifests_without_new_fields(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path / "target")

    manifest = LegacySessionImporter(store).import_session(_write_session(tmp_path / "legacy"))

    assert manifest.environment is not None
    assert "display_name" not in manifest.environment.attributes
    assert "frame_generation" not in manifest.environment.attributes


def test_import_derives_display_name_from_executable_path(tmp_path: Path) -> None:
    source = _write_session(tmp_path / "legacy")
    data = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    data["process"]["executable_path"] = (
        "F:\\Games\\Wuthering Waves Game\\Client\\Binaries\\Win64\\Client-Win64-Shipping.exe"
    )
    (source / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
    store = FilesystemArtifactStore(tmp_path / "target")

    manifest = LegacySessionImporter(store).import_session(source)

    assert manifest.environment is not None
    assert manifest.environment.attributes["display_name"] == "Wuthering Waves Game"


def test_legacy_qpc_timing_is_restored_without_trim_setting(tmp_path: Path) -> None:
    source = _write_session(tmp_path / "legacy")
    path = source / "manifest.json"
    data = json.loads(path.read_text())
    data["artifact"] = {"qpc_frequency": 1000}
    path.write_text(json.dumps(data))
    (source / "capture.csv").write_text(
        "ProcessID,CPUStartQPC,MsBetweenPresents\n1234,1000,15\n1234,1250,15\n"
    )
    store = FilesystemArtifactStore(tmp_path / "target")
    manifest = LegacySessionImporter(store).import_session(source)
    result = ReanalysisService(store).analyze(manifest.run.run_id)
    assert [frame.timestamp_ns for frame in result.dataset.samples] == [0, 250_000_000]
