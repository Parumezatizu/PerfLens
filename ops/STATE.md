# PerfLens State

Updated: 2026-09-08

## Current objective

Evolve the existing Windows-first PerfLens application into the local-first
platform described in `docs/VISION.md`, while retaining raw data and keeping
PresentMon behind collector/normalizer adapters.

## Current phase

Phase 2 is in progress. `PLAT-001` and `PLAT-002` are complete: source-neutral
domain contracts plus an immutable filesystem ArtifactStore and versioned Run
manifest are in place. The next executable task is `PLAT-003` in
`ops/BACKLOG.md`: add a disposable SQLite catalog for search without making it
the raw-data source of truth. UI design is documented, but UI code changes are
deliberately deferred until the read models stabilize.

## Baseline

- Last platform commit: `f14799c`.
- Previous platform contract commit: `19dddd4`.
- Existing v0.2 workflow: Windows process selection, bundled PresentMon,
  post-capture CSV normalization, deterministic analysis, session files, GUI,
  CLI, and manual AI handoff.
- Existing runtime: Python 3.12+, standard-library production dependencies,
  pytest development dependency, Tkinter desktop UI.
- Existing raw source of truth: per-session `capture.csv` plus manifest/status.
- Existing verification from the last code change: `215 passed, 1 skipped`; the
  skipped test requires a real Windows CSV. Re-run gates after every code edit.
- The canonical `docs/` and `ops/` structure, autonomous work order, and
  escalation rules are now committed. The next task remains `PLAT-001`.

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

## Resume command

```bash
cd /home/parumezatizu/Desktop/codex/PerfLens
sed -n '1,220p' docs/VISION.md
sed -n '1,320p' docs/ARCHITECTURE.md
sed -n '1,320p' docs/DECISIONS.md
sed -n '1,240p' ops/STATE.md
sed -n '1,260p' ops/BACKLOG.md
```
