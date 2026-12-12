from __future__ import annotations

from pathlib import Path

import pytest

import perflens.csv_import as csv_import
from perflens.artifact_store import ArtifactStoreError, FilesystemArtifactStore
from perflens.csv_import import CsvImportError, import_csv_run

FIXTURES = Path(__file__).parent / "fixtures"


def test_import_csv_creates_a_reanalyzable_raw_run(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path / "platform")
    source = FIXTURES / "presentmon_v2.csv"

    manifest = import_csv_run(store, source, application_name="Imported Game")

    assert manifest.run.state == "collected"
    assert manifest.run.collector_id == "csv-import"
    assert manifest.environment is not None
    assert manifest.environment.application_name == "Imported Game"
    assert len(manifest.artifacts) == 1
    artifact = manifest.artifacts[0]
    assert artifact.role == "raw_capture"
    assert artifact.source == "presentmon"
    assert store.open(artifact).read() == source.read_bytes()
    assert tuple(item.run.run_id for item in store.list_manifests()) == (manifest.run.run_id,)


def test_import_csv_rejects_empty_files(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path / "platform")
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")

    with pytest.raises(CsvImportError, match="空のCSV"):
        import_csv_run(store, empty)


def test_import_csv_rejects_symlinks(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path / "platform")
    source = FIXTURES / "presentmon_v2.csv"
    link = tmp_path / "link.csv"
    try:
        link.symlink_to(source)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlink not available: {exc}")

    with pytest.raises(CsvImportError, match="通常のファイル"):
        import_csv_run(store, link)


def test_import_csv_rejects_a_missing_frame_time_header(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path / "platform")
    source = tmp_path / "no-frame-time.csv"
    source.write_text("Application,ProcessID\ngame.exe,1234\n", encoding="utf-8")

    with pytest.raises(CsvImportError, match="フレームタイム列"):
        import_csv_run(store, source)

    assert store.list_manifests() == ()
    assert store.count_run_directories() == 0


def test_import_csv_rolls_back_the_run_when_put_fails(tmp_path: Path) -> None:
    class FailingPutStore(FilesystemArtifactStore):
        def put(self, artifact, source):  # type: ignore[no-untyped-def]
            raise ArtifactStoreError("put failure")

    store = FailingPutStore(tmp_path / "platform")
    source = FIXTURES / "presentmon_v2.csv"

    with pytest.raises(CsvImportError, match="保存できません"):
        import_csv_run(store, source)

    assert store.list_manifests() == ()
    assert store.count_run_directories() == 0


def test_import_csv_rejects_source_size_change_after_validation(tmp_path: Path, monkeypatch) -> None:
    store = FilesystemArtifactStore(tmp_path / "platform")
    source = tmp_path / "changed-after-validation.csv"
    source.write_text("FrameTime\n16\n", encoding="utf-8")
    validate_header = csv_import._validate_csv_header

    def validate_then_grow(path: Path) -> None:
        validate_header(path)
        with path.open("ab") as stream:
            stream.write(b"extra")

    monkeypatch.setattr(csv_import, "_validate_csv_header", validate_then_grow)

    with pytest.raises(CsvImportError, match="宣言されたsize_bytes"):
        import_csv_run(store, source)

    assert store.list_manifests() == ()
    assert store.count_run_directories() == 0
