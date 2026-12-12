"""Import an external PresentMon CSV as a persistent, reanalyzable Run."""

from __future__ import annotations

import csv
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .artifact_store import ArtifactStoreError, FilesystemArtifactStore, RunManifest
from .csv_reader import find_frame_time_column
from .domain import Artifact, Environment, Run


class CsvImportError(RuntimeError):
    """Raised when an external CSV cannot be registered as a Run."""


_HEADER_LIMIT = 1024 * 1024


def _validate_csv_header(path: Path) -> None:
    """Reject obviously unusable CSVs before creating a Run."""

    try:
        with path.open("rb") as stream:
            raw_header = stream.readline(_HEADER_LIMIT + 1)
    except OSError as exc:
        raise CsvImportError(f"CSVのヘッダーを読み取れません: {path}") from exc
    if len(raw_header) > _HEADER_LIMIT:
        raise CsvImportError("CSVのヘッダーが長すぎます")
    try:
        text = raw_header.decode("utf-8-sig")
        headers = next(csv.reader([text], strict=True), None)
    except (UnicodeError, csv.Error) as exc:
        raise CsvImportError(f"CSVのヘッダーを読み取れません: {path}") from exc
    if not headers or not any(header.strip() for header in headers):
        raise CsvImportError("CSVにヘッダーがありません")
    if any(not header.strip() for header in headers):
        raise CsvImportError("CSVに空のヘッダーがあります")
    if len(set(headers)) != len(headers):
        raise CsvImportError("CSVに重複したヘッダーがあります")
    if find_frame_time_column(headers) is None:
        raise CsvImportError("CSVのフレームタイム列を認識できません")


def import_csv_run(
    store: FilesystemArtifactStore,
    csv_path: str | Path,
    *,
    application_name: str | None = None,
) -> RunManifest:
    """Copy one CSV into the platform store and register a Raw Run.

    The CSV remains authoritative. No normalized/analysis artifacts are
    written eagerly; opening the Run later uses the normal reanalysis path.
    This is the Linux/CSV-only history entry point.
    """

    if not isinstance(store, FilesystemArtifactStore):
        raise TypeError("storeはFilesystemArtifactStoreである必要があります")
    path = Path(csv_path).expanduser()
    try:
        if path.is_symlink() or not path.is_file():
            raise CsvImportError("CSVは通常のファイルである必要があります")
        resolved = path.resolve(strict=True)
        size = resolved.stat().st_size
        modified = resolved.stat().st_mtime
    except OSError as exc:
        raise CsvImportError(f"CSVを読み取れません: {path}") from exc
    if size == 0:
        raise CsvImportError("空のCSVは登録できません")
    _validate_csv_header(resolved)

    name = (application_name or resolved.stem).strip() or "CSV import"
    token = uuid.uuid4().hex[:16]
    run_id = f"run:csv:{token}"
    environment = Environment(
        environment_id=f"env:csv:{token}",
        application_name=name[:128],
        settings={"source": "csv-import"},
        attributes={"original_filename": resolved.name},
    )
    started_at = datetime.fromtimestamp(modified, tz=timezone.utc)
    run = Run(
        run_id=run_id,
        state="collected",
        started_at=started_at,
        environment_id=environment.environment_id,
        collector_id="csv-import",
    )
    artifact = Artifact(
        artifact_id=f"capture:{token}",
        run_id=run_id,
        role="raw_capture",
        source="presentmon",
        uri="placeholder",
        content_type="text/csv",
        size_bytes=size,
        producer="CSV import",
    )
    try:
        store.register_run(run, environment=environment)
        with resolved.open("rb") as stream:
            stored = store.put(artifact, stream)
        manifest = store.read_manifest(run_id)
    except (ArtifactStoreError, OSError, ValueError) as exc:
        # Do not leave a zero-artifact placeholder in history when the Raw
        # copy did not complete. unregister_run refuses Runs with artifacts.
        try:
            store.unregister_run(run_id)
        except (ArtifactStoreError, OSError):
            pass
        raise CsvImportError(f"CSVをRunとして保存できません: {exc}") from exc
    # Verify the copied bytes before reporting success; the store's own hash
    # check already ran, this is only a cheap sanity check on the recorded size.
    if stored.size_bytes != size:
        raise CsvImportError("保存したCSVのサイズが元ファイルと一致しません")
    return manifest


__all__ = ["CsvImportError", "import_csv_run"]
