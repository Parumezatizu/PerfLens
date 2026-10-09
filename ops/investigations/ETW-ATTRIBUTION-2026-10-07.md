# ETW delivery attribution — 2026-10-07

## Verified finding and remaining boundary

The failing delivery includes DXGI provider
`{ca11c036-0102-4a2d-a6ad-f03cfed5d3c9}` events 42/43, before PresentMon's
callback. Kernel-EventTracing event 19 reports `StatusCode=0xC0000017`
(`STATUS_NO_MEMORY`) for the existing DWM-named and RSX sessions and our
healthy standard session. IndependentSession receives the target events.
This is provider/event evidence, unlike the older logger-wide loss counters.
It does **not** uniquely identify the original failing peer: the controls below
show that a healthy standard session also gets a lost-event notice when another
session rejects an event. Existing peers/processes were never stopped or
reconfigured. These experiments did not modify product code; the bundled
PresentMon remains unchanged. A later preventive collector fix is described below.

Microsoft documents [cross-session failure isolation](https://learn.microsoft.com/en-us/windows/win32/etw/logging-mode-constants)
and warns that real-time sessions without consumers eventually reject events.
The same-status controlled experiment below reproduces both behaviors.
`STATUS_NO_MEMORY` here describes ETW's event-write failure; it does not prove
system-wide RAM exhaustion or connect the result to sshd's reported memory use.
Read-only Windows provider metadata identifies Event 19 as task
`ETW_TASK_LOST_EVENT`, but supplies no message/template that names the
rejected pipeline stage. No synchronized available-memory, commit, or
page-file counters for the October 7 failure were found in the retained
artifacts, so the status cannot be correlated with whole-system memory
pressure. A bounded Event Log query of System and the two installed
Resource-Exhaustion channels for the capture interval returned no matching
records; its saved script misclassified the localized no-match exception as
`query_error`. This means only that those filters returned no retained event,
not that memory pressure was absent. It narrows the failure class, not the
responsible peer.

## Later checkpoint: prior PerfLens logger and clean Release validation

Supported Windows performance counters, sampled three times at 14:30:12–14 UTC,
report realtime consumers DWM-named=0, RSX=1, Discord=1, PMService=1, all
Status0 and matching raw/cooked values. Windows counter help defines this as
the number of consumers currently reading that session in realtime.
[Get-Counter](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.diagnostics/get-counter?view=powershell-5.1)
is a read-only performance query; it does not attach an ETW consumer. Optional
native query corroboration gave the same counts, but supported PDH evidence
is the primary basis. These samples follow the event19 run by about fifteen
minutes; they do not prove uninterrupted consumer absence during that capture.
RSX count1 does not prove it drains events promptly.

A bounded read-only search found an exact prior PerfLens manifest at:
`C:\Users\Parumezatizu\AppData\Local\Temp\PerfLens-Stutter-E2E-20261005-a17c\stutter_light\sessions\20261005T150227Z_dwm.exe_b41992e7`.
Its capture.session_name equals the current DWM-named logger. It identifies
PresentMonCliCollector v2.5.1 with the original bundled SHA, target dwm.exe
PID26520, stutter_light/live detection, created 2026-10-05T15:02:27.429891Z,
last updated15:02:27.555393Z, and state capturing with no artifact/error.
CSV is empty and wpr_aborted.etl exists. Original legacy source in that E2E
root independently confirms the generated session name and --session_name
argument. Byte-identical archived manifest/status hashes match Windows originals.
This links the logger to a **prior PerfLens trial**, rather than identifying it
as a logger created by DWM itself. Collector PID/creation identity/exit records
were not retained; the specific historical interruption remains unproven.
Current logger continuity since that trial is not independently established.

The combination of prior-origin artifacts, no current realtime consumer,
historic full backing file, and DXGI failures makes an abandoned PerfLens
logger the strongest inspected source candidate. Existing DWM-named and RSX
sessions still remain untouched, so unique causal attribution is not claimed.

### Read-only vendor process inventory after local recovery

A Windows snapshot on October 9 at 11:34–11:37 UTC found the Intel
`PresentMonSharedService` service and `PresentMonService.exe` PID 4772 still
running from its process creation at `2026-10-01T12:00:26.595Z`, before the
October 7 capture. The saved October 7 14:30:12–14 PDH sample records one
realtime consumer for the `PMService` logger, about fifteen minutes after the
target trace. This confirms Intel PresentMon was present in the environment
around the incident, but not that it enabled the DXGI provider or caused the
Event 19 notices. The retained target Event 19 sequence contains notices for
the DWM-named, RSX, and healthy Standard sessions; it contains no PMService
notice. The PMService logger's current loss counters are zero, which says
nothing about its state at the capture instant.

The same current snapshot found `PresentMon-x64.exe` PID 21524 at the AMD
CNext installation path, with a valid Advanced Micro Devices Authenticode
signature and parent `RadeonSoftware.exe`. Its process creation time is
`2026-10-09T11:08:36.650Z`, after the October 7 incident, so this AMD process
cannot explain that historical failure. It was left running. Its current
consumer relationship to any logger was not established. Thirteen current
Windows `sshd.exe` processes total 220.09 MiB working set and 36.68 MiB
private bytes; this point-in-time inventory does not reconstruct the earlier
21 GiB observation or establish its measurement basis.
WPR reported not recording. Current logger-wide loss counters are retained
only as a snapshot and do not identify a provider/event source. No process,
service, provider, ETW session, or policy was changed.

Evidence is local-only under
`etw-attribution-20261007/recovery-live-runtime-20261009T1134Z-7h3gkvvk/`,
`etw-attribution-20261007/recovery-presentmon-process-detail-retry-20261009T1138Z-yxjm0i5_/`,
and
`etw-attribution-20261007/recovery-vendor-state-20261009T1139Z-9wr_qwaj/`.
Each successful query manifest verifies. The first process-detail attempt is
preserved separately as inconclusive because PowerShell raised
`CommandNotFoundException` for an inline `if` used while constructing the
target and parent owner records, so those values were not captured. Its
partial signature result was not used for attribution.

### Lifecycle gap and a current owned-child reproduction

Current collector normally sends CTRL_BREAK_EVENT to its own process group.
Timeout/error fallback calls terminate()/kill() and checks child exit, but
never queries or recovers its PresentMon ETW logger. It then clears the active
handle. WPR recovery is separate. Upstream graceful shutdown stops the trace;
its control-handler comment explicitly warns premature termination can leave it.

At 14:45:59–14:46:05 UTC, the main agent started a new unique session
`PerfLensOwnedOrphanProbe_f5a7f78da7014e2ca5b87ab09509bee9` with the clean
independent binary. It verified absence before launch and consumer1 after
launch, then killed **only its newly created child** PID22720. Child exit1
left the logger active with consumer0. The probe stopped only that newly
created diagnostic logger, received cleanup exit0, and verified it absent.
This directly reproduces orphaning under forced process termination; it does
not identify how the October5 run ended. Next implement and verify PID-validated message-window graceful stop through
a Linux-testable Windows adapter. Fingerprint cleanup and parent-crash
recovery need separate ownership contracts. Never recover arbitrary historical manifest names blindly.

### Clean Release source and A/B

New Windows evidence base:
`C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007`.
The input archive SHA256 is
`c7a5672f88f77398d64ddf94a51c0e3378042ef61d87ddd0ee25b06289bc2d79`;
all1,043 tracked files byte-match upstream commit
`3e06c7dcb922e411bae38503b51ab501be61c37f` in the pinned checkout.
The changed source, after UTF8-BOM/newline normalization, differs by exactly
one added `EVENT_TRACE_INDEPENDENT_SESSION_MODE` flag. It retains the original
provider event-ID filters, Release configuration, and upstream callbacks/CSV
code; no diagnostic instrumentation was added. Offline branch is unchanged
in source; a later replay check below verifies identical output.

Both variants have successful build exit0 records. The first standard build
produced its executable but its Start-Process -Wait wrapper stalled after the
build. Only the authenticated, childless wrapper was stopped; an incremental
standard recheck returned0 and preserved its exact binary SHA. Independent
built with direct MSBuild invocation. Saved inputs/commands permit audit but
are investigation scripts, not supported installers.

| Clean Release trial | Standard | Independent |
| --- | ---: | ---: |
| First, standard then independent: target CSV rows | 0 | 509 |
| First: maximum target FrameTime | unavailable | 268.472 ms |
| Reverse, independent then standard: target CSV rows | 0 | 506 |
| Reverse: pre-stop logger EventsLost | 83,008 | 0 |
| Reverse: maximum target FrameTime | unavailable | 267.7015 ms |

First report used --track_etw_status, which intermixes status lines on stdout;
its original CSV summary read a status line as the header and is invalid.
The corrected summary removes only those lines and reparses unchanged bytes.
Reverse trial omits that option: standard stdout is precisely2 BOM bytes,
independent output has a normal header, and both processes exit0 using a
14-second timed capture. An earlier untimed harness trial hit a20-second
process-exit wait timeout, was cleaned up, and is not counted as successful
A/B evidence. It does not establish why the process-exit option failed.

SHA256 standard:
`38edb86453a18351b3fced25fd24507fb0d2b8678aeea08da213510d5671d933`;
independent:
`92a5ab416694e12afb0a07d71d25057a2c92a4ce709659dccb98712943c42594`.
Both are NotSigned. Direct DLL dependency is KERNEL32; delay imports are
ADVAPI32, SHELL32, tdh, USER32. LICENSE/THIRD_PARTY hashes match current
bundled notices. This does not finish redistribution, SBOM, signing or clean
installation checks. Isolation is documented for Windows8.1+; before product
adoption define its supported OS floor or preserve older-OS behavior.

### Main-agent clean Release product-path E2E

An isolated clone uses current checked-in src/tools with only its local
PresentMon binary/manifest changed; these experiments did not modify the real product tree.
The SessionOrchestrator E2E at
`product-results\20261007T143846Z_67176d50` passed all11 checks:206 live rows
match206 Raw rows, one267.4229ms candidate joins the exact Raw row, QPC/UTC
alignment is valid, WPR saves25,427,968 ETL bytes with loss0, extraction exits0,
and23,039 records normalize without malformed rows. Normalization/correlation
are partial; candidate status is coverage_unverified, with low-confidence
DPC/ISR overlap evidence and no absence-based counter-evidence. This does not
prove the injected hitch was caused by DPC/ISR. PresentMon loss is not reported
in this product run, rather than measured zero. Observed source-to-detector
latency is1,082.476ms; session isolation does not resolve that delay.

The main agent performed these Windows experiments; independent
`gpt-6.1-sol/medium` reviewed the saved sources, raw first-trial CSV and reports,
PDH records and prior-session evidence. It found no blocker for these bounded
findings and identified the forced-termination cleanup gap as major.

## Simultaneous DXGI file sessions with an independent loss observer

Windows evidence root:
`C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\results`.
Run: `lost-event-attribution-20261007\20261007T141553Z_filepair_5eacd7`.
All times in this report are UTC; 14:15 UTC is 23:15 JST.

Both DXGI sessions used sequential-file-only logging, identical include-ID
filters 42/43, level 5, MatchAny/MatchAll `0x8000000000000002`, 128KB buffers,
minimum 64/maximum 512 buffers, and FlushTimer 1. Only one used
`EVENT_TRACE_INDEPENDENT_SESSION_MODE`. No realtime consumer was used by
either file session. The observer started first and enabled
Microsoft-Windows-Kernel-EventTracing
`{b675ec37-bdb6-4648-bc92-f3fdc74d3ca2}`, keyword `0x40`, in an independent
file session. Host manifest event19 fields are ProviderId, StatusCode,
EventId, SessionName. The archived observer source's inherited variable name
`kDxgiProvider` refers to this Kernel-EventTracing GUID, not to DXGI.

Hardware D3D11 workload PID 42724 rendered 257 frames, with a 267.007 ms
intentional hitch. All probes returned 0; observer loss was 0.

| Observation | Standard file session | Independent file session |
| --- | ---: | ---: |
| Target DXGI42 in ETL | 0 | 257 |
| Target DXGI43 in ETL | 0 | 257 |
| Pre-stop queried EventsLost | 2,282 | 0 |
| Lost log/realtime buffers | 0 / 0 | 0 / 0 |
| Free / allocated buffers | 54 / 64 | 54 / 64 |

Observer CSV contains 71,694 event19 notices, all `0xC0000017`.
During the target workload interval, it contains exactly 257 notices per
event42 and event43 for **each** of DWM-named
`20261005T150227Z_dwm.exe_b41992e7`,
`RSXTraceSession`, and `PerfLensAttributionStandard20261007`. No notice names
the independent diagnostic session. Across all PIDs, DXGI42/43 each had
1,162 notices for each existing peer; our standard session had 1,142/1,141.
Those 2,283 standard notices match the final tracerpt ETL loss counter 2,283,
and differ from the earlier pre-stop query counter 2,282; a query/stop timing
gap is plausible but not independently established.
The generic `tracerpt` CSV uses different row layouts for DXGI and Event 19.
Event 19 omits the generic `Type` field, shifting its remaining fields left by
one. The first derived sequence summary read zero-based raw index 9 as PID;
for Event 19 that index is TID. The corrected mapping is PID/TID at
zero-based raw indices 8/9, `Clock-Time` at 15, the dropped provider event ID
at 20, and session name at 21. Ordinary DXGI rows use indices 9/10/16 for
PID/TID/`Clock-Time` and index 2 for event ID. The raw event CSVs and first
summary were preserved unchanged; separately named corrected parsers and
summaries record the corrected interpretation. The follow-up parser also
checks that selected Event 19 rows name the Microsoft-Windows-DXGI provider
GUID `{ca11c036-0102-4a2d-a6ad-f03cfed5d3c9}`.

### Saved event-order and clock refinement

The existing exported CSVs were reread locally; no ETL was replayed and no
session was started, stopped, or changed. The exact
`dxgi_eventid_filter_probe.cpp` source used for the standard/independent pair
sets `Wnode.ClientContext = 2` and changes only the independent-session mode
flag between those two sessions. The observer, both DXGI ETL headers, and the
standard session ETL header report `ClockType=0x2`. Microsoft defines
`ClientContext=2` as System Time and `1` as QPC, so these captures use a shared
System-Time clock domain, not QPC. Microsoft also warns that System Time may
not resolve high-rate event ordering well enough; the sub-millisecond offsets
below are the saved `Clock-Time` values and should not be treated as a
standalone proof of causal order.

The target DXGI rows have PID `0xA6E4` (42724) and TID `0x08FC` (2300). The
correctly decoded Event 19 rows carry the same PID/TID and the dropped
provider event ID 42 or 43 in their payload. The join required event ID, PID,
and TID to match, then selected the nearest timestamp within 2 ms. Each of
DWM, RSX, and Standard has 257 distinct matches per event ID, with no reused
row, nearest-distance tie, or unmatched target. This is a strong event-context
association rather than a timestamp-only association. Event 19 still has no
unique source-event Activity ID.

In the recorded timestamps, all 257 groups per ID order as DWM-named logger,
then RSX, then Standard:

| Target DXGI event | DWM Event19 minus target | RSX Event19 minus target | Standard Event19 minus target |
| --- | ---: | ---: | ---: |
| 42 | median −12.6 µs (range −84.2 to −10.8 µs) | median +0.5 µs (range +0.3 to +1.3 µs) | median +0.7 µs (range +0.5 to +1.7 µs) |
| 43 | median −1.3 µs (range −51.9 to −1.0 µs) | median +0.2 µs (range +0.2 to +0.5 µs) | median +0.5 µs (range +0.4 to +1.1 µs) |

The existing same-status nonconsumer control provides an ordering observation
for its own System-Time capture: in all 141 `0xC0000017` pairs, the known
failing `Small` session's Event19 preceded the healthy Standard session's
notice. The recorded gaps had a 7.4 µs median and 64.7 µs 95th percentile.
The saved control starts `Small` before Standard, so this event order is
confounded with session start order. It neither independently identifies the
first failing sink nor calibrates the October 7 host sequence; the System-Time
resolution limit also prevents treating these small offsets as causal proof.

Therefore the DWM-named logger is the strongest **earliest-notice lead** in
the saved target sequence, not a proven unique causal peer. DWM, RSX, and the
healthy Standard session all report a loss notice for every target event.
Producer PID/TID and payload event ID now match directly, but Event 19 carries
no unique source-event correlation identifier and these traces use System
Time. QPC can improve event ordering; unique causality still needs stronger
attribution evidence or a controlled intervention. Existing peers remain
untouched.

The extra local-only files used for this check are retained under
`etw-attribution-20261007/recovery-event-sequence-20261009T101500Z-06b22e/`
and `etw-attribution-20261007/recovery-clock-sequence-20261009T1019Z/` with
SHA-256 manifests. The observer CSV is 31,142,059 bytes
(`44830e4e511c56e76f99bdc63ffe7908b88646dae4fb1b500153c74ddc8ed712`), the
independent CSV is 850,929 bytes
(`4259a829843886e9ec9dd4956845032f6cf62f8170f1b17192ec86a1a41bc210`), and
the standard CSV is 1,551 bytes
(`732e6f957962d8b7e4bc552ad5ff91ba9d2cd7ce21e8242c414fafbfb30d8a16`). The
probe source SHA-256 is
`8b0fab0f1a758741d71437c2224ed0b1996057ca332cc799e40eca55ad8aab8a`. The
additional CSV/source copies and raw host snapshots remain local-only.
The row-corrected parser and summary are retained locally as
`recovery-clock-sequence-20261009T1019Z/analyze_event_sequence_field_corrected.py`
and `recovery-clock-sequence-20261009T1019Z/analysis-summary-field-corrected.json`;
the earlier derived summary remains unchanged alongside them. A follow-up
provider-checked parser and its separate output are retained as
`recovery-clock-sequence-20261009T1019Z/analyze_event_sequence_provider_checked.py`
and `recovery-clock-sequence-20261009T1019Z/analysis-summary-provider-checked.json`.
It refuses to overwrite an existing output and verifies the selected Event 19
provider GUID is DXGI. Independent review re-parsed the saved rows and found
no blocker or major issue.

Clock references: Microsoft documents the `WNODE_HEADER.ClientContext` values
in [`WNODE_HEADER`](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/wmistr/ns-wmistr-_wnode_header); its ETW timestamp guidance warns that
System Time may be too coarse for high-rate event ordering in
[`Formatting the Properties Parameter`](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/xperf/formatting-the-properties-parameter).

Earlier simultaneous file-only repeats also excluded the realtime callback
and CSV layer: unfiltered standard had zero target42/43 but received target
178–187 (257 each), while independent received42/43 (257 each). A filtered
repeat had standard42/43=0 and independent=256 each. Details remain in Windows
`fileonly-simultaneous-20261007\20261007T124326Z_filepair_b3453c` and
`eventid-filter-pair-20261007\20261007T125434Z_filepair_32e1ff`.

## Controls that calibrate session-name attribution

Both controls register a dedicated synthetic provider
`{78239aba-40b4-43c1-a5f2-0b1530429127}`, enabled only in their own sessions.
They never publish fake DXGI events. Event901 is the failure phase; event902
uses the same 32KB payload after disabling this provider only in the owned
failing session. The payload is constant, so counts are verified, not
per-event sequence identity. The independent observer spans both phases.
All start/enable/disable/stop calls and executables returned 0 except the
intentionally failing EventWrite calls. Observer EventsLost was 0.

### Small-buffer control

Run: `nonce-propagation-control-20261007\20261007T142016Z_a3c109`.
Queried buffer sizes were 4KB for the small standard file session and 128KB
for healthy standard and independent file sessions. Sixteen event901 writes
returned Win32 234 (`ERROR_MORE_DATA`); the observer emitted sixteen
`0x80000005` notices naming the small session and sixteen naming the healthy
standard session. Both standard loss counters rose by sixteen. Independent
recorded all sixteen event901, healthy standard recorded none. After disabling
the small sink, both healthy sessions recorded all sixteen event902, and every
write returned 0. This first control is a different failure status from DXGI.

### Same-status nonconsumer realtime control

Run: `no-consumer-control-20261007\20261007T142130Z_8bd600`.
The owned failing session used realtime mode, no consumer, 128KB buffers,
MaximumFileSize 1MB, requested min/max buffers 2; Windows adjusted actual
allocated buffers to 24. The two healthy sequential file sessions had 128KB
buffers and 32 allocated buffers; only the independent had the isolation flag.

Of 256 event901 writes, 115 returned 0 and 141 returned Win32 8
(`ERROR_NOT_ENOUGH_MEMORY`). Observer event19 emitted **141 `0xC0000017`
notices for each of the failing realtime and healthy standard file sessions**.
Both reported EventsLost 141, despite all buffers being reported free at query;
the independent reported zero. Thus free-buffer counters alone cannot prove
that a session is healthy or that a loss is local.

| ETL counts | Nonconsumer backing file | Healthy standard | Healthy independent |
| --- | ---: | ---: | ---: |
| event901 | 21 | 115 | 256 |
| event902, after failing provider disabled | 0 | 16 | 16 |

The nonconsumer backing file is bounded; its 21 stored events are not a count
of all successfully accepted writes. After disabling the failing sink, all
sixteen event902 writes returned 0 and the healthy standard sink recovered,
with no additional loss. This reproduces the observed DXGI status and proves
that a nonconsumer realtime sink can propagate that failure to a healthy
standard file sink. It does not prove that either existing peer lacks a
consumer now; no existing peer state was intervened on.

## Historic peer state and next work

Read-only Kernel-EventTracing/Admin event1 records show backing-file-full
`0xC0000188` for the DWM-named session at 2026-10-05T15:09:25.8709067Z and
RSX at 2026-10-06T06:41:14.7407717Z. These are historical, different-status
records, supporting past logger problems without proving the current failing
peer. AMD PresentMon's command line names RSX. This earlier checkpoint did not
identify the DWM-named origin; the later prior-manifest evidence above does.

Next investigate live consumer/creator attribution read-only and prepare
an exact upstream session-isolation change with package/dependency/licensing
verification. Do not stop either existing peer to choose a culprit. Remaining
short-run startup synchronization is a separate PresentMon behavior; upstream
FlushTimer 0 means the default 1-second flush, a plausible contribution to the
approximately 901 ms source-to-observation delay, not proof of its cause.

## Retained evidence and reproducibility

Compact [reports, counts and compiled-source inputs](etw-attribution-20261007/)
are checked in; large ETLs/CSVs and scheduled-task outputs remain in the
Windows result directories above. C++ sources are investigation inputs, not
supported product components or user-run installers. Successful source builds
used Visual Studio 2022 BuildTools vcvars64 followed by
`cl.exe /nologo /std:c++17 /EHsc /W4 /DUNICODE /D_UNICODE <source> /link advapi32.lib`.
Control executable takes an existing unique result directory argument; observer
arguments are session name, ETL path, READY marker, STOP marker, independent 0/1.
Saved Windows runners and wrappers record the interactive Session3/high-integrity
execution and cleanup. They are retained beside each result directory. No
product tests were changed by these experiments. A subsequent read-only logger
query confirmed all eleven newly owned diagnostic sessions absent and both
existing DWM/RSX sessions still active. Independent `gpt-6.1-sol/medium` review
recounted the raw CSVs and reviewed the final checkpoint with no blocker, major
or minor finding; retained JSON parsing, relative-link checks and
`git diff --check` passed.

## Preventive graceful-stop fix and main-agent Windows check

The collector now tries PresentMon v2.5.1's own message-only window exit
route before its existing console signal. Windows native adaptation applies
only to real Popen by default. Window class/title must match upstream and
its owner PID must match the still-live held child. A foreign window is never
messaged. Native failures or no matching window retain the existing fallback.
This is an upstream-specific contract, to recheck on component upgrades.

The main-agent Windows runner uses CREATE_NO_WINDOW with a new process group,
starts two unique newly owned standard/independent clean Release sessions,
and invokes the actual collector.stop adapter path. Both accepted WM_QUIT,
exited0 in approximately 0.10/0.07 seconds, and their loggers were absent
without xperf cleanup. Standard still reported ETW loss: graceful shutdown
prevents residual loggers but does not repair the current delivery interference.
The target is the runner itself with no graphics workload; this verifies
headless stop and stream completion, not frame CSV content or full GUI E2E.

Both clean binaries also replayed the saved graphics ETL to269 rows and
byte-identical CSV SHA256
`51777f770a9f8d9a8f0b59f9187f9ff4a9dcbcc3f21c617bb7f2e8ae0edf430d`.
Input ETL SHA256 stayed
`067789b37286b51ac9b110ba6431446456f239444ea3312078b756479f033679`.
The saved report/runner are in the clean-release evidence directory.

Root integration gates:454 passed,2 skipped, package validation, compileall,
and diff check passed. Independent6.1-sol/medium code review found no blocker,
major or minor issue; it noted upstream window-contract coupling and that a
posted request must be followed by actual exit/logger verification.
Forced child exit and abrupt parent death can still orphan a logger. This
small preventive fix does not add historical-session cleanup or an ownership
claim strong enough for arbitrary QUERY/STOP recovery.

A repeat at14:57 UTC explicitly records forced_termination=false in both
variants (stop0.104/0.075 seconds, child exit0, own logger absent), standard
loss7,099, and identical offline CSV hashes. Before/after peer snapshots show
the old DWM-named logger present and RSX absent. A separate14:58:14 UTC
read-only xperf/PDH snapshot corroborates DWM present with consumer0 and no
RSX entry. The investigation did not stop/reconfigure either peer; when or
why RSX disappeared is unknown. Earlier peer-active evidence remains valid
only at its recorded times. Current standard loss therefore persists during
an interval in which RSX was not observed active, strengthening the DWM-named
lead without substituting for a controlled removal test.

### Headless live product integration repeat

Main-agent SessionOrchestrator E2E using the new collector source and clean
IndependentSession binary passed all11 checks with CREATE_NO_WINDOW forced
only by the isolated harness. It saved208 live/Raw rows and one268.2117ms
candidate matched to its exact row. PresentMon exited0 with
forced_termination=false, and its exact logger was absent immediately after
collector.stop. WPR extraction/correlation checks passed; correlation still
has partial coverage and PresentMon loss is not_reported. Latency1,079.716ms
remains unresolved. This tests the live CSV pump and headless stop together;
it does not claim a packaged Tk GUI/installer acceptance test.
Windows result: `headless-product-results\20261007T150207Z_aa0c3188`.
Saved compact report and runner are under clean-release evidence.
An initial harness wrapper omitted the collector.stop positional timeout
argument and failed before calling real stop. It saved215 Raw rows but no
successful artifact. Only that new owned child (PID20172, exact session
command validated) and its unique diagnostic logger were recovered at
15:01:51 UTC. The wrapper was corrected and the successful repeat above
followed. This is a harness error, not a product regression.

### Original bundled binary check after resume

At2026-10-07 22:24 UTC (October8 07:24 JST), the main agent tested the exact
original bundled executable, SHA9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191.
It accepted the new headless window stop, exited0 in0.111 seconds without
forced termination, and left no logger. Standard stderr still reports2,283
lost events. Offline replay also produced269 rows with the same CSV SHA as
both clean builds. Thus the preventive stop fix works with the currently
shipped component, while delivery isolation remains a separate adoption task.
The broadened first runner failed during offline-report assembly (undefined
destination variable) after child cleanup; the bundled-only corrected repeat
above is the successful evidence. No product code changed for that harness fix.

## Latency interpretation and existing stage evidence

The clean runs measure CPUStartQPC→detector, not Present-end→detector.
Upstream CPUStartQPC denotes the previous frame's Present end and FrameTime
includes CPU busy/wait. The measured1,082.476/1,079.716ms spans therefore
include the267.4229/268.2117ms frames themselves. Subtracting FrameTime yields
approximately815.0531/811.5043ms; this is a timing estimate, not an attributed
single-stage delay.

An independent6.1-sol/medium read-only review joined the older reverse-order
instrumented TSV by targetPID22748 and Present-start QPC. Main-agent
reaggregation matches267 callback/source pairs (median573.1801ms,
max1,154.9842ms),265 callback→CSV-end pairs (median48.4762ms,
max1,077.9748ms), and265 CSV-write pairs (median0.041ms,max0.321ms).
The long callback→CSV outlier is retained; median does not bound all frames.
Raw TSV SHA3f06c46394e8e718d10dd87a92965619fb2ac3d598acdc723eeb241bfc496197.
Windows source is the earlier reverse-order A/B directory documented in
WIN-001, not either clean Release E2E. The summary/script are archived here.

Upstream stdout flushes each CSV row. PerfLens observes a parsed row before
its separate Raw-file periodic flush. Thus a fixed1-second CSV/Raw flush
wait is unsupported by that path. The older run directly measures substantial
source→callback delay, consistent with ETW buffering/consumer scheduling.
Upstream leaves FlushTimer0, whose realtime default is1second per
[EVENT_TRACE_PROPERTIES](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/ns-evntrace-event_trace_properties).
That is a plausible contributor, not proof that flushing alone explains the
clean-run delay. Provider delivery, event ordering, completed-present waits,
output scheduling and clean-run pipe timing are not fully separated.
Next same-run instrumentation should timestamp callback, present dequeue,
CSV entry/exit, PerfLens readline return and detector, outside the CSV stream.

## Prepared counterfactual intervention (not executed)

[Plan, public-API gate and self-test](etw-attribution-20261007/counterfactual/)
are staged on Windows at
`C:\PerfLens-E2E\investigation\orphan-counterfactual-20261008`.
The gate accepts only the exact historical logger or self-test nonce names.
STOP requires explicit GUID and decimal handle, fresh matching identity/mode
and supported PDH zero-consumer evidence. Unknown conditions refuse STOP.
Strict GUID parsing rejects ProgID before COM conversion. QUERY→STOP cannot
atomically exclude consumer/config changes or logger replacement.

At22:34:15 UTC, main-owned self-test created a provider-free independent
realtime logger, refused a mismatched GUID, verified it remained, stopped
only that new logger, and queried ERROR_WMI_INSTANCE_NOT_FOUND4201. All
unrelated-name/ProgID/overflow-handle inputs returned64. Gate binary SHA
ab03c30bacbbbf0ea454e4304bd20e4deda3dbfb4d4b39896865e7d05486ace2.
Old logger query returned consumer0, GUID
{3C24B945-C03E-11F1-916D-C8A3E87FC7B0},handle41,mode8388864 and812,897,898
logger-wide lost events. No existing STOP was performed.
This prepares a reviewable one-session stop plus before/after standard
PresentMon comparison; user approval remains required. Saving configuration
cannot restore discarded old trace buffers or the original logger identity.

## Additional bundled baseline (October 7 22:39–22:40 UTC)

Windows result directory:
`C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007\counterfactual_baseline_20261007T223947Z_153711`.
The report and executed runner are retained under `counterfactual/`.
Three sequential runs of the hash-verified original bundled binary returned
zero target CSV rows (UTF-16 BOM only), with pre-stop queried Events Lost
23,829 / 24,100 / 23,966. Its final stderr reports 27,014 / 27,142 / 26,929;
these are later counters, not the pre-stop snapshots. The clean Release
independent candidate then returned504 target rows, maximum265.673ms and
pre-stop loss0. Hardware workloads produced505 /506 /506 /506 frames.
All four workload and PresentMon processes returned0 and post-exit queries
reported each newly owned logger absent; no emergency logger STOP was used.
The scheduled wrapper completed0. Existing peers were not stopped.

A post-run read-only snapshot at22:42:31 UTC found the DWM-named logger still
active with PDH consumers0 and813,199,761 logger-wide lost events; RSX was
absent. This is a post-run snapshot, not continuous peer monitoring.
This sequential bundled-versus-clean comparison supports repeatability,
not unique culprit identification or a flag-only experiment by itself. The
earlier matched clean-build A/B supplies the source-mode comparison.

Independent6.1-sol/medium review confirmed these results and identified
future-runner error paths: xperf failure was conflated with absence, and a
child wait failure could bypass remaining cleanup. The executed script is
retained unchanged. The separate revised runner now rejects failed queries,
tries both child cleanups and owned-session cleanup despite child errors,
and fails on nonzero STOP. Marker write failure also cannot bypass cleanup. It decodes stderr with BOM awareness. Five Linux
failure-injection tests pass; the revised runner has not repeated the full
Windows measurement yet. Product code and the existing-peer STOP gate are
unchanged.

## Candidate package stage (October 7 22:58 UTC)

The main saved the reviewed stage persistently at
`artifacts/presentmon-package-stage-20261008/` (ignored investigation artifact,
not a release component). Windows copy:
`C:\PerfLens-E2E\investigation\presentmon-package-stage-20261008`.
Compact provenance, SPDX2.3 candidate inventory, documentation and main
validation are retained under [package-stage](etw-attribution-20261007/package-stage/).
Candidate remains the clean independent Release SHA92a5ab416694e12afb0a07d71d25057a2c92a4ce709659dccb98712943c42594.

The stage preserves original notices and separately adds dependency/modified
source notices. Compiler logs identify853 header inputs: cereal47 (including
25 RapidJSON), Boost787 aggregate across ports, CLI11 16, concurrentqueue3.
The47 cereal hashes match installed SPDX. Header read participation is not
proof that each input contributes retained executable code. Candidate
Authenticode is verified NotSigned; project instructions do not require
Signed status or a separate unsigned-delivery approval.

Independent6.1-sol/medium reviewed the stage and found one minor: deleting
the candidate executable's SPDX file record and corresponding CONTAINS while
updating the mutable inventory passed validation. The stage validator now
requires complete unique candidate/notice file coverage, matching CONTAINS,
known SHA and provenance/report consistency. Independent re-review refused
the original reproduction, duplicate CONTAINS and dependency-version mismatch
and reported no blocker/major/minor. Main reran Linux self-test with the
retained official schema and6 negative cases, all successful. Main Windows
execution from the deployed copy at22:58:44 UTC passed the same6 cases, exit0
and matching candidate SHA; optional schema validation was not requested on
Windows. Verification does not launch PresentMon or perform ETW operations.

This is stage integrity, not supplier authentication or complete release
license certification. Static Microsoft runtime redistribution conditions,
Boost per-module exceptions, retained-code attribution, fully reproducible
inputs, exact full-binary minimum OS and packaged installer/GUI acceptance
remain open. Product component/pins/installer are unchanged. No existing peer
was stopped. Same-run delivery latency instrumentation is being prepared in
a separate diagnostic clone; its results require independent review and main
E2E before being promoted here.

## Same-run phase instrumentation and main repeat (October 7 23:03 UTC)

Persistent inputs/results: `artifacts/same-run-latency-20261008/`. The final
reviewed inputs are in `diagnostic-inputs-reviewed/`; the earlier copy is
historical. Windows base: `C:\PerfLens-E2E\investigation\same-run-latency-20261008`.
The diagnostic executable881bd5f9e08943f2926caf9dd63f5623a78ffdafc2ebfcb563d17708b54dc3bc
is separate from the clean candidate92a5… and is not a product component.
Compact reports: [same-run-latency](etw-attribution-20261007/same-run-latency/).

The final revision adds sidecar-only CPUStartQPC, swapchain, row ordinal and
actual metrics FrameTime. Release explicitly enables diagnostics and independent
mode; one stdout reader and original CSV/Raw bytes are preserved. Bounded RAM
records are written only after shutdown. Main reran the interactive/highest
headless product path, passing all11 checks at23:03:19 UTC. The new run yielded
208 rows, all strict joins and all phases unique; no unmatched/duplicates.
PM ring15,823 records/overwrite0, PM events/buffers/overflow0, Python drops0.
Raw equality was independently re-established from the downloaded actual CSV,
not inferred from counters. Normal child exit0/forced=false; successful xperf
query recognized40 loggers and found the unique owned logger absent.

Main hitch row119, FrameTime267.2708ms, CPUStart→detector return1,809.272ms:
CPUStart→PresentStart266.9872ms; PresentStart→callback1,510.9257ms;
callback→completed0.0184ms; completed→dequeue31.1587ms; dequeue→CSV entry
0.0507ms; CSV entry→exit0.0244ms; exit→readline0.0619ms; readline→observe
0.0174ms; observe→detector0.0069ms; detector execution0.0207ms.
The hitch residual is mainly before callback. Across all rows, callback→complete
max1,008.132ms and dequeue→CSV max980.5196ms remain; do not generalize the
hitch to every frame. This does not identify FlushTimer as the unique cause,
measure pure pipe ingress, or retrospectively decompose the older clean1.08s.

Agent final ON/OFF runs passed11 checks with207/208 rows. They compare recording
enabled/disabled on the same instrumented binary, not against an uninstrumented
clean Release; one sequential pair does not establish total instrumentation
overhead. Their raw evidence is also retained in ignored artifacts.

A provenance review distinguished initial zipae9a… from subsequent final zip
4754…: actual v2 was source replacements plus full1,043-file hash validation
and incremental MSBuild under `source/`. Final zip and future helper were not
used to produce that measured executable. The future helper's outputs now stay
in its own directory and refuse prior destinations; original record/log bytes
remain unchanged. Independent6.1-sol/medium review reaggregated main report
from actual Raw with full JSON equality and found no blocker/major/minor.
Main reran all5 diagnostic tests successfully. Product/peers remain unchanged;
existing-peer counterfactual intervention still awaits explicit approval.


## 2026-10-08 04:16 UTC — own-session flush delivery comparison

Main Windows comparisons in both orders pass13 inner checks and outer
prestart/normalstop/loggerabsence persistence gates:4 runs each210 exact rows,
zero PM event/buffer/overflow/ring/Python loss. Callback medians OFF1216.78275/
1221.73455ms vs ON152.2559/150.94625ms; hitch total1738.6876/1745.3799ms vs
426.9288/456.5455ms (frame spans267–269ms included). Each ON has37 FLUSH calls,
actual median100.87335/100.7373ms. This supports a substantial ETW buffer
delivery contribution, not unique default-timer causation or game overhead
acceptance. Earlier output tails are not explained by this new result.
Exact same binary/source/hooks in all arms; ON also executes periodic safety
guards. Product/peer configuration remains unchanged. Compact report:
[flush-delivery](etw-attribution-20261007/flush-delivery/README.md).
Raw/source versions/failed attempts are retained in ignored artifacts and Windows.
Initial readiness4201 and output-buffer FLUSH234 were diagnostic failures,
fixed before the four accepted runs. Focused22 tests pass; Windows compiler
case skips, native ABI/QPC/hash passes. Final6.1-sol/medium review independently
reaggregates all4 full reports with exact equality, verifies all16 saved checks,
Raw/input hashes and normal cleanup; no blocker/major/minor.

## Recovery continuation — ETW failure propagation semantics (2026-10-09)

Read-only review of Microsoft's logging-mode documentation clarifies the
mechanism behind the saved controlled A/B. Microsoft documents that, without
`EVENT_TRACE_INDEPENDENT_SESSION_MODE`, if a provider cannot publish an event
to one enabled session, that event can be suppressed in the provider's other
non-independent sessions. Independent-session mode prevents a write failure
in one session from affecting writes to other sessions. Microsoft separately notes
that a real-time session without a consumer eventually fails when its buffers
fill. See [Logging Mode Constants](https://learn.microsoft.com/en-us/windows/win32/etw/logging-mode-constants)
and [About Event Tracing — Missing Events](https://learn.microsoft.com/en-us/windows/win32/etw/about-event-tracing#missing-events).

The saved synthetic control reproduces that behavior without touching existing
peers. Its deliberately unconsumed real-time `Small` session requested two
128 KiB buffers; the initial query showed Windows actually allocated 24.
During 256 writes of event 901, 141 `EventWrite` calls returned
`ERROR_NOT_ENOUGH_MEMORY` (8); the failing session and the otherwise healthy
non-independent Standard session each recorded 141 losses, while the
Independent session retained all 256 events and recorded no loss. After the
test disabled the provider on `Small`, the next 16 events were delivered to
both healthy sessions. Observer counts and exact source are preserved in
`no-consumer-counts.json` (SHA-256
`601889d2886c956a95fed5be58967536b69d6b4d923363dfc979e7b459bfd83e`),
`no-consumer-report.json` (SHA-256
`f264543dc91ef83103b677c21b789b077b26d08395a8acb4378781b038fc1586`), and
`etw_no_consumer_control.cpp` (SHA-256
`f1969a3db98878c494b14258bc3ebcfb109b6a9edb71d8ffb056f5e255f3fd68`).

Together with the matched PresentMon build A/B, these results establish the
root mechanism for the reproducible zero-row failure: a failed ETW write in
one enabled, non-independent session can suppress DXGI events before they
reach PresentMon's callback; the missing callback rows then yield an empty
live CSV. Matching event filters and the IndependentSession-only source
difference argue against the PresentMon CSV parser or those filters being the
cause of this reproduced failure. This does **not** identify which existing
peer first fails on the October 7 host capture. DWM, RSX, and Standard all
record loss notices for each target event; session-wide `EventsLost` counters
can also increase in a healthy session because the failure propagates. The
recorded DWM→RSX→Standard ordering uses System Time and is not unique causal
proof. `0xC0000017` is the Event 19 NTSTATUS and must not be conflated with the
synthetic provider's Win32 return code 8 or treated as proof of global RAM
exhaustion; no synchronized host-memory counters cover the incident.

The exact-peer counterfactual remains blocked before its target STOP because
Enterprise Code Integrity rejected the unsigned guard helper. The prior
authorization was scoped to that exact logger and its full identity/config
checks; no built-in name-only stop was substituted, and no existing session,
provider, process, service, or policy was changed. Resuming that experiment
requires an approved Enterprise-signed helper (or a separately reviewed and
authorized alternative that can meet the target identity guard). The
independent Luna review confirmed the causal boundary and remaining
peer-attribution blocker. It also caught and corrected the requested-versus-
actual buffer count and clarified the affected non-independent sessions; no
code or raw evidence was changed.

### Event 19 ordering check for the saved no-consumer control (2026-10-09)

A read-only extraction of the existing control's Event 19 rows was parsed
offline after verifying its SHA-256 (`a08b24f6a10e7b6269241df0fb095a5198483f55d4af14fb425422d6ee194bbf`).
All 282 rows were Event 19 / provider EventID 901 / status `0xC0000017`:
141 each for `Small` and `HealthyStandard`. Sorting the raw System-Time clock
field and pairing adjacent rows gives `Small` first in 141/141 pairs, with no
timestamp ties; the recorded differences range from 44 to 1,195 nominal
100-ns clock ticks (median 74). The saved control source
`etw_no_consumer_control.cpp` has SHA-256
`f1969a3db98878c494b14258bc3ebcfb109b6a9edb71d8ffb056f5e255f3fd68`. The full
derived summary is retained locally as
`ops/investigations/etw-attribution-20261007/recovery-control-order-20261009T102000Z-2841aa/event19-901-order-analysis.json`
(SHA-256 `d3de4fdb8aaff57e52251c1e062166241f3661558fe6c522ba8f0b63b036a499`);
its adjacent checksum manifest verifies.

This order is confounded: the saved control source starts sessions in the same
order (`Small`, `HealthyStandard`, `HealthyIndependent`). The timestamps use
System Time, whose sub-millisecond precision is not established here. Thus
the 141/141 sequence does not independently identify the first failing sink,
and cannot calibrate the DWM→RSX→Standard sequence from the October 7 host
trace. No reversed-start-order control is present. This offline check changed
no source CSV, ETL, session, process, service, or policy; the exact existing
peer remains unresolved.

### Handle-addressed stop feasibility review (2026-10-09)

Microsoft's [`QueryAllTracesW`](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/nf-evntrace-queryalltracesw)
returns properties for sessions visible to the caller and its example labels
`Wnode.HistoricalContext` as the session ID. The [`WNODE_HEADER` reference](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/wmistr/ns-wmistr-_wnode_header)
defines that field as the ETW session handle. [`ControlTraceW`](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/nf-evntrace-controltracew)
accepts a nonzero `CONTROLTRACE_ID` with a null instance name, so enumeration
can support a handle-addressed query/STOP. `QueryAllTracesW` excludes private
logger sessions.

This does not close the check-to-STOP race. The API documentation does not
promise atomic comparison of the session GUID/configuration with the STOP,
generation protection if a logger stops and its numeric handle is reused, or
that supplying both a nonzero handle and logger name makes the API require both
to match. This is the documented boundary, not evidence that handle reuse
occurred. The staged guard already validates the target's GUID, handle, mode,
configuration, and zero realtime consumers before issuing `ControlTraceW` by
the pinned handle. `QueryAllTracesW` would make enumeration dynamic but would
not materially strengthen that final race boundary. Independent Luna review
reached the same conclusion. The approved counterfactual remains best-effort
handle targeting and is blocked from execution by the host's Enterprise Code
Integrity requirement for a signed helper; no name-only stop or signing-policy
bypass is acceptable. No Windows process, logger, provider, policy, or helper
was run or changed during this review.
