# Changelog

## Unreleased

- Added the platform vision and the Collection → Raw Storage → Normalization
  → Analysis → Comparison → Visualization → Automation pipeline.
- Added persistent operations records under `ops/` for state, backlog,
  blockers, escalation, and autonomous work order.
- Added quality and performance gate documents under `docs/`.
- Recorded the source-neutral domain, local-first storage, technology, timebase,
  remote boundary, and deterministic-AI decisions.
- Added additive source-neutral domain models, pipeline ports, legacy mappings,
  validation, and contract tests in commit `19dddd4`.
- Added immutable filesystem ArtifactStore and versioned Run manifest with
  raw-byte SHA-256/size revalidation in commit `f14799c`.
- Added a disposable SQLite metadata catalog for Run/Artifact/Environment/
  Machine search and rebuild, with schema rejection, transactional updates,
  and no raw bytes in the database in commit `ba22abd`.
- Added UI state/visual design documentation and a non-character generated
  background candidate; it is not loaded at runtime yet.
- The next executable task is `ANALYSIS-002`: expose versioned metric
  definitions and evidence-backed `DerivedMetric`/`Event` read models.
