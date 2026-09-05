# PerfLens Architecture

## Product boundary

PerfLens is a Windows-first desktop tool for measuring a selected game and
explaining frame-time bottlenecks after the user stops the measurement. The
measurement path must not require a separate PresentMon installation or a
manually prepared CSV.

Measurement is collection-only. CSV parsing and diagnosis run after capture
has ended so the game is not competing with a live analysis loop.

## Layers

```text
UI / CLI
  -> SessionOrchestrator
       -> ProcessProvider
       -> CaptureBackend (PresentMon CLI first)
       -> SessionStore
       -> CsvReader -> AnalysisPipeline -> BottleneckAnalyzer
       -> StatusReader -> offline AI prompt export
```

`ProcessProvider` discovers processes and returns explainable game candidates.
The selected identity contains the PID, process start time, and executable
path where available; the identity is checked again immediately before
capture to avoid PID reuse.

`CaptureBackend` is deliberately replaceable. The first backend starts the
version-pinned, bundled PresentMon standalone CLI as a child process. A
PresentMon Service/SDK backend is a future option, not a v0.2 dependency.

`SessionStore` keeps the raw `capture.csv` as the source of truth and writes
`manifest.json`, `status.json`, `analysis.json`, and `ai_analysis_prompt.md`
beside it. JSON and text writes are atomic and all paths are confined to the
session directory.

## Analysis contract

CSV ingestion iterates records without retaining raw row dictionaries. The
canonical samples remain in memory. `CaptureQuality` records bounded issue
examples, missing/invalid counts, timestamp provenance and stream identity;
session JSON and the sanitized manual AI export retain these facts. See
`docs/CSV_ANALYSIS.md` for supported schemas and exact statistical definitions.
Mixed swap chains are explicitly marked and do not produce a hardware diagnosis.

The report must distinguish measured facts from interpretation. It should
show frame-time percentiles, low-FPS metrics, stutter candidates, available
CPU/GPU busy and wait values, the diagnostic kind and confidence, and any
missing-data limitations. A CPU/GPU label is never a substitute for evidence.

PerfLens only displays a concise in-app diagnosis. After capture it generates a
deterministic `ai_analysis_prompt.md` containing bounded statistics and a fixed
answer format for manual submission to any user-selected AI. No AI endpoint or
API key is required. File paths and other potentially identifying values are
redacted by default, and captured text is marked as untrusted data. The
session's just-written `status.json` is read through `StatusReader`; status
content and the final prompt have explicit size limits and report omissions.

## Platform boundary

The core remains standard-library Python so CSV and analysis behavior can be
tested on Linux. Windows-specific process enumeration and PresentMon process
control are isolated behind adapters. Windows smoke tests are required before
claiming that bundled collection works on a real game.
