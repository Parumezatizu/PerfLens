# PerfLens State

Updated: 2026-09-08

## Current objective

Evolve the existing Windows-first PerfLens application into the local-first
platform described in `docs/VISION.md`, while retaining raw data and keeping
PresentMon behind collector/normalizer adapters.

## Current phase

Phase 1/2/4 integration is in progress. `PLAT-001`, `PLAT-002`, `PLAT-003`,
`ANALYSIS-002`, and `NORM-001` are complete: source-neutral domain contracts,
immutable filesystem artifacts, versioned Run manifests, a disposable SQLite
metadata catalog, a deterministic versioned analysis report boundary, and a
PresentMon-to-NormalizedDataset adapter are in place. The next executable task
is `REANALYZE-001` in `ops/BACKLOG.md`: connect these parts into an
application-level Raw→Normalize→Analyze service. UI design is documented, but
UI code changes are deliberately deferred until the read models stabilize.

## Baseline

- Last platform commit: `8d1e97c`.
- Previous platform commit: `1e567a2`.
- Existing v0.2 workflow: Windows process selection, bundled PresentMon,
  post-capture CSV normalization, deterministic analysis, session files, GUI,
  CLI, and manual AI handoff.
- Existing runtime: Python 3.12+, standard-library production dependencies,
  pytest development dependency, Tkinter desktop UI.
- Existing raw source of truth: per-session `capture.csv` plus manifest/status.
- Existing verification from the last code change: `242 passed, 1 skipped`; the
  skipped test requires a real Windows CSV. Re-run gates after every code edit.
- The canonical `docs/` and `ops/` structure, autonomous work order, and
  escalation rules are now committed. The next task is `REANALYZE-001`.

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
- UI decoration is optional and non-character; the generated candidate is not
  loaded during capture and is not release-ready until compressed and rights-
  checked.

## Open evidence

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

## Resume command

```bash
cd /home/parumezatizu/Desktop/codex/PerfLens
sed -n '1,220p' docs/VISION.md
sed -n '1,320p' docs/ARCHITECTURE.md
sed -n '1,320p' docs/DECISIONS.md
sed -n '1,240p' ops/STATE.md
sed -n '1,260p' ops/BACKLOG.md
```
