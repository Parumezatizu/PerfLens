# PerfLens Backlog

Priority uses `P0` for the next executable task, `P1` for the next layer, and
`P2` for later platform work. Keep one task marked `READY` as the autonomous
starting point when no human decision is required.

## P0

- `PLAT-001` **READY** — Add source-neutral Phase 1 domain models and ports
  (`Run`, `Environment`, `Machine`, `Artifact`, `Sample`, `Event`,
  `DerivedMetric`) with compatibility mappings for the existing session,
  `CaptureData`, and `AnalysisResult`. Keep the write set small and add mapping
  tests.
- `WIN-001` **BLOCKED** — Run the real Windows PresentMon capture and execute
  `tests/test_real_capture.py` with `PERFLENS_REAL_CSV`.
- `PKG-001` **BLOCKED** — Build and smoke-test the Windows installer on a clean
  machine, then verify signature, DLL dependencies, notices, and SBOM.

## P1

- `PLAT-002` — Add filesystem `ArtifactStore` and versioned Run manifest while
  preserving v0 session directories.
- `PLAT-003` — Add SQLite rebuildable catalog for Run/Artifact/Environment/
  Machine search; keep raw files authoritative.
- `ANALYSIS-001` — Expose versioned metric definitions and evidence-backed
  `DerivedMetric`/`Event` read models.
- `COMPARE-001` — Implement same-machine A/B comparison with compatibility
  checks and explicit missing-data warnings.
- `VIZ-001` — Add read-model-based session browser and frame-time charts.

## P2

- `SRC-001` — Add HWiNFO import normalizer after format and redistribution
  review.
- `SRC-002` — Add ETW adapter behind Windows-specific boundaries.
- `SRC-003` — Add Linux collector/fixture path.
- `AUTO-001` — Add repeatable capture presets, safe exports, and local rules.
- `REMOTE-001` — Design optional Windows Collector to Linux service upload.

When a task is completed, move it to the completed section with the commit
hash and add the next task to `READY`.

## Completed

- `FOUNDATION-001` — v0.2 Windows capture, bundled PresentMon, session storage,
  deterministic CSV analysis, AI handoff, and packaging definitions.
- `ANALYSIS-001` — PresentMon CSV quality-aware normalization and compatibility
  tests, commit `f313c2c`.
- `DOCS-001` — Platform architecture proposal and autonomous project records,
  current work in progress.
