# PerfLens State

Updated: 2026-10-03

## Current objective

Evolve the existing Windows-first PerfLens application into the local-first
platform described in `docs/VISION.md`, while retaining raw data and keeping
PresentMon behind collector/normalizer adapters.

## Current phase

Phase 1/2/4/5/6 integration is in progress. `PLAT-001`, `PLAT-002`, `PLAT-003`,
`ANALYSIS-002`, `NORM-001`, `REANALYZE-001`, `IMPORT-001`, `REPORT-001`,
`INTEGRATE-001`, `COMPARE-001`, `VIZ-001`, `VIZ-002`, `VIZ-003`, and `VIZ-004` are complete:
source-neutral domain contracts, immutable filesystem artifacts, versioned Run
manifests, a disposable SQLite metadata catalog, a deterministic versioned
analysis report boundary, a PresentMon-to-NormalizedDataset adapter, a
read-only reanalysis service, a safe v0 compatibility importer, deterministic
Derived Artifact persistence, the end-to-end capture bridge, and a
Raw-independent same-machine comparison read model, plus validated
source-neutral visualization read models, the first post-capture frame-time
chart, a manifest-backed local history browser, worker-backed historical Run
reanalysis, the first two-Run comparison workflow, manifest-only history
 filters, the first read-only automation slice, completed-result GUI Raw-free
 summary export, history comparison JSON export, historical single-Run JSON
 export, both historical/current AI prompt file exports, and the catalog-backed
 history metadata cache are in place. `PERF-001` and `PERF-002` are complete:
 the repository has a reproducible large-capture benchmark, and the CSV
 profile now defines a contract-preserving optimization boundary. The next
 acceptance tasks are `WIN-001` and `PKG-001`, but both require Windows
 evidence unavailable in this Linux workspace. UI design is documented, and
implementation can build on stable analysis/comparison/visualization
contracts. An operational WPR ETL analysis slice (`ETL-ANALYSIS-001`) also
established a read-only Windows TraceProcessing extractor and an offline Ubuntu
analyzer; its capture-specific outputs stay under ignored `artifacts/wpr_etl/`
and do not constitute the product ETW adapter.

## Baseline

- Last platform commit: `acef3e7`.
- Previous platform commit: `0195673`.
- Existing v0.2 workflow: Windows process selection, bundled PresentMon,
  post-capture CSV normalization, deterministic analysis, session files, GUI,
  CLI, and manual AI handoff.
- Existing runtime: Python 3.12+, standard-library production dependencies,
  pytest development dependency, Tkinter desktop UI.
- Existing raw source of truth: per-session `capture.csv` plus manifest/status.
- Existing verification from the last code change: `355 passed, 1 skipped`; the
  skipped test requires a real Windows CSV. Re-run gates after every code edit.
- The canonical `docs/` and `ops/` structure, autonomous work order, and
  escalation rules are now committed. Local performance investigation is
  complete; the next task is the blocked Windows capture/packaging evidence.

## Design decisions in force

- Pipeline: Collection → Raw Storage → Normalization → Analysis → Comparison
  → Visualization → Automation.
- Raw artifacts are retained and derived output is reproducible.
- Collector-specific schemas stop at normalization.
- Run/Environment/Machine/Sample/Event/Artifact/Derived Metric are the target
  vocabulary.
- Python and the current desktop workflow continue while ports are introduced.
- Filesystem raw artifacts come before SQLite catalog; remote HTTP comes later.
- Deterministic Analysis Engine precedes AI interpretation.
- `PLAT-001` keeps the new contracts additive; the existing collector, CSV,
  session, GUI, and CLI paths remain unchanged.
- `PLAT-002` keeps the existing v0 session directories untouched. The new
  ArtifactStore verifies stored raw bytes against manifest SHA-256 and size on
  open; missing/corrupt artifacts are errors, not silently accepted data.
- `PLAT-003` keeps SQLite as a disposable metadata/search read model. It stores
  no raw bytes, rejects incompatible schema versions, preserves artifact order,
  and rejects cross-Run artifact reuse or conflicting historical snapshots.
- `ANALYSIS-002` keeps `AnalysisPipeline` as a v0 compatibility facade while
  exposing a source-neutral `DeterministicAnalysisEngine`; unavailable
  normalized quality facts remain `None` rather than guessed values.
- `NORM-001` reuses `CsvReader` through an explicit binary stream boundary and
  retains parser quality as source-neutral data; the Raw Artifact is never
  rewritten.
- `REANALYZE-001` makes the storage boundary read-only for reanalysis and
  rejects Dataset/Report provenance outside the Run manifest.
- `IMPORT-001` reads legacy v0 files without modifying them, maps the capture
  to the stable `presentmon` source boundary, retains optional known files,
  and rejects partial existing-Run upgrades before any target write.
- `REPORT-001` stores normalized and deterministic analysis outputs as separate
  versioned JSON Derived Artifacts. IDs are Run-scoped and content-addressed;
  Raw artifacts are never eligible for rollback.
- `INTEGRATE-001` invokes the compatibility importer and Derived persistence
  only after v0 completion files are durable. GUI/CLI use a separate platform
  root; platform failure is a warning and never erases the v0 result.
- `COMPARE-001` compares Run/Environment/Machine snapshots and AnalysisReports
  without opening Raw Storage. Definition differences, missing metrics, and
  missing snapshots remain explicit warnings and result fields.
- `VIZ-001` keeps visualization as a validated read-model boundary. It uses
  immutable Run manifests, canonical Samples, and AnalysisReports; preserves
  quality/stutter provenance; and rejects invalid or ambiguous data rather
  than guessing. It performs deterministic endpoint-preserving decimation.
- `VIZ-002` keeps the capture page quiet. The stop worker creates the bounded
  frame-time view after optional platform reanalysis, and Tkinter draws it only
  on the post-capture result page. v0 statistics and AI output remain usable
  if platform persistence or view construction fails.
- `VIZ-003` starts history from validated Run manifests. The UI shows metadata
  only, does not parse CSV, and closes the history window before a new capture.
- `VIZ-004` reanalyzes a selected historical Run in a daemon worker and accepts
  the result only when its Run ID and request token still match the selection.
  Tk remains the only thread that updates the history Canvas.
- `VIZ-005` reanalyzes two selected Raw-backed Runs in one daemon worker,
  creates `ComparisonInput` only from returned manifests/reports, and renders a
  validated `ComparisonView`. The older Run is Baseline, the newer is Target;
  ordered pair and token checks discard stale results.
- `VIZ-006` filters only `SessionBrowserItem` projections by case-insensitive
  application, exact state, and inclusive timezone-aware start-date bounds.
  Filter changes clear selections and invalidate all historical worker results;
  malformed dates clear the visible list rather than showing stale rows.
- `AUTO-001` adds named CapturePresets, safe Raw-free JSON export, and pure
  threshold evaluation. The GUI offers built-in Presets; CLI export protects
  the Platform root and threshold rules have no executable action fields.
- `AUTO-002` retains the completed platform `ReanalysisResult` in the additive
  `SessionResult` contract and lets the result page save a Raw-free summary
  through the shared exporter. Platform, session, and current-session roots
  are protected; a v0-only result cannot open the save dialog.
- `AUTO-003` exports only the validated history `ComparisonView`; it retains
  metric definitions, deltas, evidence IDs, and warnings with bounded output,
  and discards stale, closed, or failed comparison results.
- `AUTO-004` carries the immutable historical `ReanalysisResult` through the
  existing worker queue and enables a Raw-free Run export only after the
  current selection succeeds. Legacy three-item events remain display-only.
- `AUTO-005` carries the same immutable historical `ReanalysisResult` into an
  offline AI handoff. The payload is bounded, JSON-strict, Raw/path-free, and
  sanitizes persisted strings before embedding them in the Markdown JSON block.
  The GUI copies it only for the current successful selection; it never reads
  Raw Storage from the copy action.
- `AUTO-006` adds a matching history AI prompt file export. It uses the same
  retained result, UTF-8 text writer, atomic replacement, and Platform/Session
  root protection; it is disabled whenever the selection has no current
  successful reanalysis.
- `AUTO-007` adds the matching prompt file export to the current completed
  result page. It reads only the already durable session prompt, protects the
  current session directory, and disables both result-page exports when a new
  capture starts or analysis fails.
- `CATALOG-001` makes SQLite a disposable history metadata cache. The first
  history load rebuilds from filesystem manifests; later loads reconstruct
  the same metadata projections, and initialization/query/schema failures
  fall back to the filesystem source of truth.
- UI decoration is optional and non-character; the generated candidate is not
  loaded during capture and is not release-ready until compressed and rights-
  checked.
- `PERF-001` records CSV-path timings separately from synthetic generation and
  labels the combined `tracemalloc` peak as Python allocations, not RSS or
  native memory. Its Linux reference numbers are engineering baselines, not
  release guarantees.
- `PERF-002` measured the same 100k case without tracing at about 0.997 s for
  CSV read and 0.202 s for analysis. It limits the next optimization to
  internal row-processing mechanics and preserves public reader, quality,
  identity, unit, and model-validation behavior.

## Open evidence

- The 2026-10-02 WPR ETL analysis had no simultaneous PresentMon capture, so its
  431 full-trace intervals, 417 first/last-10-second-trimmed intervals, and
  412 candidates retained after restricting them to >=80%-coverage CPU
  bins with full ±250 ms CPU context are ETW candidates rather than confirmed
  frame hitches. The analysis scope is 10.000–128.220 s; the last candidate's
  correlation window ends at 128.210 s. Five unknown tail candidates fell
  outside CPU-bin coverage. Over 117.970 seconds of
  candidate-start exposure, the rate is 209.545/min. Fractional cause presence
  is 43.8% single-thread CPU, 10.1% storage (flush plus asset I/O), 2.0%
  paging, and 44.1% multi-core/DPC/unknown; unknown alone is 33.0%. Among severe
  candidates, single-thread CPU is 35.8%, storage 13.3%, paging 2.8%, and
  unknown 36.3%. The machine-wide bins have an extent of 0.005–128.225 s, with
  the last partial bin below the 80% threshold. Reproducible outputs are under
  ignored `artifacts/wpr_etl/trace_20261002_full-run/cpu_bins_10s/`. `SRC-002`
  remains the product-level ETW adapter task; the standalone extractor/report
  tooling is not wired into the PerfLens capture pipeline.
- Windows real-game CSV and installer smoke test are unavailable in this Linux
  workspace; see `ops/BLOCKED.md`.
- HWiNFO, ETW, hardware telemetry, Linux source formats, and server deployment
  are design targets, not implemented adapters.
- The independent Luna review of PLAT-001 found no critical issue; required
  string validation and nanosecond rounding were fixed before commit.
- The independent PLAT-002 review found and verified fixes for raw mutation
  detection and complete Run/artifact ID consistency.
- The independent PLAT-003 review found no major or medium risk after checking
  artifact/snapshot immutability, transactional rebuild, schema rejection, and
  raw-data separation.
- The independent ANALYSIS-002 review found and verified the fix for preserving
  normalized input Events without silently attributing them to metrics; no
  major or medium risk remains.
- The independent NORM-001 review found no major or medium risk; the only
  deferred improvement is per-row quality attribution beyond the current
  bounded aggregate Event.
- The independent REANALYZE-001 review found and verified fixes for foreign
  Artifact evidence, malformed reports, and duplicate provenance references.
- The independent IMPORT-001 review found and verified fixes for invalid PIDs,
  status/process mismatches, new-Run rollback, and partial existing-Run
  upgrades; no major or medium risk remains.
- The independent REPORT-001 review found and verified fixes for dataset schema
  retention, Run-scoped IDs, derived-only rollback, and manifest-write failure
  cleanup; no major or medium risk remains.
- The independent INTEGRATE-001 review found no major or medium risk across
  v0 compatibility, GUI/CLI initialization, Raw provenance, failure warnings,
  and worker-thread behavior.
- The independent COMPARE-001 review found and verified fixes for nested input
  types, snapshot attributes, missing/empty metrics, definition mismatch
  evidence retention, and protocol alignment; no major or medium risk remains.
- The independent VIZ-001 review found and verified fixes for duplicate raw
  provenance, duplicate Sample/Event/Metric identities, invalid manifest
  schemas, negative percentile values, and non-canonical stutter frame
  indices. The review noted that normalized input events intentionally retain
  their IDs when copied into the AnalysisReport; this is not a collision.
- The independent VIZ-002 review found no critical or major issue. It noted
  only optional future coverage for direct Tk rendering and view-construction
  failure; both the fallback test and no-Tk fake-canvas test are now present.
- The independent VIZ-003 review found no critical or major issue. It noted
  that manifest enumeration currently scans all manifest files before applying
  the display limit; this is retained for deterministic Run-ID ordering and is
  a future catalog/index optimization, not a Raw-data risk.
- The independent VIZ-004 review found and verified the fix for stale worker
  results after Run changes, refresh, close/reopen, and repeated requests. No
  critical, major, or minor issue remains.
- The independent VIZ-005 review found no critical issue. It identified missing
  comparison failure/order integration coverage and shallow view validation;
  these were addressed with deterministic pair helper tests, worker failure and
  stale-failure tests, and strict metric/warning/evidence validation before the
  implementation commit.
- The independent VIZ-006 review found no critical or medium issue. It noted
  only that invalid filter input should not leave a misleading old list; the
  UI now clears the rows and explains the required date format.
- The independent AUTO-001 review found no critical or medium issue. Export
  destinations under the Platform root, unbounded limitations, and missing
  preset labels were addressed before the implementation commit; the remaining
  low-level `protected_roots` caller contract is documented.
- The independent PERF-001 review found no critical, medium, or remaining light
  issue after adding the `--output` path non-disclosure regression test. The
  benchmark's large cases are intentionally manual and are not part of pytest.
- PERF-002 was a read-only profile/documentation task; its cProfile evidence
  and optimization boundary are recorded in `docs/PERFORMANCE_TARGETS.md` and
  ADR-036. No production behavior changed.

## Resume command

```bash
cd /home/parumezatizu/Desktop/codex/PerfLens
sed -n '1,220p' docs/VISION.md
sed -n '1,320p' docs/ARCHITECTURE.md
sed -n '1,320p' docs/DECISIONS.md
sed -n '1,240p' ops/STATE.md
sed -n '1,260p' ops/BACKLOG.md
```
