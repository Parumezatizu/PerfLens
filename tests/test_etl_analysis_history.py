from __future__ import annotations

import gzip
import hashlib
import json
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

from perflens.artifact_store import FilesystemArtifactStore
from perflens.domain import Artifact, Environment, Run
from perflens.etl_analysis import EtlAnalysisService
from perflens.etl_analysis_core import (
    ANALYSIS_RESULT_SCHEMA_VERSION,
    ANALYSIS_VERSION,
    AnalysisCandidate,
    AnalysisInputQuality,
    AnalysisOptions,
    AnalysisResult,
)
from perflens.etl_analysis_history import EtlHistoryAnalysisService
from perflens.etw_correlation import EtwExtractionResult


_EXPORT_FILES = (
    "processes.jsonl",
    "system_cpu_bins.jsonl.gz",
    "cpu_scheduling.jsonl.gz",
    "cpu_samples.jsonl.gz",
    "ready_threads.jsonl.gz",
    "disk_io.jsonl.gz",
    "hard_faults.jsonl.gz",
    "dpc_isr.jsonl.gz",
    "memory_utilization.jsonl.gz",
    "threads.jsonl.gz",
)


def _put(store: FilesystemArtifactStore, run_id: str, artifact_id: str, role: str, source: str, content_type: str, payload: bytes):
    import io

    artifact = Artifact(
        artifact_id=artifact_id,
        run_id=run_id,
        role=role,
        source=source,
        uri="artifacts/" + "0" * 64 + ".bin",
        content_type=content_type,
        producer="test",
        schema_version="1",
    )
    return store.put(artifact, io.BytesIO(payload))


def _setup_run(
    root: Path,
    *,
    with_etl: bool = True,
    etl: bytes = b"immutable trace bytes",
    quality_overrides: dict[str, object] | None = None,
):
    store = FilesystemArtifactStore(root / "platform")
    run_id = "legacy:history-test"
    run = Run(
        run_id,
        state="collected",
        started_at=datetime(2026, 10, 8, tzinfo=timezone.utc),
        environment_id="legacy-env:history-test",
    )
    environment = Environment("legacy-env:history-test", "Game.exe")
    store.register_run(run, environment=environment)
    etl_artifact = None
    if with_etl:
        etl_artifact = _put(
            store, run_id, "legacy-artifact:history-wpr", "raw_capture", "wpr",
            "application/x-etl", etl,
        )
    _put(
        store,
        run_id,
        "legacy-artifact:history-manifest",
        "manifest",
        "legacy-session",
        "application/json",
        json.dumps({"process": {"name": "Game.exe", "executable_path": "C:\\private\\Game.exe"}}).encode(),
    )
    _put(
        store,
        run_id,
        "legacy-artifact:history-wpr-quality",
        "status",
        "wpr",
        "application/json",
        json.dumps({
            "profile": "StutterLight.wprp",
            "etl_sha256": hashlib.sha256(etl).hexdigest(),
            "events_lost": 0,
            "events_lost_status": "measured_by_xperf_tracestats",
            "lost_buffers": 0,
            "lost_buffers_status": "measured_by_xperf_tracestats",
            **(quality_overrides or {}),
        }).encode(),
    )
    return store, run, etl_artifact


def _write_export(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "metadata.json").write_text(
        json.dumps({"schema_version": 1, "trace_processing_version": "1.12.10"}),
        encoding="utf-8",
    )
    for filename in _EXPORT_FILES:
        raw = b""
        (directory / filename).write_bytes(gzip.compress(raw, mtime=0) if filename.endswith(".gz") else raw)


class _Extractor:
    available = True

    def __init__(self, export: Path, status: str = "extracted") -> None:
        self.export = export
        self.status = status
        self.calls: list[tuple[Path, Path, str, threading.Event | None]] = []
        self.etl_bytes_at_launch: list[bytes] = []

    def extract(
        self,
        etl_path,
        output_directory,
        *,
        target_executable,
        cancellation_event=None,
        max_etl_bytes,
        max_output_bytes,
    ):
        etl_path = Path(etl_path)
        output_directory = Path(output_directory)
        self.calls.append((etl_path, output_directory, target_executable, cancellation_event))
        self.etl_bytes_at_launch.append(etl_path.read_bytes())
        if self.status == "extracted":
            shutil.copytree(self.export, output_directory, dirs_exist_ok=True)
            return EtwExtractionResult("extracted", str(output_directory), 0, 1.0)
        return EtwExtractionResult(self.status, str(output_directory), 42, 1.0)


def _service(
    store: FilesystemArtifactStore,
    extractor: _Extractor,
    scratch: Path,
    *,
    analysis_service: EtlAnalysisService | None = None,
    **kwargs,
):
    return EtlHistoryAnalysisService(
        store,
        extractor=extractor,
        analysis_service=analysis_service or EtlAnalysisService(store),
        scratch_parent=scratch,
        scratch_reserve_bytes=1,
        **kwargs,
    )


def test_history_reextracts_to_private_scratch_and_persists_separate_result(tmp_path: Path):
    store, run, etl = _setup_run(tmp_path)
    assert etl is not None
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    export = tmp_path / "export-fixture"
    _write_export(export)
    extractor = _Extractor(export)
    before_hash = hashlib.sha256(b"immutable trace bytes").hexdigest()
    event = threading.Event()

    outcome = _service(store, extractor, scratch).analyze(run.run_id, cancellation_event=event)

    assert outcome.status == "analyzed"
    assert outcome.artifact is not None
    with store.open(outcome.artifact) as stream:
        assert json.loads(stream.read().decode("utf-8"))["trace_loss_status"] == "verified_zero"
    assert outcome.artifact is not None and outcome.artifact.source == "perflens.etl-analysis"
    assert outcome.source_etl_sha256 == before_hash
    assert len(extractor.calls) == 1
    _etl_path, output_path, target, passed_event = extractor.calls[0]
    assert extractor.etl_bytes_at_launch == [b"immutable trace bytes"]
    assert target == "Game.exe"
    assert passed_event is event
    assert not output_path.exists()
    assert list(scratch.iterdir()) == []
    assert store.read_manifest(run.run_id).run.artifact_ids[-1] == outcome.artifact.artifact_id


@pytest.mark.parametrize(
    "quality_overrides",
    [
        {"etl_sha256": "f" * 64},
        {"etl_sha256": None},
        {"events_lost": False},
        {"events_lost": 0.0},
        {"lost_buffers": False},
        {"lost_buffers": 0.0},
    ],
)
def test_history_requires_matching_etl_hash_and_integer_loss_counters(
    tmp_path: Path,
    quality_overrides: dict[str, object],
):
    store, run, etl = _setup_run(tmp_path, quality_overrides=quality_overrides)
    assert etl is not None
    export = tmp_path / "export-fixture"
    _write_export(export)
    extractor = _Extractor(export)
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    outcome = _service(store, extractor, scratch).analyze(run.run_id)

    assert outcome.status == "analyzed"
    assert outcome.artifact is not None
    with store.open(outcome.artifact) as stream:
        assert json.loads(stream.read().decode("utf-8"))["trace_loss_status"] == "unknown"


def test_history_reuses_existing_analysis_without_extractor(tmp_path: Path):
    store, run, etl = _setup_run(tmp_path)
    assert etl is not None
    export = tmp_path / "export-fixture"
    _write_export(export)
    candidate_files = tuple((name, 0) for name in _EXPORT_FILES)
    raw_result = AnalysisResult(
        schema_version=ANALYSIS_RESULT_SCHEMA_VERSION,
        analysis_version=ANALYSIS_VERSION,
        timestamp_basis="etl_relative_ns",
        options=AnalysisOptions(),
        candidates=(AnalysisCandidate("candidate-a", 0, 10, "A", "high", ("thread_one_lcpu",)),),
        quality=AnalysisInputQuality(
            files_seen=candidate_files,
            malformed_rows=(),
            missing_files=(),
            empty_files=(),
            incomplete_files=(),
            warnings=(),
        ),
    )
    analyzer = EtlAnalysisService(store, analyzer=lambda _directory: raw_result)
    created = analyzer.analyze_export(
        run.run_id,
        etl,
        export,
        trace_processing_version="1.12.10",
        wpr_profile="StutterLight.wprp",
        trace_coverage_status="unknown",
        trace_loss_status="verified_zero",
    )
    extractor = _Extractor(export)

    loaded = _service(
        store,
        extractor,
        tmp_path / "scratch",
        analysis_service=analyzer,
    ).analyze(run.run_id)

    assert created.status == "analyzed"
    assert loaded.status == "reused"
    assert loaded.artifact == created.artifact
    assert created.candidates[0].analyzer_confidence == "high"
    assert created.candidates[0].product_confidence == "unknown"
    assert loaded.candidates[0].analyzer_confidence == "high"
    assert loaded.candidates[0].product_confidence == "unknown"
    assert extractor.calls == []


def test_history_reports_missing_etl_and_does_not_launch(tmp_path: Path):
    store, run, _etl = _setup_run(tmp_path, with_etl=False)
    extractor = _Extractor(tmp_path / "unused")

    outcome = _service(store, extractor, tmp_path / "scratch").analyze(run.run_id)

    assert outcome.status == "unavailable"
    assert outcome.reason_code == "source_etl_unavailable"
    assert extractor.calls == []


def test_history_rejects_oversized_etl_before_copy_or_launch(tmp_path: Path):
    store, run, etl = _setup_run(tmp_path, etl=b"0123456789")
    assert etl is not None
    export = tmp_path / "export-fixture"
    _write_export(export)
    extractor = _Extractor(export)

    outcome = _service(store, extractor, tmp_path / "scratch", max_etl_bytes=4).analyze(run.run_id)

    assert outcome.status == "resource_rejected"
    assert outcome.reason_code == "etl_size_limit"
    assert extractor.calls == []


def test_history_cancellation_is_forwarded_and_cleans_private_scratch(tmp_path: Path):
    store, run, _etl = _setup_run(tmp_path)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    export = tmp_path / "export-fixture"
    _write_export(export)
    extractor = _Extractor(export, status="cancelled")
    event = threading.Event()

    outcome = _service(store, extractor, scratch).analyze(run.run_id, cancellation_event=event)

    assert outcome.status == "skipped"
    assert outcome.reason_code == "history_cancelled"
    assert extractor.calls[0][3] is event
    assert not extractor.calls[0][0].exists()
    assert list(scratch.iterdir()) == []


def test_history_cancellation_before_work_does_not_open_or_launch(tmp_path: Path):
    store, run, _etl = _setup_run(tmp_path)
    extractor = _Extractor(tmp_path / "unused")
    event = threading.Event()
    event.set()

    outcome = _service(store, extractor, tmp_path / "scratch").analyze(run.run_id, cancellation_event=event)

    assert outcome.status == "skipped"
    assert outcome.reason_code == "history_cancelled"
    assert extractor.calls == []


def test_history_will_not_launch_when_store_artifact_integrity_fails(tmp_path: Path):
    store, run, etl = _setup_run(tmp_path)
    assert etl is not None
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    artifact_path = store._artifact_path(etl)
    artifact_path.write_bytes(b"tampered")
    export = tmp_path / "export-fixture"
    _write_export(export)
    extractor = _Extractor(export)

    outcome = _service(store, extractor, scratch).analyze(run.run_id)

    assert outcome.status == "failed"
    assert outcome.reason_code == "source_etl_integrity_mismatch"
    assert extractor.calls == []
