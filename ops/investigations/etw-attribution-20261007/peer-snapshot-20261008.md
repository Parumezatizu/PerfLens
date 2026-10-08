# Read-only ETW peer snapshot — 2026-10-08

Queried the Windows 11 host over its existing SSH configuration at about
2026-10-08 05:32 UTC. The elevated read-only `xperf -loggers` query exited 0;
the three consumer samples came from the supported ETW performance counter.
No trace session, process, service, provider, or machine configuration was
changed.

## Current logger inventory

| Logger | Logger ID | Events lost | Buffers | Real-time consumers | Other observations |
| --- | ---: | ---: | ---: | ---: | --- |
| `20261005T150227Z_dwm.exe_b41992e7` | `0x29` | 820,018,972 | 256 total, 256 free; 337 written | 0 in all 3 samples | Real-time; FlushTimer 1; `Log Buffers Lost=0`; `Real Time Buffers Lost=0`; same DXGI/DxgKrnl/Win32k/DWM provider configuration recorded in prior snapshots |
| `PMService` | `0x1d` | 0 | 256 total, 256 free | 1 in all 3 samples | Real-time; FlushTimer 1; no provider flags listed by `xperf -loggers` |

The successful enumeration did not list `RSXTraceSession` or
`discord_game_perf` at that instant. This is a current inventory only; it does
not negate their earlier presence or event19 evidence. The DWM-named logger
matches the session name in the October 5 PerfLens trial manifest described in
the main attribution report. Its present identity is consistent with the
earlier LoggerId `0x29` snapshots, but ID reuse means the snapshots alone do
not prove uninterrupted lifetime.

The DWM-named logger's `Events Lost` increased from 819,797,014 in the
2026-10-08 03:50 UTC snapshot to 820,018,972 at 05:32 UTC, while the reported
buffer counts stayed at 256 total/free and 337 written. The counter increased
between observations, but the snapshots do not prove the logger ran
uninterrupted throughout that interval. This is logger-wide loss, not
provider-specific attribution. The controlled nonconsumer test already showed
that free buffers do not rule out propagated event-write failures.

The current process/service inventory found Windows 11 Home build 26200,
last boot 2026-10-01 12:00 UTC, and the running `PresentMonSharedService`
(`PresentMonService`, Session 0; about 14 MiB working set and 13 MiB private
memory). Its `PMService` logger had one consumer and zero reported loss. No
process named AMD PresentMon appeared in the filtered process list, though
AMD graphics services and Radeon UI processes were running. Neither result
identifies all provider publishers or rules out driver-level/vendor traffic.
The read-only PowerShell `Get-Process` query at about 05:32 UTC returned these
17 visible `sshd` workers (memory in MiB). This does not explain or
retrospectively characterize the previously reported 21 GiB observation.

| PID | Working set | Private memory |
| ---: | ---: | ---: |
| 4348 | 13.9 | 2.8 |
| 8880 | 10.4 | 2.7 |
| 10900 | 11.8 | 2.9 |
| 13940 | 11.2 | 2.7 |
| 16856 | 11.2 | 2.7 |
| 21992 | 11.7 | 2.9 |
| 22140 | 10.8 | 3.0 |
| 24368 | 10.4 | 2.9 |
| 25356 | 10.6 | 2.9 |
| 29900 | 11.9 | 3.0 |
| 33400 | 10.5 | 2.9 |
| 37084 | 11.5 | 2.8 |
| 37216 | 11.6 | 2.7 |
| 37288 | 11.5 | 2.7 |
| 37876 | 11.6 | 2.7 |
| 39496 | 11.9 | 3.0 |
| 45576 | 10.2 | 2.7 |

Filtering `Microsoft-Windows-Kernel-EventTracing/Admin` for matching event 19
records over the preceding 12 hours returned none. The eight newest channel
records inspected were event IDs 1 and 4. This adds no direct recent event19
attribution and does not establish that no relevant failure occurred outside
the query window or sampling limits.

## Assessment and safe next step

The old DWM-named PerfLens session remains the strongest currently observed
nonconsumer peer candidate. The snapshot does not prove that it caused a
PresentMon failure, and it does not exonerate AMD/Intel components generally.
No currently enumerated RSX or Discord logger was present during this query.
`PresentMonSharedService` was active with its `PMService` logger healthy by the
sampled aggregate counters; the snapshot does not assign that logger's owner.

The prepared counterfactual would stop only
`20261005T150227Z_dwm.exe_b41992e7`, after fresh exact-name/fingerprint,
handle, configuration, and zero-consumer checks, and compare standard
PresentMon before and after. Stopping it irreversibly ends that existing trace
session and can discard its unflushed data; it cannot be restored to the same
GUID, buffers, counters, or state. Query-to-stop races also remain possible.
It has not been run. Explicit human approval is required before that single
existing-session intervention. Until then, continue read-only work and keep
all existing DWM/RSX/vendor sessions unchanged.
