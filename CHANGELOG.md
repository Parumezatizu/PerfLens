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
- Added immutable versioned metric definitions and a source-neutral
  `NormalizedDataset` → `AnalysisReport` engine with evidence-backed derived
  metrics, stutter events, and explicit missing-quality limitations in commit
  `1e567a2`.
- Added a PresentMon stream normalizer that maps Raw Artifacts to canonical
  Samples, provenance, grouped quality flags, and a bounded normalization
  quality Event without rewriting raw bytes in commit `8d1e97c`.
- Added a read-only reanalysis service that loads Run manifests, validates
  Environment and evidence provenance, and connects normalization to the
  deterministic AnalysisReport without writing Raw Storage in commit
  `1489651`.
- Added UI state/visual design documentation and a non-character generated
  background candidate; it is not loaded at runtime yet.
- The next executable task is `IMPORT-001`: bridge legacy v0 sessions into the
  new Run/Artifact manifest without changing legacy raw files.
