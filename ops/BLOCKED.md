# Blocked Work

The base Stutter Light integration and stale-owner recovery path are
implemented and tested. Live-frame acceptance, strict ownership proof against
same-user metadata forgery, and release verification remain open engineering
and external verification items:

- `B-001` current PresentMon live-frame acceptance and active-game
  `PERFLENS_REAL_CSV` remain open. The deterministic visible hardware D3D11
  workload ran in interactive Session 2, drew to a real swap chain, and
  recorded 1,200 QPC frame intervals plus an injected 267.0674 ms hitch.
  PresentMon 2.5.1 produced zero stdout/file rows under the production command
  and eight CLI variants, with 827–12,348 reported lost events; a
  process-name-before-launch run also had zero rows while the workload logged
  187 QPC frames and a 267.1457 ms hitch, with 22,689 lost events. The latest
  PerfLens run's workload logged a 267.378 ms hitch at frame 120/QPC
  4016332104121; the live parser reported `no_csv_header`, zero live/Raw rows,
  and 13,148 lost events. Session 2, process selection, startup order, output
  mode, and metrics/tracking/buffer options were tested; the exact PresentMon/
  ETW cause remains unknown. In that same Run, the 16,777,216-byte WPR ETL
  had zero lost events/buffers, valid QPC/UTC alignment (38,228 ns maximum
  residual), and 12,399 normalized records. ETL source stability and byte-
  identical normalization recheck passed, but the detector had no candidate
  and correlation returned `no_candidates`; memory output was empty. A new
  short graphics-only xperf ETL captured DXGI Present Start/Stop and DxgKrnl
  event sequences with zero ETL loss. PresentMon 2.4.1, 2.5.1, and 2.6.0 each
  replayed that same ETL to 269 target rows and the injected 266.7878 ms hitch.
  On the same workload, all three versions' live stdout remained empty in a
  sequential run; each reported roughly 12.8–13.6k lost events, while sampled
  logger snapshots had zero lost buffers and 244/256 buffers free. The
  observed failure is somewhere in PresentMon's live ETW-to-output path,
  before PerfLens parsing. These tests do not isolate collection/event
  delivery, live frame reconstruction, and CSV/stdout output from one another.
  Existing DWM and RSX loggers showed about 178.9M and 175.1M cumulative lost
  events during the
  test. They were preserved, and their contribution is not proven. A
  `RunLevel Highest` scheduled task did not reproduce Issue #441's UAC trigger.
  A manual interactive `Start-Process -Verb RunAs` probe verified a
  high-integrity administrator child with the same user SID and Session 3.
  Separate fresh medium- and high-integrity PresentMon captures both produced
  zero rows and reported 29,923 and 34,986 lost ETW events; after stdout was
  only a 2-byte UTF-16 BOM. The after workload completed 302 frames and a
  266.9736 ms hitch. This did not reproduce Issue #441-style output recovery.
  The medium process exited before UAC and the elevated phase launched a new
  process, so same-process recovery remains untested. SSH `LogonType=3` is not
  causal evidence. Windows PowerShell 5.1's ANSI decoding caused a separate
  JSON aggregation exception after the elevated child had completed with exit
  0. The shared UTF-8 helper and non-ASCII fixture test now pass, and the saved
  real result aggregates successfully. `security_events.json` still contains
  selected 4624/4672 fields, not raw event XML. Results are under
  `C:\PerfLens-E2E\investigation\session-trigger-manual\results\20261006T124845Z_24f3e999`.
  A sidecar consumer attached to the active AMD `RSXTraceSession` saw no
  graphics records during a short Session 3 D3D11 workload, which cannot show
  what the PM's own callback received. Read-only snapshots found that the old
  DWM logger and AMD RSX logger remained active and their aggregate lost-event
  counters rose to 398,131,428 and 171,568,502, with zero lost buffers; AMD's
  PresentMon process and Intel's service remained running. These observations
  establish concurrency and aggregate logger loss, not causality. No existing
  logger or vendor process was stopped or reconfigured. PresentMon's own loss
  count is session-wide, not provider/event-specific. The pinned v2.5.1
  instrumented source and patch are staged on Windows. Its TSV records callback
  provider/event arrivals, downstream stages, and one-second aggregate
  loss/buffer snapshots; provider-specific loss attribution remains inferential
  against the independent ETL. The patch needs C++ build tools that are not
  installed. No PerfLens runtime/parser/detector changes were made. See
  `ops/investigations/WIN-001-2026-10-06.md`.
- `B-002` executable installer, clean-machine install/uninstall, Authenticode,
  DLL dependency, and SBOM checks remain open. Include the optional ETW extractor
  only after its distribution requirements are met.
- `B-003` product WPR/ETW integration is implemented for Stutter Light, but the
  Microsoft TraceProcessing extractor's redistribution terms and required
  user-facing conditions need approval before release bundling. Local staging
  and package inclusion are explicit opt-ins; the default package omits it.
- `B-004` abrupt recovery is implemented for a durable, non-tampered local
  owner record and passed the Windows forced-child-termination test. Recovery
  preserved a live owner, saved the stale owner's exact ETL, and left an active
  same-name foreign logger untouched when its marker was `starting`. However,
  the local JSON record is not independent OS proof: another process under the
  same Windows user could forge a `recording` record for a foreign logger, and
  WPR exposes no creator PID/creation identity to verify it independently.
  Therefore the literal guarantee that recovery can never stop a foreign
  same-user session remains open. A trusted OS-protected ownership authority or
  manual-only handling of unverifiable sessions is needed before calling this
  fully resolved.

Each entry names the remaining dependency or engineering work and next action.
Remove it once the relevant evidence or fix is available.
