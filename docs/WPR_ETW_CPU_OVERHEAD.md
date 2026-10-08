# WPR/ETW collection overhead audit

## Purpose and boundary

This audit supports approved GitHub Issue #12. It separates the CPU and memory
cost of collecting a trace while a workload runs from stopping WPR and from
the later TraceProcessing/export analysis. Issue #17 covers the offline
ETL/export memory work; results from that work cannot stand in for game-time
WPR overhead.

The present phase is read-only inspection, saved-evidence review, and benchmark
preparation. It does not launch a game, start or stop WPR, add or change a
provider, query or alter an existing ETW session, or change a security setting.
The active P0 investigation remains the highest-priority task. Existing
DWM/RSX/vendor sessions remain untouched. A new real-game plus WPR run requires
the user's separate, explicit approval after the target and conditions are
specified.

## Why `wpr.exe` CPU time is not the complete collection cost

ETW has work in several places: provider code writes events on the threads
that generate them; ETW reserves and copies event data into processor buffers;
the logger manages and flushes those buffers; controllers start and stop the
session; and real-time consumers process delivered events. The measured
`wpr.exe` process is therefore only one part of the work. Kernel/provider work
can appear in the workload, `System`, privileged CPU, DPC/ISR, or other
processes. Stopping and exporting the in-memory trace also incurs work outside
the gameplay window. Microsoft's [ETW overview](https://learn.microsoft.com/en-us/windows/win32/etw/about-event-tracing)
describes provider, controller, and consumer roles. Its [WPR session guidance](https://learn.microsoft.com/en-us/windows-hardware/test/wpt/sessions)
says ETW writes into the buffer assigned to the processor running the event
thread, copies event headers and payloads, and flushes filled buffers to a file
or real-time consumer.

`EventsLost`, `LogBuffersLost`, and `RealTimeBuffersLost` are session counters.
They say that data was lost at that session boundary; they do not identify the
provider or event that caused the loss. This audit keeps WPR, PresentMon, and
any independent ETL loss results separate and does not infer provider-level
causality from those totals. See the session fields in
[EVENT_TRACE_PROPERTIES](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/ns-evntrace-event_trace_properties).

## Current profile and machine facts

The checked-in [`StutterLight.wprp`](../src/perflens/components/wpr/StutterLight.wprp)
uses a 256 KiB buffer size and 128 buffers (32 MiB configured), circular
Memory logging, and the `CpuConfig`, `ProcessThread`, `SampledProfile`,
`DiskIO`, `DiskIOInit`, `HardFaults`, `DPC`, and `Interrupt` system keywords. It
does not enable CSwitch, ReadyThread, or stack walking. The XML does not set a
sampling interval. A read-only snapshot of the Windows host reported the
effective profile interval as 10,000 × 100 ns (1 ms) at that time; this is a
host snapshot, not a durable setting or a guarantee for later runs.

The host snapshot reported an AMD Ryzen 5 5500X3D with 6 physical cores and 12
logical processors. On this 6-core/12-thread system, one fully busy logical
processor is 100% in that processor's time-based counter, or about 8.33
percentage points of the aggregate logical-processor average. This is a
logical CPU-time equivalence, not a claim that SMT threads have equal physical
core throughput. Microsoft documents that process CPU can exceed 100% because
it sums threads across processors and that `_Total` averages the processors in
[its performance counter collection guide](https://learn.microsoft.com/en-us/windows/win32/perfctrs/collecting-performance-data).

Microsoft says 256–1024 KiB buffers can reduce CPU overhead only in rare,
extremely high-throughput diagnostic traces, while 256 KiB and larger buffers
should be reserved for diagnostic testing rather than production tracing. Its
guidance also says most traces should use 64 KiB or less and that circular
buffer count, rather than buffer size, controls reserved session memory
([EVENT_TRACE_PROPERTIES buffer guidance](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/ns-evntrace-event_trace_properties)).
WPR separately recommends 64 KiB or 128 KiB as a minimum for write efficiency
and loss prevention
([WPR buffer size](https://learn.microsoft.com/en-us/windows-hardware/test/wpt/sessions)).
These context-dependent recommendations are not a direct verdict for this
profile. The current 256 KiB × 128 setting cannot be declared efficient from
its size alone; lowering buffer size may reduce reserved memory while changing
turnover and loss. Provider/sample rates, buffer count, loss, and CPU must be
evaluated together using the actual event stream. The profile remains
unchanged during this audit.

## Existing saved evidence

Previously saved evidence in `ops/STATE.md` includes:

- A 4.843-second synthetic D3D11/DXGI capture: WPR saved a 16 MiB ETL, measured
  32 MiB of live WPR buffers, and reported zero WPR event/buffer loss. The
  capture-start call took about 1.066 s; WPR stop plus post-processing took
  about 4.404 s. Those calls include orchestration and analysis and must not be
  counted as steady-state gameplay CPU.
- In that run, an existing 200 ms process sampler observed PresentMon at
  0.0312 CPU seconds over a 3.666-second window (0.853% of one logical CPU)
  and the synthetic workload at 0.1875 CPU seconds. PerfLens was below the
  sampler's CPU-time resolution. It did not isolate WPR or kernel/provider
  cost and was not a game benchmark.
- An 8.7-second synthetic WPR run saved 16 MiB, reported 32 MiB of live WPR
  buffers, extracted 61,114 events, and showed zero WPR loss. A separate
  eight-second idle comparison measured system busy at 8.56% without WPR and
  8.89% with WPR (+0.33 percentage points); that difference was within
  background/noise uncertainty and cannot be attributed to WPR.
- An earlier idle PresentMon-only sample observed about 0.1953% of one logical
  CPU and 6.9–7.2 MiB RSS. These idle results do not quantify loaded-game
  overhead.

No saved evidence measures the three requested conditions on a real game, the
per-logical-CPU distribution under that workload, or the CPU time of kernel
providers and DPC/ISR as separate causal components. No numerical WPR game-time
overhead or performance pass is claimed.

## Measurement design

The three conditions use one fixed scene and identical game settings:

1. `measurement_off`: PerfLens, PresentMon, and WPR recording are off.
2. `presentmon_only`: PerfLens/PresentMon collection is on; WPR is off.
3. `presentmon_wpr`: the same PresentMon collection plus the existing
   StutterLight WPR profile.

The user must identify the game, a repeatable scene/route or built-in
benchmark, its render API and display mode, and any anti-cheat restrictions
before the real-game phase can be approved. The initial proposed window is 60
seconds per run with at least three paired repeats. Run order should rotate
across the three conditions to reduce warm-up and time-order bias. Use the same
warm-up, scene boundary, resolution, graphics settings, power mode, frame cap,
and background-app policy. Record OS/build, CPU topology, GPU/driver, game
version, display mode, and exact capture tool versions.

Start the sampler only after the condition is configured and the same fixed
scene is ready to begin. Press Enter at the prompt and start the scene
immediately; at that boundary the sampler takes a query-only PDH baseline and a
process CPU baseline. The first rate-counter value is formatted only after a
second PDH collection. The sampler targets fixed offsets from the start and
adds a final sample when the remainder is at least one second. A shorter tail
is spread across the requested window so no planned PDH rate interval is under
one second. It records monotonic timestamps immediately before each PDH query
and duration-weights CPU averages using those actual intervals. The process
baseline timestamp is taken after its snapshot. The aggregator reports
coverage shortfall/overrun and labels a window within one second as within
tolerance, rather than claiming exact coverage. Process CPU deltas include the
start baseline and report their observed wall span. The sampler allows at most
16 supplied PIDs plus
itself, records unavailable PID samples instead of silently dropping them,
and rejects topologies above 64 logical processors. Mark the scene/capture
start and stop in the run notes.
Measure WPR start, WPR stop/flush, and TraceProcessing as separate intervals;
do not combine their CPU time with the steady gameplay window. The 1-second
sampler cannot resolve sub-second spikes, so frame-time data and any approved
higher-resolution diagnostic must be evaluated separately. Record the
sampler's own process CPU/RSS/private bytes to expose observer overhead.

The `measurement_off` condition cannot have a PresentMon CSV without becoming
an instrumented condition. Use a game-native benchmark/frame-time export only
if its frame-time semantics are comparable and verified. If there is no such
source, report OFF-condition frame-time metrics as unavailable; do not use a
PresentMon or ETW capture as a hidden observer in the OFF condition. PerfLens'
existing `CsvReader` and `AnalysisPipeline` calculate p99 and 1% Low for each
supplied CSV. The aggregator reports the metrics per run but requires a human
review of the source semantics before comparing them.

## Metrics and interpretation

For each run, report:

- The active logical CPU count and each logical processor's mean, duration-
  weighted p95, maximum interval `% Processor Time`, and count/longest run of
  samples at or above 99%. This surfaces a single saturated CPU that `_Total`
  can hide.
- System CPU busy as the average of per-logical-processor `% Processor Time`,
  and logical-CPU equivalents as `sum(per-CPU busy percent) / 100`. Compare
  paired differences for OFF → PresentMon and PresentMon → PresentMon+WPR.
- Per-logical-processor `% Privileged Time`, `% DPC Time`, and
  `% Interrupt Time`, plus `System` processor queue length and context switches
  per second. DPC/ISR are included in privileged time; do not add them again.
  These counters show where CPU time was observed, not which provider caused
  it.
- Process CPU time and memory for the game, PerfLens, PresentMon, WPR, and
  TraceProcessing where their process lifetimes permit it. Use PID plus
  creation time to avoid PID reuse. Calculate process core-equivalent as
  `(delta user CPU seconds + delta kernel CPU seconds) / observed wall seconds`.
  A 1-second polling sampler can miss short-lived `wpr.exe` start/stop
  processes; obtain those exact CPU times from their owning wrapper or report
  them unavailable. Never infer that WPR's process CPU is total ETW cost.
- System Available Bytes, Committed Bytes / Commit Limit, nonpaged and paged
  pool, and selected processes' working set/private bytes. ETW's configured
  buffer allocation and actual `EventsLost` / buffer-loss counters are separate
  fields. Do not equate working set, private bytes, system commit, and ETW
  buffer reservation.
- Per-run frame count, average FPS, p99 frame time, and 1% Low where a
  semantically valid frame-time source exists; record source, dropped/invalid
  rows, and capture interval. Also record each WPR/PresentMon session's before
  and after loss counters when available. Session loss is not provider/event
  attribution.

A paired increase of 1.0 or more logical-CPU equivalents is a major
investigation/fail signal, whether spread across CPUs or concentrated on one.
The summary retains every pair's OFF-to-PresentMon and PresentMon-to-WPR deltas,
per-pair threshold flags, medians, maxima, and whether any pair crosses the
threshold; a low median cannot hide one adverse run.
Repeated local saturation, or a reproducible decline in 1% Low / increase in
p99 frame time, is also a serious adverse result. A single 99% one-second
sample is a spike marker, not by itself a persistent-saturation verdict.
Interpret changes across repeated runs with their run-order and background
variation; do not assign causality from a before/after system-counter delta
alone. Any profile or provider change requires separate review and must retain
the required pre-stutter evidence and loss quality.

## Prepared tools

`tools/windows_e2e/sample_capture_overhead.ps1` is a read-only observer. It
uses one persistent PDH query with English counter names, samples the above
system/per-CPU metrics, samples only explicitly supplied process IDs plus the
sampler itself, buffers samples in memory, and writes JSON only after the
window. It checks output-path existence and write access before asking the
operator to start the timed window, then creates the final file with
`CreateNew` to reject a concurrent-path race. Process counter polling is
bounded to 16 supplied PIDs; the requested set and per-sample missing
observations are preserved. It never invokes WPR, starts/stops ETW, queries
logger state, or changes system settings. PDH collection timestamps are at
least 0.9 seconds apart to prevent a catch-up burst; the nominal plan remains
one second, and Windows timer jitter can make an observed interval slightly
shorter or longer. The aggregator allows a sample to arrive up to 50 ms before
its planned offset, still requires monotonic intervals to match timestamps and
remain above the burst floor, and reports actual coverage/readiness. If
collection or process polling falls behind, later samples may run late and the
measured overrun is retained. CPU summaries use actual monotonic intervals.
PDH/PID-query cost and sub-second blind spots remain limitations to measure.
It currently maps one Windows processor group, up to 64 logical processors.
Reported process memory values are maxima among the samples, not instantaneous
peaks.

`tools/benchmark_capture_overhead.py` validates and summarizes saved sampler
JSON. It detects a one-logical-CPU-equivalent signal, local high-utilization
runs, per-condition medians, and paired system CPU deltas. It can analyze
frame-time CSVs through the existing PerfLens parser. It never starts a capture
and never makes a pass/fail decision. It reports missing evidence explicitly
and excludes input file paths from its JSON result.

Example after a future approved capture (not a command to run now):

```powershell
.\tools\windows_e2e\sample_capture_overhead.ps1 `
  -Condition presentmon_wpr -PairId scene-a -Replicate 1 -RunOrder 3 `
  -DurationSeconds 60 -SampleIntervalMilliseconds 1000 `
  -ProcessId 1234,2345 -OutputFile .\results\scene-a-r1-wpr.json
```

```bash
.venv/bin/python tools/benchmark_capture_overhead.py \
  --input run-off.json --input run-presentmon.json --input run-wpr.json \
  --frame-csv scene-a:1:presentmon_wpr=frames-wpr.csv --output summary.json
```

`--frame-csv` keys include the condition because one PresentMon capture cannot
stand in for the OFF or another condition. A CSV may be mapped to only one run.
The analyzer reports timestamps and frame-time semantics but uses every
accepted row in that file; it does not crop to or prove alignment with the
system sample window. The summary keeps that alignment as unverified and
requires a human source/window review before comparing p99 or 1% Low.

The sampler outputs session loss as `not_collected_by_sampler`. A future
approved run must attach saved WPR/PresentMon loss counters without using this
tool to query or alter live ETW sessions. Keep raw files local and redact
account names, absolute paths, and sensitive process details before sharing.

## Phase status and next gate

Read-only source/profile review, saved-evidence review, and benchmark
preparation are complete for #12 Phase A. Windows accepted the PowerShell
syntax, repeated C# type registration, PDH baseline/collection, and a full
30-second sampler smoke run at a one-second plan: 30 PDH samples had observed
intervals of 0.981313–1.014328 seconds and covered 30.011481 seconds (0.011481
seconds overrun). The PowerShell sampler process used 0.3125 CPU seconds over
about 30 seconds, roughly 0.0104 logical-CPU equivalents for the observer
itself. The offline aggregator accepted the JSON. This was one no-workload
observer smoke, with no game, PresentMon, WPR, or ETW query; it does not measure
capture overhead. Linux validation passed: 535 tests passed, 2 skipped;
Windows package consistency, `compileall`, and `git diff --check` passed. No
new real-game or WPR capture has been run, and no live ETW session was queried
or changed. No game-time CPU, frame-time, memory, or event-loss result is
claimed.
Before a real-game plus WPR run, the user must approve the concrete title/scene,
three conditions, repeat count, sample window, tool observers, and stop
criteria. The present defaults do not authorize that run.

Official references:

- [ETW overview](https://learn.microsoft.com/en-us/windows/win32/etw/about-event-tracing)
- [WPR overview](https://learn.microsoft.com/en-us/windows-hardware/test/wpt/introduction-to-wpr)
- [WPR recording profiles](https://learn.microsoft.com/en-us/windows-hardware/test/wpt/authoring-recording-profiles)
- [EVENT_TRACE_PROPERTIES and loss counters](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/ns-evntrace-event_trace_properties)
- [About performance counters](https://learn.microsoft.com/en-us/windows/win32/perfctrs/about-performance-counters)
- [Collecting performance counter data](https://learn.microsoft.com/en-us/windows/win32/perfctrs/collecting-performance-data)
- [GetProcessTimes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesstimes)
- [Memory performance information](https://learn.microsoft.com/en-us/windows/win32/memory/memory-performance-information)
