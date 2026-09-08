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

## Reproducible CSV-path benchmark

`tools/benchmark_pipeline.py` generates a deterministic PresentMon-compatible
CSV and reports synthetic CSV generation, `CsvReader.read` (including file
I/O), and `AnalysisPipeline.run` as separate timings. The peak memory field is
the combined Python allocation peak from `tracemalloc` during CSV read and
analysis; it is not process RSS, native allocation, or a stage-specific peak.
The JSON omits the source path and records Python, platform, CPU count, row
counts, skipped rows, and analysis sanity values.

Commands:

```bash
python tools/benchmark_pipeline.py --rows 100000
python tools/benchmark_pipeline.py --rows 1000000 --output benchmark.json
```

One local reference run on 2026-09-08 (Linux 6.14, CPython 3.12.3, 12 CPUs)
reported:

| Rows | CSV read | Analysis | Total | Peak `tracemalloc` |
| ---: | ---: | ---: | ---: | ---: |
| 100,000 | 5.85 s | 0.39 s | 6.38 s | 27.1 MiB |
| 1,000,000 | 62.35 s | 3.84 s | 67.65 s | 272.6 MiB |

These values are a reproducible baseline, not a machine-independent promise.
The first result shows that the current CSV reader dominates this workload;
columnar/streaming normalization remains a future optimization. Do not run the
1M case as part of the normal pytest gate.

## Initial targets

- Deterministic analysis: same raw artifact, engine version, and configuration
  produce the same derived values.
- Prompt export: remain bounded at the configured prompt limit regardless of
  capture length.
- Raw storage: copy and digest raw artifacts without loading the whole file
  into memory.
- Normalization: use the recorded 100k/1M baseline before setting a release
  throughput target.
- Memory: add a bounded/columnar normalized representation before promising
  support for multi-million-row captures.
- UI: keep capture and post-capture analysis off the Tkinter event loop.

Any target that affects user-visible limits must be added here with a benchmark
and a regression test, rather than inferred from a single machine.
