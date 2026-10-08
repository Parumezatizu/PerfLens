# Blocked Work

The base Stutter Light integration and stale-owner recovery path are
implemented and tested. Live-frame acceptance, strict ownership proof against
same-user metadata forgery, and release verification remain open engineering
and external verification items:

- `B-001` default packaged PresentMon live-frame acceptance and
  `PERFLENS_REAL_CSV` remain open. Two distinct failures are now characterized:
  a short capture can flush pending frames at the first `CompletePresent`
  synchronization, and standard realtime mode can lose target DXGI callbacks
  before PresentMon receives them. In a matched instrumented v2.5.1 A/B, the
  standard-mode run ended at 23,239 `EventsLost` with zero target DXGI IDs
  42/43 callbacks; a build differing only by
  `EVENT_TRACE_INDEPENDENT_SESSION_MODE` reported zero loss and wrote 270 CSV
  rows. Microsoft's ETW documentation describes the flag as isolating a
  session from `EventWrite` failures in other sessions. This strongly
  implicates cross-session ETW interference in this test environment, but does
  not identify the specific peer logger/provider. The matched A/B was repeated
  in both run orders with the same outcome; the reverse-order capture contained
  267 target callbacks per event ID in IndependentSession ETL and none in the
  standard-mode live callback, while standard-mode ETL contained 269 per ID.
  Own-session periodic-FLUSH comparison also passed in both orders, with 210
  strict rows and zero loss per run, and materially shorter callback-delivery
  medians. This supports ETW buffer delivery as a substantial contributor but
  does not establish unique FlushTimer causation or explain older processing
  and output tails. An isolated PerfLens clone using the independent-session
  diagnostic binary passed the product live path (210 live/Raw rows, one
  matched hitch candidate, WPR ETL extraction, and partial CPU/disk
  correlation), but the packaged component is unchanged. Its WPR profile does
  not capture graphics providers, and it is not active-game evidence. Existing
  DWM/RSX sessions, AMD PresentMon, and Intel's service were inspected
  read-only and left unchanged. Package/OS gates and active-game overhead
  acceptance remain open. See
  `ops/investigations/WIN-001-2026-10-06.md` and
  `ops/investigations/etw-attribution-20261007/`.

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
