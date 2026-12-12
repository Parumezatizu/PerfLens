"""Local, source-neutral storage for immutable Run artifacts."""

from __future__ import annotations

import hashlib
import heapq
import json
import os
import re
import stat
import tempfile
import threading
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Iterator

from .domain import Artifact, Environment, Machine, Run


class ArtifactStoreError(RuntimeError):
    """Raised when a manifest, reference, or artifact operation is invalid."""


_MANIFEST_LOCKS: dict[tuple[str, str], threading.RLock] = {}
_MANIFEST_LOCKS_GUARD = threading.Lock()

_PROCESS_LOCK_TIMEOUT_SECONDS = 30.0
_PROCESS_LOCK_STALE_SECONDS = 600.0
_PROCESS_LOCK_RETRY_SECONDS = 0.01

# History refreshes construct a new FilesystemArtifactStore each time. Keep a
# small process-wide cache so unchanged manifests can be reused across those
# instances without making the on-disk catalog authoritative.
_MANIFEST_CACHE_MAX_ENTRIES = 50_000
_MANIFEST_CACHE_GUARD = threading.Lock()
_MANIFEST_CACHE: OrderedDict[
    str, tuple[tuple[int, int, int, int, int], str, float | None]
] = OrderedDict()


def _manifest_lock(root: Path, run_id: str) -> threading.RLock:
    """Serialize read-modify-write operations for one Run manifest."""

    key = (str(root), run_id)
    with _MANIFEST_LOCKS_GUARD:
        lock = _MANIFEST_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _MANIFEST_LOCKS[key] = lock
        return lock


def _lock_owner_is_alive(pid: int) -> bool:
    """Best-effort liveness check for stale lock reclamation.

    Windows has no safe ``os.kill(pid, 0)`` equivalent (Python maps most
    signals to TerminateProcess), so callers there fall back to the file age.
    """

    if os.name != "posix":
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


class _ManifestFileLock:
    """Cross-process lock file next to one Run manifest.

    ``os.open(..., O_CREAT | O_EXCL)`` gives an atomic create across
    processes without extra dependencies. A lock file is reclaimed when its
    owner is gone (POSIX) or when it is older than the stale threshold, so a
    crashed writer cannot block later imports forever.
    """

    def __init__(
        self,
        path: Path,
        *,
        timeout: float = _PROCESS_LOCK_TIMEOUT_SECONDS,
        stale_after: float = _PROCESS_LOCK_STALE_SECONDS,
    ) -> None:
        self.path = path
        self._timeout = timeout
        self._stale_after = stale_after
        self._fd: int | None = None
        self._token: str | None = None

    def __enter__(self) -> "_ManifestFileLock":
        self._acquire()
        return self

    def __exit__(self, *_: object) -> None:
        self._release()

    def _acquire(self) -> None:
        deadline = time.monotonic() + self._timeout
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                if self._reclaim_stale():
                    continue
                if time.monotonic() >= deadline:
                    raise ArtifactStoreError(
                        f"manifestロックを取得できません（タイムアウト）: {self.path}"
                    )
                time.sleep(_PROCESS_LOCK_RETRY_SECONDS)
                continue
            except OSError as exc:
                raise ArtifactStoreError("manifestロックを準備できません") from exc
            token = f"{os.getpid()}:{time.time_ns()}"
            try:
                os.write(fd, token.encode("ascii"))
                os.fsync(fd)
            except OSError as exc:
                try:
                    os.close(fd)
                finally:
                    self._unlink_own()
                raise ArtifactStoreError("manifestロックを書き込めません") from exc
            self._fd = fd
            self._token = token
            return

    def _read_pid(self) -> int | None:
        try:
            value = self.path.read_text(encoding="ascii", errors="replace")
            return int(value.split(":", 1)[0])
        except (OSError, ValueError):
            return None

    def _reclaim_stale(self) -> bool:
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return True
        except OSError:
            return False
        age = time.time() - stat.st_mtime
        if age <= self._stale_after:
            pid = self._read_pid()
            if pid is None or _lock_owner_is_alive(pid):
                return False
        try:
            self.path.unlink()
        except FileNotFoundError:
            return True
        except OSError:
            return False
        return True

    def _unlink_own(self) -> None:
        if self._token is None:
            return
        try:
            content = self.path.read_text(encoding="ascii", errors="replace").strip()
        except OSError:
            return
        if content != self._token:
            return
        try:
            self.path.unlink()
        except OSError:
            pass

    def _release(self) -> None:
        fd, token = self._fd, self._token
        self._fd = None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        self._token = token
        self._unlink_own()
        self._token = None


@dataclass(frozen=True, slots=True)
class RunManifest:
    schema_version: str
    run: Run
    artifacts: tuple[Artifact, ...] = ()
    environment: Environment | None = None
    machine: Machine | None = None


_CANONICAL_URI = re.compile(r"^artifacts/[0-9a-f]{64}\.bin$")


def _json_value(value: object) -> object:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    return value


def _run_to_json(run: Run) -> dict[str, object]:
    return _json_value(asdict(run))  # type: ignore[return-value]


def _artifact_to_json(artifact: Artifact) -> dict[str, object]:
    return _json_value(asdict(artifact))  # type: ignore[return-value]


def _parse_run(data: object) -> Run:
    if not isinstance(data, dict):
        raise ArtifactStoreError("manifest.runがオブジェクトではありません")
    values = dict(data)
    for key in ("started_at", "ended_at"):
        if values.get(key) is not None:
            try:
                values[key] = datetime.fromisoformat(values[key])
            except (TypeError, ValueError) as exc:
                raise ArtifactStoreError(f"manifestの{key}が不正です") from exc
    try:
        values["artifact_ids"] = tuple(values.get("artifact_ids", ()))
        return Run(**values)
    except (TypeError, ValueError) as exc:
        raise ArtifactStoreError("manifest.runの検証に失敗しました") from exc


def _parse_artifact(data: object) -> Artifact:
    if not isinstance(data, dict):
        raise ArtifactStoreError("manifest.artifactがオブジェクトではありません")
    try:
        return Artifact(**data)
    except (TypeError, ValueError) as exc:
        raise ArtifactStoreError("manifest.artifactの検証に失敗しました") from exc


def _parse_environment(data: object) -> Environment | None:
    if data is None:
        return None
    if not isinstance(data, dict):
        raise ArtifactStoreError("manifest.environmentが不正です")
    try:
        return Environment(**data)
    except (TypeError, ValueError) as exc:
        raise ArtifactStoreError("manifest.environmentの検証に失敗しました") from exc


def _parse_machine(data: object) -> Machine | None:
    if data is None:
        return None
    if not isinstance(data, dict):
        raise ArtifactStoreError("manifest.machineが不正です")
    try:
        return Machine(**data)
    except (TypeError, ValueError) as exc:
        raise ArtifactStoreError("manifest.machineの検証に失敗しました") from exc


class FilesystemArtifactStore:
    """Persist immutable artifacts below a root without trusting URI paths."""

    _SCHEMA_VERSION = "2"
    _READABLE_SCHEMA_VERSIONS = {"1", "2"}

    def __init__(self, root_directory: Path | str) -> None:
        try:
            self.root = Path(root_directory).expanduser().resolve()
            self.root.mkdir(parents=True, exist_ok=True)
            self._runs_root = self.root / "runs"
            self._runs_root.mkdir(parents=True, exist_ok=True)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise ArtifactStoreError(f"ArtifactStoreの保存先を準備できません: {root_directory!s}") from exc
        if self.root.is_symlink() or self._runs_root.is_symlink() or not self._runs_root.is_dir():
            raise ArtifactStoreError("ArtifactStoreの保存先が安全なディレクトリではありません")
        # Hash verification is expensive on large Raw CSVs. Reuse it for the
        # same path/size/mtime within one store instance.
        self._verified_files: dict[tuple[str, int, int], str] = {}

    def answers_path(self, run_id: str) -> Path:
        """Return the user-answers file for one run (may not exist yet).

        Event answers live next to run.manifest.json, outside the manifest
        itself, so answering never rewrites Raw provenance or reports.
        """

        return self._run_dir(run_id) / "event_answers.json"

    def _run_dir(self, run_id: str) -> Path:
        if not isinstance(run_id, str) or not run_id:
            raise ArtifactStoreError("run_idが不正です")
        return self._runs_root / hashlib.sha256(run_id.encode("utf-8")).hexdigest()

    def _manifest_path(self, run_id: str) -> Path:
        return self._run_dir(run_id) / "run.manifest.json"

    def _process_lock(self, run_id: str) -> _ManifestFileLock:
        """Return the adjacent cross-process lock for one Run manifest."""

        directory = self._run_dir(run_id)
        try:
            if directory.is_symlink():
                raise ArtifactStoreError("Runの保存先がsymlinkです")
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ArtifactStoreError("manifestロックの保存先を準備できません") from exc
        lock_path = directory / ".manifest.lock"
        if lock_path.is_symlink():
            raise ArtifactStoreError("manifestロックpathがsymlinkです")
        return _ManifestFileLock(lock_path)

    @staticmethod
    def _canonical_uri(uri: object) -> str:
        if not isinstance(uri, str) or _CANONICAL_URI.fullmatch(uri) is None:
            raise ArtifactStoreError("artifact URIがcanonical形式ではありません")
        return uri

    @staticmethod
    def _expected_uri(artifact_id: str) -> str:
        return f"artifacts/{hashlib.sha256(artifact_id.encode('utf-8')).hexdigest()}.bin"

    def _artifact_path(self, artifact: Artifact) -> Path:
        uri = self._canonical_uri(artifact.uri)
        if uri != self._expected_uri(artifact.artifact_id):
            raise ArtifactStoreError("artifact URIとartifact_idが一致しません")
        run_directory = self._run_dir(artifact.run_id)
        artifact_directory = run_directory / "artifacts"
        if run_directory.is_symlink() or artifact_directory.is_symlink():
            raise ArtifactStoreError("artifactの保存先にsymlinkが含まれています")
        path = run_directory / uri
        if path.is_symlink():
            raise ArtifactStoreError("artifact pathがsymlinkです")
        try:
            resolved = path.resolve(strict=False)
            if not resolved.is_relative_to(self.root) or resolved.parent != artifact_directory.resolve():
                raise ArtifactStoreError("artifact pathがStore外です")
        except (OSError, RuntimeError) as exc:
            raise ArtifactStoreError("artifact pathを検証できません") from exc
        return path

    @staticmethod
    def _same_run_metadata(left: Run, right: Run) -> bool:
        return replace(left, artifact_ids=()) == replace(right, artifact_ids=())

    def _validate_manifest(self, manifest: RunManifest) -> None:
        if not isinstance(manifest, RunManifest) or manifest.schema_version not in self._READABLE_SCHEMA_VERSIONS:
            raise ArtifactStoreError("manifestのschema_versionが不正です")
        if manifest.environment is not None and manifest.run.environment_id != manifest.environment.environment_id:
            raise ArtifactStoreError("environment snapshotとRunのIDが不一致です")
        if manifest.machine is not None and manifest.run.machine_id != manifest.machine.machine_id:
            raise ArtifactStoreError("machine snapshotとRunのIDが不一致です")
        artifact_ids = [item.artifact_id for item in manifest.artifacts]
        if len(set(artifact_ids)) != len(artifact_ids):
            raise ArtifactStoreError("manifestのartifact_idが重複しています")
        if set(artifact_ids) != set(manifest.run.artifact_ids):
            raise ArtifactStoreError("manifestのRun.artifact_idsとartifactsが一致しません")
        for artifact in manifest.artifacts:
            if artifact.run_id != manifest.run.run_id:
                raise ArtifactStoreError("artifactのrun_idが不一致です")
            if self._canonical_uri(artifact.uri) != self._expected_uri(artifact.artifact_id):
                raise ArtifactStoreError("artifact URIとartifact_idが一致しません")

    def _read_path(self, path: Path, expected_run_id: str | None = None) -> RunManifest:
        try:
            if path.is_symlink():
                raise ArtifactStoreError("manifest pathがsymlinkです")
            with path.open(encoding="utf-8") as stream:
                data = json.load(stream)
            if not isinstance(data, dict) or data.get("schema_version") not in self._READABLE_SCHEMA_VERSIONS:
                raise ArtifactStoreError("manifestのschema_versionが不正です")
            raw_artifacts = data.get("artifacts", ())
            if not isinstance(raw_artifacts, (list, tuple)):
                raise ArtifactStoreError("manifest.artifactsが配列ではありません")
            artifacts = tuple(_parse_artifact(item) for item in raw_artifacts)
            version = str(data["schema_version"])
            environment = _parse_environment(data.get("environment"))
            machine = _parse_machine(data.get("machine"))
            manifest = RunManifest(version, _parse_run(data.get("run")), artifacts, environment, machine)
            if expected_run_id is not None and manifest.run.run_id != expected_run_id:
                raise ArtifactStoreError("manifestのID整合性が不正です")
            self._validate_manifest(manifest)
            return manifest
        except ArtifactStoreError:
            raise
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
            raise ArtifactStoreError(f"manifestを読み込めません: {path}") from exc

    def _read(self, run_id: str) -> RunManifest:
        return self._read_path(self._manifest_path(run_id), run_id)

    def _write(self, manifest: RunManifest) -> None:
        directory = self._run_dir(manifest.run.run_id)
        if directory.exists() and directory.is_symlink():
            raise ArtifactStoreError("Runの保存先がsymlinkです")
        directory.mkdir(parents=True, exist_ok=True)
        payload = {"schema_version": manifest.schema_version, "run": _run_to_json(manifest.run),
                   "artifacts": [_artifact_to_json(item) for item in manifest.artifacts],
                   "environment": _json_value(asdict(manifest.environment)) if manifest.environment else None,
                   "machine": _json_value(asdict(manifest.machine)) if manifest.machine else None}
        fd, temporary = tempfile.mkstemp(prefix=".manifest-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._manifest_path(manifest.run.run_id))
        except (OSError, TypeError, ValueError) as exc:
            raise ArtifactStoreError("manifestを保存できません") from exc
        finally:
            if os.path.exists(temporary):
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def register_run(
        self,
        run: Run,
        artifacts: tuple[Artifact, ...] = (),
        *,
        environment: Environment | None = None,
        machine: Machine | None = None,
    ) -> RunManifest:
        if not isinstance(run, Run):
            raise ArtifactStoreError("Runの型が不正です")
        with _manifest_lock(self.root, run.run_id), self._process_lock(run.run_id):
            return self._register_run_unlocked(
                run, artifacts, environment=environment, machine=machine
            )

    def _register_run_unlocked(
        self,
        run: Run,
        artifacts: tuple[Artifact, ...] = (),
        *,
        environment: Environment | None = None,
        machine: Machine | None = None,
    ) -> RunManifest:
        if not isinstance(run, Run) or not isinstance(artifacts, tuple):
            raise ArtifactStoreError("Runとartifactsの型が不正です")
        if not all(isinstance(item, Artifact) for item in artifacts):
            raise ArtifactStoreError("artifactsにArtifact以外の値があります")
        if environment is not None and not isinstance(environment, Environment):
            raise ArtifactStoreError("environmentの型が不正です")
        if machine is not None and not isinstance(machine, Machine):
            raise ArtifactStoreError("machineの型が不正です")
        if environment is not None and run.environment_id != environment.environment_id:
            raise ArtifactStoreError("environment snapshotとRunのIDが不一致です")
        if machine is not None and run.machine_id != machine.machine_id:
            raise ArtifactStoreError("machine snapshotとRunのIDが不一致です")
        if any(item.run_id != run.run_id for item in artifacts):
            raise ArtifactStoreError("artifactのrun_idがRunと一致しません")
        if len({item.artifact_id for item in artifacts}) != len(artifacts):
            raise ArtifactStoreError("artifact_idが重複しています")
        for item in artifacts:
            self._canonical_uri(item.uri)
        artifact_ids = tuple(dict.fromkeys((*run.artifact_ids, *(item.artifact_id for item in artifacts))))
        normalized_run = replace(run, artifact_ids=artifact_ids)
        try:
            existing = self._read(run.run_id)
        except ArtifactStoreError:
            if self._manifest_path(run.run_id).exists():
                raise
            existing = None
        if existing is not None:
            if not self._same_run_metadata(existing.run, normalized_run):
                raise ArtifactStoreError("既存Runのメタデータが衝突しています")
            if (
                environment is not None
                and existing.environment is not None
                and existing.environment != environment
            ):
                raise ArtifactStoreError("既存Environment snapshotの内容が衝突しています")
            if (
                machine is not None
                and existing.machine is not None
                and existing.machine != machine
            ):
                raise ArtifactStoreError("既存Machine snapshotの内容が衝突しています")
            provided_ids = {item.artifact_id for item in artifacts}
            if not (set(run.artifact_ids) - set(existing.run.artifact_ids)).issubset(provided_ids):
                raise ArtifactStoreError("既存Runにないartifact_idが指定されています")
            known = {item.artifact_id: item for item in existing.artifacts}
            merged = list(existing.artifacts)
            for item in artifacts:
                if item.artifact_id in known and known[item.artifact_id] != item:
                    raise ArtifactStoreError("既存artifactのメタデータが衝突しています")
                if item.artifact_id not in known:
                    merged.append(item)
            merged_run = replace(
                existing.run,
                artifact_ids=tuple(dict.fromkeys((*existing.run.artifact_ids, *(item.artifact_id for item in artifacts)))),
            )
            merged_manifest = RunManifest(
                self._SCHEMA_VERSION,
                merged_run,
                tuple(merged),
                environment if environment is not None else existing.environment,
                machine if machine is not None else existing.machine,
            )
            self._validate_manifest(merged_manifest)
            if merged_manifest != existing:
                self._write(merged_manifest)
            return merged_manifest
        manifest = RunManifest(self._SCHEMA_VERSION, normalized_run, artifacts, environment, machine)
        self._validate_manifest(manifest)
        self._write(manifest)
        return manifest

    def unregister_run(self, run_id: str) -> bool:
        """Remove a Run that was registered but never received an artifact.

        This is the narrow rollback used when an import fails between
        ``register_run`` and ``put``. A manifest with artifacts is never
        deleted, so interruption cannot discard Raw data. Returns whether a
        manifest was removed.
        """

        if not isinstance(run_id, str) or not run_id:
            raise ArtifactStoreError("run_idが不正です")
        with _manifest_lock(self.root, run_id), self._process_lock(run_id):
            removed = self._unregister_run_unlocked(run_id)
        if removed:
            # Drop the now-empty directory after releasing (and unlinking) the
            # adjacent lock file. A concurrent re-registration keeps it.
            directory = self._run_dir(run_id)
            try:
                if directory.is_dir() and not directory.is_symlink():
                    directory.rmdir()
            except OSError:
                pass
        return removed

    def _unregister_run_unlocked(self, run_id: str) -> bool:
        directory = self._run_dir(run_id)
        manifest_path = self._manifest_path(run_id)
        if not manifest_path.exists() and not manifest_path.is_symlink():
            return False
        manifest = self._read(run_id)
        if manifest.artifacts or manifest.run.artifact_ids:
            raise ArtifactStoreError("artifactを持つRunはunregisterできません")
        try:
            manifest_path.unlink()
        except OSError as exc:
            raise ArtifactStoreError("Run manifestを削除できません") from exc
        artifacts_directory = directory / "artifacts"
        try:
            if artifacts_directory.is_dir() and not artifacts_directory.is_symlink():
                artifacts_directory.rmdir()
        except OSError:
            # Leave unexpected non-empty content for a later inspection.
            pass
        return True

    def read_manifest(self, run_id: str) -> RunManifest:
        return self._read(run_id)

    @staticmethod
    def _manifest_signature(file_stat: os.stat_result) -> tuple[int, int, int, int, int]:
        """Return file identity and timestamps used to invalidate cached metadata."""

        return (
            file_stat.st_dev,
            file_stat.st_ino,
            file_stat.st_size,
            file_stat.st_mtime_ns,
            file_stat.st_ctime_ns,
        )

    def _cached_manifest_index(
        self,
        path: Path,
        signature: tuple[int, int, int, int, int],
    ) -> tuple[str, float | None] | None:
        """Return cached Run metadata, or None if the file changed."""

        cache_key = os.path.normcase(os.fspath(path))
        with _MANIFEST_CACHE_GUARD:
            cached = _MANIFEST_CACHE.get(cache_key)
            if cached is not None and cached[0] == signature:
                _MANIFEST_CACHE.move_to_end(cache_key)
                return cached[1:]
            if cached is not None:
                del _MANIFEST_CACHE[cache_key]
        return None

    @staticmethod
    def _remember_manifest_index(
        path: Path,
        signature: tuple[int, int, int, int, int],
        run_id: str,
        started_at_timestamp: float | None,
    ) -> None:
        """Cache only the small fields needed to sort and count skipped Runs."""

        cache_key = os.path.normcase(os.fspath(path))
        with _MANIFEST_CACHE_GUARD:
            _MANIFEST_CACHE[cache_key] = (
                signature,
                run_id,
                started_at_timestamp,
            )
            _MANIFEST_CACHE.move_to_end(cache_key)
            while len(_MANIFEST_CACHE) > _MANIFEST_CACHE_MAX_ENTRIES:
                _MANIFEST_CACHE.popitem(last=False)

    def list_manifests(self, limit: int = 1000) -> tuple[RunManifest, ...]:
        manifests, _skipped = self._scan_manifests(limit, strict=True)
        return manifests

    def list_manifests_lenient(self, limit: int = 1000) -> tuple[tuple[RunManifest, ...], int]:
        """Return valid manifests and the number of skipped unsafe/corrupt entries.

        The history browser uses this so one truncated or symlinked Run cannot
        hide every other measurement.
        """

        return self._scan_manifests(limit, strict=False)

    def count_run_directories(self) -> int:
        """Count canonical Run directories without parsing their manifests."""

        try:
            entries = tuple(self._runs_root.iterdir())
        except OSError as exc:
            raise ArtifactStoreError("Run一覧を読み込めません") from exc
        return sum(
            1
            for directory in entries
            if not directory.is_symlink()
            and directory.is_dir()
            and re.fullmatch(r"[0-9a-f]{64}", directory.name) is not None
        )

    def _scan_manifests(
        self, limit: int, *, strict: bool
    ) -> tuple[tuple[RunManifest, ...], int]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10000:
            raise ArtifactStoreError("manifest一覧のlimitが不正です")
        skipped = 0
        try:
            entries = list(self._runs_root.iterdir())
        except OSError as exc:
            raise ArtifactStoreError("Run一覧を読み込めません") from exc

        def candidates() -> Iterator[tuple[float, str, Path, RunManifest | None]]:
            nonlocal skipped
            for directory in entries:
                try:
                    if directory.is_symlink():
                        raise ArtifactStoreError("Runの保存先にsymlinkが含まれています")
                    if not directory.is_dir() or re.fullmatch(r"[0-9a-f]{64}", directory.name) is None:
                        continue
                    path = directory / "run.manifest.json"
                    try:
                        info = path.lstat()
                    except FileNotFoundError:
                        continue
                    if stat.S_ISLNK(info.st_mode):
                        raise ArtifactStoreError("manifest pathがsymlinkです")
                    if not stat.S_ISREG(info.st_mode):
                        raise ArtifactStoreError("manifest pathが通常ファイルではありません")
                    signature = self._manifest_signature(info)
                    cached = self._cached_manifest_index(path, signature)
                    manifest = None
                    if cached is None:
                        manifest = self._read_path(path)
                        run_id = manifest.run.run_id
                        if hashlib.sha256(run_id.encode("utf-8")).hexdigest() != directory.name:
                            raise ArtifactStoreError("manifestのrun_idと保存先hashが不一致です")
                        started = manifest.run.started_at
                        timestamp = started.timestamp() if started is not None else None
                        self._remember_manifest_index(path, signature, run_id, timestamp)
                    else:
                        run_id, timestamp = cached
                    yield (-timestamp if timestamp is not None else float("inf"), run_id, path, manifest)
                except (ArtifactStoreError, OSError, ValueError):
                    if strict:
                        raise
                    skipped += 1

        # Retain at most limit parsed manifests on the first scan. On subsequent
        # scans only the selected entries and changed files require JSON reads.
        manifests: list[RunManifest] = []
        for _, run_id, path, manifest in heapq.nsmallest(limit, candidates(), key=lambda row: row[:2]):
            try:
                if manifest is None:
                    manifest = self._read_path(path, run_id)
                manifests.append(manifest)
            except (ArtifactStoreError, OSError, ValueError):
                if strict:
                    raise
                skipped += 1
        return tuple(manifests), skipped

    def put(self, artifact: Artifact, source: BinaryIO) -> Artifact:
        if not isinstance(artifact, Artifact) or not hasattr(source, "read"):
            raise ArtifactStoreError("artifactまたはsourceの型が不正です")
        with _manifest_lock(self.root, artifact.run_id), self._process_lock(artifact.run_id):
            return self._put_unlocked(artifact, source)

    def _put_unlocked(self, artifact: Artifact, source: BinaryIO) -> Artifact:
        try:
            manifest = self._read(artifact.run_id)
        except ArtifactStoreError as exc:
            raise ArtifactStoreError("put前にRunをregisterしてください") from exc
        existing = next((item for item in manifest.artifacts if item.artifact_id == artifact.artifact_id), None)
        relative_uri = self._expected_uri(artifact.artifact_id)
        canonical_artifact = replace(artifact, uri=relative_uri, size_bytes=None, sha256=None)
        path = self._artifact_path(canonical_artifact)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".artifact-", dir=path.parent)
        digest = hashlib.sha256()
        size = 0
        placed_new_file = False
        try:
            with os.fdopen(fd, "wb") as target:
                while chunk := source.read(1024 * 1024):
                    if not isinstance(chunk, bytes):
                        raise ArtifactStoreError("source.read()はbytesを返す必要があります")
                    target.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
                target.flush()
                os.fsync(target.fileno())
            actual_digest = digest.hexdigest()
            if artifact.sha256 is not None and artifact.sha256.lower() != actual_digest:
                raise ArtifactStoreError("宣言されたsha256と内容が一致しません")
            if artifact.size_bytes is not None and artifact.size_bytes != size:
                raise ArtifactStoreError("宣言されたsize_bytesと内容が一致しません")
            if existing is not None:
                same_metadata = all(
                    getattr(existing, name) == getattr(artifact, name)
                    for name in ("run_id", "role", "source", "content_type", "producer", "schema_version")
                )
                if not same_metadata or existing.sha256 != actual_digest or existing.size_bytes != size:
                    raise ArtifactStoreError("既存artifactの内容またはメタデータが衝突しています")
                existing_path = self._artifact_path(existing)
                if existing_path.is_symlink():
                    raise ArtifactStoreError("既存artifact pathがsymlinkです")
                if existing_path.is_file():
                    _verify_artifact_file(existing_path, existing)
                else:
                    os.replace(temporary, existing_path)
                return existing
            canonical = replace(artifact, uri=relative_uri, size_bytes=size, sha256=actual_digest)
            if path.exists() or path.is_symlink():
                if not path.is_file() or _file_digest(path) != actual_digest:
                    raise ArtifactStoreError("artifact内容は上書きできません")
            else:
                os.replace(temporary, path)
                placed_new_file = True
            updated_run = replace(
                manifest.run,
                artifact_ids=tuple(dict.fromkeys((*manifest.run.artifact_ids, canonical.artifact_id))),
            )
            self._write(RunManifest(self._SCHEMA_VERSION, updated_run, manifest.artifacts + (canonical,), manifest.environment, manifest.machine))
            return canonical
        except (ArtifactStoreError, OSError, ValueError, AttributeError) as exc:
            if placed_new_file:
                try:
                    if path.is_file() and not path.is_symlink():
                        path.unlink()
                except OSError:
                    pass
            if isinstance(exc, ArtifactStoreError):
                raise
            raise ArtifactStoreError("artifactを保存できません") from exc
        finally:
            if os.path.exists(temporary):
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def remove_derived_artifact(self, artifact: Artifact) -> None:
        if not isinstance(artifact, Artifact):
            raise ArtifactStoreError("artifactの型が不正です")
        with _manifest_lock(self.root, artifact.run_id), self._process_lock(artifact.run_id):
            return self._remove_derived_artifact_unlocked(artifact)

    def _remove_derived_artifact_unlocked(self, artifact: Artifact) -> None:
        """Remove one newly-created derived artifact during a failed batch.

        Raw artifacts are intentionally outside this narrow rollback operation.
        The manifest is updated before the exact derived file is unlinked, so
        a cleanup failure can leave an unreachable derived file but never a
        Run manifest that references a missing raw or derived input.
        """
        if not isinstance(artifact, Artifact) or artifact.role not in {"normalized", "analysis"}:
            raise ArtifactStoreError("ロールバック対象はnormalizedまたはanalysis artifactに限られます")
        manifest = self._read(artifact.run_id)
        registered = next((item for item in manifest.artifacts if item.artifact_id == artifact.artifact_id), None)
        if registered is None:
            return
        if registered != artifact:
            raise ArtifactStoreError("ロールバック対象artifactのメタデータが一致しません")
        path = self._artifact_path(registered)
        if path.is_symlink():
            raise ArtifactStoreError("ロールバック対象artifact pathがsymlinkです")
        if path.is_file():
            _verify_artifact_file(path, registered)
        elif path.exists():
            raise ArtifactStoreError("ロールバック対象artifact pathが通常ファイルではありません")
        updated_artifacts = tuple(item for item in manifest.artifacts if item.artifact_id != artifact.artifact_id)
        updated_run = replace(
            manifest.run,
            artifact_ids=tuple(item for item in manifest.run.artifact_ids if item != artifact.artifact_id),
        )
        self._write(
            RunManifest(
                self._SCHEMA_VERSION,
                updated_run,
                updated_artifacts,
                manifest.environment,
                manifest.machine,
            )
        )
        try:
            if path.exists() or path.is_symlink():
                path.unlink()
        except OSError as exc:
            raise ArtifactStoreError("Derived Artifactのファイルをロールバックできません") from exc

    def open(self, artifact: Artifact) -> BinaryIO:
        try:
            manifest = self._read(artifact.run_id)
        except ArtifactStoreError as exc:
            raise ArtifactStoreError("Run manifestがありません") from exc
        registered = next((item for item in manifest.artifacts if item.artifact_id == artifact.artifact_id), None)
        if registered is None or registered != artifact:
            raise ArtifactStoreError("未登録または非canonicalなartifactです")
        path = self._artifact_path(artifact)
        try:
            resolved = path.resolve(strict=True)
            if resolved.parent != path.parent.resolve() or path.is_symlink() or not path.is_file():
                raise ArtifactStoreError("artifact pathが安全ではありません")
            stat = resolved.stat()
            cache_key = (str(resolved), stat.st_size, stat.st_mtime_ns)
            if self._verified_files.get(cache_key) != registered.sha256:
                _verify_artifact_file(resolved, registered)
                self._verified_files[cache_key] = registered.sha256 or ""
            stream = resolved.open("rb")
            return stream
        except ArtifactStoreError:
            raise
        except OSError as exc:
            raise ArtifactStoreError("artifactを開けません") from exc

    def list_for_run(self, run_id: str) -> tuple[Artifact, ...]:
        return self._read(run_id).artifacts


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_artifact_file(path: Path, artifact: Artifact) -> None:
    if artifact.size_bytes is None or artifact.sha256 is None:
        raise ArtifactStoreError("artifactに完全な整合性情報がありません")
    try:
        if path.stat().st_size != artifact.size_bytes or _file_digest(path) != artifact.sha256:
            raise ArtifactStoreError("artifactの内容がmanifestのSHA-256またはサイズと一致しません")
    except OSError as exc:
        raise ArtifactStoreError("artifactの整合性を確認できません") from exc


__all__ = ["ArtifactStoreError", "FilesystemArtifactStore", "RunManifest"]
