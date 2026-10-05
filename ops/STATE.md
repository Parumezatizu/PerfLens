# PerfLens State

Updated: 2026-10-06

## Current objective

Add optional PresentMon live stutter-candidate detection and bounded WPR Light
collection with post-stop, clock-verified ETW correlation, while retaining
PresentMon-only compatibility and immutable Raw artifacts.

## Current phase

The source-neutral domain, immutable Raw storage, compatibility importer,
reanalysis, comparison, visualization, automation, and catalog slices remain
complete. `SRC-002` adds one-process PresentMon live candidate detection,
optional WPR Memory-mode Light capture, ETL Raw provenance, QPC/UTC validation,
and post-stop TraceProcessing normalization/correlation. A short real Windows
desktop workload verified the integrated ETL/extractor path and zero lost
events/buffers; active-game hitch capture and a release package carrying the
extractor remain unverified. The extractor is staged locally and opt-in for
packaging pending review of Microsoft's redistribution conditions.

## Baseline

- PresentMon/WPR integration commit: `780f53f`.
- Previous platform commit: `acef3e7`.
- Earlier platform commit: `0195673`.
- Existing v0.2 workflow: Windows process selection, bundled PresentMon,
  optional live stutter candidates/WPR Light, post-capture CSV and ETW
  normalization, deterministic analysis, session files, GUI/CLI, and manual AI.
- Existing runtime: Python 3.12+, standard-library production dependencies,
  pytest development dependency, Tkinter desktop UI.
- Existing raw source of truth: per-session `capture.csv` plus manifest/status.
- Prior verification baseline: `355 passed, 1 skipped`; see this task's final
  gate results and work log for current verification.
- The canonical `docs/` and `ops/` structure, autonomous work order, and
  escalation rules are committed. Local CSV performance results remain
  engineering baselines, not release guarantees.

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
- `SRC-002` keeps one PresentMon producer for Raw stdout tee and the bounded
  25 ms/1.8× rolling-median detector; optional WPR Light owns a unique
  32 MiB circular buffer. Cause analysis stays post-stop and refuses
  cross-source joins without a validated QPC/UTC fit and WPR capture bounds.
  ETW empty categories are unavailable evidence, not proven zero activity.
  TraceProcessing packaging is self-contained but opt-in pending redistribution
  terms review; `StutterDeep` is not implemented.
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
  was a separate ETW-only dataset and still cannot confirm PresentMon frame
  hitch causes.
- A prior short Windows capture produced 61 real DWM PresentMon rows with
  `FrameTime`/`CPUStartQPC`, but it predates the current live detector and did
  not prove candidate generation. Current GDI, WPF, and DWM retests produced
  no stdout header/rows, so current detector execution against live Windows
  frames remains unconfirmed. PresentMon stderr reported 45,924, 49,655, and
  98,589 lost ETW events on those no-row retries; WPR independently reported
  0 lost events/buffers. The current collector now decodes its UTF-16LE Windows
  diagnostic output and records PresentMon's reported loss count.
- The latest 8.7-second Windows WPR Light run verified TraceProcessing
  extraction/normalization of 61,114 records across CPU sample, DPC/ISR, and
  hard-fault categories, valid QPC/UTC mapping with 24,646 ns maximum fit
  residual, 32 MiB measured live WPR logger buffers, a 16 MiB ETL, 109 ms
  start, 812 ms stop, and zero WPR lost events/buffers. A synthetic candidate
  correlated against that real ETW trace with low confidence: 59.76 ms of
  DPC/ISR overlap, 45 CPU samples, no hard-fault observation, and unavailable
  disk/memory categories. This is not a real PresentMon-to-candidate join or
  proof of cause.
- A paired idle desktop measurement compared 8.00 s without WPR against 8.00 s
  with WPR Light. The Python collector reported 0 ms CPU at this sample
  resolution in both windows; working-set deltas were -1,007,616 and
  -1,716,224 bytes, with matching private-byte decreases. Approximate whole-
  system busy time was 8.56% vs. 8.89% (+0.33 percentage points), too noisy to
  attribute to WPR. The WPR-on trace lasted 8.46 s, produced a 19,922,944-byte
  ETL, measured 33,554,432 bytes of live logger buffers, and reported zero
  lost events/buffers; start/stop took 94/766 ms. Earlier idle-DWM testing
  measured PresentMon at 15.625 ms CPU over 8 s (0.1953% of one core) and
  6.9–7.2 MiB RSS. These idle checks found no clear application memory/CPU
  growth, but do not quantify loaded-game or WPR's isolated system CPU cost.
- Normal session stop and interpreter shutdown attempt exact-instance WPR
  cleanup. Forced process termination or OS failure can bypass `atexit` and
  leave an owned WPR instance recording; no separate watchdog/recovery exists.
  See `ops/BLOCKED.md`.
- The extractor staging/build path is wired, but redistributing the Microsoft
  TraceProcessing package remains blocked on its license terms and distribution
  conditions. Windows installer, active game, and real hitch acceptance remain
  open; see `ops/BLOCKED.md`.
- HWiNFO, StutterDeep, hardware telemetry, Linux source formats, and server
  deployment remain future adapters.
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
