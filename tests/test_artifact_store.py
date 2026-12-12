from datetime import datetime, timezone
from io import BytesIO
import json
import os
from pathlib import Path

import pytest

from perflens.artifact_store import ArtifactStoreError, FilesystemArtifactStore
from perflens.domain import Artifact, Environment, Machine, Run


def make_run() -> Run:
    return Run("run:2026-09-08", started_at=datetime(2026, 9, 8, 1, 2, tzinfo=timezone.utc))


def make_artifact(run_id: str, artifact_id: str = "capture:1", **kwargs: object) -> Artifact:
    values = {"uri": "placeholder", "content_type": "text/csv", **kwargs}
    return Artifact(artifact_id, run_id, "raw_capture", "test", **values)


def test_manifest_round_trip_and_safe_ids(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    run = make_run()
    store.register_run(run)
    loaded = store.read_manifest(run.run_id)
    assert loaded.run == run
    assert loaded.run.started_at == run.started_at
    assert loaded.schema_version == "2"
    assert (tmp_path / "runs").is_dir()


def test_list_manifests_is_deterministic_and_ignores_orphans(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    store.register_run(Run("run:b"))
    store.register_run(Run("run:a"))
    (tmp_path / "runs" / ("0" * 64)).mkdir()

    assert tuple(manifest.run.run_id for manifest in store.list_manifests()) == ("run:a", "run:b")
    assert len(store.list_manifests(limit=1)) == 1


def test_list_manifests_keeps_newest_runs_when_truncated(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    for hour, run_id in ((1, "run:old"), (3, "run:new"), (2, "run:middle")):
        store.register_run(
            Run(
                run_id,
                started_at=datetime(2026, 9, 8, hour, 0, tzinfo=timezone.utc),
            )
        )

    assert tuple(manifest.run.run_id for manifest in store.list_manifests(limit=2)) == (
        "run:new",
        "run:middle",
    )


def test_manifest_index_reuses_unchanged_files_and_reloads_top_page(tmp_path: Path, monkeypatch) -> None:
    store = FilesystemArtifactStore(tmp_path)
    for hour in range(1, 6):
        store.register_run(Run(
            f"run:{hour}",
            started_at=datetime(2026, 9, 8, hour, 0, tzinfo=timezone.utc),
        ))

    original_read_path = FilesystemArtifactStore._read_path
    reads: list[Path] = []

    def counted_read_path(self, path, expected_run_id=None):
        reads.append(path)
        return original_read_path(self, path, expected_run_id)

    monkeypatch.setattr(FilesystemArtifactStore, "_read_path", counted_read_path)

    first = store.list_manifests(limit=2)
    assert tuple(item.run.run_id for item in first) == ("run:5", "run:4")
    assert len(reads) == 5  # Each manifest is parsed once on the initial scan.

    reads.clear()
    second = FilesystemArtifactStore(tmp_path).list_manifests(limit=2)
    assert tuple(item.run.run_id for item in second) == ("run:5", "run:4")
    assert len(reads) == 2  # Cached index plus full reads for the visible page.

    changed_path = store._manifest_path("run:1")
    payload = json.loads(changed_path.read_text(encoding="utf-8"))
    payload["run"]["started_at"] = datetime(
        2026, 9, 8, 6, 0, tzinfo=timezone.utc
    ).isoformat()
    changed_path.write_text(json.dumps(payload), encoding="utf-8")
    changed_stat = changed_path.stat()
    os.utime(changed_path, ns=(changed_stat.st_atime_ns, changed_stat.st_mtime_ns + 1_000_000_000))

    reads.clear()
    refreshed = FilesystemArtifactStore(tmp_path).list_manifests(limit=2)
    assert tuple(item.run.run_id for item in refreshed) == ("run:1", "run:5")
    assert len(reads) == 2  # The edited entry and the other visible manifest.


def test_lenient_manifest_listing_keeps_skipped_count_with_cached_valid_entries(
    tmp_path: Path,
) -> None:
    store = FilesystemArtifactStore(tmp_path)
    store.register_run(Run("run:good"))
    store.register_run(Run("run:broken"))
    broken_path = store._manifest_path("run:broken")
    broken_path.write_text("not-json", encoding="utf-8")

    assert tuple(item.run.run_id for item in store.list_manifests_lenient()[0]) == ("run:good",)
    assert store.list_manifests_lenient()[1] == 1


@pytest.mark.parametrize("limit", [True, 0, 10001, "1"])
def test_list_manifests_rejects_invalid_limit(tmp_path: Path, limit: object) -> None:
    store = FilesystemArtifactStore(tmp_path)
    with pytest.raises(ArtifactStoreError):
        store.list_manifests(limit)  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", ["mismatch", "broken"])
def test_list_manifests_rejects_invalid_canonical_manifest(tmp_path: Path, kind: str) -> None:
    store = FilesystemArtifactStore(tmp_path)
    store.register_run(Run("run:listed"))
    directory = next((tmp_path / "runs").iterdir())
    manifest_path = directory / "run.manifest.json"
    if kind == "mismatch":
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        payload["run"]["run_id"] = "run:other"
        manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    else:
        manifest_path.write_text("not-json", encoding="utf-8")
    with pytest.raises(ArtifactStoreError):
        store.list_manifests()


def test_list_manifests_rejects_symlink(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    store.register_run(Run("run:listed"))
    directory = next((tmp_path / "runs").iterdir())
    target = tmp_path / "manifest-target"
    target.mkdir()
    try:
        (directory / "run.manifest.json").unlink()
        (directory / "run.manifest.json").symlink_to(target / "run.manifest.json")
    except OSError:
        pytest.skip("symlink作成権限がありません")
    with pytest.raises(ArtifactStoreError):
        store.list_manifests()


def test_manifest_round_trip_preserves_environment_and_machine(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    run = Run("run:snapshot", environment_id="env:game", machine_id="machine:1")
    environment = Environment("env:game", "APEX", settings={"preset": "high"})
    machine = Machine("machine:1", "windows", gpu_model="GPU")
    store.register_run(run, environment=environment, machine=machine)

    loaded = store.read_manifest(run.run_id)

    assert loaded.environment == environment
    assert loaded.machine == machine


def test_stale_manifest_lock_is_reclaimed(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    run = make_run()
    directory = store._run_dir(run.run_id)
    directory.mkdir(parents=True)
    lock_path = directory / ".manifest.lock"
    lock_path.write_text("999999999:0", encoding="ascii")
    os.utime(lock_path, (0, 0))

    store.register_run(run)

    assert store.read_manifest(run.run_id).run == run
    assert not lock_path.exists()


def test_register_rejects_conflicting_existing_snapshots(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    run = Run("run:snapshot-conflict", environment_id="env:game", machine_id="machine:1")
    environment = Environment("env:game", "APEX")
    machine = Machine("machine:1", "windows")
    store.register_run(run, environment=environment, machine=machine)

    with pytest.raises(ArtifactStoreError):
        store.register_run(
            run,
            environment=Environment("env:game", "Changed"),
        )
    with pytest.raises(ArtifactStoreError):
        store.register_run(
            run,
            machine=Machine("machine:1", "linux"),
        )


def test_reads_schema_v1_manifest_without_snapshots(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    run = Run("run:v1")
    store.register_run(run)
    manifest_path = next((tmp_path / "runs").glob("*/run.manifest.json"))
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["schema_version"] = "1"
    payload.pop("environment", None)
    payload.pop("machine", None)
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")

    loaded = store.read_manifest(run.run_id)

    assert loaded.schema_version == "1"
    assert loaded.environment is None
    assert loaded.machine is None


def test_register_rejects_unmaterialized_artifact_references(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)

    with pytest.raises(ArtifactStoreError):
        store.register_run(Run("run:incomplete", artifact_ids=("capture:missing",)))


def test_put_open_list_digest_size_and_canonical_uri(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    run = make_run()
    store.register_run(run)
    saved = store.put(make_artifact(run.run_id), BytesIO(b"abc"))
    assert saved.uri.startswith("artifacts/") and ".." not in saved.uri
    assert saved.size_bytes == 3
    assert saved.sha256 == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert store.list_for_run(run.run_id) == (saved,)
    assert store.read_manifest(run.run_id).run.artifact_ids == (saved.artifact_id,)
    with store.open(saved) as stream:
        assert stream.read() == b"abc"


def test_duplicate_same_content_is_idempotent_and_conflicts_rejected(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    run = make_run()
    store.register_run(run)
    first = store.put(make_artifact(run.run_id), BytesIO(b"abc"))
    assert store.put(make_artifact(run.run_id), BytesIO(b"abc")) == first
    with pytest.raises(ArtifactStoreError):
        store.put(make_artifact(run.run_id), BytesIO(b"different"))
    with pytest.raises(ArtifactStoreError):
        store.put(make_artifact(run.run_id, content_type="application/octet-stream"), BytesIO(b"abc"))


def test_open_and_reput_reject_modified_raw_artifact(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    run = make_run()
    store.register_run(run)
    saved = store.put(make_artifact(run.run_id), BytesIO(b"abc"))
    artifact_path = next((tmp_path / "runs").glob("*/artifacts/*.bin"))
    artifact_path.write_bytes(b"tampered")

    with pytest.raises(ArtifactStoreError):
        store.open(saved)
    with pytest.raises(ArtifactStoreError):
        store.put(make_artifact(run.run_id), BytesIO(b"abc"))


def test_declared_digest_and_size_mismatch(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    run = make_run()
    store.register_run(run)
    with pytest.raises(ArtifactStoreError):
        store.put(make_artifact(run.run_id, sha256="0" * 64), BytesIO(b"abc"))
    with pytest.raises(ArtifactStoreError):
        store.put(make_artifact(run.run_id, artifact_id="capture:2", size_bytes=4), BytesIO(b"abc"))


def test_open_rejects_unsafe_or_unregistered_references(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    run = make_run()
    other = Run("other")
    store.register_run(run)
    store.register_run(other)
    saved = store.put(make_artifact(run.run_id), BytesIO(b"abc"))
    for bad in (
        Artifact(saved.artifact_id, saved.run_id, saved.role, saved.source, "../x", saved.content_type,
                 saved.size_bytes, saved.sha256),
        Artifact(saved.artifact_id, other.run_id, saved.role, saved.source, saved.uri, saved.content_type,
                 saved.size_bytes, saved.sha256),
        make_artifact(run.run_id, "not-registered"),
    ):
        with pytest.raises(ArtifactStoreError):
            store.open(bad)


def test_register_does_not_replace_a_corrupt_existing_manifest(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    run = make_run()
    store.register_run(run)
    manifest_path = next((tmp_path / "runs").glob("*/run.manifest.json"))
    manifest_path.write_text("not-json", encoding="utf-8")

    with pytest.raises(ArtifactStoreError):
        store.register_run(run)

    assert manifest_path.read_text(encoding="utf-8") == "not-json"


def test_unregister_run_only_removes_zero_artifact_runs(tmp_path: Path) -> None:
    store = FilesystemArtifactStore(tmp_path)
    empty = Run("run:empty")
    store.register_run(empty)

    assert store.unregister_run(empty.run_id) is True
    assert store.list_manifests() == ()

    with_artifact = Run("run:materialized")
    store.register_run(with_artifact)
    saved = store.put(make_artifact(with_artifact.run_id), BytesIO(b"abc"))
    with pytest.raises(ArtifactStoreError):
        store.unregister_run(with_artifact.run_id)
    assert store.read_manifest(with_artifact.run_id).artifacts == (saved,)


def _register_from_process(
    store_root: str,
    run: Run,
    index: int,
    start: object,
    results: object,
) -> None:
    store = FilesystemArtifactStore(store_root)
    artifact = Artifact(
        f"capture:process:{index}",
        run.run_id,
        "raw_capture",
        "test",
        "placeholder",
        "text/csv",
    )
    try:
        start.wait(timeout=10)  # type: ignore[attr-defined]
        store.register_run(run)
        store.put(artifact, BytesIO(f"payload-{index}".encode()))
    except BaseException as exc:  # noqa: BLE001 - reported to the parent
        results.put(repr(exc))  # type: ignore[attr-defined]
    else:
        results.put(None)  # type: ignore[attr-defined]


@pytest.mark.skipif(os.name != "posix", reason="fork-based multiprocessing test")
def test_concurrent_register_from_processes_keeps_every_artifact(tmp_path: Path) -> None:
    import multiprocessing
    import queue

    context = multiprocessing.get_context("fork")
    store_root = str(tmp_path / "store")
    run = Run("run:process-concurrent", started_at=datetime(2026, 9, 8, tzinfo=timezone.utc))
    start = context.Event()
    results = context.Queue()
    processes = [
        context.Process(
            target=_register_from_process,
            args=(store_root, run, index, start, results),
        )
        for index in range(16)
    ]
    for process in processes:
        process.start()
    start.set()
    for process in processes:
        process.join(timeout=30)

    failures = []
    for _ in processes:
        try:
            result = results.get(timeout=10)
        except queue.Empty:
            result = "result timeout"
        if result is not None:
            failures.append(result)
    assert not [process.exitcode for process in processes if process.exitcode != 0]
    assert not failures

    manifest = FilesystemArtifactStore(store_root).read_manifest(run.run_id)
    assert len(manifest.artifacts) == 16
    assert {artifact.artifact_id for artifact in manifest.artifacts} == {
        f"capture:process:{index}" for index in range(16)
    }


def test_concurrent_put_keeps_every_artifact_in_the_manifest(tmp_path: Path) -> None:
    import threading

    store = FilesystemArtifactStore(tmp_path / "store")
    run = Run("run:concurrent", started_at=datetime(2026, 9, 8, tzinfo=timezone.utc))
    store.register_run(run)
    barrier = threading.Barrier(8)
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        artifact = Artifact(
            f"capture:{index}",
            run.run_id,
            "raw_capture",
            "test",
            "placeholder",
            "text/csv",
        )
        try:
            barrier.wait()
            store.put(artifact, BytesIO(f"payload-{index}".encode()))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors
    manifest = store.read_manifest(run.run_id)
    assert len(manifest.artifacts) == 8
    assert {artifact.artifact_id for artifact in manifest.artifacts} == {
        f"capture:{index}" for index in range(8)
    }
