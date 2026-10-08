# Own-session ETW flush comparison (2026-10-08)

Main-owned Windows Session3/High diagnostic comparison uses the same instrumented
IndependentSession binary `881bd5f9e08943f2926caf9dd63f5623a78ffdafc2ebfcb563d17708b54dc3bc`,
same source/hooks/workload, recording on in all arms. Product binary is unchanged.

| Order | Treatment | strict rows | PresentStart→callback median ms | Hitch CPUStart→detector ms |
| --- | --- | ---: | ---: | ---: |
| OFF→ON | OFF | 210 | 1216.78275 | 1738.6876 |
| OFF→ON | periodic100 | 210 | 152.2559 | 426.9288 |
| ON→OFF | periodic100 | 210 | 150.94625 | 456.5455 |
| ON→OFF | OFF | 210 | 1221.73455 | 1745.3799 |

All four runs pass13 inner checks plus3 persisted outer checks (16 total),
including prestart/normal stop/logger absence/persisted-result acceptance. All strict joins have zero unmatched/duplicates;
Raw byte identity, ring overwrite0, Python drops0, PM event/buffer/overflow loss0.
Each ON makes37 successful FLUSH calls; actual median intervals100.87335/100.7373ms.
Forward FLUSH API median0.0863ms/max0.1178ms (guard work is outside this bracket).
Hitch frame spans remain267–269ms and are included in total detector latency.

The reproducible change strongly supports ETW buffer delivery as a substantial
latency contributor. It does not prove the default FlushTimer is the only cause:
ON includes repeated identity/consumer guards; four sequential runs do not
quantify all instrumentation or game overhead. Earlier980ms output tails were
not reproduced here and remain a separate observation. This experiment uses
IndependentSession in both arms and does not fix/attribute standard-mode zero
rows. No existing DWM/RSX/vendor session is stopped or reconfigured.

The helper verifies exact current name absence4201 before child start, then
waits at most3sec for that child's GUID/handle/mode/consumer readiness. It guards
PID creation/fingerprint/count1 before every FLUSH, never selects a peer, caps
duration40sec/calls350, and stops pulses before normal PM shutdown. Check-to-call
races are not atomic OS ownership guarantees. Parent task timeout is failure and
retains a running unique owned task for main recovery; successful tasks are removed.

Initial diagnostic attempts are preserved: v1 refused startup QUERY4201; v2 OFF
passed but ON stopped at first FLUSH234 (output storage too small). Both were
normal-stopped/logger-absent and are not valid treatment comparisons. v3 adds
bounded readiness and4216-byte property/name/file buffers plus length guard.
Linux22 tests/C++ offset checks pass; main Windows22 tests run with1 compiler
skip, native ABI/QPC/binary hash pass. Code was independently reviewed before
main E2E; final6.1-sol/medium review independently reaggregates all4 complete
phase reports with full equality and verifies Raw/inputs/16 saved checks. No
blocker/major/minor; original phase reports remain byte-identical.

Persistent Raw, exact inputs/hashes, all attempts and main task status:
`artifacts/flush-delivery-20261008/`. Reviewed final inputs:
`diagnostic-inputs-revision3-final/`; original staged draft is separately retained.
Windows successful base:
`C:\PerfLens-E2E\investigation\flush-delivery-20261008-revision3`.

[EVENT_TRACE_PROPERTIES](https://learn.microsoft.com/en-us/windows/desktop/ETW/event-trace-properties)
defines realtime FlushTimer0 as default1second and property/name/file storage.
[ControlTraceW](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/nf-evntrace-controltracew)
defines FLUSH as flushing active buffers. No session timer setting was changed.
