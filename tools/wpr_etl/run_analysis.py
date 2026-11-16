#!/usr/bin/env python3
"""Safely extract a WPR ETL on Windows, download the raw export, and analyze it."""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_ROOT = REPO_ROOT / "tools" / "wpr_etl"
WINDOWS_ROOT = TOOL_ROOT / "windows"
PROJECT_FILE = WINDOWS_ROOT / "WprEtlExtractor.csproj"
WINDOWS_SCRIPT = WINDOWS_ROOT / "extract-windows.ps1"
DEFAULT_TRACE = r"C:\Users\Parumezatizu\Documents\WPR Files\DESKTOP-97DRT2H.10-02-2026.21-37-23.etl"
DEFAULT_HOST = "Parumezatizu@100.90.196.126"
DEFAULT_REMOTE_ROOT = r"C:\Users\Parumezatizu\AppData\Local\PerfLens\wpr_etl"
EVENT_COLUMNS = [
    "timestamp", "duration", "severity", "category", "process", "thread_id",
    "cpu_usage", "ready_time", "io_type", "io_time", "service_time", "path",
    "hard_fault_count", "notes",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=DEFAULT_HOST, help="SSH user@Windows-host")
    parser.add_argument("--trace-path", default=DEFAULT_TRACE, help="Read-only ETL path on Windows")
    parser.add_argument("--remote-root", default=DEFAULT_REMOTE_ROOT)
    parser.add_argument("--output-dir", type=Path, help="Output directory (default: artifacts/wpr_etl/<UTC timestamp>)")
    parser.add_argument("--raw-dir", type=Path, help="Analyze an existing downloaded raw export without contacting Windows")
    parser.add_argument("--inventory-only", action="store_true", help="Collect Windows/WPA inventory without opening the ETL")
    parser.add_argument("--dotnet", help="Path to the .NET 8 SDK host; defaults to DOTNET or PATH")
    parser.add_argument("--max-private-memory-gb", type=float, default=22.0)
    parser.add_argument("--min-available-ram-gb", type=float, default=2.0)
    parser.add_argument("--min-available-commit-gb", type=float, default=4.0)
    parser.add_argument("--start-available-ram-gb", type=float, default=6.0)
    parser.add_argument("--start-available-commit-gb", type=float, default=24.0)
    return parser.parse_args()


def run_checked(command: list[str], *, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        check=False,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def ps_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def encoded_powershell(script: str) -> str:
    return base64.b64encode(script.encode("utf-16le")).decode("ascii")


def ssh_powershell(host: str, script: str, *, capture: bool = True) -> subprocess.CompletedProcess[str]:
    command = [
        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host,
        "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand "
        + encoded_powershell(script),
    ]
    return run_checked(command, capture=capture)


def stage_tool(host: str, remote_root: str, *, with_extractor: bool, dotnet: str | None) -> None:
    remote_forward = remote_root.replace("\\", "/")
    setup = (
        f"$r={ps_literal(remote_root)}; "
        "New-Item -ItemType Directory -Force -Path $r, (Join-Path $r 'tool'), "
        "(Join-Path $r 'tool\\publish\\win-x64') | Out-Null"
    )
    result = ssh_powershell(host, setup)
    if result.returncode != 0:
        raise RuntimeError(f"Could not prepare Windows tool directory: {result.stderr}")

    if with_extractor:
        sdk = dotnet or os.environ.get("DOTNET") or shutil.which("dotnet")
        if not sdk:
            raise RuntimeError("A .NET 8 SDK is required to publish the Windows extractor; install it or pass --dotnet.")
        publish_dir = WINDOWS_ROOT / "publish" / "win-x64"
        publish = run_checked([
            sdk, "publish", str(PROJECT_FILE), "-c", "Release", "-r", "win-x64",
            "--self-contained", "false", "-o", str(publish_dir),
        ])
        if publish.returncode != 0:
            raise RuntimeError(f"Windows extractor publish failed with exit code {publish.returncode}.")
        executable = publish_dir / "WprEtlExtractor.exe"
        if not executable.is_file():
            raise RuntimeError(f"Published extractor not found: {executable}")
        copy = run_checked([
            "scp", "-r", str(publish_dir) + "/.",
            f"{host}:{remote_forward}/tool/publish/win-x64/",
        ])
        if copy.returncode != 0:
            raise RuntimeError("Could not upload the Windows extractor to the user's LocalAppData directory.")

    script_copy = run_checked([
        "scp", str(WINDOWS_SCRIPT), f"{host}:{remote_forward}/tool/extract-windows.ps1",
    ])
    if script_copy.returncode != 0:
        raise RuntimeError("Could not upload the Windows PowerShell extraction script.")


def copy_remote_file(host: str, windows_path: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    remote_path = windows_path.replace("\\", "/")
    result = run_checked(["scp", f"{host}:{remote_path}", str(destination)])
    if result.returncode != 0:
        raise RuntimeError(f"Could not download Windows log: {windows_path}")


def write_not_analyzed(
    output_dir: Path,
    reason: str,
    inventory: dict | None,
    *,
    partial_output_removed: bool = False,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "events.csv").write_text(",".join(EVENT_COLUMNS) + "\n", encoding="utf-8", newline="\n")
    (output_dir / "cause_summary.csv").write_text(
        "category,count,share_percent,median_duration_ms,p95_duration_ms,p99_duration_ms,max_duration_ms\n",
        encoding="utf-8",
        newline="\n",
    )
    report = [
        "# WPR ETL analysis",
        "",
        "## Status",
        "",
        "The ETL was not fully extracted, so no candidate count or cause percentage is reported.",
        "",
        f"Reason: {reason}",
        "",
        "The ETL was treated as read-only.",
        "",
        "PresentMon was not captured alongside this trace; any events produced by a later successful run will be ETW stutter candidates, not verified frame-time stutters.",
    ]
    if partial_output_removed:
        report.insert(9, "The Windows launcher removed its unique partial raw directory after the safety stop.")
    if inventory:
        store = inventory.get("store_wpa_packages", [])
        legacy = inventory.get("legacy_wpt_binaries", [])
        report.extend(["", "## Windows tools", ""])
        for package in store:
            wpa = package.get("wpa") or {}
            exporter = package.get("wpaexporter") or {}
            report.append(f"- Store WPA package {package.get('package_version')}; WPA {wpa.get('file_version')}; WPAExporter {exporter.get('file_version')}.")
        for binary in legacy:
            name = binary.get("path", "").replace("\\", "/").rsplit("/", 1)[-1]
            report.append(f"- Legacy {name}: {binary.get('file_version')}.")
        report.append(f"- ETL size: {inventory.get('source_size_bytes')} bytes.")
    (output_dir / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8", newline="\n")
    status = {
        "analysis_status": "not_extracted",
        "reason": reason,
        "inventory": inventory,
        "presentmon_available": False,
        "partial_output_removed": partial_output_removed,
    }
    (output_dir / "status.json").write_text(json.dumps(status, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    args = parse_args()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output_dir = (args.output_dir or REPO_ROOT / "artifacts" / "wpr_etl" / stamp).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    if args.raw_dir:
        raw_dir = args.raw_dir.resolve()
        if not (raw_dir / "metadata.json").is_file():
            raise SystemExit(f"Raw export metadata not found: {raw_dir / 'metadata.json'}")
        analyzer = TOOL_ROOT / "analyze.py"
        return subprocess.run([sys.executable, str(analyzer), "--raw-dir", str(raw_dir), "--output-dir", str(output_dir)]).returncode

    stage_tool(args.host, args.remote_root, with_extractor=not args.inventory_only, dotnet=args.dotnet)
    remote_script = args.remote_root.rstrip("\\/") + r"\tool\extract-windows.ps1"
    script_call = (
        f"& {ps_literal(remote_script)} -TracePath {ps_literal(args.trace_path)} "
        f"-OutputRoot {ps_literal(args.remote_root)} "
        f"-MaxPrivateMemoryGB ([double]::Parse({ps_literal(str(args.max_private_memory_gb))},[Globalization.CultureInfo]::InvariantCulture)) "
        f"-MinAvailableRamGB ([double]::Parse({ps_literal(str(args.min_available_ram_gb))},[Globalization.CultureInfo]::InvariantCulture)) "
        f"-MinAvailableCommitGB ([double]::Parse({ps_literal(str(args.min_available_commit_gb))},[Globalization.CultureInfo]::InvariantCulture)) "
        f"-StartAvailableRamGB ([double]::Parse({ps_literal(str(args.start_available_ram_gb))},[Globalization.CultureInfo]::InvariantCulture)) "
        f"-StartAvailableCommitGB ([double]::Parse({ps_literal(str(args.start_available_commit_gb))},[Globalization.CultureInfo]::InvariantCulture))"
    )
    if args.inventory_only:
        script_call += " -InventoryOnly"

    command = [
        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", args.host,
        "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand "
        + encoded_powershell(script_call),
    ]
    remote = run_checked(command, capture=True)
    stdout = remote.stdout or ""
    stderr = remote.stderr or ""
    (output_dir / "windows-extraction.stdout.txt").write_text(stdout, encoding="utf-8")
    (output_dir / "windows-extraction.stderr.txt").write_text(stderr, encoding="utf-8")
    inventory_match = re.search(r"Inventory written:\s*(.+)", stdout)
    inventory = None
    windows_meta = output_dir / "windows_metadata"
    windows_meta.mkdir(exist_ok=True)
    if inventory_match:
        inventory_path = inventory_match.group(1).strip()
        local_inventory = windows_meta / "environment_inventory.json"
        try:
            copy_remote_file(args.host, inventory_path, local_inventory)
            inventory = json.loads(local_inventory.read_text(encoding="utf-8-sig"))
        except (RuntimeError, json.JSONDecodeError, OSError):
            pass
    for label, filename in (("Extractor log", "extractor.log"), ("Result", "extractor-result.json")):
        match = re.search(rf"{label}:\s*(.+)", stdout)
        if match:
            try:
                copy_remote_file(args.host, match.group(1).strip(), windows_meta / filename)
            except RuntimeError:
                pass

    if remote.returncode != 0:
        reason = "Windows safety preflight or extraction returned a nonzero exit code. See windows-extraction.stderr.txt and windows_metadata/environment_inventory.json."
        if stderr.strip():
            reason += " PowerShell reported: " + " ".join(stderr.strip().split())
        log_path = windows_meta / "extractor.log"
        log_text = log_path.read_text(encoding="utf-8-sig", errors="replace") if log_path.is_file() else ""
        write_not_analyzed(output_dir, reason, inventory, partial_output_removed="Safety stop:" in log_text)
        print(f"Extraction did not complete; no ETL analysis was generated. Details: {output_dir}", file=sys.stderr)
        return remote.returncode or 1

    if args.inventory_only:
        write_not_analyzed(output_dir, "Inventory-only mode was selected; the ETL was not opened.", inventory)
        status = json.loads((output_dir / "status.json").read_text(encoding="utf-8"))
        status["analysis_status"] = "inventory_only"
        (output_dir / "status.json").write_text(json.dumps(status, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(f"Windows inventory saved under {windows_meta}")
        return 0

    raw_match = re.search(r"Extraction complete:\s*(.+)", stdout)
    if not raw_match:
        reason = "Windows returned success without an extraction directory path; see the saved stdout/stderr logs."
        stopped_by_resource_guard = "Safety stop:" in stderr or "Safety stop:" in stdout
        write_not_analyzed(output_dir, reason, inventory, partial_output_removed=stopped_by_resource_guard)
        return 1

    remote_raw = raw_match.group(1).strip()
    raw_dir = output_dir / "raw_export"
    raw_dir.mkdir(exist_ok=True)
    remote_source = remote_raw.replace("\\", "/").rstrip("/") + "/."
    download = run_checked(["scp", "-r", f"{args.host}:{remote_source}", str(raw_dir)])
    if download.returncode != 0:
        reason = "Windows extraction completed, but raw export download failed. The complete remote export remains in LocalAppData."
        write_not_analyzed(output_dir, reason, inventory)
        return 1

    raw_metadata = raw_dir / "metadata.json"
    if not raw_metadata.is_file():
        nested = next(raw_dir.glob("raw-*/metadata.json"), None)
        if nested:
            raw_dir = nested.parent
        else:
            write_not_analyzed(output_dir, "Downloaded raw export lacks metadata.json.", inventory)
            return 1

    analyzer = TOOL_ROOT / "analyze.py"
    return subprocess.run([sys.executable, str(analyzer), "--raw-dir", str(raw_dir), "--output-dir", str(output_dir)]).returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"wpr_etl: {error}", file=sys.stderr)
        raise SystemExit(1) from error
