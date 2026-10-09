"""Run the approved one-session ETW peer counterfactual on Windows."""

import argparse
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

TARGET = "20261005T150227Z_dwm.exe_b41992e7"
EXPECTED_GUID = "{3C24B945-C03E-11F1-916D-C8A3E87FC7B0}"
EXPECTED_HANDLE = 41
EXPECTED_MODE = 8388864
EXPECTED_PRIOR_HASHES = {
    "manifest.json": "27600242e33930322335ff68a96297183b64d45a76fb5cc4fb3c7904ff708232",
    "status.json": "bb2494d899ca4a000121da30058c6b094e28ed9dccd4d33f48aea9c0e945f70e",
}
EXPECTED_TARGET_PROVIDERS = (
    "microsoft-windows-d3d9",
    "microsoft-windows-kernel-process",
    "microsoft-windows-dxgkrnl",
    "microsoft-windows-dwm-core",
    "microsoft-windows-dxgi",
    "microsoft-windows-win32k",
)
EXPECTED_TARGET_CONFIG = {
    "Buffer Size": "64",
    "Maximum Buffers": "1024",
    "Minimum Buffers": "256",
    "Flush Timer": "1",
    "Age Limit": "0",
    "Real Time Mode": "Enabled",
    "Log File Mode": "PersistOnHybridShutdown",
    "Maximum File Size": "0",
    "Log Filename": "",
    # Exact provider levels, keywords, and match-all masks from baseline-peers.json.
    "Trace Flags": (
        '"Microsoft-Windows-D3D9":0x8000000000000002:0xff+'
        '"Microsoft-Windows-Kernel-Process":0x8000000000000010:0x4+'
        '"Microsoft-Windows-DxgKrnl":0x8000841:0x4+'
        '"Microsoft-Windows-Dwm-Core":0x8000000000000081:0x5+'
        "8c9dd1ad-e6e5-4b07-b455-684a9d879900:0xffffffffffffffff:0x5+"
        "ae4f8626-8265-40d1-a70b-11b64240e8e9:0x1000000000000000:0x4+"
        '"DX":0xffffffffffffffff:0x4+'
        '"Microsoft-Windows-DXGI":0x8000000000000002:0xff+'
        '"Microsoft-Windows-Win32k":0x8400000440c01000:0x4'
    ),
}
EXPECTED_GATE_SHA256 = "984B6D95AC4C06EC6698541614BE145AB1EC5BC6F96DE7362CF2786F9BAF98B3"
EXPECTED_OBSERVER_SHA256 = "FB71D3CB73DB1122F95F712F5E5583192B7636DE8A771C5D76917B65C6AEB896"
CONFIG_KEYS = (
    "Buffer Size",
    "Maximum Buffers",
    "Minimum Buffers",
    "Flush Timer",
    "Age Limit",
    "Real Time Mode",
    "Log File Mode",
    "Maximum File Size",
    "Log Filename",
    "Trace Flags",
)
KERNEL_EVENT_TRACING_GUID = "{b675ec37-bdb6-4648-bc92-f3fdc74d3ca2}"
ROOT = Path(__file__).resolve().parent
PROJECT = Path(r"C:\PerfLens-E2E\project")
PRIOR_SESSION = Path(
    r"C:\Users\Parumezatizu\AppData\Local\Temp\PerfLens-Stutter-E2E-20261005-a17c"
) / "stutter_light" / "sessions" / TARGET
PYTHON = Path(os.environ.get("LOCALAPPDATA", "")) / "Python" / "bin" / "python.exe"
XPERF = Path(r"C:\Program Files (x86)\Windows Kits\10\Windows Performance Toolkit\xperf.exe")
TRACERPT = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "tracerpt.exe"
BASELINE = ROOT / "run_counterfactual_baseline.py"
GATE = ROOT / "trace_gate.exe"
OBSERVER = ROOT / "EtwLostEventObserver.exe"


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def persist_report(report, path):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def decode_windows(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    if len(data) > 2 and data[1::2].count(0) > len(data) // 8:
        return data.decode("utf-16le", errors="replace")
    return data.decode("utf-8-sig", errors="replace")


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def assert_binary_hash(path, expected, label):
    actual = sha256_file(path)
    if actual.casefold() != expected.casefold():
        raise RuntimeError(label + " SHA-256 does not match the reviewed build: " + actual)
    return actual


def parse_logger_inventory(text):
    blocks = re.split(r"(?m)(?=^Logger Name\s*:)", text)
    result = {}
    for block in blocks:
        name_match = re.search(r"(?m)^Logger Name\s*:\s*(.+)$", block)
        if not name_match:
            continue
        name = name_match.group(1).strip()
        fields = {}
        for line in block.splitlines():
            field_match = re.match(r"^\s*([^:]+?)\s*:\s*(.*?)\s*$", line)
            if field_match:
                fields[field_match.group(1).strip()] = field_match.group(2).strip()
        result.setdefault(name.casefold(), []).append({"name": name, "fields": fields, "raw": block.strip()})
    return result


def one_logger(inventory, name):
    matches = inventory.get(name.casefold(), [])
    if len(matches) > 1:
        raise RuntimeError("duplicate exact logger name in xperf inventory: " + name)
    return matches[0] if matches else None


def stable_logger_config(logger):
    if logger is None:
        return None
    fields = logger["fields"]
    return {key: fields.get(key) for key in CONFIG_KEYS}


def dxgi_enable_destinations(inventory):
    destinations = []
    for entries in inventory.values():
        for entry in entries:
            flags = entry["fields"].get("Trace Flags", "")
            for provider in flags.split("+"):
                if "microsoft-windows-dxgi" in provider.casefold():
                    destinations.append({"logger": entry["name"], "provider_flags": provider.strip()})
    return sorted(destinations, key=lambda item: (item["logger"].casefold(), item["provider_flags"].casefold()))


def parse_query_output(stdout):
    text = decode_windows(stdout)
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            value = json.loads(line)
            if isinstance(value, dict):
                return value
    raise RuntimeError("trace gate did not return a JSON query result: " + text[-500:])


def extract_gate_query(gate_path, session_name=TARGET):
    result = subprocess.run([str(gate_path), "--query", session_name], capture_output=True, timeout=15)
    if result.returncode != 0:
        raise RuntimeError(
            "trace gate query failed rc=" + str(result.returncode) + " stderr=" + decode_windows(result.stderr)
        )
    return parse_query_output(result.stdout), decode_windows(result.stdout), decode_windows(result.stderr)


def capture_snapshot(label, output_dir, gate_path=GATE, xperf_path=XPERF, allow_target_absent=False):
    gate_result = subprocess.run([str(gate_path), "--query", TARGET], capture_output=True, timeout=15)
    gate_stdout = decode_windows(gate_result.stdout)
    gate_stderr = decode_windows(gate_result.stderr)
    if allow_target_absent and gate_result.returncode == 2 and "query_failed=4201" in gate_stderr:
        gate = None
    elif gate_result.returncode == 0:
        gate = parse_query_output(gate_result.stdout)
    else:
        raise RuntimeError("trace gate query failed rc=" + str(gate_result.returncode) + " stderr=" + gate_stderr)
    xperf = subprocess.run([str(xperf_path), "-loggers"], capture_output=True, timeout=30)
    if xperf.returncode != 0:
        raise RuntimeError("xperf -loggers failed rc=" + str(xperf.returncode) + ": " + decode_windows(xperf.stderr))
    xperf_text = decode_windows(xperf.stdout)
    inventory = parse_logger_inventory(xperf_text)
    target_entries = inventory.get(TARGET.casefold(), [])
    if len(target_entries) > 1:
        raise RuntimeError("target appears more than once in xperf -loggers")
    target_logger = target_entries[0] if target_entries else None
    if allow_target_absent and (gate is not None or target_logger is not None):
        raise RuntimeError("target logger unexpectedly present in post-stop snapshot")

    files = {}
    for filename, expected_hash in EXPECTED_PRIOR_HASHES.items():
        path = PRIOR_SESSION / filename
        if not path.is_file():
            raise RuntimeError("prior session evidence file missing: " + str(path))
        actual_hash = sha256_file(path)
        files[filename] = {"path": str(path), "sha256": actual_hash, "bytes": path.stat().st_size}
        if actual_hash != expected_hash:
            raise RuntimeError("prior session evidence SHA-256 changed: " + filename)

    (output_dir / ("xperf-loggers-" + label + ".txt")).write_text(xperf_text, encoding="utf-8")
    if target_logger:
        (output_dir / ("target-logger-" + label + ".txt")).write_text(target_logger["raw"], encoding="utf-8")
    (output_dir / ("trace-gate-" + label + ".stdout.txt")).write_text(gate_stdout, encoding="utf-8")
    (output_dir / ("trace-gate-" + label + ".stderr.txt")).write_text(gate_stderr, encoding="utf-8")
    return {
        "label": label,
        "utc": utc_now(),
        "gate": gate,
        "gate_query_returncode": gate_result.returncode,
        "gate_query_stderr": gate_stderr,
        "target_present_in_xperf": target_logger is not None,
        "target_config": stable_logger_config(target_logger),
        "target_trace_flags": None if not target_logger else target_logger["fields"].get("Trace Flags", ""),
        "logger_names": sorted((entry["name"] for values in inventory.values() for entry in values), key=str.casefold),
        "dxgi_enable_destinations": dxgi_enable_destinations(inventory),
        "prior_files": files,
        "xperf_returncode": xperf.returncode,
        "xperf_sha256": hashlib.sha256(xperf.stdout).hexdigest(),
    }


def assert_target_identity(snapshot):
    gate = snapshot["gate"]
    expected = {
        "name": TARGET,
        "guid": EXPECTED_GUID,
        "handle": EXPECTED_HANDLE,
        "mode": EXPECTED_MODE,
        "consumer_query_ok": True,
        "consumers": 0,
    }
    for key, value in expected.items():
        actual = gate.get(key)
        if isinstance(value, str):
            matches = str(actual).casefold() == value.casefold()
        else:
            matches = actual == value
        if not matches:
            raise RuntimeError("target identity/consumer precondition failed for " + key + ": " + repr(actual))
    if not snapshot["target_present_in_xperf"]:
        raise RuntimeError("target absent from xperf -loggers despite successful direct query")
    config = snapshot["target_config"] or {}
    for key, expected_value in EXPECTED_TARGET_CONFIG.items():
        actual_value = config.get(key)
        if key == "Trace Flags":
            actual_normalized = re.sub(r"\s+", "", str(actual_value or "")).casefold()
            expected_normalized = re.sub(r"\s+", "", expected_value).casefold()
        else:
            actual_normalized = str(actual_value or "").strip().casefold()
            expected_normalized = expected_value.strip().casefold()
        if actual_normalized != expected_normalized:
            raise RuntimeError(
                "target ETW configuration differs from reviewed historical baseline for "
                + key
                + ": "
                + repr(actual_value)
            )
    trace_flags = (snapshot.get("target_trace_flags") or "").casefold()
    missing = [provider for provider in EXPECTED_TARGET_PROVIDERS if provider not in trace_flags]
    if missing:
        raise RuntimeError("target provider configuration does not match reviewed history: " + ", ".join(missing))
    if not config.get("Trace Flags"):
        raise RuntimeError("target provider configuration is empty")


def assert_pre_stop_unchanged(initial, before_stop):
    assert_target_identity(initial)
    assert_target_identity(before_stop)
    if initial["gate"]["guid"].casefold() != before_stop["gate"]["guid"].casefold():
        raise RuntimeError("target GUID changed during before cohort")
    if initial["gate"]["handle"] != before_stop["gate"]["handle"]:
        raise RuntimeError("target handle changed during before cohort")
    if initial["target_config"] != before_stop["target_config"]:
        raise RuntimeError("target ETW configuration changed during before cohort")
    if initial["dxgi_enable_destinations"] != before_stop["dxgi_enable_destinations"]:
        raise RuntimeError("DXGI provider enable destinations changed during before cohort")
    if initial["prior_files"] != before_stop["prior_files"]:
        raise RuntimeError("prior manifest/status hashes changed during before cohort")


def run_before_then_intervene(
    initial,
    expected_hashes,
    run_before,
    capture_before_stop,
    stop_target,
    record_before=None,
    record_before_stop=None,
):
    before_result = run_before()
    if record_before is not None:
        record_before(before_result)
    before_stop = capture_before_stop()
    if record_before_stop is not None:
        record_before_stop(before_stop)
    if before_stop["prior_files"] != expected_hashes:
        raise RuntimeError("prior manifest/status hashes differ from initial snapshot")
    assert_pre_stop_unchanged(initial, before_stop)
    stop_result = stop_target(before_stop["gate"])
    return before_result, before_stop, stop_result


def _field_value(row, names, normalized_fallback=True):
    pairs = [(key.strip(), value) for key, value in row.items() if key]
    for name in names:
        for key, value in pairs:
            if key.casefold() == name.casefold() and value not in (None, ""):
                return str(value)
    if normalized_fallback:
        for name in names:
            normalized_name = re.sub(r"[^a-z0-9]", "", name.casefold())
            for key, value in pairs:
                normalized_key = re.sub(r"[^a-z0-9]", "", key.casefold())
                if normalized_key == normalized_name and value not in (None, ""):
                    return str(value)
    return ""


def summarize_event19_csv(csv_path):
    raw = Path(csv_path).read_bytes()
    text = decode_windows(raw)
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise RuntimeError("tracerpt CSV has no header")
    normalized_headers = {
        re.sub(r"[^a-z0-9]", "", field.casefold())
        for field in reader.fieldnames
        if field
    }
    required_header_groups = {
        "event id": {"eventid", "id"},
        "provider identity": {"providerguid", "providerid", "providername", "eventname"},
        "timestamp": {"timestamp", "timestamputc", "timecreated"},
    }
    missing_header_groups = [
        label for label, candidates in required_header_groups.items()
        if normalized_headers.isdisjoint(candidates)
    ]
    if missing_header_groups:
        raise RuntimeError(
            "tracerpt CSV header is missing required ETW columns: "
            + ", ".join(missing_header_groups)
        )
    header_fields = [field.strip() for field in reader.fieldnames if field]
    event_count = 0
    original_ids = Counter()
    sessions = Counter()
    statuses = Counter()
    events = []
    for row in reader:
        event_id = _field_value(row, ("Event ID", "EventId", "ID"))
        if not event_id.isdigit() or int(event_id) != 19:
            continue
        provider = _field_value(row, ("Provider GUID", "ProviderId", "Provider Name", "Event Name"))
        values = "\n".join(str(value) for value in row.values() if value)
        if provider and KERNEL_EVENT_TRACING_GUID not in provider.casefold() and "kernel-eventtracing" not in provider.casefold():
            if KERNEL_EVENT_TRACING_GUID not in values.casefold() and "microsoft-windows-kerneleventtracing" not in values.casefold():
                continue
        event_count += 1
        session = _field_value(row, ("SessionName", "Session Name"))
        status = _field_value(row, ("StatusCode", "Status Code"))
        original_event = _field_value(
            row,
            ("Lost Event ID", "Source Event ID", "EventId"),
            normalized_fallback=False,
        )
        if not session:
            match = re.search(r"(?im)SessionName\s*[:=]\s*[\"']?([^\"'\r\n,<>]+)", values)
            session = match.group(1).strip() if match else ""
        if not status:
            match = re.search(r"(?im)StatusCode\s*[:=]\s*[\"']?([0-9a-fx]+)", values)
            status = match.group(1).strip() if match else ""
        if not original_event:
            match = re.search(r"(?im)\bEventId\s*[:=]\s*[\"']?(\d+)", values)
            original_event = match.group(1).strip() if match else ""
        if original_event:
            original_ids[original_event] += 1
        if session:
            sessions[session.strip().strip('"')] += 1
        if status:
            statuses[status.strip().strip('"').upper()] += 1
        if len(events) < 20000:
            events.append(
                {
                    "timestamp": _field_value(row, ("Timestamp", "Timestamp (UTC)", "TimeCreated")),
                    "pid": _field_value(row, ("Process ID", "ProcessID", "PID")),
                    "source_event_id": original_event,
                    "session": session.strip().strip('"'),
                    "status": status.strip().strip('"').upper(),
                }
            )
    return {
        "csv_sha256": hashlib.sha256(raw).hexdigest(),
        "csv_bytes": len(raw),
        "csv_header_fields": header_fields,
        "event_payload_schema_observed": event_count > 0,
        "event19_count": event_count,
        "source_event_id_counts": dict(sorted(original_ids.items())),
        "session_counts": dict(sorted(sessions.items())),
        "status_counts": dict(sorted(statuses.items())),
        "events_truncated": event_count > len(events),
        "events": events,
    }


def wait_marker(path, process, timeout_seconds):
    deadline = time.monotonic() + timeout_seconds
    while not path.exists() and process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.1)
    if not path.exists():
        raise RuntimeError("observer readiness marker missing: " + str(path))


def logger_is_present(name):
    result = subprocess.run([str(XPERF), "-loggers"], capture_output=True, timeout=30)
    if result.returncode != 0:
        raise RuntimeError("cannot query logger inventory while cleaning observer")
    inventory = parse_logger_inventory(decode_windows(result.stdout))
    return one_logger(inventory, name) is not None


def stop_event_observer(observer, session, stop_marker, stdout_stream, stderr_stream, record):
    if observer is None:
        stdout_stream.close()
        stderr_stream.close()
        return
    stop_marker.write_text("stop", encoding="ascii")
    try:
        record["observer_rc"] = observer.wait(timeout=25)
    except subprocess.TimeoutExpired:
        record["observer_signal_timeout"] = True
        if record.get("observer_ready_utc") and logger_is_present(session):
            cleanup = subprocess.run([str(XPERF), "-stop", session], capture_output=True, timeout=30)
            record["observer_owned_logger_cleanup_rc"] = cleanup.returncode
            if cleanup.returncode != 0:
                raise RuntimeError("failed to stop this invocation's unique observer logger")
        elif logger_is_present(session):
            record["unowned_observer_logger_cleanup_skipped"] = True
        record["observer_rc"] = observer.wait(timeout=10)
    finally:
        stdout_stream.close()
        stderr_stream.close()
    if record["observer_rc"] != 0:
        raise RuntimeError("event19 observer exited nonzero: " + str(record["observer_rc"]))


def analyze_observer(phase_dir, record):
    etl = phase_dir / "event19-observer.etl"
    csv_path = phase_dir / "event19-observer.csv"
    summary_path = phase_dir / "event19-tracerpt-summary.txt"
    if not etl.is_file() or etl.stat().st_size == 0:
        raise RuntimeError("event19 observer ETL missing or empty")
    tracerpt = subprocess.run(
        [str(TRACERPT), str(etl), "-o", str(csv_path), "-of", "CSV", "-y"],
        capture_output=True,
        timeout=120,
    )
    record["tracerpt_rc"] = tracerpt.returncode
    record["tracerpt_stdout"] = decode_windows(tracerpt.stdout)
    record["tracerpt_stderr"] = decode_windows(tracerpt.stderr)
    if tracerpt.returncode != 0 or not csv_path.is_file():
        raise RuntimeError("tracerpt failed to parse the event19 observer ETL")
    result = summarize_event19_csv(csv_path)
    if result["event19_count"] and (
        not result["source_event_id_counts"]
        or not result["session_counts"]
        or not result["status_counts"]
    ):
        raise RuntimeError("tracerpt CSV did not expose EventId, SessionName, and StatusCode fields")
    result["etl_bytes"] = etl.stat().st_size
    result["etl_sha256"] = sha256_file(etl)
    summary_path.write_text(
        "\n".join(
            [
                record.get("observer_stdout", "").strip(),
                "",
                record.get("tracerpt_stdout", "").strip(),
                record.get("tracerpt_stderr", "").strip(),
            ]
        ),
        encoding="utf-8",
    )
    record["event19_analysis"] = result


def run_cohort(phase, output_dir):
    phase_dir = output_dir / phase
    phase_dir.mkdir()
    nonce = uuid.uuid4().hex
    observer_session = "PerfLensCounterfactualEvent19_" + nonce
    etl = phase_dir / "event19-observer.etl"
    ready = phase_dir / "observer.ready"
    stop_marker = phase_dir / "observer.stop"
    observer_stdout = phase_dir / "observer.stdout.txt"
    observer_stderr = phase_dir / "observer.stderr.txt"
    record = {"phase": phase, "observer_session": observer_session, "started_utc": utc_now()}
    if logger_is_present(observer_session):
        raise RuntimeError("random observer logger collision")
    stdout_stream = observer_stdout.open("wb")
    stderr_stream = observer_stderr.open("wb")
    observer = None
    failure = None
    try:
        observer = subprocess.Popen(
            [str(OBSERVER), observer_session, str(etl), str(ready), str(stop_marker), "1", "180"],
            cwd=PROJECT,
            stdout=stdout_stream,
            stderr=stderr_stream,
        )
        wait_marker(ready, observer, 20)
        record["observer_ready_utc"] = utc_now()
        baseline_output = phase_dir / "presentmon-runs"
        result = subprocess.run(
            [
                str(PYTHON), str(BASELINE), "--output-dir", str(baseline_output),
                "--variants", "standard1,standard2,standard3,independent",
            ],
            cwd=PROJECT,
            capture_output=True,
        )
        record["baseline_wait_mode"] = "waits for baseline-owned finally cleanup; every child wait/query is bounded"
        record["baseline_rc"] = result.returncode
        record["baseline_stdout"] = decode_windows(result.stdout)
        record["baseline_stderr"] = decode_windows(result.stderr)
        if result.returncode != 0:
            raise RuntimeError("PresentMon cohort failed; stop intervention is withheld")
        report_path = baseline_output / "report.json"
        if not report_path.is_file():
            raise RuntimeError("PresentMon cohort report is missing")
        runs = json.loads(report_path.read_text(encoding="utf-8"))
        if [item.get("variant") for item in runs] != ["standard1", "standard2", "standard3", "independent"]:
            raise RuntimeError("PresentMon cohort variants do not match the planned four-run set")
        if any(item.get("workload_rc") != 0 or item.get("presentmon_rc") != 0 for item in runs):
            raise RuntimeError("PresentMon cohort contains a nonzero child exit")
        if any(item.get("logger_after", {}).get("found") for item in runs):
            raise RuntimeError("PresentMon-owned logger remained after a cohort probe")
        record["presentmon_report"] = str(report_path)
        record["presentmon_report_sha256"] = sha256_file(report_path)
        record["presentmon_runs"] = [
            {
                "variant": item["variant"],
                "pid": item.get("pid"),
                "presentmon_sha256": item.get("sha256"),
                "csv": item.get("csv"),
                "stderr": item.get("stderr", ""),
                "workload": item.get("workload", {}),
            }
            for item in runs
        ]
    except Exception as exc:
        failure = exc
    finally:
        try:
            stop_event_observer(observer, observer_session, stop_marker, stdout_stream, stderr_stream, record)
        except Exception as exc:
            record["observer_cleanup_error"] = type(exc).__name__ + ": " + str(exc)
            if failure is None:
                failure = exc

    record["observer_stdout"] = decode_windows(observer_stdout.read_bytes()) if observer_stdout.exists() else ""
    record["observer_stderr"] = decode_windows(observer_stderr.read_bytes()) if observer_stderr.exists() else ""
    if failure is None:
        try:
            if record.get("observer_rc") != 0:
                raise RuntimeError("event19 observer did not finish cleanly")
            observer_lines = [line for line in record["observer_stdout"].splitlines() if line.startswith("{")]
            if not observer_lines:
                raise RuntimeError("event19 observer final counters are missing")
            record["observer_counters"] = json.loads(observer_lines[-1])
            counters = record["observer_counters"]
            if counters.get("stop_seen") is not True or counters.get("query_status") != 0 or counters.get("stop_status") != 0:
                raise RuntimeError("event19 observer did not verify normal stop")
            if counters.get("events_lost") != 0 or counters.get("log_buffers_lost") != 0 or counters.get("realtime_buffers_lost") != 0:
                raise RuntimeError("event19 observer lost data")
            analyze_observer(phase_dir, record)
        except Exception as exc:
            failure = exc
    if failure is not None:
        record["error"] = type(failure).__name__ + ": " + str(failure)
        record["state"] = "failed"
    else:
        record["state"] = "complete"
    record["completed_utc"] = utc_now()
    (phase_dir / "phase-report.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    if failure is not None:
        raise failure
    return record


def assert_target_absent(gate_path=GATE, xperf_path=XPERF):
    query = subprocess.run([str(gate_path), "--query", TARGET], capture_output=True, timeout=15)
    stderr = decode_windows(query.stderr)
    if query.returncode != 2 or "query_failed=4201" not in stderr:
        raise RuntimeError("target direct query did not verify ERROR_WMI_INSTANCE_NOT_FOUND after stop")
    xperf = subprocess.run([str(xperf_path), "-loggers"], capture_output=True, timeout=30)
    if xperf.returncode != 0:
        raise RuntimeError("post-stop xperf -loggers failed")
    inventory = parse_logger_inventory(decode_windows(xperf.stdout))
    if inventory.get(TARGET.casefold()):
        raise RuntimeError("target still appears in xperf logger inventory after stop")
    return {"query_rc": query.returncode, "query_stderr": stderr, "xperf_sha256": hashlib.sha256(xperf.stdout).hexdigest()}


def stop_approved_target(gate, report=None, report_path=None):
    command = [str(GATE), "--stop", TARGET, gate["guid"], str(gate["handle"]), str(gate["mode"])]
    if report is not None:
        report["stop_command_invoked"] = True
        report["state"] = "intervention_in_progress"
        report["stop_command_started_utc"] = utc_now()
        if report_path is not None:
            persist_report(report, report_path)
    result = subprocess.run(command, capture_output=True, timeout=30)
    stderr = decode_windows(result.stderr)
    gate_stop_match = re.search(r"(?m)^stop_result=(\d+)\s*$", stderr)
    gate_post_query_match = re.search(r"(?m)^post_stop_query=(\d+)\s*$", stderr)
    data = {
        "command": command,
        "returncode": result.returncode,
        "stdout": decode_windows(result.stdout),
        "stderr": stderr,
        "gate_stop_status": int(gate_stop_match.group(1)) if gate_stop_match else None,
        "gate_post_stop_query_status": int(gate_post_query_match.group(1)) if gate_post_query_match else None,
        "utc": utc_now(),
    }
    if report is not None:
        report["stop_result"] = data
        if report_path is not None:
            persist_report(report, report_path)
    if result.returncode != 0:
        raise RuntimeError("approved logger stop gate refused or failed")
    try:
        data["post_stop_absence"] = assert_target_absent()
    except Exception as exc:
        data["post_stop_absence_error"] = type(exc).__name__ + ": " + str(exc)
        if report is not None:
            report["stop_result"] = data
            if report_path is not None:
                persist_report(report, report_path)
        raise
    if report is not None:
        report["stop_result"] = data
        if report_path is not None:
            persist_report(report, report_path)
    return data


def assert_dxgi_destinations_after_stop(initial, current):
    expected = [entry for entry in initial["dxgi_enable_destinations"] if entry["logger"].casefold() != TARGET.casefold()]
    if current["dxgi_enable_destinations"] != expected:
        raise RuntimeError("unexpected DXGI provider enable destination changed after approved logger stop")


def failed_run_state(report, stop_completed):
    if stop_completed:
        return "partial_after_intervention"
    stop_result = report.get("stop_result")
    if stop_result is not None:
        if stop_result.get("returncode") == 0 or stop_result.get("gate_stop_status") == 0:
            return "partial_after_intervention"
        if stop_result.get("returncode") in (2, 3, 4, 64):
            return "aborted_before_intervention"
        return "intervention_outcome_unknown"
    if report.get("stop_command_invoked"):
        return "intervention_outcome_unknown"
    return "aborted_before_intervention"


def build_probe_artifact(output_dir):
    artifact = {
        "authorization": "User explicitly approved one stop of the exact historical logger 20261005T150227Z_dwm.exe_b41992e7.",
        "scope": {"target": TARGET, "dwm_process": "untouched", "other_etw_sessions": "untouched", "vendor_processes_and_services": "untouched"},
        "interpretation": {
            "scope": "current_conditions_only",
            "historical_peer_set_comparison": "not_performed",
            "historical_attribution_supported": False,
            "limitations": [
                "The runner verifies that the current DXGI enable destinations remain stable across its before cohort and immediately before STOP; it does not verify that the complete peer set matches the October 7 capture.",
                "The reviewed baseline-peers.json records the target logger configuration, not a complete historical peer inventory. October 7 Event 19 notices include RSXTraceSession, which was absent from the latest October 9 logger inventory.",
                "Stopping the target discards its current session and buffered state, so this one-way test cannot restore the original state for an A-B-A comparison.",
                "A successful result describes the effect under the peer configuration and workload present during the test. It cannot by itself identify the initiating peer for the October 7 failure.",
            ],
        },
        "generated_utc": utc_now(),
        "source_hashes": {
            "runner": sha256_file(__file__),
            "baseline_runner": sha256_file(BASELINE),
            "gate_executable": assert_binary_hash(GATE, EXPECTED_GATE_SHA256, "Trace gate"),
            "observer_executable": assert_binary_hash(OBSERVER, EXPECTED_OBSERVER_SHA256, "Event 19 observer"),
        },
    }
    (output_dir / "inputs.json").write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    return artifact


def execute(output_dir=None):
    if os.name != "nt":
        raise RuntimeError("this intervention runner is Windows-only")
    if output_dir is None:
        output_dir = ROOT / "results" / ("approved_peer_counterfactual_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:8])
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    report = {
        "schema_version": 1,
        "state": "preflight",
        "authorization_target": TARGET,
        "started_utc": utc_now(),
        "output_dir": str(output_dir),
        "stop_command_invoked": False,
    }
    stopped = False
    try:
        if not PYTHON.is_file() or not XPERF.is_file() or not TRACERPT.is_file() or not BASELINE.is_file() or not GATE.is_file() or not OBSERVER.is_file():
            raise RuntimeError("one or more required Python, WPT, runner, gate, or observer files are missing")
        assert_binary_hash(GATE, EXPECTED_GATE_SHA256, "Trace gate")
        assert_binary_hash(OBSERVER, EXPECTED_OBSERVER_SHA256, "Event 19 observer")
        report["inputs"] = build_probe_artifact(output_dir)
        space = __import__("shutil").disk_usage(output_dir)
        report["free_space_bytes_before"] = space.free
        if space.free < 500 * 1024 * 1024:
            raise RuntimeError("less than 500 MiB free; refusing to start measurement")

        initial = capture_snapshot("initial", output_dir)
        assert_target_identity(initial)
        report["initial_snapshot"] = initial
        report["state"] = "before_cohort"
        report_path = output_dir / "experiment-report.json"
        persist_report(report, report_path)

        before, before_stop, stop_result = run_before_then_intervene(
            initial,
            initial["prior_files"],
            run_before=lambda: run_cohort("before", output_dir),
            capture_before_stop=lambda: capture_snapshot("before-stop", output_dir),
            stop_target=lambda gate: _stop_with_report(gate, report, report_path),
            record_before=lambda cohort: _record_phase(report, report_path, "before_cohort", cohort),
            record_before_stop=lambda snapshot: _record_phase(report, report_path, "before_stop_snapshot", snapshot),
        )
        report["before_cohort"] = before
        report["before_stop_snapshot"] = before_stop
        report["stop_result"] = stop_result
        stopped = True
        report["state"] = "after_stop_preflight"
        post_stop = capture_snapshot("post-stop", output_dir, allow_target_absent=True)
        report["post_stop_snapshot"] = post_stop
        assert_target_absent()
        assert_dxgi_destinations_after_stop(initial, post_stop)
        report["state"] = "after_cohort"
        persist_report(report, report_path)

        after = run_cohort("after", output_dir)
        report["after_cohort"] = after
        final = capture_snapshot("final", output_dir, allow_target_absent=True)
        report["final_snapshot"] = final
        assert_target_absent()
        assert_dxgi_destinations_after_stop(initial, final)
        report["state"] = "complete"
    except Exception as exc:
        report["state"] = failed_run_state(report, stopped)
        report["error"] = type(exc).__name__ + ": " + str(exc)
    finally:
        report["completed_utc"] = utc_now()
        persist_report(report, output_dir / "experiment-report.json")
    if report["state"] != "complete":
        raise RuntimeError("counterfactual did not complete; evidence: " + str(output_dir) + "; " + report.get("error", "unknown"))
    print(json.dumps({"state": report["state"], "output_dir": str(output_dir), "before": report["before_cohort"], "after": report["after_cohort"]}, indent=2))
    return report


def _record_phase(report, report_path, key, value):
    report[key] = value
    persist_report(report, report_path)


def _stop_with_report(gate, report, report_path):
    return stop_approved_target(gate, report, report_path)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args(argv)
    execute(args.output_dir)


if __name__ == "__main__":
    main()
