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

## PERF-002 profile boundary

A separate untraced 100,000-row run on the same Linux/CPython 3.12 environment
measured approximately 0.997 s for `CsvReader.read` and 0.202 s for
`AnalysisPipeline.run`. A `cProfile` run of the reader made about 11.2 million
function calls; the largest cumulative areas were the per-row `_validated_metric`
calls, `FrameSample.__post_init__`, `_missing`, CSV row iteration, and numeric
conversion. The traced benchmark timings above intentionally should not be
treated as equivalent to uninstrumented throughput.

The profile was reproduced from the repository root with this command. The
temporary fixture is 100,000 rows, and the profiled interval contains only
`CsvReader.read`; synthetic generation and module import are outside it.

```bash
python - <<'PY'
import cProfile
import pstats
import tempfile
from pathlib import Path

from perflens import CsvReader
from tools.benchmark_pipeline import write_synthetic_csv

with tempfile.TemporaryDirectory(prefix="perflens-profile-") as directory:
    path = Path(directory) / "capture.csv"
    write_synthetic_csv(path, 100_000)
    profile = cProfile.Profile()
    profile.runcall(CsvReader().read, path)
    pstats.Stats(profile).strip_dirs().sort_stats("cumulative").print_stats(20)
PY
```

The first optimization boundary is therefore an internal row-processing change
that preserves the public `CsvReader.read`/`read_stream` contract and exact
quality behavior. An indexed CSV-row representation or equivalent reduction
of repeated dictionary lookups is a candidate. Any such change must retain
legacy and v2 column aliases, missing/invalid telemetry handling, skipped-row
and issue counts, PID/swap-chain validation, unit/timebase detection, and
deterministic `FrameSample` output. It must not bypass the model's public
validation, rewrite Raw data, or move collector-specific fields into Analysis.

Streaming or columnar storage, lazy samples, and removal of validation are
outside this boundary because they change memory/ownership or error semantics.
They require a separate contract decision and representative Windows data.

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
