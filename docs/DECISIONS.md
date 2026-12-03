# PerfLens Architecture Decisions

These records distinguish decisions already in force from proposed baselines.
Proposed decisions guide incremental work and must be revisited if new
evidence changes the tradeoff. The current product remains compatible with
earlier session, CSV, and JSON contracts.

## ADR-001: post-capture cause analysis

PerfLens may inspect the minimum PresentMon frame timing and QPC columns during
capture to emit low-cost stutter candidates. It does not run real-time cause
classification, ETW aggregation, correlation, or graph updates. The raw stream
is preserved byte-for-byte. All cause analysis runs after the user stops so
collection overhead stays bounded and the evidence remains reproducible.

## ADR-002: bundled PresentMon standalone CLI first

The shipped PerfLens package will contain a verified PresentMon standalone CLI;
users will not install PresentMon separately. The CLI is selected before the
Service/SDK because it maps directly to the existing CSV reader and avoids
service registration, IPC, and API-DLL compatibility work.

The current development component is the PresentMon v2.5.1 x64 CLI. It is not
selected by an unverified `latest` lookup. The checked-in manifest records its
upstream tag, commit, architecture, URL, and SHA-256; release work must also
record the SBOM and Windows verification results.

## ADR-003: explainable game candidates

Windows process metadata cannot prove that a process is a game. PerfLens ranks
visible, foreground, user-application candidates and shows the reasons. A
low-confidence/all-process fallback remains available so a legitimate game is
not silently hidden.

## ADR-004: raw CSV remains authoritative

The capture CSV is retained even when analysis fails. Derived JSON can be
regenerated as analysis rules improve, without measuring the game again.

## ADR-005: no guessed hardware facts

When telemetry is missing or only supports a weaker frame-pipeline inference,
the report says so and lowers confidence. It does not invent total CPU/GPU
utilization, temperature, power, or a hardware-part diagnosis.

## ADR-006: manual AI handoff for detailed interpretation

PerfLens performs a small deterministic diagnosis locally so a user can see a
minimum useful result without an external service. Detailed interpretation is
exported as `ai_analysis_prompt.md` for the user's preferred AI. The prompt
contains a fixed response format, measured facts, bounded statistical detail,
data-quality limitations, and instructions to separate observations from
hypotheses. PerfLens does not upload captures or require an AI API key.

## ADR-007: source-neutral platform pipeline

**Status: accepted direction; implementation deferred.**

PerfLens will evolve around `Collection -> Raw Storage -> Normalization ->
Analysis -> Comparison -> Visualization -> Automation`. Collector-specific
headers and formats stop at the Normalization adapter. Analysis consumes
canonical metrics, units, timestamps, provenance, and quality flags. This
allows PresentMon, HWiNFO, ETW, hardware telemetry, and Linux sources to share
the analysis boundary without pretending their raw measurements are identical.

The current `CaptureBackend`, `CsvReader`, and `AnalysisPipeline` remain
compatibility facades while the new ports are introduced. A large rewrite now
would increase regression risk without adding a second source.

## ADR-008: Run-centered domain model

**Status: accepted direction; implementation deferred.**

The aggregate root is `Run`, a user-controlled measurement with lifecycle,
configuration, Machine and Environment snapshots, and Artifact references.
`Sample` is a timestamped canonical observation, `Event` is a point or interval
occurrence, `DerivedMetric` is a deterministic versioned result, and `Artifact`
is an immutable source or derived file. These concepts are separated from the
legacy `SessionResult` and `FrameSample` names through adapters.

Machine and Environment are snapshots associated with a Run. Hardware serials,
usernames, and full paths are not required for identity and are omitted from
exports by default.

## ADR-009: filesystem raw artifacts with a rebuildable local catalog

**Status: filesystem baseline and local SQLite read model accepted; server DB remains proposed.**

Raw files remain on the filesystem, immutable and content-addressed by metadata
including SHA-256. JSON manifests and derived reports sit beside the raw data.
`FilesystemArtifactStore` is the initial local implementation: it writes a
versioned Run manifest, refuses unsafe references, and rechecks artifact size
and SHA-256 when opening raw data. The existing v0 session directory remains a
compatibility format and is not rewritten by this store.
When Run search and comparison need an index, SQLite will store rebuildable
metadata and references; it will not become the only copy of raw samples.
The catalog schema is disposable: an incompatible old schema is rejected
instead of being silently reused, and the application can create a new DB and
rebuild it from the versioned raw Run manifests.

The initial `SQLiteCatalog` stores Run/Artifact/Environment/Machine metadata and
search references only. It rejects cross-Run Artifact ID reuse and conflicting
historical Environment/Machine snapshots so catalog rows cannot silently
rewrite provenance.

SQLite is chosen for local metadata because it is embedded, transactional, and
available without a service. PostgreSQL is reserved for a server adapter.
DuckDB/Parquet is a later candidate for large normalized sample scans, after
real volume benchmarks; it is not a Phase 1 dependency.

## ADR-010: Python core with replaceable adapters

**Status: accepted for the current product line.**

The core remains Python 3.12+ because the current collector/session/analysis
implementation and tests already run on Windows and Linux with a small runtime
surface. Source collectors, storage, UIs, and future hot paths stay behind
ports. Rust, C++, or optional analytical libraries may be introduced for a
measured bottleneck without changing the domain contracts.

Tkinter remains the v0.x desktop shell. A web UI is a later client of stable
read models, rather than a reason to introduce a server now.

## ADR-011: canonical time and provenance

**Status: accepted direction; implementation deferred.**

Canonical Samples use an integer nanosecond offset from a Run monotonic origin,
with an explicit source clock/timebase descriptor. Source wall-clock, QPC, and
collector timestamps are retained as provenance. Metric values always carry a
canonical unit and source reference. Analysis must never infer a unit from a
value's magnitude.

This is needed to align PresentMon frame data with HWiNFO telemetry and ETW
events. The current float-second `FrameSample` remains a compatibility view
until the Phase 1 model is available.

## ADR-012: local protocols first, HTTPS later

**Status: proposed baseline for Phase 7.**

Within the desktop product, components use in-process Python protocols and
versioned artifacts. If a Windows Collector Agent is separated from a Linux
server, the first network boundary should be versioned HTTPS JSON metadata
operations plus resumable artifact upload. This fits browser clients and
multi-language agents and keeps raw files out of ad-hoc database calls.

gRPC remains an option if sustained streaming or service-to-service latency
requires it. It is not selected before the collector/server contract is
validated locally.

## ADR-013: deterministic analysis precedes AI interpretation

**Status: accepted.**

Analysis Engine output is the product's source of truth for measured facts,
derived metrics, evidence, confidence, and limitations. AI receives a bounded
report to explain and prioritize findings. AI output cannot modify raw data or
silently replace a deterministic metric, and no external AI endpoint is
required for the local workflow.

## ADR-014: measurement UI stays visually quiet

**Status: accepted for the capture flow; detailed UI implementation deferred.**

The capture page prioritizes game focus and measurement stability. It does not
run live analysis, refresh charts, animate, decode images, or frequently
re-layout controls while a capture is active. Optional decorative assets are
limited to abstract, non-character backgrounds for launch/result surfaces;
they are disabled during capture and must not be required for the UI to be
understandable. The design and asset ledger live in `docs/UI_DESIGN.md` and
`docs/UI_ASSETS.md`.

## ADR-015: versioned deterministic analysis read models

**Status: accepted for the first source-neutral analysis slice.**

`DeterministicAnalysisEngine` accepts `Run`, `NormalizedDataset`, and
`Environment`, not CSV paths or PresentMon column names. It reuses the existing
deterministic calculation through an internal compatibility mapping, then
publishes `AnalysisReport` values as versioned `DerivedMetric`s and stutter
candidate `Event`s. `MetricDefinition` is immutable and the public registry is
read-only so a report's key, unit, scope, and meaning cannot be changed by a
caller at runtime.

Raw artifact IDs are carried as metric evidence. Derived event IDs are linked
only where they support an event-related result; missing normalized quality
facts such as source-parser skipped-row counts remain `None` in the current
structured metric surface (the normalizer still retains them in its quality
Event) and are called out as limitations. This keeps the report honest until
the normalized quality contract is extended. Normalized input events are
retained in the report, with duplicate or derived-ID collisions rejected; they
are not automatically
attached to metrics without a metric-specific provenance rule. This preserves
the legacy `AnalysisPipeline`/summary API for v0 clients.

## ADR-016: PresentMon normalization reuses the CSV compatibility reader

**Status: accepted for the first normalizer adapter.**

`PresentMonNormalizer` reads a single `raw_capture` Artifact through the
`ArtifactStore` and uses `CsvReader`'s stream path for alias detection, unit
conversion, row rejection, and bounded quality collection. It emits
source-neutral `Sample`s with canonical units, nanosecond timestamps, the raw
Artifact reference, and grouped missing-telemetry flags. Aggregate parser
facts are retained in a bounded `normalization_quality` Event rather than
exposing `CaptureQuality` to the Analysis Engine.

The current `CsvReader.read_stream()` consumes and closes its input binary
stream; this ownership is explicit and is suitable for the internal
`ArtifactStore` boundary. A future public streaming API may change ownership,
but must preserve the existing path/stream parsing equivalence tests.

## ADR-017: reanalysis is a read-only application service

**Status: accepted for the first local reanalysis path.**

`ReanalysisService` loads a Run manifest through a narrow read-only boundary,
selects the manifest's Environment snapshot, and connects storage, a
Normalizer, and an Analysis Engine. It does not call `put`, rewrite manifests,
or mutate raw files. A caller may supply an Environment only when it matches
the stored snapshot exactly; otherwise historical analysis conditions could be
silently changed. Dataset and report evidence references must remain inside the
Run's Manifest artifacts. The result is returned in memory until derived-report
artifact persistence is implemented.

## ADR-018: legacy session import is additive and source-read-only

**Status: accepted for the v0 compatibility path.**

`LegacySessionImporter` treats a v0 SessionStore directory as an external
read-only source. It validates the legacy manifest and known files, maps the
capture to the stable `presentmon` source boundary, copies bytes into a
separate `FilesystemArtifactStore`, and preserves the legacy files unchanged.
Source/target overlap is rejected. Optional status, analysis, and AI prompt
files are retained as artifacts when present; the new Run manifest is the
authoritative metadata for subsequent reanalysis.

## ADR-019: deterministic Derived Artifacts are separate from Raw Storage

**Status: accepted for the first persistence path.**

`DerivedArtifactService` serializes the `NormalizedDataset` and
`AnalysisReport` returned by `ReanalysisService` into two UTF-8 JSON Artifacts
with explicit format/schema fields, complete sample/event/metric provenance,
and stable Run-scoped content IDs. The original Raw Artifact remains the
authoritative input and is never replaced or deleted. Repeating the same
reanalysis reuses the immutable Artifact IDs; changing the content or version
creates a new Derived Artifact instead of overwriting history.

The local filesystem adapter rolls back only Derived Artifacts created by the
current two-stage persistence attempt. Raw roles cannot be passed to the
rollback operation. A future transactional remote store may provide a stronger
batch primitive, but the local path must already leave the raw Run valid after
normal write failures.

## ADR-020: capture integration is additive and failure-tolerant

**Status: accepted for the first end-to-end platform bridge.**

The existing `SessionOrchestrator` remains responsible for the v0 session
directory and completes its manifest, status, CSV, analysis JSON, and AI prompt
before invoking the platform bridge. When a `FilesystemArtifactStore` is
injected, it calls `LegacySessionImporter` and `DerivedArtifactService` using a
separate platform root. GUI and CLI enable this path by default; a caller can
still omit the store for compatibility tests or legacy-only operation.

Failure in the optional platform store is reported in `SessionResult.warnings`
and does not rewrite a completed v0 session as failed. This preserves the
user-visible local result while making platform persistence retryable from the
unchanged session directory. The bridge runs in the existing stop worker path,
not in the Tk event loop.

## ADR-021: comparison is a Raw-independent read model

**Status: accepted for the first A/B comparison path.**

`DeterministicComparisonEngine` receives `ComparisonInput` objects containing
Run identity, Environment/Machine snapshots, and an `AnalysisReport`. It never
parses CSV or opens Raw Storage. A comparison is blocking-incompatible when
machine identity/snapshot, comparable environment values, metric definition,
unit, scope, or required values do not match. Missing metric keys are retained
in the result with unknown metadata and explicit warnings instead of being
dropped. Environment IDs are snapshot identifiers and may differ when their
comparable values match; such differences are informational and preserved.

## ADR-022: visualization is a validated read-model boundary

**Status: accepted for the first visualization slice.**

Visualization code consumes `RunManifest`, `NormalizedDataset`, and
`AnalysisReport` only. It does not parse CSV, open an ArtifactStore, invoke a
collector, or depend on Tkinter. A session-browser item is a deterministic
projection of Run metadata and immutable artifact roles. A frame-time view
retains canonical millisecond values, Sample quality flags, and stutter Event
markers, while percentile values come only from the versioned report rather
than being silently recomputed in the presentation layer.

The view boundary validates Run/artifact/snapshot consistency, provenance,
metric definitions, finite values, and bounded sample selection. When a view
exceeds its point budget, it uses deterministic endpoint-preserving decimation;
it does not claim that omitted points were absent. Invalid or ambiguous input
is rejected rather than guessed. Rendering and session discovery are separate
follow-up adapters so the same read models can serve Tkinter, CLI, or a future
web UI.

## ADR-023: post-capture Tkinter rendering only

**Status: accepted for the first desktop visualization.**

The stop worker creates the bounded `FrameTimeView` after the optional platform
reanalysis has completed. The Tkinter main thread receives that immutable view
through the existing worker-event queue and draws the chart only on the result
page. No Canvas update, CSV read, or analysis call is added to the collecting
state; a platform/view failure leaves the existing v0 statistics and AI export
available and presents a compact fallback message. This keeps focus and
frame-rate impact out of the measurement interval while allowing the same view
contract to serve other clients later.

## ADR-024: session history starts from manifests

**Status: accepted for the first local history browser.**

The first history view enumerates validated `RunManifest` files from the local
FilesystemArtifactStore. It displays only immutable Run, Environment, Machine,
and Artifact metadata through `SessionBrowserItem`; it does not open Raw
Artifact bytes, parse CSV, or silently re-run analysis. The browser is a
separate Tkinter window and is closed before a new capture starts, so history
inspection cannot remain over the game during measurement.

The initial enumeration scans manifest files to preserve deterministic Run-ID
ordering and reject corrupt/symlinked entries. The desktop history browser now
rebuilds a SQLite metadata read cache from those manifests on first use and
uses it for later listings; an unavailable or incomplete cache falls back to
the filesystem scan. The catalog remains rebuildable and must not become the
Raw source of truth.

## ADR-025: historical Runs reanalyze off the Tk thread

**Status: accepted for the first historical-open workflow.**

Selecting a history row does not make the UI parse CSV or open Raw bytes. An
explicit reanalyze action starts a daemon worker that invokes
`ReanalysisService`, builds the validated `FrameTimeView`, and sends only an
immutable result through the existing UI queue. The Tk main thread alone
updates the history Canvas. Each request carries a monotonically increasing
token and selected Run ID; completion is accepted only when both still match,
so a previous Run, refresh, close/reopen, or repeated request cannot overwrite
the current selection.

## ADR-026: two-Run comparison is one worker request

**Status: accepted for the first desktop comparison workflow.**

The history browser selects exactly two Raw-backed Runs and starts one worker
request. The worker reanalyzes both Runs through `ReanalysisService`, creates
`ComparisonInput` only from each returned manifest snapshot and report, invokes
`DeterministicComparisonEngine`, and converts the result to a validated
`ComparisonView` before sending one immutable event to the Tk thread. This
prevents a half-complete comparison from being displayed and keeps Raw access
out of the UI and comparison engine.

Baseline/Target ordering is deterministic: the older `started_at` is
Baseline, the newer is Target, with Run ID as the tie-breaker. The request
token and ordered pair must still match the current history selection when the
event arrives. Closing the comparison window, refreshing history, starting a
new capture, or selecting another pair invalidates the result. The first UI
does not offer role swapping; that is a later usability enhancement.

## ADR-027: history filters operate on manifest projections

**Status: accepted for the first local history filter.**

History filtering consumes only `SessionBrowserItem` values already produced
from validated Run manifests. It supports a case-insensitive application name
query, exact Run state, and inclusive timezone-aware `started_at` bounds.
Unknown start times are excluded when a time bound is active; they remain
visible when no time filter is selected. Results retain deterministic
newest-first ordering with Run ID as the tie-breaker.

Applying, clearing, or refreshing a filter clears selection and increments the
same request generation used by historical reanalysis and comparison. A
malformed date clears the visible list and explains the required format rather
than presenting a list that does not match the entered condition. The filter
does not open Raw artifacts or parse CSV. It may consume the optional SQLite
metadata read cache, but that cache is rebuilt from manifests and is never a
mandatory Raw source.

## ADR-028: initial automation is read-only and local

**Status: accepted for the first automation slice.**

PerfLens automation begins with three bounded capabilities: named capture
presets, Raw-free JSON summaries, and deterministic threshold evaluation.
Capture presets only select PresentMon flags and are recorded in the legacy
session manifest. Export contains Run snapshots, normalized counts, derived
metrics/events, and rule outcomes; it never embeds Raw bytes or collector paths.
The CLI protects the Platform root from export destinations and the writer can
receive additional protected roots for callers that know other managed stores.

Threshold rules have no action field and therefore cannot execute a shell,
modify graphics settings, or upload data. A missing or null metric is reported
as `unavailable`, not converted into a guessed value. Notifications, batch
orchestration, and user-configurable actions require a separate security and
UX decision.

## ADR-029: completed-result GUI export reuses retained reanalysis

**Status: accepted for the first desktop summary-export action.**

The completed-result page exports through the shared bounded automation
functions, but it does not reread `capture.csv`, open Raw Artifacts, or invoke
the reanalysis service from the Tk thread. `SessionOrchestrator` adds the
already-produced `ReanalysisResult` as a trailing optional field on
`SessionResult`; this preserves existing positional construction while giving
the UI a source-neutral export input. If the optional platform bridge fails,
the export action is disabled and the existing v0 result remains usable.

The save dialog and final widget updates stay on Tk's main thread. The export
writer performs an atomic replace and receives the Platform root, session root,
and current session directory as protected destinations, so an accidental
choice cannot overwrite Raw or managed Platform data. The first implementation
keeps the bounded write synchronous; a future large-export requirement may move
only payload construction and writing to a worker with a main-thread completion
event.

## ADR-030: comparison export consumes the validated read model

**Status: accepted for the first history comparison export.**

The history comparison window exports the validated `ComparisonView` produced
by the existing worker path. The export contains only Baseline/Target Run IDs,
metric values and definitions, deltas, bounded evidence IDs, and bounded
warnings. It explicitly marks Raw bytes and paths as absent. The UI therefore
does not reread either Run's Raw Artifact or invoke a second analysis pass.

The comparison view is retained only while the matching comparison window and
request generation are current. Closing the window, selecting another pair,
refreshing history, or receiving a stale/failed worker result clears the view
or ignores the result, so a previous comparison cannot be exported as the
current one. Destination protection and atomic writing reuse the common local
automation writer.

## ADR-031: historical single-Run export reuses the worker result

**Status: accepted for the first history Run export.**

The history browser's single-Run worker already performs the authoritative
read-only `ReanalysisService` call and builds the frame-time view. Its queue
completion carries both the view and the same immutable `ReanalysisResult` to
the Tk thread. The Run JSON button passes that result to `build_run_export()`;
it does not reopen Raw Storage, parse CSV, or run a second analysis.

The current selection, Run ID, and request token must still match before the
result is retained. Selection changes, refresh/filter operations, close,
worker failure, and stale completions clear or ignore it. The new four-item
queue payload remains compatible with the old three-item payload, but an old
payload cannot enable export because it has no reanalysis result. Destination
protection and atomic writing use the same local automation writer as the
completed-result and comparison exports.

## ADR-032: historical AI handoff consumes deterministic reanalysis output

**Status: accepted for the first historical AI handoff.**

The history browser's AI action consumes only the immutable
`ReanalysisResult` retained from the current successful worker request. It
does not reopen Raw Storage, reread CSV, run a second analysis, or contact an
external AI service. `build_reanalysis_ai_payload()` reuses the bounded
Run-summary boundary and includes only Run/Environment/Machine snapshots,
normalization counts, the deterministic AnalysisReport, and threshold-rule
outcomes.

Because persisted metadata is untrusted input, the AI-specific handoff
sanitizes all string keys and values for absolute paths and Markdown fence
characters, applies depth/item/text limits, and validates strict JSON. The
fixed Markdown prompt instructs the external AI to treat the JSON as data,
separate observation from hypothesis, and preserve missing-value limitations.
The first GUI action copies the prompt to the clipboard; saving it as a file
is available through the same bounded text writer so users can choose a
preferred AI workflow without exposing Raw Storage.

## ADR-033: AI prompt files use the local protected text writer

**Status: accepted for the first historical prompt file export.**

The historical AI prompt can be saved as UTF-8 Markdown or text, in addition
to clipboard copying. The writer enforces a one-megacharacter limit, rejects
symlink and directory destinations, protects the Platform and Session roots,
flushes and `fsync`s a temporary file, and replaces the destination
atomically. It never invokes a shell or changes Raw artifacts. The action
still accepts only the current worker-produced `ReanalysisResult`; selection
changes, refresh, failure, and window close clear the source and disable both
AI actions.

## ADR-034: the desktop history browser uses a rebuildable catalog cache

**Status: accepted for the first catalog-backed history browser.**

`SQLiteCatalog` is a disposable metadata read model, not a second Raw store.
When the history browser first opens, it rebuilds the catalog from validated
filesystem Run manifests. Later history refreshes reconstruct the same
`RunManifest` projections from SQLite, retaining artifact order and
Environment/Machine snapshots without reading Raw bytes or CSV. A catalog
initialization, schema, metadata, or query failure falls back to the
filesystem store and can trigger a rebuild. Successful captures register their
new immutable platform manifest when the catalog is active; the GUI closes the
connection on exit. Server-side catalogs remain a later deployment boundary.

## ADR-035: large-capture benchmarks separate measurement scope from guarantees

**Status: accepted for the first CSV-path performance baseline.**

The developer benchmark generates deterministic PresentMon-compatible CSV data
and reports synthetic generation, `CsvReader.read` including file I/O, and
`AnalysisPipeline.run` as separate stages. The benchmark retains the current
in-memory normalization/analysis behavior; it does not silently replace the
production reader with a special benchmark path. The JSON is strict, bounded
by an explicit row limit, and omits source paths so results can be shared.

The memory field is the combined Python allocation peak observed by
`tracemalloc` across CSV read and analysis. It is not RSS, native allocation,
or a release support guarantee. Reference values are recorded with Python,
platform, CPU count, row count, and measurement scope; a future optimization
must preserve the public `CsvReader` contract, Raw retention, normalization
provenance, quality semantics, and deterministic analysis before it can replace
the current path.

## ADR-036: CSV performance work starts inside the normalization boundary

**Status: accepted for the first performance investigation.**

The PERF-002 profile identifies per-row dictionary access, metric validation,
model validation, and CSV iteration as the current hot path. The first
optimization may change only the internal row representation or equivalent
lookup mechanics while preserving `CsvReader.read` and `read_stream`, legacy
and v2 aliases, quality counts/issues, identity checks, unit/timebase
detection, and deterministic `FrameSample` values. Raw artifacts remain
unchanged and collector-specific fields still end at normalization.

The benchmark's `tracemalloc` timings and peak are instrumentation-aware
measurements, not release throughput or RSS guarantees. A future optimization
must be measured both with and without instrumentation and validated against
representative old-format, missing-value, abnormal-value, and real Windows
captures. Changes to lazy/columnar ownership, validation semantics, or public
compatibility require a new decision rather than being smuggled into this
internal optimization.

## ADR-037: live stutter detection only emits bounded candidates

**Status: accepted for the first live PresentMon integration.**

PerfLens uses one PresentMon process for both byte-for-byte Raw CSV storage and
live timing observation. The detector retains at most 512 valid frames from a
2 second rolling window and warms up after 30 samples. A candidate requires a
frame time of at least 25 ms and at least 1.8× the rolling median. This rule is
a hitch trigger, not a diagnosis; candidate events retain frame index, QPC,
baseline, thresholds, and ratio so post-capture work can group isolated and
clustered events. No cause logic, CSV rescan, graph update, ETW parse, or heavy
aggregation runs in the capture hot path.

## ADR-038: WPR Light is optional, owned, circular, and post-processed

**Status: accepted for the first Windows diagnostics profile.**

`stutter_light` starts one PerfLens-named WPR Memory-mode session with a
bounded 256 KiB × 128 System Collector buffer. It records Process/Thread,
sampled CPU, Disk I/O, Hard Fault, DPC, Interrupt, CSwitch, and ReadyThread
evidence without stacks or detailed File I/O (CSwitch/ReadyThread were added
after this ADR was first written: without them the extractor observes zero
context switches). The adapter stops only its unique
instance, after validating a durable Run/session ownership record and the exact
WPR/xperf logger state. Startup recovery requires a stale owner PID plus
creation FILETIME, matching machine/user/profile identity, and an exclusive
recovery claim. `starting` and `start_indeterminate` records do not authorize a
stop. A narrow crash after WPR accepts `-start` but before the successful state
is durably written remains fail-closed and may leave a session for manual
inspection. WPR failure degrades to PresentMon-only capture. The ETL is a Raw
Artifact and is normalized only after stop through the existing TraceProcessing
extractor. Recovery verifies the local ownership metadata and exact live
logger, but this is not an OS attestation: WPR exposes no independent owner
identity, and another process running as the same Windows user could forge the
record. Abrupt recovery is therefore verified for trusted, non-tampered local
metadata, while absolute foreign-session protection against same-user forgery
remains blocked pending an OS-protected ownership authority or a manual-only
policy for unverifiable sessions.

## ADR-039: cross-source ETW correlation requires verified retained coverage

**Status: accepted for the first PresentMon/WPR correlation.**

PresentMon and WPR source timestamps are mapped through measured QPC/precise
UTC anchors. Correlation requires a stable validated clock fit plus confirmed
WPR recording start/stop bounds. Those bounds do not establish which time range
survived a circular Memory-mode capture. The first/last exported event and ETW
session StartTime/StopTime must not be used as substitutes for retained ETL
coverage. Until retained coverage is verified, missing observations cannot be
used as counter-evidence and the report must identify coverage as unknown. Any
reported ETW event or buffer loss, unknown loss counters, or incomplete
normalization also prevents absence claims. Quiet periods remain valid only
inside a verified retained interval. Coincident ETW events remain evidence,
not proof of root cause.

## ADR-040: TraceProcessing binaries are opt-in build artifacts

**Status: accepted pending redistribution-term approval for releases.**

The existing C# TraceProcessing extractor is the sole ETL reader; PerfLens
does not add a second ETL parser. A self-contained Windows extractor can be
published with the helper script to the existing ignored build path. A Windows
package includes it only with explicit `PERFLENS_INCLUDE_TRACEPROCESSING=1`.
The binary is not checked in or included by default until the exact Microsoft
TraceProcessing package terms, notices, and user conditions have been reviewed
for the intended distribution. Raw ETL retention and PresentMon-only results
remain available when the extractor is absent.

Verified 2026-11-17 on Windows (dotnet SDK 8.0.428, TraceProcessing 1.12.10):
single-file publish BREAKS the extractor (`TryGetProcessBinDirectoryDefaultToolkitPath`
fails with ArgumentNullException because the wpt/ natives cannot be resolved),
so `publish-extractor.sh` no longer uses PublishSingleFile and `PerfLens.spec`
bundles the publish tree recursively. The StutterLight profile lacked CSwitch
and ReadyThread keywords (extractor reported zero context switches); both are
now collected. A 10s real kernel trace extracted 382k context switches and
the standalone analyzer produced a classified candidate report. EULA snapshot
(`licenses/TraceProcessing/`, SHA-verified) and .NET notices
(`licenses/dotnet/`, runtime 8.0.34) are recorded; self-EULA, copyright notice,
indemnification acceptance, and the WPT DLL question remain human decisions
(see `ops/ESCALATION.md`).

## ADR-041: Standalone ETL classifications integrate as a separate derived result

**Status: accepted for Issue #16 Phase 0–2 implementation.**

Reuse the current `tools/wpr_etl` analyzer and TraceProcessing export as the
single source of A–G classification semantics. Phase 1 may separate its
computation from CLI output, but the CLI's five files, flags, columns, and
classification results remain compatible. Product integration consumes the
existing rich TraceProcessing export; it must not reconstruct missing rule
inputs from `EtwNormalizedRecord` or mix ETW metrics into the frame-time
`AnalysisReport`.

The ETL analyzer result is persisted and presented separately as a deterministic,
versioned derived artifact with source ETL Artifact ID/hash, input availability,
time basis, clock/coverage/loss quality, confidence, evidence references, and
limitations. The existing Raw artifacts, v0 `analysis.json`, and public CSV
contracts remain unchanged. PresentMon and ETL candidate identities remain
distinct, with a cross-source link only when clock mapping and applicable time
bounds are validated. Missing or empty input is unavailable evidence;
correlation does not establish causality, and unknown coverage cannot support a
negative classification. Preserve the standalone CLI's existing output
semantics for all inputs; product-only evidence gates may withhold unsupported
classifications as `unknown`. Stutter Light therefore cannot claim A–G results
whose required scheduling, ready, path, operation, or complete-coverage
evidence is absent.

Phase 3 Deep collection, TraceProcessing redistribution/release, and changes to
existing ETW sessions require separate authorization and are not included.
Detailed field mapping and acceptance gates are in
[`ETL_ANALYSIS_INTEGRATION.md`](ETL_ANALYSIS_INTEGRATION.md).

## ADR-042: one cross-platform Tkinter desktop UI with Windows-only live capture

**Status: accepted.**

PerfLens releases target both Windows and Linux desktops. The product UI stays
a single Tkinter/ttk desktop application rather than a browser-hosted service,
so packaging, focus handling, and the local-first boundary remain simple. The
UI must not require Tkinter at module import time; the CLI continues to work in
headless environments.

Windows provides process discovery, PresentMon live capture, focus restoration,
and the global stop hotkey. Linux provides the same result, history, comparison,
report, and CSV-analysis screens, but not live capture. A missing process
provider is a supported state with an explicit CSV/sample path, not an error
dialog. `src/perflens/presentation.py` is the shared source-neutral view model
for live sessions, imported CSVs, and the bundled sample; the GUI must not
re-implement analysis thresholds or confidence wording.

Live-capture verification remains Windows-specific. Linux unit tests, CSV
analysis, and headless screenshot checks do not count as Windows live-capture
or installer validation.

## ADR-043: CSV import stores Raw Runs, not derived results

**Status: accepted.**

A CSV analyzed through the GUI/CLI may be registered as a `Run` with one
`raw_capture` Artifact. The import copies the CSV into the platform store and
does not persist normalized samples or analysis results eagerly; opening the Run
uses the same `ReanalysisService` path as a live capture. This keeps the Raw
file authoritative, avoids a second expensive analysis during import, and gives
Linux the same history/comparison model as Windows. Duplicate imports create
new Run IDs rather than mutating an existing Run.

## ADR-044: PerfLens is MIT licensed; TraceProcessing stays out of distributions

**Status: accepted (human decisions of 2026-11-17).**

PerfLens's own code is licensed under the MIT License
(`C:\Work\PerfLens\LICENSE`, copyright holder: parumezatizu). The installer
license page shows this license (`AppPublisher`/`AppCopyright` are set), the
GUI help and `perflens --version` display version/copyright/license, and a
deterministic CycloneDX SBOM (`packaging/generate_sbom.py` →
`packaging/sbom.cdx.json`) records the distributed components. Verbatim
license snapshots for the PyInstaller-bundled runtimes (CPython 3.12.10,
Tcl/Tk 8.6.15, PyInstaller 6.22.2 bootloader exception) live under
`licenses/` and ship with the distribution; `validate_windows_package.py`
verifies presence and hashes.

The TraceProcessing-based ETL extractor remains an opt-in developer build and
is never distributed: the human decision of 2026-11-17 declines, for now, the
EULA conditions that distribution would trigger (own protective EULA, own
copyright notice displayed on the application, and Microsoft indemnification). Consequently the
WPT native DLL (`perf*.dll`) redistribution question is deferred until a
release actually needs the extractor. The developer opt-in
(`PERFLENS_INCLUDE_TRACEPROCESSING=1`) stays available for local testing;
`packaging/build_windows.ps1` prints an explicit never-release warning when
it is set, and release procedure forbids setting it. Releases therefore contain only
MIT/PSF/TCL-licensed material plus NOTICE documentation, the PyInstaller
bootloader and run-time hooks covered by the upstream bootloader exception,
and the verbatim third-party notices that ship inside PresentMon's own
THIRD_PARTY.txt (including the BSD-style CEF notice).

## ADR-045: Desktop GUI moves from Tkinter to Dear PyGui

**Status: accepted (human decision of 2026-11-17).**

The Tkinter UI reads as an analysis-specialist tool and cannot carry the
softer, game-launcher-like experience the product needs. Dear PyGui 2.3.1
(MIT, Copyright (c) 2026 Dear PyGui, LLC — snapshot in
`licenses/dearpygui/`) replaces it: GPU-rendered widgets, built-in plots
and tables, theming with rounding, and Japanese text via the OS-bundled Yu
Gothic font (no font files bundled). Verified on the Windows build machine:
context/theme/viewport setup, Yu Gothic `.ttc` loading, themed widgets,
tables, and plots all initialize (actual frame rendering needs an
interactive desktop, so it cannot be validated over headless SSH).

Rules for the port:

- Core layers (collection/analysis/comparison/export/AI) stay untouched;
  only the presentation layer is rewritten (`src/perflens/dpg_app.py` plus
  small view-model helpers). Tkinter code stays until the DPG app reaches
  screen parity, then it is removed — never two supported GUIs.
- Local-first is unchanged: no browser, no server, no uploads. DPG runs in
  the same single desktop process.
- The previously queued Tk improvements (prominent FG status, no
  game-likeness score, fullscreen-first sorting) are superseded: the DPG
  design includes them from the start.
- Packaging: the PyInstaller spec collects dearpygui and pins System32 VC
  runtime DLLs (upstream issue #2629); tkinter is no longer bundled once
  the Tk code is removed. SBOM/validator/NOTICE/installer cover dearpygui
  like the other runtime components.

## ADR-046: pocket (Qt Quick) is the provisional default UI

**Status: provisional (human decision of 2026-11-24).**

The iPhone-style "pocket" Qt Quick shell is the default for `perflens gui`:
light-only surfaces, floating tab bar, grouped lists, and the oscilloscope
mark (ring + ticks + frame-time trace + spike dot) used for the window icon
and both QML headers. Tk remains selectable with `--toolkit tk`, and the
Windows bundle keeps launching Tk because PySide6 is not bundled yet.

- `perflens gui` falls back to Tk with a short hint when PySide6 is missing,
  so a stdlib-only source install still starts a window.
- ADR-045 (Dear PyGui) is not the selected direction for this adoption; the
  DPG packaging rules remain unimplemented and the release toolkit decision
  is still open.
- Live capture (Windows), saved-run history, and two-run comparison are now
  implemented in the pocket shell as well. Tk remains the fallback and the
  packaged UI until PySide6 ships.
- Before the installer can default to pocket, PySide6 (LGPL) must be
  reviewed for redistribution and added to the SBOM, NOTICE, installer, and
  package validator.

## ADR-047: the shipped runtime moves off Python to a native C++20/Qt 6 host

**Status: approved direction (human decision of 2026-12-03,
「pythonから言語変更して(RustとかC)軽量化しておいて」). Design round done;
implementation not started.** `RUNTIME-001` becomes READY with the phased
plan below; the Python product stays the shipped application until the
parity gates in P5 pass.

### Facts the decision is based on (module audit of 2026-12-03)

- `src/perflens` is 32,907 lines; the pure core (22,350 lines) never imports
  PySide6. Only 8 modules touch it (`qml_app/qml_capture/qml_bridge/
  qml_settings/qml_history/qml_games/qml_hotkeys/cli`) and they are a thin
  3,701-line adapter layer. The QML shell (`qml/`, 3,258 lines, 22 files) is
  toolkit-agnostic and is reused without changes.
- Runtime third-party dependencies are stdlib + PySide6 only
  (`pyproject.toml` `dependencies = []`). PresentMon is a subprocess with a
  stdout-CSV contract (arguments + columns + exit code); RTSS is a
  documented shared-memory layout read with `ctypes`; the WPR/ETL extractor
  is a separate .NET 8 process consumed as `metadata.json` + JSONL — these
  process boundaries stay untouched in the port.
- History metadata is SQLite (`catalog.py`, `PRAGMA user_version=2`); the
  artifact store is file-based with PID file locks; `automation.py` is
  presets + threshold rules + JSON/Markdown exports (no scheduler).
- Measured today: PyInstaller onedir bundle is 162.5 MB; PySide6 on disk is
  224 MB (174 MB of that is bundled Qt); the B shell idles at 127–131 MiB
  RSS with software rendering (Linux measurement). The biggest real
  heaviness is per-capture, not idle: every capture spawns a PowerShell WMI
  probe (300–800 ms, 40–150 MB transient) — that is measurement disturbance,
  and it can also be fixed inside the current Python product (ENV-002).

### Decision

- **Target language/toolkit: C++20 + Qt 6 (QML unchanged).** Reasons: the
  QML shell and the bridge patterns (QObject/Property/Signal/QThreadPool)
  map 1:1; `QProcess` covers PresentMon/WPR/extractor; the Windows hotkey
  listener thread becomes `QAbstractNativeEventFilter`; the artifact-store
  lock becomes `QLockFile`; CMake + `windeployqt` replace PyInstaller;
  `qmltestrunner` replaces the Python-driven QML tests. Official tooling,
  no third-party language bridge.
- **Rust stays the documented alternative**, not the default: `cxx-qt`/
  `qmetaobject-rs` are small third-party bridges, and the crates that would
  replace the Windows probes cannot deliver the current parity (temperature,
  power plan, seek penalty are outside `sysinfo`; no NVML is used today, so
  `nvml-wrapper` is YAGNI). If the P0 spike hits a wall, Rust is re-evaluated
  with the same parity gates.
- **Deletion scope (P5):** `gui.py` (4,758 lines), `dpg_*.py` (2,098), and
  the legacy `qml/main.qml` (218) — 7,074 lines plus the tcl/tk bundle and
  its license/SBOM entries. `pocket` is a colour variant of the same QML
  shell and is kept.
- **Parity contract:** for every phase, golden CSV inputs must produce
  byte-identical analysis/diagnostic/presentation outputs vs the Python
  implementation before it ships. On Linux the contract is "the fields the
  probe actually collects" — the Linux environment probe used to abort with
  a `NameError` and silently returned an all-None snapshot (fixed
  2026-12-03, ENV-001), so there is no broken behavior worth preserving.

### Phases (audit estimate ≈240 person-days; ETW/ETL is ~40% of the work)

- **P0 spike (3–5):** embed `qml/` as a `.qrc`, minimal Qt 6 C++ shell with
  stub bridges, `windeployqt` the result; measure bundle size, startup time,
  idle RSS, and capture-time RSS next to the PyInstaller build. This either
  confirms or kills the lightness premise before any porting starts, and it
  validates the C++ choice. Toolchain (CMake + Qt 6 + MSVC on Windows, or
  Qt 6 dev packages on the Linux dev box) needs a human go-ahead because it
  installs system-wide packages.
  **P0 Linux half — done (2026-12-03, `native/`, Qt 6.10.3 gcc_64,
  offscreen + software rendering, 1707×912):** the real `PerfLens.qml` shell
  loads from the minimal native host (`native/main.cpp` + generated stub
  bridges, `native/generate_stubs.py`; the generated surface doubles as the
  P4 port checklist). Measured next to the PySide6 build on the same box:
  engine.load 101–121 ms native vs 149 ms Python; full process start →
  shell ready ≈70–170 ms native vs ≈400 ms Python (warm cache); idle RSS
  ≈62 MiB and ≈65 MiB with the results screen vs 126–131 MiB Python. The
  memory premise holds. **P0 Windows half — toolchain + build + run proven
  (2026-12-03, no admin rights needed):** Qt 6.10.3 `win64_llvm_mingw` plus
  the matching LLVM-MinGW toolchain were installed user-side over SSH via
  `aqtinstall` + pip (`cmake`/`ninja`); the spike builds with Ninja and the
  real shell loads from the native host (warm `engine.load` 129–142 ms,
  cold 413 ms). A manually deployed bundle (9 Qt DLLs + platforms +
  `qml/QtQuick` subset) measures **50.6 MB** vs the 162.5 MB PyInstaller
  onedir (≈3× smaller; the windeployqt estimate of 70–90 MB was even
  conservative for this subset — final numbers need the full P5 packaging
  with codegen/signing). **Open P0 item:** the standalone deployed bundle
  still fails the QML plugin scan with 「信頼されていないマウントポイント」
  when the qml plugin copies load outside the Qt installation (byte-identical
  files load fine from the install dir; windeployqt on llvm-mingw also
  aborts with "Unable to find the platform plugin"). Needs one focused
  debugging round (suspect: Windows 24H2 DLL trust check vs copied qml
  plugins / windeployqt llvm-mingw bug), plus MSVC for the P5 shipping
  toolchain.
- **P1 read-only pipeline (45–55):** csv_reader → analysis → presentation →
  events → diagnostics → ai_export → visualization → results bridge; QML
  unchanged.
- **P2 collection + storage (55–70):** processes → collector → clock_sync →
  session → artifact_store/catalog/bundle.
- **P3 periphery (35–45):** environment (replace the PowerShell probe with
  PDH / `NtQuerySystemInformation` — the real lightness win) → rtss →
  hotkeys → settings/status_reader/automation/legacy_import.
- **P4 ETW/WPR (60–70):** ported last, keeping the .NET extractor process
  boundary; direct ETW consumption (ferrisetw-style) is explicitly out of
  scope for this ADR.
- **P5 finish (30–40):** delete the legacy GUIs, `windeployqt` + Inno Setup,
  SBOM/NOTICE/license updates (LGPL-3.0 dynamic-link compliance), full
  parity comparison, then Python leaves the shipped product.
