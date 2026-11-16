from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
POWERSHELL_TEST = ROOT / "tools" / "windows_e2e" / "test_manual_uac_json.ps1"


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows PowerShell 5.1")
def test_manual_uac_json_aggregation_with_windows_powershell_51() -> None:
    powershell = shutil.which("powershell.exe")
    assert powershell is not None, "Windows PowerShell 5.1 is required for this test"

    result = subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(POWERSHELL_TEST),
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "PASS: UTF-8 JSON parsing and child-result aggregation" in result.stdout
