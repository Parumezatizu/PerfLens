# PerfLens Roadmap

The roadmap grows the existing Windows desktop workflow into the platform
pipeline without making the first release depend on a server or a specific
database. Each phase has a boundary and an exit condition; the next phase
starts only when its contract is testable.

## Phase 0 — current v0.2 foundation (implemented)

- Select a Windows process candidate and revalidate its identity.
- Capture with the bundled, version-pinned PresentMon CLI.
- Preserve raw CSV, status, logs, manifest, analysis, and AI handoff.
- Normalize legacy and v2-like PresentMon CSV forms with quality metadata.
- Produce deterministic frame statistics and conservative bottleneck evidence.
- Provide a simple Tkinter/CLI flow and Windows packaging definitions.

Known gates are Windows real-game capture, installer compilation, signature/DLL
verification, and a real PresentMon CSV acceptance run.

## Phase 1 — domain and ports (in progress)

Introduce small source-neutral models and ports while retaining the current
public APIs through compatibility facades:

- `Run`, `Environment`, `Machine`, `Artifact`, `Sample`, `Event`, and
  `DerivedMetric` models;
- `Collector`, `ArtifactStore`, `Normalizer`, `AnalysisEngine`, and
  `ComparisonEngine` protocols;
- a `PresentMonCollector` adapter around the current `CaptureBackend`;
- a `PresentMonNormalizer` adapter around the current `CsvReader`;
- explicit metric IDs, units, timebase, provenance, and schema versions.

The first additive slice is complete in `19dddd4`: the domain models, ports,
legacy frame/process/artifact mappings, validation, and contract tests exist
without changing the current capture or analysis path. The collector adapter
and an end-to-end Run service remain in this phase.

`NORM-001` adds the first PresentMon normalizer adapter. It reuses the existing
CSV reader through a stream boundary and emits canonical Samples, provenance,
and a bounded source-neutral quality Event without rewriting the Raw Artifact.

Exit condition: existing session/CSV tests pass unchanged, and one end-to-end
Run can be represented through the new contracts without changing the user's
workflow or the raw capture.

## Phase 2 — local Run and Artifact catalog (in progress)

- Make the filesystem artifact store the source of truth for raw files.
- Add a versioned Run manifest and artifact digest index.
- Add SQLite only as a rebuildable local catalog for Run/Artifact/Environment/
  Machine metadata and search.
- Add `analyze-run`/reanalysis from an existing raw artifact.
- Keep v0 session directories readable through a compatibility importer.

The first storage slice is complete in the current PLAT-002 change:
`FilesystemArtifactStore` writes a versioned manifest under a safe Run key,
stores streams without overwriting raw content, and rechecks digest/size on
read. PLAT-003 adds the disposable SQLite read model; incompatible catalog
schemas are rejected and rebuilt from manifests rather than treated as raw
data. `REANALYZE-001` adds the first in-process reanalysis service: an existing
Run manifest is read, its raw PresentMon Artifact is normalized, and the
versioned AnalysisReport is regenerated without changing raw bytes or the
manifest. `IMPORT-001` adds a read-only bridge from v0 SessionStore files to a
new Run/Artifact manifest; legacy files are never overwritten or deleted.
`REPORT-001` adds deterministic, versioned `normalized` and `analysis` JSON
Derived Artifacts with Run-scoped content IDs, provenance retention, and
failure rollback that never targets Raw Artifacts.
`INTEGRATE-001` connects the existing capture completion path to that importer
and persistence service. GUI/CLI use a separate platform root by default, and
platform persistence failures do not erase a valid v0 session result.
`CATALOG-001` connects the desktop history browser to the same SQLite catalog:
the first load rebuilds it from immutable Run manifests, subsequent loads read
metadata-only manifest projections, and catalog failures fall back to the
filesystem source of truth. A successful capture registers its new manifest
when the catalog is active.

Exit condition: deleting the derived catalog does not delete raw artifacts, and
analysis output can be regenerated from a raw Run with the same engine version
and persisted again without duplicate or conflicting Derived Artifacts.

## Phase 3 — multi-source normalization

- Add a normalizer registry keyed by collector and source schema.
- Complete PresentMon schema coverage and provenance.
- Add an import-only HWiNFO adapter after its export formats and redistribution
  constraints are understood.
- Use the existing Windows TraceProcessing extractor behind the post-capture
  ETW normalizer; preserve QPC clock bounds and empty-provider quality.
- Add a Linux collector/fixture path without coupling it to Windows process APIs.

`SRC-002` adds the first PresentMon/WPR diagnostic slice: live candidate events,
optional bounded WPR Light memory capture, Raw ETL provenance, verified
QPC/UTC synchronization, and post-stop ETW correlation. The self-contained
TraceProcessing binary is a local staged build artifact and is not part of a
release unless its Microsoft redistribution terms have been reviewed and the
explicit packaging opt-in is used. WPR Deep, HWiNFO, and Linux collectors
remain future work.

The live failure is now isolated at two distinct boundaries. First, direct
Debug instrumentation showed that a short run can reach PresentMon's first
`CompletePresent` synchronization with 314 target Presents pending; the
synchronization marks them with internal lost reason 8 before CSV output. Runs
that continue after the barrier write normal CSV rows. Second, a matched
instrumented v2.5.1 A/B changed only the real-time session mode. Standard
realtime mode accumulated 23,239 `EventsLost` and received zero target DXGI
event 42/43 callbacks even though the independent graphics ETL contained the
sequence. With `EVENT_TRACE_INDEPENDENT_SESSION_MODE`, PresentMon reported zero
loss and wrote 270 rows. Microsoft's ETW documentation says this flag
isolates a session from `EventWrite` failures in other sessions. This strongly
implicates cross-session interference in the observed environment, but the
specific peer logger/provider is still unknown and a reverse-order repeat is
pending. Existing DWM/RSX loggers, AMD PresentMon, and Intel service were left
unchanged.

An isolated PerfLens clone using the IndependentSession diagnostic build then
passed its end-to-end live path: 210 live CSV rows equaled 210 Raw rows, one
268.4621 ms candidate matched its Raw row, WPR saved and extracted an ETL, and
the candidate correlated with available CPU/disk observations. That WPR
profile does not capture DXGI/DxgKrnl, and normalization/correlation remained
partial. The original packaged PresentMon is unchanged, so the product's
default live route is not yet accepted. The manual UAC probe did not reproduce
Issue #441-style recovery; the before/after captures were separate processes.
The separate PowerShell 5.1 JSON aggregation bug is fixed with a tested
UTF-8 reader.

The broader architecture review found no need for a rewrite, but did reproduce
major correctness gaps in stop cleanup, circular ETL coverage/loss semantics,
QPC timestamp consistency across history reanalysis, persistence of capture
quality into historical views, and concurrent writes to one Run manifest. The
stop-cleanup gap is being fixed first; the rest remain follow-up work. See
`ops/investigations/WIN-001-2026-10-06.md` and `ops/STATE.md`.

Exit condition: at least two independent source families produce the same
canonical metric IDs and quality model, with source-specific fields retained
only in provenance/extensions.

## Phase 4 — deterministic analysis engine

- Turn current summary and bottleneck logic into versioned analysis modules.
- Add a metric registry and explicit definitions for frame pacing, low FPS,
  utilization evidence, waits, and confidence.
- Emit Derived Metrics and Events with evidence references.
- Add time-window selection and optional user-visible ranges; do not silently
  trim captures.
- (Future, separately approved) optional signed thermal helper for numeric CPU
  temperature; the first release uses driver-free throttle detection with
  ACPI where the firmware exposes it, and no third-party temperature tool.
- Add bounded, source-neutral analysis exports for AI interpretation.

`ANALYSIS-002` is the first additive slice: the source-neutral
`DeterministicAnalysisEngine` now publishes an immutable, versioned metric
registry plus `DerivedMetric` and stutter `Event` read models while reusing the
existing v0 calculations. Quality fields not yet present on `NormalizedDataset`
remain explicitly unavailable rather than inferred.

Exit condition: the same raw artifact, engine version, and config produce a
stable report across Windows and Linux test runs.

## Phase 5 — comparison and visualization (in progress)

- Add Run filtering by game, Environment, Machine, collector, and time.
- Add same-machine A/B and repeated-run comparisons with compatibility checks.
- Add session browser, frame-time distribution/timeline, telemetry overlays,
  stutter event markers, and comparison charts.
- Keep the UI dependent on read models, never on CSV parsing.

`COMPARE-001` adds the first pure comparison read model. It compares
Run/Environment/Machine snapshots and versioned AnalysisReport metrics without
opening Raw Artifacts, preserves evidence IDs, and returns explicit warnings
for missing or incompatible values.

`VIZ-001` adds source-neutral visualization read models. Session browser items
are built from immutable Run manifests, and frame-time points are built from
canonical Samples plus AnalysisReport metrics/events. The view builder keeps
quality flags and stutter markers, applies deterministic bounded decimation,
and rejects invalid provenance; it never opens a CSV or starts collection.

`VIZ-002` connects the frame-time view to the post-capture Tkinter result
page. The stop worker passes the already-produced reanalysis result through a
bounded view; the UI draws it only after capture has ended. Platform bridge or
view failures keep the v0 result usable and show a compact fallback message.
The capture page remains quiet and does not refresh a chart.

`VIZ-003` adds the first local history browser. `FilesystemArtifactStore`
enumerates validated Run manifests in a deterministic order, and the Tkinter
selection page shows only Run/Environment/Machine/Artifact metadata. The
browser does not read Raw bytes or CSV; opening a historical frame-time report
is a worker-backed read-model task in `VIZ-004`.

`VIZ-004` adds that historical open path. A selected Run is regenerated by
`ReanalysisService` on a worker, converted to the same bounded `FrameTimeView`
used by a new capture, and drawn on the history window. Request tokens prevent
stale results from another Run, an earlier refresh, or a closed/reopened window
from appearing in the UI. The UI still never parses CSV itself.

`VIZ-005` completes the first comparison workflow. The history browser selects
two Runs, orders the older one as Baseline and the newer one as Target, and
reanalyzes both in one worker before invoking the deterministic comparison
engine. The resulting `ComparisonView` renders values, deltas, relative deltas,
definition versions, and blocking/non-blocking warnings in a separate window.
Run/Environment/Machine snapshots and evidence remain owned by the comparison
read model; the UI does not reconstruct them from display strings or open Raw
Storage itself. Stale pair/token results are discarded, and comparison errors
remain visible without changing the source Runs.

The next executable slice is `VIZ-006`: filter the manifest-backed history by
application, state, and time without reading Raw artifacts. This keeps the
history catalog useful before telemetry overlays are introduced.

`VIZ-006` adds that manifest-only projection filter. Application matching is
case-insensitive, state matching is exact, and start-date bounds are inclusive
and timezone-aware. Applying, clearing, or refreshing filters resets selection
and invalidates historical reanalysis/comparison results through the existing
request-token boundary.

Exit condition: a user can compare two completed Runs and trace every displayed
metric back to its definition and source artifact. This condition is met for
the first local desktop comparison path; repeat-run aggregation and richer
charts remain later work.

## Phase 6 — automation and packaging

- Add repeatable capture presets and safe batch/export commands.
- Add threshold-based local notifications and report generation.
- Finalize installer, upgrade path, crash/collector cleanup, and signed release
  verification.
- Add performance budgets for large imports and bounded UI work.

Exit condition: a non-developer can install, capture, re-open, compare, and
export results without command-line setup.

`AUTO-001` adds named standard/compatibility CapturePresets to the GUI and CLI,
Raw-free bounded JSON export, and deterministic threshold rules. Export is
atomic, rejects symlink/Platform-root destinations, and treats missing metrics
as unavailable. Threshold evaluation never runs an external action.
`AUTO-002` exposes the same safe summary export from the completed-result GUI
in commit `1950946`. The GUI reuses the retained platform reanalysis and does
not reopen Raw Storage; Platform/session roots are protected and the action is
disabled when that optional bridge failed. The next desktop automation slice
is `AUTO-003`: add a bounded comparison-summary export for the history browser.
`AUTO-003` is implemented in commit `49fb5ad`. It exports the validated
ComparisonView read model with bounded metrics, evidence IDs, and warnings;
stale or failed comparison results cannot be saved. The next desktop
automation slice is `AUTO-004`: expose Raw-free export for a historical
single-Run reanalysis. `AUTO-004` is implemented in commit `e208324`: the
history worker carries its already-produced ReanalysisResult to the UI, and
the single-Run export is enabled only for the current, successful selection.
The next desktop automation slice is `AUTO-005`: expose a bounded AI handoff
for a historical Run without reopening Raw in the UI. `AUTO-005` is
implemented in commit `cffbca8`: the history browser copies a deterministic,
Raw-free prompt from the worker's retained ReanalysisResult, with path and
Markdown-fence sanitization. The next desktop automation slice is `AUTO-006`:
save that same historical AI prompt to a user-selected text file. `AUTO-006`
is implemented in commit `6ba6ddf`: the history browser saves the prompt as
bounded UTF-8 Markdown/text using atomic replacement and managed-root
protection. The next desktop automation slice is `AUTO-007`: add the same
user-selected AI prompt save action to the current completed-result page.
`AUTO-007` is implemented in commit `d0f982e`: the completed-result page
offers the same protected UTF-8 prompt file export while retaining the v0
session fallback. `PERF-001` is implemented in commit `acef3e7`: a
deterministic PresentMon-compatible CSV benchmark reports synthetic-write,
CSV-read, and analysis timings, bounded strict JSON, and an explicitly scoped
Python allocation peak. `PERF-002` is complete as a profile and boundary
decision: the next work requiring acceptance evidence is the blocked Windows
real-capture and installer verification.

## Phase 7 — optional distributed platform

- Split the Windows Collector Agent from the Linux Analysis/Storage service.
- Use versioned HTTPS JSON metadata operations and resumable artifact upload.
- Add authentication, explicit opt-in remote storage, retention controls, and
  server-side Run/Artifact cataloging.
- Add a web UI over comparison and visualization read APIs.
- Keep the local-only workflow fully functional without the server.

Exit condition: a collector can finish offline and upload later, while the
server can reproduce analysis from the uploaded raw artifacts and versions.

## Priorities and non-goals

The next acceptance work is an active game workload with representative
PresentMon frames and real stutter events, then clean-machine installer and
TraceProcessing redistribution review. Do not start a Python-to-Rust rewrite,
a GUI rewrite, a mandatory database, or a network service before the
domain contracts and raw-artifact invariants are tested. Live cause diagnosis,
automatic tuning, cloud accounts, and anti-cheat bypass remain outside the
initial product boundary.
