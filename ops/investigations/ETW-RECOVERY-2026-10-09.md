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
