# ETW P0 recovery checkpoint — 2026-10-09

This checkpoint resumes the active ETW peer-attribution Goal after the local execution environment restarted. All Windows queries below were read-only. No PresentMon capture, workload, WPR capture, ETW session start/stop/configuration, service change, or security-policy change was made.

## What completed before the restart

- `master` was at `a59fad73c271dca9219b0a4502f793a774deb01a`, matching fetched `origin/master`. The latest pushed code change is the Issue #12 capture-evidence validator; the active P0 investigation is recorded in [`ETW-ATTRIBUTION-2026-10-07.md`](ETW-ATTRIBUTION-2026-10-07.md).
- The existing controlled A/B repeatedly produced zero target rows in PresentMon's standard live session and 506/509 rows in `IndependentSession`, using the same DXGI event filters. Independent event traces showed DXGI 42/43 missing before PresentMon's callback in the failing mode. Prior same-status controls show that a failing peer can cause Event ID 19 notices to appear in a healthy standard session, so those notices do not uniquely identify the peer.
- The one-session counterfactual executor never reached its target `STOP`: Enterprise Code Integrity rejected the unsigned helper first. No DWM/RSX/vendor logger was stopped, and no observer or PresentMon cohort ran after that block. The counterfactual remains incomplete.

## Recovery state

- The local Linux kernel reports boot time `2026-10-09T09:14:53Z` (`18:14:53 JST`). A direct read-only Windows WMI query at `2026-10-09T09:59:04Z` returned `LastBootUpTime=2026-10-01T12:00:18.335Z` on Windows 11 build 26200. The forced restart was therefore of the local execution environment; the Windows host had not rebooted since October 1. The captured response is retained in `recovery-boot-check-retry-20261009T095904Z-0c3ae7/`.
- The repository was clean of tracked modifications at recovery intake. The recovered `master` and `origin/master` still match. New recovery snapshots are untracked, uniquely named, and were not overwritten. Several failed read-only query attempts are retained with attempt notes; only successful corrected outputs are used below.
- The local process snapshot showed three pre-existing `codex resume` processes and three SSH connections for the unrelated Blender MCP. They were left running. No local process named WPR, xperf, PresentMon, or `trace_gate` was present. The first filtered Windows-process output file is empty because its wrapper failed before writing; it is not evidence of an empty process list. The corrected `python3` retry is `recovery-local-20261009T094654Z-114ae4/windows-processes-filtered-retry.csv` (SHA-256 `a99ab0dc128105718cdfaf7c0799b2e753cdd82dc34dd47a66f3e568193bf9d5`).
- Windows `wpr.exe -status` reported **not recording**. A filtered `Win32_Process` snapshot found `HWiNFO64.EXE` PID 40944 in Session 3 with `CreationDate=2026/10/09 9:26:10`, and `PresentMonService.exe` PID 4772 in Session 0; it found no WPR, xperf, `trace_gate`, or PresentMon CLI process. The HWiNFO timestamp has no timezone in the saved CSV, but its date is after the October 7 failing capture, so this current process instance was not active then. An earlier HWiNFO instance could still have existed. `PresentMonSharedService` was Running as PID 4772 in the earlier service query. Process/logger name matches do not prove which process owns an ETW consumer.

## Fresh read-only ETW snapshot

The successful full `xperf -loggers` query ran from `2026-10-09T09:49:44.600Z` to `09:49:45.290Z`. A corrected one-sample PDH query ran at `09:49:56.950Z`. Values are session-wide cumulative counters, not provider/event-specific measurements.

| Logger | Realtime consumers | Events Lost | Buffer state at xperf query | DXGI enablement |
| --- | ---: | ---: | --- | --- |
| `20261005T150227Z_dwm.exe_b41992e7` (Logger ID `0x29`) | 0 | 1,091,498,913 at xperf; 1,091,503,032 at PDH | 256 × 64 KiB buffers, all free; 337 buffers written; buffer-loss counters 0 | `0x8000000000000002`, level `0xff` |
| `HWiNFO64` (Logger ID `0x28`) | 1 | 151,286,010 at xperf; 151,290,117 at PDH | 256 × 64 KiB buffers, all free; 14,061,244 buffers written; buffer-loss counters 0 | `0x8000000000000002`, level `0xff` |
| `PMService` (Logger ID `0x1d`) | 1 | 0 | 256 × 64 KiB buffers, all free; buffer-loss counters 0 | No provider flags listed |

The DWM-named and HWiNFO loggers also had identical listed `DxgKrnl` and `Dwm-Core` masks; their `Win32k` masks differed. `RSXTraceSession` was not present in this single current logger inventory. The DWM-named logger's name matches the prior PerfLens trial manifest and its logger ID/thread/configuration match the October 7 saved snapshot, but this does not prove uninterrupted session continuity.

Comparing the valid PDH sample at `09:39:36.259Z` with the sample at `09:49:56.950Z`, DWM's session-wide `Events Lost` rose by 211,768 and HWiNFO's by 211,696 over 620.691 seconds. The difference is only 72 events (about 0.034% of either increment); `PMService` remained at zero. This near-equal increase is a useful shared-traffic clue. Because the counters are aggregate and the snapshots do not name provider/event IDs, it is not causal attribution and does not show that either logger dropped DXGI 42/43.

The local raw snapshots and command contexts are retained under the uniquely named `recovery-*20261009*` directories below `ops/investigations/etw-attribution-20261007/`. The full xperf inventory, process list, and Security channel export are not copied into this report; source SHA-256 values are recorded in those directories. The report contains only the relevant filtered findings.

## Historical log limits

- The retained `Microsoft-Windows-Kernel-EventTracing/Admin` export contains records 1–278 and has a last-write time of `2026-10-07T14:28:52Z`. No Event ID 19 appears in those retained records. This only bounds the Event Viewer channel contents; it does not contradict the separate live observer, which previously recorded 71,694 Event ID 19 notices with `0xC0000017`.
- The Security log oldest-record query at `2026-10-09T09:56Z` returned `2026-10-06T22:29:37Z`, covering the October 7 failing capture window. A bounded Event ID 4688 query at `09:53:30Z` returned `query_error` because no event matched the selection; it did not return an empty result set filtered to HWiNFO64. A read-only `auditpol` query at `09:54:22Z` reported Process Creation as **No Auditing**. That is the current setting only and does not establish the policy on October 7. The historical HWiNFO64 process state therefore remains unknown; neither query proves it was absent. No audit policy was changed.

## Current conclusion and next step

The reproducible failure remains localized to ETW session delivery before PresentMon's callback: the standard and independent sessions used matching DXGI event filters, while the independent-session mode received the events. The exact failing peer is still unproven. The DWM-named logger remains the strongest historical lead because it matches the old PerfLens trial and reports zero realtime consumers. HWiNFO64 currently enables the same DXGI mask and its aggregate loss counter rises at nearly the same rate, but the currently observed HWiNFO process started after the October 7 capture; its earlier process state is unknown. Current HWiNFO state is therefore not evidence about that incident. Neither logger-wide loss counter establishes ownership or event-specific loss.

P0 stays **IN PROGRESS**. Continue with read-only correlation of provider configuration and saved event sequences. In particular, existing evidence does not establish whether HWiNFO64 was active at the October 7 observer run. Do not stop or reconfigure DWM, RSX, HWiNFO/vendor, or any other existing session. If identifying the peer requires an intervention, stop at a concrete experiment design for review. No product code was changed and no tests were required for this evidence-only checkpoint.

## Key evidence hashes

- Local kernel boot/process context: `recovery-local-20261009T094654Z-114ae4/local-context.txt` — `07572e04855a729de8d9534c220362975740b825eabf6af7883573a47bd182a5`.
- Corrected full xperf inventory: `recovery-coherent-20261009T094944Z-ec1835/xperf-loggers.stdout` — `d73732c6a7f3bc239e03d1ec29809615c9ec4d549bf56b29ae80dcf0ad995d8f`.
- Corrected PDH sample: `recovery-counter-retry-20261009T094955Z-5a0985/typeperf.stdout` — `adf3885b231f211061de3cedf0edddd96fd8063c4db4cb5d06b7251c0f9fceb7`.
- Filtered current Windows process list: `recovery-coherent-20261009T094944Z-ec1835/processes-filtered.csv` — `ebe85ddf15986b2a72cd0b82d672c64e4046417f4adba54edc9192064544070f`.
- Retained Kernel-EventTracing/Admin records: `recovery-eventlog-20261009T0948Z-L6bClP/channel-records-latest278.xml` — `bd81d79fadbf81d2e6de3aa9bcbf68618dc11bf7b70dc08f400ec591b1e0bb0f`.
- Security log oldest/newest record query: `recovery-security-range-20261009T095623Z-b501f0/security-range.json` — `2a65619e9544eb072d0ba545b3eac3c087aa93a60edd6ea1a0a22724726882a4`.
- Direct Windows boot-time query: `recovery-boot-check-retry-20261009T095904Z-0c3ae7/stdout.bin` — `63bb7e750d340ab9d1012482c9dd402860f05ebc149b65e1b99879962e3e2a37`.
- Process Creation audit setting: `recovery-auditpol-readonly-20261009T095422Z-cb5977/auditpol.stdout.txt` — `f365f2928c29797a6a6ff0759c9ab28b3d19ee2c5aec257583c23528535b5cca`.
- Prior Event ID 19 summary: `lost-event-summary.json` — `04ae8a92a72ccbaeab197096ff45dcdb2b0b5f8b445ecdfada8260b246c9ce56`.
- October 7 DWM baseline: `counterfactual/baseline-peers.json` — `71ccbc1aceaf84156c91511d97c5e5e29295d0c3fff3ca61a521521b009094fa`.

## Review and validation

An independent read-only Luna review completed two passes over this checkpoint
and the synchronized state files. The final pass found no blocker, major, or
minor findings. It confirmed the HWiNFO PID/session and timezone-unspecified
creation-time caveat against the saved process snapshot, and confirmed the
historical Event ID 4688 query and current-only audit-policy wording. Repository
validation: all 48 recorded evidence hashes verified, local Markdown links in
the four updated documents resolved, and `git diff --check` passed. This is an
evidence and documentation recovery checkpoint; no product code changed, so
product tests were not run.

## Recovery continuation — 2026-10-09 10:25 UTC / 19:25 JST

After resuming, `git fetch origin` succeeded and `master` remained at
`4eef79468f03e9a0f6452fc8997784001480041c`, equal to `origin/master`. The
four tracked files changed for the earlier event-sequence note were preserved;
all recovery snapshots remain untracked and local-only. The goal is still
active. Local process inventory again found no active WPR, PresentMon CLI,
`trace_gate`, or P0 trace-analysis process. Existing `codex resume` processes
and Blender MCP SSH connections were left untouched.

A fresh read-only Windows snapshot was saved under
`recovery-runtime-20261009T102504Z-de3049/`. WPR reported not recording. The
process query found `PresentMonService.exe` PID 4772, `HWiNFO64.EXE` PID 40944
(Session 3), AMD processes, and existing SSH children; it found no PresentMon
CLI, `wpr.exe`, or `trace_gate.exe`. `xperf -loggers` listed the DWM-named
logger, HWiNFO64, and PMService, but not RSXTraceSession. Current cumulative
logger data:

| Logger | Events Lost | Buffers | Free | Buffers written | Log / realtime buffer loss |
| --- | ---: | ---: | ---: | ---: | ---: |
| DWM-named (`0x29`) | 1,094,903,067 | 256 × 64 KiB | 256 | 337 | 0 / 0 |
| HWiNFO64 (`0x28`) | 154,197,766 | 256 × 64 KiB | 256 | 14,515,269 | 0 / 0 |
| PMService (`0x1d`) | 0 | 256 × 64 KiB | 256 | 362,326 | 0 / 0 |

These are session-wide totals, not provider/event attribution. The snapshot
does not show a current WPR/PresentMon capture and does not establish who owns
the DWM-named logger. No process, peer logger, service, or policy was changed.
All xperf snapshots, including the new one, remain available locally with
SHA-256 manifests.

The saved observer CSV was rechecked after an independent review spotted a
row-schema mistake in the first derived summary. For
`Microsoft-Windows-Kernel-EventTracing` Event 19, `tracerpt` omits the generic
`Type` field. The Event ID value occupies zero-based raw index 1, while
PID/TID/Clock-Time are at zero-based raw indices 8/9/15. The earlier analysis
read index 9 (TID) as PID and
incorrectly said PID 2300 did not match the target. The original CSV and first
derived summary were not modified. A separate corrected parser and summary
were created locally and hash-verified. A follow-up parser also validates the
Event 19 provider GUID against Microsoft-Windows-DXGI before accepting rows.

The corrected join confirms target DXGI 42/43 rows all have PID/TID
42724/2300. For each event ID, each of the DWM, RSX, and Standard sessions has
257 Event 19 notices with matching payload event ID and producer PID/TID;
the one-to-one nearest-time join within 2 ms finds 257 distinct matches per
session, with no tie or unmatched target. Recorded timestamps still order
DWM→RSX→Standard in every group. This strengthens the per-event context
association but not unique causal attribution: all three sessions report a
loss notice, Event 19 has no unique source Activity ID, and Microsoft cautions
that System Time may be too coarse to sequence high-rate events. DWM remains
the earliest-notice lead pending stronger causal evidence. No ETW session was
started, stopped, or changed; `xperf -loggers` was used only to query current
logger state. Its saved context stores the PowerShell command as an
encoded-command placeholder, so the exact invocation is not independently
auditable from that context file. The pending documentation change was corrected before any
commit or push; independent review found no blocker or major issue. A
provider-checked parser and separate output were added locally at
`recovery-clock-sequence-20261009T1019Z/analyze_event_sequence_provider_checked.py`
and `recovery-clock-sequence-20261009T1019Z/analysis-summary-provider-checked.json`.
It verifies the DXGI provider GUID for selected Event 19 rows and refuses to
overwrite its output. Its manifest also covers the script, output, and README.
The provider-checked replay produced the same 257/257 matches and
DWM→RSX→Standard recorded order for each event ID. Its output file timestamp
is 10:37:11 UTC; the exact parser start time was not separately recorded.

## Registered Event 19 metadata and status

A read-only wevtutil gp Microsoft-Windows-Kernel-EventTracing /ge:true /gm:true
query at 10:40 UTC returned provider GUID
{b675ec37-bdb6-4648-bc92-f3fdc74d3ca2}. The registered Event 19 is version 0,
level 2, task 7 (ETW_TASK_LOST_EVENT / “Lost Event”), keyword 0x40, with no
localized event message or template shown in the returned metadata. This
confirms the event's broad loss-notice category but does not identify which
ETW pipeline stage or logger caused an event to be rejected. Raw output was
preserved locally at
recovery-provider-metadata-20261009T1040Z-2b7f6d/ with a SHA-256 manifest.

The captured notices carry status 0xC0000017. Microsoft's NTSTATUS table
defines this as STATUS_NO_MEMORY and describes insufficient virtual-memory
or paging-file quota for an operation. That identifies a memory/quota failure
status for the reported operation; it does not prove system-wide physical RAM
exhaustion or name the responsible logger. Microsoft's general ETW guidance
lists multiple possible loss conditions, including oversized events, buffers
too small for an event, a real-time consumer falling behind, or slow file
storage. These are candidate mechanisms, not a diagnosis of this capture.
Later free-buffer snapshots do not rule out earlier loss. The exact allocation
site and whether the status originates at provider write, ETW routing, or a
session/consumer boundary remain unproven.
No synchronized host available-memory, commit, or page-file counters for the
October 7 failing interval were found in the reviewed saved artifacts. The
October 9 recovery counter samples contain ETW consumer/loss counters only, so
they cannot establish whether host memory pressure coincided with the earlier
status.

References: Microsoft's [NTSTATUS values](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-erref/596a1078-e883-4972-9bbc-49e60bebca55), [About Event Tracing](https://learn.microsoft.com/en-us/windows/win32/etw/about-event-tracing), and [EVENT_TRACE_PROPERTIES](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/ns-evntrace-event_trace_properties).

## Post-restart resume check — 2026-10-09 10:44 UTC / 19:44 JST

After the OS restart report, the local repository and running agents were
rechecked before resuming the active Goal. `master` and `origin/master` both
remain at `4eef79468f03e9a0f6452fc8997784001480041c`; five tracked documents
have pending investigation notes, while the uniquely named recovery evidence
directories are untracked and local-only. The active Goal remains unresolved.
The local process inventory contains no WPR, xperf, PresentMon CLI,
`trace_gate`, or ETL-analysis process. Existing `codex resume` processes and
Blender MCP SSH connections were left alone. No live subagent remained; the
recovery and sequence reviewers had completed.

A fresh read-only Windows snapshot ran from 10:44:43.684Z to 10:44:44.983Z.
WPR reported not recording. The filtered process inventory found
`PresentMonService.exe` PID 4772 and `HWiNFO64.EXE` PID 40944 (Session 3),
but no WPR, xperf, PresentMon CLI, or `trace_gate`; the service query showed
`PresentMonSharedService` running as PID 4772. `xperf -loggers` listed
`20261005T150227Z_dwm.exe_b41992e7`, HWiNFO64, and PMService, and did not list
RSXTraceSession. All three named loggers had 256/256 free 64 KiB buffers and
zero log/realtime buffer-loss counters at this snapshot. Their session-wide
Events Lost counters were 1,095,289,201 (DWM), 154,583,882 (HWiNFO64), and 0
(PMService). Compared with the 10:25 snapshot, DWM and HWiNFO had increased by
386,134 and 386,116 over roughly 19m39s, while PMService stayed at zero. The
current DXGI provider mask shown for DWM and HWiNFO is the same; other listed
provider masks differ. This shows continuing, nearly equal aggregate loss
growth, not provider/event attribution or a unique source. No session, process,
service, or policy was changed. Raw output, exact script, context, and hashes
are stored under
`recovery-runtime-20261009T104443Z-postrestart/`.

The bounded resource-exhaustion event search for 2026-10-07 14:00–15:00 UTC
returned zero matching records from System and the two installed
Resource-Exhaustion channels. Its saved script incorrectly labels all three
results `query_error`: it only recognizes the English “No events were found”
exception text, while this host returned the Japanese no-match text
“指定した選択条件に一致するイベントが見つかりませんでした。” The original
script and result were preserved unchanged, and all saved evidence hashes
verify. The correct interpretation is “no events matched this filter in
these queried logs,” not a query failure. The Japanese no-match message is in the saved
result/decoded stdout; stderr contains PowerShell first-use progress messages,
not the no-match text. This does not prove that no transient memory pressure
occurred, and it supplies no synchronized memory/commit/page-file measurement
for the loss interval. Raw query evidence remains under
`recovery-memory-log-query-20261009T1043Z-ab95e7/`.

A one-sample read-only PDH and process-memory query ran at 10:47:38.836–
10:47:40.177 UTC. It found 0 realtime consumers for the DWM-named logger, 1
for HWiNFO64, and 1 for PMService. Their Events Lost counters were
1,095,346,610, 154,641,288, and 0, respectively. Compared with the 10:44
snapshot about 175 seconds earlier, DWM and HWiNFO increased by 57,409 and
57,406; PMService remained at zero. Thus the no-consumer DWM-named logger and
the actively consumed HWiNFO logger continue to show almost identical
session-wide loss increments. This strengthens the observation of shared
loss accounting but still cannot tell which session rejected a particular
DXGI event or which session caused the others' notices. The saved PDH sample
does not identify an event/provider-specific loss source.

The process-memory snapshot found 15 Windows `sshd.exe` processes. At that
instant, their largest reported Working Set was 11.8 MiB and largest Private
Bytes was 3.0 MiB; the reported 21 GB consumption was not present in this
snapshot. `PresentMonService.exe` was 3.2 MiB Working Set / 12.8 MiB Private,
and `HWiNFO64.EXE` was 26.7 / 57.8 MiB. `VirtualSize` was about 2 TiB per
process, which is virtual address-space size and must not be read as resident
or private RAM consumption. These are point-in-time values and do not explain
the historical October 7 ETW status. The exact script, output, context, and
hashes are under `recovery-process-pdh-20261009T104739Z-postrestart/`.

The independent sequence reviewer finished with no blocker or major finding
after the provider assertion and replay-time wording were checked. The recovery
document review found no blocker or major issue; one minor wording correction
about stdout versus stderr has been made. No product source or tests changed.
P0 remains unresolved; further progress must use saved evidence, source
inspection, or other read-only checks until a safe and specifically authorized
experiment can distinguish the peers.

## Post-resume runtime check — 2026-10-09 11:03 UTC / 20:03 JST

After the local OS restart, a second read-only Windows snapshot ran from
11:03:52.348Z to 11:03:53.607Z and was retrieved at 11:04:19Z. WPR reported
not recording. The process query again found `PresentMonService.exe` PID 4772
and `HWiNFO64.EXE` PID 40944, with `PresentMonSharedService` running as PID
4772; it found no WPR, xperf, PresentMon CLI, or `trace_gate` process. The
logger list contained the DWM-named logger, HWiNFO64, and PMService, with no
RSXTraceSession. DWM and HWiNFO each had all 256 buffers free, zero log/realtime
buffer-loss counters, and cumulative session-wide Events Lost of 1,095,498,995
and 154,766,408. PMService had 256/256 buffers free and Events Lost 0. These
are current session-wide counters and do not attribute losses to a provider,
event, or initiating peer. The snapshot did not stop or change any process,
service, logger, provider, or policy. Exact script, result, context, and hashes
are preserved in
`etw-attribution-20261007/recovery-postresume-retry-20261009T1105Z-Jdkb8j/`;
all five entries in its hash manifest verify.

The local process inventory likewise contains no WPR, xperf, PresentMon CLI,
`trace_gate`, or ETL-analysis process. Codex and Blender MCP SSH processes are
pre-existing and were left untouched. No subagent remained active at this
checkpoint. The local `master` and `origin/master` both remain at
`9325c61466c30d2af25a97e23f2a7d5c7216e5c3`; tracked files were clean before
the new documentation-only checkpoint. The new Event 19 ordering parse and
its limitation are recorded in
[`ETW attribution investigation`](ETW-ATTRIBUTION-2026-10-07.md).

## Source ETL availability recheck — 2026-10-09 11:25 UTC / 20:25 JST

A read-only Windows `Get-Item` query confirmed the three October 7 source ETLs
still exist at the paths in the saved attribution report. Their sizes remain
18,612,224 bytes (observer), 10,223,616 bytes (Standard), and 10,092,544 bytes
(Independent), matching the original inventory; their last-write times remain
clustered at `2026-10-07T14:16:03Z`. The query did not read or hash ETL content,
so it confirms availability and metadata only, not source-file integrity or
new causal evidence. The query script, raw output, context, and hashes are
preserved in
`etw-attribution-20261007/recovery-source-etl-inventory-20261009T112541Z-50d4cc/`.
The preceding uniquely named shell-form attempt returned exit 0 with empty
stdout and stderr; it is marked inconclusive in its own directory and was not
used as evidence. An independent Luna audit verified the successful query
record hashes and confirmed that the metadata does not narrow peer attribution.

At recovery, `git fetch origin` left tracked files clean with local `master`
and `origin/master` both at `689974b`. Recovery artifacts remain untracked and
local-only. The broad recovery manifests verify 106/106 file entries. No
WPR/PresentMon/ETL analysis process was running locally; existing Codex and
Blender MCP SSH processes were left alone. No Windows process, ETW session,
provider, service, or security policy changed. The active Goal remains in
progress; the approved one-logger counterfactual remains unperformed pending
an Enterprise-approved signed guard.

## Current Windows runtime and vendor process recheck — 2026-10-09 11:34–11:37 UTC

Read-only `wpr.exe -status` reports **WPR is not recording**. The filtered
Windows process inventory found `PresentMonService.exe` PID 4772 at
`C:\Program Files\Intel\PresentMonSharedService\PresentMonService.exe`,
with `PresentMonSharedService` running and the process creation time
`2026-10-01T12:00:26.595Z`. The process therefore predates the October 7
capture and remained live in the October 9 snapshot. The saved October 7
14:30:12–14 UTC PDH sample records one realtime consumer for `PMService`, but
that sample is about fifteen minutes after the failure trace and is not proof
that the service caused DXGI event loss. The target Event 19 sequence records
DWM-named, RSX, and Standard notices, not PMService.

The current process inventory also found `PresentMon-x64.exe` PID 21524,
created at `2026-10-09T11:08:36.650Z`, under
`C:\Program Files\AMD\CNext\CNext\`, parent `RadeonSoftware.exe`. A corrected
read-only query verified its Authenticode status as valid with Advanced Micro
Devices as signer. It is a later AMD-side process, not a PerfLens-launched
process, and it was left running. The current xperf snapshot lists the
DWM-named, RSX, HWiNFO64, and PMService sessions; logger-wide event-loss values
do not identify an event source. Thirteen current Windows `sshd.exe`
instances total 220.09 MiB working set and 36.68 MiB private bytes, not 21
GiB by these current measures; the earlier figure's measurement basis and
timing are not established here. No Windows process, service, ETW session,
provider, or policy changed.

Evidence and SHA-256 manifests are local-only in
`etw-attribution-20261007/recovery-live-runtime-20261009T1134Z-7h3gkvvk/`,
`etw-attribution-20261007/recovery-presentmon-process-detail-20261009T1136Z-lpvdw_kg/`,
`etw-attribution-20261007/recovery-presentmon-process-detail-retry-20261009T1138Z-yxjm0i5_/`,
and
`etw-attribution-20261007/recovery-vendor-state-20261009T1139Z-9wr_qwaj/`.
The first process-detail attempt raised PowerShell `CommandNotFoundException`
for inline `if` expressions while constructing target/parent owner records
and is preserved as inconclusive; the corrected retry completed and its
manifest verifies. No ETL contents were read or replayed during this inventory.

## Resume reconciliation and runtime recheck — 2026-10-09 11:51 UTC

The recovered local Linux environment reports boot time `2026-10-09T18:14:53`
JST, matching the restart already recorded above. The Windows host's current
read-only WMI result still reports `LastBootUpTime=2026-10-01 21:00:18` local
time. `git fetch origin` succeeded; `master` and `origin/master` are both
`7bb494da5c9a2a0fb4f487831ca4d636d1151685`. No tracked edits were present at
intake. All prior recovery directories were preserved. The 31 directories
with `SHA256SUMS` contain 136 entries and every entry verifies. Seven older
intermediate directories have no directory-level manifest: four explicitly
document partial/failed query attempts, one is empty, and the two completed
legacy read-only queries have their own `.sha256` files, both verified. These
are preserved attempts rather than evidence that a query returned no events.

The local process snapshot found no active WPR, xperf, PresentMon CLI,
`trace_gate`, or ETL-analysis process. Existing Codex and Blender MCP SSH
processes were left running. The independent `peer_attribution_alt`,
`peer_evidence_gap_audit`, and `tracehandle_safety_review` agents completed;
no worker was left running at recovery intake. No Windows workload or capture
was started.

A read-only Windows snapshot at `2026-10-09T11:51:05Z` reports WPR not
recording, with the Windows host still booted since October 1. It found Intel
`PresentMonSharedService` PID 4772, AMD Radeon Software's `PresentMon-x64.exe`
PID 21524, HWiNFO64 PID 40944, and existing SSH processes. The subsequent
read-only `xperf -loggers` query at `11:51:25Z` lists DWM-named logger ID
`0x29`, RSXTraceSession ID `0x2e`, HWiNFO64 ID `0x28`, and PMService ID
`0x1d`. Buffer-loss counters were zero; the buffers available in that query
were DWM 256/256, RSX 14/26, HWiNFO64 254/256, and PMService 256/256.

Compared with the saved xperf inventory from the query window
`11:34:54.997Z`–`11:34:56.843Z`, the `Events Lost` totals at
`11:51:25.118Z` increased over about 988.275–990.121 seconds by DWM
12,391,364 (about 12.5k/s), RSX 12,386,576 (about 12.5k/s), HWiNFO64
11,649,097 (about 11.8k/s), and PMService 0. These are cumulative
session-wide counters and do not identify which provider/event was rejected
or the initiating session. Their near-equal changes are correlation only and
do not identify the October 7 peer.

The first current-snapshot script's logger selection returned no selected
blocks. The saved split pattern is sensitive to xperf's aligned `Logger Name`
label, but that does not alone explain the empty selection; the precise cause
is unknown, and that attempt is inconclusive. A second uniquely named
read-only query retained the full `xperf -loggers` output and selected all
four relevant logger blocks. The fresh evidence directories are
`etw-attribution-20261007/recovery-resume-check-20261009T115104Z/` and
`etw-attribution-20261007/recovery-resume-loggers-20261009T115125Z/`; each
has a SHA-256 manifest. No process, service, provider, ETW session, or policy
was changed. The approved DWM-only counterfactual STOP remains unperformed:
Enterprise Code Integrity previously rejected the unsigned guard before
STOP, and an approved signed execution route is not available in this session.
No existing peer was stopped or reconfigured.

An independent Luna review found no blocker or major issue. It identified two
minor documentation precision issues: the baseline xperf query time was a
script window rather than a recorded sample instant, and the first selector's
regex could not be claimed as the proven reason for its empty output. The
interval and wording above have been corrected. The review independently
verified the counter deltas and all 136 entries across 31 recovery manifests,
plus the two successful legacy sidecar checksums. No files were changed by the
reviewer. The follow-up found no remaining blocker, major, or minor factual
issue; its note to round the per-second values for the bounded interval was
applied.

## Recovery continuation — 2026-10-09 12:00 UTC / 21:00 JST

After the forced local restart, the working tree and active investigation were
rechecked before resuming. `git fetch origin` succeeded and `master` still
matches `origin/master` at `73f91e9208165f84786c10c966f504c62725f571`. Tracked
files are clean. Existing local recovery snapshots remain untracked and were
preserved. The local process inventory contains existing Codex and SSH
processes; no WPR, xperf, PresentMon CLI, `trace_gate`, or ETL-analysis worker
was running. At intake, the previously active subagents had all completed.
One independent read-only reviewer was started for this new snapshot and has
no permission to query or change Windows.

The first new Windows snapshot attempt created a unique local evidence
directory, ran the read-only query, then failed while decoding SSH command
output as UTF-8 (`UnicodeDecodeError` at byte 0x83). The failed attempt did
not record which output stream raised the error and did not preserve the
returned output; it is not evidence of an empty result. The attempt note and
script were preserved and checksummed. A separately named byte-preserving retry
completed successfully with SSH exit 0. Its query ran from
`2026-10-09T12:00:45.923Z` to `12:00:47.420Z`; raw stdout/stderr bytes, a
CP932-decoded view, script, context, and hashes are retained locally under
`etw-attribution-20261007/recovery-live-check-retry-20261009T120046Z/`. The
failed attempt is in
`etw-attribution-20261007/recovery-live-check-20261009T120025Z/`.

The successful retry reports WPR is not recording and Windows
`LastBootUpTime=2026-10-01T12:00:18.335Z`. The filtered process query found
`PresentMonService.exe` PID 4772 (Session 0), AMD Radeon's `PresentMon-x64.exe`
PID 21524 (Session 3), and 13 `sshd.exe` processes. The corresponding
`PresentMonSharedService` and `sshd` services were running. This particular
process-name filter did not include HWiNFO, so it makes no assertion about the
current HWiNFO process; its ETW logger was present in the selected logger
inventory. No process, service, provider, ETW session, or policy was changed.

The retry's xperf output listed the DWM-named logger (`0x29`),
`RSXTraceSession` (`0x2e`), `HWiNFO64` (`0x28`), and `PMService` (`0x1d`).
The preceding logger query printed `capture_utc=11:51:25.117889Z` immediately
before invoking xperf. The retry wrapper ran from `12:00:45.923Z` through
`12:00:47.420Z`, and invoked xperf within that window; the exact counter-read
instants inside either xperf call were not separately recorded. The saved
timestamps therefore describe an approximately 561-second observation
window, not a precise elapsed interval.

| Logger | Events Lost before → after | Delta | Approx. rate from wrapper timestamps | Buffer loss before → after | Free buffers before → after |
| --- | ---: | ---: | ---: | ---: | ---: |
| DWM-named | 1,130,693,485 → 1,137,555,485 | 6,862,000 | 12,203–12,236/s | 0 → 0 | 256/256 → 256/256 |
| RSXTraceSession | 34,523,168 → 41,382,465 | 6,859,297 | 12,199–12,231/s | 0 → 0 | 14/26 → 14/26 |
| HWiNFO64 | 188,262,718 → 194,714,321 | 6,451,603 | 11,474–11,504/s | 0 → 0 | 254/256 → 250/256 |
| PMService | 0 → 0 | 0 | 0/s | 0 → 0 | 256/256 → 256/256 |

The displayed rates are estimates based on the recorded wrapper timestamps,
not exact counter-read instants or strict rate bounds. The retry retained six
selected logger blocks (the four above plus NT Kernel Logger and
Eventlog-Security), not a complete inventory of the 42 loggers in the earlier
full output. These values are session-wide counters, not a whole-machine sum
or a count of unique events lost across sessions. The near-equal DWM/RSX
increase and the smaller HWiNFO increase do not identify a provider, event,
initiating logger, or the October 7 source of the PresentMon failure. The DWM
logger had all 256 buffers free while its aggregate event-loss counter rose;
that does not establish where the loss was charged. This current snapshot does
not resolve the cause. The approved one-logger counterfactual STOP remains
unperformed: the unsigned guard was previously blocked by Enterprise Code
Integrity and an approved signed execution path remains unconfirmed. No
alternate stop path or name-only STOP was attempted.

Including the two new recovery directories, 33 available SHA-256 manifests
cover 145 evidence files; all entries verify. Seven earlier intermediate
attempt directories still have no directory-level manifest and remain
distinguished as partial or failed attempts in the earlier checkpoint. The
new snapshots are local-only and were not staged or pushed.

## Recovery verification — 2026-10-09 12:09 UTC / 21:09 JST

After restoring the session, I reconciled the working state before resuming
the P0. The local Linux environment rebooted at about 09:14 UTC; the Windows
host did not reboot and its latest `LastBootUpTime` remains October 1. At the
start of recovery, `master` and `origin/master` both pointed to
`73f91e9208165f84786c10c966f504c62725f571`. Four tracked documentation files
already contained intentional recovery edits; the other recovery snapshots
remain untracked and were not staged. The active Goal is still P0 ETW peer
attribution. All listed subagents had completed, including the read-only
review of the 12:00 snapshot. No local WPR, xperf, PresentMon CLI,
`trace_gate`, or ETL-analysis task was running. Existing Codex and SSH
connections were left untouched.

A fresh read-only Windows status/process query ran at
`2026-10-09T12:09:09.6129145Z` with SSH exit 0. WPR returned “not recording.”
The host still reports its October 1 boot. The process inventory found the
Intel `PresentMonSharedService` (`PresentMonService.exe`, PID 4772),
`HWiNFO64.EXE` PID 40944, `RadeonSoftware.exe` PID 14272, and 13 `sshd.exe`
processes, including the two-process SSH server chain created at
12:09:09.111Z/12:09:09.285Z for this query. It found no `wpr.exe`, `xperf.exe`,
`trace_gate.exe`, or `PresentMon-x64.exe` process at that instant; this is a
point-in-time process query, not a statement about earlier lifetime. Intel's
`PresentMonService.exe` and OpenSSH service were running. The raw output,
CP932-decoded copy, script,
context, and checksums are preserved under
`etw-attribution-20261007/recovery-live-process-check-20261009T120909Z/`.
No process, service, logger, provider, or policy was changed.

I compared the saved full `xperf -loggers` inventories from 11:51 and 12:06
without starting another trace or reading an ETL. Both contain the same 42
logger names and IDs, with no changes in the compared buffer sizing, log mode,
provider flags, flush timer, age limit, or filename fields. Five sessions had
an increased session-wide `Events Lost` count: the DWM-named logger
`20261005T150227Z_dwm.exe_b41992e7` +10,959,269, RSXTraceSession +10,956,316,
HWiNFO64 +10,374,163, Steam Event Tracing +76, and
Windows-Compat-Inventory-InstallMon +76. The comparison endpoints are wrapper
timestamps, not exact counter-read times; these are counter deltas, not
unique-event counts or per-provider loss attribution. The other three sessions
with a nonzero current counter had no increase in this interval.

At 12:06, the DWM-named, RSX, and HWiNFO64 sessions all listed the DXGI
provider with keyword mask `0x8000000000000002` and level `0xff`, and all had
large cumulative session-wide loss counters. `discord_game_perf` also listed
DXGI, but with level `0x4`, `IndependentSession`, and zero loss. This is a
current configuration/counter correlation only. It does not show that the
same DXGI events were enabled, identify where a failed write occurred, or
prove the October 7 initiating peer. The DWM logger remains a lead, not a
causal finding. The exact-peer counterfactual is still blocked before STOP:
Enterprise Code Integrity rejected the unsigned guard and no approved signed
execution route has been confirmed. The user-approved one-logger STOP has not
been issued; no alternate or name-only stop was attempted.

The 12:09 process-check directory added seven manifest-covered files. Across
the 35 available recovery manifests, all 159 entries now verify by SHA-256;
the seven older partial/failed directories without directory manifests remain
identified as such. The raw snapshots remain local-only. No ETL was replayed,
no WPR/ETW session was started or changed, and no Windows security or service
setting was changed. The independent review of the earlier checkpoint found
no blocker or major issue and one minor correction about the first failed
command's unspecified output stream; that wording is corrected above.

## Recovery verification — 2026-10-09 12:16 UTC / 21:16 JST

At this recovery turn's intake, `master` and `origin/master` both pointed to
`279a2cd2f8901962342d43d1bccb9d812bb1fcb7`, and the tracked tree was clean.
The 43 untracked recovery evidence directories were preserved and not staged.
No local WPR/xperf/PresentMon/trace-gate or ETL-analysis task was running;
pre-existing Codex and SSH connections were left untouched. Previously active
review agents had completed. The `live_snapshot_review` agent was reused for
this checkpoint and has now completed its independent review.

After the 12:09 checkpoint, I made one broad read-only PDH attempt for
consumer/loss counters in five existing sessions, then one targeted retry
using the exact six counter paths that succeeded in the saved 10:47 query.
The broad attempt ran from `12:15:45.839Z` to `12:15:47.157Z` and exited with
`typeperf_exit=-1073738810` (`0xC0000BC6`, invalid data). Its emitted header
has six counter columns while its sample row has ten values. Because the
header and row cardinalities disagree, no value from that attempt is assigned
to a logger; it is preserved as invalid/inconclusive, not treated as zero or
partial proof. The exact six-path retry ran from `12:16:25.742Z` to
`12:16:27.028Z`, returned `typeperf_exit=0`, and sampled at
`12:16:27.025Z`:

| Logger | Realtime consumers | Session-wide Events Lost |
| --- | ---: | ---: |
| DWM-named `20261005T150227Z_dwm.exe_b41992e7` | 0 | 1,143,258,324 |
| HWiNFO64 | 1 | 200,170,190 |
| PMService | 1 | 0 |

These counters are session-wide. They neither identify which process owns a
consumer nor attribute losses to DXGI or event 42/43. They do not identify the
October 7 initiating peer. The earlier successful 10:47 sample is not used to
infer a precise rate because it is not a synchronized paired read. The broad
query and targeted retry have separate raw output, scripts, status, context,
and SHA-256 manifests under
`etw-attribution-20261007/recovery-pdh-counters-20261009T121546Z/` and
`etw-attribution-20261007/recovery-pdh-validated-counters-20261009T121625Z/`.

The recovery process inventory remains the read-only Windows snapshot from
`12:09:09.613Z`: WPR was not recording, and it found no `wpr.exe`, `xperf.exe`,
`trace_gate.exe`, or AMD `PresentMon-x64.exe`. This is the latest saved Windows
process snapshot, not a live claim for later instants. The local process check
for this recovery turn likewise found no WPR/xperf/PresentMon/trace-gate or
ETL-analysis task; pre-existing Codex and SSH connections were left running.
All 37 available recovery manifests now cover 173 files and verify by
SHA-256. The previously identified older partial attempts remain separate and
unmanifested. No evidence directory was overwritten or staged. No Windows
process, service, provider, ETW session, or policy was changed; no ETL was
replayed. The user-approved identity-guarded one-logger STOP remains
unperformed because the unsigned helper was rejected by Enterprise Code
Integrity and no approved signed execution path is confirmed. Exact peer
attribution remains unresolved.

Independent Luna review rechecked the two raw PDH outputs, all 37 manifests,
process-snapshot recency, and the no-intervention boundary. It found no
blocker, major, or minor issue. The invalid wide-query values remain
unassigned; the six-counter sample and stated attribution limits match the
saved evidence.

## Read-only logger inventory — 2026-10-09 12:23 UTC / 21:23 JST

At this checkpoint, `master` and `origin/master` matched at
`9a3209564278764ae0d0446b521c8e8857695b08` and tracked files were clean. I
made three read-only PDH attempts for RSX and Discord counters that the earlier
five-session query did not validate. The 12:21:55 script had an extra leading
backslash and `typeperf` reported that no valid counters were supplied. The
12:22:09 and 12:22:30 scripts are byte-identical (SHA-256
`7177cf052db24c9fe39b1070d2bec4ce1f4ec422dfe880cf7e4360ec2b2026dd`) and both
used the single-leading-backslash form; each returned `0xC0000BC6`, a PDH
version marker, and four `-1` values without counter headings. The 12:22:30
call inadvertently repeated the 12:22:09 query and added no independent
evidence. The cause of those two invalid-data results is unknown. None of the
values is interpreted as a consumer count or zero. Each attempt has its own
raw output, script, status, context, and SHA-256 manifest in a unique
directory. The failed attempts were preserved, not overwritten.

A read-only `wpr -status`, `xperf -loggers`, and filtered process inventory
was collected at approximately 12:23 UTC. Its local wrapper ran from
`2026-10-09T12:23:02.519Z` to `2026-10-09T12:23:04.127Z`; WPR status exited 0,
xperf exited 0, and SSH exited 0. The embedded capture timestamp precedes
these queries, and the process query has no separate read timestamp, so the
individual inventory reads cannot be assigned a more exact time. WPR said
“not recording.” Compared with the complete 12:06 logger inventory, the new
complete inventory had 41 sessions versus 42:
`RSXTraceSession` (ID `0x2e`) and `discord_game_perf` (ID `0x2f`) were no
longer listed, `WindowsUpdate_trace_log` (ID `0x2a`) was newly listed, and the
other 40 names and IDs matched. This only bounds their disappearance to the
two snapshots; it does not establish who stopped them or why. No stop or other
session-control operation was issued by this query.

The DWM-named logger (ID `0x29`) remains listed with DXGI enabled at level
`0xff`, 256/256 buffers free, zero logged-buffer loss, and cumulative
session-wide `Events Lost=1,143,889,575`. HWiNFO64 (ID `0x28`) remains listed
with the same DXGI mask, 256/256 buffers free, zero logged-buffer loss, and
`Events Lost=200,700,093`. `PMService` (ID `0x1d`) remains listed with zero
session-wide event loss. DWM and HWiNFO counters are higher than their 12:16
PDH values; no precise rate is inferred because the xperf counter-read instant
was not independently timestamped. The inventory does not attribute loss to
DXGI or any event ID. The separate 12:16 PDH sample still reports consumer
counts DWM=0, HWiNFO64=1, PMService=1; ownership of those consumers is unknown.

The filtered process query found `PresentMonService.exe` PID 4772,
`HWiNFO64.EXE` PID 40944, `RadeonSoftware.exe` PID 14272, and 17 `sshd.exe`
instances. It found no `wpr.exe`, `xperf.exe`, `trace_gate.exe`, or
`PresentMon-x64.exe` in that point-in-time result. The SSH chain created for
this inventory is PID 21124 (parent 4348, created 12:23:01.798Z) and PID 33224
(parent 21124, created 12:23:01.987Z). These are process-presence facts only;
this query did not measure working set or private memory. It made no change to
pre-existing target processes, services, providers, loggers, or policy; the
SSH/PowerShell/xperf query processes were transient. No ETL was read.

All 41 available recovery manifests now cover 201 distinct evidence files and
verify by SHA-256. The new raw evidence remains local and untracked. Independent
Luna review found no blocker or major issue; it identified the PDH retry and
timestamp wording corrections now applied above. The exact October 7
initiating peer remains unresolved; the approved identity-guarded STOP remains
unperformed because the unsigned helper was blocked by Enterprise Code
Integrity and no approved signed path is confirmed.

## Read-only post-review runtime check — 2026-10-09 approximately 12:29 UTC

After the wording review, a fresh read-only snapshot was collected with the
same inventory script and stored separately at
`ops/investigations/etw-attribution-20261007/recovery-live-inventory-20261009T122900Z/`.
The SSH wrapper ran from `12:29:00.008637Z` to `12:29:01.351184Z`; WPR,
xperf, and SSH all exited 0. WPR again reported “not recording.” The parsed
xperf output contains 41 loggers, with the same name/ID pairs as the 12:23
snapshot: RSXTraceSession and `discord_game_perf` remain absent, and
`WindowsUpdate_trace_log` remains present. No logger-control command was run.
An offline comparison of both preserved `xperf -loggers` outputs found no
differences in provider `Trace Flags` or other non-runtime logger settings for
any of the 41 sessions at these two snapshots. The comparison excluded
changing runtime counters, buffer counts, and logger thread IDs. This is
evidence against configuration drift at the sampled checkpoints, but cannot
exclude a transient change that was later reverted; it does not explain the
session-wide event losses.

The DWM-named logger still has 256/256 buffers free and zero logged-buffer
loss; its cumulative session-wide `Events Lost` is 1,144,232,655, compared
with 1,143,889,575 in the prior snapshot. HWiNFO64 still has 256/256 buffers
free and zero logged-buffer loss; its cumulative `Events Lost` is 201,033,390,
compared with 200,700,093. PMService remains at zero. These are session-wide
counters; the snapshots do not identify provider or event attribution, and no
precise loss rate is inferred because individual xperf read instants are not
stamped.

The selected process query again found `PresentMonService.exe` PID 4772,
`HWiNFO64.EXE` PID 40944, `RadeonSoftware.exe` PID 14272, and 17 `sshd.exe`
instances; it listed no `wpr.exe`, `xperf.exe`, `trace_gate.exe`, or
`PresentMon-x64.exe`. It did not collect memory counters. This confirms only
point-in-time process presence and category/count stability, not PID
continuity. The 12:29 SSH query chain used PIDs 4140 (parent 4348, created
12:28:59.284Z) and 39064 (parent 4140, created 12:28:59.483Z), replacing the
12:23 query chain PIDs 21124/33224. The separate raw outputs, script, context,
exit status, and SHA-256 manifest are preserved locally. No pre-existing
target process, service, ETW session, provider, or policy was modified; the
SSH/PowerShell/xperf query processes were transient. Across all 42 recovery
manifests, 207 entries reference 207 distinct evidence files, and all hashes
verify.

Independent Luna follow-up reviewed the corrected 12:23 narrative and found no
blocker, major, or minor finding. The current 12:29 checkpoint awaits its own
review. Exact peer attribution remains unresolved, and the approved
identity-guarded STOP remains unperformed while the helper signing constraint
is unresolved.

## Targeted PDH consumer/loss read — 2026-10-09 12:35 UTC / 21:35 JST

A read-only `typeperf` query reused the exact six PDH paths that succeeded at
12:16 and was saved separately at
`ops/investigations/etw-attribution-20261007/recovery-pdh-counters-20261009T123513Z/`.
It exited 0. The capture interval was `12:35:13.239Z`–`12:35:14.535Z`, with
the PDH sample timestamp at `12:35:14.533` (Windows local time `21:35:14.533`).
It reported DWM-named logger consumers=0 and session-wide cumulative
`Events Lost`=1,144,544,136; HWiNFO64 consumers=1 and session-wide cumulative
`Events Lost`=201,344,866; and PMService consumers=1 and session-wide
cumulative `Events Lost`=0. The consumer counts match the successful 12:16
sample. Consumer counts do not identify the consuming process, and the loss
counters do not identify a provider or event ID. The PDH values are broadly
consistent with the 12:29 xperf snapshot; since that snapshot's individual
xperf read time is unstamped, no exact inter-snapshot rate is derived.

No pre-existing process, service, ETW session, provider, or policy was
modified; the query used temporary SSH/PowerShell/typeperf processes. Its raw
output, script, context, exit status, and SHA-256 manifest remain local and
untracked. This sample adds no causal attribution. Exact peer attribution is
still unresolved; the guarded single-logger STOP remains unperformed.

## Bounded Event ID 19 query — 2026-10-09 12:40 UTC / 21:40 JST

A read-only query of `Microsoft-Windows-Kernel-EventTracing/Admin` searched
for Event ID 19 from `12:23:00.000Z` through `12:40:17.5955327Z`. The saved
query returned zero matching records and was not truncated. The channel was
enabled, circular, contained 278 records, and retained a record as old as
`2026-08-20T15:12:37.4328643Z`; channel enumeration succeeded. The Japanese
`Get-WinEvent` message means that no event matched the selection and is not a
query failure. The query script, JSON result, summary, status, context, and
hash manifest are preserved in
`etw-attribution-20261007/recovery-event19-readonly-20261009T124017Z/`.

This supports only the bounded statement that no matching retained Event ID
19 record was returned for that interval. It does not show that ETW loss did
not occur, that no event was emitted elsewhere, or that Event 19 is absent
outside the interval. The DWM/HWiNFO counters reported in the adjacent 12:29
and 12:35 checkpoints are session-wide cumulative values; the query does not
attribute them to providers or event IDs. No ETW control operation was issued.

During the recovery audit, a separate read-only Windows process/WPR query at
`12:41:58Z` reported WPR not recording and no `wpr.exe`, `xperf.exe`,
`trace_gate.exe`, or `PresentMon-x64.exe` among the selected processes. It
reported `PresentMonSharedService`, `HWiNFO64.EXE`, `RadeonSoftware.exe`,
AMD Crash Defender, AMD External Events Utility, and OpenSSH `sshd` as running.
No memory data was collected. The command output was not persisted as a raw
artifact, so treat this as a session recovery check rather than a durable
inventory; the latest retained full xperf inventory remains the 12:29 UTC
snapshot.

A later read-only `xperf -loggers` attempt returned to the local wrapper, but
the wrapper failed with `ReferenceError: TextEncoder is not defined` before
persisting stdout or exit codes. No logger values from that attempt are used,
and it was not repeated. Its script and failure note are preserved separately
in `etw-attribution-20261007/recovery-resume-live-inventory-20261009T124241Z/`.
No session-control command was issued. The initial independent review found
no defect in the query or its bounded interpretation; its only minor finding
was the missing documentation synchronization, now corrected. Follow-up
independent review found no remaining blocker, major, or minor issue. Across
45 recovery manifests, 223
referenced files verify by SHA-256; untracked evidence remains unstaged.
Exact peer attribution remains unresolved, and the approved identity-guarded
STOP remains unperformed.

## Read-only process-memory recovery — 2026-10-09 12:48 UTC / 21:48 JST

A Windows read-only process-memory query completed at
`2026-10-09T12:48:41.8915980Z` with SSH exit code 0 and reported
`remote_mutations=false`. The local writer failed after that completion because
it prefixed the evidence-directory path twice. Raw stdout and individual
process rows were not saved; the retained `summary.json` is explicitly a
normalized reconstruction from the completed tool response, and the query was
not repeated.

The displayed aggregate for 19 `sshd.exe` processes was 334,839,808 bytes
working set (319.328125 MiB) and 56,377,344 private bytes (53.765625 MiB).
Because the inventory ran over SSH, its aggregate may include the Windows-side
`sshd.exe` process serving the query. The missing raw rows prevent identifying
or subtracting the query's SSH process. The 19 matching processes together did
not total 21 GiB at this snapshot, but this does not establish the time, source,
or metric behind the earlier 21 GiB report.
The selected-process response also showed HWiNFO64 PID 40944, PresentMonService
PID 4772, and RadeonSoftware PID 14272 with their process-memory values in the
saved summary. No selected WPR, xperf, trace_gate, or PresentMon-x64 process
appeared. These are point-in-time process observations and do not attribute
the ETW event-delivery failure. No process, service, session, provider, or
policy was changed.

The script, context, status, and reconstructed summary are retained under
`etw-attribution-20261007/recovery-process-memory-20261009T124842Z-retry/`.
The SSH-aggregate caveat is recorded additively in
`ssh-query-aggregate-caveat.md` in that directory.
The earlier setup failure at 12:48:08 UTC is retained separately and records
that its remote query never ran. Current verification covers 47 recovery
manifests and 232 referenced files, all matching their SHA-256 values. Exact
peer attribution remains unresolved; the approved identity-guarded STOP is
still unperformed.

An independent read-only Luna review checked the binary-unit conversions, the
aggregate-only scope, the separation from the earlier 220 MiB snapshot, and the
raw-output limitation. It found no blocker, major, or minor finding; the raw
per-process response remains unavailable for independent rechecking.

## Post-restart state reconciliation — 2026-10-09 13:02 UTC / 22:02 JST

After the forced local-session restart, `git fetch origin` succeeded and
`master` still matched `origin/master` at `e2637146a240bcac053b15269219cb187329b54a`.
At that initial checkpoint there were no pre-existing tracked changes. The
current worktree has eight intentional unstaged recovery documentation,
counterfactual code, and test edits; all earlier recovery directories remain
untracked and untouched. The local process scan found no active WPR, xperf,
trace-gate, PresentMon CLI, pytest, or ETL-analysis task. Existing `codex
resume` processes and Blender MCP SSH connections were left running; no
process was killed. The initial agent check found prior reviewers complete;
`peer_attribution_alt` was reactivated after the all-session scan exposed an
interpretation limit. Its final read-only review found no blocker, major, or
minor issue.

A fresh Windows query at `2026-10-09T13:02:13.6728173Z` was read-only and
saved under
`etw-attribution-20261007/recovery-current-state-20261009T130213Z-920110/`.
Windows `LastBootUpTime` remains `2026-10-01T12:00:18.335Z`, so the forced
restart was confined to the local execution environment. WPR returned
“not recording.” The complete `xperf -loggers` output contained 40 loggers,
versus 41 at 12:29: `WindowsUpdate_trace_log` was absent and no logger was
added. DWM-named logger ID `0x29`, HWiNFO64 ID `0x28`, and PMService ID `0x1d`
remain. Their session-wide `Events Lost` were 1,149,424,149 / 205,718,700 / 0;
DWM and HWiNFO each reported 256 free buffers and zero logged/realtime buffer
loss. These totals do not identify provider/event loss. The 12:29 and 13:02
snapshots show only a point-in-time difference; no reason for the disappeared
WindowsUpdate logger is inferred.

The 13:02 process filter found PresentMonSharedService PID 4772, HWiNFO64 PID
40944, RadeonSoftware PID 14272, and 19 `sshd.exe` rows; the SSH query's own
processes may be included. A separate exact-name follow-up at
`2026-10-09T13:04:48.1595923Z` included `PresentMon-x64.exe` in the filter and
again found no such process, no WPR/xperf/trace-gate process, and the same
three selected applications. The saved process evidence is in
`etw-attribution-20261007/recovery-current-presentmon-process-check-20261009T130448Z-cb600a/`.
Both queries were read-only. Their raw outputs, scripts, contexts, exit codes,
summaries, and SHA-256 manifests remain local.

## All-session retained Event 19 scan and counterfactual review — 2026-10-09

The offline audit in
`etw-attribution-20261007/recovery-event19-all-session-audit-20261009T125821Z/`
streams the pinned 31,142,059-byte `observer_events.csv` (SHA-256
`44830e4e511c56e76f99bdc63ffe7908b88646dae4fb1b500153c74ddc8ed712`). It
validated 71,694 Event 19 rows, all with the expected 22-field layout. Within
the retained observer output, the DXGI provider GUID plus status
`0xC0000017` and lost event IDs 42/43 appear for DWM (1,162 each), RSX (1,162
each), and Standard (1,142/1,141). No matching notice appears for HWiNFO,
PMService, or another session in this bounded subset. Each of the three
sessions has 257 notices per lost event ID for producer PID/TID 42724/2300.
Independent Luna review reproduced the row count, field mapping, and counts.

This is a scan of retained observer notices, not a per-session loss census:
absence of a matching row does not prove absence of session-wide loss or a
loss that produced no retained notice. All three sessions report the target
producer, so this adds no unique initiating-peer attribution.

The same review found a major experiment-interpretation limitation in
`counterfactual/run_peer_counterfactual.py`: it compares the current DXGI
destinations between its own initial and pre-STOP snapshots but not against
the full October 7 peer set. Its saved `baseline-peers.json` contains the DWM
target configuration, not the complete historical peer inventory. RSX is
present in the October 7 notice sequence but absent from the latest October 9
logger inventory. A successful one-way STOP could therefore measure an
effect under the future test-time conditions, but could not alone reconstruct
the October 7 initiating peer; the target session and buffers cannot be
restored for A-B-A. The plan and generated `inputs.json` now carry this
interpretation boundary, with a regression test. This does not relax the
pre-STOP identity/configuration/zero-consumer guards.

The exact-identity STOP remains unperformed: Enterprise Code Integrity blocks
the unsigned helper before execution, and no approved signing route is
confirmed. No process, service, logger, provider, or policy was changed. All
50 recovery manifests covering 248 files verify by SHA-256; raw evidence
remains local and untracked.

Recovery validation completed with 17 focused counterfactual tests passing;
`.venv/bin/python -m pytest -q tests` passed 600 with 2 skipped;
`.venv/bin/python -m pytest -q tools/wpr_etl/tests` passed 34; and
`.venv/bin/python -m pytest -q` passed 634 with 2 skipped. Windows package
consistency, `.venv/bin/python -m compileall -q src`, and `git diff --check` passed.
Independent Luna review verified the Event 19 counts and source hash, checked
that the existing STOP guards were unchanged, and found no blocker, major, or
minor issue. The first manifest-check command used an incompatible working
directory and did not alter evidence. A path-aware verification resolved the
three relative-path conventions used by existing manifests and confirmed all
50 manifests and 248 referenced files. No Windows STOP/runtime probe was run
after recovery.

## Post-commit reconciliation — 2026-10-09 13:10 UTC

The recovery checkpoint and counterfactual interpretation guard are committed
as `dc15ce59057a382f68542629f5aa6ae9f84941e3` and pushed to `origin/master`.
The current tracked tree is clean and `HEAD == origin/master`; 56 recovery
evidence directories remain local and untracked. Their 50 manifests cover 248
files, and the path-aware SHA-256 verification passed. The agents that were
reactivated for independent review have completed; no project test, WPR,
xperf, trace-gate, PresentMon CLI, or ETL-analysis process remains active in
the local process scan. Existing Codex resume and Blender MCP SSH processes
were left untouched.

The recovery outcome and evidence limits were reported to GitHub Issue #2 in
[comment 6081593449](https://github.com/Parumezatizu/PerfLens/issues/2#issuecomment-6081593449).
Issue #2 remains open. The exact-identity STOP was not run because Enterprise
Code Integrity rejected the unsigned helper before target execution. No
existing ETW session was changed. Continue the P0 with read-only historical
evidence/source review; any further STOP still requires the already-scoped
identity guard to run through an approved signed helper, and a current-state
effect must not be described as unique October 7 attribution.
