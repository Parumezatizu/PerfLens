# PresentMon v2.5.1 live ETW diagnostic

This investigation uses the upstream `v2.5.1` tag at commit
`3e06c7dcb922e411bae38503b51ab501be61c37`. The staged source ZIP has the
instrumentation patch applied; a separate unified diff is staged for review
on Windows. No executable is included.

The instrumentation records ETW callback arrivals with provider GUID, event
ID, version, opcode, source timestamp, and PID/TID. It samples host QPC at each
instrumentation point and records whether PresentMon accepted the callback for
processing. Additional stages trace provider-handler entry/exit,
`TrackPresent`, `CompletePresent`, ready-queue readiness or head-of-line
blocking, output filtering, metric-ready counts, recording/CSV state, and CSV
write attempts. With `--track_etw_status`, one-second snapshots record the
PresentMon logger's cumulative event/buffer loss and buffer occupancy beside
host QPC. The TSV header includes QPC frequency.

The instrumentation is compiled only when debug tracing is enabled. In this
source tree the default is enabled for Debug and compiled out under `NDEBUG`,
so use the documented Debug configuration. Setting
`PRESENTMON_DIAG_TRACE_PATH` on a normal Release binary produces no trace.
Periodic loss snapshots are separate: they require a live real-time capture
and `--track_etw_status`. The option performs an initial status query for CSV
metadata, then the first diagnostic snapshot is expected at the first timer
tick (about one second later); a short or stalled message loop can delay it.

PresentMon obtains `EventsLost` as an aggregate logger counter. Windows does
not expose that counter by provider or event, so the snapshots cannot assign a
lost event to a provider. They allow the loss-counter deltas to be placed on
the same host-QPC timeline as provider/event callback arrivals; comparison to
the independent ETL can then narrow down which expected event sequences are
missing. They do not by themselves prove the identity of a dropped provider or
event. `EventsLost` and `BuffersLost` are cumulative session totals; difference
successive snapshots to estimate interval loss. `BuffersInUse` is a point-in-
time occupancy count. The final status in the file is queried before the
session is stopped, so it is not guaranteed to include events lost during
shutdown. No counter identifies the provider or event that was lost.

Stage IDs are stable for this patch:

| ID | Stage | `flags` or extra fields |
|---:|---|---|
| 1 | `EtwEvent` | Raw callback arrival |
| 2 | `EventProcessingDecision` | `flags=1` means accepted |
| 3 / 4 | `HandlerEnter` / `HandlerExit` | `flags` is provider class 1–17, mapped below |
| 5 | `PresentTracked` | `flags` is the PresentMon runtime enum |
| 6 / 7 | `PresentCompleteEnter` / `PresentCompleteMarked` | bit 0 lost, bit 1 failed |
| 8 | `PresentReady` | `flags` is ready prefix count |
| 9 | `PresentReadyBlocked` | bit 0 waits for Present_Stop, bit 1 flip-frame type, bit 2 frame ID |
| 10 | `PresentDequeued` | bit 0 lost, bit 1 failed |
| 11 | `OutputConsider` | bit 0 lost, bit 1 failed |
| 12 | `OutputSkip` | 1 lost/failed, 2 initial helper returned true, 3 retry helper returned true; stage 20 distinguishes the helper reason |
| 13 | `OutputEnqueue` | Queue insertion begins |
| 14 | `OutputQueueResult` | `flags` is ready metric count |
| 15 | `OutputRecordingState` | bit 0 emit, bit 1 recording, bit 2 compute average, bit 3 CSV enabled |
| 16 | `MetricsComputed` | `flags` is computed metric count |
| 17 / 18 | `CsvWriteEnter` / `CsvWriteExit` | exit: 1 CSV disabled, 2 dropped-row filter, 3 file open failed, 4 stream error; 0 means the write call returned without `ferror` |
| 19 | `EtwStatusSnapshot` | loss and buffer counters are in their named TSV columns |
| 20 | `OutputFilter` | `flags=1` non-target process, `flags=2` first present seeds swap-chain state |
| 21 | `ProviderEnable` | provider GUID, level, keyword masks, enable status, and event-filter count are recorded in named columns |
| 22 | `PresentMarkedLost` | `flags` is PresentMon's lost-reason value |
| 23 | `FirstCompleteTrigger` | triggering ETW event identity plus seed PID/TID, seed Present time/mode, and pre-flush queue counts |

Handler provider-class flag values are: 1 DxgKrnl, 2 DXGI, 3 Win32k, 4 DWM,
5 D3D9, 6 Kernel-Process/NT-Process, 7 Win7 DxgKrnl PresentHistory, 8 Event
Metadata, 9 Win7 DWM, 10 Win7 DxgKrnl BLT, 11 FLIP, 12 QUEUEPACKET, 13
VSYNCDPC, 14 MMIOFLIP, 15 Nvidia display driver, 16 Intel PresentMon, and 17
Nvidia PCL. The provider GUID and event ID columns remain the source of truth
for event identity.

The `source_timestamp` column is the provider timestamp for `EtwEvent` and
handler markers, and the present-start timestamp for present/output markers.
Use it with `stage`; `observed_qpc` is the host observation time for every
stage. The bounded in-memory ring contains event metadata only. Per-slot atomic
guards protect concurrent writes after ring wrap. It retains the latest 131,072
records; the TSV comment header reports `records_total`, `records_written`, and
`records_overwritten`, so check that field before interpreting an incomplete
sequence. The `sequence` column is this diagnostic ring's local record ordinal,
not an ETW/provider event sequence; missing ring ordinals indicate a diagnostic
record gap, not proof that ETW dropped an event. TSV output is written after
the consumer and output threads stop. No ETW event payload is recorded.

This patch adds work to the debug ETW callback and can affect timing. Use a
short capture and compare its workload with the uninstrumented baseline. A
successful CSV write marker means `WriteCsvRow` returned and the stream had no
reported error at that point; buffered data may not yet have reached disk.
The periodic snapshot also records PresentMon's overflowed-present count, which
uses the existing status query's unsynchronized counter read; interpret it as a
best-effort diagnostic. ETW logger status fields remain session-wide.

## Staged files

The Windows staging folder is
`C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\`.

- `PresentMon-v2.5.1-live-diagnostic-source.zip` — full upstream source with
  the patch applied; SHA-256 `f1a416ffbdc8705f9eac62ad4b7a0656b8ab6037eedcdab89f93acf0be691dd6`.
- `presentmon-v2.5.1-live-diagnostics.patch` — reviewable unified diff; SHA-256
  `850edd7c42bc3715035177c9b89ca9335f608d8e8aa9cd1fdd1fa13562764407`.
- `README.txt` — build and diagnostic-use note.

The patch was checked and applied to a clean archive of the pinned upstream
tag locally. It adds an `OutputFilter` stage to distinguish non-target process
filtering from first-present metric seeding, plus `PresentMarkedLost` and
`FirstCompleteTrigger` stages. With `--track_etw_status`, it stores one-second
cumulative logger-loss and buffer-occupancy snapshots. ETW provides no
provider-specific loss counter, so attribution remains inferential. The
staged `README.txt` matches the source and patch hashes and documents the Debug
and `--track_etw_status` requirements.

## Live logger mode A/B and PerfLens path check (2026-10-07)

Two matched diagnostic builds differed only in ETW logger mode. Standard
`EVENT_TRACE_REAL_TIME_MODE` accumulated 23,239 lost events and received no
target DXGI event 42/43 callbacks; adding
`EVENT_TRACE_INDEPENDENT_SESSION_MODE` reported zero loss and wrote 270 CSV
rows. An isolated PerfLens clone using the independent-session diagnostic
build passed its live CSV, Raw preservation, candidate, WPR ETL extraction, and
partial CPU/disk correlation checks. This points to cross-session ETW
`EventWrite` interference in the tested machine, but does not identify the
peer session or provider responsible. Microsoft describes the mode's session
isolation behavior in its [ETW logging mode documentation](https://learn.microsoft.com/ja-jp/windows/win32/etw/logging-mode-constants).

These are diagnostic-build results only. The official packaged PresentMon
binary remains unchanged. A reverse-order repeat reproduced the same outcome:
IndependentSession first received and processed 267 target events each for
DXGI IDs 42 and 43, with zero reported loss and 265 CSV rows; standard realtime
second received none of those callbacks despite 269 of each in the independent
ETL, and its aggregate loss counter rose from 3,962 to 29,845 by the
end-of-capture snapshot. In the successful run, source-timestamp inter-event
intervals from the live callbacks and ETL matched in order within 0.5
microseconds; this compares event timestamps, not callback arrival times. This places the
standard-mode failure before PresentMon's callback and supports cross-session
ETW `EventWrite` interference, without naming the peer session/provider.
Read-only peer attribution and package verification remain open in
`ops/BACKLOG.md`. Full measurements and limitations are in
[`WIN-001-2026-10-06.md`](WIN-001-2026-10-06.md).

The matched build difference was independently verified from the saved Windows
build scripts and records. The standard and independent variants start from
byte-identical diagnostic C++ input (SHA-256
`13de1d6dcd61f600af2fcc182b0ef509ccfcd11455679b9da9a8d8b3cac537ab`) and
the same Debug instrumentation files. Both disable the DXGI event-ID filter;
only the independent variant adds
`EVENT_TRACE_INDEPENDENT_SESSION_MODE` to the live `LogFileMode`. Each build
record reports exit code 0, and the reverse-order report captures the actual
logger mode at runtime. Binary hashes and paths are recorded in the dated
WIN-001 investigation. This verifies the mode-specific A/B, while the peer
session/provider that triggers the standard-mode failure remains unidentified.

## Build prerequisite and command

The Windows machine needs Visual Studio 2022 Build Tools with the **Desktop
development with C++** workload, MSVC v143, and a Windows 10/11 SDK. The
upstream build guide says the standalone console application requires Visual
Studio only; CMake, Node.js, WiX, vcpkg, and CEF are not needed for this target.
The user authorized this toolchain's installation on the Windows test machine.
The diagnostic patch was subsequently built in Debug and exercised over the
authorized SSH connection on 2026-10-07. The reproducible build command remains
below; exact run evidence and findings are in
[`WIN-001-2026-10-06.md`](WIN-001-2026-10-06.md).

From a Visual Studio Developer PowerShell opened in the staging folder, run:

```powershell
Expand-Archive -LiteralPath .\PresentMon-v2.5.1-live-diagnostic-source.zip -DestinationPath .\src
Set-Location .\src
msbuild.exe /m /p:Platform=x64 /p:Configuration=Debug .\PresentMon\ConsoleApplication.sln
```

The expected console binary is `src\build\Debug\PresentMon-2.5.1-x64.exe`.
For the live run, set `PRESENTMON_DIAG_TRACE_PATH` to a unique TSV path before
starting the binary, use the same workload/capture arguments as the baseline,
and include `--track_etw_status` to collect one-second logger-loss snapshots.
Use a unique session name and do not pass options that stop an existing
session. The TSV stage ID/flag mapping is documented above.

Do not stop or reconfigure the existing AMD/Intel processes or ETW sessions
during a reproduction. Existing processes and loggers were inspected
read-only and left running during the recorded comparison.
