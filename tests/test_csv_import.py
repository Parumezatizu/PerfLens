from __future__ import annotations

from pathlib import Path

import pytest

from perflens.artifact_store import FilesystemArtifactStore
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
