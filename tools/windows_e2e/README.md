# Windows live PresentMon / WPR E2E

This test uses a small, visible D3D11/DXGI swap-chain process. It does not
install a game, contact the network, or require the Windows SDK. The workload
uses Python's standard-library `ctypes` to call `D3D11CreateDeviceAndSwapChain`
and `IDXGISwapChain.Present`, paces frames at about 60 Hz from QPC, and inserts
one 250 ms delay after its baseline has formed.

`RUN_TEST.cmd` runs direct PresentMon producer probes, the PerfLens Stutter
Light end-to-end capture, and the abrupt-owner recovery integration check:

1. It runs PresentMon by itself against the same real workload first. The
stdout bytes, encoding, header, frame count, QPC column, stderr loss report,
and exit code are preserved so a producer/session problem can be distinguished
from PerfLens pipe/parser behavior.
2. It separately starts PresentMon by process name before launching a new
visible DXGI workload. This isolates target process-start ordering from PID
selection and saves stdout ETW status plus logger snapshots.
3. It starts `SessionOrchestrator` with the bundled PresentMon 2.5.1 executable
and Stutter Light WPR preset. It compares the live parser row count to the Raw
CSV, joins every real candidate back to the exact PID/QPC/FrameTime row, checks
QPC/UTC alignment, runs the staged TraceProcessing extractor, and stores the
correlation result and capture-time process/resource samples.
4. It starts a named WPR session in a child Python process, verifies that a
   second PerfLens instance preserves the live owner, forcibly terminates the
   owner process, and verifies startup recovery stops only that exact stale
   instance. A separate live foreign WPR logger uses the same PerfLens-shaped
   instance name as an unconfirmed `starting` marker; recovery must leave it
   active. If WPR start itself is ambiguous, the harness does not try to stop
   the logger because a failed start is not proof of ownership.

The test needs a logged-on interactive Windows user so the visible swap-chain
window is composed by that desktop. If launched from SSH, start the script via
Task Scheduler with an Interactive logon principal. Run it from an elevated
interactive token if WPR reports access denied. The script does not ask WPR to
stop any session whose unique instance name it did not create.

Results are written under `results\` and include `results.json`, raw session
artifacts, the workload's per-frame QPC CSV, WPR recovery outcomes, and text
summaries plus a workload cleanup record even when setup fails. Resource
samples are taken every 200 ms from after capture startup
through the stop request (excluding WPR stop and ETW post-processing), check
process creation time to reject PID reuse, and report the peak working set. If
the recovery harness aborts, its `finally` path requests the child's
ownership-checked shutdown and verifies or recovers only the child's confirmed
stale record. A nonzero exit code means an acceptance check did not pass;
inspect the JSON and logs rather than treating a fixture/replay as live
acceptance.

The manual UAC aggregation helper is covered by `test_manual_uac_json.ps1`.
Run it with Windows PowerShell 5.1:

```powershell
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tools\windows_e2e\test_manual_uac_json.ps1
```

The corresponding pytest wrapper runs it automatically on Windows and skips
it on other platforms.
