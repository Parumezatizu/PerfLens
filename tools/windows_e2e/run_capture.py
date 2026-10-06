#!/usr/bin/env python3
"""Run a real DXGI swap-chain → PresentMon → PerfLens → WPR smoke test.

This script is intentionally self-contained and uses only PerfLens plus the
Python standard library. It is launched in the logged-on Windows desktop by
RUN_TEST.cmd; its JSON/text artifacts are written below the requested output.
"""

from __future__ import annotations

import argparse
import atexit
import csv
import ctypes
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class _FileTime(ctypes.Structure):
    _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]


class _ProcessMemoryCountersEx(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("PageFaultCount", ctypes.c_uint32),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


def _process_sample(pid: int) -> dict[str, int] | None:
    if os.name != "nt":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.GetProcessTimes.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(_FileTime), ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime), ctypes.POINTER(_FileTime),
    ]
    kernel32.GetProcessTimes.restype = ctypes.c_int
    kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.GetExitCodeProcess.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    handle = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)  # QUERY_LIMITED_INFORMATION | VM_READ
    if not handle:
        return None
    try:
        exit_code = ctypes.c_uint32()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) or exit_code.value != 259:
            return None
        created, exited, kernel, user = _FileTime(), _FileTime(), _FileTime(), _FileTime()
        if not kernel32.GetProcessTimes(
            handle, ctypes.byref(created), ctypes.byref(exited),
            ctypes.byref(kernel), ctypes.byref(user),
        ):
            return None
        memory = _ProcessMemoryCountersEx()
        memory.cb = ctypes.sizeof(memory)
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.cb):
            return None
        cpu_100ns = ((int(kernel.high) << 32) | int(kernel.low)) + ((int(user.high) << 32) | int(user.low))
        return {
            "creation_filetime": (int(created.high) << 32) | int(created.low),
            "cpu_100ns": cpu_100ns,
            "working_set_bytes": int(memory.WorkingSetSize),
            "private_bytes": int(memory.PrivateUsage),
        }
    finally:
        kernel32.CloseHandle(handle)


def _process_session_id(pid: int) -> int | None:
    if os.name != "nt":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    session_id = ctypes.c_uint32()
    kernel32.ProcessIdToSessionId.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.ProcessIdToSessionId.restype = ctypes.c_int
    if not kernel32.ProcessIdToSessionId(pid, ctypes.byref(session_id)):
        return None
    return int(session_id.value)


def _qpc_now() -> tuple[int, int]:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    counter = ctypes.c_longlong()
    frequency = ctypes.c_longlong()
    if not kernel32.QueryPerformanceCounter(ctypes.byref(counter)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not kernel32.QueryPerformanceFrequency(ctypes.byref(frequency)):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(counter.value), int(frequency.value)


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _wait_for(path: Path, process: subprocess.Popen[bytes], timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file():
            return
        if process.poll() is not None:
            raise RuntimeError(f"DXGI workload exited early with code {process.returncode}")
        time.sleep(0.05)
    raise TimeoutError(f"Timed out waiting for {path.name}")


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _raw_matches(path: Path, candidates: tuple[Any, ...], expected_pid: int) -> tuple[int, list[dict[str, Any]]]:
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
    indexes = [{(key or "").strip().casefold(): value for key, value in row.items()} for row in rows]
    matches: list[dict[str, Any]] = []
    for candidate in candidates:
        found = None
        for index, row in enumerate(indexes, start=1):
            try:
                pid = int(row.get("processid", ""))
                qpc = int(row.get("cpustartqpc", ""))
                frame_time = float(row.get("frametime", row.get("msbetweenpresents", "")))
            except (TypeError, ValueError, OverflowError):
                continue
            if pid == expected_pid and qpc == candidate.qpc_ticks and abs(frame_time - candidate.frame_time_ms) <= 0.001:
                found = {"raw_data_row": index, "process_id": pid, "qpc_ticks": qpc, "frame_time_ms": frame_time}
                break
        matches.append({
            "candidate_sequence": candidate.sequence,
            "candidate_frame_index": candidate.frame_index,
            "matched": found is not None,
            "raw_row": found,
        })
    return len(rows), matches


def _post_failure_etw_report(
    session_paths: Any,
    test_root: Path,
    wpr_quality: dict[str, Any],
    clock_document: dict[str, Any],
    extractor: Path,
    target_executable: str,
) -> dict[str, Any]:
    """Report same-Run ETW work when empty PresentMon CSV prevents SessionResult."""

    from perflens.clock_sync import ClockAnchor, fit_qpc_utc_alignment
    from perflens.etw_correlation import (
        EtwNormalizer,
        TraceProcessingAdapter,
        correlate_stutter_candidates,
        iter_normalized_records,
    )

    etl_value = wpr_quality.get("etl_path")
    if not wpr_quality.get("stopped") or not etl_value:
        return {"status": "unavailable_without_stopped_etl", "candidate_count": 0}
    etl_path = Path(etl_value)
    metadata_path = session_paths.etw_raw_directory / "metadata.json"
    if not etl_path.is_file() or not metadata_path.is_file():
        return {"status": "same_run_extraction_unavailable", "candidate_count": 0}

    metadata = _read_json(metadata_path)
    normalized_path = session_paths.etw_normalized_path
    replay_output = test_root / "etw_validation_normalized.jsonl"
    normalization = EtwNormalizer().normalize(
        session_paths.etw_raw_directory,
        replay_output,
        source_artifact_sha256=wpr_quality.get("etl_sha256"),
    )
    actual_record_count = 0
    source_hashes: set[str | None] = set()
    if normalized_path.is_file():
        for record in iter_normalized_records(normalized_path):
            actual_record_count += 1
            source_hashes.add(record.source_artifact_sha256)

    anchors = tuple(
        ClockAnchor(**item)
        for item in clock_document.get("anchors", ())
        if isinstance(item, dict)
    )
    alignment = fit_qpc_utc_alignment(anchors, clock_document.get("qpc_frequency", 0))
    start_anchor = next((item for item in anchors if item.label == "wpr_started"), None)
    stop_anchor = next((item for item in anchors if item.label == "wpr_stop_requested"), None)
    correlation = correlate_stutter_candidates(
        (),
        iter_normalized_records(normalized_path) if normalized_path.is_file() else (),
        alignment,
        available_categories=normalization.available_categories,
        source_status=normalization.status,
        capture_start_utc_ns=start_anchor.reference_ns if start_anchor else None,
        capture_stop_utc_ns=stop_anchor.reference_ns if stop_anchor else None,
    )
    provenance_matches = (
        bool(wpr_quality.get("etl_sha256"))
        and source_hashes == {wpr_quality.get("etl_sha256")}
        and actual_record_count > 0
    )
    replay_record_count = sum(1 for _ in iter_normalized_records(replay_output)) if replay_output.is_file() else 0
    normalized_outputs_match = (
        normalized_path.is_file()
        and replay_output.is_file()
        and replay_record_count == actual_record_count
        and _hash(normalized_path) == _hash(replay_output)
    )
    extraction_source_unchanged = metadata.get("source_unchanged_during_extraction") is True
    complete_normalization = normalization.status in {"available", "partial"} and normalization.records_written > 0
    status = (
        "same_run_etw_normalized_no_presentmon_candidates"
        if (
            extraction_source_unchanged
            and provenance_matches
            and complete_normalization
            and normalized_outputs_match
            and correlation.status == "no_candidates"
        )
        else "same_run_etw_quality_incomplete"
    )
    return {
        "status": status,
        "extractor": {
            "status": "extracted" if extraction_source_unchanged else "source_changed_or_unverified",
            "source_unchanged_during_extraction": extraction_source_unchanged,
            "host_name": metadata.get("host_name"),
            "trace_processing_version": metadata.get("trace_processing_version"),
            "target_executable": metadata.get("target_executable"),
            "target_process_found": metadata.get("target_process_found"),
            "target_process_ids": metadata.get("target_process_ids", []),
            "source_file_size_bytes": metadata.get("source_file_size_bytes"),
            "source_artifact_sha256": wpr_quality.get("etl_sha256"),
            "raw_directory": str(session_paths.etw_raw_directory),
        },
        "normalization_recheck": asdict(normalization),
        "session_normalized_path": str(normalized_path),
        "session_normalized_record_count": actual_record_count,
        "replay_normalized_path": str(replay_output),
        "replay_normalized_record_count": replay_record_count,
        "normalized_outputs_match": normalized_outputs_match,
        "session_normalized_source_sha256_values": sorted(value for value in source_hashes if value),
        "normalized_record_provenance_matches_etl": provenance_matches,
        "correlation": asdict(correlation),
        "candidate_count": 0,
        "candidate_unavailable_reason": "PresentMon emitted no live rows; no synthetic candidate was supplied.",
        "extractor_available": TraceProcessingAdapter(extractor).available,
    }


class _ProcessResourceSampler:
    """Sample live PIDs during capture and reject a reused process ID."""

    def __init__(self, processes: dict[str, int], *, interval_seconds: float = 0.2) -> None:
        self._processes = dict(processes)
        self._interval_seconds = interval_seconds
        self._samples: dict[str, list[tuple[float, dict[str, int]]]] = {
            name: [] for name in processes
        }
        self._started = 0.0
        self._stopped = 0.0
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._run, name="PerfLensResourceSampler", daemon=True)

    def start(self) -> None:
        self._started = time.perf_counter()
        self._thread.start()

    def stop(self) -> None:
        if self._stopped:
            return
        self._stop_event.set()
        self._thread.join(timeout=max(2.0, self._interval_seconds * 4))
        self._stopped = time.perf_counter()

    @property
    def elapsed_seconds(self) -> float:
        end = self._stopped or time.perf_counter()
        return max(0.0, end - self._started)

    def summaries(self) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for name, samples in self._samples.items():
            if len(samples) < 2:
                result[name] = {
                    "status": "insufficient_samples",
                    "sample_count": len(samples),
                    "sample_interval_seconds": self._interval_seconds,
                }
                continue
            first_time, first = samples[0]
            last_time, last = samples[-1]
            elapsed = max(last_time - first_time, 0.001)
            cpu_delta = max(0, last["cpu_100ns"] - first["cpu_100ns"])
            result[name] = {
                "status": "measured",
                "identity_verified": all(
                    sample["creation_filetime"] == first["creation_filetime"]
                    for _sample_time, sample in samples
                ),
                "sample_count": len(samples),
                "sample_interval_seconds": self._interval_seconds,
                "elapsed_seconds": round(elapsed, 3),
                "cpu_seconds": round(cpu_delta / 10_000_000, 4),
                "average_one_core_percent": round(cpu_delta / 100_000 / elapsed, 3),
                "working_set_start_bytes": first["working_set_bytes"],
                "working_set_end_bytes": last["working_set_bytes"],
                "working_set_peak_bytes": max(sample["working_set_bytes"] for _, sample in samples),
                "working_set_change_bytes": last["working_set_bytes"] - first["working_set_bytes"],
                "private_bytes_start": first["private_bytes"],
                "private_bytes_end": last["private_bytes"],
            }
        return result

    def _run(self) -> None:
        identities: dict[str, int] = {}
        while not self._stop_event.is_set():
            sampled_at = time.perf_counter()
            for name, pid in self._processes.items():
                sample = _process_sample(pid)
                if sample is None:
                    continue
                creation_filetime = sample["creation_filetime"]
                expected = identities.setdefault(name, creation_filetime)
                if creation_filetime == expected:
                    self._samples[name].append((sampled_at, sample))
            self._stop_event.wait(self._interval_seconds)


def run(root: Path, output_root: Path, *, timeout: float) -> dict[str, Any]:
    if os.name != "nt":
        raise RuntimeError("The live swap-chain test must run on Windows")
    root = root.resolve(strict=True)
    output_root.mkdir(parents=True, exist_ok=True)
    test_root = output_root / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8])
    control = test_root / "control"
    workload_output = test_root / "workload"
    sessions = test_root / "sessions"
    for directory in (control, workload_output, sessions):
        directory.mkdir(parents=True)
    workload_script = root / "tools" / "windows_e2e" / "swapchain_workload.py"
    presentmon_dir = root / "src" / "perflens" / "components" / "presentmon"
    manifest = _read_json(presentmon_dir / "manifest.json")
    extractor = root / "tools" / "wpr_etl" / "windows" / "bin" / "Release" / "net8.0" / "win-x64" / "WprEtlExtractor.exe"
    if not workload_script.is_file() or not extractor.is_file():
        raise FileNotFoundError("The workload or TraceProcessing extractor is missing from the staged tree")

    workload_log_path = test_root / "workload.log"
    with workload_log_path.open("wb") as workload_log:
        workload = subprocess.Popen(
            [sys.executable, str(workload_script), str(control), str(workload_output)],
            cwd=str(root), stdout=workload_log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        workload_cleanup: dict[str, Any] = {"status": "not_attempted"}

        def cleanup_workload() -> None:
            error = None
            if workload.poll() is None:
                try:
                    (control / "STOP").write_text("stop\n", encoding="ascii")
                    workload.wait(timeout=3.0)
                except Exception as exc:
                    try:
                        workload.kill()
                        workload.wait(timeout=3.0)
                    except Exception as kill_exc:
                        error = f"{type(exc).__name__}; kill/wait: {type(kill_exc).__name__}"
            workload_cleanup.update({
                "status": "terminated" if workload.poll() is not None else "still_running",
                "pid": workload.pid,
                "returncode": workload.returncode,
                "error": error,
            })
            try:
                (test_root / "workload_cleanup.json").write_text(
                    json.dumps(workload_cleanup, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            except OSError:
                pass

        atexit.register(cleanup_workload)
        capture_handle = None
        orchestrator = None
        result = None
        session_paths = None
        stop_error = None
        capture_started = time.perf_counter()
        resource_sampler: _ProcessResourceSampler | None = None
        candidate_observations: list[dict[str, Any]] = []
        original_observe = None
        try:
            _wait_for(control / "READY", workload, 20.0)
            ready = _read_json(control / "READY")

            from perflens.automation import get_capture_preset
            from perflens.collector import PresentMonCliCollector
            from perflens.etw_correlation import TraceProcessingAdapter
            from perflens.processes import WindowsProcessProvider
            from perflens.session import SessionOrchestrator
            from perflens.stutter_detector import StutterDetector
            from perflens.wpr_collector import WprMemoryCollector

            provider = WindowsProcessProvider(minimum_score=0)
            target = next(
                (item.identity for item in provider.list_candidates(include_low_confidence=True)
                 if item.identity.pid == workload.pid),
                None,
            )
            if target is None or not target.executable_path:
                raise RuntimeError(f"WindowsProcessProvider could not identify workload PID {workload.pid}")
            if not provider.validate_identity(target):
                raise RuntimeError("WindowsProcessProvider rejected the workload identity before capture")

            original_observe = StutterDetector.observe

            def observe_with_latency(self, *args, **kwargs):
                candidate = original_observe(self, *args, **kwargs)
                if candidate is not None:
                    detected_qpc, qpc_frequency = _qpc_now()
                    candidate_observations.append({
                        "sequence": candidate.sequence,
                        "source_qpc_ticks": candidate.qpc_ticks,
                        "detected_qpc_ticks": detected_qpc,
                        "qpc_frequency": qpc_frequency,
                        "source_to_detector_ms": round(
                            max(0, detected_qpc - candidate.qpc_ticks) * 1000 / qpc_frequency, 3,
                        ),
                    })
                return candidate

            StutterDetector.observe = observe_with_latency
            collector = PresentMonCliCollector(
                presentmon_dir / "PresentMon.exe",
                expected_sha256=manifest["sha256"],
                component_version=manifest["version"],
                upstream_tag=manifest["upstream_tag"],
                upstream_commit=manifest["commit"],
            )
            orchestrator = SessionOrchestrator(
                sessions,
                provider,
                collector,
                capture_preset=get_capture_preset("stutter_light"),
                wpr_collector=WprMemoryCollector(recovery_root=sessions),
                etw_adapter=TraceProcessingAdapter(extractor),
            )
            start_started = time.perf_counter()
            capture_handle = orchestrator.start(target)
            capture_started = time.perf_counter()
            session_paths = capture_handle.paths
            process_handle = capture_handle.collector_handle.process
            presentmon_pid = getattr(process_handle, "pid", None)
            presentmon_command = collector.build_command(capture_handle.request)
            pids = {"perflens_python": os.getpid(), "presentmon": presentmon_pid, "workload": workload.pid}
            resource_sampler = _ProcessResourceSampler(
                {name: pid for name, pid in pids.items() if isinstance(pid, int)},
            )
            resource_sampler.start()
            (control / "GO").write_text("go\n", encoding="ascii")
            _wait_for(control / "HITCH_DONE", workload, timeout)
            hitch = _read_json(control / "HITCH_DONE")
            time.sleep(1.5)
            capture_elapsed = time.perf_counter() - capture_started
            stop_started = time.perf_counter()
            # Stop sampling at the stop request boundary. SessionOrchestrator.stop
            # also stops WPR and may normalize ETL, so including it would mix
            # post-capture work into the loaded capture measurements.
            if resource_sampler is not None:
                resource_sampler.stop()
            try:
                result = orchestrator.stop(capture_handle, timeout_seconds=20.0)
            except Exception as exc:
                # Preserve the real loaded-workload measurements and saved WPR
                # quality when an empty/malformed PresentMon stream prevents
                # SessionResult construction.
                stop_error = f"{type(exc).__name__}: {exc}"
            stop_elapsed = time.perf_counter() - stop_started
            capture_handle = None
            (control / "STOP").write_text("stop\n", encoding="ascii")
            try:
                workload.wait(timeout=10.0)
            except subprocess.TimeoutExpired:
                workload.kill()
                workload.wait()
        finally:
            if original_observe is not None:
                StutterDetector.observe = original_observe
            if resource_sampler is not None:
                resource_sampler.stop()
            if capture_handle is not None and orchestrator is not None:
                try:
                    result = orchestrator.stop(capture_handle, timeout_seconds=10.0)
                except Exception:
                    pass
            cleanup_workload()
            atexit.unregister(cleanup_workload)

    if result is None:
        if session_paths is None:
            raise RuntimeError(stop_error or "Capture ended before a session directory was established")
        session_status = _read_json(session_paths.status_path) if session_paths.status_path.is_file() else {}
        status_artifact = session_status.get("artifact") if isinstance(session_status, dict) else None
        live_quality = status_artifact.get("live_capture_quality") if isinstance(status_artifact, dict) else None
        artifact_stderr = status_artifact.get("stderr", "") if isinstance(status_artifact, dict) else ""
        wpr_quality = _read_json(session_paths.wpr_quality_path) if session_paths.wpr_quality_path.is_file() else {}
        clock_document = _read_json(session_paths.clock_sync_path) if session_paths.clock_sync_path.is_file() else {}
        alignment = clock_document.get("alignment") if isinstance(clock_document, dict) else None
        raw_rows = 0
        if session_paths.capture_path.is_file():
            try:
                with session_paths.capture_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as stream:
                    raw_rows = max(0, sum(1 for _ in csv.reader(stream)) - 1)
            except OSError:
                pass
        processes = resource_sampler.summaries() if resource_sampler is not None else {}
        try:
            etw_failure_report = _post_failure_etw_report(
                session_paths,
                test_root,
                wpr_quality,
                clock_document,
                extractor,
                ready.get("workload_executable", "python.exe").replace("/", "\\").rsplit("\\", 1)[-1],
            )
        except Exception as exc:
            etw_failure_report = {
                "status": "same_run_etw_report_failed",
                "error": f"{type(exc).__name__}: {exc}",
                "candidate_count": 0,
            }
        report = {
            "schema_version": 1,
            "started_utc": datetime.now(timezone.utc).isoformat(),
            "state": "capture_failed_after_live_workload",
            "error": stop_error,
            "windows_session_id": _process_session_id(workload.pid),
            "runner_session_id": _process_session_id(os.getpid()),
            "workload": ready,
            "hitch": hitch,
            "timing_ms": {
                "capture_start_call": round((capture_started - start_started) * 1000, 2),
                "live_capture_until_hitch_and_tail": round(capture_elapsed * 1000, 2),
                "post_capture_stop_and_analysis": round(stop_elapsed * 1000, 2),
            },
            "presentmon": {
                "executable_sha256": manifest["sha256"],
                "pid": presentmon_pid,
                "returncode": status_artifact.get("returncode") if isinstance(status_artifact, dict) else None,
                "command": presentmon_command,
                "live_quality": live_quality,
                "rows_seen": live_quality.get("rows_seen") if isinstance(live_quality, dict) else 0,
                "raw_rows": raw_rows,
                "candidate_count": 0,
                "stderr_loss_count": live_quality.get("presentmon_events_lost") if isinstance(live_quality, dict) else None,
                "stderr": artifact_stderr[:8192],
            },
            "wpr": wpr_quality,
            "clock_alignment": alignment,
            "etw": etw_failure_report,
            "harness_cleanup": {"workload": workload_cleanup},
            "resources": {
                "sampling_window_seconds": round(resource_sampler.elapsed_seconds, 3)
                if resource_sampler is not None else 0,
                "processes": processes,
            },
            "artifacts": {
                "session_directory": str(session_paths.directory),
                "raw_presentmon_csv": str(session_paths.capture_path),
                "raw_presentmon_size_bytes": session_paths.capture_path.stat().st_size if session_paths.capture_path.is_file() else 0,
                "raw_wpr_etl": wpr_quality.get("etl_path") if isinstance(wpr_quality, dict) else None,
            },
            "pass": False,
            "checks": {
                "live_parser_rows": bool(live_quality and live_quality.get("valid_timing_rows", 0) > 30),
                "raw_rows_match_live_count": bool(live_quality and live_quality.get("rows_seen") == raw_rows),
                "at_least_one_real_stutter_candidate": False,
                "wpr_light_saved_etl": bool(wpr_quality.get("stopped") and wpr_quality.get("etl_size_bytes")) if isinstance(wpr_quality, dict) else False,
                "valid_qpc_utc_alignment": bool(isinstance(alignment, dict) and alignment.get("valid") is True),
                "same_run_etw_normalized": (
                    etw_failure_report.get("status") == "same_run_etw_normalized_no_presentmon_candidates"
                    and etw_failure_report.get("normalized_record_provenance_matches_etl") is True
                    and etw_failure_report.get("normalized_outputs_match") is True
                    and etw_failure_report.get("extractor", {}).get("source_unchanged_during_extraction") is True
                    and etw_failure_report.get("correlation", {}).get("status") == "no_candidates"
                ),
                "candidate_reached_correlation": False,
                "workload_terminated": workload_cleanup.get("status") == "terminated",
            },
        }
        report_path = test_root / "results.json"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        (test_root / "summary.txt").write_text(f"capture failed: {stop_error}\nResults: {report_path}\n", encoding="utf-8")
        print(report_path)
        print(json.dumps({"pass": False, "error": stop_error, "results": str(report_path)}, ensure_ascii=False))
        return report

    artifact = result.artifact
    quality = artifact.live_quality
    raw_rows, raw_matches = _raw_matches(result.paths.capture_path, artifact.stutter_candidates, workload.pid)
    clock_document = _read_json(result.paths.clock_sync_path) if result.paths.clock_sync_path.is_file() else {}
    alignment = clock_document.get("alignment") if isinstance(clock_document, dict) else None
    wpr = result.wpr_quality
    etw = result.etw_extraction_result
    normalization = result.etw_normalization_quality
    correlation = result.etw_correlation
    processes = resource_sampler.summaries() if resource_sampler is not None else {}
    resource_elapsed = resource_sampler.elapsed_seconds if resource_sampler is not None else 0

    candidate_values = [asdict(candidate) for candidate in artifact.stutter_candidates]
    etl_size = wpr.etl_size_bytes if wpr is not None else None
    report: dict[str, Any] = {
        "schema_version": 1,
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "windows_session_id": _process_session_id(workload.pid),
        "runner_session_id": _process_session_id(os.getpid()),
        "ssh_session_constraint": "workload launched by this task in the logged-on desktop token",
        "workload": ready,
        "hitch": hitch,
        "timing_ms": {
            "capture_start_call": round((capture_started - start_started) * 1000, 2),
            "live_capture_until_hitch_and_tail": round(capture_elapsed * 1000, 2),
            "post_capture_stop_and_analysis": round(stop_elapsed * 1000, 2),
        },
        "presentmon": {
            "executable_sha256": manifest["sha256"],
            "pid": presentmon_pid,
            "returncode": artifact.returncode,
            "command": presentmon_command,
            "live_quality": asdict(quality) if quality is not None else None,
            "rows_seen": quality.rows_seen if quality is not None else 0,
            "raw_rows": raw_rows,
            "row_count_equal": quality is not None and quality.rows_seen == raw_rows,
            "raw_candidate_matches": raw_matches,
            "candidate_count": len(artifact.stutter_candidates),
            "candidates": candidate_values,
            "candidate_observation_latency": candidate_observations,
            "stderr_loss_count": quality.presentmon_events_lost if quality is not None else None,
            "stderr_loss_status": quality.presentmon_event_loss_status if quality is not None else "unavailable",
            "stderr": artifact.stderr[:8192],
        },
        "wpr": {
            "start_status": result.wpr_quality.status if result.wpr_quality else None,
            "started": result.wpr_quality.started if result.wpr_quality else False,
            "stop_status": result.wpr_quality.status if result.wpr_quality else None,
            "etl_path": result.wpr_quality.etl_path if result.wpr_quality else None,
            "etl_size_bytes": etl_size,
            "measured_buffer_memory_bytes": result.wpr_quality.measured_buffer_memory_bytes if result.wpr_quality else None,
            "reserved_buffer_bytes": result.wpr_quality.reserved_buffer_bytes if result.wpr_quality else None,
            "events_lost": result.wpr_quality.events_lost if result.wpr_quality else None,
            "lost_buffers": result.wpr_quality.lost_buffers if result.wpr_quality else None,
            "events_lost_status": result.wpr_quality.events_lost_status if result.wpr_quality else None,
            "lost_buffers_status": result.wpr_quality.lost_buffers_status if result.wpr_quality else None,
            "start_elapsed_ms": result.wpr_quality.start_elapsed_ms if result.wpr_quality else None,
            "stop_elapsed_ms": result.wpr_quality.stop_elapsed_ms if result.wpr_quality else None,
            "profile_sha256": result.wpr_quality.profile_sha256 if result.wpr_quality else None,
            "instance_name": result.wpr_quality.instance_name if result.wpr_quality else None,
            "message": result.wpr_quality.message if result.wpr_quality else None,
        },
        "etw": {
            "extraction": asdict(etw) if etw is not None else None,
            "normalization": asdict(normalization) if normalization is not None else None,
            "correlation": asdict(correlation) if correlation is not None else None,
        },
        "clock_alignment": alignment,
        "resources": {
            "sampling_window_seconds": round(resource_elapsed, 3),
            "processes": processes,
            "wpr_logger_buffer_bytes": result.wpr_quality.measured_buffer_memory_bytes if result.wpr_quality else None,
        },
        "harness_cleanup": {"workload": workload_cleanup},
        "artifacts": {
            "session_directory": str(result.paths.directory),
            "raw_presentmon_csv": str(result.paths.capture_path),
            "raw_presentmon_size_bytes": result.paths.capture_path.stat().st_size,
            "raw_presentmon_sha256": _hash(result.paths.capture_path),
            "raw_wpr_etl": result.wpr_quality.etl_path if result.wpr_quality else None,
            "session_status": str(result.paths.status_path),
        },
        "pass": False,
        "checks": {},
    }
    checks = {
        "target_workload_in_interactive_session": (
            report["windows_session_id"] not in (None, 0)
            and report["windows_session_id"] == report["runner_session_id"]
        ),
        "live_parser_rows": quality is not None and quality.status == "available" and quality.valid_timing_rows > 30,
        "raw_rows_match_live_count": quality is not None and quality.rows_seen == raw_rows,
        "at_least_one_real_stutter_candidate": len(artifact.stutter_candidates) > 0,
        "every_candidate_matches_raw_csv": bool(raw_matches) and all(item["matched"] for item in raw_matches),
        "wpr_light_saved_etl": wpr is not None and wpr.started and wpr.stopped and bool(wpr.etl_path) and Path(wpr.etl_path).is_file(),
        "valid_qpc_utc_alignment": isinstance(alignment, dict) and alignment.get("valid") is True,
        "etw_extraction_completed": etw is not None and etw.status == "extracted",
        "candidate_reached_correlation": correlation is not None and len(correlation.candidates) == len(artifact.stutter_candidates),
        "candidate_latency_sampled": len(candidate_observations) >= len(artifact.stutter_candidates) > 0,
        "workload_terminated": workload_cleanup.get("status") == "terminated",
    }
    report["checks"] = checks
    report["pass"] = all(checks.values())
    report_path = test_root / "results.json"
    temporary = report_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(temporary, report_path)
    (test_root / "summary.txt").write_text(
        "\n".join(f"{name}: {'PASS' if passed else 'FAIL'}" for name, passed in checks.items())
        + f"\nResults: {report_path}\n",
        encoding="utf-8",
    )
    print(report_path)
    print(json.dumps({"pass": report["pass"], "checks": checks, "results": str(report_path)}, ensure_ascii=False))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="staged PerfLens source tree")
    parser.add_argument("--output", type=Path, required=True, help="result directory")
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    sys.path.insert(0, str(args.root.resolve() / "src"))
    try:
        report = run(args.root, args.output, timeout=args.timeout)
    except Exception as exc:
        args.output.mkdir(parents=True, exist_ok=True)
        error_path = args.output / "last-error.json"
        error_path.write_text(json.dumps({"error": type(exc).__name__, "message": str(exc)}, indent=2) + "\n", encoding="utf-8")
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(error_path, file=sys.stderr)
        return 1
    return 0 if report["pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
