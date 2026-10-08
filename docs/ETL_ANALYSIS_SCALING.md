# ETL analysis memory and scale audit

## Scope

This audit covers offline analysis after TraceProcessing has written a Raw
JSONL export. It is separate from game-time WPR/ETW collection overhead in
[`WPR_ETW_CPU_OVERHEAD.md`](WPR_ETW_CPU_OVERHEAD.md). The profiler and saved
export replays do not start WPR or ETW, and do not alter their input.

## Current memory and scratch behavior

The compact CLI/product analysis path stores target schedule starts, ready
observations, and compact DPC/ISR intervals in a private temporary SQLite
database. It computes ready-to-next-schedule latency and candidate-window DPC
summaries from that scratch store. The compatibility `analyze()` API continues
to retain the full `Candidate.correlated_ready` and `Candidate.correlated_dpc`
detail rows. Existing output CSV schemas and result APIs are unchanged.

The compact path streams DPC hitch seeds from an indexed scratch query while
clustering. It retains each candidate's feature-note runs and distinct DPC
evidence details instead of one Python `Seed` object per hitch. This preserves
the legacy CLI output, including repeated feature notes. The compatibility
`analyze()` route still retains full DPC and ready detail rows.

This reduces Python object retention; it does not make full analysis streaming
or bound memory independently of input size. Normalized CPU bins, per-bin
target-thread maps, the final timeline, I/O rows, hard-fault rows, memory
snapshots, candidates, unique candidate evidence details, and output text still
grow with input or result size. Other event classes also retain row-sized
collections. The direct CLI does not apply the product wrapper's row/byte
limits.

Scratch preflight checks available space in the system temporary directory.
The current SQLite page budget is based on eight times the Raw directory's
direct-file size, with a 64 MiB floor and 1 GiB ceiling; the budget is divided
between the main and temporary SQLite databases, with 4 MiB cache allowances
for each. This is a SQLite page limit, not an OS filesystem quota or a disk
reservation, so other concurrent writers can still consume free space. Normal
exceptions and cancellation close the database and remove the private
directory. A hard process kill or CPU-limit signal can bypass Python cleanup;
the interrupted-run scratch directory must then be identified and removed
after confirming its owner process has exited.

The product wrapper's existing pre-scan limits remain unchanged: 16 MiB
compressed per file, 32 MiB expanded per file, 64 MiB expanded total, 25,000
total rows, and 256 KiB per line. Tests continue to verify explicit
`resource_rejected` outcomes above those limits.

## Reproducible synthetic profiles

`tools/wpr_etl/benchmark_analysis_scale.py` generates a deterministic 10-second
Raw export and runs either the compact CLI path or compatibility API. The
`--synthetic-dpc-hitch-every` option varies how many DPC rows cross the 2 ms
candidate-seed threshold. The benchmark measures analysis, all five output
writes, and the same streamed `events.csv` row count, then reports process CPU
time, wall time, peak RSS, and SHA-256 hashes. Run each mode in a fresh process:

```bash
timeout 40s prlimit --cpu=30:35 --as=1073741824 -- \
  .venv/bin/python tools/wpr_etl/benchmark_analysis_scale.py \
  --synthetic-ready-rows 30000 --synthetic-dpc-rows 30000 \
  --synthetic-dpc-hitch-every 1 --mode compact --json-output /tmp/compact.json
timeout 40s prlimit --cpu=30:35 --as=1073741824 -- \
  .venv/bin/python tools/wpr_etl/benchmark_analysis_scale.py \
  --synthetic-ready-rows 30000 --synthetic-dpc-rows 30000 \
  --synthetic-dpc-hitch-every 1 --mode legacy --json-output /tmp/legacy.json
```

On 2026-10-08 in the Linux development environment, both modes completed under
those limits with 30,000 DPC rows, all meeting the 2 ms threshold, and 90
candidates. Compact peak RSS was 42,049,536 bytes; compatibility peak RSS was
94,339,072 bytes, a reduction of 52,289,536 bytes (49.87 MiB). The five output
SHA-256 values matched exactly. Compact process CPU time was 2.410 seconds
versus 2.275 seconds for the compatibility path. A second profile with one
2.5 ms DPC hitch per 50 rows produced 10 candidates, reduced peak RSS by
42,704,896 bytes (40.73 MiB), and also matched all five output hashes. These
profiles show lower memory use for these inputs with additional SQLite work;
they do not establish a general speed or memory ratio.

The synthetic cases exercise both candidate overlap and dense DPC seed
clustering. Their fixed data shape is not a substitute for a large real
export. Output hashing runs after the peak-RSS snapshot. On platforms without
Python's `resource` module, peak RSS is reported as unavailable.

## Saved large export

The saved input is a 175 MiB Raw export from a 10.97 GiB ETL. Earlier bounded
attempts with the pre-DPC-compaction code did not complete; a 1.5 GiB
address-space probe reached `_build_timeline` while reading DPC/ISR input and
raised `MemoryError` near the address-space limit. That run predates the
current compact DPC storage and does not prove that the current code fails at
the same point.

An earlier full replay, before DPC hitch seeds were externalized, used the
compact ready/schedule/DPC-row store with a 1.5 GiB address-space cap,
480-second CPU soft limit (520-second hard limit), and 720-second wall limit.
It completed in 269.709 seconds wall time and 269.498 seconds process CPU time,
with peak RSS 430,743,552 bytes (about 410.7 MiB) and 431 candidates. Those
resource numbers do not describe the later DPC-seed implementation.

A subsequent bounded replay with DPC hitch seeds streamed from SQLite
completed with 431 candidates. A replay of the final reviewed code, including
the negative-relative-time correction below, completed in 115.76 seconds wall
time and 115.68 seconds process CPU time, with peak RSS 419,532 KiB (about
409.7 MiB). It used an address-space cap of 1.5 GiB, CPU limits of 480/520
seconds, a 720-second wall limit, and low process/I/O priority. Its four CSV
files matched the existing saved outputs byte-for-byte. The `report.md`
differed because the saved report predates text and coverage fields already
present in the committed analyzer before this change; the difference is not
evidence of a DPC-compaction output change. The report also records one
invalid DPC/ISR fragment ignored by existing input validation and explains
that this ETL has no paired PresentMon frame data. The source Raw and existing
outputs still match their pre-run SHA-256 manifest.

Independent review found that the old clusterer initializes its gap boundary
to -1, while the streamed clusterer initially used the first seed's actual
stop. For accepted negative ETL-relative timestamps this can change grouping.
The compact path now preserves the legacy boundary while reporting actual
candidate bounds, and a Raw-level regression test compares all five outputs
for a negative ready interval followed by a positive DPC event. That fixture
passes byte-for-byte. The final reviewed code also completed the 175 MiB
replay after this correction. The four historical CSVs match; the historical
report file is from an older report format, so byte-for-byte parity across all
five artifacts is not claimed against that stale saved report. Current-code
resource use is measured above; these results are for this single trace, not a
general maximum.

Do not infer game-time capture overhead from these offline measurements. No
game, WPR capture, live ETW query, or existing ETW session was started or
changed.

## Next validation

Repeat the saved export replay with the final reviewed code and explicit CPU,
wall, address-space, and scratch budgets, recording process time and peak RSS.
Compare the CSV outputs with the established compatibility outputs and inspect
the known report-format drift separately. If the run stops earlier, instrument
stage boundaries and reduce the measured bottleneck without relaxing evidence
or product resource limits. Keep `Candidate.correlated_ready` and
`Candidate.correlated_dpc` intact on the compatibility path, preserve Raw
bytes, and report extraction/analysis cost separately from game-time
collection. The tested compact path still has input/result-proportional Python
collections and is not an arbitrary-input memory bound.
