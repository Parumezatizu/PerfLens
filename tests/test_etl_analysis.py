from __future__ import annotations

import gzip
import hashlib
import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from perflens.artifact_store import FilesystemArtifactStore
from perflens.domain import Artifact, Run
from perflens.etl_analysis import (
    ETL_ANALYSIS_FORMAT,
    ETL_ANALYSIS_SCHEMA_VERSION,
    EtlAnalysisCandidate,
    EtlAnalysisLimits,
    EtlAnalysisService,
    _artifact_for_payload,
    _decode_artifact,
)
from perflens.etl_analysis_core import (
    ANALYSIS_RESULT_SCHEMA_VERSION,
    ANALYSIS_VERSION,
    AnalysisCandidate,
    AnalysisInputQuality,
    AnalysisOptions,
    AnalysisResult,
)


JSONL_FILES = (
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


def _raw_export(
    root: Path,
    *,
    omit: tuple[str, ...] = (),
    empty: tuple[str, ...] = (),
    metadata: dict | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if metadata is None:
        metadata = {
            "schema_version": 1,
            "target_executable": "game.exe",
            "private_path": "/secret/source.etl",
            "counters": {
                "contextSwitchParseFailures": 0,
                "readyThreadParseFailures": 0,
            },
        }
    (root / "metadata.json").write_text(
        json.dumps(metadata),
        encoding="utf-8",
    )
    for filename in JSONL_FILES:
        if filename in omit:
            continue
        content = b"" if filename in empty else b'{"timestamp_rel_ns":1,"path":"/secret/raw-row"}\n'
        if filename.endswith(".gz"):
            content = gzip.compress(content, mtime=0)
        (root / filename).write_bytes(content)
    (root / "ignored-secret.txt").write_text("UNBOUNDED-SECRET-FILE", encoding="utf-8")
    return root


def _run_store(root: Path) -> tuple[FilesystemArtifactStore, Run, Artifact]:
    store = FilesystemArtifactStore(root / "store")
    run = Run(
        "run:etl-analysis-test",
        state="collected",
        started_at=datetime(2026, 10, 8, tzinfo=timezone.utc),
    )
    source = Artifact(
        artifact_id="artifact:etl-source",
        run_id=run.run_id,
        role="raw_capture",
        source="wpr",
        uri="artifacts/" + hashlib.sha256(b"artifact:etl-source").hexdigest() + ".bin",
        content_type="application/x-etl",
        producer="WprMemoryCollector",
        schema_version="1",
    )
    store.register_run(run)
    source = store.put(source, _bytesio(b"immutable-etl-source"))
    return store, run, source


def _bytesio(value: bytes):
    from io import BytesIO

    return BytesIO(value)


def _result(
    category: str = "unknown",
    evidence: tuple[str, ...] = (),
    *,
    confidence: str = "medium",
    incomplete_files: tuple[str, ...] = (),
    warnings: tuple[str, ...] = ("private path /secret/warning",),
    schema_version: int = ANALYSIS_RESULT_SCHEMA_VERSION,
    timestamp_basis: str = "etl_relative_ns",
) -> AnalysisResult:
    names = ("metadata.json", *JSONL_FILES)
    return AnalysisResult(
        schema_version=schema_version,
        analysis_version=ANALYSIS_VERSION,
        timestamp_basis=timestamp_basis,
        options=AnalysisOptions(),
        candidates=(AnalysisCandidate("E000001", 100, 200, category, confidence, evidence),),
        quality=AnalysisInputQuality(
            files_seen=tuple((name, 1) for name in names if name != "metadata.json"),
            malformed_rows=(),
            missing_files=(),
            empty_files=(),
            incomplete_files=incomplete_files,
            warnings=warnings,
        ),
    )


def _service(store: FilesystemArtifactStore, result: AnalysisResult | None = None, *, limits=None, calls=None):
    def analyzer(_raw_directory):
        if calls is not None:
            calls.append("called")
        return result or _result()

    return EtlAnalysisService(store, limits=limits, analyzer=analyzer)


def _tree_hash(root: Path) -> dict[str, str]:
    return {
        item.name: hashlib.sha256(item.read_bytes()).hexdigest()
        for item in root.iterdir()
        if item.is_file()
    }


def _raw_fingerprint(root: Path) -> str:
    digest = hashlib.sha256()
    for filename in ("metadata.json", *JSONL_FILES):
        path = root / filename
        if not path.exists():
            digest.update(f"{filename}\0missing\0".encode("ascii"))
            continue
        data = path.read_bytes()
        if filename != "metadata.json" and filename.endswith(".gz"):
            data = gzip.decompress(data)
        content_digest = hashlib.sha256(data).hexdigest()
        digest.update(filename.encode("ascii") + b"\0" + content_digest.encode("ascii") + b"\0")
    return digest.hexdigest()


def _analyze(
    tmp_path: Path,
    category: str,
    evidence: tuple[str, ...],
    *,
    analyzer_confidence: str = "medium",
    incomplete_files: tuple[str, ...] = (),
    coverage="unknown",
    loss="unknown",
    omit=(),
    empty=(),
):
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(tmp_path / "raw", omit=omit, empty=empty)
    outcome = _service(
        store,
        _result(category, evidence, confidence=analyzer_confidence, incomplete_files=incomplete_files),
    ).analyze_export(
        run.run_id,
        source,
        raw,
        trace_processing_version="1.2.3",
        wpr_profile="StutterLight.wprp",
        trace_coverage_status=coverage,
        trace_loss_status=loss,
    )
    return store, run, source, raw, outcome


def test_candidate_dto_keeps_existing_positional_constructor_compatible():
    candidate = EtlAnalysisCandidate(
        "E000001",
        100,
        200,
        "A",
        "unknown",
        "high",
        ("thread_one_lcpu",),
        (),
    )

    assert candidate.confidence == candidate.analyzer_confidence == "high"
    assert candidate.product_confidence == "unknown"


@pytest.mark.parametrize("corruption", ("omit_dpc_quality", "mark_dpc_missing"))
def test_v3_cache_rejects_g_when_dpc_quality_is_not_complete(
    tmp_path: Path,
    corruption: str,
):
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(tmp_path / "raw")
    outcome = _service(
        store,
        _result("G", ("dpc_isr", "cpu_idle_spike"), confidence="high"),
    ).analyze_export(
        run.run_id,
        source,
        raw,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    )
    assert outcome.artifact is not None

    with store.open(outcome.artifact) as stream:
        payload = json.loads(stream.read().decode("ascii"))
    quality = payload["input_quality"]
    if corruption == "omit_dpc_quality":
        payload["input_quality"] = [
            item for item in quality if item["filename"] != "dpc_isr.jsonl.gz"
        ]
    else:
        dpc = next(item for item in quality if item["filename"] == "dpc_isr.jsonl.gz")
        dpc["status"] = "missing"
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
    malformed = store.put(
        _artifact_for_payload(run.run_id, encoded),
        _bytesio(encoded),
    )

    assert _decode_artifact(store, malformed, store.read_manifest(run.run_id)) is None


def test_persists_separate_deterministic_artifact_and_reuses_exact_export(tmp_path: Path):
    store, run, source = _run_store(tmp_path)
    prior_analysis_bytes = b'{"source":"existing-presentmon-analysis"}'
    prior_analysis = Artifact(
        artifact_id="artifact:presentmon-analysis",
        run_id=run.run_id,
        role="analysis",
        source="perflens",
        uri="artifacts/" + hashlib.sha256(b"artifact:presentmon-analysis").hexdigest() + ".bin",
        content_type="application/json",
        producer="PerfLens",
        schema_version="1",
    )
    prior_analysis = store.put(prior_analysis, _bytesio(prior_analysis_bytes))
    raw = _raw_export(tmp_path / "raw")
    before = _tree_hash(raw)
    calls: list[str] = []
    service = _service(store, _result(), calls=calls)

    first = service.analyze_export(run.run_id, source, raw)
    second = service.analyze_export(run.run_id, source, raw)

    assert first.status == "analyzed"
    assert second.status == "reused"
    assert first.artifact == second.artifact
    assert first.artifact is not None
    assert first.artifact.source == ETL_ANALYSIS_FORMAT
    assert first.artifact.role == "analysis"
    assert first.artifact.artifact_id in first.manifest.run.artifact_ids
    assert calls == ["called"]
    assert _tree_hash(raw) == before
    with store.open(source) as stream:
        assert hashlib.sha256(stream.read()).hexdigest() == source.sha256
    with store.open(prior_analysis) as stream:
        assert stream.read() == prior_analysis_bytes
    assert service.load_existing(run.run_id) == second
    assert second.candidates[0].analyzer_confidence == "medium"
    assert second.candidates[0].product_confidence == "unknown"


def test_previous_product_schema_is_not_reused_and_reanalysis_preserves_history(tmp_path: Path):
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(tmp_path / "raw")
    initial = _service(store, _result()).analyze_export(
        run.run_id,
        source,
        raw,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    )
    assert initial.status == "analyzed"
    assert initial.artifact is not None
    with store.open(initial.artifact) as stream:
        old_payload = json.loads(stream.read().decode("ascii"))

    old_run = Run(
        "run:etl-analysis-old-schema",
        state="collected",
        started_at=datetime(2026, 10, 9, tzinfo=timezone.utc),
    )
    store.register_run(old_run)
    old_source = Artifact(
        artifact_id="artifact:etl-source-old-schema",
        run_id=old_run.run_id,
        role="raw_capture",
        source="wpr",
        uri="artifacts/" + hashlib.sha256(b"artifact:etl-source-old-schema").hexdigest() + ".bin",
        content_type="application/x-etl",
        producer="WprMemoryCollector",
        schema_version="1",
    )
    old_source = store.put(old_source, _bytesio(b"immutable-etl-source"))
    old_payload["schema_version"] = "2"
    old_payload["producer"] = "perflens-etl-analysis-v2"
    old_payload.pop("product_confidence", None)
    old_payload["run_id"] = old_run.run_id
    old_payload["source_etl"] = {
        "artifact_id": old_source.artifact_id,
        "sha256": old_source.sha256,
    }
    previous = Artifact(
        artifact_id="artifact:old-etl-analysis-schema",
        run_id=old_run.run_id,
        role="analysis",
        source=ETL_ANALYSIS_FORMAT,
        uri="artifacts/" + hashlib.sha256(b"artifact:old-etl-analysis-schema").hexdigest() + ".bin",
        content_type="application/json",
        producer="perflens-etl-analysis-v2",
        schema_version="2",
    )
    previous = store.put(previous, _bytesio(json.dumps(old_payload).encode("ascii")))
    calls: list[str] = []
    service = _service(
        store,
        _result("G", ("dpc_isr", "cpu_idle_spike"), confidence="high"),
        calls=calls,
    )
    assert service.load_existing(old_run.run_id) is None

    outcome = service.analyze_export(
        old_run.run_id,
        old_source,
        raw,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    )

    assert outcome.status == "analyzed"
    assert outcome.artifact is not None
    assert outcome.manifest is not None
    assert outcome.artifact.schema_version == ETL_ANALYSIS_SCHEMA_VERSION == "3"
    assert outcome.artifact.artifact_id != previous.artifact_id
    assert previous.artifact_id in outcome.manifest.run.artifact_ids
    assert outcome.candidates[0].confidence == "high"
    assert outcome.candidates[0].product_confidence == "high"
    reused = service.analyze_export(
        old_run.run_id,
        old_source,
        raw,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    )
    assert reused.status == "reused"
    assert reused.candidates[0].product_confidence == "high"
    assert calls == ["called"]


def test_source_identity_must_match_registered_raw_etl(tmp_path: Path):
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(tmp_path / "raw")
    calls: list[str] = []
    mismatch = replace(source, sha256="f" * 64)

    outcome = _service(store, calls=calls).analyze_export(run.run_id, mismatch, raw)

    assert outcome.status == "unavailable"
    assert outcome.reason_code == "source_etl_not_registered"
    assert calls == []


def test_payload_omits_paths_rows_warnings_and_unknown_free_text(tmp_path: Path):
    store, run, source, raw, outcome = _analyze(
        tmp_path,
        "A",
        ("thread_one_lcpu", "ready_latency", "raw:/private/path", "flush_io"),
        coverage="complete",
        loss="verified_zero",
    )
    assert outcome.artifact is not None
    with store.open(outcome.artifact) as stream:
        payload = stream.read().decode("ascii")

    assert "/secret" not in payload
    assert "raw-row" not in payload
    assert "UNBOUNDED-SECRET-FILE" not in payload
    assert "private path" not in payload
    parsed = json.loads(payload)
    assert parsed["timestamp_basis"] == "etl_relative_ns"
    assert parsed["raw_export_schema_version"] == 1
    assert parsed["source_etl"] == {"artifact_id": source.artifact_id, "sha256": source.sha256}
    assert parsed["candidates"][0]["evidence_codes"] == ["flush_io", "ready_latency", "thread_one_lcpu"]


def test_a_and_f_are_withheld_when_trace_coverage_or_loss_is_unverified(tmp_path: Path):
    _store, _run, _source, _raw, a_coverage = _analyze(
        tmp_path / "a", "A", ("thread_one_lcpu", "ready_latency"), coverage="unknown", loss="verified_zero"
    )
    assert a_coverage.candidates[0].category == "unknown"
    assert a_coverage.candidates[0].withheld[0].reason_code == "coverage_unverified"

    _store, _run, _source, _raw, f_loss = _analyze(
        tmp_path / "f", "F", ("cpu_idle_spike",), coverage="complete", loss="unknown"
    )
    assert f_loss.candidates[0].category == "unknown"
    assert f_loss.candidates[0].withheld[0].reason_code == "loss_unverified"


def test_detected_trace_loss_is_reported_separately_from_unverified_loss(tmp_path: Path):
    _store, _run, _source, _raw, outcome = _analyze(
        tmp_path,
        "A",
        ("thread_one_lcpu", "ready_latency"),
        coverage="complete",
        loss="loss_detected",
    )

    assert "loss_detected" in outcome.limitation_codes
    assert "loss_unverified" not in outcome.limitation_codes
    assert outcome.candidates[0].category == "unknown"
    assert outcome.candidates[0].withheld[0].reason_code == "loss_detected"


def test_a_and_f_require_complete_nonempty_negative_evidence_inputs(tmp_path: Path):
    _store, _run, _source, _raw, a = _analyze(
        tmp_path,
        "A",
        ("thread_one_lcpu", "ready_latency"),
        coverage="complete",
        loss="verified_zero",
        empty=("dpc_isr.jsonl.gz",),
    )
    assert a.candidates[0].category == "unknown"
    assert a.candidates[0].withheld[0].reason_code == "negative_evidence_incomplete"
    quality = {item.filename: item.status for item in a.input_quality}
    assert quality["dpc_isr.jsonl.gz"] == "empty"


def test_a_can_use_complete_nonempty_ready_input_as_negative_evidence(tmp_path: Path):
    _store, _run, _source, _raw, outcome = _analyze(
        tmp_path,
        "A",
        ("thread_one_lcpu",),
        analyzer_confidence="high",
        coverage="complete",
        loss="verified_zero",
    )
    assert outcome.candidates[0].category == "A"
    assert outcome.candidates[0].withheld == ()
    assert outcome.candidates[0].analyzer_confidence == "high"
    assert outcome.candidates[0].product_confidence == "high"


def test_original_unknown_category_never_has_high_product_confidence(tmp_path: Path):
    _store, _run, _source, _raw, outcome = _analyze(
        tmp_path,
        "unknown",
        ("game_cpu_drop",),
        analyzer_confidence="high",
        coverage="complete",
        loss="verified_zero",
    )

    candidate = outcome.candidates[0]
    assert candidate.analyzer_category == "unknown"
    assert candidate.category == "unknown"
    assert candidate.analyzer_confidence == "high"
    assert candidate.product_confidence == "unknown"


def test_partially_withheld_mixed_classification_caps_product_confidence(tmp_path: Path):
    store, run, _source, _raw, outcome = _analyze(
        tmp_path,
        "mixed:A+G",
        ("thread_one_lcpu", "dpc_isr", "cpu_idle_spike"),
        analyzer_confidence="high",
        incomplete_files=("dpc_isr.jsonl.gz",),
        coverage="complete",
        loss="verified_zero",
    )

    candidate = outcome.candidates[0]
    assert candidate.analyzer_category == "mixed:A+G"
    assert candidate.category == "G"
    assert candidate.analyzer_confidence == "high"
    assert candidate.product_confidence == "medium"
    assert [(item.category, item.reason_code) for item in candidate.withheld] == [
        ("A", "negative_evidence_incomplete")
    ]
    assert candidate.evidence_codes == ("cpu_idle_spike", "dpc_isr", "thread_one_lcpu")
    assert outcome.artifact is not None
    assert outcome.run_id is not None
    with store.open(outcome.artifact) as stream:
        candidate_payload = json.loads(stream.read().decode("ascii"))["candidates"][0]
    assert candidate_payload["confidence"] == "high"
    assert candidate_payload["product_confidence"] == "medium"
    reused = EtlAnalysisService(store).load_existing(outcome.run_id)
    assert reused is not None
    assert reused.candidates[0].analyzer_confidence == "high"
    assert reused.candidates[0].product_confidence == "medium"


def test_extractor_parse_failures_make_related_inputs_incomplete_and_are_persisted_safely(tmp_path: Path):
    metadata = {
        "schema_version": 1,
        "target_executable": "game.exe",
        "private_path": "/secret/metadata.etl",
        "counters": {"contextSwitchParseFailures": 2, "readyThreadParseFailures": 0},
    }
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(tmp_path / "raw", metadata=metadata)
    outcome = _service(store, _result("A", ("thread_one_lcpu", "ready_latency"))).analyze_export(
        run.run_id,
        source,
        raw,
        trace_coverage_status="complete",
        trace_loss_status="verified_zero",
    )

    quality = {item.filename: item for item in outcome.input_quality}
    assert quality["system_cpu_bins.jsonl.gz"].status == "incomplete"
    assert quality["cpu_scheduling.jsonl.gz"].status == "incomplete"
    assert quality["ready_threads.jsonl.gz"].status == "available"
    assert quality["system_cpu_bins.jsonl.gz"].parse_failure_code == "context_switch_parse_failures"
    assert quality["system_cpu_bins.jsonl.gz"].parse_failure_count == 2
    assert quality["ready_threads.jsonl.gz"].parse_failure_count == 0
    assert outcome.candidates[0].category == "unknown"
    assert outcome.candidates[0].withheld[0].reason_code == "negative_evidence_incomplete"

    assert outcome.artifact is not None
    with store.open(outcome.artifact) as stream:
        payload = stream.read().decode("ascii")
    assert "/secret" not in payload
    parsed = json.loads(payload)
    persisted = {item["filename"]: item for item in parsed["input_quality"]}
    assert persisted["cpu_scheduling.jsonl.gz"]["parse_failure_code"] == "context_switch_parse_failures"
    assert persisted["cpu_scheduling.jsonl.gz"]["parse_failure_count"] == 2


def test_missing_or_invalid_extractor_parse_counters_withhold_b_and_negative_evidence(tmp_path: Path):
    metadata = {
        "schema_version": 1,
        "target_executable": "game.exe",
        "counters": {"contextSwitchParseFailures": 0},
    }
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(tmp_path / "raw", metadata=metadata)
    outcome = _service(store, _result("B", ("ready_latency",))).analyze_export(
        run.run_id, source, raw
    )

    quality = {item.filename: item for item in outcome.input_quality}
    ready = quality["ready_threads.jsonl.gz"]
    assert ready.status == "incomplete"
    assert ready.parse_failure_code == "ready_thread_parse_failures"
    assert ready.parse_failure_count is None
    assert outcome.candidates[0].category == "unknown"
    assert outcome.candidates[0].withheld[0].reason_code == "required_input_incomplete"


@pytest.mark.parametrize(
    ("category", "evidence", "metadata"),
    [
        (
            "C",
            ("flush_io", "game_cpu_drop"),
            {"contextSwitchParseFailures": 1, "readyThreadParseFailures": 0},
        ),
        (
            "G",
            ("dpc_isr", "cpu_idle_spike"),
            {"readyThreadParseFailures": 0},
        ),
        (
            "D",
            ("pagefile_fault", "ready_latency"),
            {"contextSwitchParseFailures": 0},
        ),
    ],
)
def test_positive_evidence_gates_reject_evidence_from_incomplete_source_files(
    tmp_path: Path, category: str, evidence: tuple[str, ...], metadata: dict
):
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(
        tmp_path / "raw",
        metadata={
            "schema_version": 1,
            "target_executable": "game.exe",
            "counters": metadata,
        },
    )
    outcome = _service(store, _result(category, evidence)).analyze_export(run.run_id, source, raw)

    assert outcome.candidates[0].category == "unknown"
    assert outcome.candidates[0].withheld[0].reason_code == "required_input_incomplete"


@pytest.mark.parametrize(
    "result",
    [
        _result("C", ("flush_io", "game_cpu_drop"), schema_version=ANALYSIS_RESULT_SCHEMA_VERSION + 1),
        _result("C", ("flush_io", "game_cpu_drop"), timestamp_basis="wall_clock_utc"),
        _result("C", ("flush_io", "game_cpu_drop"), schema_version=True),
    ],
)
def test_rejects_unsupported_analysis_result_schema_or_time_basis(tmp_path: Path, result: AnalysisResult):
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(tmp_path / "raw")

    outcome = _service(store, result).analyze_export(run.run_id, source, raw)

    assert outcome.status == "failed"
    assert outcome.reason_code == "unsupported_analyzer_result"
    assert outcome.artifact is None
    assert EtlAnalysisService(store).load_existing(run.run_id) is None


def test_analyzer_receives_the_bounded_scanned_snapshot_if_source_changes_after_scan(tmp_path: Path):
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(tmp_path / "raw")
    original = (raw / "processes.jsonl").read_bytes()
    expected_fingerprint = _raw_fingerprint(raw)
    seen: dict[str, object] = {}

    def mutating_analyzer(snapshot_directory: str | Path):
        snapshot = Path(snapshot_directory)
        seen["snapshot"] = snapshot
        seen["snapshot_parent"] = snapshot.parent
        (raw / "processes.jsonl").write_bytes(b'{"timestamp_rel_ns":999,"changed":true}\n')
        seen["snapshot_bytes_after_source_mutation"] = (snapshot / "processes.jsonl").read_bytes()
        return _result("C", ("flush_io", "game_cpu_drop"))

    outcome = EtlAnalysisService(store, analyzer=mutating_analyzer).analyze_export(
        run.run_id, source, raw
    )

    assert outcome.status == "analyzed"
    assert seen["snapshot_bytes_after_source_mutation"] == original
    assert (raw / "processes.jsonl").read_bytes() != original
    assert not Path(seen["snapshot"]).exists()
    assert outcome.artifact is not None
    with store.open(outcome.artifact) as stream:
        payload = json.load(stream)
    assert payload["raw_export_fingerprint"] == expected_fingerprint


@pytest.mark.parametrize(
    ("analyzer_category", "evidence", "expected"),
    [
        ("C", ("flush_io", "game_cpu_drop"), "C"),
        ("D", ("pagefile_fault", "ready_latency"), "D"),
        ("G", ("dpc_isr", "cpu_idle_spike"), "G"),
        ("mixed:A+C", ("thread_one_lcpu", "ready_latency", "flush_io", "game_cpu_drop"), "C"),
    ],
)
def test_positive_category_gates_and_mixed_component_gating(tmp_path: Path, analyzer_category, evidence, expected):
    coverage = "unknown"
    loss = "verified_zero" if analyzer_category.startswith("mixed:") else "unknown"
    _store, _run, _source, _raw, outcome = _analyze(
        tmp_path, analyzer_category, evidence, coverage=coverage, loss=loss
    )
    candidate = outcome.candidates[0]
    assert candidate.category == expected
    assert candidate.start_rel_ns == 100
    assert candidate.stop_rel_ns == 200
    assert candidate.candidate_id == "E000001"
    assert candidate.evidence_codes == tuple(sorted(evidence))
    if analyzer_category.startswith("mixed:"):
        assert [(item.category, item.reason_code) for item in candidate.withheld] == [("A", "coverage_unverified")]


def test_e_is_always_withheld_and_unsupported_evidence_stays_unknown(tmp_path: Path):
    _store, _run, _source, _raw, e_result = _analyze(tmp_path / "e", "E", ("disk_io", "game_cpu_drop"))
    assert e_result.candidates[0].category == "unknown"
    assert e_result.candidates[0].withheld[0].reason_code == "title_specific_rule"

    _store, _run, _source, _raw, c_result = _analyze(tmp_path / "c", "C", ("disk_io", "game_cpu_drop"))
    assert c_result.candidates[0].category == "unknown"
    assert c_result.candidates[0].withheld[0].reason_code == "category_evidence_missing"


def test_b_requires_ready_latency_and_complete_nonempty_required_inputs(tmp_path: Path):
    _store, _run, _source, _raw, missing_ready = _analyze(
        tmp_path / "missing-ready", "B", ("ready_latency",), omit=("ready_threads.jsonl.gz",)
    )
    assert missing_ready.candidates[0].category == "unknown"
    assert missing_ready.candidates[0].withheld[0].reason_code == "required_input_incomplete"

    _store, _run, _source, _raw, missing_code = _analyze(
        tmp_path / "missing-code", "B", ("game_cpu_drop",)
    )
    assert missing_code.candidates[0].category == "unknown"
    assert missing_code.candidates[0].withheld[0].reason_code == "category_evidence_missing"


def _limits_for_raw(raw: Path, **overrides) -> EtlAnalysisLimits:
    sizes = []
    expanded = []
    row_count = 0
    max_line = 0
    total = 0
    metadata_size = (raw / "metadata.json").stat().st_size
    for filename in JSONL_FILES:
        content = (raw / filename).read_bytes()
        sizes.append(len(content))
        if filename.endswith(".gz"):
            decoded = gzip.decompress(content)
        else:
            decoded = content
        expanded.append(len(decoded))
        total += len(decoded)
        row_count += decoded.count(b"\n") + (bool(decoded and not decoded.endswith(b"\n")))
        max_line = max(max_line, *(len(line) for line in decoded.splitlines()))
    values = {
        "max_compressed_file_bytes": max(sizes),
        "max_decompressed_file_bytes": max(expanded),
        "max_total_decompressed_bytes": total,
        "max_total_rows": row_count,
        "max_line_bytes": max(1, max_line),
        "max_metadata_bytes": metadata_size,
    }
    values.update(overrides)
    return EtlAnalysisLimits(**values)


def test_resource_scan_accepts_exact_limits_and_rejects_each_limit_before_analyzer(tmp_path: Path):
    store, run, source = _run_store(tmp_path / "exact")
    raw = _raw_export(tmp_path / "exact" / "raw")
    calls: list[str] = []
    exact = _service(store, _result(), limits=_limits_for_raw(raw), calls=calls)
    accepted = exact.analyze_export(run.run_id, source, raw)
    assert accepted.status == "analyzed"
    assert calls == ["called"]

    limit_cases = (
        ("max_compressed_file_bytes", "compressed_file_limit"),
        ("max_decompressed_file_bytes", "decompressed_file_limit"),
        ("max_total_decompressed_bytes", "decompressed_total_limit"),
        ("max_total_rows", "row_limit"),
        ("max_line_bytes", "line_length_limit"),
        ("max_metadata_bytes", "metadata_size_limit"),
    )
    for index, (field, reason) in enumerate(limit_cases):
        case_root = tmp_path / f"over-{index}"
        case_store, case_run, case_source = _run_store(case_root)
        case_raw = _raw_export(case_root / "raw")
        exact_values = _limits_for_raw(case_raw)
        changed = {name: getattr(exact_values, name) for name in exact_values.__dataclass_fields__}
        changed[field] = max(1, changed[field] - 1)
        case_calls: list[str] = []
        service = _service(
            case_store, _result(), limits=EtlAnalysisLimits(**changed), calls=case_calls
        )
        rejected = service.analyze_export(case_run.run_id, case_source, case_raw)
        assert rejected.status == "resource_rejected"
        assert rejected.reason_code == reason
        assert case_calls == []


def test_default_row_limit_rejects_over_25000_rows_before_analyzer(tmp_path: Path):
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(tmp_path / "raw")
    with gzip.open(raw / "ready_threads.jsonl.gz", "wt", encoding="utf-8") as stream:
        for index in range(25_000):
            stream.write(json.dumps({"timestamp_rel_ns": index, "thread_id": 7}) + "\n")
    calls: list[str] = []

    outcome = _service(store, limits=EtlAnalysisLimits(), calls=calls).analyze_export(
        run.run_id, source, raw
    )

    assert outcome.status == "resource_rejected"
    assert outcome.reason_code == "row_limit"
    assert calls == []


def test_default_total_decompressed_limit_rejects_over_64_mib_before_analyzer(tmp_path: Path):
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(tmp_path / "raw")
    line = b"x" * 200_000 + b"\n"
    # Each file is ~21.4 MiB, each line is below 256 KiB, and the combined
    # input is just over 64 MiB while staying below the 25,000-row limit.
    for filename in (
        "system_cpu_bins.jsonl.gz",
        "cpu_scheduling.jsonl.gz",
        "ready_threads.jsonl.gz",
    ):
        with gzip.open(raw / filename, "wb") as stream:
            for _ in range(112):
                stream.write(line)
    calls: list[str] = []

    outcome = _service(store, limits=EtlAnalysisLimits(), calls=calls).analyze_export(
        run.run_id, source, raw
    )

    assert outcome.status == "resource_rejected"
    assert outcome.reason_code == "decompressed_total_limit"
    assert calls == []


def test_gzip_corruption_and_symlinks_are_rejected_before_analyzer(tmp_path: Path):
    store, run, source = _run_store(tmp_path)
    raw = _raw_export(tmp_path / "raw")
    with (raw / "disk_io.jsonl.gz").open("ab") as stream:
        stream.write(b"trailing-corruption")
    calls: list[str] = []
    corrupted = _service(store, calls=calls).analyze_export(run.run_id, source, raw)
    assert corrupted.status == "resource_rejected"
    assert corrupted.reason_code == "gzip_integrity_error"
    assert calls == []

    symlink_root = tmp_path / "symlink-case"
    symlink_store, symlink_run, symlink_source = _run_store(symlink_root)
    symlink_raw = _raw_export(symlink_root / "raw")
    (symlink_raw / "threads.jsonl.gz").unlink()
    (symlink_raw / "threads.jsonl.gz").symlink_to(symlink_raw / "disk_io.jsonl.gz")
    symlink_calls: list[str] = []
    symlinked = _service(symlink_store, calls=symlink_calls).analyze_export(
        symlink_run.run_id, symlink_source, symlink_raw
    )
    assert symlinked.status == "resource_rejected"
    assert symlinked.reason_code == "unsafe_file_type"
    assert symlink_calls == []


def test_load_existing_rejects_corrupted_artifact_after_store_integrity_check(tmp_path: Path):
    store, run, source, _raw, outcome = _analyze(
        tmp_path, "G", ("dpc_isr", "game_cpu_drop")
    )
    assert outcome.artifact is not None
    loaded = EtlAnalysisService(store).load_existing(run.run_id)
    assert loaded is not None
    assert loaded.source_etl_artifact_id == source.artifact_id
    assert loaded.artifact == outcome.artifact

    run_hash = hashlib.sha256(run.run_id.encode("utf-8")).hexdigest()
    path = store.root / "runs" / run_hash / outcome.artifact.uri
    path.write_bytes(b"corrupted")
    assert EtlAnalysisService(store).load_existing(run.run_id) is None
