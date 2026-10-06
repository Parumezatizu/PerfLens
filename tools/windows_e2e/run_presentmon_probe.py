#!/usr/bin/env python3
"""Compare PresentMon CLI variants against one live DXGI swap chain."""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _session_id(pid: int) -> int | None:
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    value = ctypes.c_uint32()
    kernel32.ProcessIdToSessionId.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.ProcessIdToSessionId.restype = ctypes.c_int
    return int(value.value) if kernel32.ProcessIdToSessionId(pid, ctypes.byref(value)) else None


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    sample = raw[:4096]
    odd_nuls = sample[1::2].count(0)
    even_nuls = sample[0::2].count(0)
    if odd_nuls > max(2, len(sample) // 8) and odd_nuls > even_nuls * 2:
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def _read_rows(path: Path) -> tuple[list[dict[str, str]], list[str], str]:
    raw = path.read_bytes() if path.is_file() else b""
    decoded = _decode(raw)
    reader = csv.DictReader(decoded.splitlines())
    rows = list(reader)
    return rows, list(reader.fieldnames or []), raw[:32].hex()


def _xperf_loggers() -> dict[str, Any]:
    xperf_name = shutil.which("xperf.exe")
    if xperf_name is None:
        xperf_name = str(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
                         / "Windows Kits" / "10" / "Windows Performance Toolkit" / "xperf.exe")
    xperf = Path(xperf_name)
    try:
        result = subprocess.run(
            [str(xperf), "-loggers"], shell=False, capture_output=True,
            timeout=8.0, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "unavailable", "error": type(exc).__name__}
    output = _decode(result.stdout + b"\n" + result.stderr)
    relevant = [line for line in output.splitlines() if "logger name" in line.casefold() or "events lost" in line.casefold()]
    return {"returncode": result.returncode, "relevant_lines": relevant[:160], "output_prefix": output[:4096]}


def _row_summary(path: Path, target_pid: int) -> dict[str, Any]:
    rows, header, prefix = _read_rows(path)
    lower = {field.casefold(): field for field in header}
    time_key = lower.get("frametime") or lower.get("msbetweenpresents")
    qpc_key = lower.get("cpustartqpc")
    pid_key = lower.get("processid")
    max_frame: dict[str, Any] | None = None
    target_rows = 0
    seen_pids: set[int] = set()
    if time_key:
        timed = []
        for row in rows:
            try:
                row_pid = int(row[pid_key]) if pid_key and row.get(pid_key) else None
                if row_pid is not None:
                    seen_pids.add(row_pid)
                    target_rows += row_pid == target_pid
            except (KeyError, TypeError, ValueError):
                row_pid = None
            try:
                timed.append((float(row[time_key]), row))
            except (KeyError, TypeError, ValueError):
                continue
        if timed:
            ms, row = max(timed, key=lambda item: item[0])
            max_frame = {
                "frame_time_ms": ms,
                "qpc_ticks": row.get(qpc_key) if qpc_key else None,
                "process_id": row.get(pid_key) if pid_key else None,
            }
    return {
        "path": str(path), "size_bytes": path.stat().st_size if path.is_file() else 0,
        "encoding_prefix_hex": prefix, "header": header, "frame_row_count": len(rows),
        "target_frame_row_count": target_rows, "process_ids": sorted(seen_pids), "max_frame": max_frame,
    }


def run(root: Path, output: Path, timeout: float) -> dict[str, Any]:
    if os.name != "nt":
        raise RuntimeError("PresentMon stdout comparison must run on Windows")
    root = root.resolve(strict=True)
    output.mkdir(parents=True, exist_ok=True)
    root_id = output / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_pm_probe_" + uuid.uuid4().hex[:8])
    control, workload_output = root_id / "control", root_id / "workload"
    control.mkdir(parents=True)
    workload_output.mkdir()
    workload_script = root / "tools" / "windows_e2e" / "swapchain_workload.py"
    component = root / "src" / "perflens" / "components" / "presentmon"
    manifest = json.loads((component / "manifest.json").read_text(encoding="utf-8"))
    from perflens.collector import CaptureRequest, PresentMonCliCollector, _presentmon_lost_events
    from perflens.processes import WindowsProcessProvider

    workload_log_path = root_id / "workload.log"
    reports: list[dict[str, Any]] = []
    with workload_log_path.open("wb") as log_file:
        workload = subprocess.Popen(
            [sys.executable, str(workload_script), str(control), str(workload_output)], cwd=str(root),
            stdout=log_file, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        current_process: subprocess.Popen[bytes] | None = None
        reader_thread: threading.Thread | None = None
        try:
            deadline = time.monotonic() + 20
            while not (control / "READY").is_file() and time.monotonic() < deadline:
                if workload.poll() is not None:
                    raise RuntimeError(f"workload exited: {workload.returncode}")
                time.sleep(0.05)
            ready = json.loads((control / "READY").read_text(encoding="utf-8"))
            provider = WindowsProcessProvider(minimum_score=0)
            identity = next(
                (candidate.identity for candidate in provider.list_candidates(include_low_confidence=True)
                 if candidate.identity.pid == workload.pid),
                None,
            )
            if identity is None or not provider.validate_identity(identity):
                raise RuntimeError(f"Could not validate workload PID {workload.pid}")
            collector = PresentMonCliCollector(component / "PresentMon.exe", expected_sha256=manifest["sha256"])
            variants: list[tuple[str, str]] = [
                ("production", "stdout"),
                ("no_v2_metrics", "stdout"),
                ("v1_metrics", "stdout"),
                ("default_session_name", "stdout"),
                ("all_processes", "stdout"),
                ("file_output", "file"),
                ("etw_status_file_output", "file"),
                ("circular_8192", "stdout"),
                ("reduced_tracking", "stdout"),
            ]
            for index, (name, output_mode) in enumerate(variants):
                raw_path = root_id / f"{name}.csv"
                stderr_file = tempfile.TemporaryFile(mode="w+b")
                request = CaptureRequest(
                    identity, raw_path, v2_metrics=True, terminate_on_process_exit=True,
                    session_name="PerfLens-Probe-" + uuid.uuid4().hex,
                    live_stutter_detection=True,
                )
                command = collector.build_command(request)
                if output_mode == "file":
                    at = command.index("--output_stdout")
                    command[at:at + 1] = ["--output_file", str(raw_path)]
                if name == "default_session_name":
                    at = command.index("--session_name")
                    del command[at:at + 2]
                elif name == "all_processes":
                    at = command.index("--process_id")
                    del command[at:at + 2]
                elif name == "no_v2_metrics":
                    command.remove("--v2_metrics")
                elif name == "v1_metrics":
                    command.remove("--v2_metrics")
                    command.append("--v1_metrics")
                elif name == "circular_8192":
                    command.extend(("--set_circular_buffer_size", "8192"))
                elif name == "reduced_tracking":
                    command.extend(("--no_track_display", "--no_track_gpu", "--no_track_input"))
                if name == "etw_status_file_output":
                    command.append("--track_etw_status")

                current_process = subprocess.Popen(
                    command, shell=False, stdout=subprocess.PIPE, stderr=stderr_file,
                    creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                )
                stdout_path = root_id / f"{name}.stdout"

                def copy_stdout(process=current_process, path=stdout_path) -> None:
                    if process.stdout is None:
                        return
                    with path.open("xb") as destination:
                        while True:
                            block = process.stdout.readline()
                            if not block:
                                break
                            destination.write(block)
                            destination.flush()

                reader_thread = threading.Thread(target=copy_stdout, name=f"PMProbe-{name}", daemon=True)
                reader_thread.start()
                startup_started = time.perf_counter()
                time.sleep(0.5)
                startup_ms = (time.perf_counter() - startup_started) * 1000
                if index == 0:
                    (control / "GO").write_text("go\n", encoding="ascii")
                loggers = _xperf_loggers()
                if index == 0:
                    hitch_deadline = time.monotonic() + timeout
                    while not (control / "HITCH_DONE").is_file() and time.monotonic() < hitch_deadline:
                        if current_process.poll() is not None:
                            break
                        time.sleep(0.05)
                time.sleep(0.9)
                if current_process.poll() is None:
                    try:
                        current_process.send_signal(getattr(subprocess, "CTRL_BREAK_EVENT", 1))
                        current_process.wait(timeout=8.0)
                    except Exception:
                        current_process.terminate()
                        current_process.wait(timeout=8.0)
                reader_thread.join(timeout=5.0)
                stderr_file.seek(0)
                stderr_text = _decode(stderr_file.read())
                stderr_file.close()
                capture_path = raw_path if output_mode == "file" else stdout_path
                summary = _row_summary(capture_path, workload.pid)
                if output_mode == "file" and summary["size_bytes"] == 0:
                    # Keep the expected output path explicit even when the CLI
                    # rejected the supplied option combination.
                    summary["output_file_exists"] = raw_path.exists()
                reports.append({
                    "variant": name, "output_mode": output_mode, "command": command,
                    "presentmon_pid": current_process.pid, "returncode": current_process.returncode,
                    "runner_session_id": _session_id(os.getpid()),
                    "workload_session_id": _session_id(workload.pid),
                    "startup_delay_sample_ms": round(startup_ms, 2),
                    **summary,
                    "presentmon_etw_loss_count": _presentmon_lost_events(stderr_text),
                    "stderr": stderr_text[:4096], "xperf_loggers_during_capture": loggers,
                    "stdout_console_status": _decode(stdout_path.read_bytes())[:8192]
                    if name == "etw_status_file_output" and stdout_path.is_file() else None,
                })
                current_process = None
                reader_thread = None
                time.sleep(0.25)

            hitch_path = control / "HITCH_DONE"
            hitch = json.loads(hitch_path.read_text(encoding="utf-8")) if hitch_path.is_file() else None
            frame_path = workload_output / "frames.csv"
            workload_rows = sum(1 for _ in frame_path.open("r", encoding="utf-8")) - 1 if frame_path.is_file() else 0
            report = {
                "started_utc": datetime.now(timezone.utc).isoformat(),
                "runner_session_id": _session_id(os.getpid()),
                "workload_session_id": _session_id(workload.pid),
                "workload_ready": ready,
                "workload_hitch": hitch,
                "workload_frame_rows": workload_rows,
                "target_pid": workload.pid,
                "presentmon_sha256": manifest["sha256"],
                "variants": reports,
                "pass": any(item["frame_row_count"] > 0 for item in reports),
            }
            report_path = root_id / "presentmon_probe.json"
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(report_path)
            print(json.dumps({
                "pass": report["pass"],
                "variants": [{"name": item["variant"], "rows": item["frame_row_count"],
                              "loss": item["presentmon_etw_loss_count"], "exit": item["returncode"]}
                             for item in reports],
                "report": str(report_path),
            }, ensure_ascii=False))
            return report
        finally:
            if current_process is not None and current_process.poll() is None:
                current_process.kill()
                current_process.wait()
            if reader_thread is not None and reader_thread.is_alive():
                reader_thread.join(timeout=2.0)
            try:
                (control / "STOP").write_text("stop\n", encoding="ascii")
                workload.wait(timeout=5.0)
            except Exception:
                workload.kill()
                workload.wait()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    sys.path.insert(0, str(args.root.resolve() / "src"))
    try:
        report = run(args.root, args.output, args.timeout)
    except Exception as exc:
        args.output.mkdir(parents=True, exist_ok=True)
        path = args.output / "last-presentmon-probe-error.json"
        path.write_text(json.dumps({"error": type(exc).__name__, "message": str(exc)}, indent=2) + "\n", encoding="utf-8")
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(path, file=sys.stderr)
        return 1
    return 0 if report["pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
