# Blocked Work

The base Stutter Light integration is implemented. Live-frame acceptance,
release verification, and abrupt-exit recovery remain open engineering and
external verification items:

- `B-001` active-game `PERFLENS_REAL_CSV` and representative hitch acceptance
  remain open. One earlier Windows DWM capture produced real `FrameTime` and
  QPC rows, but predates the current live detector; later desktop retries
  produced no PresentMon rows. Current detector execution on live Windows
  frames, a game swap chain, and a real game hitch are unconfirmed.
- `B-002` executable installer, clean-machine install/uninstall, Authenticode,
  DLL dependency, and SBOM checks remain open. Include the optional ETW extractor
  only after its distribution requirements are met.
- `B-003` product WPR/ETW integration is implemented for Stutter Light, but the
  Microsoft TraceProcessing extractor's redistribution terms and required
  user-facing conditions need approval before release bundling. Local staging
  and package inclusion are explicit opt-ins; the default package omits it.
- `B-004` forced PerfLens termination or an OS crash can bypass `atexit` and
  leave its owned WPR instance recording. Normal stop and interpreter-shutdown
  cleanup are implemented; a separate watchdog or stale-session recovery path
  is not. Next action: design crash recovery that proves ownership and never
  stops a live foreign PerfLens/WPR instance.

Each entry names the remaining dependency or engineering work and next action.
Remove it once the relevant evidence or fix is available.
