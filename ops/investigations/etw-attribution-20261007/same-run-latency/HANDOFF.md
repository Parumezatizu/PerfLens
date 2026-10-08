# Same-run latency diagnostic, final revision 2

All edits live in this isolated diagnostic folder and the matching Windows folder.
Product source/components/bundle/installer and existing DWM/RSX/vendor peers are unchanged.

Final binary SHA256: 881bd5f9e08943f2926caf9dd63f5623a78ffdafc2ebfcb563d17708b54dc3bc.
Pinned upstream commit: 3e06c7dcb922e411bae38503b51ab501be61c37f.
Release, explicit PRESENTMON_ENABLE_DEBUG_TRACE=1, independent ETW flag.
Provider enable filters remain original. The source includes older diagnostic points;
old-source-current.patch and previous-final-not-current.patch are separate inputs, not aliases.
exact-source.patch retains byte/EOL changes; semantic-source.patch normalizes EOL for review.
source-sha256.json verifies complete final source inputs; final-input-record.json hashes final archive,
patches and scripts. Initial build failed on legacy v1 metrics and was retained; revision1 successful
binary and evidence remain in revision1/ and results/on, results/off. Revision2 adds direct actual
metrics FrameTime sidecar (in addition to row ordinal/CPUStartQPC/swapchain), not CSV changes.

## Final E2E evidence

Windows base C:\PerfLens-E2E\investigation\same-run-latency-20261008
ON: run-on-6f0cfa6860bc49868fa302647d487dbd (207 rows)
OFF: run-off-c1bc30cb4a3b4b7c879632a4607d7fcc (208 rows)
Both exit0, all11 existing E2E checks pass, normal PresentMon exit without forced termination,
owned logger absent with xperf query rc0 and recognized logger names. WPR event/buffer loss zero.
Own scheduled task removed and absence verified; existing peers were query-only.

ON Python sidecar and Raw bytes equal, 207/207 strict rows, all callback/completed/dequeue points
unique, no unmatched/duplicate/phase-missing rows. PM ring 16039 records, overwritten0, PM
reported event/buffer loss0. Python line/event drop0, 37611 retained raw bytes, QPC frequency
10000000 in both processes. Direct PM metrics FrameTime matches printed CSV within its four
printed decimal precision (absolute tolerance 0.000051ms); detector FrameTime matches CSV.
Source event is DXGI GUID CA11C036-0102-4A2D-A6AD-F03CFED5D3C9, event42/version0, strict
PID/TID/source timestamp join. CPUStartQPC is never treated as PresentStartTime.

Hitch CSV row119, FrameTime266.6687ms, candidate1:
CPUStart→PresentStart266.3114ms; PresentStart→callback1507.7332ms;
callback→completed7 0.028ms; completed7→dequeue10 38.0849ms;
dequeue→CSVentry0.0739ms; entry→exit0.0216ms; exit→readline0.0524ms;
readline→observe0.0119ms; observe→detector0.0048ms; detector0.0159ms;
CPUStart→detectorReturn1812.338ms. Legacy candidate-only wrapper measured1812.386ms;
its extra candidate clock call is separate from our core detector return timestamp.

OFF legacy candidate latency1810.15ms. One sequential ON/OFF pair cannot establish exact
instrumentation overhead. OFF uses the same binary and disables PM ring and Python RAM
recording; older diagnostic QPC calls and wrappers still exist, so this is not clean Release.
PM CPU ON0.1094s/OFF0.0781s; Python ON0.0312s/OFF0s has coarse Windows quantization.

All-row outliers remain in phase-summary.json: row57 dequeue→CSV982.3809ms and row118
760.9821ms. Source→callback median1260.653/p951910.2205/max2019.5238ms;
dequeue→CSV median0.6315/p951.5865/max982.3809ms. Hitch attribution cannot describe every row.

## Main-agent final repeat

Execute main-repeat-start-task.ps1 via the short SSH PowerShell -File entry. It starts a new
nonce Interactive/Highest scheduled task in the logged-in desktop and writes distinct
main-repeat-on.stdout/stderr and main-repeat-task-status.json. It refuses existing repeat
ownership evidence. Child argv:
%LOCALAPPDATA%\Python\bin\python.exe run_harness.py --root
C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007\product-clone --base
C:\PerfLens-E2E\investigation\same-run-latency-20261008 --recording on

Do not run D3D11 workload directly in SSH Session0 (it failed before READY). PresentMon uses
CREATE_NO_WINDOW|CREATE_NEW_PROCESS_GROUP, so this repeats the verified headless product stop
adapter from an interactive desktop task. Harness restores hooks/env/creation flags in finally.
After completed status, analyze.py <new-run-dir>; preserve all row outliers and null phases.
Only unregister the task named in main-repeat-task-ownership.json after verifying its exact
action and non-Running state. No foreign logger/process stop is authorized.

## Verification and limits

Linux compileall/py_compile and two hook tests + three analyzer tests pass. Tests cover one
readline invocation/bytes transparency/capacity drop accounting/hook restoration, unchanged
exception propagation, negative latency retained, duplicate callbacks not first-selected, and
strict field mismatch rejection. Windows final Release build passed and real ON/OFF E2E above.
Three staged Python source hashes exactly match current Linux product sources.

Source→callback includes ETW buffering/ordering and consumer scheduling; no unique FlushTimer
cause is claimed. CSV entry/exit brackets formatting+fflush and QPC scheduling; readline is
Python buffer return, not OS pipe ingress. Negative differences remain negative. Missing and
ambiguous phase records are null, not inferred. Timing from this run does not decompose older
clean 1.08-second results. Independent review and main-owned final repeat remain parent's work.

## Provenance clarification after independent review

See actual-build-provenance/ACTUAL-BUILD-CHAIN.md and ACTUAL-BUILD-CHAIN.json. Actual
revision2 used initial zip plus the retained incremental replacement/build chain in source/.
The final zip and build-final.ps1 were created later and have not been used for a rebuild.
The future helper now uses only dedicated future-build-output/ record/log paths. Actual
build/run record bytes are unchanged. Copies and replacement inputs are preserved.
