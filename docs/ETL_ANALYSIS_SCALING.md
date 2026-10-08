# ETL analysis memory and scale audit

## Scope

This audit covers the offline analyzer after TraceProcessing has written its
Raw JSONL export. It is separate from game-time WPR/ETW collection overhead in
[`WPR_ETW_CPU_OVERHEAD.md`](WPR_ETW_CPU_OVERHEAD.md). The synthetic benchmark
and saved-export profiler never start WPR or ETW, and they do not alter their
input export.

## Current memory shape

`src/perflens/etl_analysis_core.py` parses each JSONL file a row at a time, but
the complete analysis is not streaming. `_build_timeline` retains normalized
CPU bins, schedule-in timestamps grouped by thread, timeline rows, I/O, hard
fault, DPC/ISR, and ready observations. The compact CLI/product path avoids
retaining the original ready-row mapping in each candidate, but still keeps a
compact tuple for each ready event with a usable next schedule-in. Candidate
correlation and several output summaries also retain event collections. Peak
memory therefore still grows with input row count on the direct analyzer path.

The product wrapper keeps its existing pre-scan limits: 16 MiB compressed per
file, 32 MiB expanded per file, 64 MiB expanded total, 25,000 total rows, and
256 KiB per line. The limits are applied before analysis and have not been
raised. The direct legacy CLI does not apply the product wrapper's row/byte
limits, so callers that use it on untrusted or very large exports still need
an external resource boundary.

## Reproducible medium synthetic profile

`tools/wpr_etl/benchmark_analysis_scale.py` creates a deterministic 10-second
synthetic Raw export with a configurable ready-thread burst. It runs either the
compact CLI path or the compatibility API, profiles analysis, all five output
writes, and the same streamed `events.csv` candidate count in both modes. It
reports process high-water RSS when available and hashes each output. Run each
mode in a fresh process for comparable process RSS:

```bash
timeout 30s prlimit --cpu=20:25 --as=1073741824 -- \
  .venv/bin/python tools/wpr_etl/benchmark_analysis_scale.py \
  --synthetic-ready-rows 30000 --mode compact --json-output /tmp/compact.json
timeout 30s prlimit --cpu=20:25 --as=1073741824 -- \
  .venv/bin/python tools/wpr_etl/benchmark_analysis_scale.py \
  --synthetic-ready-rows 30000 --mode legacy --json-output /tmp/legacy.json
```

`--json-output` creates a new file and refuses to overwrite one; use fresh
output names for each run. The saved-export mode rejects a system temporary
directory that resolves inside the read-only input export, and stores its
summary outside that directory.

On 2026-10-08 in the Linux development environment, both 30,000-row modes
completed within the 1 GiB address-space and 20-second CPU soft limits. The
compact path used 38,588,416 bytes peak RSS; the compatibility API used
59,691,008 bytes. That is 21,102,592 bytes (20.125 MiB) less peak RSS in this
specific ready-burst case. Their five output SHA-256 maps were identical and
each reported one candidate. Wall times were 0.773822 and 0.831345 seconds;
this single cProfile run is not evidence of a reliable speed difference.

The compact run's cProfile cumulative times were 0.562105 seconds in
`_build_timeline`, 0.050335 in `_feature_seeds_from_observations`, 0.007193 in
`_correlate`, and 0.135960 across `_write_csv`. These are overlapping
cumulative measurements, not additive phase durations. They show this
synthetic case spends most of its measured time in timeline construction and
output work; they do not establish the bottleneck for a large Windows export.
The generator streams rows and the profiler omits the temporary directory path
from its JSON output. Peak RSS is a whole-process high-water mark; output
hashing runs after the peak-RSS snapshot. On platforms without the Python
`resource` module, peak RSS is reported as unavailable.

## Saved large export result

The existing 175 MiB TraceProcessing export from the 10.97 GiB ETL was run
through the compact analyzer under a 3 GiB address-space cap, a 55-second CPU
soft limit (60-second hard limit), and a 90-second wall limit. The process hit
the CPU-time limit after 56.329 seconds with peak RSS 853,056 KiB; it did not
produce all five complete outputs. The attempt did not hit the memory cap, but
it also did not complete, so it proves neither full-export memory acceptance
nor output equivalence. No uncapped retry was performed. The source Raw export
and ETL remained unchanged.

## Resource-guard checks

Tests now exercise the production wrapper's default refusal boundaries with
synthetic inputs. An export above 25,000 rows is rejected with `row_limit`
before the analyzer is invoked. Three individually sub-32-MiB files whose
combined expanded size is just over 64 MiB are rejected with
`decompressed_total_limit`; each line stays below 256 KiB and total rows stay
below 25,000. Both are explicit bounded refusals rather than memory failures.
The 30,000-ready-row direct CLI run above demonstrates a medium synthetic
success under external limits; it does not relax the product wrapper's safe
defaults.

## Next design and validation boundary

The current compact path is a local retention reduction, not a bounded-memory
solution for arbitrary exports. A larger redesign should first externalize the
schedule lookup and time ordering (for example, a private SQLite scratch index
with a stable source ordinal), then stream or page timeline and correlation
windows. It must preserve timestamp units, stable tie ordering, candidate
boundaries, all five CSV outputs, and the public `Candidate.correlated_ready`
compatibility API. Scratch ownership, cancellation, disk-space exhaustion,
cleanup, and resource limits need explicit tests before large saved exports are
replayed. The 175 MiB export remains unverified until all outputs complete and
match the established semantics under a reviewed resource budget.
