# PerfLens Architecture

## Product direction

PerfLens is a local-first PC performance analysis platform. PresentMon is the
first collector, not the product boundary. The long-term pipeline is:

```text
Collection -> Raw Storage -> Normalization -> Analysis
           -> Comparison -> Visualization -> Automation
```

The raw measurement remains authoritative. Every normalized dataset, derived
metric, diagnosis, comparison, chart, and AI handoff must be reproducible from
the raw artifacts plus versioned configuration and code. AI interprets the
deterministic analysis output; it does not replace collection, normalization,
or analysis.

The desktop product targets Windows and Linux. Windows provides live capture
through PresentMon; Linux provides the same analysis, history, comparison,
report, and CSV-import screens without live capture. A small PresentMon observer
may flag frame-time candidates during capture; ETW normalization, correlation,
and cause assessment remain post-capture work. The architecture leaves room for
a Windows collector and a Linux analysis/storage server to become separate
processes later.

## Current implementation (as-is)

The repository currently implements the v0.2 capture workflow as a small
standard-library Python application:

| Concern | Current implementation | Boundary to preserve |
| --- | --- | --- |
| Process discovery | `processes.py`, Windows ctypes adapter | `ProcessProvider` and `ProcessIdentity` |
| Collection | `collector.py`, bundled PresentMon CLI | `CaptureBackend` |
| Live candidate detection | `collector.py`, bounded `StutterDetector` | candidate Events only; no cause analysis |
| Optional Windows diagnostics | `wpr_collector.py`, bounded WPR Memory profile | exact-instance ownership and ETL Raw Artifact |
| Raw/session storage | `session.py`, per-session files | `SessionStore`, raw `capture.csv` |
| Rebuildable metadata catalog | `artifact_store.py`, `catalog.py` | `FilesystemArtifactStore`, `SQLiteCatalog` |
| PresentMon ingestion | `csv_reader.py`, `normalizer.py` | `CsvReader`, `PresentMonNormalizer`, and `NormalizedDataset` |
| Canonical frame data | `models.py`, `FrameSample` | normalized values and quality metadata |
| Deterministic analysis | `analysis.py`, `diagnostics.py`, `metrics.py`, `analysis_engine.py` | `AnalysisPipeline`, `DeterministicAnalysisEngine`, versioned evidence and limitations |
| Reanalysis application service | `reanalysis.py` | read-only Run → Raw → Normalize → Analyze orchestration |
| Derived result persistence | `derived_artifacts.py` | deterministic normalized/analysis JSON Artifacts with Raw separation |
| Comparison read model | `comparison.py` | same-machine A/B metric comparison with explicit compatibility warnings |
| Visualization read models | `visualization.py` | deterministic session-browser and frame-time views over Run/Analysis data |
| Legacy compatibility import | `legacy_import.py` | read-only v0 SessionStore → new Run/Artifact manifest |
| Capture integration | `session.py`, `cli.py`, `gui.py` | optional v0 completion → platform import/reanalysis bridge |
| User-facing presentation | `presentation.py`, `gui.py`, `cli.py` | source-neutral result view model, CSV/demo analysis, Markdown reports |
| CSV history import | `csv_import.py`, `gui.py`, `cli.py` | copy CSV into Raw Run; reanalysis remains the only analysis path |
| ETW adapter | `etw_correlation.py`, optional `tools/wpr_etl/windows` TraceProcessing extractor | ETL normalization to UTC records; no TraceProcessing types in Analysis |
| Status input | `status_reader.py` | bounded, safe status parsing |
| AI handoff | `ai_export.py` | offline, bounded, redacted prompt |
| Local automation | `automation.py`, `cli.py`, `gui.py` | named capture presets, Raw-free JSON export, deterministic threshold evaluation |
| Presentation | `gui.py`, `cli.py` | post-capture result view over source-neutral read models |

`SessionOrchestrator` currently connects the v0 concerns and, when a platform
store is injected, adds the compatibility bridge after the v0 files are
complete. The GUI and CLI inject a separate default platform root; the v0
session directory remains readable and authoritative for the legacy workflow.
The comparison engine, first visualization read models, a manifest-backed
session browser, worker-backed historical Run reanalysis, manifest filters, and
the first rendered A/B comparison workflow are now present. The desktop
history browser uses the rebuildable SQLite catalog as a metadata read cache
after an initial manifest sync, with filesystem fallback when the catalog is
unavailable or incomplete. A normalized cross-source dataset and richer
telemetry overlays remain later work.

### PresentMon live detection and WPR Light (implemented)

The live path starts one bundled PresentMon v2.5.1 process with stdout and QPC
time enabled. Its stdout bytes are teed unchanged into the session's Raw CSV
while a bounded parser reads only frame timing, PID, and `CPUStartQPC`. The
detector keeps at most 512 samples from a 2 second rolling window, warms up
after 30 valid frames, and emits a candidate when frame time is at least 25 ms
and at least 1.8 times the rolling median. Invalid values do not update its
baseline. It records event timing and thresholds only; it does not classify a
cause. The verified v2.5.1 option and column names are checked against the
[upstream CLI/CSV reference](https://github.com/GameTechDev/PresentMon/blob/v2.5.1/README-ConsoleApplication.md).

The `stutter_light` preset starts an owned WPR instance in circular Memory
mode before PresentMon. Its System Collector uses 256 KiB × 128 buffers
(32 MiB configured capacity) and records Process/Thread, sampled CPU, Disk I/O,
Hard Fault, DPC, Interrupt, CSwitch, and ReadyThread data without stack
walking or detailed File I/O. (CSwitch/ReadyThread were added after ADR-038:
without them the extractor sees zero context switches and classification
cannot run.) PerfLens records the live allocation when
`xperf -loggers` can identify its exact WPR instance, and reads final lost
event/buffer totals from `xperf -a tracestats`. It never stops an instance it
did not start. If WPR is missing, denied, or cannot start, the PresentMon
capture continues with an explicit degraded quality result. PresentMon's own
reported ETW event-loss warning is kept separate from WPR loss totals and
decoded into live-capture quality when the CLI reports it.

Normal stop and shutdown clean up only the unique PerfLens instance. Each
successful WPR start also has a durable `wpr_recovery.json` record containing
the Run/session ID, random instance name, owner PID and process-creation
FILETIME, machine and user identities, profile hash, start time, and state.
Startup recovery accepts only `recording` or `recovery_failed` records after a
stale grace period, confirms the owner process is gone or its PID has been
reused, re-reads the record under an exclusive claim, and requires matching
WPR status plus the exact xperf logger before issuing an instance-scoped stop.
The recovered ETL is written to a fixed path and checked by size and SHA-256.
Unknown, malformed, `starting`, and `start_indeterminate` records are left
untouched and surfaced as recovery warnings. A narrow crash between WPR's
successful start return and the durable `recording` update therefore fails
closed and can leave an unowned session for manual inspection.

The WPR record is a local ownership assertion, not a cryptographic attestation
from WPR: recovery assumes the current user's local session metadata has not
been maliciously forged by another process running as that same user. WPR does
not expose an owner PID/creation identity that could independently prove who
started a logger. Ordinary foreign sessions without a matching successful
PerfLens record, including same-name sessions with only an unconfirmed
`starting` record, are never stopped.

PresentMon and WPR anchors pair QPC with precise UTC. Post-capture correlation
requires a validated QPC-to-UTC fit and confirmed WPR recording activity
bounds; those anchors do not prove the time range retained in a circular
Memory-mode ETL. The current profile cannot establish its oldest retained
event, so it marks ETL coverage unknown and does not treat missing observations
as counter-evidence. A future path may use absence as evidence only when the
retained interval is verified, WPR reports zero lost events and buffers, and
normalization is complete. The first/last exported category event must never
stand in for trace coverage; quiet ETW intervals are valid. Empty extractor
files do not prove provider availability. CPU sample, disk I/O, hard fault,
and DPC/ISR observations are presented as evidence with confidence and limits,
never as proof of causality. The ETL remains an immutable Raw Artifact with
SHA-256, size, WPR profile, buffer, loss, duration, and clock provenance.
Legacy Runs without an ETL are still readable.

The existing TraceProcessing C# extractor is reused through a source-neutral
post-capture adapter. `tools/wpr_etl/windows/publish-extractor.sh` produces an
optional self-contained Windows build at the exact development/package staging
path, so the target PC needs no .NET SDK or runtime. The Windows distribution
does not include that binary by default: package inclusion requires the
explicit `PERFLENS_INCLUDE_TRACEPROCESSING=1` opt-in and a separate review of
the Microsoft package redistribution terms. Without a staged extractor, the
ETL is retained and normalization reports `extractor_unavailable`. `StutterDeep`
and real-game correlation validation remain future work; Light is the only
implemented diagnostics profile.

`ReanalysisService` is the first application-level pipeline connector. It reads
an existing Run manifest through a read-only storage boundary, selects the
immutable Environment snapshot, and invokes the Normalizer and Analysis Engine
without writing Raw Storage. Its result is an in-memory read model;
`DerivedArtifactService` persists that result as deterministic, versioned
`normalized` and `analysis` JSON Artifacts without replacing Raw Storage.
Repeated persistence is content-addressed and idempotent; a failed two-stage
write rolls back only newly created Derived Artifacts. `LegacySessionImporter`
bridges an old SessionStore directory into a separate ArtifactStore without
touching the source files. `SessionOrchestrator` invokes the importer and
persistence service only after the existing completed manifest, status, CSV,
and AI prompt are durable; a platform-store failure becomes a warning while
the v0 result remains available.

The approved Issue #16 contract for bringing the standalone A–G ETL candidate
analysis into product history is recorded in
[`ETL_ANALYSIS_INTEGRATION.md`](ETL_ANALYSIS_INTEGRATION.md). It reuses the
existing TraceProcessing export and analyzer, preserves the standalone CLI and
the legacy `analysis.json` contract, and stores any product result as a
separate versioned derived artifact. Stutter Light cannot supply every input
needed by the standalone rules; missing evidence and circular-trace coverage
remain explicit and cannot support negative classification.

## Target boundaries

The target is a set of contracts. The initial implementation may keep them in
the existing modules; moving files into packages is a later mechanical step.

```text
UI / CLI / future Web UI
          |
Application services
  capture-run | analyze-run | compare-runs | export | automate
          |
Domain contracts
  Run  Environment  Machine  Sample  Event  Artifact  DerivedMetric
          |
Pipeline ports
  Collector -> RawStore -> Normalizer -> AnalysisEngine
                                      -> ComparisonEngine
                                      -> Read models for Visualization/AI
          |
Adapters
  PresentMon | HWiNFO | ETW | Linux collectors
  Filesystem | SQLite | future remote ArtifactStore
  Tkinter (fallback) | Qt Quick pocket | CLI | future HTTP/Web UI
```

### Collection

`Collector` starts and stops a measurement and returns a `CollectionResult`
containing raw `Artifact` references, collector metadata, and source events. It must
not return `FrameSample` or any other analysis-domain type. The PresentMon
adapter may continue to produce a CSV, while a future HWiNFO or ETW adapter
may produce several files or a stream.

The collector owns process control, permissions, source-specific arguments,
and source health. It does not decide whether a frame is a stutter or whether
the CPU is the bottleneck.

### Raw Storage

Raw artifacts are written before normalization and are immutable after the Run
is completed. The target artifact metadata includes an ID, role, source,
content type, size, SHA-256, producer version, and (when the versioned domain
contract adds it) creation time. Typical roles are capture data, status,
collector log, manifest, and optional source metadata. The initial
`FilesystemArtifactStore` records the fields currently available and verifies
the stored size and SHA-256 on every read.

The current `sessions/<id>/capture.csv` layout remains a compatibility format.
The target storage layer exposes `ArtifactStore` and `RunStore` ports so the
same application service can use a local directory or a future server-backed
store. The initial `SQLiteCatalog` is only a disposable metadata/search
read-model; it never stores raw bytes and can be rebuilt from Run manifests.

### Normalization

Each collector has a normalizer registered by source and schema version:

```text
PresentMon CSV -> PresentMonNormalizer -> NormalizedDataset
HWiNFO export  -> HWiNFO normalizer    -> NormalizedDataset
ETW trace      -> ETW normalizer       -> NormalizedDataset
Linux source   -> source normalizer    -> NormalizedDataset
```

The normalizer owns aliases, source units, clock domains, schema quirks, and
quality issues. The analysis layer receives canonical metric IDs, units,
timestamps, provenance, and quality flags. Names such as `MsBetweenPresents`,
`CPUBusy`, or an HWiNFO column must not be required by analysis code.

The current `PresentMonNormalizer` opens the immutable raw Artifact through the
`ArtifactStore`, reuses `CsvReader`'s existing conversion and validation path,
and emits canonical `Sample`s plus a bounded `normalization_quality` Event.
Aggregate skip, invalid-telemetry, timestamp, identity, and parser-issue facts
are retained as Event attributes; per-row invalid telemetry attribution remains
a later quality-model extension.

The first canonical time representation should be an integer nanosecond offset
from the Run's monotonic origin. Source wall-clock and QPC metadata remain in a
timebase descriptor. This avoids float drift and makes alignment explicit;
conversion must retain the source precision and confidence.

### Analysis

`AnalysisEngine` is deterministic and versioned. It consumes a normalized
dataset, Environment, and analysis configuration and produces:

- `DerivedMetric`: a value, unit, scope, definition version, evidence refs,
  and confidence/quality state;
- derived `Event`s such as stutter candidates or mode changes;
- an `AnalysisReport` containing measured facts, interpretations, and limits.

The existing frame-time statistics and `BottleneckAnalyzer` become the first
engine implementation behind this contract. Existing summary JSON remains a
legacy read model while the new report is introduced.

The current additive slice is `DeterministicAnalysisEngine`. It accepts only a
`Run`, `NormalizedDataset`, and `Environment`, maps canonical sample metrics to
the existing deterministic calculation once, and publishes an
`AnalysisReport`. `MetricDefinition` and `METRIC_DEFINITIONS` give each
published value an explicit key, unit, scope, description, and definition
version. Stutter candidates are derived `Event`s; their IDs and metric IDs are
stable and bounded by the domain ID limit. A normalized dataset does not yet
carry source parser skip counts, so that metric remains `None` rather than
being reported as zero; the PresentMon normalizer retains that fact in its
quality Event. Normalized input events are preserved in the report,
but are not automatically attributed to every metric until event-to-metric
provenance rules are defined.

### Comparison

`DeterministicComparisonEngine` consumes two `ComparisonInput` read models
containing a Run, Environment/Machine snapshots, and an `AnalysisReport`. It
does not open Raw Storage. Same-machine identity and comparable Environment
values are checked before comparing selected metric keys; definition, unit,
scope, evidence, and both-side missing values remain visible in the result.
Environment snapshot IDs may differ when their comparable values match, but
that fact is retained as a non-blocking warning. Missing or incompatible data
never becomes a guessed delta. Cross-machine normalization and confidence
rules come later.

### Visualization

Visualization consumes read-only view models from Analysis and Comparison.
Charts must not parse CSV or call a collector. `visualization.py` currently
builds a deterministic session-browser model from Run manifests and a bounded
frame-time view from `NormalizedDataset` plus `AnalysisReport`. It preserves
quality flags, stutter-event markers, derived percentile values, and source
provenance; it rejects incompatible or ambiguous input instead of guessing.
The Tkinter result page now renders the bounded frame-time view only after the
capture worker completes. During capture it does not update a chart or run
analysis. The selecting page can open a small manifest-backed session browser
that shows Run/Environment/Machine/Artifact metadata without reading Raw data.
A selected historical Run can be reanalyzed in a worker and rendered through
the same bounded view; stale results are discarded when selection changes.
The history browser can select two Runs; a single worker rebuilds both reports,
passes them to `DeterministicComparisonEngine`, and renders a validated
`ComparisonView` with Baseline/Target values, deltas, definitions, and
compatibility warnings. The older Run is the deterministic Baseline and the
newer Run is the Target. Comparison completion is accepted only when the pair,
history selection, and request token still match. The UI never parses CSV or
opens Raw Storage directly; reanalysis remains behind the application service.
The same browser can filter its manifest projections by application, Run state,
and inclusive local start-date bounds. Filtering only changes the read model
projection, clears the selection, and invalidates in-flight historical work;
invalid date input clears the visible list instead of leaving a misleading
previous result. The projection source is the SQLite metadata catalog after
initial rebuild; Raw artifacts and CSV files remain outside the UI path.
Telemetry overlays and richer A/B charts are later views over the same read
models.

### Automation

Automation is a consumer of Run state and derived metrics. The first safe
features are repeatable capture presets, Raw-free local export, and threshold
evaluation. Presets are stored as capture configuration, exports are bounded
and atomic, and a threshold match is a read-only result. Arbitrary shell
execution, graphics-setting changes, cloud uploads, and anti-cheat interaction
are outside the initial automation scope.

After a completed capture, `SessionOrchestrator` retains the immutable
`ReanalysisResult` produced by the optional platform bridge in the additive
`SessionResult.platform_reanalysis` field. The result page exposes a save
dialog that passes this already-computed result to the shared export builder;
the GUI does not reopen Raw Storage, parse CSV, or rerun analysis. The writer
uses atomic replacement and protects the Platform and session roots, and the
button is disabled when the optional bridge did not produce a reanalysis.
The history comparison window follows the same rule: it exports the validated
`ComparisonView` read model, including metric definitions, deltas, evidence
IDs, and warnings, without reopening either Run's Raw artifacts.
The single-Run history view likewise retains the worker's `ReanalysisResult`
and can export it through the same bounded writer; selecting another Run or
closing the history window invalidates that export state.
The same retained result can produce a deterministic, offline AI handoff for
manual pasting. `build_reanalysis_ai_payload()` and
`generate_reanalysis_ai_prompt()` consume only the result already produced by
the worker; they do not reopen Raw Storage. The handoff contains bounded
Run/Environment/Machine snapshots, normalization counts, AnalysisReport data,
and explicit limitations. Persisted strings are redacted for paths and
Markdown fences before they enter the untrusted JSON block.
The history browser can either copy this prompt or save it as UTF-8 Markdown/
text through the same protected, atomic local-writer boundary; both actions
use the retained result and remain disabled for stale or failed selections.

### AI interpretation

The AI handoff receives an `AnalysisReport` and bounded evidence, not an
untrusted collector schema or an instruction-bearing raw log by default. The
existing offline Markdown prompt is an adapter. Both current-session and
historical-Run prompts state metric definitions, provenance, missing data,
confidence, and the distinction between observation and hypothesis. AI output
cannot modify Raw Storage or replace deterministic metrics.

## Domain concepts

| Concept | Responsibility | Required provenance |
| --- | --- | --- |
| `Run` | One user-controlled measurement and its lifecycle | IDs, state, start/end, config, machine/environment refs |
| `Environment` | Conditions that affect interpretation | application/build, settings, display/API, driver, OS, labels |
| `Machine` | Host hardware and OS snapshot | CPU/GPU/memory/OS/driver facts; no serials by default |
| `Sample` | A timestamped canonical observation | timebase, metric IDs, units, source artifact/ref, quality flags |
| `Event` | A point or interval occurrence | time, kind, attributes, source or derived provenance |
| `Artifact` | Immutable source or derived file/blob | digest, role, format, producer, schema, storage URI |
| `DerivedMetric` | Deterministic result from samples/events | definition version, scope, input refs, value/unit, confidence |

`Run` is the aggregate root. `Environment` and `Machine` are snapshots linked
to a Run, rather than global mutable objects. A later catalog may deduplicate
Machine snapshots, but a historical Run must keep the values used for its
analysis.

## Proposed module shape

This is a migration target, not a request for a large move now:

```text
src/perflens/
  domain/          # Run, Environment, Machine, Sample, Event, Artifact, metrics
  ports/           # Collector, RawStore, Normalizer, Analysis, Comparison
  application/     # capture, analyze, compare, export, automation services
  adapters/
    collectors/    # presentmon, hwinfo, etw, linux
    normalizers/   # source/schema-specific adapters
    storage/       # filesystem now; SQLite catalog later; remote later
    ui/             # current Tkinter and future web read models
  compatibility/   # v0 session format and PresentMon CSV facade
```

During the first migration, existing modules remain as facades. A new domain
type is introduced only when an existing type cannot express the contract;
each facade gets a mapping test before the next layer is changed.

## Technology recommendation

| Choice | Recommendation | Reason | Alternative and tradeoff |
| --- | --- | --- | --- |
| Core language | Python 3.12+ | Existing code, fast iteration, Windows/Linux support, low runtime dependency | Rust improves hot-path performance but requires a rewrite; Go is attractive for services but less natural for the current desktop/Windows code |
| Desktop UI | Tkinter stays packaged; Qt Quick (pocket) is the provisional default for source runs (ADR-046) | pocket is implemented and defaults to it; Tk remains the dependency-light fallback and Windows bundle UI | PySide6 adds LGPL/packaging/SBOM work before it can ship; DPG (ADR-045) is not the selected path; web UI waits for stable read APIs |
| Local raw store | Filesystem artifacts | Simple, inspectable, preserves exact source files, large-file friendly | Object storage is for the later server deployment |
| Local catalog | SQLite metadata read cache | Built into Python, transactional, portable, supports Run/Artifact indexes, and rebuilds from manifests | PostgreSQL is appropriate for a server; DuckDB is stronger for analytical scans but is not the first metadata transaction store |
| Large normalized data | Evaluate Parquet + DuckDB in the data-volume phase | Columnar scans and cross-run analysis without putting every Sample in metadata tables | JSONL is simpler but less efficient; SQLite samples are easy but can grow too large |
| Local boundaries | In-process protocols and versioned files | No service to install; keeps the first product reliable | IPC is added only when collector and analysis need separate lifetimes |
| Remote boundary | Versioned HTTPS JSON metadata API plus resumable artifact upload | Browser and multi-language friendly, easy to proxy and authenticate | gRPC is efficient but adds code generation and a less direct web path |

The immediate recommendation is therefore: keep Python and the current desktop
application, add source-neutral ports and domain models incrementally, keep raw
files on disk, use SQLite only as a disposable local metadata cache, and
postpone Parquet/HTTP until the domain contracts are covered by compatibility
tests. This avoids choosing infrastructure before the
Run and artifact semantics are stable.

## Versioning and reproducibility

Every derived result must record:

- raw artifact digest(s);
- collector and source schema version;
- normalizer version;
- analysis engine and metric-definition versions;
- analysis configuration and time range;
- machine/environment snapshot IDs.

Raw artifacts are never rewritten by re-analysis. A new result gets a new
derived artifact or result version. The v0 session JSON remains readable while
new schema versions are added beside it.

## Security and privacy

The local-first default keeps data on the user's machine. Paths, serials,
usernames, and process details are minimized or redacted in exports. Remote
operation must be opt-in and authenticated. Raw collector output is data, not
instructions. Collector adapters run with the minimum required privileges and
must not inject DLLs, bypass anti-cheat, or execute arbitrary artifact text.

## Deliberately deferred

- real-time overlay and live diagnosis;
- automatic graphics-setting changes;
- a mandatory server or account system;
- choosing Parquet/DuckDB before sample-volume benchmarks;
- direct HWiNFO/ETW implementation before the source-neutral contracts exist;
- a GUI rewrite before comparison/read-model APIs are stable.
