#!/usr/bin/env python3
"""Test PresentMon process-name capture started before a real DXGI target."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from ctypes import wintypes


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _pump(source, destination: Path) -> None:
    with destination.open("xb") as output:
        while True:
            chunk = source.read(8192)
            if not chunk:
                return
            output.write(chunk)
            output.flush()


def _token_elevation() -> dict[str, Any]:
    if os.name != "nt":
        return {"status": "unavailable"}
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    advapi32.OpenProcessToken.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    token = ctypes.c_void_p()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        return {"status": "query_failed", "error": ctypes.get_last_error()}
    try:
        elevated = wintypes.DWORD()
        elevation_type = wintypes.DWORD()
        returned = wintypes.DWORD()
        if not advapi32.GetTokenInformation(token, 20, ctypes.byref(elevated), ctypes.sizeof(elevated), ctypes.byref(returned)):
            return {"status": "query_failed", "error": ctypes.get_last_error()}
        if not advapi32.GetTokenInformation(token, 18, ctypes.byref(elevation_type), ctypes.sizeof(elevation_type), ctypes.byref(returned)):
            return {"status": "query_failed", "error": ctypes.get_last_error()}
        labels = {1: "default", 2: "full", 3: "limited"}
        return {
            "status": "measured",
            "is_elevated": bool(elevated.value),
            "elevation_type": labels.get(int(elevation_type.value), "unknown"),
        }
    finally:
        kernel32.CloseHandle(token)


def run(root: Path, output: Path) -> dict[str, Any]:
    if os.name != "nt":
        raise RuntimeError("This PresentMon process-name test must run on Windows")
    root = root.resolve(strict=True)
    output.mkdir(parents=True, exist_ok=True)
    test_root = output / (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "_pm_name_start_"
        + uuid.uuid4().hex[:8]
    )
    control = test_root / "control"
    workload_output = test_root / "workload"
    test_root.mkdir()
    control.mkdir()
    workload_output.mkdir()

    sys.path.insert(0, str(root / "src"))
    sys.path.insert(0, str(root / "tools" / "windows_e2e"))
    from run_presentmon_probe import _decode, _row_summary, _session_id, _xperf_loggers
    from perflens.collector import _presentmon_lost_events

    component = root / "src" / "perflens" / "components" / "presentmon"
    manifest = json.loads((component / "manifest.json").read_text(encoding="utf-8"))
    executable = component / "PresentMon.exe"
    raw_csv = test_root / "presentmon_process_name.csv"
    command = [
        str(executable),
        "--process_name", "python.exe",
        "--output_file", str(raw_csv),
        "--qpc_time", "--session_name", "PerfLens-NameStart-" + uuid.uuid4().hex,
        "--no_console_stats", "--v2_metrics", "--track_etw_status",
    ]
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    presentmon = subprocess.Popen(
        command, shell=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=creationflags,
    )
    stdout_path = test_root / "presentmon.stdout"
    stderr_path = test_root / "presentmon.stderr"
    stdout_thread = threading.Thread(target=_pump, args=(presentmon.stdout, stdout_path), daemon=True)
    stderr_thread = threading.Thread(target=_pump, args=(presentmon.stderr, stderr_path), daemon=True)
    stdout_thread.start()
    stderr_thread.start()

    workload_log_path = test_root / "workload.log"
    workload_log = workload_log_path.open("wb")
    workload = None
    workload_ready: dict[str, Any] | None = None
    logger_snapshot: dict[str, Any] | None = None
    started = time.perf_counter()
    try:
        # PresentMon is already alive before the target process exists.
        time.sleep(0.75)
        workload = subprocess.Popen(
            [
                sys.executable,
                str(root / "tools" / "windows_e2e" / "swapchain_workload.py"),
                str(control), str(workload_output),
            ],
            cwd=str(root), stdout=workload_log, stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        deadline = time.monotonic() + 20.0
        ready_path = control / "READY"
        while time.monotonic() < deadline and not ready_path.is_file():
            if workload.poll() is not None:
                raise RuntimeError(f"DXGI workload exited before READY: {workload.returncode}")
            time.sleep(0.05)
        if not ready_path.is_file():
            raise TimeoutError("DXGI workload did not report READY")
        workload_ready = json.loads(ready_path.read_text(encoding="utf-8"))
        logger_snapshot = _xperf_loggers()
        (control / "GO").write_text("go\n", encoding="ascii")
        hitch_path = control / "HITCH_DONE"
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline and not hitch_path.is_file():
            if presentmon.poll() is not None:
                break
            time.sleep(0.05)
        hitch = json.loads(hitch_path.read_text(encoding="utf-8")) if hitch_path.is_file() else None
        time.sleep(1.0)
    finally:
        if presentmon.poll() is None:
            try:
                presentmon.send_signal(getattr(subprocess, "CTRL_BREAK_EVENT", 1))
                presentmon.wait(timeout=8.0)
            except Exception:
                presentmon.terminate()
                presentmon.wait(timeout=8.0)
        if workload is not None and workload.poll() is None:
            (control / "STOP").write_text("stop\n", encoding="ascii")
            try:
                workload.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                workload.kill()
                workload.wait()
        stdout_thread.join(timeout=5.0)
        stderr_thread.join(timeout=5.0)
        workload_log.close()

    stdout_text = _decode(stdout_path.read_bytes()) if stdout_path.is_file() else ""
    stderr_text = _decode(stderr_path.read_bytes()) if stderr_path.is_file() else ""
    summary = _row_summary(raw_csv, int(workload_ready["pid"]) if workload_ready else -1)
    frames_path = workload_output / "frames.csv"
    workload_frame_rows = max(0, sum(1 for _ in frames_path.open("r", encoding="utf-8")) - 1) if frames_path.is_file() else 0
    report = {
        "schema_version": 1,
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "process_name": "python.exe",
        "presentmon_command": command,
        "presentmon_sha256": manifest["sha256"],
        "runner_token": _token_elevation(),
        "presentmon_pid": presentmon.pid,
        "presentmon_returncode": presentmon.returncode,
        "runner_session_id": _session_id(os.getpid()),
        "target_session_id": _session_id(int(workload_ready["pid"])) if workload_ready else None,
        "workload_ready": workload_ready,
        "workload_frame_rows": workload_frame_rows,
        "workload_hitch": hitch,
        "xperf_loggers_during_capture": logger_snapshot,
        "presentmon_etw_loss_count": _presentmon_lost_events(stderr_text),
        "stdout_status": stdout_text[:8192],
        "stderr": stderr_text[:8192],
        **summary,
        "pass": bool(summary["target_frame_row_count"] > 0 and hitch is not None),
    }
    _write_json(test_root / "process_name_start_order.json", report)
    print(test_root / "process_name_start_order.json")
    print(json.dumps({
        "pass": report["pass"], "target_rows": summary["target_frame_row_count"],
        "all_rows": summary["frame_row_count"], "loss": report["presentmon_etw_loss_count"],
        "exit": report["presentmon_returncode"], "hitch": hitch,
    }, ensure_ascii=False))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = run(args.root, args.output)
    except Exception as exc:
        args.output.mkdir(parents=True, exist_ok=True)
        path = args.output / "last-process-name-probe-error.json"
        _write_json(path, {"error": type(exc).__name__, "message": str(exc)})
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0 if report["pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
