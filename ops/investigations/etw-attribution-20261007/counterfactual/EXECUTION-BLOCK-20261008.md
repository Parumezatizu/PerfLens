# Counterfactual execution blocker — 2026-10-08

The user approved one stop of `20261005T150227Z_dwm.exe_b41992e7`, subject to
rechecking its identity, configuration, and zero realtime consumers immediately
before the stop. The approved stop has **not** occurred.

The first interactive scheduled task ran as the approved user in Session 3 but
failed before it started the Python probe. Its initial integrity-SID lookup
returned no value from `.NET WindowsIdentity.Groups`. The task status remains
under
`C:\PerfLens-E2E\investigation\peer-counterfactual-approved-20261008-r1\run_peer_counterfactual_task-status.json`;
it records `result_path: null`. The task was unregistered and the `results/`
directory was never created. The check was corrected to read the mandatory
label SID from `whoami /groups`, and the updated scripts were rebuilt and parsed.

Code Integrity Operational events 3033 and 3077 at 2026-10-08 06:12:45 UTC
then recorded that PowerShell could not load the newly built unsigned
`trace_gate.exe`: it did not meet the Enterprise signing level requirement.
The reported policy ID is `{0283ac0f-fff1-49ae-ada1-8a933130cad6}`. No
persistent execution policy, Code Integrity policy, trust store, or signature
setting was changed. The first scheduled task was launched with a process-scoped
PowerShell `-ExecutionPolicy Bypass` argument; this did not change persistent
policy. A later read-only `Get-ExecutionPolicy` returned the effective policy
`Restricted`; `Get-ExecutionPolicy -List` showed all scopes as `Undefined`, so
the local task launch retains that process-scoped argument. It does not bypass
Code Integrity. The task's C++ self-test and Python runner were not rerun after
the signing block was confirmed. The observer executable was not attempted at
runtime.

Accordingly, no event19 observer started, none of the four PresentMon probes
ran, and the target STOP command was never invoked. The task status and absent
results directory corroborate that it failed before the probe. No existing
logger, DWM process, vendor process/service, or other ETW session was stopped
or changed.

A direct read-only gate query before the policy block returned the approved
target name, GUID `{3C24B945-C03E-11F1-916D-C8A3E87FC7B0}`, handle `41`, mode
`8388864`, and zero realtime consumers. A later read-only xperf inventory at
about 06:16 UTC listed Logger Id `0x29`, 256/256 buffers free, 337 buffers
written, 820,038,089 events lost, and zero lost buffers. A fresh read-only
query at 06:28 UTC still listed the same logger and Logger Id, 256/256 buffers
free, 337 buffers written, 820,041,183 events lost, and zero lost buffers.
`logman query -ets` still showed the configured providers. These CLI outputs
did not expose the session GUID or realtime-consumer count; the counter's
current continuous lifetime is not proven.

The focused safety suite passed 23 tests. The full suite passed 454 tests with
2 skipped; package validation, `compileall`, `git diff --check`, the Windows
MSVC build, and PowerShell parsing of the outer and embedded task scripts
passed. Windows runtime verification is incomplete because of the signing
policy.

Independent review found that the runner checked relevant provider names and
before/stop stability but did not compare all static settings and masks with
the saved historical configuration. The runner now requires exact normalized
matches for all stable fields and provider levels/keywords/match-all masks from
`baseline-peers.json`. It also pins both C++ helper SHA-256 values. The focused
safety suite now passes 25 tests; the full suite remains 454 passed and 2
skipped.

Read-only checks found `xperf`, `logman`, `wpr`, PowerShell, and SDK `signtool`
have valid Microsoft signatures. `xperf -loggers` exposes logger id, mode,
loss, buffers, and provider flags but no session GUID. `logman query -ets`
exposes provider GUIDs/levels/keywords and configuration but not the session
GUID, handle, or consumer count. `Get-Counter` reads consumer count by session
name. Their stop commands are name-based and cannot bind the STOP to the
approved session GUID. No Code Signing EKU certificate or approved local
signing procedure was found; an external signing service has not been ruled
out. Thus the standard-tool route cannot satisfy the current exact-identity
guard.

To resume with the exact guard, the helper executables need an approved
Enterprise signing path. A route that stops by logger name without session GUID
verification requires a separately reviewed design and the user's approval.
Do not relax or bypass the device's Code Integrity policy as part of this
experiment.

## Handle-addressed STOP API review — 2026-10-09

Microsoft's [`QueryAllTracesW`](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/nf-evntrace-queryalltracesw)
can enumerate properties for sessions the caller may query (but not private
logger sessions). Its example reports `Wnode.HistoricalContext` as the session
ID; Microsoft's [`WNODE_HEADER` reference](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/wmistr/ns-wmistr-_wnode_header)
defines that member as the event-tracing session handle. [`ControlTraceW`](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/nf-evntrace-controltracew)
accepts a `CONTROLTRACE_ID` and permits a null instance name when a valid
nonzero handle is supplied. Therefore the enumerated handle can be used for a
handle-addressed query/STOP, but it is not an atomic identity guarantee.

Independent Luna review confirmed that Microsoft does not document a
conditional compare-and-stop operation, an ID-generation guarantee against
reuse after session termination, or that passing both a nonzero ID and a name
requires them to match. This is an inference about the documented race boundary,
not evidence that ID reuse occurred. The existing guard already re-queries the
name, validates the GUID/handle/mode/zero consumers, while the runner checks
stable configuration, then issues STOP by the pinned handle; switching
discovery to `QueryAllTracesW` would not remove the check-to-STOP race. The
already approved experiment remains bounded
best-effort handle targeting, subject to its recorded race limitation, and the
unsigned helper remains blocked by Enterprise Code Integrity. No source,
signature, policy, process, or ETW session was changed during this review.

## Historical interpretation boundary — 2026-10-09

Independent review of the runner found that it compares the current DXGI
enable destinations across its own pre-STOP snapshots, but does not compare
them with the complete October 7 peer set. `baseline-peers.json` stores the
target logger's configuration only. The October 7 Event 19 notices include
RSXTraceSession; the latest October 9 full inventory does not list RSX. The
target STOP would also discard the session and unflushed buffers, so the
experiment cannot perform an A-B-A restoration.

The runner now records that its result is limited to the current peer
configuration and workload, with historical peer-set comparison marked as
not performed. Even if the signed-helper blocker is resolved and the probe
completes, its result alone must not be reported as proof of the October 7
initiating peer. The STOP remains unissued; this clarification does not alter
the existing exact-identity, configuration, or zero-consumer preconditions.
