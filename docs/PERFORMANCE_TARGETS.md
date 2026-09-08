# Performance Targets

These are engineering targets, not claims of current compliance. Measurements
must record hardware, Python version, dataset shape, and whether CSV I/O is
included.

## Current baseline

The last analysis benchmark used in-memory synthetic `FrameSample` objects:

- 100,000 samples: about 1.43 seconds and 61.8 MiB cumulative peak RSS;
- 1,000,000 samples: about 14.31 seconds and 434.6 MiB cumulative peak RSS.

The benchmark excludes CSV reading and session-disk writes. The current model
retains normalized samples in memory, so this is not a constant-memory claim.

## Initial targets

- Deterministic analysis: same raw artifact, engine version, and configuration
  produce the same derived values.
- Prompt export: remain bounded at the configured prompt limit regardless of
  capture length.
- Raw storage: copy and digest raw artifacts without loading the whole file
  into memory.
- Normalization: establish a measured baseline for 100k and 1M row CSVs before
  setting a release throughput target.
- Memory: add a bounded/columnar normalized representation before promising
  support for multi-million-row captures.
- UI: keep capture and post-capture analysis off the Tkinter event loop.

Any target that affects user-visible limits must be added here with a benchmark
and a regression test, rather than inferred from a single machine.
