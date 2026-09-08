# PerfLens State

Updated: 2026-09-08

## Current objective

Evolve the existing Windows-first PerfLens application into the local-first
platform described in `docs/VISION.md`, while retaining raw data and keeping
PresentMon behind collector/normalizer adapters.

## Current phase

Phase 1 design is documented. The current executable task is `PLAT-001` in
`ops/BACKLOG.md`: introduce small source-neutral domain models and ports with
compatibility mappings. Large storage, UI, network, and collector additions
are intentionally later phases.

## Baseline

- Last code commit: `f313c2c`.
- Last architecture/operations commit: `8442c0c`.
- Existing v0.2 workflow: Windows process selection, bundled PresentMon,
  post-capture CSV normalization, deterministic analysis, session files, GUI,
  CLI, and manual AI handoff.
- Existing runtime: Python 3.12+, standard-library production dependencies,
  pytest development dependency, Tkinter desktop UI.
- Existing raw source of truth: per-session `capture.csv` plus manifest/status.
- Existing verification from the last code change: `196 passed, 1 skipped`; the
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

## Open evidence

- Windows real-game CSV and installer smoke test are unavailable in this Linux
  workspace; see `ops/BLOCKED.md`.
- HWiNFO, ETW, hardware telemetry, Linux source formats, and server deployment
  are design targets, not implemented adapters.

## Resume command

```bash
cd /home/parumezatizu/Desktop/codex/PerfLens
sed -n '1,220p' docs/VISION.md
sed -n '1,320p' docs/ARCHITECTURE.md
sed -n '1,320p' docs/DECISIONS.md
sed -n '1,240p' ops/STATE.md
sed -n '1,260p' ops/BACKLOG.md
```
