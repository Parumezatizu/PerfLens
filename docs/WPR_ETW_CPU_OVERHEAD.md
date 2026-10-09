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
host snapshot, not a durable setting or a guarantee for later runs. The XML
enables `SampledProfile` but does not set that interval, so it must be checked
again in the approved run's preflight (`wpr -profint`) and recorded. A 1 ms
timer interval is not a promise of exactly 1,000 events per CPU per second;
event volume depends on the effective profile configuration and CPU activity.

The host snapshot reported an AMD Ryzen 5 5500X3D with 6 physical cores and 12
logical processors. On this 6-core/12-thread system, one fully busy logical
processor is 100% in that processor's time-based counter, or about 8.33
percentage points of the aggregate logical-processor average. This is a
logical CPU-time equivalence, not a claim that SMT threads have equal physical
core throughput. Microsoft documents that process CPU can exceed 100% because
it sums threads across processors and that `_Total` averages the processors in
[its performance counter collection guide](https://learn.microsoft.com/en-us/windows/win32/perfctrs/collecting-performance-data).

Microsoft's `EVENT_TRACE_PROPERTIES` guidance says most sessions should use
64 KiB or less; 256 KiB or larger buffers are for diagnostic investigations
or testing, and very large buffers reduce CPU overhead only in rare,
extremely high-throughput diagnostic traces. It also describes circular-memory
reservation as the product of buffer size and minimum buffer count, with the
requested count subject to ETW adjustment; both values therefore matter. These
context-dependent recommendations are not a direct verdict for this profile.
The configured 256 KiB × 128 (32 MiB) cannot be declared efficient from its
size alone; changing either value changes memory/retention and may change loss.
Provider/sample rates, actual allocation, retained duration, loss, and CPU must
be evaluated together against the actual event stream. The profile remains
unchanged during this audit. See Microsoft's
[`EVENT_TRACE_PROPERTIES` buffer guidance](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/ns-evntrace-event_trace_properties).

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

The offline aggregator also reports p99.9 frame time using the product's
linear-interpolation percentile method, plus CPU Busy, GPU Busy, and GPU Wait
averages when those columns exist in the source CSV. It preserves the source
column names and units; a missing metric remains null. It emits paired
PresentMon-only → PresentMon+WPR frame-metric differences only when the two
files have matching frame-time column, unit, semantics, and timestamp
reference. These differences are descriptive: the tool does not crop CSV rows
to the one-minute PDH window, so matching metadata does not establish matching
measurement windows or prove a WPR effect. OFF-to-PresentMon frame comparison
stays unavailable unless a game-native source has verified matching semantics.
Each CPU/GPU Busy or GPU Wait difference is separately emitted only if that
metric's source column and unit match between files; frame-time comparability
does not imply telemetry-column comparability.

## Phase B run card (prepared; not authorized to execute)

No game title, route/scene, renderer/API, anti-cheat mode, or game-native
benchmark was supplied. Those values remain required inputs; this run card
does not select or launch a game. The current P0 peer-attribution experiment
also remains blocked before its target logger can be safely stopped: Windows
Enterprise Code Integrity blocked the unsigned guard helper, so no observer,
PresentMon cohort, or counterfactual stop ran. Because the P0 cause/safety
question is unresolved, Phase B is deferred even if the run details are later
filled in. Resolve that blocker and review any remaining peer/session risk
before requesting Phase B approval.

Once those prerequisites are met, the proposed run is:

| Block | Condition order | Capture windows |
| --- | --- | --- |
| 1 | OFF → PresentMon-only → PresentMon+WPR | 60 seconds each |
| 2 | PresentMon-only → PresentMon+WPR → OFF | 60 seconds each |
| 3 | PresentMon+WPR → OFF → PresentMon-only | 60 seconds each |

This gives three matched repetitions of each condition, rotates each condition
through each run position, and yields 9 minutes of timed samples. Allow roughly
30–45 minutes for the practical test block, including same-scene reset,
condition changes, start/stop/ETL flush, and file checks; this is a planning
estimate, not a measured game result. Each run uses the same title/version,
save/replay/route, resolution, refresh/display mode, graphics settings, frame
cap/VSync, power mode, and background-app policy. Use the same warm-up and
scene-entry procedure before every timed window. Record run order and any
deviation. Stop and invalidate the block if the scene, driver/game state, or
capture setup changes materially.

Condition ownership and outputs:

- **OFF:** PerfLens, PresentMon, and WPR are off. Use a built-in game frame-time
  benchmark only if its metric meaning is verified against PresentMon frame
  time semantics; otherwise OFF frame metrics are `not available`.
- **PresentMon-only:** use the normal PerfLens collector and its Raw CSV, with
  the sampler watching the game, PerfLens, PresentMon, and itself.
- **PresentMon+WPR:** use the same PresentMon setup and the existing
  `StutterLight` Memory profile unchanged. Only the PerfLens-created WPR
  instance may be stopped. The sampler watches the same persistent PIDs and
  records system/per-logical-processor counters. Do not query or touch other
  ETW loggers. The aggregator does not enforce WPR quality or profile identity;
  check the saved run metadata against this rule before including a C run.
  Count this as a valid C run only when saved `wpr_quality` says
  `started=true`, `stopped=true`, status is `stopped` or
  `stopped_after_retry`, `start_confirmed=true`, and the saved profile SHA-256
  matches this checked-in profile. Preserve the ETL SHA-256 and loss status.
  If these checks fail, classify the run as incomplete; do not relabel it as a
  successful PresentMon+WPR condition.
- Record ETW loss from the stopped owned ETL's saved WPR trace statistics and
  PresentMon's saved quality/log output. The current PDH sampler deliberately
  does not query ETW. Include `EventsLost`, `LogBuffersLost`, and
  `RealTimeBuffersLost` when available, each as a session-level counter; do not
  claim provider/event attribution from logger totals. The aggregator accepts
  loss before/after values in its run document. Record a before value only from
  an actual start snapshot; if only a stopped-session total is available, keep
  the before/delta unavailable and mark the result partial instead of assuming
  a zero baseline.
- Capture start, stop request, WPR stop/flush completion, and offline
  TraceProcessing/export as separate timestamps. The one-second observer can
  sample the game and long-lived tool processes but can miss short-lived
  `wpr.exe` start/stop processes. Report that process CPU as unavailable unless
  its wrapper has an exact process-time measurement; do not estimate it from
  whole-system deltas. The current prepared tools do not collect exact
  WPR-controller or TraceProcessing process CPU seconds. Record their wall
  intervals separately and label CPU seconds unavailable until a tested
  process-accounting wrapper is prepared. `WprCaptureQuality` has WPR start
  and stop elapsed times/QPC anchors; the current product does not persist an
  independent TraceProcessing elapsed/CPU interval, so record it in the run
  sheet and label its process CPU unavailable. Stop/flush and TraceProcessing
  CPU remain outside the 60-second gameplay interval.
- The profile uses circular Memory logging. A zero-loss total does not prove
  that the oldest retained ETL event reaches the beginning of the 60-second
  scene window. The product currently reports retained ETL coverage as unknown;
  record the requested run window and the exported event time span, but keep
  coverage `unknown` unless a verified oldest-retained boundary is available.
  Never use an absent event as counter-evidence when coverage is unknown.

Preflight must record the actual Windows build, processor/SMT topology, RAM,
CPU/GPU/driver, game and PresentMon versions, effective WPR profile interval,
profile hash, selected PIDs plus process creation times, current background
load, baseline available/committed memory, and the existing P0/session safety
review. The observer polls PDH around once per second, reports per-processor
busy/privileged/DPC/interrupt time, system processor queue/context switches,
available RAM, commit/limit, pools, and sampled process CPU/working set/private
bytes. The Windows smoke measured only the observer at idle: 0.3125 CPU seconds
over about 30 seconds (0.0104 logical-CPU equivalent). Its actual overhead
under a game load is unmeasured and must be included in results. One-second
sampling cannot see sub-second peaks; p99.9 is a tail metric and is exploratory
with only three runs.

Proposed stop/review gates for user review before any later run. The sampler
buffers the whole one-minute window and writes only at the end, so counter
thresholds are post-run hold/review gates, not live automatic aborts. During a
run, the operator can immediately press PerfLens Stop for visible severe
stutter, a crash, loss of focus/control, thermal/power warning, or an OS
resource warning; let the application stop only its own WPR instance and
preserve any partial status. Do not issue an unscoped WPR stop. If the capture
or sampler stops before the planned window ends, mark that run invalid and
exclude its sampler JSON and frame CSV from aggregation: the sampler persists
only on normal completion, and any later samples would cover a different
condition after the capture stopped. Mark its three-condition block incomplete
and do not treat the remaining files as a complete pair.

- After each owned WPR stop, if any event/buffer-loss counter increased, mark
  that run incomplete and hold before starting another WPR run. The observer
  deliberately cannot read these counters live.
- Treat a PresentMon+WPR paired system increase of **1.0 logical-CPU
  equivalent or more** as a major failure/investigation trigger. Treat any
  single logical processor at **≥99% for 10 consecutive one-second samples**
  as a hold/review trigger before the next run; isolated peaks are recorded but
  do not alone prove sustained saturation. On 6C/12T, 1.0 logical CPU is about
  8.33 aggregate percentage points, but does not mean one physical core's full
  throughput.
- Before launch, set a host-specific memory reserve from actual RAM and commit
  limits. Stop manually if Windows reports memory pressure or paging becomes
  visible. After the saved sample window, hold before another run if the agreed
  available-memory/commit reserve was crossed. A generic fixed MiB threshold
  is not defensible until host capacity is recorded.
- For frame metrics, do not set a pass/fail percentage from existing idle or
  synthetic measurements. Compare the three paired C−B deltas against the
  measured B-condition run-to-run spread. A same-direction regression across
  all three pairs that exceeds that spread is a fail/investigation trigger;
  otherwise report the spread and leave the result inconclusive. Review p99.9
  separately as exploratory; if p99.9 changes would drive a decision, extend to
  at least five paired blocks. No automatic aggregator pass/fail is claimed.
- If loss appears, CSV rows are zero/partial, sampling coverage differs by
  more than one second, the frame source/scene differs, or tool startup/flush
  overlaps the declared sample window, invalidate the affected comparison and
  report it as incomplete. Do not alter providers/buffers to force a pass.

Approval cannot yet be requested as an executable run: first resolve the
active P0 blocker, then fill in game title/version, repeatable scene or
built-in benchmark, API/display mode, anti-cheat constraints, and the agreed
memory reserve. Re-present those concrete conditions and the then-current
session safety check before asking for explicit real-game/WPR authorization.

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
  them unavailable. The process-level WPR-controller and TraceProcessing CPU
  acceptance items therefore remain unmeasured with the current tools; report
  the result as a system-wide overhead comparison only until exact process
  accounting is available. Never infer that WPR's process CPU is total ETW cost.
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
- [WPR command line (`-profint`)](https://learn.microsoft.com/en-us/windows-hardware/test/wpt/wpr-command-line-options)
- [EVENT_TRACE_PROPERTIES and loss counters](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/ns-evntrace-event_trace_properties)
- [About performance counters](https://learn.microsoft.com/en-us/windows/win32/perfctrs/about-performance-counters)
- [Collecting performance counter data](https://learn.microsoft.com/en-us/windows/win32/perfctrs/collecting-performance-data)
- [GetProcessTimes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesstimes)
- [Memory performance information](https://learn.microsoft.com/en-us/windows/win32/memory/memory-performance-information)
