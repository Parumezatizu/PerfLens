# PerfLens Backlog

Priority uses `P0` for the next executable task, `P1` for the next layer, and
`P2` for later platform work. Keep one task marked `READY` as the autonomous
starting point when no human decision is required.

プロジェクトの現状と仕様を人向けに説明した文書は
[`docs/PROJECT_STATUS_JA.md`](../docs/PROJECT_STATUS_JA.md)を参照。

## 2026-12-12 review

- Verify the saved analysis window against a live Windows capture with trimming
  enabled and disabled. Compare the initial result, reopened history and
  comparison metrics. The synthetic regression runs in `tests/test_session.py`.

## Future / blocked

- `UI-REDESIGN-002` **COMPLETE** (2026-11-29) — desktop workbench UI:
  navigation rail, process table/inspector, KPI grid, chart axes/tooltip/
  zoom, analysis and environment panes, sectioned settings, full-window
  measure. Screenshots under artifacts/ui-redesign-20261128.
- `ETW-AC-001` **BLOCKED BY ANTI-CHEAT** (2026-11-29) — CPU/GPU busy time
  needs PresentMon's ETW session. BF6/EA Anti-Cheat denies it even elevated;
  RTSS provides frame times only. Do not bypass; use PresentMon where the AC
  permits ETW (e.g. if APEX/EAC allows it) and RTSS otherwise.
- `AUTO-001` **COMPLETE** (2026-11-29) — automatic backend resolution
  (auto/ PresentMon / RTSS), RTSS launch/download guidance, flat logo,
  screen-bound fullscreen. 2026-12-03 (user decision): auto resolves to
  PresentMon in every case and never silently switches to RTSS; RTSS is
  manual-only, and capture failures point at the manual switch.
- `RUNTIME-001` **IN PROGRESS (P0 spike complete on Linux + Windows, P1 next)** —
  remove the Python runtime from the shipped product: native rewrite decided
  as C++20/Qt 6 with the QML shell reused unchanged (ADR-047 in
  `docs/DECISIONS.md`, module audit behind it: core 22,350 lines is
  PySide6-free, GUI adapters 3,701 lines, QML 3,258 lines reused 1:1).
  P0 Windows standalone build/deploy now works via
  `native/build_windows.ps1` (`windeployqt --qmldir qml`, app QML copied to
  `deploy/qml`, clean-PATH smoke `loaded=1`, 101.6 MiB bundle, warm startup
  261–271 ms; interactive `loaded=1`, startup 438 ms). Next phases: P1
  read-only pipeline → P2 collection + storage → P3 periphery (PowerShell
  probe → PDH) → P4 ETW/WPR → P5 legacy deletion + packaging. ≈240
  person-days; parity gates per phase; Rust re-evaluated only if the P0 spike
  fails.
- `ENV-001` **COMPLETE** (2026-12-03) — the Linux environment probe aborted
  with a `NameError` (undefined `temperature_source`/`performance`/
  `load_percent`/`thermal_events`) and the fallback silently returned an
  all-None snapshot (no memory/disk/power/clock). The probe now defines the
  fields honestly (Linux has no one-shot CPU load/performance probe) and
  collects real data; regression test
  `test_linux_probe_collects_memory_instead_of_falling_back` added. Found
  during the ADR-047 module audit.
- `ENV-002` **READY** — replace the per-capture PowerShell WMI probe
  (`environment.py` `_WINDOWS_PROBE_SCRIPT`: powershell.exe spawn, 300–800
  ms, 40–150 MB transient) with native APIs (PDH counters /
  `NtQuerySystemInformation` on Windows). The measured main "lightness"
  lever for capture-time disturbance; ships in the current Python product
  first, and the native port reuses the same design in P3. Needs Windows
  real-machine verification (WMI vs PDH value parity for MHz/temp/load).
- `RTSS-001` **COMPLETE** (2026-11-29) — manual PresentMon/RTSS capture mode.
  RTSS shared memory is polled for the selected PID, frame times are trimmed
  and analysed, environment findings/save/AI/hotkeys reuse the existing flow.
  Limits: no CPU/GPU busy telemetry; RTSS OSD/profile must be active; optional
  fallback only. 2026-12-03: UI/doc guidance updated to present RTSS as the
  lower-reliability fallback (frame times only) while PresentMon (ETW) stays
  the leading, most reliable capture candidate; auto resolution unchanged.


- `THERMAL-002` **DEFERRED** (2026-11-26) — optional signed kernel driver for
  numeric CPU temperature (Intel `IA32_PACKAGE_THERM_STATUS` / AMD SMN).
  Not part of the first release: needs EV code signing + Microsoft
  attestation, admin install, anti-cheat compatibility tests (EAC/BattlEye/
  Vanguard), a security audit and a redistribution review. Policy A
  (native ACPI when available, otherwise driver-free throttle detection)
  ships first; do not start this without explicit approval.

## Recently completed

- `UI-REFRESH-001` **IN PROGRESS** (2026-11-25) — command-tower UI refresh:
  paper and dark tokens + Yu Gothic UI. Pattern B (コマンドパレット) was chosen;
  it now has a 計測/設定 tab bar and a settings screen (language 日本語/English,
  accent and background presets with ダークブルー + 橙 as the default, preset,
  frame generation, stop/start hotkeys, auto-open results, session folder,
  version) whose controls really toggle. The results screen gained an
  "AI用プロンプトをコピー" action (fixed instruction + data block, Clipboard API
  with fallback). The old mock variants moved to `design/mockup/archive/`.
  Settings persistence and the multi-hotkey Windows listener are implemented
  in `perflens.settings` / `perflens.hotkeys` (12 tests) and exposed to QML
  through `perflens.qml_settings.SettingsBridge` (palette + strings, 7 more
  tests). The B shell and its four pages now exist behind `--toolkit b`
  (2 QML tests; offscreen renders verified). Start/stop hotkeys are wired via
  `StartHotkeyBridge` (4 tests). B is now the default pocket UI; the old
  pocket QML and its visual tests are archived, Tk/DPG snapshots live under
  `archive/legacy-ui/`, and `docs/UI_DESIGN.md` describes the B design.
  Diagnosis prefers busy time and scales confidence by the busy gap;
  environment screening reports memory/disk/HDD/power/thermal/clock/
  background causes together in the results (Windows-verified with 833/6;
  thermal is native-only (ACPI when exposed, otherwise CPU throttle/thermal
  event detection; no third-party temperature tool is used), and game child
  processes are not excluded from the background list yet). Remaining: PySide6
  packaging.

- `QML-POCKET-001` **PROVISIONAL DEFAULT** (2026-11-24) — pocket shell is the
  default for `perflens gui` (Tk fallback without PySide6); the oscilloscope
  mark (#10) is used for the icon, QML header, and pocket chrome. Tests: 778
  passed / 2 skipped (Linux, PySide6 installed). Remaining: PySide6
  optional-dependency + LGPL/SBOM/NOTICE/validator/installer wiring and the
  final toolkit ADR (ADR-046 provisional). Capture/history/comparison are
  implemented and verified on Windows (real D3D11/DXGI workload, 60 FPS, 331
  samples; interactive hotkey registration True). Windows visual/DPI check:
  passed (2026-11-24); a real-game confirmation is optional.
- `QML-PREVIEW-001` **IN PROGRESS** (2026-11-22) — QML (Qt/PySide6) preview
  merged to master (`f2c3d52`, `--toolkit qml`). Tk stays default and
  packaged. Remaining: toolkit ADR, optional-dependencies + license/SBOM
  wiring, Windows visual check, QML-specific behavior parity (CSV import).
- `HARDEN-001` **COMPLETE** (2026-11-21) — GUI/catalog/CSV import/manifest
  hardening (`a1bbcdd`): results-screen `TypeError` fixed (regression from
  2026-11-16), catalog handles closed on replacement, CSV import header
  validation, cross-process manifest lock with a two-process regression
  test. Tests: 751 passed / 2 skipped (Linux).
- `DPG-PORT-001` **IN PROGRESS** (2026-11-17) — Dear PyGui frontend
  (human-approved toolkit switch, ADR-045). Spike verified on Windows
  (context/theme/Yu Gothic JP font/tables/plots; rendering needs an
  interactive desktop). Scaffold in place (`dpg_app`, `dpg_theme`,
  `dpg_viewmodels`, `dpg_results`, `winutils` extracted from Tk code);
  history + dialogs delegated to subagents. Tk stays until parity, then
  removed. Remaining: packaging (collect-all + VC pin + SBOM/validator),
  CLI/launcher switch, MANUAL rewrite, Tk removal, Windows visual check.
- `EVENT-AWARE-001` **COMPLETE** (2026-11-17) — User-confirmed stall
  episodes: deterministic extraction, max-3 skippable questions on the
  results screen, JSON answers carried into saved Runs, gameplay stats
  excluding only confirmed loading (same AnalysisPipeline math, full
  interval+basis traceability), CLI/AI/export/history wired read-only
  where appropriate. Independent DeepSeek review: fix-first; all findings
  addressed (answers-path nesting, all-excluded stats, skipped wording,
  episodes in AI/export, history facts on worker, post-save persistence,
  extraction-version tracking). Real-data verified on the user's captures;
  the exact reported teleport case was absent from current sessions.
  Tests: 722 passed / 2 skipped (Linux).

- `WIN-BUILD-001` **COMPLETE (onedir)** (2026-11-17) — PyInstaller build
  succeeded on Windows (`dist\windows\PerfLens\PerfLens.exe`) with `--dist`
  validator OK. Dist contents verified (licenses, SBOM, PresentMon hashes,
  expected DLL set). Signature: NotSigned. Installer + clean-machine checks
  await Inno Setup 6 (human decision pending).

- `WIN-SUITE-001` **COMPLETE** (2026-11-17) — Windows suite green with
  test-only fixes (UTF-8 CSV write, POSIX-roots skip on Windows, hermetic
  WPR recovery root, xperf probe disabled in call-count tests; stale test
  pollution removed from real %LOCALAPPDATA%). Windows: 689 passed /
  3 skipped. Linux: 690 passed / 2 skipped. No product code changes.

- `RIGHTS-GAP-001` **COMPLETE** (2026-11-17) — Closed distribution-rights
  gaps after human decisions: MIT LICENSE (parumezatizu), installer license
  page switched to the project license, copyright in GUI help/`--version`/
  installer, deterministic CycloneDX SBOM with validator checks, verbatim
  license snapshots for CPython 3.12.10/Tcl-Tk 8.6.15/PyInstaller 6.22.2
  shipped via spec and installer, TraceProcessing extractor confirmed
  not-distributed (WPT DLL confirmation deferred), ADR-044, ESCALATION
  updated. Independent review: no blockers; all findings fixed. Tests: 690 passed / 2 skipped.

- `SPEC-JA-001` **COMPLETE** (2026-11-17) — User-facing specification
  (`docs/SPECIFICATION_JA.md`): what PerfLens does, how measurement works,
  bundled components and rights (PresentMon MIT; TraceProcessing EULA terms;
  .NET notices; unresolved WPT + project license items), release checklist,
  local-first data handling, honest limitations. No code changes.
- `WPR-ETL-001` **COMPLETE (test machine)** (2026-11-17) — WPR ETL pipeline
  unblocked: .NET 8 SDK installed, extractor published (non-single-file) and
  detected by the product, StutterLight profile fixed (CSwitch+ReadyThread),
  extractor guard scaled to ETL size, spec bundles wpt/ recursively,
  EULA/.NET notice groundwork recorded, analyzer pre-trace-IO bug fixed and
  verified on the user's 60 s game ETL (1 bogus candidate -> 4 credible ones).
  Release bundling of the extractor was declined (2026-11-17 human decision,
  see RIGHTS-GAP-001 and ops/ESCALATION.md). Tests: 680 passed / 2 skipped.

- `GAME-LABEL-FG-001` **COMPLETE** (2026-11-17) — Game display names and
  frame-generation tracking from live Windows measurements. Install-folder
  product labels + window titles recorded in manifests and environments;
  history/results prefer combined labels; FG on/off/unknown recorded via CLI
  flag and GUI checkbox (untouched = unknown), shown in results/history, with
  non-blocking comparison warnings. Independent DeepSeek review: no blocker;
  all majors fixed. Tests: 675 passed / 2 skipped. (Suite is now 680;
  see WPR entry above.)

- `WIN-TEST-DOC` **COMPLETE** (2026-11-16) — Added
  `docs/WINDOWS_REAL_TEST.md` with exact Windows paths, source and installer
  procedures, W1–W15 acceptance checks, evidence collection, and failure
  investigation pointers.

- `AUDIT-2026-11-16` **COMPLETE** — Efficiency and release-readiness audit.
  Measured fixes: AI prompt 1.50 s -> 0.25 s and analysis 0.44 s -> 0.09 s on
  200k rows; normalized persistence peak RSS 532 MB -> 210 MB; per-Run manifest
  locks; catalog-first/lenient history; async process enumeration; CSV
  save-as-Run for Linux history; CI workflow; version consistency; Windows
  build requirements. Remaining human decisions are in `ops/ESCALATION.md`.
  Tests: 659 passed / 2 skipped.

- `UX-001` **COMPLETE** (2026-11-16) — Usability overhaul for Windows and
  Linux. Added a first-run guide, in-app Japanese help, CSV-only analysis,
  deterministic sample mode, scrollable results with plain-language
  recommendations, Markdown reports, translated candidate reasons, and a
  user manual with screenshots. Added `perflens analyze` and fixed three audit
  findings: AI prompt failure no longer fails a completed run, history keeps
  newest runs when truncated, and Linux storage uses
  `~/.local/share/PerfLens`. Tests: 653 passed / 2 skipped; compileall,
  Windows package consistency, and diff check passed. Independent review
  results are recorded with the commit.

## P0

- `CORE-STOP-001` **COMPLETE** — Ensure a failure writing the intermediate
  `stopping` status cannot bypass shutdown of the owned PresentMon and WPR
  collectors. A regression test now injects this failure and checks both stop
  operations and the saved ETL; a simultaneous PresentMon/WPR/status failure
  also preserves diagnostics. Independent review found no blocker, major, or
  minor issue. Full suite: 429 passed, 2 skipped; package validation,
  compileall, and diff check passed.
- `ETW-PEER-ATTRIBUTION-001` **IN PROGRESS** (GitHub #2, unapproved Issue;
  this work continues under the earlier user-authorized P0 objective) — Direct
  event19 and isolated
  controls confirm DXGI42/43 failures and cross-session propagation. Supported
  counters report zero consumers in the DWM-named logger; its name exactly
  matches a prior PerfLens trial manifest. Historic exit and unique causal
  peer remain unproven; existing peers are untouched. Clean Release isolation
  restores 509/506 rows, and main-agent cloned product E2E passes all 11 checks.
  A new owned-child kill reproduces an orphan logger. The minimal
  PID-validated message-window graceful stop is implemented, independently
  reviewed and verified headless on Windows, including the original bundled
  executable;454 tests pass,2 skip. A guarded one-session counterfactual
  executor is staged; the user approved one stop of the exact legacy logger.
  Windows build and PowerShell parsing pass, but Enterprise Code Integrity
  events 3033/3077 blocked unsigned `trace_gate.exe` before the experiment.
  The initial scheduled task also exited before the runner on its integrity-SID
  lookup; that lookup is corrected, but no new task was run after confirming
  the signing block. No target STOP, observer, or PresentMon cohort ran and no
  system policy was changed. Resume through an approved Enterprise-signed
  helper build; the signed-tool route was inspected and cannot expose the
  logger GUID needed by the approved guard. Provider levels/masks and stable
  configuration are now pinned to the reviewed snapshot, and helper SHA-256
  values are pinned. The host's effective execution policy is Restricted, so
  the task retains a process-scoped `ExecutionPolicy Bypass` only to launch its
  local script; no persistent policy is changed and Code Integrity still
  blocks the unsigned native helper. Evidence:
  [counterfactual execution blocker](investigations/etw-attribution-20261007/counterfactual/EXECUTION-BLOCK-20261008.md).
  A Microsoft API review found that `QueryAllTracesW` can provide a queryable
  logger's `HistoricalContext` for handle-addressed `ControlTraceW`, but neither
  it nor the API docs promise atomic compare-and-stop or protection against
  session-ID reuse; the existing guard already stops by its pinned handle.
  Independent Luna review confirms this does not remove the check-to-STOP race.
  Recovery on October 9 confirmed only the local Linux execution environment
  rebooted; direct Windows WMI still reports a last boot of October 1. A
  read-only snapshot found matching DXGI masks and near-equal session-wide loss
  counter growth in the DWM-named and HWiNFO64 loggers, but cannot attribute
  provider events or causality. The currently observed HWiNFO64 PID 40944 has
  an October 9 `CreationDate` (timezone not recorded), after the failing
  capture; an earlier instance remains possible. The historical Event ID 4688
  query returned `query_error`; current Process Creation auditing was `No Auditing` at 09:54
  UTC and does not establish its October 7 state. No existing session changed.
  The exact unresolved boundary and recovery evidence are recorded in
  [`ETW recovery checkpoint`](investigations/ETW-RECOVERY-2026-10-09.md).
  The 12:40 bounded Event ID 19 query returned no match for 12:23–12:40 UTC;
  this is not evidence that ETW loss stopped. A 12:41:58 read-only process/WPR
  check found WPR inactive; its output was not archived, and the latest
  retained complete xperf inventory remains 12:29. A later xperf query's local
  output serialization failed, so it was excluded and not repeated. All 223
  referenced files in 45 recovery manifests verify. Exact peer attribution
  remains unresolved and the approved guarded STOP is still unperformed.
  A 12:48:41 UTC read-only Windows process-memory query completed, but its raw
  output was not persisted after a local path-resolution error. The normalized
  summary reconstructed from the completed tool response reports 19 `sshd.exe`
  processes totaling 319.3 MiB working set / 53.8 MiB private bytes. This
  point-in-time result neither explains the earlier 21 GiB report nor attributes
  ETW loss. Because the inventory ran over SSH, its `sshd.exe` transport
  process may be part of that aggregate; individual rows are unavailable to
  separate it. The query was not repeated; the summary's evidence limitation is
  explicit. All 232 entries across 47 local recovery manifests verify.
  After the forced local-session restart, a new read-only Windows snapshot at
  13:02 UTC confirmed Windows itself did not reboot (last boot remains Oct 1),
  WPR is inactive, and 40 loggers remain. Only WindowsUpdate_trace_log
  disappeared since 12:29; no logger was added. The DWM-named logger,
  HWiNFO64, and PMService remain. DWM/HWiNFO session-wide Events Lost were
  1,149,424,149/205,718,700 with all buffers free and zero buffer-loss counts;
  PMService remains zero. The current process recheck found
  PresentMonSharedService, HWiNFO64, RadeonSoftware, and SSH processes
  (including its query chain), but no PresentMon-x64, WPR, xperf, or trace-gate
  process. These are current-state observations only. An independently
  reviewed all-session scan of the saved Event 19 CSV found 71,694 rows;
  DXGI 42/43 `STATUS_NO_MEMORY` notices appear only in DWM/RSX/Standard rows
  in that retained output, with 257 target PID/TID notices per event/session.
  This does not uniquely attribute the loss or prove other sessions had no
  loss. Review also found the approved STOP runner does not compare its
  current peer set with the full October 7 peer set; RSX occurs in the old
  notices but not the latest inventory. The plan and generated probe inputs
  now limit any successful STOP result to current conditions. The helper
  remains blocked before STOP by Enterprise Code Integrity; no existing
  session was changed. All 248 files across 50 recovery manifests verify.
  After local recovery, a read-only Windows metadata query reconfirmed that
  the October 7 observer, Standard, and Independent ETL files remain present
  with their original sizes and modification times. Their contents were not
  rehashed or replayed, so this restores access but adds no causal evidence.
  Hashes for the query record are retained in the local recovery directory.
  A later read-only inventory found Intel `PresentMonSharedService` PID 4772
  still running from its October 1 process creation, with one `PMService`
  realtime consumer in the saved October 7 14:30 sample; this establishes
  historical presence, not DXGI loss attribution. The AMD-signed
  `PresentMon-x64.exe` process is under Radeon Software and started October 9,
  so it postdates the incident. In the 11:34–11:37 UTC snapshot, 13 `sshd.exe`
  instances totaled 220.09 MiB working set / 36.68 MiB private bytes; this
  earlier point-in-time inventory does not reconstruct the earlier 21 GiB
  observation. No existing process, service, or session changed.
  Post-restart read-only recheck at 11:51 UTC confirmed WPR inactive and the
  DWM-named, RSX, HWiNFO64, and PMService loggers still present. DWM/RSX/HWiNFO
  session-wide loss counters rose by 12,391,364 / 12,386,576 / 11,649,097 over
  about 988–990 seconds, while PMService remained at zero; this is not event-level
  or peer attribution. All 136 entries in the 31 recovery manifests verify.
  The approved guarded STOP remains unperformed because the unsigned helper is
  rejected by Enterprise Code Integrity.
  A 12:00 UTC read-only Windows query after local recovery again reports WPR
  inactive and the DWM-named/RSX/HWiNFO64/PMService loggers present. Over
  approximately 561 seconds (exact xperf read times were not recorded) their
  session-wide Events Lost counters rose by
  6,862,000/6,859,297/6,451,603/0 with zero buffer-loss counters. This
  confirms ongoing aggregate loss only; it does not attribute the October 7
  missing DXGI events. The first query's UTF-8 decoding failed after the
  command returned and is preserved as inconclusive; a separate CP932-aware,
  byte-preserving retry succeeded. All 145 entries in 33 available recovery
  manifests verify. Existing processes and ETW sessions were not changed.
  A later full read-only xperf inventory comparison (11:51 vs 12:06 UTC) found
  the same 42 logger names/IDs and no change in compared buffer-sizing, mode,
  provider-mask, flush, age, or filename fields. DWM, RSX, and HWiNFO64 all
  enable DXGI at level 0xff and show high session-wide cumulative loss;
  Discord's DXGI level-0x4 IndependentSession shows zero loss. This is only a
  current correlation, not per-provider attribution or proof of the October 7
  peer. A 12:09 read-only process query found WPR inactive, Intel
  PresentMonSharedService and HWiNFO64 running, 13 sshd processes, and no
  wpr.exe/xperf.exe/trace_gate.exe/PresentMon-x64.exe process; the SSH count
  includes the two-process chain created for that query. All 159 entries in 35
  available recovery manifests verify; raw recovery snapshots remain local.
  The approved guarded STOP is still unissued and P0 remains unresolved.
  A 12:15 five-session PDH attempt returned `0xC0000BC6`; its header has six
  fields but its data row has ten values, so it is preserved as invalid and
  none of the values is attributed. A separate 12:16:27 targeted six-counter
  read succeeded: DWM-named consumers=0/loss=1,143,258,324, HWiNFO64=1/
  200,170,190, and PMService=1/0. These session-wide counters identify no
  provider/event or consumer process. All 173 files in 37 recovery manifests
  verify; no Windows state changed. The identity-guarded STOP remains
  unperformed pending an approved signed helper. Independent Luna review
  rechecked raw output and manifests; no blocker, major, or minor issue found.
  A 12:23 read-only complete logger inventory found 41 sessions vs 42 at 12:06:
  RSXTraceSession and discord_game_perf are absent, WindowsUpdate_trace_log is
  newly present, and the other 40 names/IDs match. DWM and HWiNFO remain with
  broad DXGI masks, all buffers free, zero buffer loss, and rising session-wide
  event-loss counters; PMService remains at zero. Three PDH attempts for the
  disappeared RSX/Discord counter paths comprised one malformed-path query and
  two byte-identical invalid-data retries; none of their values was used. The
  second retry duplicated the first corrected query and added no evidence. WPR
  is not recording; selected process inventory found Intel
  PresentMon service, HWiNFO64, RadeonSoftware, and 17 sshd processes. This is
  state correlation only, not peer/event attribution; no state was changed.
  There are 201 verified files in 41 recovery manifests. Independent Luna
  review found no blocker or major issue; wording corrections were applied.
  A fresh read-only ~12:29 inventory found the same 41 logger name/ID pairs
  and WPR still inactive. Offline comparison found provider Trace Flags and
  non-runtime logger settings equal at both snapshots; it cannot rule out a
  transient change-and-revert. DWM Events Lost
  increased by 343,080 and HWiNFO64 by 333,297 from the ~12:23 snapshot; both
  retained 256 free buffers and zero
  logged-buffer loss, while PMService stayed at zero. No loss rate or
  provider/event attribution is inferred. Selected process categories/counts
  were stable (PresentMonService, HWiNFO64, RadeonSoftware, 17 sshd; no
  wpr/xperf/trace_gate/PresentMon-x64), while the transient SSH query PIDs
  changed. No pre-existing target process or ETW session was controlled; the
  query spawned temporary collection processes. The new snapshot is awaiting
  independent review. All 207 files referenced by 42 recovery manifests
  verify by SHA-256.
  A 12:35 read-only six-counter PDH query succeeded: DWM consumers=0 / Events
  Lost=1,144,544,136, HWiNFO64=1 / 201,344,866, PMService=1 / 0. Consumer
  counts match 12:16; identities remain unknown. Loss is session-wide, and no
  precise rate or provider/event attribution is inferred. All 213 entries in
  43 recovery manifests verify by SHA-256; raw files remain local/untracked.
  Additional bundled baseline is zero rows in3 runs; independent504 rows/loss0.
  Candidate dependencies/notices/SBOM stage is reviewed outside the product;
  main Linux schema/self-test and Windows deployed self-test pass6 negative
  cases. Runtime/complete dependency/OS/packaged GUI acceptance remain open.
  Same-run diagnostic main repeat passes11 checks/208 strict rows/zero loss;
  hitch1,809.272ms includes266.9872ms CPU span and1,510.9257ms callback-before
  delivery. Other processing/output tails persist; unique flush cause remains
  unproven. Independent6.1-sol/medium review has no blocker/major/minor.
  New own-session periodic FLUSH comparison passes in both orders:4 runs each
  210 strict rows/loss0/normalstop/loggerabsence; callback median1.217/1.222s
  OFF vs0.152/0.151s ON, hitch total1.739/1.745s vs0.427/0.457s. ETW buffer
  delivery contributes substantially; unique timer causation/older tails remain
  unproven. Diagnostic22 tests and final6.1-sol/medium evidence review pass.
  Historical cleanup, fingerprint recovery
  and parent-crash watchdog need separate contracts. Binary adoption still
  needs OS-floor and package gates; remaining older output-tail attribution
  and real-game overhead need separate validation. CPUStartQPC is distinct from
  Present start; offline replay now matches269 rows and CSV SHA. Evidence:
  [ETW-ATTRIBUTION-2026-10-07.md](investigations/ETW-ATTRIBUTION-2026-10-07.md).
  Earlier investigation history: continue read-only investigation of
  which active peer session/provider can explain the standard realtime loss.
  The matched logger-mode A/B now reproduces in both run orders and places the
  missing target DXGI sequence before PresentMon's callback. A provider query
  found that LoggerIds 40–42 each enabled DXGI for 53 process registrations
  plus one pre-enabled instance, with different filters; this shows shared
  enable configuration but not event arrival, session ownership, or which
  logger caused loss. Saved build scripts and run reports now verify the A/B's
  sole functional source difference and the runtime logger modes. A 2026-10-07
  read-only snapshot found zero loss in Discord's independent DXGI session and
  high aggregate loss in the DWM-named and AMD-associated RSX sessions; AMD's
  process explicitly names RSXTraceSession. The DWM session creator remains
  unidentified, and available Security/Task Scheduler records did not resolve
  it. A follow-up read-only time series found DWM and RSX loss counts rising
  within tens of events of each other across three intervals; this suggests
  shared high-rate traffic but does not attribute the loss. Logger thread IDs
  resolve to System PID 4 and do not identify session creators. Reprocessing
  the saved ETL found target DXGI 42/43 are Level 0 (`LOG_ALWAYS`); the ETL
  exporter renders `Keyword=0x2`, while the raw callback TSV records
  `0x8000000000000002`, an unexplained representation difference. Discord's
  level 4 alone therefore does not rule them out. A corrected direct DXGI
  dual-sink repeat on 2026-10-07 confirmed the DWM-named and RSX peers active
  before and after both runs. Standard mode had no target 42/43 in callback or
  same-session ETL, 1,892 session-wide lost events, and zero lost buffers;
  IndependentSession recorded 238 of each in both streams with zero loss.
  DWM/RSX counters rose at similar rates in both runs. The earlier
  `found=false` peer values came from a spacing-sensitive parser bug and are
  invalid; they do not establish peer absence. Active overlap and logger-wide
  counters still do not establish causation or identify provider/event loss.
  At 12:04:35–12:04:51 UTC, read-only sampling found DWM/RSX counters increasing
  by 64,332/64,318 events, with zero buffer loss; DWM showed all 256 buffers
  free and no new buffers written. Discord remained at zero loss. AMD
  PresentMon was in Session 3 and Intel's service in Session 0; the DWM logger
  creator remains unknown.
  Pinned upstream PresentMon v2.5.1 uses separate live logger and offline ETL
  paths and does not set IndependentSession. Next continue read-only
  creator/consumer attribution and investigate ETW delivery without changing
  peer state. Do not stop or reconfigure existing DWM/RSX/vendor sessions; if
  identification requires such an intervention, stop at a concrete experiment
  design for user review. Recovery on 2026-10-09 found current DWM and HWiNFO
  logger-wide loss counters rising by nearly identical amounts; both currently
  enable the same DXGI mask, but the counters do not identify the event or peer.
  The currently observed HWiNFO64 process started October 9 according to its
  timezone-unspecified process timestamp; this current instance cannot explain
  the October 7 capture, while an earlier instance remains unknown.
  The bounded October 7 Event ID 4688 query returned `query_error`; `auditpol`
  reported Process Creation as `No Auditing` at 09:54 UTC, which does not prove
  the October 7 audit setting or HWiNFO's presence. The exact peer remains
  unknown; details are in
  [ETW recovery checkpoint](investigations/ETW-RECOVERY-2026-10-09.md). Next
  read-only continuation: the saved sequence has now been correlated against
  the exact ETL clock headers and probe source. All three sessions used
  `ClientContext=2` / `ClockType=0x2` (System Time, not QPC). Every target
  event 42/43 has one time-near Event19 for DWM, RSX, and Standard, with the
  recorded timestamps ordered DWM→RSX→Standard for all 257 events per ID; a
  known same-status control records its known failing sink before healthy
  Standard in 141/141 pairs. Independent raw-row review caught a generic CSV
  schema shift: Event 19 omits the Type cell, so its PID/TID are zero-based
  indices 8/9, not the ordinary DXGI indices 9/10. Re-parsing confirms exact target event-ID
  and producer PID/TID (42724/2300) matches for all 257 events per ID in all
  three sessions, with unique rows and no ties. Microsoft warns System-Time
  timestamps may not order high-rate events precisely; all three sessions
  report loss and no unique source Activity ID exists. DWM is the strongest
  earliest-notice lead, not a proven unique cause; no peer was touched. A
  fresh 10:44 UTC read-only snapshot again found WPR inactive,
  DWM/HWiNFO/PMService present, and RSX absent. DWM/HWiNFO session-wide loss
  rose by 386,134/386,116 over roughly 19m39s; PMService stayed at zero, and
  all buffers were free at the snapshot. This is shared-counter correlation,
  not provider/event attribution. A 10:47 PDH sample showed realtime
  consumers DWM=0, HWiNFO=1, PMService=1; their counters then grew by
  57,409/57,406/0 over about 175 seconds. A process-memory point sample found
  no sshd.exe near 21 GB (maximum 11.8 MiB Working Set / 3.0 MiB Private
  Bytes). This is current state, not historical cause evidence. The bounded
  Resource-Exhaustion log search
  returned zero matching records; a Japanese no-match exception was
  mislabeled `query_error` by its English-only classifier. It does not rule
  out unlogged memory pressure. Microsoft documentation and the saved
  no-consumer control confirm the root mechanism: a failed provider write in
  one enabled non-independent session can suppress the event in other
  non-independent sessions; the matched PresentMon A/B shows this occurs
  before its callback and produces the zero-row live CSV. The control records
  141 losses in both the known failing session and healthy Standard, none in
  Independent, then delivers the next 16 events to both healthy sessions after
  disabling the failing provider. This proves the propagation mechanism, not
  which existing peer initiated the October 7
  failures. Event 19 metadata calls the reported status
  `STATUS_NO_MEMORY`, but it does not attribute a failure stage or peer, and
  it is not proof of global RAM exhaustion. No synchronized host-memory
  counters cover the capture. The DWM-earliest notice uses System Time and is
  not unique causal evidence. A later offline parse of the saved no-consumer
  control finds `Small` before `HealthyStandard` in all 141 System-Time pairs,
  but the source also starts `Small` first; this ordering is confounded and
  does not identify the initiating sink. Exact-peer attribution remains
  **BLOCKED**:
  Enterprise Code Integrity rejected the unsigned guarded helper before
  STOP. Do not substitute a name-only stop or bypass signing policy. Next
  **READY** step: obtain an approved Enterprise-signed helper for the already
  scoped identity-guarded experiment, or present a separately reviewed,
  identity-safe alternative for user approval. No existing peer was touched.
  Details and file hashes are in
  [ETW attribution investigation](investigations/ETW-ATTRIBUTION-2026-10-07.md).
  Recovery validation after the local OS restart passed 17 focused
  counterfactual tests, 600 core tests (2 skipped), 34 ETL tests, and the
  integrated suite (634 passed, 2 skipped); package consistency, compileall,
  and diff checks passed. Independent review found no remaining blocker,
  major, or minor issue after the runner began recording that its one-way STOP
  result cannot establish historical October 7 attribution. Fifty local
  recovery manifests covering 248 files verify. Windows runtime STOP remains
  unexecuted because the unsigned helper is blocked before execution. Recovery
  changes are pushed as `dc15ce59057a382f68542629f5aa6ae9f84941e3`; Issue #2
  remains open and the next safe work is read-only historical evidence/source
  review while an approved signed-helper path is unavailable.
- `SRC-002` **IN PROGRESS** (GitHub #1 is unapproved; no new Issue authority) —
  Review the exact upstream session-mode change
  and integration/package behavior before changing the bundled binary. The
  reverse-order A/B confirms the IndependentSession result, and an isolated
  PerfLens clone passed live CSV, candidate, WPR extraction, and partial
  CPU/disk correlation checks. Saved build inputs and reports verify the
  source-level mode difference and actual logger flags. The official packaged
  binary remains unchanged. Redistribution and package verification remain;
  the exact competing ETW session/provider is unknown.
- `PKG-001` **PARTIAL** (GitHub #4, unapproved) — 2026-12-03: PyInstaller
  bundle built at `437c315` on Windows 11 with the pinned toolchain
  (PySide6/Qt 6.10.3, PyInstaller 6.22.2); 853 passed / 8 skipped; validator
  OK; artifact/QML hashes recorded; PresentMon hash + Authenticode verified;
  packaged exe launches non-elevated. Inno Setup 6.7.3 (user-scope) now
  compiles `PerfLens-Setup-0.2.0.exe` after fixing a real `Excludes` quoting
  bug; silent install/reinstall/uninstall pass non-elevated (user data kept).
  Remaining: code-signing certificate (none), clean-user/VM E2E with
  measure/history/re-analysis/comparison, Windows 10, legal SBOM review.
  The notice/SBOM gap for OpenSSL 3.0.16, zlib 1.3.1, SQLite 3.49.1 and
  libffi is closed (verbatim snapshots + hashes + NOTICE + SBOM + installer
  entries); the VC runtime is a Microsoft redistribution notice only.
  Remaining: code-signing certificate, clean-user/VM E2E, Windows 10, legal
  review. Record: `docs/PKG-001-2026-12-03.md`.

## P1

- `ETL-ANALYSIS-INTEGRATION-001` **IN PROGRESS — Phases 0–2 implemented**
  (GitHub #16, approved and open; retain the existing Phase 0–2 scope) — Phase 0 is complete and reviewed.
  Phase 1's packaged shared core, safe result DTO, quality reporting, and CLI
  goldens preserve all five outputs on a real Light export. Phase 2 adds bounded
  export snapshot analysis, a separate post-stop derived Artifact, historical
  reuse or hash-verified private-scratch re-extraction, and current/history GUI
  summaries. The #17 input-quality fix also makes semantically rejected DPC
  intervals visible to product quality; negative-evidence A/F are withheld,
  while a surviving observed G remains with an incomplete-input limitation.
  The #17 confidence review found that a withheld category could retain the
  analyzer's confidence as though it described the final classification. The
  DTO now preserves `confidence` as the analyzer value and adds
  `product_confidence` for the gated product result. Withheld results use
  unknown product confidence; fully supported results retain their confidence;
  partially withheld mixed results and observed G with incomplete DPC input
  cap high product confidence at medium. The GUI labels both values. Product
  schema/producer v3 prevents stale v2 artifacts from being treated as current
  while preserving old artifacts in history. V3 cache validation requires all
  quality rows and rejects G when DPC is missing or empty. Linux root suite:
  543 passed / 2 skipped; ETL suite: 34 passed; combined suite: 577 passed / 2
  skipped. Focused Linux tests pass; a saved 16 MiB Windows ETL completed
  extraction, product persistence, and history reuse with the existing local
  extractor. The Windows fixture is not real-game acceptance. The old analyzer
  failed on the 175 MiB export under 6 GiB and 8 GiB address-space caps while
  loading `ready_threads`. The later #17 compact-path replay completed under
  bounded resources at 419,532 KiB peak RSS; four CSVs match the historical
  outputs, while the saved Markdown report uses an older format. Five-artifact
  parity against that report and arbitrary-input memory bounds remain
  unverified; no uncapped replay was made. Missing evidence and unknown circular coverage remain
  unknown, not negative evidence. Work was independent of the active P0; no
  existing ETW session was changed. Phase 3 Deep collection, redistribution,
  release, and existing ETW intervention are outside authorization. Design and
  evidence: [`ETL analysis integration`](../docs/ETL_ANALYSIS_INTEGRATION.md).
- `REAL-E2E` **PHASE A PREPARATION AND DATA-QUALITY VALIDATOR COMPLETE; PHASE B GATED**
  (GitHub #12, approved; keep Issue open) — The read-only ETW/WPR audit, OFF /
  PresentMon-only / PresentMon+WPR run card, and evidence validator are ready.
  The validator binds condition C to its Run Manifest, PresentMon status/CSV
  hash, WPR quality record, ETL Artifact ID/size/SHA-256, checked-in profile
  hash, successful WPR lifecycle/start confirmation, measured zero event and
  buffer loss, and a WPR window covering the PDH sample window. QPC timestamps
  are compared only through measured QPC-to-UTC anchors; the same bounded,
  SHA-256-verified CSV byte snapshot feeds QPC scanning and frame analysis, and
  verified frame CSVs are cropped to the PDH window. Any skipped frame row
  marks frame metrics partial and blocks frame comparisons. Each sample output
  has a unique `capture_id`,
  including OFF; duplicate Run/capture IDs are rejected, while older schema-v2
  records without the ID remain readable but partial and ineligible. Reused
  WPR instance names, ETL Artifact IDs, or ETL hashes invalidate every C run
  that shares them. Per-sample QPC/elapsed/interval agreement is validated.
  Interrupted, partial, unknown, or invalid input cannot make the affected
  comparison acceptance-eligible. Sampler/status/profile/CSV reads are bounded;
  ETL hashing defaults to 1 GiB per Run and is capped at 16 GiB per Run, so
  offline disk I/O grows with the number of submitted WPR runs. Independent
  follow-up review found no blocker, major, or minor findings. Negative loss
  counters are invalid; Run diagnostics and WPR quality must agree on lifecycle
  errors. Linux validation: root suite 600 passed / 2 skipped, ETL/CLI suite 34
  passed, combined suite 634 passed / 2 skipped. Windows package consistency,
  `compileall`, and a current Windows-host PowerShell syntax parse passed. The
  earlier Windows no-workload
  sampler smoke is not a game-overhead measurement. Exact `wpr.exe` start/stop
  and TraceProcessing process CPU remain unavailable; no system-wide delta is
  used as a substitute. No new game/WPR capture or live ETW query/change was
  performed. Game-time CPU, local saturation, frame regression, memory
  pressure, and capture loss remain unmeasured. The active P0, game title/scene/
  API/anti-cheat details, and separate explicit approval still gate Phase B.
- `ETL-SCALE-001` **IN PROGRESS** (GitHub #17, approved; keep Issue open) —
  The compact CLI/product route now stores ready, schedule, and DPC rows in
  private bounded SQLite scratch, streams DPC hitch seeds during clustering,
  and preserves the legacy detail-bearing `analyze()` API and CLI outputs.
  A dense synthetic case with 30,000 DPC rows / 90 candidates reduced peak RSS
  by 49.87 MiB (42,049,536 vs 94,339,072 bytes), with identical hashes for all
  five outputs and about 0.136 seconds more CPU time. The final reviewed-code
  replay of the 175 MiB saved Raw export completed with 431 candidates in
  115.76 seconds wall / 115.68 seconds CPU, with 419,532 KiB peak RSS under
  1.5 GiB address-space, 480/520-second CPU, and 720-second wall caps at low
  priority. All four CSVs matched the saved outputs; its `report.md` is from a
  prior format already superseded in the committed analyzer. One invalid DPC
  fragment was ignored as reported. Independent review found and the code/test
  now fixes a negative-relative-timestamp grouping mismatch; the Raw-level
  regression compares all five outputs byte-for-byte. The two independent
  review findings in comment `6062573872` were reproduced and fixed: invalid
  DPC intervals now mark structured input quality incomplete without changing
  legacy CLI hashes/classifications, and default pytest discovery now collects
  both test directories. A product fixture verifies A/F withholding, valid
  observed G retention with `input_quality_incomplete`, and v1-artifact
  invalidation without deleting history. The additional review in comment
  `6070115691` reproduced analyzer confidence persisting after product gates
  withheld A/F and showed G/high with incomplete DPC input. The product DTO
  now separates analyzer `confidence` from `product_confidence`; product
  unknown uses unknown confidence, fully supported classifications retain
  confidence, and partial mixed/G evidence caps a high product value at
  medium. The GUI labels both values. Schema/producer v3 forces v2 artifact
  reanalysis without deleting history; cache validation rejects missing
  quality rows and G with missing/empty DPC. Final Linux counts: root suite
  543 passed / 2 skipped; ETL suite 34 passed; combined default gate 577 passed
  / 2 skipped (579 collected). Package consistency, compileall, and diff check
  pass. Independent Luna review found no blocker, major, or minor issue. The
  confidence update was committed and pushed as
  `d761f0f68110df9fcb0c4a286de0c1a315c06d35`; see [Issue #17 results](https://github.com/Parumezatizu/PerfLens/issues/17#issuecomment-6070329937)
  and [Issue #16 cross-reference](https://github.com/Parumezatizu/PerfLens/issues/16#issuecomment-6070332656).
  Other retained
  event/timeline/result collections still scale with input or output size, and
  SQLite page limits are not an OS disk quota. Existing product limits remain
  unchanged. See
  [`ETL analysis scaling`](../docs/ETL_ANALYSIS_SCALING.md). Capture-time
  overhead under #12 remains a separate metric and gate.
- `ETL-RETENTION-001` **OPEN** — Determine what retained-time extent can be
  reported from the circular Memory ETL without presenting event min/max or
  session bounds as proof of continuous provider coverage. TraceProcessing
  session metadata does not identify the oldest retained event; any extracted
  event extent must remain explicitly distinct from complete coverage.
- `TIME-001` — Preserve QPC frequency and versioned time semantics through
  import, normalization, and history reanalysis so the same Raw CSV produces
  the same timestamps and Run start time represents capture start. Includes
  the legacy-import `process.started_at` fallback (a game launched yesterday
  can date today's import), noted 2026-11-17.
- `QUALITY-001` — Carry capture loss, clock, target, and ETW coverage quality
  through historical analysis, comparison, and Raw-free exports; state when
  ETW evidence was not rebuilt.
- `STORE-CONCURRENCY-001` — Prevent concurrent writes to the same Run from
  both succeeding while one Artifact reference is lost from the manifest.
  Scope is currently process-local (threading.RLock); cross-process writers
  can still interleave read-modify-write on the manifest (2026-11-17
  external review, minor). Fix with a cross-platform per-Run file lock or an
  enforced single writer, with a two-process regression test.
- `CATALOG-FRESHNESS-001` — History trusts the SQLite catalog when
  catalog/disk Run counts match, so replacing a Run, editing a manifest, or
  corrupting one goes unnoticed until counts change (2026-11-17 external
  review, minor). Validate a manifest-ID/fingerprint generation instead, with
  regressions for equal-count replacement and changed/corrupt manifests.
- `WPR-OWNERSHIP-PERSIST-001` — A failed ownership-record state transition
  is swallowed (`_update_ownership_record` returns silently) while start
  reports success; stop/exit-cleanup then reject the leftover `starting`
  record without telling the user a manual WPR session may remain
  (2026-11-17 external review, minor). Surface an explicit ownership-
  persistence/manual-recovery warning while keeping foreign-session
  protection fail-closed.
- `B-004` **PARTIAL / BLOCKED** — Durable owner identity and stale-session
  recovery pass the Windows abrupt-kill test, and a live same-name foreign
  logger with only a `starting` marker remains untouched. The JSON owner record
  is not an OS-attested proof: a hostile process running as the same Windows
  user could forge a `recording` record, while WPR exposes no independent owner
  PID. Strict foreign-session protection therefore needs an OS-protected
  ownership authority or a policy that leaves unverifiable recovery manual.
## P2

- `SRC-001` — Add HWiNFO import normalizer after format and redistribution
  review.
- `SRC-003` — Add Linux collector/fixture path.
- `AUTO-001` — Add repeatable capture presets, safe exports, and local rules.
- `REMOTE-001` — Design optional Windows Collector to Linux service upload.

## GitHub Issue reconciliation (checked 2026-10-08 14:19 UTC)

All 16 open Issues were listed; #12, #16, and #17 were read with their
comments. All three carry the `approved` label at this check. Existing #16
Phases 0–2 remain; no Phase 3 scope or other new #16 work was adopted. Other
Issues remain audit or backlog references and do not authorize implementation.
Issue #1/#2 work already in
progress continues only under the earlier user-authorized P0 objective; no new
Issue interrupted it.

| Issue | Label | Backlog relation / handling |
| ---: | --- | --- |
| #1 | P0, unapproved | `SRC-002`; existing objective, no new Issue authority |
| #2 | P0, unapproved | `ETW-PEER-ATTRIBUTION-001`; existing objective, no new Issue authority |
| #3 | P0, unapproved | FLUSH and callback-delay evidence is recorded under the active ETW P0; real-game overhead and remaining acceptance are open |
| #4 | P0, unapproved | `PKG-001`, blocked on Windows package/release gates |
| #5 | P1, unapproved | `TIME-001` |
| #6 | P1, unapproved | `QUALITY-001` |
| #7 | P1, unapproved | `STORE-CONCURRENCY-001` |
| #8 | P1, unapproved | `ETL-RETENTION-001` |
| #9 | P1, unapproved | `B-004`, partial/blocked |
| #10 | P1, unapproved | `SESSION-AI-FAIL`; audit reference only, not yet approved |
| #11 | P1, unapproved | `HISTORY-LIMIT`; audit reference only, not yet approved |
| #12 | P1, approved | `REAL-E2E`; Phase A audit/run card and bounded fail-closed data-quality validator complete; Linux gates 600/2, 34, combined 634/2; no new game/WPR run; active P0, game details, exact WPR/TraceProcessing process CPU, and separate explicit approval gate Phase B |
| #13 | P1, unapproved | `TRACE-LICENSE` / B-003; human redistribution review remains required |
| #14 | P2, unapproved | `PERF-CSV`; audit reference only, not yet approved |
| #15 | P1, approved at receipt; now closed | `GITHUB-ISSUE-WORKFLOW-E2E-001`, completed as `bb9dd08` |
| #16 | P1, approved and open | `ETL-ANALYSIS-INTEGRATION-001`; Phases 0–2 remain implemented; DPC semantic-partial quality gate is strengthened with #17 commit `bb03837907a5f4e5e4a2192071f1feedacbd007f`; Windows saved-ETL integration passed; Phase 3 remains outside scope; [review follow-up](https://github.com/Parumezatizu/PerfLens/issues/16#issuecomment-6063391763) |
| #17 | P1, approved and open | `ETL-SCALE-001`; implementation commit `918c46587b80683fc0887994a0e48341ef4e4ac6` pushed; final bounded 175 MiB Raw replay completed at 419,532 KiB peak RSS; four CSVs match saved outputs and saved report uses an older format; arbitrary-input memory remains unbounded; review findings #6062573872 reproduced and fixed in `bb03837907a5f4e5e4a2192071f1feedacbd007f`; pytest discovery and quality-gate update committed/pushed as `c1205a5`; [review follow-up](https://github.com/Parumezatizu/PerfLens/issues/17#issuecomment-6063389345); [prior result](https://github.com/Parumezatizu/PerfLens/issues/17#issuecomment-6061962635); keep capture-time CPU work in #12 separate |

When a task is completed, move it to the completed section with the commit
hash and add the next task to `READY`.

## Completed

- Audit P-01/P-03/T-01/D-04 (`6783d91`) — isolate the developer extractor from release
  bundles and installers, validate shipped QML, close captures during Qt
  startup/shutdown races, and correct ETW boundary and overlap accounting.
  Windows build and live-capture verification remain pending.

- `GITHUB-ISSUE-WORKFLOW-E2E-001` (GitHub #15) — Verified the approved-Issue
  intake, backlog mapping, local documentation work, review, normal Push, result
  comment, and Close. At intake, #15 was the only approved Issue among 15 open
  Issues; no unapproved Issue was implemented and the active P0 ETW task was
  preserved. The active-CLI-only polling rule was confirmed. Current auth and
  the clean pre-work tree were checked; credential invalidation and artificial
  Git-conflict injection were not performed. Commit `bb9dd08`; Issue result:
  https://github.com/Parumezatizu/PerfLens/issues/15#issuecomment-6053185408.

- `GITHUB-ISSUE-WORKFLOW-001` — Applied `AGENTS.md` update from `175f33a`
  using an inspected fast-forward; confirmed GitHub authentication and zero open
  Issues. No task was injected or reordered; existing P0 ETW peer attribution
  remains active. State, backlog, and changelog synchronized.


- `GITHUB-001` — Connected Private `Parumezatizu/PerfLens`, preserved100 commits
  on master and verified normal Push/local-remote SHA at19431c6. Added reviewed
  ignore boundaries and `docs/GITHUB_WORKFLOW.md`; no force/history rewrite.

- `ETW-COVERAGE-001` — Prevent unsupported ETW absence claims. Counter-evidence
  requires explicitly complete retained coverage, verified zero event and
  buffer loss, complete normalization, and a correlation window fully inside
  capture bounds. Stutter Light's circular ETL remains retention-unknown, so
  its report is partial while positive observations are preserved. Independent
  review found and verified the partial-window boundary fix; no blocker, major,
  or minor issues remain. Full suite: 434 passed, 2 skipped; package
  validation, compileall, and diff check passed; commit `79c10c4`.

- `WIN-001` — Isolated the direct cause of the controlled short-run live
  PresentMon zero-row result: the first completion synchronization marks
  pending Presents with PresentMon's internal lost reason 8. A zero-loss
  diagnostic run marked all 314 target frames and wrote no CSV; runs continuing after the barrier wrote
  271 or 475 target rows, including the injected hitch. The triggering DxgKrnl
  event was matched against an independent ETL. A matched ETW mode A/B then
  showed that standard realtime mode lost 23,239 events and received none of
  the target DXGI event 42/43 callbacks, while the IndependentSession variant
  received the full target sequence, reported zero loss, and emitted 270 rows.
  A reverse-order repeat confirmed the result: IndependentSession first
  received 267 callbacks for each target DXGI event and wrote 265 rows;
  standard realtime second received zero despite 269 of each in the independent
  ETL and reported 29,845 lost events by end of capture. In the independent
  run, source-timestamp inter-event intervals in the live callbacks and ETL
  agreed within 0.5 microseconds. An isolated
  PerfLens clone using the diagnostic variant passed live/Raw CSV, one
  candidate-to-row join, WPR ETL extraction, and partial correlation with
  available CPU/disk data. The packaged binary remains unchanged; read-only
  peer attribution and package verification continue under
  `ETW-PEER-ATTRIBUTION-001` and `SRC-002`. Evidence is in
  `ops/investigations/WIN-001-2026-10-06.md`.

- `ETL-ANALYSIS-001` — Inventory Store/legacy WPA tooling, build a read-only
  Windows TraceProcessing extractor, and create a reusable Ubuntu analyzer;
  extracted and classified the 2026-10-02 WPR trace, then added symmetric
  edge trimming, invalid DPC timestamp handling, and >=80%-coverage CPU-bin
  context filtering with corrected candidate-rate exposure. The filtered view
  retains 412 candidates; capture-specific raw and report files remain in
  ignored `artifacts/wpr_etl/`; commits `c6c8391`, `30845ac`, and `b08c37e`.

- `FOUNDATION-001` — v0.2 Windows capture, bundled PresentMon, session storage,
  deterministic CSV analysis, AI handoff, and packaging definitions.
- `ANALYSIS-001` — PresentMon CSV quality-aware normalization and compatibility
  tests, commit `f313c2c`.
- `DOCS-001` — Platform architecture proposal and autonomous project records,
  commit `8442c0c`.
- `PLAT-001` — Source-neutral domain models, pipeline ports, legacy mappings,
  validation, and contract tests, commit `19dddd4`.
- `PLAT-002` — Immutable filesystem ArtifactStore, versioned Run manifest,
  SHA-256/size revalidation, and safe URI handling, commit `f14799c`.
- `PLAT-003` — Rebuildable SQLite Run/Artifact/Environment/Machine metadata
  catalog with schema rejection, transactional rebuild, and no raw bytes in
  the database, commit `ba22abd`.
- `ANALYSIS-002` — Versioned metric definitions and a deterministic
  `NormalizedDataset` → `AnalysisReport` adapter with evidence-backed
  `DerivedMetric`/`Event` read models, commit `1e567a2`.
- `NORM-001` — PresentMon CSV stream normalizer to canonical Samples with raw
  Artifact provenance and bounded normalization quality Event, commit
  `8d1e97c`.
- `REANALYZE-001` — Read-only Raw Run → Normalize → Deterministic Analysis
  service with Environment and evidence provenance validation, commit
  `1489651`.
- `IMPORT-001` — Read-only v0 SessionStore compatibility importer with
  immutable Run/Artifact output, source fingerprint checks, optional-file
  support, and safe rollback/preflight behavior, commit `bbaeffe`.
- `REPORT-001` — Deterministic normalized-dataset and analysis-report JSON
  Derived Artifacts with Run-scoped IDs, provenance retention, idempotent
  persistence, and derived-only rollback, commit `3b28d03`.
- `INTEGRATE-001` — Additive capture completion bridge from the existing v0
  session files to Run/Raw/Normalized/Analysis Artifacts, enabled by default
  in GUI/CLI with failure warnings and v0 compatibility, commit `6dfce0e`.
- `COMPARE-001` — Deterministic same-machine A/B comparison of Run snapshots
  and AnalysisReports with definition checks, explicit missing-data warnings,
  evidence retention, and no Raw Storage access, commit `aab6b42`.
- `VIZ-001` — Source-neutral session-browser and frame-time read models with
  provenance validation, quality/stutter markers, deterministic decimation,
  and no CSV or Collector access, commit `9bc21fc`.
- `VIZ-002` — Post-capture Tkinter frame-time chart over the immutable read
  model, with v0 fallback on platform/view failure and no capture-time drawing,
  commit `b4ab9d6`.
- `VIZ-003` — Manifest-backed local session browser that displays only
  Run/Environment/Machine/Artifact metadata and closes before capture, commits
  `9218181` and `7028d37`.
- `VIZ-004` — Worker-backed historical Run reanalysis with the shared bounded
  frame-time view and request-token protection against stale UI results,
  commit `3973d90`.
- `VIZ-005` — Two-Run comparison UI with one-worker reanalysis, deterministic
  Baseline/Target ordering, validated `ComparisonView`, compatibility warning
  rendering, and stale-result protection, commit `7a8e8c6`.
- `VIZ-006` — Manifest-backed history filters for application, Run state, and
  inclusive timezone-aware start dates, with stale selection invalidation and
  invalid-input clearing, commit `36fa1a7`.
- `AUTO-001` — Named standard/compatibility CapturePresets, Raw-free bounded
  JSON export, deterministic threshold evaluation, protected export roots, and
  no external actions, commit `326389b`.
- `AUTO-002` — Completed-result GUI action for Raw-free bounded JSON export,
  retaining the platform reanalysis result and protecting Platform/session
  roots, commit `1950946`.
- `AUTO-003` — History comparison-window action for bounded Raw-free JSON
  export of validated ComparisonView results, with stale/failed result
  protection, commit `49fb5ad`.
- `AUTO-004` — Historical single-Run JSON export that reuses the worker's
  immutable ReanalysisResult and enables saving only for the current successful
  selection, commit `e208324`.
- `AUTO-005` — Historical single-Run AI handoff that reuses the worker's
  immutable ReanalysisResult, sanitizes persisted metadata, and copies a
  deterministic Raw-free prompt without reopening Raw Storage, commit
  `cffbca8`.
- `AUTO-006` — Historical single-Run AI prompt file save that reuses the
  retained `ReanalysisResult`, writes bounded UTF-8 text atomically, and
  protects Platform/Session roots, commit `6ba6ddf`.
- `AUTO-007` — Current completed-result AI prompt file save that reuses the
  durable session prompt, protects Platform/Session/current-Run roots, and
  preserves the v0 fallback, commit `d0f982e`.
- `CATALOG-001` — Catalog-backed history metadata read cache with manifest
  rebuild, Raw-free RunManifest reconstruction, filesystem fallback, and
  post-capture registration, commit `0195673`.
- `UI-001` — Tkinter capture-flow UI design, accessibility rules, non-character
  decoration policy, and a non-runtime generated background candidate, commit
  `f14799c`.
- `PERF-001` — Added a reproducible deterministic PresentMon-compatible CSV and
  analysis benchmark, strict JSON output, bounded row input, and benchmark
  regression tests, commit `acef3e7`.
- `PERF-002` — Profiled the CSV path with traced and untraced measurements and
  documented a contract-preserving row-processing optimization boundary,
  commit `b3f12ee`.

## Completed (2026-12-22)

- GUI cleanup: retain pocket and Tk fallback, document optional DPG and archive redundant assets in v0.3.0.
