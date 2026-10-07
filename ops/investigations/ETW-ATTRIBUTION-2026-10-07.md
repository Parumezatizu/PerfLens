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
reconfigured; PerfLens product code and bundled PresentMon remain unchanged.

Microsoft documents [cross-session failure isolation](https://learn.microsoft.com/en-us/windows/win32/etw/logging-mode-constants)
and warns that real-time sessions without consumers eventually reject events.
The same-status controlled experiment below reproduces both behaviors.
`STATUS_NO_MEMORY` here describes ETW's event-write failure; it does not prove
system-wide RAM exhaustion or connect the result to sshd's reported memory use.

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
For the target PID, it contains exactly 257 notices per event42 and event43
for **each** of DWM-named `20261005T150227Z_dwm.exe_b41992e7`,
`RSXTraceSession`, and `PerfLensAttributionStandard20261007`. No notice names
the independent diagnostic session. Across all PIDs, DXGI42/43 each had
1,162 notices for each existing peer; our standard session had 1,142/1,141.
Those 2,283 standard notices match the final tracerpt ETL loss counter 2,283,
and differ from the earlier pre-stop query counter 2,282; a query/stop timing
gap is plausible but not independently established.
Notice ordering is not causal attribution. Event19 header PID matches the
workload in this run, but is not assumed universally to identify the publisher.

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
peer. AMD PresentMon's command line names RSX; DWM creator remains unknown.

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
