from datetime import datetime, timezone
from dataclasses import replace
import hashlib
from pathlib import Path

import pytest

from perflens.artifact_store import RunManifest
from perflens.catalog import CatalogError, SQLiteCatalog
from perflens.domain import Artifact, Environment, Machine, Run


def manifest() -> RunManifest:
    run = Run("run:catalog", state="collected", started_at=datetime(2026, 9, 8, tzinfo=timezone.utc), environment_id="env:game", machine_id="machine:1", artifact_ids=("capture:1",))
    env = Environment("env:game", "APEX", settings={"preset": "high"})
    machine = Machine("machine:1", "windows", cpu_model="CPU", gpu_model="GPU", memory_bytes=16)
    artifact_uri = f"artifacts/{hashlib.sha256(b'capture:1').hexdigest()}.bin"
    artifact = Artifact("capture:1", run.run_id, "raw_capture", "presentmon", artifact_uri, "text/csv", 3, "a" * 64)
    return RunManifest("2", run, (artifact,), env, machine)


def test_register_round_trip_and_filters() -> None:
    with SQLiteCatalog(":memory:") as catalog:
        item = manifest()
        catalog.register_manifest(item)
        assert catalog.get_run(item.run.run_id) == item.run
        assert catalog.get_environment("env:game") == item.environment
        assert catalog.get_machine("machine:1") == item.machine
        assert catalog.get_artifact("capture:1") == item.artifacts[0]
        assert catalog.list_artifacts(item.run.run_id) == item.artifacts
        assert catalog.find_runs(state="collected", application_name="APEX", limit=1) == (item.run,)


def test_list_manifests_reconstructs_metadata_without_raw() -> None:
    item = manifest()
    with SQLiteCatalog(":memory:") as catalog:
        catalog.register_manifest(item)

        assert catalog.list_manifests() == (item,)
        with pytest.raises(CatalogError):
            catalog.list_manifests(0)

        catalog._connection.execute(
            "DELETE FROM catalog_meta WHERE key=?",
            ("manifest_schema:run:catalog",),
        )
        catalog._connection.commit()
        with pytest.raises(CatalogError, match="再構築"):
            catalog.list_manifests()


def test_rebuild_is_repeatable_and_does_not_touch_raw(tmp_path: Path) -> None:
    database = tmp_path / "catalog.sqlite"
    raw = tmp_path / "raw.csv"
    raw.write_bytes(b"raw remains authoritative")
    item = manifest()
    with SQLiteCatalog(database) as first:
        first.register_manifest(item)
        expected = first.find_runs()
    database.unlink()
    with SQLiteCatalog(database) as second:
        second.rebuild((item,))
        assert second.find_runs() == expected
    assert raw.read_bytes() == b"raw remains authoritative"


def test_reregister_updates_only_catalog_and_rejects_bad_manifests() -> None:
    item = manifest()
    with SQLiteCatalog(":memory:") as catalog:
        catalog.register_manifest(item)
        changed = RunManifest(item.schema_version, replace(item.run, state="analyzed"), item.artifacts, item.environment, item.machine)
        catalog.register_manifest(changed)
        assert catalog.get_run(item.run.run_id).state == "analyzed"
        with pytest.raises(CatalogError):
            catalog.register_manifest(RunManifest("2", item.run, ()))
        with pytest.raises(CatalogError, match="schema version"):
            catalog.register_manifest(RunManifest("99", item.run, item.artifacts))
        with pytest.raises(CatalogError):
            catalog.find_runs(limit=0)


def test_rejects_cross_run_artifact_id_collision_and_snapshot_mutation() -> None:
    item = manifest()
    other_run = Run(
        "run:other",
        state="collected",
        environment_id="env:other",
        machine_id="machine:other",
        artifact_ids=("capture:1",),
    )
    other = RunManifest(
        "2",
        other_run,
        (replace(item.artifacts[0], run_id=other_run.run_id),),
        Environment("env:other", "OtherGame"),
        Machine("machine:other", "windows"),
    )
    changed_snapshot = RunManifest(
        item.schema_version,
        item.run,
        item.artifacts,
        replace(item.environment, application_name="Changed"),
        item.machine,
    )

    with SQLiteCatalog(":memory:") as catalog:
        catalog.register_manifest(item)
        with pytest.raises(CatalogError):
            catalog.register_manifest(other)
        with pytest.raises(CatalogError):
            catalog.register_manifest(changed_snapshot)
        with pytest.raises(CatalogError):
            catalog.register_manifest(
                RunManifest(
                    item.schema_version,
                    item.run,
                        (replace(item.artifacts[0], producer="changed"),),
                    item.environment,
                    item.machine,
                )
            )
        assert catalog.get_artifact("capture:1").run_id == item.run.run_id


def test_catalog_has_no_raw_columns_and_rejects_schema_mismatch(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    with SQLiteCatalog(path) as catalog:
        columns = {row["name"] for row in catalog._connection.execute("PRAGMA table_info(artifacts)")}
        assert "raw_bytes" not in columns and "csv" not in columns
    import sqlite3
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 1")
    connection.commit()
    connection.close()
    with pytest.raises(CatalogError, match="再構築"):
        SQLiteCatalog(path)

    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 99")
    connection.commit()
    connection.close()
    with pytest.raises(CatalogError):
        SQLiteCatalog(path)


def test_failed_catalog_initialization_closes_connection(tmp_path: Path) -> None:
    """初期化失敗を繰り返しても接続が残らない（GUIの再試行でfdが漏れない）。"""

    import os
    import sqlite3

    path = tmp_path / "catalog.sqlite"
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 1")
    connection.commit()
    connection.close()

    fd_dir = "/proc/self/fd"
    if not os.path.isdir(fd_dir):
        pytest.skip("/proc/self/fd is unavailable on this platform")
    before = len(os.listdir(fd_dir))

    for _ in range(10):
        with pytest.raises(CatalogError, match="再構築"):
            SQLiteCatalog(path)

    assert len(os.listdir(fd_dir)) <= before + 1


def test_list_manifests_returns_newest_runs_first() -> None:
    def variant(run_id: str, hour: int) -> RunManifest:
        base = manifest()
        artifact_id = f"capture:{hour}"
        run = replace(
            base.run,
            run_id=run_id,
            started_at=datetime(2026, 9, 8, hour, tzinfo=timezone.utc),
            artifact_ids=(artifact_id,),
        )
        artifact = replace(base.artifacts[0], artifact_id=artifact_id, run_id=run_id)
        return replace(base, run=run, artifacts=(artifact,))

    with SQLiteCatalog(":memory:") as catalog:
        for hour, run_id in ((1, "run:old"), (3, "run:new"), (2, "run:middle")):
            catalog.register_manifest(variant(run_id, hour))

        assert tuple(item.run.run_id for item in catalog.list_manifests(limit=2)) == (
            "run:new",
            "run:middle",
        )
