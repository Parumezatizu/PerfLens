# ETL Analysis Integration

## Purpose and scope

GitHub Issue #16 (`ETL-ANALYSIS-INTEGRATION-001`) connects the existing
`tools/wpr_etl` analysis to PerfLens Runs. The existing TraceProcessing C#
extractor remains the only ETL reader, and the current analyzer remains the
owner of the A–G rules and its standalone report semantics. This work adds a
versioned product-facing result and history/GUI presentation without changing
Raw artifacts or the existing PresentMon `analysis.json` contract.

The approved scope is Phase 0 (contract and evidence mapping), Phase 1 (shared
analysis core and compatibility proof), and Phase 2 (post-stop product,
history, and GUI integration). Deep collection, TraceProcessing redistribution,
release packaging, and intervention in any existing ETW session are outside
this scope.

The active P0 ETW peer-attribution task retains its priority and remains
independent. This work uses saved fixtures and offline analysis; it does not
stop, start, or reconfigure ETW sessions.

## Existing paths and boundary

The standalone path is:

```text
read-only ETL -> TraceProcessing raw JSONL export -> tools/wpr_etl/analyze.py
              -> timeline.csv, events.csv, cause_summary.csv,
                 event_windows.csv, report.md
```

The product capture path already retains the ETL as a Raw Artifact, invokes
the optional TraceProcessing adapter after stop, normalizes selected records
through `EtwNormalizer`, and correlates those records with live PresentMon
candidates when clock alignment permits. This product normalizer intentionally
retains only selected source-neutral observations; it does not preserve all
fields used by the standalone cause rules. The product history path currently
reanalyzes PresentMon CSV through `ReanalysisService` and renders a
`FrameTimeView`; it does not rebuild the A–G analysis.

The full TraceProcessing JSONL export lives under the legacy session directory
during capture but is not currently imported as a platform Run Artifact. The
platform Run does retain the immutable `wpr.etl` Artifact. History integration
must therefore use an already persisted ETL-analysis derived result when
available, or re-extract the immutable ETL Artifact through the existing
TraceProcessing adapter. It must not depend on the old session directory being
present and must not copy the potentially large intermediate export into Raw
Storage. Since the storage port exposes a stream rather than a filesystem
path, the history adapter must materialize the ETL to a private scratch file
with a streaming copy, verify its recorded size/hash before extraction, check
free space, and remove the scratch ETL and export directory on success, failure,
timeout, or cancellation.

Therefore, the integrated analyzer must consume the existing TraceProcessing
raw export through a narrow adapter. It must not infer missing analyzer inputs
from the smaller `EtwNormalizedRecord` projection. The integrated result is a
separate versioned derived result, not an extension of the frame-time analysis
engine or a replacement for the legacy session JSON.

## Evidence and classification contract

The shared analyzer keeps its existing category values (`A`–`G`, `mixed`, or
`unknown`) and confidence rules for the standalone CLI. The product wrapper
also reports evidence quality for each required input as `available`,
`missing`, `empty`, or `incomplete`; these quality labels do not replace the
analyzer's cause category. A product-facing category may be withheld as
`unknown` when the required evidence contract is not met. All categories
remain candidates, not proof of root cause. Missing, empty, malformed,
incomplete, or out-of-window inputs cannot count as negative evidence. In
particular, an empty TraceProcessing output file means that the category
supplied no observations; it does not prove that the provider was enabled and
quiet.

The result distinguishes two ordinal confidence values. `confidence` remains
the shared analyzer's confidence in its un-gated hypothesis for compatibility;
`analyzer_confidence` is an explicit DTO alias for that value. The product's
`product_confidence` applies these rules after its evidence gates:

- A product category of `unknown` has product confidence `unknown`, including
  when the analyzer returned a high-confidence category that was withheld.
- A fully supported category retains the analyzer's confidence. Unrelated
  incomplete inputs do not lower an otherwise supported category.
- If a mixed analyzer result has one or more components withheld while another
  component remains supported, product confidence is capped at `medium`.
- A supported G result backed by a semantically incomplete DPC/ISR input is
  capped at `medium`: the observed interval remains positive evidence, while
  the partial stream cannot rule out competing causes.
- Analyzer confidence is preserved in each case so the source analyzer output
  remains auditable; it is never presented as product confidence.

The GUI labels product-classification confidence and confidence in the
analyzer's original output separately, including when that original output is
`unknown`. Product ETL Artifact schema/producer v3 persists both
values and validates their relation on reuse. Schema v2 artifacts are retained
in Run history but are not reused after this meaning change; reanalysis writes
a v3 result. The shared analyzer result/API, CLI category rules, and five
standalone output artifacts remain unchanged.

| Rule | Existing analyzer evidence | Stutter Light boundary | Product behavior when evidence is insufficient |
| --- | --- | --- | --- |
| A: one logical CPU occupancy | System CPU bins, target scheduling, ready latency, and checks against I/O, hard faults, and DPC/ISR | Light omits CSwitch and ReadyThread; sampled CPU does not reconstruct the missing scheduling/ready timeline. A also depends on absent competing evidence | Preserve positive CPU observations; do not surface A as supported unless required schedule/ready data and the full negative-evidence coverage are established |
| B: system saturation | System CPU utilization, multiple target threads, ready latency, and idle signal | Light omits ReadyThread and scheduling detail needed for queue/latency evidence | Do not classify B from utilization alone; keep it unknown when queue evidence is absent |
| C: flush stall | Identified Flush I/O plus game CPU drop or system idle rise in the correlation window | Disk I/O and CPU observations exist, but the profile/export must be shown to retain the I/O operation needed to identify Flush | Do not infer Flush from generic disk activity; classify unknown if operation or context is missing |
| D: paging / hard fault | Hard-fault/pagefile-read evidence plus CPU, idle, or ready context | Hard Fault observations exist; pagefile-path and ready/context fields are not guaranteed by the Light projection | Report observed hard faults as evidence; do not claim paging cause without the required pagefile/context evidence |
| E: asset streaming | Multiple target/game-path reads plus CPU drop or system idle rise | Detailed File I/O and path evidence are not part of the guaranteed Light contract; standalone game-path matching is title-specific | Do not expose private paths or apply title-specific matching as a general product rule; classify unknown if path/I/O semantics are unavailable |
| F: internal wait / other | Negative evidence across CPU, ready, I/O, fault, and DPC/ISR signals | Required signals are incomplete in Light; circular ETL retained coverage is currently unknown | Never use missing Light observations to support F; keep unknown unless the full evidence/coverage contract is met |
| G: DPC/ISR stall | Long DPC/ISR interval and corresponding CPU/idle change | DPC/ISR and CPU observations are present in Light | Preserve a directly observed interval and its timing as positive evidence; temporal coincidence alone remains a candidate, not causality |

For complete inputs, rules A–G retain the exact existing thresholds and
confidence logic in Phase 1. Any proposal to change those rules requires a
separately reviewed task and golden-output update. Product-level evidence gates
may withhold a standalone category when its required input is empty, incomplete,
outside known coverage, or based on a target-specific heuristic that does not
match the Run; the underlying standalone output and quality explanation remain
available for audit. The integration reports actual input coverage rather than
assuming that a selected profile guarantees all providers or fields.

## Time, identity, provenance, and quality

- The standalone analyzer's `timestamp_rel_ns` values are relative to the ETL
  origin. Product `EtwNormalizedRecord.timestamp_utc_ns` values are UTC. The
  extractor's `start_time_utc` is extraction start, not the ETL time origin;
  subtracting it from a relative timestamp is invalid. Keep these domains
  distinct unless an event's relative/UTC pair or another independently
  verified trace-origin mapping is available. Since some exported event types
  (including CPU bins and schedules) have only relative time, emit no
  PresentMon cross-source link for them without that verified origin.
  `ClockAlignment` alone maps QPC to UTC and does not establish the ETL origin.
- Empty category files and extractor metadata parse-failure counters are
  surfaced as input quality, not as proof of zero event activity. The existing
  CLI retains its established category and report output for compatibility,
  including its current empty-file behavior. The shared result exposes strict
  input quality separately, and the product-facing wrapper withholds
  classifications that depend on empty/incomplete evidence. Specifically, A
  and F require negative evidence and remain unknown under incomplete category
  data or unknown retained coverage. The UI shows that the standalone category
  was withheld and why instead of presenting it as a supported product
  classification.
- E uses title-specific game-path tokens in the standalone analyzer. Unless a
  future separately reviewed target profile validates those tokens for the Run,
  the product must withhold E as unknown and omit raw path values.
- PresentMon candidate IDs and ETL analyzer candidate IDs are separate,
  namespaced identities. A cross-source link is optional and is emitted only
  when a valid time mapping and the applicable capture bounds are available.
- The derived result records its schema/analyzer version, source ETL Artifact
  ID and SHA-256, TraceProcessing export/schema version, WPR profile, input
  categories and missing/empty/incomplete status, timestamp basis, coverage and
  loss quality, extractor parse-failure counters from its metadata when
  present, both analyzer and product confidence values, and the analyzer's
  limitations.
- Existing circular Memory ETL coverage remains `unknown`. First/last exported
  event timestamps and session start/stop do not establish a continuous
  retained interval. No absent event or rule may be reported as counterevidence
  under unknown coverage, nonzero/unknown loss, or incomplete normalization.
- An empty file created by TraceProcessing is not a complete zero-event
  observation. Product input quality marks it empty/unavailable for inference;
  it cannot establish a provider was enabled and quiet. The product gate must
  also account for the analyzer's `A` and `F` rules relying on negative
  evidence, and withhold those categories when retained coverage is unknown.
- The standalone analyzer's game-path matching is Wuthering Waves-specific.
  The product must not apply its `E` label to other targets based only on that
  heuristic, and must not expose raw paths in GUI/export output.
- Raw ETL and TraceProcessing exports remain byte-for-byte available. Reanalysis
  writes only a deterministic, versioned derived artifact. It does not replace
  `capture.csv`, ETL, raw JSONL, `analysis.json`, or manifest history.
- GUI and export presentation excludes raw file paths and unbounded ETW row
  payloads. Evidence is summarized with category, time, process scope where
  available, source Artifact reference, and bounded explanation.

## Phase gates

### Phase 0 — design contract

Completed by this document and ADR-041: map the independent analyzer, product
ETW and Run models, rule inputs, missing evidence, time domains, quality, and
compatibility boundary. The active P0 is preserved.

### Phase 1 — reusable analysis core

Separate analyzer computation from CLI/file output at the narrowest workable
seam inside the distributable `src/perflens` package; repository-only `tools`
modules are not included by the current package discovery rule. Keep
`tools/wpr_etl/analyze.py` as the compatible CLI entry point delegating to that
shared core, and do not duplicate the rules in a second product implementation.
Preserve all existing CLI output semantics: flags, filenames, CSV
columns/order/values, Markdown interpretation, edge trimming, CPU-bin-context
behavior, category values, and empty-file behavior. The CLI and product adapter
must call the same computation core. Keep strict input-quality provenance
separate from legacy category values; only the product wrapper applies the
additional evidence gate and withholds unsupported A/F classifications as
unknown. Add tests proving that empty files do not count as product evidence and
that the product gate withholds negative classifications under unknown
coverage. The current tests build an in-memory synthetic raw export but do not
pin golden output files; add compact checked-in expected output or stable
output hashes for all five artifacts. Test Raw input hashes before/after,
determinism, missing/empty/malformed categories, and both analysis options.
Measure runtime and peak memory on a bounded fixture; do not casually replay
the ignored 175 MiB export from the 10.97 GB 2026-10-02 ETL because the current
analyzer materializes large collections in memory. After the bounded fixture
establishes a safe resource ceiling, perform one read-only old-export replay
and compare its five outputs for semantic equivalence and determinism if that
ceiling permits it. If the export or prior outputs are unavailable, or the
measured requirement exceeds the safe ceiling, mark this acceptance gate
unverified and record why; do not make an uncontrolled large replay.

Phase 1 implementation is complete and independently reviewed. The standalone
CLI now delegates to the packaged shared core, which returns immutable safe
candidate summaries and input-quality provenance without exposing raw ETW rows,
paths, stacks, or free text. Golden hashes pin all five CLI outputs under the
default, trimmed, and CPU-context options. Tests cover missing, empty, malformed,
and corrupt inputs, Raw immutability, deterministic output, and legacy failure
side effects. A real Light export (356,490 compressed bytes, 9,236 JSONL rows)
produced identical hashes for all five outputs with the pre-refactor analyzer
and the shared-core CLI. Its measured analyzer RSS was about 43 MiB.

The large-export equivalence gate remains **unverified**. The old analyzer was
attempted only under 6 GiB and 8 GiB address-space caps against the saved
175 MiB TraceProcessing export from a 10.97 GB ETL; both attempts ended in
`MemoryError` while loading `ready_threads.jsonl.gz` and created no reports.
No uncapped retry was made. Phase 2 therefore adds a product-side input and
extraction resource preflight; this does not alter the standalone CLI behavior.

### Phase 2 — product, history, and GUI

Add an optional post-stop ETL-analysis service that consumes the existing
TraceProcessing export and yields the versioned result described above. Persist
that result as a separate derived Artifact. In history, first reuse that
Artifact; when absent, re-extract from the immutable ETL Artifact into a
bounded temporary directory after validating the materialized ETL against the
manifest's size/hash, then persist the rebuilt result if successful. A missing
old session directory is expected and must not block this path. If the Run has
no ETL Artifact or no local extractor, return an explicit unavailable state;
extraction failure, insufficient scratch space, timeout, malformed Raw data,
and cancellation are also explicit and never replace the previous result. On
cancellation or Run-selection change, terminate only the exact TraceProcessing
extractor process started by that history request, wait for that process handle
to exit, and then remove that request's private scratch files. Do not kill by
process name, stop unrelated processes, or alter ETW sessions. Make the current
capture result and historical
Run view available through their existing background-worker paths; show
classification, evidence, missing data,
clock/coverage quality, withheld classifications, and limitations. Keep
PresentMon-only Runs and older Runs usable. Persist only the separate derived
Artifact; do not change existing public CSV, `analysis.json`, comparison, or AI
schemas.

Acceptance requires Linux unit/fixture coverage and Windows integration against
the existing extractor when a suitable local built extractor and fixture are
available. This does not authorize redistributing the extractor or changing
ETW session configuration. If Windows execution is unavailable, report the
integration gate as unverified rather than claiming completion.

Phase 2 implementation is complete for the approved product/history/GUI scope.
The product wrapper scans fixed TraceProcessing files into a bounded private
snapshot and analyzes those same bytes, records extractor parse-failure
counters as input quality, and rejects unsupported analyzer schemas. ETL size,
output bytes, memory/commit headroom, and runtime are bounded before and during
extraction. History first reuses a valid derived Artifact; otherwise it
materializes the registered Raw ETL into private scratch, verifies the recorded
size and SHA-256, runs only the configured extractor process, and cleans its
request-local scratch on every exit path. Cancellation and selection changes
wait for that exact child process before cleanup. Post-stop and history views
show fixed Japanese summaries with candidate evidence, withheld categories,
input quality, clock/coverage/loss limitations, and the source ETL Artifact ID.
ETL failure produces an explicit outcome and does not prevent the established
frame-time result. Detected loss is distinct from unknown loss. Raw artifacts,
CSV, `analysis.json`, comparison, and AI contracts remain unchanged.
History applies WPR loss counters only when the WPR quality record's ETL
SHA-256 matches the selected immutable ETL Artifact. Missing/mismatched hashes
and non-integer counter values leave loss quality unknown, so unrelated quality
metadata cannot support a negative classification.

Verification used the existing local Windows TraceProcessing extractor
(SHA-256 `00173f6f67f3ccbe963a5734084e74cb966523bb0a8caafb958464f7aa283da6f`)
against a saved 16,777,216-byte ETL. Extraction completed successfully and
reported 209 CPU samples, 20 disk-I/O rows, 5 hard faults, 12,165 DPC/ISR rows,
and 16 process rows, with zero context-switch/ready-thread parse failures.
The product history service then persisted a separate derived result and a
second pass reused its Artifact without invoking the extractor. This fixture
recorded Python as its target, so it produced no game-cause candidate. Its
synthetic WPR quality record had no matching ETL hash, and loss correctly
remained unknown. This does not establish real-game accuracy or demonstrate a
rendered interactive GUI.
Linux focused integration and CLI regression suites, the full project quality
gates, and independent review are recorded with the Issue #16 checkpoint.

The old analyzer's 175 MiB export gate failed under its two earlier capped
attempts; no uncapped replay was made. A later #17 compact-analysis replay of
the same Raw export completed under explicit CPU, address-space, and wall
limits, with 431 candidates and 419,532 KiB peak RSS. Its four CSV outputs
matched the saved CSVs. The saved Markdown report uses an older format, so
five-artifact byte parity against that historical output set remains
unverified. See [`ETL analysis scaling`](ETL_ANALYSIS_SCALING.md) for the
current resource measurements, report-format comparison, and remaining
memory-scaling limits. This offline replay does not establish real-game
accuracy or live collection overhead. Phase 3 Deep collection, extractor
redistribution or release, and intervention in existing ETW sessions remain
excluded. The active P0 ETW investigation was not interrupted and no ETW
session/provider/service was changed during this work.
