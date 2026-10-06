# PerfLens Backlog

Priority uses `P0` for the next executable task, `P1` for the next layer, and
`P2` for later platform work. Keep one task marked `READY` as the autonomous
starting point when no human decision is required.

プロジェクトの現状と仕様を人向けに説明した文書は
[`docs/PROJECT_STATUS_JA.md`](../docs/PROJECT_STATUS_JA.md)を参照。

## P0

- `WIN-001` **BLOCKED** — A 5-second graphics ETL from the visible hardware
  D3D11/DXGI workload contains target Present events, reports zero ETL event
  loss, and replays to 269 frame rows (including the injected 266.7878 ms
  hitch) in PresentMon 2.4.1, 2.5.1, and 2.6.0. A sequential live comparison
  on the same Session 2 workload still produces zero stdout bytes/rows in all
  three versions, with 12,768–13,553 PresentMon-reported lost events and zero
  lost buffers in observed logger snapshots. This places the failure before
  PerfLens parsing and somewhere in PresentMon's live ETW-to-output path;
  collection/event delivery, frame reconstruction, and CSV/stdout output have
  not been isolated from one another. Existing DWM and RSX logger loss
  counters are large and those sessions were not changed,
  so their causal role is unknown. The manual interactive UAC probe did not
  reproduce Issue #441-style output recovery: separate fresh medium- and
  high-integrity captures both produced zero rows and reported 29,923 and
  34,986 lost ETW events. The after workload still recorded 302 frames and a
  266.9736 ms hitch; PresentMon stdout was only a 2-byte UTF-16 BOM. The same
  running process was not carried across UAC, so same-process recovery remains
  untested. The orchestration exception was a separate Windows PowerShell 5.1
  ANSI-decoding bug; a UTF-8 helper and non-ASCII regression test now pass,
  including aggregation of the saved real result. Existing AMD RSX and DWM
  logger counters continue to rise with zero lost buffers, but this does not
  establish causality. A read-only sidecar consumer received no graphics
  records from the active AMD session, so it cannot stand in for the PM's own
  callback. The next step is to build and run the pinned PresentMon live
  instrumentation from callback arrival through PresentData completion and
  CSV output. The staged source captures one-second cumulative logger-loss/buffer snapshots
  (`--track_etw_status`); ETW exposes no provider-specific loss counter, so
  attribution must be inferred from missing event sequences against the
  independent ETL. Upstream source and an applyable diagnostic patch are staged
  on Windows; native build tools are missing there. The remaining work requires
  installing Visual Studio 2022 C++ Build Tools and a Windows SDK on the test
  machine. See
  `ops/investigations/WIN-001-2026-10-06.md` and UAC results under
  `C:\PerfLens-E2E\investigation\session-trigger-manual\results\20261006T124845Z_24f3e999`.
- `PKG-001` **BLOCKED** — Build and smoke-test the Windows installer on a clean
  machine, then verify signature, DLL dependencies, notices, and SBOM.

## P1

- `SRC-002` **IN PROGRESS** — Integrate one-process PresentMon live candidate
  detection, optional bounded WPR Light Raw capture, verified QPC/UTC mapping,
  TraceProcessing normalization, and cautious post-stop correlation without
  changing PresentMon-only compatibility. The code and unit gates are in
  place. Windows WPR Memory capture, QPC/UTC fit, ETL extraction, and synthetic
  correlation were previously smoke-tested. The latest same-session DXGI run
  saved and normalized WPR ETL, verified the extraction source stayed
  unchanged, matched the stored and replayed normalization byte-for-byte, and
  reached the real correlation function with an empty detector output
  (`no_candidates`). PresentMon's empty Raw CSV means live candidate
  generation and candidate-to-ETW evidence remain unverified. A real game
  hitch remains outside the evidence collected so far.

- `B-004` **PARTIAL / BLOCKED** — Durable owner identity and stale-session
  recovery pass the Windows abrupt-kill test, and a live same-name foreign
  logger with only a `starting` marker remains untouched. The JSON owner record
  is not an OS-attested proof: a hostile process running as the same Windows
  user could forge a `recording` record, while WPR exposes no independent owner
  PID. Strict foreign-session protection therefore needs an OS-protected
  ownership authority or a policy that leaves unverifiable recovery manual.

## P2

- `SRC-001` — Add HWiNFO import normalizer after format and redistribution
  review.
- `SRC-003` — Add Linux collector/fixture path.
- `AUTO-001` — Add repeatable capture presets, safe exports, and local rules.
- `REMOTE-001` — Design optional Windows Collector to Linux service upload.

When a task is completed, move it to the completed section with the commit
hash and add the next task to `READY`.

## Completed

- `ETL-ANALYSIS-001` — Inventory Store/legacy WPA tooling, build a read-only
  Windows TraceProcessing extractor, and create a reusable Ubuntu analyzer;
  extracted and classified the 2026-10-02 WPR trace, then added symmetric
  edge trimming, invalid DPC timestamp handling, and >=80%-coverage CPU-bin
  context filtering with corrected candidate-rate exposure. The filtered view
  retains 412 candidates; capture-specific raw and report files remain in
  ignored `artifacts/wpr_etl/`; commits `c6c8391`, `30845ac`, and `b08c37e`.
- `FOUNDATION-001` — v0.2 Windows capture, bundled PresentMon, session storage,
  deterministic CSV analysis, AI handoff, and packaging definitions.
- `ANALYSIS-001` — PresentMon CSV quality-aware normalization and compatibility
  tests, commit `f313c2c`.
- `DOCS-001` — Platform architecture proposal and autonomous project records,
  commit `8442c0c`.
- `PLAT-001` — Source-neutral domain models, pipeline ports, legacy mappings,
  validation, and contract tests, commit `19dddd4`.
- `PLAT-002` — Immutable filesystem ArtifactStore, versioned Run manifest,
  SHA-256/size revalidation, and safe URI handling, commit `f14799c`.
- `PLAT-003` — Rebuildable SQLite Run/Artifact/Environment/Machine metadata
  catalog with schema rejection, transactional rebuild, and no raw bytes in
  the database, commit `ba22abd`.
- `ANALYSIS-002` — Versioned metric definitions and a deterministic
  `NormalizedDataset` → `AnalysisReport` adapter with evidence-backed
  `DerivedMetric`/`Event` read models, commit `1e567a2`.
- `NORM-001` — PresentMon CSV stream normalizer to canonical Samples with raw
  Artifact provenance and bounded normalization quality Event, commit
  `8d1e97c`.
- `REANALYZE-001` — Read-only Raw Run → Normalize → Deterministic Analysis
  service with Environment and evidence provenance validation, commit
  `1489651`.
- `IMPORT-001` — Read-only v0 SessionStore compatibility importer with
  immutable Run/Artifact output, source fingerprint checks, optional-file
  support, and safe rollback/preflight behavior, commit `bbaeffe`.
- `REPORT-001` — Deterministic normalized-dataset and analysis-report JSON
  Derived Artifacts with Run-scoped IDs, provenance retention, idempotent
  persistence, and derived-only rollback, commit `3b28d03`.
- `INTEGRATE-001` — Additive capture completion bridge from the existing v0
  session files to Run/Raw/Normalized/Analysis Artifacts, enabled by default
  in GUI/CLI with failure warnings and v0 compatibility, commit `6dfce0e`.
- `COMPARE-001` — Deterministic same-machine A/B comparison of Run snapshots
  and AnalysisReports with definition checks, explicit missing-data warnings,
  evidence retention, and no Raw Storage access, commit `aab6b42`.
- `VIZ-001` — Source-neutral session-browser and frame-time read models with
  provenance validation, quality/stutter markers, deterministic decimation,
  and no CSV or Collector access, commit `9bc21fc`.
- `VIZ-002` — Post-capture Tkinter frame-time chart over the immutable read
  model, with v0 fallback on platform/view failure and no capture-time drawing,
  commit `b4ab9d6`.
- `VIZ-003` — Manifest-backed local session browser that displays only
  Run/Environment/Machine/Artifact metadata and closes before capture, commits
  `9218181` and `7028d37`.
- `VIZ-004` — Worker-backed historical Run reanalysis with the shared bounded
  frame-time view and request-token protection against stale UI results,
  commit `3973d90`.
- `VIZ-005` — Two-Run comparison UI with one-worker reanalysis, deterministic
  Baseline/Target ordering, validated `ComparisonView`, compatibility warning
  rendering, and stale-result protection, commit `7a8e8c6`.
- `VIZ-006` — Manifest-backed history filters for application, Run state, and
  inclusive timezone-aware start dates, with stale selection invalidation and
  invalid-input clearing, commit `36fa1a7`.
- `AUTO-001` — Named standard/compatibility CapturePresets, Raw-free bounded
  JSON export, deterministic threshold evaluation, protected export roots, and
  no external actions, commit `326389b`.
- `AUTO-002` — Completed-result GUI action for Raw-free bounded JSON export,
  retaining the platform reanalysis result and protecting Platform/session
  roots, commit `1950946`.
- `AUTO-003` — History comparison-window action for bounded Raw-free JSON
  export of validated ComparisonView results, with stale/failed result
  protection, commit `49fb5ad`.
- `AUTO-004` — Historical single-Run JSON export that reuses the worker's
  immutable ReanalysisResult and enables saving only for the current successful
  selection, commit `e208324`.
- `AUTO-005` — Historical single-Run AI handoff that reuses the worker's
  immutable ReanalysisResult, sanitizes persisted metadata, and copies a
  deterministic Raw-free prompt without reopening Raw Storage, commit
  `cffbca8`.
- `AUTO-006` — Historical single-Run AI prompt file save that reuses the
  retained `ReanalysisResult`, writes bounded UTF-8 text atomically, and
  protects Platform/Session roots, commit `6ba6ddf`.
- `AUTO-007` — Current completed-result AI prompt file save that reuses the
  durable session prompt, protects Platform/Session/current-Run roots, and
  preserves the v0 fallback, commit `d0f982e`.
- `CATALOG-001` — Catalog-backed history metadata read cache with manifest
  rebuild, Raw-free RunManifest reconstruction, filesystem fallback, and
  post-capture registration, commit `0195673`.
- `UI-001` — Tkinter capture-flow UI design, accessibility rules, non-character
  decoration policy, and a non-runtime generated background candidate, commit
  `f14799c`.
- `PERF-001` — Added a reproducible deterministic PresentMon-compatible CSV and
  analysis benchmark, strict JSON output, bounded row input, and benchmark
  regression tests, commit `acef3e7`.
- `PERF-002` — Profiled the CSV path with traced and untraced measurements and
  documented a contract-preserving row-processing optimization boundary,
  commit `b3f12ee`.
