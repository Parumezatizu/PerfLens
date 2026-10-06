#!/usr/bin/env python3
"""Exercise ownership-safe WPR recovery against real Windows sessions."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _wpr_path() -> Path:
    import shutil

    found = shutil.which("wpr.exe") or shutil.which("wpr")
    if found:
        return Path(found)
    for variable in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(variable)
        if base:
            candidate = Path(base) / "Windows Kits" / "10" / "Windows Performance Toolkit" / "wpr.exe"
            if candidate.is_file():
                return candidate
    candidate = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "wpr.exe"
    if candidate.is_file():
        return candidate
    raise FileNotFoundError("wpr.exe was not found")


def _status(executable: Path, instance: str | None = None) -> tuple[int, str]:
    command = [str(executable), "-status"]
    if instance:
        command.extend(("-instancename", instance))
    result = subprocess.run(command, shell=False, capture_output=True, text=True, timeout=10.0, check=False)
    return result.returncode, "\n".join(part for part in (result.stdout, result.stderr) if part)


def _child(root: Path, output: Path, session_id: str) -> int:
    sys.path.insert(0, str(root / "src"))
    from perflens.wpr_collector import WprMemoryCollector

    profile = root / "src" / "perflens" / "components" / "wpr" / "StutterLight.wprp"
    sessions = output / "owned_sessions"
    collector = WprMemoryCollector(
        profile_path=profile,
        recovery_root=sessions,
        recovery_grace_seconds=0,
        register_exit_cleanup=True,
    )
    etl_path = sessions / session_id / "wpr_aborted.etl"
    handle = collector.start(session_id, cleanup_etl_path=etl_path)
    if not handle.started or handle.ownership_record_path is None:
        _write_json(output / "child-ready.json", {
            "started": False,
            "status": handle.status,
            "message": handle.message,
            "pid": os.getpid(),
        })
        return 3
    _write_json(output / "child-ready.json", {
        "started": True,
        "status": handle.status,
        "pid": os.getpid(),
        "instance_name": handle.instance_name,
        "record_path": str(handle.ownership_record_path),
        "etl_path": str(etl_path),
        "started_at_utc_ns": handle.started_at_utc_ns,
        "wpr_version": handle.wpr_version,
        "measured_buffer_memory_bytes": handle.measured_buffer_memory_bytes,
    })
    deadline = time.monotonic() + 60.0
    while time.monotonic() < deadline and not (output / "kill-child").exists():
        time.sleep(0.05)
    return 0


def _foreign_logger_check(root: Path, output: Path, wpr: Path, session_id: str) -> dict[str, Any]:
    from perflens.wpr_collector import WprMemoryCollector
    from perflens.wpr_ownership import WprOwnershipRecord, current_machine_id, current_user_id, write_record_exclusive

    profile = root / "src" / "perflens" / "components" / "wpr" / "StutterLight.wprp"
    foreign_name = "PerfLens-" + uuid.uuid4().hex
    foreign_etl = output / "foreign-session.etl"
    start = subprocess.run(
        [str(wpr), "-start", f"{profile}!StutterLight.light", "-instancename", foreign_name],
        shell=False, capture_output=True, text=True, timeout=30.0, check=False,
    )
    if start.returncode != 0:
        verifier = WprMemoryCollector(
            executable_path=wpr,
            profile_path=profile,
            recovery_root=output / "failed_start_probe_empty_root",
            register_exit_cleanup=False,
        )
        failed_start_state = verifier._query_instance_state(wpr, foreign_name)
        cleanup_text = (
            "no stop attempted because a failed start does not prove ownership; "
            f"verified exact logger state={failed_start_state}"
        )
        raise RuntimeError(
            f"Could not confirm the unique test logger start ({cleanup_text}): "
            f"{start.stdout} {start.stderr}"
        )

    marker_root = output / "foreign_marker_sessions"
    marker_session = "foreign-marker-" + uuid.uuid4().hex[:12]
    record: WprOwnershipRecord | None = None
    cleanup_result: subprocess.CompletedProcess[str] | None = None
    cleanup_error: str | None = None
    recovery = None
    foreign_state = "unknown"
    foreign_status_code = -1
    foreign_status = ""
    preserved = False
    post_cleanup_state = "unknown"
    try:
        record = WprOwnershipRecord(
            session_id=marker_session,
            instance_name=foreign_name,
            owner_pid=4_294_967_294,
            owner_creation_filetime=638_950_000_000_000_000,
            created_utc_ns=time.time_ns() - 180_000_000_000,
            machine_id=current_machine_id(),
            user_id=current_user_id(),
            profile_sha256=_digest(profile),
            # This models a crash/collision before PerfLens can durably confirm
            # that its own WPR start returned success. Recovery must fail closed
            # even though a same-name logger is active.
            state="starting",
        )
        marker_path = marker_root / marker_session / "wpr_recovery.json"
        write_record_exclusive(marker_path, record)
        collector = WprMemoryCollector(
            executable_path=wpr,
            profile_path=profile,
            recovery_root=marker_root,
            recovery_grace_seconds=0,
            register_exit_cleanup=False,
        )
        recovery = collector.recovery_outcomes[0] if collector.recovery_outcomes else None
        foreign_state = collector._query_instance_state(wpr, foreign_name)
        foreign_status_code, foreign_status = _status(wpr, foreign_name)
        preserved = foreign_state == "active" and "not recording" not in foreign_status.casefold()
    except Exception as exc:
        cleanup_error = f"foreign logger protection probe failed: {type(exc).__name__}: {exc}"
    finally:
        try:
            cleanup_result = subprocess.run(
                [str(wpr), "-stop", str(foreign_etl), "PerfLens E2E foreign logger cleanup", "-instancename", foreign_name],
                shell=False, capture_output=True, text=True, timeout=60.0, check=False,
            )
            if cleanup_result.returncode != 0:
                cleanup_error = (cleanup_error or "") + (
                    f"; cleanup returned {cleanup_result.returncode}: "
                    f"{(cleanup_result.stdout + ' ' + cleanup_result.stderr)[:1536]}"
                )
        except (OSError, subprocess.SubprocessError) as exc:
            cleanup_error = (cleanup_error or "") + f"; exact-instance cleanup failed: {type(exc).__name__}"
        try:
            from perflens.wpr_collector import WprMemoryCollector

            verifier = WprMemoryCollector(
                executable_path=wpr,
                profile_path=profile,
                recovery_root=output / "foreign_cleanup_probe_empty_root",
                recovery_grace_seconds=0,
                register_exit_cleanup=False,
            )
            post_cleanup_state = verifier._query_instance_state(wpr, foreign_name)
        except Exception as exc:
            post_cleanup_state = f"verification_failed:{type(exc).__name__}"

    if post_cleanup_state != "inactive":
        cleanup_error = (cleanup_error or "") + f"; foreign test logger remains {post_cleanup_state}"
    return {
        "instance_name": foreign_name,
        "stale_marker_instance": record.instance_name if record else None,
        "foreign_logger_matches_marker_name": bool(record and record.instance_name == foreign_name),
        "stale_marker_recovery_status": recovery.status if recovery else "no_recovery_outcome",
        "foreign_instance_state_during_recovery": foreign_state,
        "foreign_status_exit_code": foreign_status_code,
        "foreign_status_output": foreign_status[:2048],
        "foreign_preserved_while_recovery_ran": preserved,
        "cleanup_returncode": cleanup_result.returncode if cleanup_result is not None else None,
        "cleanup_inactive_state": post_cleanup_state,
        "cleanup_etl_size_bytes": foreign_etl.stat().st_size if foreign_etl.is_file() else None,
        "cleanup_etl_sha256": _digest(foreign_etl) if foreign_etl.is_file() else None,
        "cleanup_error": cleanup_error,
    }


def run_parent(root: Path, output: Path) -> dict[str, Any]:
    if os.name != "nt":
        raise RuntimeError("Real WPR recovery requires Windows")
    sys.path.insert(0, str(root / "src"))
    from perflens.wpr_collector import WprMemoryCollector
    from perflens.wpr_ownership import read_record

    wpr = _wpr_path()
    profile = root / "src" / "perflens" / "components" / "wpr" / "StutterLight.wprp"
    if not profile.is_file():
        raise FileNotFoundError(profile)
    initial_code, initial_status = _status(wpr)
    if initial_code != 0 or "not recording" not in initial_status.casefold():
        raise RuntimeError("Refusing WPR recovery test because a WPR session is already active or status is unknown")

    test_root = output / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_wpr_recovery_" + uuid.uuid4().hex[:8])
    test_root.mkdir(parents=True)
    foreign = _foreign_logger_check(root, test_root, wpr, "foreign-check")

    owned_sessions = test_root / "owned_sessions"
    owned_sessions.mkdir()
    session_id = "abrupt-owner-" + uuid.uuid4().hex[:12]
    child_ready_path = test_root / "child-ready.json"
    child_command = [sys.executable, str(Path(__file__).resolve()), "--child", session_id,
                     "--root", str(root), "--output", str(test_root)]
    child_log = (test_root / "child.log").open("wb")
    child = subprocess.Popen(
        child_command, cwd=str(root), stdout=child_log, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    child_record = None
    recovery_outcome = None
    recovery_detail: dict[str, Any] | None = None
    cleanup_result: dict[str, Any] | None = None
    try:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline and not child_ready_path.is_file():
            if child.poll() is not None:
                raise RuntimeError(f"WPR owner child exited before start, returncode={child.returncode}")
            time.sleep(0.05)
        if not child_ready_path.is_file():
            raise TimeoutError("WPR owner child did not report startup")
        child_ready = json.loads(child_ready_path.read_text(encoding="utf-8"))
        if not child_ready.get("started"):
            raise RuntimeError(f"Child WPR start failed: {child_ready}")
        record_path = Path(child_ready["record_path"])
        instance_name = child_ready["instance_name"]
        active_collector = WprMemoryCollector(
            executable_path=wpr, profile_path=profile, recovery_root=owned_sessions,
            recovery_grace_seconds=0, register_exit_cleanup=False,
        )
        active_outcome = active_collector.recovery_outcomes[0]
        active_instance_state = active_collector._query_instance_state(wpr, instance_name)
        active_owner_preserved = active_outcome.status == "owner_still_active" and active_instance_state == "active"

        child.kill()
        child.wait(timeout=10.0)
        child_record = read_record(record_path)
        state_after_death = WprMemoryCollector(
            executable_path=wpr, profile_path=profile, recovery_root=owned_sessions,
            recovery_grace_seconds=0, register_exit_cleanup=False,
        )
        recovery_outcome = state_after_death.recovery_outcomes[0] if state_after_death.recovery_outcomes else None
        record_after_recovery = read_record(record_path)
        inactive_state = state_after_death._query_instance_state(wpr, instance_name)
        etl_path = Path(child_ready["etl_path"])
        recovery_passed = (
            recovery_outcome is not None
            and recovery_outcome.status == "recovered"
            and record_after_recovery.state == "recovered"
            and etl_path.is_file()
            and etl_path.stat().st_size > 0
            and inactive_state == "inactive"
        )
        recovery_detail = {
            "child_pid": child_ready["pid"],
            "child_returncode_after_kill": child.returncode,
            "instance_name": instance_name,
            "record_path": str(record_path),
            "record_state_after_abrupt_death": child_record.state,
            "active_owner_recovery_status": active_outcome.status,
            "active_instance_state": active_instance_state,
            "active_owner_preserved": active_owner_preserved,
            "recovery_outcome": as_dict(recovery_outcome),
            "record_state_after_recovery": record_after_recovery.state,
            "instance_state_after_recovery": inactive_state,
            "recovery_etl_path": str(etl_path),
            "recovery_etl_size_bytes": etl_path.stat().st_size if etl_path.is_file() else None,
            "recovery_etl_sha256": _digest(etl_path) if etl_path.is_file() else None,
            "abrupt_recovery_passed": recovery_passed,
        }
    finally:
        if child.poll() is None:
            # Prefer the child's ownership-checked atexit path when the
            # harness aborts before its deliberate abrupt-kill phase.
            (test_root / "kill-child").write_text("stop\n", encoding="ascii")
            try:
                child.wait(timeout=10.0)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=10.0)
        child_log.close()
        record_path = owned_sessions / session_id / "wpr_recovery.json"
        ready: dict[str, Any] = {}
        if child_ready_path.is_file():
            try:
                ready = json.loads(child_ready_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                ready = {}
        instance_name = ready.get("instance_name") if ready.get("started") else None
        record = None
        record_error = None
        if record_path.is_file() and not record_path.is_symlink():
            try:
                record = read_record(record_path)
                instance_name = instance_name or record.instance_name
            except (OSError, UnicodeError, TypeError, ValueError, json.JSONDecodeError) as exc:
                record_error = type(exc).__name__
        recovery_cleanup = None
        if record is not None and record.state in {"recording", "recovery_failed"} and child.poll() is not None:
            cleanup_collector = WprMemoryCollector(
                executable_path=wpr, profile_path=profile,
                recovery_root=owned_sessions, recovery_grace_seconds=0,
                register_exit_cleanup=False,
            )
            recovery_cleanup = next(
                (item for item in cleanup_collector.recovery_outcomes
                 if item.session_id == session_id),
                None,
            )
            try:
                record = read_record(record_path)
            except (OSError, UnicodeError, TypeError, ValueError, json.JSONDecodeError) as exc:
                record_error = type(exc).__name__
                record = None
        if instance_name:
            verifier = WprMemoryCollector(
                executable_path=wpr, profile_path=profile,
                recovery_root=test_root / "cleanup_verification_empty_root",
                register_exit_cleanup=False,
            )
            instance_state = verifier._query_instance_state(wpr, instance_name)
            cleanup_result = {
                "record_state": record.state if record is not None else (
                    "removed_after_orderly_stop" if record_error is None else "unreadable"
                ),
                "record_error": record_error,
                "instance_state": instance_state,
                "recovery_outcome": as_dict(recovery_cleanup),
            }
            if child.poll() is None or instance_state != "inactive":
                cleanup_result["error"] = (
                    "ownership was not confirmed; test logger was left untouched"
                    if record is not None and record.state not in {"recording", "recovery_failed", "recovered", "inactive"}
                    else "test-owned WPR instance remains active after harness cleanup"
                )
        else:
            final_code, final_status = _status(wpr)
            cleanup_result = {
                "record_state": "missing" if record_error is None else "unreadable",
                "record_error": record_error,
                "global_wpr_status_exit_code": final_code,
                "global_wpr_status": final_status[:1024],
            }
            if final_code != 0 or "not recording" not in final_status.casefold():
                cleanup_result["error"] = "WPR remains active but its exact instance ownership cannot be verified"
        if cleanup_result is not None:
            _write_json(test_root / "harness_cleanup.json", cleanup_result)

    if recovery_detail is None:
        raise RuntimeError(
            "WPR owner crash-recovery scenario did not reach its result assertions; "
            f"inspect {test_root / 'harness_cleanup.json'} and child.log"
        )

    report = {
        "schema_version": 1,
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "windows_session_id": _process_session_id(os.getpid()),
        "wpr_executable": str(wpr),
        "wpr_version_status": initial_status[:1024],
        "foreign_session_protection": foreign,
        "active_owner_and_abrupt_recovery": recovery_detail,
        "recovery_pass": recovery_detail["abrupt_recovery_passed"] and recovery_detail["active_owner_preserved"],
        "foreign_protection_pass": (
            foreign["foreign_preserved_while_recovery_ran"]
            and foreign["cleanup_returncode"] == 0
            and foreign["cleanup_inactive_state"] == "inactive"
            and (foreign["cleanup_etl_size_bytes"] or 0) > 0
            and foreign["cleanup_error"] is None
        ),
        "harness_cleanup": cleanup_result,
        "pass": False,
    }
    report["pass"] = (
        report["recovery_pass"]
        and report["foreign_protection_pass"]
        and not (cleanup_result and cleanup_result.get("error"))
    )
    report_path = test_root / "wpr_recovery_results.json"
    _write_json(report_path, report)
    print(report_path)
    print(json.dumps({"pass": report["pass"], "recovery_pass": report["recovery_pass"],
                      "foreign_protection_pass": report["foreign_protection_pass"],
                      "results": str(report_path)}, ensure_ascii=False))
    return report


def as_dict(value: Any) -> Any:
    from dataclasses import asdict

    return asdict(value) if value is not None else None


def _process_session_id(pid: int) -> int | None:
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    session_id = ctypes.c_uint32()
    kernel32.ProcessIdToSessionId.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
    kernel32.ProcessIdToSessionId.restype = ctypes.c_int
    return int(session_id.value) if kernel32.ProcessIdToSessionId(pid, ctypes.byref(session_id)) else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--child", help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = args.output.resolve()
    if args.child:
        return _child(root, output, args.child)
    try:
        report = run_parent(root, output)
    except Exception as exc:
        output.mkdir(parents=True, exist_ok=True)
        path = output / "last-wpr-recovery-error.json"
        _write_json(path, {"error": type(exc).__name__, "message": str(exc)})
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        print(path, file=sys.stderr)
        return 1
    return 0 if report["pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
