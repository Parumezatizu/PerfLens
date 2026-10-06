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
  and correlation returned `no_candidates`; memory output was empty.
  SSH-versus-desktop limitation is not established.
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
