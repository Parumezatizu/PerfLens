# WPR ETL analysis

This project extracts Windows ETW data with Microsoft's TraceProcessing API,
then produces a normalized 5 ms timeline, correlated stutter candidates, and a
Markdown report. It does not change the input ETL. The ETL is opened read-only;
the Windows launcher compares its size and last-write time before and after
each extraction.

## Requirements

- Ubuntu/Linux with Python 3.12+ and OpenSSH `ssh`/`scp`.
- A .NET 8 SDK on Ubuntu, supplied with `--dotnet` or available as `dotnet`.
- SSH access to the Windows 11 account that owns the ETL.
- .NET 8 runtime on Windows.
- Microsoft NuGet package `Microsoft.Windows.EventTracing.Processing.All`
  1.12.10. The extractor runs on Windows because the ETL uses Windows ETW
records.

The PerfLens capture pipeline also uses this extractor as its post-capture ETW
normalizer. For a local product build, run
`tools/wpr_etl/windows/publish-extractor.sh` with a .NET 8 SDK on the build
machine. It publishes a self-contained `win-x64` executable to the ignored
`tools/wpr_etl/windows/publish/win-x64/` path, which is also the development
adapter's lookup path; the PerfLens target PC needs neither the SDK nor runtime
for that self-contained build. This staged executable is not source-controlled
and is not included in a Windows package by default. Package inclusion requires
`PERFLENS_INCLUDE_TRACEPROCESSING=1` at build time. The NuGet package links to
[Microsoft's TraceProcessing license terms](https://aka.ms/TraceProcessingLicense);
review the requirements for the intended distribution before bundling it.
When the extractor is absent or not included, WPR collection and immutable ETL
retention continue, while normalization is explicitly `extractor_unavailable`.

Microsoft describes the processing model and supported data sources in the
[TraceProcessing tutorial](https://learn.microsoft.com/en-us/windows/apps/trace-processing/tutorial),
[quickstart](https://learn.microsoft.com/en-us/windows/apps/trace-processing/quickstart),
and [streaming guide](https://learn.microsoft.com/en-us/windows/apps/trace-processing/streaming).

## Run

Collect Windows tool/version and ETL metadata without opening the ETL:

```sh
python3 tools/wpr_etl/run_analysis.py \
  --host user@windows-host \
  --trace-path 'C:\path\to\capture.etl' \
  --inventory-only \
  --output-dir artifacts/wpr_etl/inventory
```

Extract and analyze the trace:

```sh
python3 tools/wpr_etl/run_analysis.py \
  --host user@windows-host \
  --trace-path 'C:\path\to\capture.etl' \
  --dotnet /path/to/dotnet \
  --output-dir artifacts/wpr_etl/run-name
```

The Windows process runs at reduced/background priority. Defaults allow paging
and set an emergency guard of 22 GiB extractor private memory, 2 GiB available
physical RAM, and 4 GiB available commit/pagefile. Preflight requires 6 GiB
available physical RAM and 24 GiB available commit/pagefile. Adjust these with
the corresponding `--*-gb` flags only when the host's current headroom supports
them. On a guard stop, only that run's partial raw directory is removed; logs
are kept. The ETL is never deleted, rewritten, or copied over.

## Re-analyze an existing raw export

Raw exports can be analyzed repeatedly without reconnecting to Windows:

```sh
python3 tools/wpr_etl/analyze.py \
  --raw-dir artifacts/wpr_etl/run-name/raw_export \
  --output-dir artifacts/wpr_etl/run-name/reanalysis
```

The analyzer reads only the raw export and refuses an output directory inside
it. It uses Python's standard library and writes:

To omit candidate clusters in the first and last 10 seconds relative to the ETL
time origin and final valid event, add `--exclude-edge-seconds 10`. The
candidate must fit fully inside the remaining interval; rates use that trimmed
duration. Add `--require-cpu-bin-context` to intersect this interval with
contiguous system CPU bins meeting the analyzer's 80% coverage threshold and
keep only candidates whose full ±250 ms correlation window is covered by those
bins. With this option, rates use the total candidate-start exposure with the
full ±250 ms CPU context available; each candidate's full interval is checked
separately. `timeline.csv` contains
CPU bins that overlap the resulting interval, while `event_windows.csv` retains
the full available trace context around each retained event. The raw export is
never changed.

- `timeline.csv`: normalized 5 ms CPU, per-thread, ready, disk, hard-fault,
  DPC/ISR, and available memory-list measurements.
- `events.csv`: candidate interval, severity, evidence, confidence, and cause
  classification. Mixed causes are retained as `mixed:A+B`.
- `event_windows.csv`: time-aligned measurements from 250 ms before through
  250 ms after every candidate.
- `cause_summary.csv`: counts, rates, duration percentiles, exclusive
  categories, and fractional cause presence by severity.
- `report.md`: event totals, cause proportions, data availability, and
  interpretation limits.
- `raw_export/`: compressed JSONL exports and extraction metadata from
  TraceProcessing.

PresentMon was not captured with this ETL. The report therefore calls these
ETW-derived stall/stutter candidates, not confirmed frame-time stutters. Ready
latency is estimated from ready events to a later schedule-in; symbols are not
downloaded or resolved. Providers or stacks not recorded in the ETL cannot be
recovered during analysis.
