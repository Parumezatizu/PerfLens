"""Run one bounded cohort of standard and independent PresentMon probes."""

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\PerfLens-E2E\project")
BASE = Path(r"C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007")
PYTHON = Path(os.environ["LOCALAPPDATA"]) / "Python" / "bin" / "python.exe"
XPERF = Path(r"C:\Program Files (x86)\Windows Kits\10\Windows Performance Toolkit\xperf.exe")
EXPECTED_BUNDLED_HASH = "9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191"
VARIANTS = ("standard1", "standard2", "standard3", "independent")


def decode_windows(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    if len(data) > 2 and data[1::2].count(0) > len(data) // 8:
        return data.decode("utf-16le", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def logger(name):
    result = subprocess.run([str(XPERF), "-loggers"], capture_output=True, timeout=30)
    if result.returncode != 0:
        raise RuntimeError("xperf logger query failed: " + str(result.returncode))
    text = decode_windows(result.stdout)
    blocks = re.split(r"(?m)(?=^Logger Name\s*:)", text)
    matches = []
    for block in blocks:
        match = re.search(r"(?m)^Logger Name\s*:\s*(.+)$", block)
        if match and match.group(1).strip().casefold() == name.casefold():
            matches.append(block.strip())
    if len(matches) > 1:
        raise RuntimeError("duplicate logger name in xperf inventory: " + name)
    return {"found": bool(matches), "text": matches[0] if matches else ""}


def wait(path, process, timeout):
    deadline = time.monotonic() + timeout
    while not path.exists() and process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if not path.exists():
        raise RuntimeError("Missing marker " + str(path))


def csv_summary(path, pid):
    data = path.read_bytes()
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    with path.open(encoding=encoding, newline="", errors="replace") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        rows = list(reader)
    target = [row for row in rows if row.get("ProcessID") == str(pid)]
    frame_times = []
    for row in target:
        try:
            frame_times.append(float(row.get("FrameTime") or row.get("MsBetweenPresents") or 0))
        except ValueError:
            pass
    return {
        "bytes": len(data),
        "header": fields,
        "rows": len(rows),
        "target_rows": len(target),
        "max_frame_ms": max(frame_times, default=None),
        "encoding": encoding,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def cleanup_owned(work, presentmon, session, record, session_ownership_confirmed=False):
    errors = []
    for label, process in (("workload", work), ("presentmon", presentmon)):
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except Exception as exc:
                record[label + "_terminate_error"] = str(exc)
            try:
                process.wait(timeout=10)
            except Exception as exc:
                record[label + "_terminate_timeout"] = True
                record[label + "_wait_error"] = str(exc)
                try:
                    kill = subprocess.run(
                        ["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                        capture_output=True,
                        timeout=15,
                    )
                    record[label + "_tree_kill_rc"] = kill.returncode
                    record[label + "_tree_kill_stdout"] = decode_windows(kill.stdout)
                    record[label + "_tree_kill_stderr"] = decode_windows(kill.stderr)
                    if kill.returncode != 0:
                        errors.append(label + " process-tree termination failed: " + str(kill.returncode))
                    process.wait(timeout=10)
                except Exception as kill_error:
                    errors.append(label + " process-tree cleanup failed: " + str(kill_error))
    try:
        present = logger(session)["found"]
        if present and session_ownership_confirmed:
            result = subprocess.run([str(XPERF), "-stop", session], capture_output=True, timeout=30)
            record["owned_session_cleanup_rc"] = result.returncode
            record["owned_session_cleanup_stdout"] = decode_windows(result.stdout)
            record["owned_session_cleanup_stderr"] = decode_windows(result.stderr)
            if result.returncode != 0:
                errors.append("Owned logger stop failed: " + str(result.returncode))
        elif present:
            record["unowned_session_cleanup_skipped"] = True
            record["unowned_session_cleanup_reason"] = "logger was present but this invocation never observed its PresentMon-owned start"
    except Exception as exc:
        errors.append(str(exc))
    if errors:
        raise RuntimeError("Owned cleanup incomplete: " + "; ".join(errors))


def signal_and_cleanup(control, work, presentmon, session, record, session_ownership_confirmed=False):
    try:
        (control / "STOP").write_text("stop", encoding="utf-8")
    finally:
        cleanup_owned(work, presentmon, session, record, session_ownership_confirmed)


def run_variants(output_dir, variants):
    variants = tuple(variants)
    if not variants or len(set(variants)) != len(variants) or any(value not in VARIANTS for value in variants):
        raise ValueError("variants must be a nonempty unique subset of " + ", ".join(VARIANTS))
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    records = []
    report_path = output_dir / "report.json"

    for variant in variants:
        run_dir = output_dir / variant
        run_dir.mkdir()
        control = run_dir / "control"
        control.mkdir()
        workload_output = run_dir / "workload"
        workload_output.mkdir()
        presentmon = None
        workload = None
        session_ownership_confirmed = False
        session = "PerfLensCounterfactual_" + variant + "_" + uuid.uuid4().hex
        executable = (
            ROOT / "src" / "perflens" / "components" / "presentmon" / "PresentMon.exe"
            if variant.startswith("standard")
            else BASE / "independent" / "PresentMon" / "build" / "Release" / "PresentMon-2.5.1-x64.exe"
        )
        record = {
            "variant": variant,
            "session": session,
            "executable": str(executable),
            "started_utc": datetime.now(timezone.utc).isoformat(),
        }
        failure = None
        pid = None

        try:
            if not executable.is_file():
                raise RuntimeError("PresentMon executable missing: " + str(executable))
            executable_hash = hashlib.sha256(executable.read_bytes()).hexdigest()
            record["sha256"] = executable_hash
            if variant.startswith("standard") and executable_hash != EXPECTED_BUNDLED_HASH:
                raise RuntimeError("Bundled PresentMon hash mismatch")
            if logger(session)["found"]:
                raise RuntimeError("PresentMon logger collision: " + session)

            with (run_dir / "workload.log").open("wb") as workload_log, (run_dir / "stdout.csv").open("wb") as stdout, (run_dir / "stderr.log").open("wb") as stderr:
                workload = subprocess.Popen(
                    [str(PYTHON), str(ROOT / "tools" / "windows_e2e" / "swapchain_workload.py"), str(control), str(workload_output)],
                    cwd=ROOT,
                    stdout=workload_log,
                    stderr=subprocess.STDOUT,
                )
                wait(control / "READY", workload, 20)
                pid = json.loads((control / "READY").read_text(encoding="utf-8"))["pid"]
                record["pid"] = pid
                command = [
                    str(executable), "--process_id", str(pid), "--output_stdout", "--qpc_time",
                    "--session_name", session, "--no_console_stats", "--v2_metrics",
                    "--timed", "14", "--terminate_after_timed",
                ]
                record["command"] = command
                presentmon = subprocess.Popen(command, cwd=ROOT, stdout=stdout, stderr=stderr)
                deadline = time.monotonic() + 15
                status = {"found": False}
                while time.monotonic() < deadline:
                    status = logger(session)
                    if status["found"] or presentmon.poll() is not None:
                        break
                    time.sleep(0.2)
                if not status["found"]:
                    raise RuntimeError("PresentMon logger did not start")
                session_ownership_confirmed = True
                record["session_ownership_confirmed"] = True
                record["logger_start"] = status
                time.sleep(2)
                (control / "GO").write_text("go", encoding="utf-8")
                wait(control / "HITCH_DONE", workload, 30)
                time.sleep(6)
                record["logger_end"] = logger(session)
                (control / "STOP").write_text("stop", encoding="utf-8")
                wait(control / "DONE", workload, 20)
                record["workload_rc"] = workload.wait(timeout=5)
                record["presentmon_rc"] = presentmon.wait(timeout=20)
        except Exception as exc:
            failure = exc
            record["error"] = type(exc).__name__ + ": " + str(exc)
        finally:
            try:
                if control.exists():
                    signal_and_cleanup(control, workload, presentmon, session, record, session_ownership_confirmed)
                else:
                    cleanup_owned(workload, presentmon, session, record, session_ownership_confirmed)
            except Exception as exc:
                record["cleanup_error"] = type(exc).__name__ + ": " + str(exc)
                if failure is None:
                    failure = exc

        try:
            record["logger_after"] = logger(session)
            if pid is not None and (run_dir / "stdout.csv").exists():
                record["csv"] = csv_summary(run_dir / "stdout.csv", pid)
            stderr_path = run_dir / "stderr.log"
            if stderr_path.exists():
                stderr_data = stderr_path.read_bytes()
                record["stderr_sha256"] = hashlib.sha256(stderr_data).hexdigest()
                record["stderr"] = decode_windows(stderr_data)
            workload_record = workload_output / "workload.json"
            if workload_record.exists():
                record["workload"] = json.loads(workload_record.read_text(encoding="utf-8"))
        except Exception as exc:
            record["result_read_error"] = type(exc).__name__ + ": " + str(exc)
            if failure is None:
                failure = exc

        record["completed_utc"] = datetime.now(timezone.utc).isoformat()
        records.append(record)
        report_path.write_text(json.dumps(records, indent=2), encoding="utf-8")
        if failure is not None:
            raise failure
        if record.get("workload_rc") != 0 or record.get("presentmon_rc") != 0:
            raise RuntimeError("Probe exited nonzero: " + variant)
        if record.get("logger_after", {}).get("found"):
            raise RuntimeError("Owned PresentMon logger remained after probe: " + session)

    summary = [
        {
            "variant": record["variant"],
            "rows": record.get("csv", {}).get("target_rows", 0),
            "loss_warning": "ETW events were lost" in record.get("stderr", ""),
            "presentmon_rc": record.get("presentmon_rc"),
            "workload": record.get("workload", {}),
        }
        for record in records
    ]
    return {"report": str(report_path), "runs": summary}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--variants", default=",".join(VARIANTS))
    args = parser.parse_args(argv)
    variants = tuple(part.strip() for part in args.variants.split(",") if part.strip())
    output_dir = args.output_dir or (
        BASE / ("counterfactual_baseline_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:6])
    )
    print(json.dumps(run_variants(output_dir, variants), indent=2))


if __name__ == "__main__":
    main()
