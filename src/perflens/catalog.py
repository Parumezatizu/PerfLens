"""Rebuildable SQLite read model for raw Run manifests.

The catalog stores metadata and references only; raw bytes and CSV files remain
owned by :mod:`perflens.artifact_store` and can be used to rebuild this model.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .artifact_store import RunManifest
from .domain import Artifact, Environment, Machine, Run


class CatalogError(RuntimeError):
    """Raised when the catalog is invalid or cannot be queried safely."""


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=_default)


def _default(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None


class SQLiteCatalog:
    """Rebuildable metadata/search read model; never a replacement for raw storage."""

    _USER_VERSION = 2

    def __init__(self, database_path: str | Path) -> None:
        self._closed = False
        try:
            if str(database_path) == ":memory:":
                self._connection = sqlite3.connect(":memory:")
            else:
                path = Path(database_path).expanduser()
                path.parent.mkdir(parents=True, exist_ok=True)
                self._connection = sqlite3.connect(path)
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.row_factory = sqlite3.Row
            self._initialize()
        except (CatalogError, OSError, sqlite3.Error, TypeError, ValueError) as exc:
            # 初期化に失敗した接続を保持したままにすると、GUIの再試行で
            # ファイルディスクリプタが蓄積する。
            connection = getattr(self, "_connection", None)
            if connection is not None:
                connection.close()
                self._closed = True
            if isinstance(exc, CatalogError):
                raise
            raise CatalogError("catalogを初期化できません") from exc

    def _initialize(self) -> None:
        current = int(self._connection.execute("PRAGMA user_version").fetchone()[0])
        if current == 1:
            raise CatalogError(
                "旧catalog schemaは安全に移行できません。raw manifestから新しいDBを再構築してください"
            )
        if current not in (0, self._USER_VERSION):
            raise CatalogError("catalog schema versionが不正です")
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS catalog_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY, state TEXT NOT NULL, started_at TEXT, ended_at TEXT,
                environment_id TEXT, machine_id TEXT, collector_id TEXT, schema_version TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS artifacts (
                artifact_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, role TEXT NOT NULL,
                source TEXT NOT NULL, uri TEXT NOT NULL, content_type TEXT NOT NULL,
                size_bytes INTEGER, sha256 TEXT, producer TEXT, schema_version TEXT,
                FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS run_artifacts (run_id TEXT NOT NULL, artifact_id TEXT NOT NULL,
                position INTEGER NOT NULL, PRIMARY KEY (run_id, artifact_id),
                FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE,
                FOREIGN KEY (artifact_id) REFERENCES artifacts(artifact_id) ON DELETE CASCADE);
            CREATE TABLE IF NOT EXISTS environments (
                environment_id TEXT PRIMARY KEY, application_name TEXT NOT NULL,
                application_version TEXT, graphics_api TEXT, resolution TEXT,
                settings_json TEXT NOT NULL, attributes_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS machines (
                machine_id TEXT PRIMARY KEY, platform TEXT NOT NULL, cpu_model TEXT,
                gpu_model TEXT, memory_bytes INTEGER, os_name TEXT, os_version TEXT,
                driver_version TEXT, attributes_json TEXT NOT NULL
            );
        """)
        self._connection.execute(f"PRAGMA user_version = {self._USER_VERSION}")
        self._connection.execute(
            "INSERT OR REPLACE INTO catalog_meta(key, value) VALUES('schema_version', ?)",
            (str(self._USER_VERSION),),
        )
        if self._connection.execute("PRAGMA foreign_key_check").fetchall():
            raise CatalogError("catalogの外部キー整合性が壊れています")
        self._connection.commit()

    def _check(self) -> sqlite3.Connection:
        if self._closed:
            raise CatalogError("catalogは閉じられています")
        return self._connection

    @staticmethod
    def _validate(manifest: RunManifest) -> None:
        if not isinstance(manifest, RunManifest):
            raise CatalogError("manifestの型が不正です")
        if manifest.schema_version not in {"1", "2"}:
            raise CatalogError(f"manifest schema versionが不正です: {manifest.schema_version}")
        if not isinstance(manifest.run, Run) or not all(
            isinstance(item, Artifact) for item in manifest.artifacts
        ):
            raise CatalogError("manifestのdomain型が不正です")
        if manifest.environment is not None and not isinstance(manifest.environment, Environment):
            raise CatalogError("environment snapshotの型が不正です")
        if manifest.machine is not None and not isinstance(manifest.machine, Machine):
            raise CatalogError("machine snapshotの型が不正です")
        ids = tuple(item.artifact_id for item in manifest.artifacts)
        if len(ids) != len(set(ids)) or set(ids) != set(manifest.run.artifact_ids):
            raise CatalogError("Run.artifact_idsとmanifest.artifactsが一致しません")
        if manifest.environment and manifest.run.environment_id != manifest.environment.environment_id:
            raise CatalogError("environment IDがRunと一致しません")
        if manifest.machine and manifest.run.machine_id != manifest.machine.machine_id:
            raise CatalogError("machine IDがRunと一致しません")
        if any(item.run_id != manifest.run.run_id for item in manifest.artifacts):
            raise CatalogError("artifact run_idがRunと一致しません")

    def _upsert_manifest(self, db: sqlite3.Connection, manifest: RunManifest) -> None:
        run = manifest.run
        db.execute(
            "INSERT OR REPLACE INTO catalog_meta(key, value) VALUES(?, ?)",
            (f"manifest_schema:{run.run_id}", manifest.schema_version),
        )
        db.execute(
            """INSERT INTO runs
            (run_id,state,started_at,ended_at,environment_id,machine_id,collector_id,schema_version)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(run_id) DO UPDATE SET
              state=excluded.state, started_at=excluded.started_at,
              ended_at=excluded.ended_at, environment_id=excluded.environment_id,
              machine_id=excluded.machine_id, collector_id=excluded.collector_id,
              schema_version=excluded.schema_version""",
            (
                run.run_id,
                run.state,
                run.started_at.astimezone(timezone.utc).isoformat() if run.started_at else None,
                run.ended_at.astimezone(timezone.utc).isoformat() if run.ended_at else None,
                run.environment_id,
                run.machine_id,
                run.collector_id,
                run.schema_version,
            ),
        )
        if manifest.environment:
            e = manifest.environment
            existing_environment = db.execute(
                "SELECT * FROM environments WHERE environment_id=?",
                (e.environment_id,),
            ).fetchone()
            if existing_environment is not None and self.get_environment(e.environment_id) != e:
                raise CatalogError("Environment snapshotの内容がIDと衝突しています")
            db.execute(
                """INSERT INTO environments
                (environment_id,application_name,application_version,graphics_api,resolution,settings_json,attributes_json)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(environment_id) DO UPDATE SET
                  application_name=excluded.application_name,
                  application_version=excluded.application_version,
                  graphics_api=excluded.graphics_api, resolution=excluded.resolution,
                  settings_json=excluded.settings_json, attributes_json=excluded.attributes_json""",
                (
                    e.environment_id,
                    e.application_name,
                    e.application_version,
                    e.graphics_api,
                    e.resolution,
                    _json(e.settings),
                    _json(e.attributes),
                ),
            )
        if manifest.machine:
            m = manifest.machine
            existing_machine = db.execute(
                "SELECT * FROM machines WHERE machine_id=?",
                (m.machine_id,),
            ).fetchone()
            if existing_machine is not None and self.get_machine(m.machine_id) != m:
                raise CatalogError("Machine snapshotの内容がIDと衝突しています")
            db.execute(
                """INSERT INTO machines
                (machine_id,platform,cpu_model,gpu_model,memory_bytes,os_name,os_version,driver_version,attributes_json)
                VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(machine_id) DO UPDATE SET
                  platform=excluded.platform, cpu_model=excluded.cpu_model,
                  gpu_model=excluded.gpu_model, memory_bytes=excluded.memory_bytes,
                  os_name=excluded.os_name, os_version=excluded.os_version,
                  driver_version=excluded.driver_version, attributes_json=excluded.attributes_json""",
                (
                    m.machine_id,
                    m.platform,
                    m.cpu_model,
                    m.gpu_model,
                    m.memory_bytes,
                    m.os_name,
                    m.os_version,
                    m.driver_version,
                    _json(m.attributes),
                ),
            )
        old_ids = {
            row["artifact_id"]
            for row in db.execute("SELECT artifact_id FROM run_artifacts WHERE run_id=?", (run.run_id,))
        }
        db.execute("DELETE FROM run_artifacts WHERE run_id=?", (run.run_id,))
        for artifact_id in old_ids - set(run.artifact_ids):
            db.execute(
                "DELETE FROM artifacts WHERE artifact_id=? AND run_id=?",
                (artifact_id, run.run_id),
            )
        for position, artifact in enumerate(manifest.artifacts):
            existing_artifact = db.execute(
                "SELECT * FROM artifacts WHERE artifact_id=?",
                (artifact.artifact_id,),
            ).fetchone()
            if existing_artifact is not None:
                if existing_artifact["run_id"] != artifact.run_id:
                    raise CatalogError("Artifact IDを別Runで再利用できません")
                if self._artifact(existing_artifact) != artifact:
                    raise CatalogError("既存Artifactのメタデータを変更できません")
            db.execute(
                """INSERT INTO artifacts
                (artifact_id,run_id,role,source,uri,content_type,size_bytes,sha256,producer,schema_version)
                VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(artifact_id) DO UPDATE SET
                  run_id=excluded.run_id, role=excluded.role, source=excluded.source,
                  uri=excluded.uri, content_type=excluded.content_type,
                  size_bytes=excluded.size_bytes, sha256=excluded.sha256,
                  producer=excluded.producer, schema_version=excluded.schema_version""",
                (
                    artifact.artifact_id,
                    artifact.run_id,
                    artifact.role,
                    artifact.source,
                    artifact.uri,
                    artifact.content_type,
                    artifact.size_bytes,
                    artifact.sha256,
                    artifact.producer,
                    artifact.schema_version,
                ),
            )
            db.execute(
                "INSERT INTO run_artifacts(run_id,artifact_id,position) VALUES(?,?,?)",
                (run.run_id, artifact.artifact_id, position),
            )

    def register_manifest(self, manifest: RunManifest) -> None:
        self._validate(manifest)
        db = self._check()
        try:
            with db:
                self._upsert_manifest(db, manifest)
        except (sqlite3.Error, TypeError, ValueError, OverflowError) as exc:
            raise CatalogError("manifestをcatalogへ登録できません") from exc

    def rebuild(self, manifests: Iterable[RunManifest]) -> None:
        try:
            items = tuple(manifests)
        except (TypeError, ValueError) as exc:
            raise CatalogError("manifest一覧が不正です") from exc
        for item in items:
            self._validate(item)
        db = self._check()
        try:
            with db:
                for table in (
                    "run_artifacts",
                    "artifacts",
                    "runs",
                    "environments",
                    "machines",
                    "catalog_meta",
                ):
                    db.execute(f"DELETE FROM {table}")
                for item in items:
                    self._upsert_manifest(db, item)
                db.execute(
                    "INSERT INTO catalog_meta(key, value) VALUES('schema_version', ?)",
                    (str(self._USER_VERSION),),
                )
        except (sqlite3.Error, TypeError, ValueError, OverflowError) as exc:
            raise CatalogError("catalogを再構築できません") from exc

    @staticmethod
    def _artifact(row: sqlite3.Row) -> Artifact:
        return Artifact(row["artifact_id"], row["run_id"], row["role"], row["source"], row["uri"], row["content_type"], row["size_bytes"], row["sha256"], row["producer"], row["schema_version"])

    def _run_from_row(self, row: sqlite3.Row) -> Run:
        ids = tuple(
            item["artifact_id"]
            for item in self._check().execute(
                "SELECT artifact_id FROM run_artifacts WHERE run_id=? ORDER BY position",
                (row["run_id"],),
            )
        )
        return Run(
            row["run_id"],
            row["state"],
            _dt(row["started_at"]),
            _dt(row["ended_at"]),
            row["environment_id"],
            row["machine_id"],
            row["collector_id"],
            ids,
            row["schema_version"],
        )

    def get_run(self, run_id: str) -> Run | None:
        try:
            row = self._check().execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
            return self._run_from_row(row) if row is not None else None
        except (sqlite3.Error, TypeError, ValueError, OverflowError) as exc:
            raise CatalogError("Runを読み取れません") from exc

    def count_runs(self) -> int:
        """Return the number of rows in the metadata catalog."""

        try:
            row = self._check().execute("SELECT COUNT(*) FROM runs").fetchone()
        except sqlite3.Error as exc:
            raise CatalogError("Run件数を読み取れません") from exc
        return int(row[0]) if row is not None else 0

    def find_runs(self, state: str | None = None, application_name: str | None = None, limit: int = 100) -> tuple[Run, ...]:
        if not isinstance(limit, int) or isinstance(limit, bool) or not 0 < limit <= 1000:
            raise CatalogError("limitは1..1000の整数である必要があります")
        clauses, args = [], []
        if state is not None: clauses.append("r.state=?"); args.append(state)
        if application_name is not None: clauses.append("e.application_name=?"); args.append(application_name)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        try:
            rows = self._check().execute(
                f"SELECT r.* FROM runs r LEFT JOIN environments e ON e.environment_id=r.environment_id{where}"
                " ORDER BY (r.started_at IS NULL), r.started_at DESC, r.run_id LIMIT ?",
                (*args, limit),
            ).fetchall()
            return tuple(self._run_from_row(row) for row in rows)
        except (sqlite3.Error, TypeError, ValueError, OverflowError) as exc:
            raise CatalogError("Run一覧を読み取れません") from exc

    def list_manifests(self, limit: int = 10000) -> tuple[RunManifest, ...]:
        """Rebuild manifest read models from catalog metadata, never Raw bytes."""

        if not isinstance(limit, int) or isinstance(limit, bool) or not 0 < limit <= 10000:
            raise CatalogError("limitは1..10000の整数である必要があります")
        try:
            rows = self._check().execute(
                "SELECT * FROM runs ORDER BY (started_at IS NULL), started_at DESC, run_id LIMIT ?",
                (limit,),
            ).fetchall()
            manifests: list[RunManifest] = []
            for row in rows:
                run = self._run_from_row(row)
                artifacts = self.list_artifacts(run.run_id)
                environment = self.get_environment(run.environment_id) if run.environment_id else None
                machine = self.get_machine(run.machine_id) if run.machine_id else None
                schema_row = self._check().execute(
                    "SELECT value FROM catalog_meta WHERE key=?",
                    (f"manifest_schema:{run.run_id}",),
                ).fetchone()
                if schema_row is None:
                    raise CatalogError(
                        "manifest schema metadataがありません。Filesystem manifestから再構築してください"
                    )
                manifest_schema = schema_row["value"]
                if manifest_schema not in {"1", "2"}:
                    raise CatalogError("manifest schema versionが不正です")
                manifests.append(
                    RunManifest(manifest_schema, run, artifacts, environment, machine)
                )
            return tuple(manifests)
        except (sqlite3.Error, TypeError, ValueError, OverflowError, json.JSONDecodeError) as exc:
            raise CatalogError("manifest一覧をcatalogから読み取れません") from exc

    def get_artifact(self, artifact_id: str) -> Artifact | None:
        try:
            row = self._check().execute("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,)).fetchone()
            return self._artifact(row) if row else None
        except (sqlite3.Error, TypeError, ValueError, OverflowError) as exc:
            raise CatalogError("Artifactを読み取れません") from exc

    def list_artifacts(self, run_id: str) -> tuple[Artifact, ...]:
        try:
            rows = self._check().execute(
                "SELECT a.* FROM artifacts a JOIN run_artifacts r ON r.artifact_id=a.artifact_id WHERE r.run_id=? ORDER BY r.position",
                (run_id,),
            ).fetchall()
            return tuple(self._artifact(row) for row in rows)
        except (sqlite3.Error, TypeError, ValueError, OverflowError) as exc:
            raise CatalogError("Artifact一覧を読み取れません") from exc

    def get_environment(self, environment_id: str) -> Environment | None:
        try:
            row = self._check().execute("SELECT * FROM environments WHERE environment_id=?", (environment_id,)).fetchone()
            if not row:
                return None
            return Environment(
                row["environment_id"],
                row["application_name"],
                row["application_version"],
                row["graphics_api"],
                row["resolution"],
                json.loads(row["settings_json"]),
                json.loads(row["attributes_json"]),
            )
        except (sqlite3.Error, TypeError, ValueError, OverflowError, json.JSONDecodeError) as exc:
            raise CatalogError("Environmentを読み取れません") from exc

    def get_machine(self, machine_id: str) -> Machine | None:
        try:
            row = self._check().execute("SELECT * FROM machines WHERE machine_id=?", (machine_id,)).fetchone()
            if not row:
                return None
            return Machine(
                row["machine_id"],
                row["platform"],
                row["cpu_model"],
                row["gpu_model"],
                row["memory_bytes"],
                row["os_name"],
                row["os_version"],
                row["driver_version"],
                json.loads(row["attributes_json"]),
            )
        except (sqlite3.Error, TypeError, ValueError, OverflowError, json.JSONDecodeError) as exc:
            raise CatalogError("Machineを読み取れません") from exc

    def close(self) -> None:
        if not self._closed:
            self._connection.close()
            self._closed = True

    def __enter__(self) -> "SQLiteCatalog":
        self._check()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


__all__ = ["CatalogError", "SQLiteCatalog"]
