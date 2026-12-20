# PerfLens State

Updated: 2026-12-20

## 2026-12-20 QML/CI/docs fixes

- Added `FPS_LIMIT` diagnostic classification: both CPU/GPU busy ratios below
  80% (or both percentages below 85/90% when busy time is absent) with no
  pacing signal reports "FPS上限が定められている可能性" at MEDIUM-capped
  confidence. Also detects a stable median frame interval near common caps
  (60/120/144Hz etc.) and overrides high CPUBusy ratios, since PresentMon
  CPUBusy includes frame-limiter wait before Present; user's 144Hz/143FPS
  WarThunder capture now classifies FPS_LIMIT instead of CPU. Tests cover
  headroom, cap-pattern override, jitter non-override, percent conflict and
  pacing precedence.
- Delegated the pocket UI redesign to GPT-6.3 Astra (Codex, high reasoning)
  and verified its work: lazy-loaded pages/dialogs, simplified selection and
  results hierarchy, cached chart LOD + binary-search hover, local AI prompt
  save, keyboard/focus/accessibility and settings/help/contrast improvements.
  Linux offscreen: root QObject descendants 215 → 97, sample chart 3 hover
  checks ~7.7 s → ~0.6 ms; full suite 906 passed / 2 skipped; Windows package
  consistency, compileall, diff-check pass. Windows visual verification of the
  redesigned UI remains pending (run via packaged preview build).
- Added branded `assets/perflens.ico` (7 sizes, from the oscilloscope logo),
  set PyInstaller `EXE(icon=...)`, validator check, and updated the Windows
  desktop PerfLens shortcut icon (previous icon was the generic Python/
  PyInstaller icon from the old installed executable).
- Default preset switched to WPR diagnostics (`stutter_light`) in settings,
  QML capture defaults, and CLI capture. Preset labels/descriptions now spell
  out measured data and impact (lightweight PresentMon / legacy simplified /
  WPR diagnostics with Windows-admin, extra load/disk, extractor caveat) in
  Settings, the selection inspector, README, MANUAL, SPECIFICATION,
  WINDOWS_REAL_TEST, and AUTOMATION; added `docs/WPR_LIGHTENING.md`
  (SampledProfile interval/DiskIOInit A/B first; buffer shrink deferred;
  no unverified profile change).
- P0 native spike Windows standalone completed: `native/build_windows.ps1`
  reproduces CMake/Ninja build + `windeployqt --qmldir qml` + app QML copy +
  clean-PATH smoke (`loaded=1`). Full deploy is 101.6 MiB vs 162.5 MiB
  PyInstaller; warm startup 261–271 ms (offscreen) and interactive launch
  `loaded=1 startup_ms=438` with 458 expected stub warnings. Root cause of
  the old failure was the hand-copied deploy missing Qt Quick modules and
  `libc++.dll`; `windeployqt` succeeds with Qt/LLVM-MinGW `bin` on PATH.
  `native/main.cpp` now defaults to `<exe>/qml` and adds it to import paths;
  `native/generate_stubs.py` strips QML strings/comments; stubs regenerated
  and sync-tested; `native/README.md` added.
- Pocket process picker trimmed to confident, window-backed candidates
  (provider called with `include_low_confidence=False`; `qml_games` also
  enforces score >= 50, excludes hidden helpers and PerfLens's own PID);
  regression test updated. Windows interactive probe showed 5 candidates
  including the app's own Python process, which is now excluded.
- Re-applied Windows DWM caption colours on `visibilityChanged` so the white
  title bar does not return after fullscreen/maximize; disabled-nav hint uses
  a dark theme-matched box instead of the bright native ToolTip.
- Defaults changed to black background + red accent (`red` accent added,
  reset defaults updated, tests/docs synced). Results nav is visibly disabled
  until `results.ready` (dimmed, forbidden cursor, tooltip) with a regression
  test.
- Windows pocket launches request administrator rights by default: source
  runs self-elevate via ShellExecuteW `runas` (preserving sys.path/args,
  opt-out `PERFLENS_NO_ELEVATE=1`) and the explicit restart button uses the
  same helper; PyInstaller spec embeds `uac_admin=True` and the validator
  checks it. Source preview launcher still needs an interactive UAC approval.
- Matched the Windows native title bar to the QML palette with DWM dark mode
  and caption/text/border attributes, and re-applied it on theme changes;
  interactive Windows desktop capture confirmed the white caption strip is
  gone.
- Added the pocket History screen (`qml/BHistory.qml`) and wired it into the
  navigation rail and top bar: manifest-backed Run list, selection of up to
  two Runs, worker-backed open into Results, and an inline comparison panel
  with verdict, metric rows/deltas, warnings, and a close action. Comparison
  titles now include capture dates so two same-game Runs are distinguishable;
  closing the panel clears comparison state, and the browser status returns
  after a successful comparison.
- CI installs `.[dev,qt]` (pinned PySide6-Essentials 6.10.3) on Linux and
  Windows so the QML/pocket tests execute; added read-only permissions and
  duplicate-run cancellation.
- Pocket history now uses the Tk-equivalent 10,000-Run limit, accepts an
  injected platform root for its list/open/compare paths, and saved-Run
  opening reads Raw artifacts from the configured root. QML shows the package
  version through SettingsBridge rather than literals.
- User-facing docs and SPECIFICATION now describe the actual shipped GUI
  (pocket with bundled PySide6/Qt 6.10.3), note remaining pocket feature gaps,
  and drop duplicated/obsolete license checklist entries.
- Linux gates with PySide6: 912 passed, 2 skipped; package consistency,
  compileall, and diff check passed. Windows verification on the real host
  (`100.90.196.126`, commit `81ba371` archive): interactive-session render of
  the History/comparison screen passed (2100x1290 at DPI scaling), full suite
  890 passed / 8 skipped, package consistency OK. Remaining product gaps:
  pocket lacks Markdown/JSON/prompt export, history filters, and
  stop-episode questions; Windows live capture/installer verification remains
  outstanding.

## Current objective

Audit and harden PerfLens for efficient long-capture analysis and release
readiness on Windows and Linux: remove measured pipeline hot spots, protect
concurrent Run writes, make history robust, and make CSV-only Linux history a
first-class path.

## 2026-12-12 capture and history review

- New sessions record the analysis window and QPC frequency. Saved Runs from
  earlier versions without a recorded window still use the full capture.
- The standard session path reuses the parsed frames and analysis after checking
  the stored CSV digest. History and comparison rebuild from the original CSV.
- Linux synthetic verification covers session completion, stored analysis,
  comparison input and the QML history projection. Windows live capture and
  installer verification remain outstanding.

## 2026-12-11 scoped audit fixes

- P-01/P-03 isolate the TraceProcessing developer bundle and check required
  application QML and Qt imports during release bundle validation. Developer
  validation checks the staged runtime and WPT files against the built bundle.
- T-01 synchronizes PresentMon handle ownership across start and Qt shutdown,
  including an undelivered start notification.
- D-04 counts slow I/O from the full-window matches and uses elapsed DPC/ISR
  interval coverage for correlation evidence. The sum of recorded CPU time is
  exposed separately.
- Linux gates passed: 882 tests with Qt, 2 skipped (real CSV and Windows
  PowerShell); 798 core tests without Qt, 33 skipped; 35 standalone ETL
  tests. Package definition validation, Python compileall, and diff check
  passed. The recorded Windows onedir QML tree passes the new QML checks.
  A new Windows installer build and live PresentMon verification are pending.

## Latest checkpoint (2026-12-03 PKG-001 Windows build and verification)

- Built the Windows distribution at `437c315` on the Windows 11 Home box with
  the pinned toolchain in an isolated venv (`C:\PerfLens-Build\.venv`):
  Python 3.12.10, PySide6/Qt 6.10.3, PyInstaller 6.22.2, Tcl/Tk 8.6.15.
  `build_windows.ps1 -RunTests`: **853 passed / 8 skipped**, validator OK,
  `build-info.json` stamped.
- Artifact: `PerfLens.exe` SHA-256 `56AEEE11…FE46E`, 2.82 MB exe, 162.5 MiB
  bundle, 169 DLLs, QML in the bundle matches the repository, NOTICE and the
  6 license files are present.
- PresentMon: SHA-256 `9BEC3083…C80A191` matches the manifest; Authenticode
  Valid (`CN=Intel Corporation`).
- Smoke: the packaged exe starts non-elevated, opens the PerfLens window,
  responds, and exits 0. The results screen was rendered on the same Qt 6.10.3
  (source run) and is correct.
- Installer: Inno Setup 6.7.3 (user-scope, no admin) compiled
  `PerfLens-Setup-0.2.0.exe` (44.2 MB, SHA-256 `1E63FACC…DF08`) after fixing
  a real bug in `PerfLens.iss:40` — the `Excludes` parameter was written as
  two quoted parameters, so the installer had never compiled. Silent install
  (non-elevated) → installed exe hash matches the build → launch/exit 0 →
  same-version reinstall ×2 ok → silent uninstall removes app, registry entry
  and shortcut; user data under `%LOCALAPPDATA%\PerfLens` is kept.
- Still open for PKG-001: code signing (no certificate), clean-user/VM
  measure/history/re-analysis/comparison E2E, Windows 10, legal SBOM review.
  The DLL-inventory gap is now closed: OpenSSL 3.0.16, zlib 1.3.1,
  SQLite 3.49.1 and libffi have verbatim license snapshots with provenance
  and hashes, NOTICE entries, SBOM components, and PyInstaller/installer
  shipping entries; the VC++ runtime is recorded as a Microsoft redistribution
  notice (no text reproduced). Validator and packaging tests cover the new
  snapshots. Still open: code signing (no certificate), clean-user/VM E2E,
  Windows 10, legal review of the SBOM/notices. Record:
  `docs/PKG-001-2026-12-03.md`.

## Previous checkpoint (2026-12-03 results-screen stale layout fix)

User report after c7729bf: the results screen still printed the KPI metrics
and the analysis lists on top of each other, with a band of limitation text
above the title. Reproduced on the real Windows box over SSH: with the window
not exposed (so no frame is painted) the four KPI cells were all at x=0 and
every evidence/limitation/recommendation item sat at y=0. The page's layout
pass had run once at zero width, and the `Grid`/`Column` only position the
children of their last pass, so everything created after the asynchronous
results load stayed at the origin. c7729bf removed real fixed-coordinate
overlaps; it did not make the layout independent of a later paint.

Fixes in `qml/BResults.qml` (QML only, no Python change):

- KPI strip: plain `Item` + `Repeater` with explicit `x`/`y` from a
  `columnCount` property (2 or 4) instead of `Grid` + `parent.columns`.
- Analysis block: the verdict text and the three lists are one wrapped
  `Text` each (bullets joined with newlines) inside an `Item` whose children
  chain `y` from the previous height, so no positioner pass is required.
- Regression test
  `test_b_results_layout_does_not_wait_for_another_frame`: KPI cells occupy
  distinct columns/rows at narrow and wide widths, and the evidence/caveat/
  limitation blocks keep their order; no `grabWindow()` in the test.

Verified on Windows (`C:\Work\PerfLens`, PySide6 6.10.1, D3D11, dpr 1.5)
with the window unexposed: KPI x=240/422 at y=152/226 and the analysis
blocks at y=682/709/726/798/815 (all at y=68 before). The capture-stop flow
(busy overlay + async CSV analysis) at 1480x860 renders correctly, and a
live interactive-session grab was inspected. Linux gates: 813/27 plain,
856/2 PySide6; validator, compileall, diff-check. User-side check pending.

Follow-up (same day, user request on the same screen): the inspector now
names a capture by application and time (`r5apex_dx12.exe · 2026-08-22
21:45`) instead of the raw `pmcap-…csv`; the application comes from the CSV
`Application` column, falling back to a `pmcap-<app>-<stamp>` file name
(UTC `…T…Z` names are converted to local), and the raw file name stays on a
smaller line. The panel widened 340 → 360 px and keeps 16 px bottom padding
so the last action button is not flush with the edge. `capture_display_label`
lives in `presentation.py`; `results.sessionFile` carries the file name.

## Previous checkpoint (2026-12-03 P0 native spike, Linux half)

- P0 spike executed on this Linux box (user approved the toolchain here):
  `native/` = CMake + Qt 6.10.3 (installed to `~/Qt` via aqtinstall, no
  system packages) + `main.cpp` minimal host + `generate_stubs.py`, which
  derives the bridge surface from the QML itself into
  `native/stubs_generated.h`. The real `PerfLens.qml` loads from the native
  host. Measured next to the PySide6 build (same box, offscreen, software
  rendering, 1707×912): engine.load 101–121 ms vs 149 ms; process start →
  ready ≈70–170 ms vs ≈400 ms; **idle RSS ≈62 MiB vs 126 MiB (≈half)**;
  results screen ≈65 MiB vs 130 MiB. 445 QML issues (null stubs) captured
  to `native/spike-qml-issues.txt` as the P4 bridge-port checklist.
- Remaining P0: standalone deployed bundle on Windows (the QML plugin scan
  rejects qml plugin copies outside the Qt install with
  「信頼されていないマウントポイント」; windeployqt also aborts on
  llvm-mingw) and higher stub fidelity. Windows numbers captured anyway:
  build+run proven over SSH with the no-admin toolchain
  (aqtinstall Qt 6.10.3 win64_llvm_mingw + LLVM-MinGW + pip cmake/ninja),
  warm engine.load 129–142 ms (cold 413 ms), deployed subset bundle
  **50.6 MB** vs 162.5 MB PyInstaller onedir.
- Earlier today: ADR-047 design round (C++20/Qt 6, Rust fallback), ENV-001
  Linux probe fix (15 tests green), results-overlap fix (`c7729bf`,
  Windows-verified), loading spinner (`a83f4b9`). Gates after the spike:
  plain/PySide6 suites, validator, compileall, diff-check (native spike is
  C++, built separately with CMake; not part of the Python gates).

## Previous checkpoint (2026-12-03 RUNTIME-001 design round, ENV-001 fix)

- User request 「pythonから言語変更して(RustとかC)軽量化しておいて」:
  design round complete → ADR-047 in `docs/DECISIONS.md`. Decision: native
  C++20/Qt 6 host reusing the QML shell unchanged; Rust documented as the
  fallback. Module audit (delegated, deepseek-v4.1-flash, read-only)
  established the boundaries: 22,350-line PySide6-free core, 3,701-line GUI
  adapters, QML 3,258 lines reused 1:1, ETW/ETL = ~40% of ≈240 person-days,
  PresentMon/RTSS/.NET-extractor process contracts stay.
- Measured facts: PyInstaller onedir 162.5 MB vs windeployqt estimate
  70–90 MB; PySide6 on disk 224 MB; B-shell RSS 127–131 MiB (Linux,
  software rendering). The real heaviness is the per-capture PowerShell
  probe (300–800 ms, 40–150 MB transient) → recorded as ENV-002 (READY,
  ships in the Python product first).
- Audit side-findings fixed/recorded: ENV-001 Linux probe `NameError`
  (silently all-None snapshot) — fixed with honest fields + regression test
  (15 passed in test_environment.py); automation.py confirmed scheduler-free;
  pocket is a QML colour variant (legacy deletion scope = gui.py + dpg_* +
  main.qml, 7,074 lines, P5).
- **P0 spike (next):** needs a human toolchain decision (Qt 6 + CMake + MSVC
  on the Windows box, or Qt 6 dev packages on this Linux box) before code —
  asked the user.
- Also this session: results-screen text-overlap fix (`c7729bf`, geometry
  probe + independent review, Windows-verified 849/7) and the loading
  spinner (`a83f4b9`).

## Previous checkpoint (2026-12-03 results-screen text overlap fix)

User report: 「解析完了時の文字がなんか重なってる。CPUとGPUの両方が高負荷の
可能性の上」. A geometry probe (offscreen shell + QML item-rect comparison at
1707×912 / 1495×897 / 1280×820 / 960×700, the packaged logical size included)
confirmed the frame-time chart header description (`chart.aria`) overflowed
the report column horizontally and painted over the inspector panel, because
the header Row reserved a fixed `parent.width - 220` spacer. Fixes in
`qml/BResults.qml`:

- Chart header: title anchored left, description anchored right with
  `width: Math.min(260, parent.width - title.width - 16)` + elide → can no
  longer cross the column edge at any window size.
- KPI strip: value text `y: … : 40` (was 30) so the 2-column narrow layout no
  longer overlaps the label.
- Session line: `height: Math.max(64, column.height + 20)` so a long wrapped
  verdict (e.g. MIXED) grows the line instead of spilling over the KPI strip.
- `chart.aria` string changed from the sample-specific
  「16ms前後の推移に3回の突出。」to a generic operation hint (wheel zoom /
  double-click reset), ja+en.

Verified zero visible-text overlaps at all four probed sizes. Independent
review (deepseek-v4.1-flash) found the first ja wording always elided at the
260px cap and the description touching the scrollbar band; both applied
(shorter ja hint, right margin 14 + `Math.max(0, …)`), review otherwise
green (no binding loops, session line / KPI / chip geometry all clean).
Gates: Linux 812/26 plain, 854/2 PySide6; validator, compileall, diff-check.
Windows re-verified on the transferred tree (`C:\Work\PerfLens` @
`c7729bf`): 849 passed / 7 skipped. User-side re-check of the results
screen pending.

## Previous checkpoint (2026-12-03 loading spinner)

- Added `qml/BSpinner.qml`: an indeterminate rotating-arc indicator whose
  Canvas paints once and spins by item rotation (no per-frame repaints);
  static under `PERFLENS_REDUCED_MOTION=1`. The results screen shows a
  full-page 解析中… overlay while `results.busy`, and the measure screen
  swaps the stop button for spinner + capture message during
  starting/stopping (which is exactly the RTSS analysis window now).
- QML test covers the results overlay: busy shows the overlay, enabling
  `animationsEnabled` turns the rotation, and the overlay hides when ready.
- Gates: Linux 812/26 plain, 854/2 with PySide6; validator, compileall,
  diff-check. Windows re-verified on the transferred tree
  (`C:\Work\PerfLens` @ `a83f4b9`): 849 passed / 7 skipped. User-side
  check of the spinner pending.

## Previous checkpoint (2026-12-03 heavy-after-capture fix, auto=PresentMon)

User feedback from the Windows interactive check drove three fixes:

- **Heavy app after measurement**: `_stop_rtss` ran environment collection
  and the full CSV analysis synchronously on the GUI thread. The stop path
  now writes the CSV (fast) and hands everything heavy to the worker pool:
  `ResultsBridge.load_csv_async(path, environment_loader=..., note=...,
  on_finished=...)` runs environment collection + analysis off-thread and
  reports back via a queued completion callback that sets the final capture
  state. The results-chart hover crosshair is now a lightweight overlay
  item instead of a full QML Canvas repaint per mouse move (2000-point
  window repaints on every hover were the persistent sluggishness).
- **Method-insufficient evidence is stated**: RTSS results append an
  explicit limitations entry (`_RTSS_METHOD_LIMITATION`:
  「計測方法がRTSSのため、CPU/GPUの負荷（Busy時間・使用率）は取得できません…」)
  next to the session note.
- **Auto never becomes RTSS** (user decision): `_select_backend` resolves
  auto to PresentMon in every case; RTSS is manual-only. The non-elevated
  session shows the administrator warning + restart-as-admin action, and a
  capture failure shows the anti-cheat hint pointing at the manual switch.
  `_anticheat_running`/service probing was removed (unused).
- **Python脱却** recorded as direction only: BACKLOG `RUNTIME-001`
  (design round required; no code change).

Tests: new `load_csv_async` tests (environment + limitation + callback,
busy rejection) and RTSS stop tests (async done path, failure path);
`_select_backend` tests rewritten for auto=PresentMon. Gates in this round:
Linux 812/25 plain, 853/2 with PySide6; validator, compileall and
diff-check pass. Windows re-verified on the transferred tree
(`C:\Work\PerfLens` @ `60cb136`, synced via
`C:\Temp\PerfLens-60cb136.bundle`): **848 passed / 7 skipped**. User-side
interactive re-check is pending (editable source run:
`C:\Work\PerfLens\.venv\Scripts\python.exe -m perflens gui`).

## Previous checkpoint (2026-12-03 RTSS reliability guidance)

Guidance-only change (no capture behavior change): RTSS is now presented as
the **lower-reliability measurement method** and PresentMon (ETW) stays the
leading, most reliable capture candidate.

- `qml_settings` strings (ja/en) updated: the backend description says
  PresentMon is the most reliable method and that auto switches to the
  lower-reliability RTSS fallback when not elevated or when anti-cheat
  blocks ETW; the RTSS setup text, anti-cheat hint and the measure-screen
  note state the lower reliability and the frame-times-only limit.
- `qml_capture` recording/saved-note messages for RTSS sessions now carry
  the 低信頼フォールバック framing; `rtss.py` documents the fallback role.
- `docs/MANUAL_JA.md` ("RTSSフォールバック（低信頼）") and `docs/UI_DESIGN.md`
  describe the reliability ranking plus the measured shared-memory caveats
  (stale entries for non-OSD apps, untrustworthy `dwStatFrameTime*` on
  RTSS 7.3.5 v2.21, anti-cheat hook blocking).
- `_select_backend` auto resolution is unchanged (RTSS only when not
  elevated or anti-cheat runs, and RTSS is available).

Verification: Linux 814/23 plain, 851/2 with PySide6; Windows 846/7 on the
transferred tree (`C:\Work\PerfLens` @ `744081e`, synced via
`C:\Temp\PerfLens-744081e.bundle`); validator/compileall/diff-check pass.
User-side interactive check of the RTSS guidance wording is pending (the
user chose the editable source run:
`C:\Work\PerfLens\.venv\Scripts\python.exe -m perflens gui`).

## Previous checkpoint (2026-11-29 auto backend, RTSS setup, flat logo)

- Added **自動 / PresentMon / RTSS**. Auto resolves to RTSS when the app is
  not elevated and RTSS is available, or when an EA/BattlEye/Vanguard
  service is running and RTSS is available; otherwise PresentMon. Manual
  overrides remain. The top bar and rail show the resolved method
  (e.g. "自動 · RTSS").
- Added RTSS setup guidance in the inspector/settings: launch an installed
  RTSS, or open the official MSI Afterburner download page when missing.
  The installer is not bundled (redistribution/supply-chain/update risk).
- Replaced the orange "P" tile with the flat oscilloscope mark and wordmark.
- Full-screen geometry is now explicitly bound to the current screen while
  `visibility === FullScreen`; F11/top-bar covers the display instead of
  retaining the windowed size. Admin warnings follow the *effective*
  backend, so auto+RTSS no longer shows an unnecessary elevation warning.
- Existing Windows settings were migrated from PresentMon to auto (backup
  at `settings.json.bak-v6`).

Verification: Linux 814/23 plain, 851/2 PySide6; Windows 846/7. Live auto
resolution on Windows reports `effectiveBackend` = rtss in the non-elevated
session. v9 package:
`artifacts/release-20261128/PerfLens-0.2.0-win64.zip`, SHA-256
`e388b044fceb715e0e53f130a7a59e6796a95e2e151c204c09e7464bc12e5390`;
desktop copy
`C:\Users\Parumezatizu\Desktop\PerfLens-verify-20261128-v9\`.

## Previous checkpoint (2026-11-29 workbench UI redesign and full-window layout)

The QML shell was rebuilt from a centered-card page into a desktop
workbench:

- 208 px navigation rail (計測/結果/設定), 52 px top bar, 28 px status bar;
  the content area uses the whole window and the measurement screen hides
  the chrome entirely.
- Selection: a dense process table (display name / executable / PID) with
  search, selected-row accent, double-click start, a right inspector with
  method/preset/frame-generation/trim controls, a pinned start button, CSV
  button and drag-and-drop.
- Results: session line, KPI strip (4 columns; 2×2 under 760 px report
  width), frame-time chart with ms/s axes/ticks, spike dots, hover
  crosshair/tooltip and wheel zoom, then evidence/limitations/next-action
  lists; the inspector holds session facts, environment findings and
  save/AI/retry actions.
- Settings: section rail (表示/計測/ホットキー/データ) with dense rows.
- F11 and a top-bar **全画面** action toggle real full-screen; the shell
  fills 1707×912 and the packaged window is 2242×1346 physical on the
  2560×1440 desktop. Rendered at 960×600, 1280×820 and 1707×912; fixed the
  narrow KPI overlap, hidden start action and clipped chart labels found in
  those renders. Screenshots are in `artifacts/ui-redesign-20261128/`.
- Manual PresentMon/RTSS switching remains in the inspector and settings.

Anti-cheat investigation: BF6's EA Anti-Cheat still denies PresentMon's
ETW session even elevated. APEX is not installed, so the user's APEX/
PresentMon observation could not be reproduced; if EAC permits ETW there,
the PresentMon backend works. Per-frame CPU/GPU busy time is only available
through ETW/instrumentation; RTSS exposes frame times only, and
Afterburner/GPU APIs expose utilization, not busy time. No AC bypass was
attempted.

Verification: Linux 810/23 plain, 847/2 with PySide6; Windows 842/7. v6
package: `artifacts/release-20261128/PerfLens-0.2.0-win64.zip`, SHA-256
`4a9ea40413fd96fa232394afb87d32d87860570ce3dd9add33b37944b6a6b82a`;
desktop verification copy
`C:\Users\Parumezatizu\Desktop\PerfLens-verify-20261128-v6\`.
Release gates remain the Inno Setup installer and the PySide6 LGPL source
offer/legal sign-off.

## Previous checkpoint (2026-11-29 RTSS capture mode implemented)

Added a manually selectable RTSS capture backend alongside PresentMon.

- `perflens/rtss.py` reads `RTSSSharedMemoryV2`, finds the selected PID and
  records frame times from the 1024-entry ring (microseconds -> ms), with
  trimming of the configured head/tail seconds.
- Settings → **計測方法** switches PresentMon / RTSS; the choice persists in
  `settings.json` and the selection screen shows the active method.
- RTSS mode reuses the normal start/stop buttons and hotkeys, auto-open,
  Run saving and AI copy. It writes a CSV under
  `%LOCALAPPDATA%\PerfLens\rtss`, runs the existing analysis, attaches the
  environment report, and shows the note that CPU/GPU busy time is
  unavailable.
- If RTSS is not running or the game has no RTSS hook/OSD, the selection
  screen explains it and PresentMon remains available.

Live verification on BF6: the recorder captured 300 frames in 3 s (average
100.1 FPS), and the in-app start/stop flow produced a result (134.5 FPS,
environment findings attached, RTSS limitation note). Tests: Linux 810/23
plain, 847/2 with PySide6; Windows 842/7. Windows package rebuilt; the v5
verification folder is
`C:\Users\Parumezatizu\Desktop\PerfLens-verify-20261128-v5\` and the
portable SHA-256 is
`957a7a7f4b0cd154282a83842e5e5d85be9bf6d43374dfcbca16872090b4b12e`.

## Previous checkpoint (2026-11-29 RTSS live BF6 data works)

Correction to the previous RTSS check: the probe reused one memory snapshot,
so the BF6 entry only *looked* frozen. Re-reading `RTSSSharedMemoryV2` every
sample shows live BF6 data while RTSS OSD is active:

- 10 samples at 0.8 s: 128-132 frames/s, `dwFrameTime` 7.1-9.3 ms
  (~107-140 FPS), ring position advancing ~104 entries per 0.8 s.
- An 8-second ring-buffer capture produced 436 frame times; PerfLens analysis:
  average 54.1 FPS, 1% low 14.65 FPS, p95 20.76 ms, 17 stutter candidates.
  (The frame rate/scene varies during a match; the probe was during gameplay.)
- The ring buffer contains frame times in microseconds; the instantaneous
  `dwFrameTime` field is equally usable. The old `dwStatFrameTime*` offsets
  are not trustworthy in RTSS 7.3.5 v2.21, but the buffer and current frame
  time are correct.
- RTSS exposes only FPS/frame time (no CPU/GPU busy telemetry). A fallback
  mode would therefore produce FPS/1% low/p95/stutter and frame-pacing
  diagnoses, not CPU/GPU bottleneck evidence.
- The 8 s BF6 sample is at
  `artifacts/release-20261128/rtss/bf6-rtss-8s.csv` and on the desktop
  verification folder as `samples/bf6-rtss-8s.csv`.

## Previous checkpoint (2026-11-29 RTSS shared-memory feasibility)

Read RTSS's `RTSSSharedMemoryV2` from the desktop session (RTSS 7.x, shared
memory version 2.21) without modifying it: signature `0x52545353`, 256 app
entries (12,416 bytes each), 8 OSD slots. BF6's entry (PID 30828) was
present, but over five 0.7 s samples its `dwFrames`, `dwTime0/1` and
`dwFrameTime` did not change at all (frames=172, frame time=296 us,
~3378 FPS), and the ring buffer alternated implausible 296/68401 us values.
A fresh PresentBench DX11 run produced no RTSS entry. Conclusion: RTSS is
technically readable and can expose FPS/frame time for apps it actively
hooks with OSD/profile enabled, but the BF6 entry was stale/unusable, likely
because EA Anti-Cheat blocks RTSS's hook/OSD (or no RTSS profile is active).
RTSS also has no CPU/GPU busy telemetry. Not adopted; a live check requires
the user to enable RTSS OSD for BF6 and bring the game to the foreground.

## Previous checkpoint (2026-11-29 capture failure diagnosis and UI recovery)

The BF6 measurement produced no result because **the capture failed**, not
because the result screen was hidden. Latest session
`20261128T150814Z_bf6.exe_4155d63a` has state `failed`, no CSV, and
PresentMon stderr `error: failed to start trace session: access denied`
(returncode 6). `EAAntiCheatService` and `EABackgroundService` are running;
an elevated scheduled-task test (admin token confirmed, SeSystemProfile
present) also failed with the same access-denied error. BF6's EA Anti-Cheat
blocks the ETW session PresentMon needs, so BF6 is not measurable with
PresentMon; this is not fixable in PerfLens without anti-cheat cooperation.

UI/UX fixes in this build:

- Selection screen now shows the capture error, the administrator
  requirement, an anti-cheat hint and a "管理者として再起動" button
  (`CaptureBridge.elevated` / `relaunchAsAdministrator`).
- A "結果を表示" button appears when results are ready, so `auto_open_results`
  being off no longer strands the report.
- CSV opening is a visible button and the page accepts CSV drag-and-drop.
- F11 toggles fullscreen, and content/list widths respond to the window size.
- Window placement remains per-screen and centered (package rect
  490,90-2072,1316 on 2560x1440).

Latest verification copy:
`C:\Users\Parumezatizu\Desktop\PerfLens-verify-20261128-v4\`.
Portable artifact SHA-256:
`250f8d5ec81474588a45117f211712fa71a19fd777df54ccd1fa3c86795d3013`.
Tests: Linux 805/23 plain, 841/2 with PySide6; Windows 837/6.

## Previous checkpoint (2026-11-28 window placement fix for multi-monitor)

The first packaged build opened mostly off the primary screen on the user's
two-monitor desktop: `Screen.desktopAvailableWidth` spans the virtual desktop
(4267 logical px: primary 0..1707 plus a second monitor at -2560..0), so
centering placed the window in the dead zone at x=1614 and the title bar was
unreachable. Fixed by using the current screen's `Screen.width`/`height` and
`Screen.virtualX/Y`, clamping the default size, and preserving a visible
native title bar.

- Source QML geometry on the desktop: 334,90 1040x780 on screen H27T27S
  (0,0,1707,912).
- Packaged DPI-aware window rect: 490,90-2072,1316 (1582x1226 physical) on
  2560x1440; fully on-screen with the title bar visible.
- The stuck process was stopped; a fresh verification copy is at
  `C:\Users\Parumezatizu\Desktop\PerfLens-verify-20261128-v2\` with
  `PerfLens\PerfLens.exe` and the sample CSV.
- Updated portable artifact: `artifacts/release-20261128/PerfLens-0.2.0-win64.zip`
  (SHA-256 `1e12c458a891ee10af0640251f18146c11d87b260a2251ca2e1f75ae35e079de`).
- Tests: Linux 805/23 plain, 841/2 with PySide6; Windows 837/6.

## Previous checkpoint (2026-11-28 PySide6 QML bundle built for Windows)

The Windows packaging now bundles the B/pocket QML UI with PySide6 6.10.3
Essentials, shiboken6 and Qt 6.10.3, instead of the old Tk entry point.

- `packaging/windows_launcher.py` starts `run_qml_gui(pocket=True)` and points
  `QML2_IMPORT_PATH` at the frozen `PySide6/qml` tree.
- `packaging/PerfLens.spec` bundles `qml/`, the PySide6 QML modules, and the
  PySide6/Qt license snapshots; `licenses/pyside6/` and `NOTICE.md` describe
  LGPL-3.0-only and the relinking setup. The SBOM and `build-info.json`
  include PySide6 6.10.3 / shiboken6 6.10.3 / Qt 6.10.3.
- Fixed the frozen QML path: `QML_DIR` now resolves from `sys._MEIPASS` so
  the bundle finds `<app>/qml` (the earlier build failed to load QML).
- Built on the Windows host: 162.5 MB onedir; `PerfLens.exe` stayed alive in
  an offscreen smoke launch with no stderr. Windows suite 837/6; Linux
  805/23 plain and 841/2 with PySide6.
- Portable artifact: `artifacts/release-20261128/PerfLens-0.2.0-win64.zip`
  (66 MB, SHA-256 in the `.sha256` file next to it). Inno Setup 6 is not
  installed on the build host, so an installer was not produced.
- **Release gate:** the PySide6 LGPL source-offer/legal sign-off checklist in
  `licenses/pyside6/SOURCE.txt` is still open. The zip is a release
  candidate; do not publish it as the final public release until legal
  sign-off and the installer are complete.

## Previous checkpoint (2026-11-26 release decision: native-only thermal policy A)

Decision: the first release ships **thermal policy A**, with no kernel driver
and **no third-party temperature dependency at all**.

- HWiNFO shared-memory and LibreHardwareMonitor/OpenHardwareMonitor WMI
  readers were removed. CPU temperature comes only from ACPI when the
  firmware exposes it (`MSAcpi_ThermalZoneTemperature`).
- Where the firmware exposes no temperature, the app uses native signals:
  `CPU_THROTTLE` (`% Processor Performance` under load) and
  `THERMAL_THROTTLE_EVENT` (Windows Kernel-Processor-Power 37/38).
- The explanatory info finding no longer suggests installing an external
  tool; it says the firmware does not expose temperature and that the
  native throttle checks are used instead.
- Policy B (a signed kernel driver for Intel/AMD MSR temperature) remains a
  deferred, separately approved future project (see BACKLOG THERMAL-002).

Verification: Linux 805/23 plain and 841/2 with PySide6; Windows 837/6;
validator/compileall/diff-check pass. The remaining release blocker is the
PySide6 Windows packaging/installer (Tk packaging is the old UI).

## Previous checkpoint (2026-11-26 native thermal: no driver-free CPU temperature)

Tested the desktop (Intel i7-13700F, ASRock B760, AMD RX 9060 XT) for a
driver-free CPU temperature:

- `MSAcpi_ThermalZoneTemperature`: "not supported" even when elevated.
- `Win32_TemperatureProbe`: empty; thermal-zone perf counters: absent; no
  ASRock/vendor WMI temperature class.
- AMD ADL Overdrive5/6 temperature: rc -1 / -8 (not supported on RX 9060 XT).
- PresentMon 2.5.1: no temperature metric.
- `Microsoft-Windows-Kernel-Processor-Power` 37/38 events: none in the last
  two days.

Conclusion: the CPU DTS is privileged; numeric CPU temperature requires a
kernel driver (HWiNFO/LHM). Bundling a signed driver is out of scope and
risky for a game tool (anti-cheat, security, signing, redistribution), so it
was not done. Instead, a driver-free throttle proxy was added:

- `CPU_THROTTLE`: `% Processor Performance` < 90 while CPU busy ≥ 50.
- `THERMAL_THROTTLE_EVENT`: Kernel-Processor-Power 37/38 events in the last
  30 minutes.
- HWiNFO shared memory and LHM/OHM WMI remain optional sources for a numeric
  temperature; no installation is required.
- Real probe: performance 228 at 6% load, 0 events, no false throttle;
  synthetic tests cover both findings. HWiNFO shared memory was verified with a
  synthetic mapping (62.5℃); live requires "Shared Memory Support" enabled.

## Previous checkpoint (2026-11-26 thermal providers: HWiNFO / hardware-monitor WMI)

CPU temperature now has three Windows providers, in priority order:

1. **HWiNFO Shared Memory Support** (`Global\HWiNFO_SENS_SM2`, version-2
   layout, signature `0x53695748`): ctypes `OpenFileMappingW`/`MapViewOfFile`,
   validated header/offsets, CPU-labelled temperature readings only. HWiNFO
   must be running with "Shared Memory Support" enabled (free versions
   deactivate it after 12 hours). Verified on Windows with a synthetic
   `Local\` mapping (62.5℃) and a missing-name check; the HWiNFO live test
   returned none because the setting is disabled by default.
2. **LibreHardwareMonitor/OpenHardwareMonitor WMI** (`root\LibreHardwareMonitor`
   / `root\OpenHardwareMonitor`, `Sensor` where `SensorType='Temperature'`).
3. **ACPI** `MSAcpi_ThermalZoneTemperature` (this desktop exposes no zone).

When no source is available, Windows adds an info finding
`TEMPERATURE_UNAVAILABLE` that tells the user to enable HWiNFO shared memory
or run LibreHardwareMonitor. No HWiNFO UI automation is used: an attempted
coordinate click could reach the user's active desktop, so that path was
aborted. Tests: HWiNFO parser, invalid section, monitor WMI, guidance. 14
environment tests.

## Previous checkpoint (2026-11-26 environment screening verified on Windows)

The Windows host came back online; the clone was synced to `d474491` and the
environment screening was verified end to end:

- Windows suite: **833 passed / 6 skipped** (Linux 801/23 plain; 837/2 with
  PySide6). Test portability fixes: `StartHotkeyBridge` now gates on
  `sys.platform`, POSIX-only XDG test skips on Windows, probe smoke test is
  platform-aware, and `pytest` is imported for the skip.
- Real probe on the laptop: memory 34.1GB total / 14.7GB available; pagefile
  48.6GB / 14.6GB; C: 229GB free of 999GB and non-rotational; AC connected;
  scheme "究極のパフォーマンス"; CPU 2100/2100MHz; 8-16 background processes.
  Only thermal was unavailable (no ACPI/WMI thermal zone on this machine).
- A CPU burner appeared as `python3.12#1` at 103% and produced
  `BACKGROUND_LOAD`. The probe now keeps the union of the top-memory and
  top-CPU processes (a memory-only sort dropped CPU-heavy apps); tests added.
- Interactive scheduled task: `ctrl+shift+f11` and `ctrl+shift+f12` registered
  `{1: True, 2: True}` and stopped cleanly. `StartHotkeyBridge.start()` was
  `True`; disabling the start hotkey made `active` false.
- B results render on Windows offscreen: layout, metrics, chart and the
  multiple environment cards are correct. Japanese glyphs are tofu in the
  headless font database (expected); the interactive app uses Yu Gothic UI.

Remaining: PySide6 packaging; thermal needs a machine with an available
sensor; game child processes are not excluded from the background list yet.

## Previous checkpoint (2026-11-26 environment screening)

Added `perflens/environment.py`: an environment screener that reports
non-CPU/GPU causes alongside the existing diagnosis. It collects memory and
pagefile headroom, disk free space, game/session drive rotational type, AC vs
battery, power scheme/platform profile, CPU temperature, current/max CPU
clock, and the top background processes (PowerShell/WMI on Windows;
/proc + /sys on Linux). Findings are emitted together (error/warn/info, no
first-match), the game path falls back to the session drive with an explicit
info finding, and probes are best effort (unavailable values never create a
finding). The session collects the report at stop, writes
`environment.json`, stores it in `SessionResult.environment`, and adds it to
the analysis JSON and the AI prompt's status values (no signature change).
`ResultsBridge` exposes `environmentChecked`/`environmentFindings`; the B
results screen shows a report-style "環境チェック" section with multiple
cards. Tests: classification (multiple causes, healthy, fallback, payload),
Windows probe JSON parser, Linux probe smoke, bridge exposure. 798 / 23
plain; 834 / 2 with PySide6. Windows probes are not yet verified on a real
Windows host (offline); ctypes handle prototypes are explicit.

## Previous checkpoint (2026-11-26 diagnosis: busy gap scales confidence)

The busy-time diagnosis now scores clarity from the gap between the two busy
times. The longer busy ratio is the bottleneck candidate; the relative gap
`(long - short) / long` caps confidence: ≥30% no cap, 15-30% MEDIUM, <15% LOW,
and if both ratios are ≥80% with a gap below 30% the result is MIXED (capped
at MEDIUM). A `BUSY_TIME_GAP` evidence entry reports both ratios and the gap,
and a small gap adds the limitation that the dominant side is ambiguous.
Tests cover a medium gap, a near-tie (MIXED) and a clear gap (HIGH). 788 / 22
plain; 826 / 2 with PySide6; MANUAL_JA and SPECIFICATION_JA describe the gap
rule.

## Previous checkpoint (2026-11-26 diagnosis: busy time is primary)

The bottleneck diagnosis now prioritises CPU/GPU busy time over utilization
percentages. `BottleneckAnalyzer` classifies from the per-frame busy ratio
(`busy_ms / frame_time`, threshold 80%, at least 2 samples) first; percentages
(CPU 85%, GPU 90%) are used only when busy time is unavailable. When busy time
exists but neither side reaches 80%, the result is frame pacing or
undetermined even if utilization looks high, and a limitation says so. A new
`BUSY_TIME_PRIMARY` evidence code marks the busy-time path, and busy-time
diagnoses can now reach HIGH confidence when both busy metrics are present and
there are 60+ usable frames (missing metrics/quality still cap it). The
percent-only path and its `ANALYSIS_BOTTLENECK_HINT` fallback remain. Tests
were updated and four cases added (conflicting percentages, low busy time,
high-confidence busy time). 788 / 22 plain; 823 / 2 with PySide6; docs
(MANUAL_JA, SPECIFICATION_JA) updated.

## Previous checkpoint (2026-11-26 edge trim: first/last 5 seconds excluded)

The B UI now leaves the first and last 5 seconds out of the analysis. A
previous similar feature existed only for ETL analysis
(`exclude_edge_seconds`, default 0) and for confirmed loading intervals; frame
captures had no automatic trim (docs/CSV_ANALYSIS says not to auto-trim).
Implemented as a visible setting instead of a silent cut:

- `CaptureRequest.edge_trim_seconds` (0-600) is passed through
  `SessionOrchestrator.start`/`start_candidate`; `trim_capture_edges` keeps
  only samples inside both edges, the raw CSV artifact is untouched, and a
  warning (`前後5秒を計測対象から除外しました。`) reaches the session note.
  A capture shorter than twice the trim raises a clear SessionError.
- `Preferences.trim_edges` (default True) + `SettingsBridge.trimEdges` /
  `setTrimEdges`; the settings screen has a switch and the measurement screen
  notes that the first and last 5 seconds are excluded.
- Tk/CLI keep constructing requests with 0, so only the B flow trims by
  default. CSV imports and stored-Run re-analysis are not trimmed.
- Tests: trimming helper (edges, no-op, short capture, invalid seconds),
  CaptureRequest validation, settings persistence, QML bridge, and the capture
  bridge passing 5.0. 785 / 22 plain; 820 / 2 with PySide6; gates pass.

## Previous checkpoint (2026-11-25 UI application: hotkey hint consistency and key-capture test)

The B selection and measurement hints now hide a hotkey when its toggle is
off (no more advertising a disabled start/stop key), and the settings key
capture is covered by a QML test: click "変更", press Ctrl+Shift+F10, the
stored shortcut becomes `ctrl+shift+f10`; Escape leaves it unchanged. The
capture test scrolls the settings Flickable to the row before clicking.
1 new test (779 / 22 plain; 813 / 2 with PySide6); validator, compileall and
diff-check pass.

Windows verification still pending: the host was offline again
(ping timeout; tailscale last seen earlier).

## Previous checkpoint (2026-11-25 UI application: AI prompt copy on the B report)

The B results screen now copies the offline AI prompt: `ResultsBridge` builds
the prompt while loading (session, CSV, stored Run and sample paths) through
`AiAnalysisPromptBuilder`, exposes `canCopyAiPrompt` and
`copyAiPrompt()` (clipboard), and `BResults` has an "AI用プロンプトをコピー"
secondary action with "コピーしました" feedback. The prompt is never uploaded;
failures only disable the button. 1 new test (779 / 21 plain; 812 / 2 with
PySide6); validator, compileall and diff-check pass.

Windows verification is still pending: 100.90.196.126 was offline
(tailscale: last seen 9h, ping timeout) during this round.

## Previous checkpoint (2026-11-25 UI application: B is the default)

The B shell is now the default pocket UI: `_create_engine(pocket=True)` loads
`PerfLens.qml` (the `--toolkit b` alias still works). The old pocket QML
(Pocket.qml, its pages/components/tab bar) moved to `archive/legacy-ui/qml/`,
and the pocket visual tests moved to `archive/legacy-ui/tests/`. The capture
button test now drives the B start button and asserts the results screen; the
history-page test is archived because B has no history tab. Tk/DPG snapshots
live in `archive/legacy-ui/tk-dpg/`; the live modules remain as the PySide6-free
fallback and packaged UI until PySide6 packaging lands (documented in
`archive/legacy-ui/README.md`). `docs/UI_DESIGN.md` was rewritten for the B
shell (tokens, screens, settings, hotkeys, archive). 779 / 20 plain and
811 / 2 with PySide6; validator, compileall and diff-check pass.

Next: Windows verification (fonts, capture, start/stop hotkeys) and the
remaining packaging/docs follow-ups.

## Previous checkpoint (2026-11-25 UI application: start/stop hotkeys wired)

Wired the global hotkeys into the B app. `perflens.qml_hotkeys.StartHotkeyBridge`
registers the configured start hotkey while idle (queued signal to the GUI
thread), starts a capture for the selected game, restores the window when no
game is selected, and re-registers when `SettingsBridge.startHotkeyChanged`
fires. `CaptureBridge` now honours `stopHotkeyEnabled` and reads
`stopHotkeyLabel` from settings (the label is no longer constant), and
`run_qml_gui` passes `shell`/`settings` through to the engine and starts the
hotkey bridge for the lifetime of the app. BSelect shows a warning when the
start hotkey is enabled but cannot be registered. 4 new tests (779 / 24 plain;
815 / 2 with PySide6); validator, compileall and diff-check pass.

Next: switch the default toolkit to the B shell, archive the old pocket QML
and Tk/DPG, then update `docs/UI_DESIGN.md` and verify on Windows.

## Previous checkpoint (2026-11-25 UI application: B QML shell behind --toolkit b)

Added the B QML front end: `PerfLens.qml` (tabs, Loader, capture-state
routing) plus `BSelect` (command palette with search, candidates and start),
`BMeasure` (dark clock/stop), `BResults` (report sheet, metrics, canvas
chart, save) and `BSettings` (language, accent/background swatches, preset,
frame generation, stop/start hotkeys with key capture, auto-open, data,
reset). Shared `BButton`, `BKeys`, `BSegment`, `BSwitch`. The engine now sets
a `settings` context property from `SettingsBridge`; colours and strings
rebind live when language/accent/background change. The shell is reachable
with `perflens gui --toolkit b`; pocket remains the default until the switch
round.

Verified with offscreen renders (760x740): candidate rows with auto-selection,
settings in Japanese and English (swatch labels incl. ダークブルー), and the
report with sample data (verdict, metrics, chart). 2 new QML tests
(779 / 23 plain; 811 / 2 with PySide6); validator, compileall and diff-check
pass. Next: wire the start/stop hotkeys into the app, make B the default,
archive the old pocket QML and Tk/DPG, and update the design docs.

## Previous checkpoint (2026-11-25 UI application: archive + settings/hotkey backend)

Started applying pattern B to the app. The old mock variants (pattern-a,
pattern-c, previous) moved to `design/mockup/archive/` as a one-step-before-
deletion archive; `index.html` now presents B as the adopted design. Added
`perflens.settings` (persisted Preferences: language, accent, background,
preset, frame generation, start hotkey, start/stop enable flags, auto-open;
atomic JSON at `%LOCALAPPDATA%\PerfLens\settings.json` or the XDG config
directory) and `perflens.hotkeys` (canonical parsing that requires Ctrl/Alt/
Win, plus a `WindowsHotkeyListener` that registers several hotkeys on one
message thread). `WindowsStopHotkey` is now a thin wrapper over that listener. Added
`perflens.qml_settings.SettingsBridge`, which exposes the persisted values,
the B palette (accent x background, light/dark aware soft tints and accent
text) and the ja/en UI strings to QML; every setter validates, persists and
emits `changed` / `colorsChanged` / `stringsChanged`, with
`resetDefaults`. 19 new tests (779 / 21 plain; 809 / 2 with PySide6);
validator, compileall and diff-check pass. Next: build the B QML shell
(select / measure / results / settings) on these bridges and wire the
start/stop listener into the capture controller.

## Previous checkpoint (2026-11-25 UI refresh: B chosen, settings, colour/background, AI copy)

Pattern B (コマンドパレット) is the base with a 計測/設定 tab bar. The settings
tab (B4) now covers:

- 一般: language setting (日本語 / English, default 日本語). Every app string
  carries a `data-i18n` key and is swapped live; `document.documentElement.lang`
  follows. The mock's own annotation labels (shot labels, doc head) and the AI
  prompt sample stay Japanese.
- 配色: the default is now ダークブルー + 橙. Accent presets are 橙 default /
  青緑 / 青 / 藍 / 紫 / 桃; background presets are ダークブルー default / 紙 /
  白 / 暖 / 寒 / 黒. Both are CSS-only (`html:has(...)`), re-pointing
  --accent*/--bg/--surface/--border/--hover, so buttons, tints, charts, links
  and the paper all recolour live. The comparison pages (index, A, C) are
  pinned to paper + 青緑 via a `theme-light` body class so they keep their
  reviewed look. The dark
  backgrounds (黒 #0B0C0E, ダークブルー #0E1626) also flip --text/--text-sub/--border/
  --surface/--hover, and define --accent-text (accent mixed with white) so
  links and chips stay readable; --accent-soft is
  `color-mix(accent 12%, surface)` so tints adapt to light and dark. The
  capture screen and semantic colours stay fixed.
- 計測: preset (標準/互換/WPR診断) and frame generation (不明/あり/なし).
- 操作: stop-hotkey (Ctrl + Shift + F12) with an enable switch, start-hotkey
  (default Ctrl + Shift + F11) editable by pressing a key (Esc cancels; a
  shortcut without Ctrl/Alt/Win is rejected; Ctrl + Shift + F12 is rejected
  as a duplicate of stop), and an auto-open-results switch. The B1 hint shows
  the configured start and stop keys live. This is UI-only: no OS-level
  registration or persistence is implemented in the mock.
- データ: `%LOCALAPPDATA%\PerfLens\sessions` and version 0.2.0.

The results screen (B3) has an "AI用プロンプトをコピー" secondary action: it
copies a fixed instruction plus a JSON data block (the same structure as
`ai_export.py`, sample payload in the mock) through the Clipboard API with an
execCommand fallback, and shows "コピーしました" feedback. All controls are
real inputs and toggle in the browser.

Verified with Playwright/Chromium: preset 標準→互換, FG 不明→あり, hotkey
switch on→off, accent 青緑→紫 (CTA/chart line rgb(124,58,237)), background
紙→暖 (body rgb(247,242,233)), dark 黒+紫 (body rgb(11,12,14); contrast
body 17.93, sub 6.98, link 6.61, chip 6.09) and ダークブルー+青緑 (15.95 /
6.16 / 6.13 / 5.47), warm+rose chart line separated
from the error red, AI copy button put 1620 characters on the clipboard. No
console errors, no horizontal overflow at 1200/640px. Structural QA passes.

What is real vs new: preset/FG, the hotkey itself, the session path, the
version and the AI prompt builder already exist. Persisting these as
defaults, the colour/background choice, the hotkey enable flag, auto-open
results and the copy action in the UI are new; the QML port must implement
them (prompt generation should call the existing AiAnalysisPromptBuilder, not
the mock sample). QML is still untouched; awaiting the tower's OK.

## Previous checkpoint (2026-11-25 UI patterns A/B/C for review)

The single three-screen mock was rejected as not good. Rendering it with
Playwright/Chromium showed why: four equal stacked cards, an oversized empty
chart card, and the dark screen letterboxed inside a light frame. Reworked
the mock into three compositions on the same tokens, each with 選択 /
計測中 / 結果:

- A 紙面: no cards; ruled list with indices, metrics as a bordered table,
  cardless chart, left-aligned clock with a rule, one CTA bottom-right.
- B コマンドパレット: one centered panel with search and keyboard hints,
  single-button start, a single report sheet for results, full-width stop.
- C 2ペイン: candidate rail plus detail pane with last-run preview; results
  are a two-column top (verdict / metrics) and a full-width chart.

The previous mock is archived at `design/mockup/previous/`. All pages were
rendered and inspected at 1200px and re-checked at 900/640px: no console
errors, no horizontal overflow; a 640px grid bug (the selected mark fell into
a zero-width column) was fixed. Structural QA passes (balanced tags, every
HTML class styled, colors/font sizes/radii/spacing tokens only; spacing
normalized to the 8/16/24/32/48 scale). Waiting for the tower to choose one
pattern; QML is untouched and `docs/UI_DESIGN.md` stays as-is until then.

## Previous checkpoint (2026-11-25 UI refresh direction mockup)

The command tower fixed a new UI direction: light paper base (#F6F7F9 /
#FFFFFF / #E3E6EA), one accent #0E7C86 plus success/warn/error, Yu Gothic UI
with Noto Sans JP fallback and tabular numerals (12/14/20/32, line-height 1.7),
an 8px spacing scale with 48px screen margins, card-12 / button-8 radii, no
shadows, 150ms ease-out motion, and a dark #0B0D10 measurement screen whose
only action is Stop. Step 1 is delivered as a static, browser-openable
mockup: `design/mockup/index.html` + `style.css` (選択 / 計測中 / 結果, every
token in CSS variables, no images; the chart is inline SVG). Structural QA
passed (balanced tags/braces, all values tokenized, all classes styled); this
sandbox cannot run snap Firefox, so the visual review happens in the tower's
browser. Per the plan no QML was touched; the port waits for approval.
Flagged for that decision: the port target (current source default is the
pocket QML shell from this session; the plan says `--toolkit qml` with Tk
staying default), the success/warn/error hex values (chosen #1B7A3E /
#B45309 / #C42B1C), the measurement-screen text colors (#F2F4F7 / #9AA3AB),
the 88px clock token, and the results screen's primary action
(「履歴に保存」 as a placeholder). Records only; code and tests unchanged.

## Previous checkpoint (2026-11-24 pocket default + oscilloscope mark)

Adopted the pocket shell as the provisional default desktop UI and replaced
the mark with the chosen oscilloscope proposal (#10). `perflens gui` now
defaults to `--toolkit pocket` and falls back to Tk with a hint when PySide6
is missing; explicit `--toolkit tk|dpg|qml` remain. The window/taskbar icon
(`_window_icon`), `qml/PerfLensLogo.qml`, the pocket header, and the pocket
home watermark all use the same ring + ticks + trace + coral spike geometry
(ticks drop below 48 px in the icon and 30 px in QML). The window adapts to
the desktop (minimum 600x420; verified at 640x460/683x512, i.e. 1024x768 at
150%), and the icon includes 1.5x/2x sizes. The Windows bundle
still launches Tk because PySide6 is not bundled. The pocket shell now also
implements live capture (worker thread, Ctrl+Shift+F12 stop hotkey,
auto-minimize), saved-Run history (open by re-analyzing the Raw CSV), and
two-Run comparison with metric deltas and warnings; Linux shows the capture
card as Windows-only. Capture presets (標準/互換/WPR診断) mirror Tk, and CSV
results expose「計測として保存」so History picks them up. Capture now minimizes
before PresentMon starts (Tk's focus order), restores on failure, records a
focus warning, and shows ETL/ETW/warning notes on the result card. A capture
options sheet records frame generation (不明/あり/なし). Tests: 790 passed / 2
skipped with PySide6 (Linux); icon sizes 16-256 were checked offscreen
(`artifacts/logo-adoption-20261124/`, gitignored). Windows headless passes
786/6, and the interactive check on the 1024x768@150% host passed
(user-confirmed 2026-11-24): the window fits, the oscilloscope mark appears in
the title bar/taskbar, Japanese text and all four tabs/sample/chart flows
render correctly. Windows headless verification against the real platform
store also passed for history list/open and two-Run comparison (sample CSV
Runs). Windows end-to-end acceptance used the repository's real D3D11/DXGI
swapchain workload in the interactive session: the pocket capture bridge
recorded 331 samples at 60.00 FPS, saved a platform Run, and reopened it from
History (60.0 FPS). A second interactive run reported hotkeyActive=True with
333 samples at 59.98 FPS; the temporary Scheduled Tasks, workload, and its
window were removed. SSH session 0 cannot register RegisterHotKey, which is why
the hotkey check ran interactively. Remaining: an optional real-game
confirmation,
PySide6 redistribution (LGPL) + SBOM/NOTICE/installer/validator, and the
final toolkit ADR (ADR-046 is provisional; ADR-045's DPG path is not the
selected direction).

## Previous checkpoint (2026-11-24 pocket preview shell on master)

Added an opt-in iPhone-style Qt Quick shell: `perflens gui --toolkit pocket`
loads `qml/Pocket.qml` with a light palette (`POCKET_COLORS` in
`qml_app.py`), floating tab bar, grouped candidate rows, capsule buttons, and
an area-filled frame-time chart. Existing surfaces are untouched: Tk remains
the default and packaged UI, `main.qml`/`--toolkit qml` are unchanged, and the
chart item only reads new optional tokens (`chartFill`, `chartVerticalGrid`,
`chartLineWidth`) that other palettes never set. `run_qml_gui(pocket=...)`
and the CLI `choices` gained the new value; `_preload_qt_dlls()` is now
Windows-only so the preview can run on Linux. Verified offscreen renders at
1180x820, 1180x660, and 900x660 plus an error-state grab; full suite 776
passed / 2 skipped with PySide6 installed (Linux). No subagent was used, per
the user's instruction, so the review was self-review plus the new tests.
Remaining: Windows visual/DPI check, optional-dependency + license/SBOM wiring
for PySide6, and the toolkit ADR (still open since ADR-045).

## Previous checkpoint (2026-11-21 whole-repo read-only review on master)

Independent read-only review of master @ `a1bbcdd` (751 passed / 2 skipped on
Linux; validator/compileall/CLI smoke OK). Key findings: (major) `feature/qml-ui`
(`0d36fc6`) diverged before the 2026-11-21 hardening commits, so it lacks the
cross-process manifest lock, catalog close, CSV import checks, and GUI self
fix; (major) `a1bbcdd` is not recorded in STATE/BACKLOG/CHANGELOG; (major)
ADR-045 (Dear PyGui accepted) contradicts actual packaging (Tk shipped, DPG
uncollected, QML migration in progress) with no replacement ADR. Next 3:
(1) sync `feature/qml-ui` up to `a1bbcdd` and record the fix in the 3 logs,
(2) settle the GUI toolkit ADR (QML/PySide6 licensing + packaging rules),
(3) run the Windows release gates (signing, clean install/uninstall, live
re-verification) before any distribution. No code changed; review only.

## Previous checkpoint (2026-11-19 fused gauge logo, awaiting Windows)

Branch `feature/qml-ui` (pushed `0d36fc6`). Logo fuses gauge arc + bars +
waveform (code-drawn, all themes); taskbar icon matches. Cumulative bundle
sent (includes AppUserModelID fix); old bundle removed from Desktop.

## Previous checkpoint (2026-11-19 taskbar icon done, Windows offline)

Branch `feature/qml-ui` (pushed). Runtime-drawn window icon (vivid waveform,
no binary asset). Full suite 756 passed / 3 skipped (this env). Windows is
powered off; bundle transfer + taskbar check pending its return.

## Previous checkpoint (2026-11-19 logo + simple rows, awaiting Windows)

Branch `feature/qml-ui` (pushed). Waveform logo mark (code-drawn, all
themes), game rows show names only (badges/IDs removed, order kept).
Full suite 756 passed / 3 skipped (this env). Bundle sent.

## Previous checkpoint (2026-11-19 QML game list wired, awaiting Windows)

Branch `feature/qml-ui` (pushed `4ce2c3b`). Home shows async candidates via
Tk's list_candidates (searching/empty/failure distinct, fullscreen-first,
low-confidence selectable). Added `--toolkit qml`. Capture start is next.
Full suite 756 passed / 3 skipped (this env; Qt tests skip w/o PySide6).
Bundle sent.

## Previous checkpoint (2026-11-19 screen fade-in added)

Branch `feature/qml-ui` (pushed). Window fade-in 500 ms + per-screen 400 ms
(non-blocking, reduced-motion flaggable). Tests pin reduced motion for
deterministic pixels. Full suite 756 passed / 3 skipped (this env). Bundle
sent; awaiting Windows check.

## Previous checkpoint (2026-11-19 vivid default + 480ms motion)

Branch `feature/qml-ui` (pushed). Vivid is default (slightly brighter,
contrast ratios recorded), light/dark selectable, 480 ms entrance motion,
test theme pinned to vivid. Full suite 756 passed / 3 skipped (this env).
Bundle sent; awaiting Windows check.

## Previous checkpoint (2026-11-19 QML bright themes + motion, awaiting pick)

Branch `feature/qml-ui` (pushed). PERFLENS_QML_THEME=light|vivid (+default
dark), trimmed copy, 180 ms entrance motion (reduced-motion flaggable).
Offscreen PNGs for both themes verified. Next: Windows pick + GPU/DPI check.

## Previous checkpoint (2026-11-19 QML audit quick fixes, Windows check next)

Branch `feature/qml-ui` (pushed `a253fa6`). Applied 7 small Astra findings:
stale-result guard, sample mode, honest guide wording, footer status, full
error text, Ctrl+O/F1, keyboard chart nav. Game list + capture start remain
open (Windows-only, next). Full suite 756 passed / 3 skipped (this env).
Bundle sent; awaiting Windows verification.

## Previous checkpoint (2026-11-18 QML stylish restyle, screenshots verified)

Branch `feature/qml-ui` (pushed). Shared QML components (UiButton, UiSurface,
PageHeading, EmptyState, FrameChartPanel), active-tab underline, metric
cards, chart legend/axes, 180 ms adornment transitions
(`PERFLENS_REDUCED_MOTION=1` disables). Offscreen PNGs of all 4 screens
verified. Next: Windows visual + DPI/GPU check.

## Previous checkpoint (2026-11-18 QML dark theme + DLL fix, Windows-verified loading)

Branch `feature/qml-ui` (pushed `e7e018f`). Fixed QML plugin DLL resolution
(preload 52 Qt6Qml/Qt6Quick DLLs, ~0.35 s) and unified dark theme (Basic
style, Yu Gothic UI, headline/body type scale) after Windows feedback.
Offscreen PNGs verified headless. Next: Windows visual check of themed UI
+ file dialog.

## Previous checkpoint (2026-11-18 QML Phase 2 results screen done, Astra-reviewed)

Worktree `../PerfLens-qml`, branch `feature/qml-ui` (pushed `ec2ae06`).
Sol implemented the independent QML results screen: CSV open, headline
metrics, QQuickPaintedItem frame-time chart, drag pan / wheel zoom / reset
(8 files, Tk/DPG untouched, no Graphs/Charts). Astra narrow review (3 points
only, quota-conscious): shutdown waitForDone hang mitigated with a bounded
5 s wait; 800k-point pan cost (~44 ms, over 16 ms budget) and time-based
bucketing backlogged — realistic captures are <100k points (measured ~5 ms
full / ~0.9 ms window). Full suite 756 passed / 3 skipped (this env).
Next: Windows interactive feel check, history/compare/settings, CLI flag.

## Previous checkpoint (2026-11-18 QML Phase 0/1 + chart decision done)

Worktree `../PerfLens-qml`, branch `feature/qml-ui` (pushed).
Phase 0/1 recorded in `docs/ARCHITECTURE_QML.md` (branch).
Chart decision (`docs/CHART_DECISION.md`, branch): Qt Graphs/Charts are
GPLv3-only (verified) and excluded; headless benchmark of Shapes/Canvas/
custom PaintedItem/PyQtGraph done on Windows; custom QQuickPaintedItem
adopted (LGPL-clean, verified spikes, fastest update path, no plugin
fragility). LOD + viewmodel tests green (10 passed). Next: Phase 2 app
scaffold completion (results screen + bridge wiring), then interactive
GPU check on Windows.

## Previous checkpoint (2026-11-17 DPG scaffold done, Windows green)

DPG frontend scaffold complete (app/results/history/dialogs/viewmodels/
theme, winutils extraction, `--toolkit dpg` preview flag, ADR-045, MIT
snapshot). Linux 743 passed / 2 skipped; Windows 742 passed / 3 skipped
(delta is POSIX-only skips). Awaiting user visual check on the Windows
desktop (`perflens gui --toolkit dpg`); Tk remains default until parity.

## Previous checkpoint (2026-11-17 DPG port decided, spike passed)

Human decision: switch the desktop GUI from Tkinter to Dear PyGui 2.3.1
(MIT; snapshot in licenses/dearpygui/) to shed the analysis-tool feel.
Spike verified on Windows: context/theme/viewport setup, Yu Gothic JP font,
tables, plots (rendering itself needs an interactive desktop, untestable
over SSH). ADR-045 recorded; Tk improvements superseded by the port design.
Implementation: new src/perflens/dpg_app.py reusing all core services;
Tk stays until parity, then removed. Packaging/SBOM/validator follow.

## Previous checkpoint (2026-11-17 event-aware diagnosis done, all green)

Feature + review fixes complete. Linux 722 passed / 2 skipped; Windows
721 passed / 3 skipped (delta is the POSIX-only skip); Windows PyInstaller
build + `--dist` validation OK with the new code. Independent reviews
(GPT-6.1 whole-project, DeepSeek feature) both closed with all findings
addressed or backlogged with reasons.

## Previous checkpoint (2026-11-17 review fixes applied, Windows re-verify next)

Applied the DeepSeek independent review (verdict fix-first; every finding
re-verified): B1 answers-path fix + regression test; M1 all-excluded
handling; M2 skipped-vs-no-loading wording; M3 episodes in AI handoffs and
results-screen summary JSON; M4 history facts moved to the history worker;
M5 post-save answers persist to the saved Run; M6 extraction-parameter
tracking with mismatch warnings; CLI pending/missing-file fixes; strict
answers validation; docs honesty fixes.

Validation: 722 passed / 2 skipped; `compileall`; Windows package
consistency; `git diff --check` passed. Windows suite + rebuild pending.

## Previous checkpoint (2026-11-17 event-aware diagnosis implemented)

Implemented user-confirmed stall episodes: `src/perflens/events.py`
(deterministic extraction, max-3 questions, JSON answers, gameplay
recompute via the same AnalysisPipeline math, bounded AI/export
serialization). GUI results screen asks after capture (live + CSV),
persists to session dir, carries into saved Runs, shows gameplay card;
history shows stored answers read-only. CLI prints episodes and honors
`--event-answers`. Real-data verified on the user's captures (FG 16k and
18k frames: episodes extracted, questions selected, gameplay recomputed
with traced exclusions). The exact reported teleport case (43 stutters /
501.6 ms) was not found in current sessions, so end-to-end on that data
is unverified. WPR failure needs no code change (episodes are PresentMon
observations; ETL absence is a stated limitation).

Validation: 712 passed / 2 skipped; `compileall`; Windows package
consistency; `git diff --check` passed. Windows re-verified 711 passed /
3 skipped (delta vs Linux is the POSIX-only skip). Independent review
(DeepSeek) running.

## Previous checkpoint (2026-11-17 WPR conflict diagnosed on the real machine)

High-detail start failed with 0xc5585011: a foreign file-mode NT Kernel
Logger session holds the kernel logger (no autologger/task, ETL at 100 MB
cap). Normal PresentMon capture was unaffected (session completed). Product
now explains the conflict with owner-inspection guidance instead of the raw
code; never stops foreign sessions. Fix committed as 627d869; Windows sync
pending.

## Previous checkpoint (2026-11-17 build-info verified on Windows)

`build-info.json` stamping + `--dist` validation pass on the real Windows
machine (Python 3.12.10, Tcl/Tk 8.6.15 read from shipped `_tcl_data` /
`_tk_data` scripts, PyInstaller 6.22.2). DLL version resources are stale
(8.6.2) and rejected as a version source. CI Windows failures fixed:
`core.autocrlf=true` checkouts rewrote presentmon line endings; added the
`-text` rule with an autocrlf-clone verification.

## Previous checkpoint (2026-11-17 comparison semantics decided)

Human decision applied: missing Environment/Machine snapshots warn instead
of blocking (own CSVs/legacy Runs usually come from the same PC; confirmed
differences still block). Spec documents the behavior. Windows re-verified
697 passed / 3 skipped; Linux 698 passed / 2 skipped.

## Previous checkpoint (2026-11-17 external review fixes)

Applied the GPT-6.1 whole-project review (verdict fix-first, no files touched
by the reviewer; every finding re-verified against code before fixing).
Fixed: AI-prompt privacy leak (status window titles + logs; both reproduced
then closed with regressions), export-overwrite gaps (source CSV, legacy
session root, GUI source path; regressions), --dist shipped-contents
verification (byte-identity vs repo, runtime DLL names, build-info.json
stamping via build_windows.ps1 + new stamp_build_info.py; fake-dist negative
tests), FG tri-state/overflow, doc overstatements (CSwitch presence, coverage
wording, CEF notice, opt-in never-release warning). Backlogged: TIME-001
(QPC + legacy start-time), cross-process locking, catalog freshness,
ownership-persistence warning. Open human decision: comparison default
semantics (review major #4).

Validation: 698 passed / 2 skipped; `compileall`; Windows package
consistency; `git diff --check` passed. Not yet re-run on Windows.

## Previous checkpoint (2026-11-17 Windows build verified)

PyInstaller build succeeded on the Windows machine
(`dist\windows\PerfLens\PerfLens.exe`) with `--dist` validator OK.
Dist contents verified: NOTICE.md, sbom.cdx.json, licenses\PerfLens\LICENSE,
python/pyinstaller/tcltk snapshots, PresentMon 4 files with hashes; DLL set
is the expected CPython 3.12 + Tcl/Tk 8.6 + VC runtime only. Signature check:
NotSigned (no certificate; human decision needed). Installer compilation and
clean-machine install/uninstall verification still await Inno Setup 6
installation (human answer pending).

Validation (Linux): 690 passed / 2 skipped; `compileall`; Windows package
consistency; `git diff --check` passed. Windows suite: 689 passed / 3 skipped.

## Previous checkpoint (2026-11-17 Windows suite green, build next)

Fixed all 12 Windows-only test failures with test-only changes (no product
code touched): UTF-8 in the full-width-PID CSV test, POSIX-roots test
skipped on Windows, hermetic default WPR recovery root on Windows (also
removed the stale `sessions\session\wpr_recovery.json` test pollution from
the real %LOCALAPPDATA%), xperf probe disabled in call-counting tests.
Windows suite 689 passed / 3 skipped; Linux suite 690 passed / 2 skipped.
PyInstaller build + --dist verification queued on the (currently idle)
Windows machine. Inno Setup 6 is not installed there; installer compilation
awaits the human's answer on installing it.

Validation (Linux): 690 passed / 2 skipped; `compileall`; Windows package
consistency; `git diff --check` passed.

## Previous checkpoint (2026-11-17 rights gaps closed)

Human decisions applied: PerfLens is MIT (LICENSE, copyright holder
parumezatizu); installer license page switched from PresentMon's MIT to the
project license (AppPublisher/AppCopyright set); TraceProcessing extractor
stays out of distributions (opt-in developer build only, so the unmet EULA
conditions and the WPT perf*.dll question are moot for releases and the DLL
confirmation is deferred); WPT written confirmation deferred until a release
needs it. Version/copyright/license now displayed via `perflens --version`
and the GUI help. Added deterministic CycloneDX SBOM
(packaging/generate_sbom.py -> packaging/sbom.cdx.json) and verbatim license
snapshots for PyInstaller-bundled runtimes (CPython 3.12.10 PSF-2.0,
Tcl/Tk 8.6.15 TCL, PyInstaller 6.22.2 bootloader exception) with provenance
SHA-256s; spec and installer ship them in licenses\; validator checks license
text, snapshot hashes, SBOM consistency, and __version__ sync. ADR-044;
ESCALATION pending list updated (only Linux distribution channel remains).
Independent DeepSeek review returned no blockers; all findings fixed before
commit (EULA wording corrected to PerfLens's own notice; exact per-file hash
mapping; SBOM version oracle; installed-LICENSE installer checks; pyproject
MIT metadata; onedir LICENSE; -text gitattributes). Four reviewer mutants
verified to fail validation.

Validation: 690 passed / 2 skipped; `compileall` for `src` and `tools`;
Windows package consistency (incl. new license/SBOM checks); `git diff --check`
passed.

## Previous checkpoint (2026-11-17 user-facing specification)

Wrote docs/SPECIFICATION_JA.md: a plain-language spec covering what PerfLens
does, how measurement works (PresentMon v2.5.1 bundled; optional WPR Light
with CSwitch+ReadyThread; FG declaration + alternation auto-check; no per-frame
FG separation), bundled components and their rights (PresentMon MIT;
TraceProcessing proprietary EULA with 4 distribution conditions, 2+ unmet;
.NET notices; unresolved WPT DLL question; PerfLens itself unlicensed),
the release checklist, local-first data handling, and honest limitations.
Linked from README. No code changes.

Validation: full suite 680 passed / 2 skipped (unchanged); packaging
validator; `git diff --check` passed.

## Previous checkpoint (2026-11-17 FG alternation auto-check)

Implemented the honest FG verification the user asked for: `detect_frame_
generation_alternation` (lag-1 autocorrelation of per-frame GPU busy, measured
-0.36 on the user's FG capture vs +0.98 without FG) plus
`frame_generation_consistency_note`, wired into GUI results (warning/note vs
declared state) and CLI capture output. Real-data verified. Product GUI ETL
path still defers over-limit exports by design (Issue #14 follow-up).
Two independent subagent reviews (game-label/FG changes; packaging/docs)
returned no blockers; all findings addressed before commit.

Validation: 680 passed / 2 skipped; `compileall`; Windows package consistency;
`git diff --check` passed.

## Previous checkpoint (2026-11-17 WPR ETL pipeline unblocked)

The user asked to resolve the WPR analysis story. All four sub-problems moved:

- Past results: verified working end to end on Windows (catalog hit, 2 Runs,
  reanalysis succeeds, history filters match). No code change needed.
- FG separation: per-frame separation is infeasible with our data (verified:
  PresentMon releases notes confirm a `FrameType` column exists since v2.3.0
  for Intel XeSS XeFG / AMD Fluid Motion Frames only — NOT DLSS FG or FSR FG;
  v2.5.1 README shows it is a Beta opt-in (`--track_frame_type`, requires
  driver/app instrumentation), absent from default output; our collector uses
  v2 metrics without the flag. Measured traces show no bimodal signature, and
  enabling the flag would interact badly with FrameTime=0 rows, which
  csv_reader would silently skip. Heuristic separation is rejected; metadata
  declaration stays the approach).
- Game identification: shipped in adf068e (install-dir labels, window titles).
- WPR/ETL (resolved to working state on the test machine):
  - Installed .NET 8 SDK (winget) and published the extractor (self-contained,
    non-single-file: single-file breaks wpt/ native resolution with
    ArgumentNullException — verified).
  - Fixed `StutterLight.wprp`: added `CSwitch` + `ReadyThread` (old profile
    yielded ZERO context switches, making classification impossible).
    Overhead sanity: +1.22pp total CPU on 24 logical CPUs; ~4.4 MB/s ETL.
  - Fixed `PerfLens.spec` to bundle the publish tree recursively (was silently
    dropping `wpt/`) and `publish-extractor.sh` to not use single-file.
  - Verified end to end on a real 10 s kernel trace, then on the user's
    60 s high-detail game capture (39.5 MB ETL, 403k context switches):
    standalone classification works. It also exposed a real analyzer bug:
    disk_io rows with `initialize_rel_ns == 0` (initiation predates tracing)
    were measured from trace origin, fabricating a 62.8 s candidate.
    Fixed (skip + visible warning; regression test fails without the fix);
    the same capture now yields 1 moderate (30 ms A+F) + 2 severe mixed D+E
    (~0.7–1.1 s, 132 hard faults each) + 1 trace-spanning aggregate flagged
    as edge-anchored. PresentMon ground truth stayed smooth, ruling out any
    minute-long visible hitch. Product GUI path still defers over-limit
    exports by design (393k rows vs 25k cap; compact streaming = Issue #14).
  - Recorded redistribution groundwork: `licenses/TraceProcessing/` (EULA RTF,
    SHA-256 verified against independent research),
    `licenses/dotnet/` (verbatim MIT + third-party notices from runtime
    8.0.34), NOTICE.md section, validator checks. Release bundling still
    blocked on human decisions (project LICENSE, copyright notice,
    indemnification, WPT DLL written confirmation) — see ops/ESCALATION.md.
  - Remaining for real-game classification: one high-detail capture with the
    game running (user action), then headless extract + classify.

Validation: 679 passed / 2 skipped; `compileall` for `src` and `tools`;
`packaging/validate_windows_package.py`; and `git diff --check` passed.
GUI unaffected by this cycle (no GUI changes).

## Previous checkpoint (2026-11-17 game labels and frame-generation tracking)

The user measured Wuthering Waves twice on Windows (FSR Balanced+FG vs FSR
off) and asked for four things: viewable past results, FG separation, better
game identification, and the current WPR story. Findings and changes:

- Past results: verified working. Both Windows Runs reanalyze headlessly
  (`ReanalysisService.analyze` succeeds for both); open them from the GUI's
  「保存済みの計測」. No code change needed.
- FG separation: PresentMon v2.5.1 CSVs carry no per-frame generated-frame
  flag, and the measured traces show no bimodal signature (tight FrameTime
  distribution; GPUBusy substantial on all frames), so per-frame separation is
  infeasible. Implemented honest metadata tracking instead: `CaptureRequest`
  / `SessionOrchestrator.start` accept `frame_generation` ("on"/"off"/
  "unknown"); CLI `--frame-generation`; GUI "FG有効" checkbox (untouched =
  "unknown", read at capture start so settle-window toggles count); manifest
  `capture.frame_generation` + environment attribute; results note; history
  detail line; non-blocking `FRAME_GENERATION_MISMATCH` / `_UNKNOWN`
  comparison warnings. Strict environment equality ignores `display_name` and
  `frame_generation`.
- Game identification: installed-folder product names
  (e.g. "Wuthering Waves Game") are derived via
  `display_name_for_executable` (skips packaging dirs, generic folder names,
  dot segments, short names) and recorded with the window title in the
  session manifest (`display_name` capped at 128 chars, `window_title`
  normalized and capped at 512; titles never fail a capture). Legacy import
  carries them into environment attributes; history and results combine them
  at render time via `combine_display_label`. No claim that a process is a
  game; labels stay traceable to the exe name.
- WPR: unchanged. The two user Runs used the standard preset (PresentMon
  only, no ETL). WPR Light remains opt-in via the high-detail preset; ETL
  classification needs the separate TraceProcessing extractor, which is not
  bundled — the product reports extractor-unavailable, as documented.

Privacy note: `window_title` may contain user content (document names). It is
stored only in the local v0 session files, never in platform Environments or
exports; do not copy it into shared reports.

Independent DeepSeek review found no blocker; all major findings fixed before
commit (tri-state FG with settle-time read, title normalization instead of
hard failure, corrected coverage test, STATE/BACKLOG/CHANGELOG sync, label
length caps, shared label helper, FG wording, FG history note, CLI FG output).

Validation: 675 passed / 2 skipped; `compileall` for `src` and `tools`;
`packaging/validate_windows_package.py`; and `git diff --check` passed.
GUI main screen re-verified under Xvfb (table full width, fixed bottom action
bar with FG checkbox).

## Previous checkpoint (2026-11-16 efficiency audit)

The user asked for a full-project audit while away, with emphasis on
inefficiency. Three independent read-only reviews covered core performance,
GUI/history, and packaging/docs. Measured fixes on a synthetic 200k-row
PresentMon CSV (10 MB):

- AI prompt generation: 1.50 s -> 0.25 s by streaming statistics and keeping
  only the bounded slow-frame heap (1M-row projection: ~8.3 s -> ~1.3 s).
- Analysis: 0.44 s -> 0.09 s by validating one boundary sample instead of every
  frame; diagnostics dropped its duplicate full validation pass.
- Derived normalized persistence: peak RSS 532 MB -> 210 MB by streaming the
  normalized JSON to a temp file instead of materializing a sample tuple,
  JSON string, and bytes copy. The normalized artifact is still 65 MB for this
  input; its size remains a known limit.
- Diagnostics: `_duration_ratios` uses running sums instead of three float
  lists; ETL CPU-context coverage precomputes sorted starts once.
- Analysis JSON now bounds persisted stutter candidates to 1,000 with omitted
  counts; history chart downsampling no longer builds every point before
  discarding 99.9%.
- `CsvReader(allow_truncated_final_row=True)` is used by live sessions,
  normalization, and CSV analysis so a PresentMon stop that leaves a partial
  final line keeps the valid prefix instead of failing the whole capture. The
  strict default remains for direct CSV API callers.

Reliability and GUI:

- Added per-Run manifest locks. An 8-thread `put()` regression now keeps all
  eight artifacts registered (previously one survived).
- Added a per-store artifact hash cache keyed by path/size/mtime; the GUI reuses
  one platform store for history.
- History load tries the SQLite catalog first, compares catalog/disk counts,
  uses `started_at` ordering, and skips corrupt/symlink manifests while showing
  a skipped count. This fixes the full rebuild on every start and the
  one-bad-manifest-hides-all failure.
- GUI process enumeration and filter application moved off the Tk thread
  (debounced search); worker polling reschedules in `finally`; an owned
  collector is stopped in the background if a post-start UI error occurs;
  analysis has a 15-second slow warning; chart resize redraws are debounced.
- CSV analysis now has "計測として保存" and `perflens analyze --save-run`,
  registering the CSV as a Raw Run so Linux history/comparison has a real data
  source. Verified end-to-end under Xvfb: CSV -> results -> saved Run -> history.

Release/docs:

- Added `.github/workflows/ci.yml` (Linux and Windows pytest/validation).
- `requirements-build.txt` now includes pytest, so the documented Windows
  build command works on a fresh venv.
- Version consistency is validated across `pyproject.toml`, the Inno Setup
  script, and `build_windows.ps1`.
- README now distinguishes the bundled WPR/ETL capture from the opt-in
  TraceProcessing classifier, documents CLI as source-only, and documents the
  `platform/` Run store. Quality gates include Windows commands.
- Licensing/distribution decisions that require the user (project LICENSE,
  Linux release channel, TraceProcessing redistribution) are recorded in
  `ops/ESCALATION.md`; no license was invented.

Validation: 659 passed / 2 skipped; `compileall` for `src` and `tools`;
`packaging/validate_windows_package.py`; and `git diff --check` passed.
A Windows real-test runbook now exists at `docs/WINDOWS_REAL_TEST.md`; it is
not a substitute for executing the run. Remaining: no Windows live-capture/
installer run in this cycle; normalized JSON size remains open; full history paging
(Issue #11), SBOM generation, project license, and a Linux binary distribution
remain release tasks.

## Previous checkpoint (2026-11-16 usability overhaul)

The user asked for a usability-focused overhaul, a manual, a project audit, and
a commit/push, and explicitly allowed large changes. Work started from clean
`master` at `6fe22d9` with `origin/master` matching. The prior ETW P0
investigation was not resumed or modified; its 56 untracked local evidence
directories were preserved.

Delivered:

- New `src/perflens/presentation.py`: one source-neutral `AnalysisPresentation`
  for live sessions, imported CSVs, and the bundled sample. It owns metric
  labels/hints, confidence wording, bounded chart downsampling, deterministic
  "next steps" recommendations, Markdown/JSON reports, CSV analysis, and a
  deterministic 1,800-frame sample.
- GUI rework in `src/perflens/gui.py`: 1200x820 centered window, Windows DPI
  awareness, Japanese first-run guide, CSV import (`Ctrl+O`), sample mode,
  in-app help (`F1`), a Linux offline card, translated candidate reasons,
  readable preset labels, scrollable result page, recommendation card, metric
  explanations, full-width chart with stutter markers, Markdown report save,
  and safer action layout.
- CLI `perflens analyze <csv>|--demo [--json] [--markdown]`; `gui` no longer
  constructs `WindowsProcessProvider` before dispatch, so Linux can start the
  GUI.
- Audit fixes: an AI prompt build/write failure now adds a warning and keeps the
  completed session instead of marking it failed (Issue #10 behavior); history
  listing now orders by `started_at` descending before truncation so new runs
  are not dropped (Issue #11 symptom); Linux default storage moved from a
  relative `sessions/` directory to `~/.local/share/PerfLens`.
- Docs: rewritten user-first README, new `docs/MANUAL_JA.md`, screenshots in
  `docs/images/`, updated `docs/UI_DESIGN.md`, `docs/PROJECT_STATUS_JA.md`, and
  corrected stale GitHub-remote guidance in `WINDOWS_SETUP.md`.

Validation: `.venv/bin/python -m pytest -q` passed 653 with 2 skipped;
`compileall`, `packaging/validate_windows_package.py`, and `git diff --check`
passed. GUI screenshots were rendered under Xvfb on Linux for selection,
capture, results, and help screens. Windows live capture was not re-run in this
cycle; Windows-only focus/hotkey and PresentMon behavior remain dependent on
existing verification.

Independent review found no blocker. Major findings were fixed before commit:
the Tk worker poller now reschedules in `finally` and routes dispatch errors to
the failure view; the selection page is scrollable and window geometry is
scaled/clamped for high DPI and small screens; CSV import has a 256 MiB bound;
the Linux storage move falls back to legacy `sessions/`/`platform/` when the
new directory does not exist; PageUp/PageDown scroll the result page; the
offline card is Linux-only; `UNDETERMINED` and CSV-specific recommendations were
added; file dialogs use the main window as parent; CLI exports protect the
session root too; and a missing AI prompt no longer displays a misleading path.
Remaining limits: full history paging/cursor beyond the current limit
(Issue #11) is still open, catalog ordering compares ISO text (UTC writes are
unaffected), the two chart renderers remain separate, and no Windows live
capture or installer smoke test was performed in this cycle.

## Previous objective

Add optional PresentMon live stutter-candidate detection and bounded WPR Light
collection with post-stop, clock-verified ETW correlation, while retaining
PresentMon-only compatibility and immutable Raw artifacts.

## Previous phase

P0 recovery continuation after the forced local-session restart. Recovery
documentation and the counterfactual interpretation guard/test were committed
and pushed as `dc15ce59057a382f68542629f5aa6ae9f84941e3`; `HEAD` matches
`origin/master` and the tracked tree is clean. The 56 local recovery evidence
directories remain untracked and preserved; all 50 SHA-256 manifests and 248
referenced files verify. During recovery, the local process scan found no WPR,
xperf, trace-gate, PresentMon CLI, pytest, or ETL-analysis task; existing
`codex resume` and Blender MCP SSH processes were left untouched.

A fresh read-only Windows snapshot at 2026-10-09 13:02:13.6728173 UTC reports
that Windows itself is still booted since 2026-10-01 12:00:18.335 UTC; WPR is
not recording. `xperf -loggers` lists 40 loggers versus 41 at 12:29. The only
identity difference is `WindowsUpdate_trace_log` disappearing; no new logger
appeared. The DWM-named logger remains ID `0x29`, HWiNFO64 ID `0x28`, and
PMService ID `0x1d`. DWM/HWiNFO64 session-wide `Events Lost` are
1,149,424,149 / 205,718,700; each has 256 free buffers and zero logged or
realtime buffer-loss counts. PMService remains at zero. A 13:04:48 targeted
process query found PresentMonSharedService PID 4772, HWiNFO64 PID 40944,
RadeonSoftware PID 14272, 19 `sshd.exe` matches (including its query chain),
and no `PresentMon-x64.exe`, WPR, xperf, or trace-gate process. These are
point-in-time observations, not event/provider attribution.

An offline scan of the pinned saved observer CSV covered all 71,694 Event 19
rows. Matching DXGI `STATUS_NO_MEMORY` notices for lost event IDs 42/43 appear
only in DWM, RSX, and Standard rows in this retained observer output; all
three include target PID/TID 42724/2300. No matching HWiNFO/PMService notice
appears in that subset. This does not prove those sessions had no other loss
or identify the initiating peer. Independent review verified the CSV hash,
22-field layout, mapping, and counts.

The same independent review found a major interpretation limit in the
approved STOP runner: it checks current peer-set stability across its own
cohort, not equality with the full October 7 peer set. RSX appears in the
October 7 notices but is absent from the latest October 9 inventory. The
runner now records `current_conditions_only`, no historical peer-set
comparison, and unsupported historical attribution in its generated inputs;
the experiment plan carries the same limit. Thus even a successful STOP
would test the target under test-time conditions and would not alone prove
the October 7 initiating peer. Exact attribution remains unresolved, and the
identity-guarded STOP is still unperformed because Enterprise Code Integrity
blocks the unsigned helper. All 248 entries in 50 recovery manifests verify.
See [`ETW recovery checkpoint`](investigations/ETW-RECOVERY-2026-10-09.md).

Recovery validation is complete: the focused counterfactual suite passed 17
tests; `.venv/bin/python -m pytest -q tests` passed 600 with 2 skipped;
`.venv/bin/python -m pytest -q tools/wpr_etl/tests` passed 34; and
`.venv/bin/python -m pytest -q` passed 634 with 2 skipped. Windows package
consistency, `.venv/bin/python -m compileall -q src`, and `git diff --check`
passed. Independent Luna follow-up found no blocker, major, or minor issue.
The Windows STOP/runtime probe remains unexecuted because Enterprise Code
Integrity blocked the unsigned helper before the target command; no ETW state
was changed.

P0 recovery continuation (read-only, latest snapshot approximately 2026-10-09
12:29 UTC): WPR is not recording and the complete xperf inventory has the same
41 logger name/ID pairs as at 12:23. Offline comparison found all provider
Trace Flags and other non-runtime logger settings equal at both snapshots for
those 41 sessions (runtime counters, buffer counts, and logger thread IDs
excluded); a transient change-and-revert cannot be ruled out.
DWM and HWiNFO session-wide Events Lost rose to 1,144,232,655 and 201,033,390
respectively; both report 256/256 buffers free and zero logged-buffer loss.
PMService remains at zero. The selected
process check again found PresentMonService, HWiNFO64, RadeonSoftware, and 17
sshd instances, with no listed wpr/xperf/trace_gate/PresentMon-x64 process.
These are stable selected process categories/counts, not exact PID continuity;
the SSH query chain changed between snapshots. This is read-only point-in-time
evidence; it does not attribute provider/event loss or establish a rate.
Independent review of the prior 12:23 wording found
no blocker, major, or minor issue; this new snapshot still needs review. Exact
peer attribution remains unresolved. All 207 entries in 42 recovery manifests
verify. The identity-guarded STOP remains unperformed due the unsigned-helper
signing block. See
[`ETW recovery checkpoint`](investigations/ETW-RECOVERY-2026-10-09.md).

P0 recovery continuation (read-only, 2026-10-09 12:23 UTC): a complete
`xperf -loggers` inventory contains 41 sessions versus 42 at 12:06;
RSXTraceSession (ID 0x2e) and discord_game_perf (ID 0x2f) are absent, while
WindowsUpdate_trace_log (ID 0x2a) is newly present. The other 40 names/IDs
match. The DWM-named logger remains with DXGI level 0xff, all 256 buffers
free, zero buffer loss, and session-wide Events Lost=1,143,889,575;
HWiNFO64 remains with the same mask and Events Lost=200,700,093; PMService
remains at zero. These counters do not identify provider/event loss. A
read-only WPR status reports not recording. The filtered process snapshot found
Intel PresentMon service PID 4772, HWiNFO64 PID 40944, RadeonSoftware PID
14272, and 17 sshd processes (including this query chain), with no listed
wpr/xperf/trace_gate/PresentMon-x64 process. No target process/session control
was performed; the SSH query spawned transient collection processes.
The three attempted RSX/Discord PDH reads comprised one malformed-path query
and two byte-identical invalid-data queries; no counter values were used.
All 201 entries in 41 recovery manifests verify. Independent Luna review found
no blocker or major issue and prompted wording corrections to the inventory
timing and repeated PDH query. Exact peer attribution is unresolved; the
approved guarded STOP remains unperformed due the unsigned helper signing
block. See
[`ETW recovery checkpoint`](investigations/ETW-RECOVERY-2026-10-09.md).

P0 recovery continuation (read-only, latest successful PDH sample at
2026-10-09 12:16:27 UTC): the targeted six-counter query succeeded and reports
DWM-named realtime consumers=0 / session-wide Events Lost=1,143,258,324,
HWiNFO64=1 / 200,170,190, and PMService=1 / 0. A preceding five-session
query is invalid: `typeperf` returned `0xC0000BC6`, and the emitted header has
6 fields while the sample row has 10 values, so none of its values are
attributed. The 12:09 Windows process snapshot is still the latest saved
Windows process inventory; it found WPR inactive and no wpr/xperf/trace_gate/
PresentMon-x64 process. The current local process scan found no WPR/xperf/
PresentMon/trace-gate or ETL-analysis task; existing Codex and SSH connections
were left untouched. All 173 entries across 37 recovery manifests verify.
These session-wide counters do not identify a process owner, provider/event,
or the October 7 initiating peer. No Windows process, service, session,
provider, or policy changed. The approved identity-guarded STOP remains
unperformed because the unsigned helper is blocked by Enterprise Code
Integrity and no approved signed route is confirmed. See
[`ETW recovery checkpoint`](investigations/ETW-RECOVERY-2026-10-09.md).
Independent Luna review of the raw output and documentation found no blocker,
major, or minor issue.

P0 recovery verification (read-only, 2026-10-09 12:09 UTC): local Linux
execution environment restarted, while the Windows host still reports its
October 1 boot. A fresh Windows query reports WPR not recording, Intel
PresentMonSharedService PID 4772, HWiNFO64 PID 40944, RadeonSoftware PID
14272, and 13 sshd processes (including the two-process SSH chain created for
that query); no wpr.exe, xperf.exe, trace_gate.exe, or PresentMon-x64.exe
process was found in that point-in-time query. The Intel PresentMon service
remains running. Existing Codex/SSH sessions were preserved. A saved full
xperf inventory diff compared 42 unchanged logger
names/IDs and unchanged selected static fields between 11:51 and 12:06. DWM,
RSX, and HWiNFO64 each enable DXGI at level 0xff and accumulated large
session-wide losses; `discord_game_perf` enables DXGI at level 0x4 in an
IndependentSession and has zero losses. Steam and Compat-Inventory counters
each rose by 76. This is current correlation only, not event-level or
October 7 causal attribution. The approved one-logger STOP remains unissued
because the unsigned guard is blocked by Enterprise Code Integrity and no
approved signing route is confirmed. All 159 entries in 35 available recovery
manifests verify. No Windows process, service, session, provider, or policy
changed. See [`ETW recovery checkpoint`](investigations/ETW-RECOVERY-2026-10-09.md).

P0 resume continuation (read-only, 2026-10-09 12:00 UTC): after another
`git fetch origin`, `master` and `origin/master` match at `73f91e9`; the tracked
tree is clean and all prior untracked recovery evidence was preserved. A new
Windows snapshot wrapper completed successfully after a first output-decoding
failure was retained separately as inconclusive. The wrapper reports WPR
not recording, Windows still booted since October 1, PresentMonSharedService
PID 4772 running, AMD PresentMon PID 21524, and 13 sshd processes. DWM, RSX,
HWiNFO64, and PMService loggers remain listed. Across the wrapper's
approximately 561-second observation window, their session-wide Events Lost
counters rose by 6,862,000 / 6,859,297 / 6,451,603 / 0, respectively. Exact
xperf counter-read instants were not recorded, and buffer-loss counters stayed
at zero. These current aggregate counters still do not identify an
event/provider or the October 7 initiating peer. All 145 entries in 33
available recovery manifests verify. No Windows process, ETW session, service,
provider, or policy changed. The approved single-logger STOP remains
incomplete because the unsigned guard is blocked by Enterprise Code Integrity
and an approved signing path is unconfirmed.
See [`ETW recovery checkpoint`](investigations/ETW-RECOVERY-2026-10-09.md).

P0 resume reconciliation (read-only, 2026-10-09 11:51 UTC): the local Linux
environment booted at 2026-10-09 18:14:53 JST; the Windows host still reports
its October 1 boot. After fetching `origin`, `master` and `origin/master` both
remain at `7bb494da5c9a2a0fb4f487831ca4d636d1151685`. No tracked changes were
pending; earlier recovery snapshots and this checkpoint's uniquely named
evidence remain untracked. The 31 available recovery manifests cover 136 file
entries, all of which verify. Seven older intermediate attempt directories
have no directory manifest; their attempt notes identify partial/failed
queries, and the two successful legacy query files have their own checksums.
No local WPR, xperf, PresentMon CLI, `trace_gate`, or ETL analysis process was
running; existing Codex and Blender MCP SSH connections were left untouched.

A read-only Windows snapshot at 11:51:05 UTC reports WPR not recording and
Windows `LastBootUpTime` on October 1. Intel `PresentMonSharedService` PID
4772, AMD Radeon Software's `PresentMon-x64.exe` PID 21524, HWiNFO64 PID
40944, and the existing SSH processes were present; none was changed. The
selected logger inventory still lists the DWM-named logger, RSXTraceSession,
HWiNFO64, and PMService. Between the 11:34:54.997–11:34:56.843 baseline
query window and 11:51:25 UTC (about 988–990 seconds), their session-wide
`Events Lost` counters changed by
DWM +12,391,364, RSX +12,386,576, HWiNFO64 +11,649,097, and PMService +0.
Buffer-loss counters remained zero; the sample does not associate loss with
a provider or event and adds no attribution for October 7. One initial logger
extraction returned no selected blocks and is inconclusive; its reason is not
established. The corrected full xperf query and output are saved separately. No
Windows process, ETW session, provider, service, or policy was changed. The
exact October 7 peer remains unresolved, and the approved one-logger STOP has
not occurred because the unsigned identity guard is blocked by Enterprise
Code Integrity.

P0 continuation (read-only Windows runtime/vendor inventory at 2026-10-09
11:34–11:37 UTC): WPR is not recording. The current Windows snapshot shows
`PresentMonService.exe` at the Intel `PresentMonSharedService` installation,
PID 4772, still running; its process creation time is 2026-10-01 12:00:26Z,
before the October 7 failure. The preserved October 7 14:30 PDH sample records
one realtime consumer for `PMService`, about 15 minutes after the target
capture. This establishes Intel PresentMon as historically present, not as the
source of the lost DXGI events; the target Event 19 extraction contains loss
notices for DWM, RSX, and Standard, not PMService. `PresentMon-x64.exe` PID
21524 is an AMD-signed image under AMD CNext, parent `RadeonSoftware.exe`,
created on October 9 at 11:08:36Z, after the incident. It is not a PerfLens
process and was left running. The same snapshot lists DWM, RSX, HWiNFO64, and
PMService loggers; their cumulative event-loss counters remain session-wide
and do not attribute the October 7 failure. In that 11:34–11:37 UTC snapshot,
13 Windows `sshd.exe` instances sum to 220.09 MiB working set and 36.68 MiB
private bytes; this point-in-time inventory does not reconstruct the earlier
21 GiB report or its measurement basis. The failed first process-detail
attempt is retained as inconclusive: PowerShell raised
`CommandNotFoundException` for inline `if` expressions while constructing
target/parent owner records, so those values were not captured. The separately
named corrected retry has valid hashes. No process, ETW session, service,
provider, or policy changed.

P0 continuation (read-only evidence recovery at 2026-10-09 11:25 UTC / 20:25
JST): Reconciled the recovered workspace and fetched `origin`; tracked files
are clean and `master` equals `origin/master` at `689974b`. The existing
recovery directories remain local and untracked. All 106 file entries covered
by their saved recovery hash manifests match. No WPR, PresentMon CLI,
`trace_gate`, or ETL-analysis process is running locally; existing Codex and
Blender MCP SSH processes were left untouched. A read-only Windows `Get-Item`
query confirms that the October 7 observer, Standard, and Independent ETLs
still exist with byte sizes matching the attribution report and October 7
modification times matching the earlier saved Windows inventory. Their
contents were not read or hashed; this restores availability of the source
evidence but adds no peer-attribution signal. The
initial shell-form query returned no output and is retained as inconclusive;
the separately named encoded-command retry returned the usable metadata. No
Windows process, ETW session, service, provider, or policy was changed. The
independent artifact-gap audit found no additional evidence identifying a
unique peer. The active Goal remains unresolved; the already approved single
DWM logger STOP remains unperformed because Code Integrity rejected the
unsigned guard and no approved signed helper has been confirmed in this
environment.

P0 continuation (ETW controller API safety review at 2026-10-09 11:17 UTC /
20:17 JST): Read the Microsoft `QueryAllTracesW`, `WNODE_HEADER`, and
`ControlTraceW` documentation and the staged `trace_gate.cpp`. The API can
enumerate a queryable logger's current `HistoricalContext` and target a
handle-addressed query/STOP with that ID. Independent Luna review confirmed
that this does not make GUID/configuration comparison and STOP atomic, does not
document protection from ID reuse after logger recreation, and does not define
nonzero ID plus name as a conjunctive check. This is an API capability, not a
race-free substitute; the existing guard already stops by the pinned handle.
No Windows/API execution, code, policy, process, or ETW session changed. Exact
peer attribution still needs the approved Enterprise-signed guard execution;
the approved single-logger STOP remains unperformed. `master` and
`origin/master` were both `6ee7b15` before this documentation update. See the
[`counterfactual API review`](investigations/etw-attribution-20261007/counterfactual/EXECUTION-BLOCK-20261008.md).

Recovery checkpoint (2026-10-09 09:59 UTC / 18:59 JST): The local Linux
execution environment booted at 09:14:53 UTC. A direct read-only WMI query at
09:59 UTC confirmed the Windows host's `LastBootUpTime` is
2026-10-01T12:00:18.335Z (Windows 11 build 26200); the forced restart was local,
not on the Windows host. Recovery found `master` and `origin/master` both at
`a59fad73c271dca9219b0a4502f793a774deb01a`; tracked files were clean. No WPR,
PresentMon, or ETW session was started or changed. Current read-only
snapshot: WPR is not recording; DWM-named consumer count 0 / Events Lost
1,091,503,032; HWiNFO64 consumer count 1 / Events Lost 151,290,117; PMService
consumer count 1 / Events Lost 0. Over 620.691 seconds DWM and HWiNFO aggregate
loss rose by 211,768 and 211,696 respectively. Both currently enable the same
DXGI keyword/level; this is a correlation, not provider/event attribution. The
currently observed HWiNFO64 process (PID 40944, Session 3) has a saved
timezone-unspecified `CreationDate` of October 9 09:26:10, after the October 7
capture; an earlier HWiNFO instance could have existed, so historical presence
remains unknown.
The bounded Event ID 4688 query at 09:53 UTC returned `query_error` rather than
an empty HWiNFO-filtered result. `auditpol` reported Process Creation as
`No Auditing` at 09:54 UTC; this current setting does not prove the October 7
setting or HWiNFO's historical presence.
P0 stays in progress; the specific peer remains unresolved. Detailed evidence
and hashes: [`ETW recovery checkpoint`](investigations/ETW-RECOVERY-2026-10-09.md).

P0 continuation (sequence analysis at 2026-10-09 10:19 UTC / 19:19 JST;
runtime snapshot at 10:25 UTC / 19:25 JST): Hash-verified saved
observer, independent, and standard CSVs plus the exact DXGI probe source now
show all three sessions used `ClientContext=2` / ETL `ClockType=0x2` (System
Time, not QPC). A one-to-one nearest-time join pairs every target PID 42724
event 42/43 with one Event19 each for DWM, RSX, and Standard; recorded
timestamps order DWM→RSX→Standard for all 257 events per ID. The known
same-status nonconsumer control also records its failing sink before healthy
Standard in 141/141 pairs. A raw-CSV schema review found Event 19 omits the
generic `Type` field and shifts PID/TID left: the first derived summary
mislabeled TID 2300 as PID. Re-parsing shows each Event 19 payload matches the
target event ID and producer PID/TID 42724/2300; every target event has a
unique match in DWM, RSX, and Standard, with no timestamp ties. The recorded
order remains DWM→RSX→Standard. All three sessions report loss, Event 19 has
no unique source Activity ID, and Microsoft cautions about System-Time
ordering at high event rates. DWM remains the earliest-notice lead, not a
proven unique cause. A fresh Windows snapshot at 10:25 UTC found WPR inactive,
DWM/HWiNFO/PMService loggers present, and RSX absent; their current buffers
were all free despite large cumulative loss counters. No ETL replay, session
start/stop/change, or process mutation occurred; `xperf -loggers` was used
only to query current logger state. Its saved context uses an encoded-command
placeholder, so the invocation is not independently auditable from that file.
Raw evidence and the corrected/provider-checked parsers are retained locally;
product code and tests are unchanged.

Read-only Windows provider metadata lookup at 10:40 UTC identifies Event 19
as Kernel-EventTracing ETW_TASK_LOST_EVENT (task 7). The returned metadata
has no localized message/template to attribute the failing stage. The observed
0xC0000017 is STATUS_NO_MEMORY (virtual-memory/page-file quota failure for an
operation), but does not prove global physical-memory exhaustion or name
the responsible logger. This narrows the recorded failure class, not its
cause; P0 remains unresolved.
No synchronized host available-memory, commit, or page-file sample for the
October 7 capture is present in the reviewed artifacts; the later recovery
counter samples report ETW counters only.

Resume check (2026-10-09 10:47 UTC / 19:47 JST): local `master` and
`origin/master` are both at `4eef794`; five tracked investigation documents
and local-only raw evidence remain pending. The Goal is still active. No
WPR/PresentMon CLI/trace_gate or P0 analysis process is running locally, and
all observed codex-resume and Blender MCP processes were left untouched. A
new read-only Windows snapshot found WPR not recording; PresentMonSharedService
PID 4772 and HWiNFO64 PID 40944 are present; DWM, HWiNFO64, and PMService
loggers remain, while RSXTraceSession is absent. DWM and HWiNFO session-wide
Events Lost counters rose by 386,134 and 386,116 respectively since the
10:25 snapshot (about 19m39s); PMService remains at 0. A 10:47 one-sample
PDH query reports realtime consumers DWM=0, HWiNFO=1, PMService=1; between the
10:44 and 10:47 snapshots DWM/HWiNFO Events Lost rose by 57,409/57,406 and
PMService stayed at 0. Buffers were all free and buffer-loss counters were
zero at 10:44. This shared session-wide growth does not attribute loss to a
provider or identify a unique logger. The same point-in-time process query
found 15 Windows `sshd.exe` processes, each with at most 11.8 MiB Working Set
and 3.0 MiB Private Bytes; a 21 GB process was not present at that snapshot.
The reported ~2 TiB VirtualSize is virtual address space, not RAM usage.

The bounded Resource-Exhaustion log query over October 7 14:00–15:00 UTC
returned zero matching events, but its result labels the Japanese no-match
exception as `query_error` because the saved script matches only English
exception text. The no-match text is in the result/decoded stdout; stderr has
only PowerShell progress messages. The raw result is preserved; the accurate
conclusion is no matching records in the queried logs, not that the query
failed. This still does not rule out unlogged memory pressure or provide
synchronized memory counters. See [`ETW recovery checkpoint`](investigations/ETW-RECOVERY-2026-10-09.md)
for hashes and the remaining limitations.

P0 continuation (2026-10-09 10:52 UTC / 19:52 JST): A read-only check of
Microsoft's ETW logging-mode specification confirms the failure mechanism
reproduced by the saved controls: without `EVENT_TRACE_INDEPENDENT_SESSION_MODE`,
one enabled session's failed provider write can suppress that event in other
non-independent sessions; an unconsumed real-time logger can eventually fail
when its buffers fill. In the saved 256-event no-consumer control, 141 of the
256 writes failed. The failing session and healthy Standard each recorded 141
losses, while Independent retained all 256. After disabling the failing
session's provider, the next 16 events reached both healthy sessions. Together
with the flag-only PresentMon A/B, this identifies ETW cross-session
EventWrite failure propagation before
PresentMon's callback as the root mechanism for the reproduced empty CSV. It
does not identify the initiating peer in the October 7 host capture: DWM,
RSX, and Standard all logged the same lost events, and their recorded order
uses System Time. Session-wide loss counters can include propagated failures.
The exact-peer experiment remains blocked before STOP because Enterprise Code
Integrity rejects the unsigned guard helper; no name-only stop or policy
bypass was attempted, and no existing session was changed. Independent Luna
review found no unsupported causal claim. P0 remains in progress pending an
approved Enterprise-signed helper or another separately reviewed, authorized
identity-safe peer attribution method. Details and source hashes are in
[`ETW attribution investigation`](investigations/ETW-ATTRIBUTION-2026-10-07.md).

P0 continuation (offline saved-control ordering check at 2026-10-09 11:10 UTC /
20:10 JST): Verified the extracted Event 19 CSV and context checksums, then
parsed the 282 existing rows without replaying ETL. Small precedes
HealthyStandard in all 141 adjacent System-Time pairs (no ties; differences
44–1,195 nominal 100-ns ticks, median 74). The saved source also starts Small
first, so this ordering is confounded with session start order and does not
independently support peer attribution. A hash-verified derived report remains
in the local recovery evidence directory; raw evidence is not committed. The
post-resume 11:03 UTC Windows snapshot again found WPR inactive, the DWM-named,
HWiNFO, and PMService loggers, and no RSXTraceSession; DWM/HWiNFO cumulative
session-wide losses were 1,095,498,995 / 154,766,408, with PMService at 0.
Buffers were free and buffer-loss counters zero, which does not identify the
source of historical or current event-loss accounting. No ETW/DWM/RSX/vendor
session or process was changed. P0 remains unresolved. See
[`ETW recovery checkpoint`](investigations/ETW-RECOVERY-2026-10-09.md).
Independent Luna review reproduced the counts and ordering and caught one
residual “ordering calibration” phrase; it was corrected to state that the
sequence is confounded by start order. No blocker or major finding remains.

Latest checkpoint (2026-10-09): Implemented the approved Issue #12 Phase B
data-quality validator from clean `master` at `033b1d6`; no existing P0 or ETW
session was changed. It binds condition C to the exact Run Manifest,
PresentMon status/CSV, WPR quality record, ETL Artifact and SHA-256, checked-in
profile hash, WPR lifecycle/start confirmation, measured zero event/buffer
loss, and a WPR window covering the PDH sample window. It cross-checks PDH QPC
samples against elapsed/counter timing, uses only measured QPC-to-UTC anchors,
and crops frame rows only after hash and time-window verification. A unique
`capture_id` is generated for every sampler invocation, including OFF;
duplicate Run/capture IDs are rejected, and old schema-v2 records without
capture IDs remain readable but partial. The verified CSV byte snapshot is
shared between QPC scanning and frame analysis; skipped rows block frame
comparisons. Repeated WPR instance, ETL Artifact ID, or ETL hash across C runs
invalidates every duplicate. Independent review found and reproduced bypasses
for relabelled OFF samples, interrupted captures, partial frame rows, CSV
replacement after hashing, and reused WPR evidence; regression tests now cover
each. A fresh independent review found no remaining blocker, major, or minor
finding. Follow-up hardening makes negative loss counters invalid and rejects
WPR start/stop errors found only in Run diagnostics when they conflict with
the WPR quality Artifact.

Linux gates after the final code changes: root suite 600 passed / 2 skipped;
ETL/CLI suite 34 passed; combined suite 634 passed / 2 skipped. Windows package
consistency, `compileall`, `git diff --check`, and current Windows-host
PowerShell parser validation passed. Exact process CPU for short-lived
`wpr.exe` start/stop and TraceProcessing remains unavailable; no system-wide
difference is substituted. No game, PresentMon, WPR, or ETW session was
started. Issue #12 remains open and Phase B remains gated on the active P0,
concrete game parameters, and separate explicit approval. ETL hash limits are
per Run rather than cumulative, so offline disk I/O grows with the submitted
WPR run set; the default is 1 GiB per run, capped at 16 GiB per run.

Latest checkpoint (2026-10-09 00:55 UTC / 09:55 JST): Continued the approved
Issue #12 Phase A preparation from clean `master` at `47ad6e4`; the active P0
ETW peer-attribution work was left untouched. The run card now has a balanced
three-block OFF → PresentMon-only → PresentMon+WPR order (each condition in
each position), with 60-second windows and a 30–45-minute practical estimate.
It explicitly gates Phase B on resolving P0 and supplying the game/scene/API/
anti-cheat details. No game, WPR capture, or live ETW session was started or
queried.

Independent review found an ambiguous early-stop procedure and telemetry
delta comparison that did not require each metric's source column to match.
The run card now excludes every interrupted run's sampler JSON/frame CSV and
marks its block incomplete; it requires actual event-loss baselines rather
than assuming zero. The aggregator records p99.9 using the product percentile
method, adds CPU/GPU Busy and GPU Wait summaries, and emits each paired
telemetry delta only when that metric's source column and unit match. All
frame-pair deltas remain descriptive with time-window alignment explicitly
unverified. WPR-controller and TraceProcessing process CPU remain unmeasured;
the plan labels the result system-wide until exact process accounting is
available. Circular ETL coverage remains unknown unless independently proven.

Final Linux quality gates: root suite 546 passed / 2 skipped; ETL/CLI suite 34
passed; default combined suite 580 passed / 2 skipped. Windows package
consistency, compileall, and `git diff --check` pass. The independent reviewer
confirmed the follow-up findings resolved, with no remaining preparation
blocker or major. One minor operational limit remains: the aggregator does not
validate saved WPR status/profile identity itself, so the run card requires a
human metadata check before a C run is counted. Phase B remains unrun and
requires a later explicit approval after the stated prerequisites.

Latest checkpoint (2026-10-08 22:27 UTC / October 9 07:27 JST): At intake,
the worktree was clean and local `master` matched fetched `origin/master` at
`cbb34bb`. Approved Issues #12, #16, and #17 remain open. The current P0 ETW
peer-attribution investigation was not interrupted. The additional independent
review on #17 comment `6070115691` reproduced against the mixed valid/invalid
DPC fixture: the shared analyzer returned A/high, F/low, and G/high; product
gates withheld A/F but exposed the copied analyzer confidence as though it
described the final classification, and retained G/high with incomplete DPC
input.

The DTO now preserves `confidence` as the shared analyzer's value and adds
`product_confidence` for the final product classification. Withheld/unknown
product results use unknown product confidence; fully supported results retain
the analyzer value; a partially withheld mixed result or observed G with an
incomplete DPC stream caps high product confidence at medium. The GUI names
both values separately. Product Artifact schema/producer v3 invalidates v2
results for reanalysis while retaining old artifacts in history; v3 reuse
requires the complete quality-row set and rejects G if DPC quality is missing
or empty. The old positional DTO constructor remains valid.

Final Linux gates pass: root suite 543 passed / 2 skipped, ETL/CLI suite 34
passed, and default combined suite 577 passed / 2 skipped (579 collected).
Windows package consistency, `compileall`, and `git diff --check` pass. CLI
five-output golden hashes and Raw fixture hashes remain unchanged. Independent
Luna review found no blocker, major, or minor issue. The changes were committed
and normally pushed to `origin/master` as
`d761f0f68110df9fcb0c4a286de0c1a315c06d35`. Results are recorded in [Issue
#17](https://github.com/Parumezatizu/PerfLens/issues/17#issuecomment-6070329937)
and cross-referenced on [Issue
#16](https://github.com/Parumezatizu/PerfLens/issues/16#issuecomment-6070332656).
No real-game/WPR test, ETW/session, DWM/RSX/vendor, service, or security-policy
change was performed; the active P0 remains untouched. Issues #16 and #17
remain open.

Latest checkpoint (2026-10-08 15:33 UTC / October 9 00:33 JST): Started from
clean `master` at `f402cfe`, fetched `origin`, and reviewed `AGENTS.md`, the
design/quality/state/backlog documents, and the current comments on approved
Issues #12, #16, and #17. The active P0 ETW peer-attribution investigation was
left unchanged. The independent review comment on #17 reproduced both
requested findings: a semantically invalid DPC fragment left DPC input marked
complete, and default pytest discovery omitted `tools/wpr_etl/tests/`.

The DPC fix carries the rejected-fragment count out of timeline construction
and marks `dpc_isr.jsonl.gz` incomplete only after legacy classification, so
the standalone CLI categories and five output files stay byte-identical. A
mixed valid/invalid fixture now proves structured incomplete quality, unchanged
Raw hashes and CLI golden hashes, product A/F withheld as
`negative_evidence_incomplete`, and a G candidate backed by a surviving valid
DPC observation retained with `input_quality_incomplete`. Product derived
artifacts advanced to schema/producer v2 so pre-fix v1 results cannot be
reused; a valid v1 payload remains in the manifest while history analysis
recomputes and appends a v2 result. The shared `AnalysisResult` schema/version
and the CLI contract remain unchanged.

Pytest `testpaths` now includes both `tests/` and `tools/wpr_etl/tests/`.
Collection reports 573 tests. Individual Linux runs pass: root suite 537
passed, 2 skipped; ETL suite 34 passed. The default combined run passes 571,
with 2 skipped. Windows package consistency, `compileall`, and
`git diff --check` also pass. Independent Luna review found no blocker or major
issue after cache invalidation; the active P0 remains the next priority. No
game/WPR capture or ETW/session, DWM/RSX, service, or security-policy change was
performed. Issue #17 remains open for its independent large-export and
resource-bound acceptance gates; #16 remains open for its remaining phase and
acceptance gates. The implementation and regression tests are committed as
`bb03837907a5f4e5e4a2192071f1feedacbd007f`; pytest discovery, gate guidance,
and result records are committed as `c1205a5`. Both commits were pushed
normally to `origin/master`. Detailed results are on [Issue #17](https://github.com/Parumezatizu/PerfLens/issues/17#issuecomment-6063389345),
with the integration cross-reference on [Issue #16](https://github.com/Parumezatizu/PerfLens/issues/16#issuecomment-6063391763).

Latest checkpoint (2026-10-08 14:22 UTC / October 8 23:22 JST): At intake,
`master` was at `e7770ac` with a clean worktree and matched `origin/master`.
All 16 open GitHub Issues were listed. #12, #16, and #17 are approved and
open. The existing P0 ETW peer-attribution task remains in progress and was not
interrupted. #16 Phases 0–2 remain complete; no Phase 3 scope was started.

For #12, Phase A's read-only WPR/ETW CPU audit, Microsoft-source review,
three-condition benchmark preparation, and Windows no-game/no-WPR sampler
smoke remain complete. No real-game+WPR test was run; game-time CPU,
per-logical-CPU saturation, frame-time regression, and capture loss remain
unmeasured and require the separate approval already specified by the Issue.
No existing ETW/DWM/RSX or vendor session was queried or changed in this cycle.

For #17, the compact CLI/product path now places ready, schedule, and DPC/ISR
observations in bounded private SQLite scratch and streams DPC hitch seeds
during clustering. The legacy detail-bearing `analyze()` route remains intact;
existing product row/byte limits and all output APIs remain unchanged. A dense
synthetic case with 30,000 DPC rows and 90 candidates reduced peak RSS by
49.87 MiB (42,049,536 vs 94,339,072 bytes), while all five output hashes
matched; compact analysis used about 0.136 seconds more CPU in that case.
The final reviewed code also completed a bounded replay of the 175 MiB Raw
export from the 10.97 GiB ETL: 431 candidates, 115.76 seconds wall,
115.68 seconds process CPU, and 419,532 KiB peak RSS, under a 1.5 GiB address
space cap, 480/520-second CPU limits, 720-second wall limit, and low
process/I/O priority. Four CSVs matched the old saved outputs. The old
`report.md` predates report fields already present in the analyzer at the
start of this change; all five files were generated, but byte-for-byte parity
against that older report is not claimed. The current report warns that one
invalid DPC fragment was ignored and that the trace lacks paired PresentMon
frame data. All Raw and pre-existing output hashes match their pre-run
manifest.

Independent review found a compact/legacy clustering difference for accepted
negative relative timestamps. The compact gap boundary now preserves the old
`-1` sentinel while candidate output bounds use actual seed intervals. A Raw
regression compares all five outputs byte-for-byte. The reviewer also found a
test whose DPC input order accidentally matched sort order; the test now puts
the longer DPC seed first and places an I/O seed between effective stops. A
second read-only review confirmed both fixes, exercised the five-output order
comparison, and found no blocker, major, or minor issue. The full Linux suite
passes 536 tests with 2 skipped; Windows package consistency, `compileall`,
and `git diff --check` pass. These are offline analysis results and do not
measure game-time WPR/ETW collection overhead. Full evidence is in
[`ETL analysis scaling`](../docs/ETL_ANALYSIS_SCALING.md).
The reviewed code/spec/test change was committed and pushed as
`918c46587b80683fc0887994a0e48341ef4e4ac6`; local `master` and
`origin/master` match. Results and remaining limits are recorded in
[Issue #17](https://github.com/Parumezatizu/PerfLens/issues/17#issuecomment-6061962635).
Issue #17 remains open because arbitrary-input memory bounds and full historical
report parity are not established. No game+WPR measurement was run and no
existing ETW session was queried or changed.

Latest checkpoint (2026-10-08 13:10 UTC / October 8 22:10 JST): Changes are
committed and pushed as `7b19051708aa19d3d603950d9746bbdc7ac62499`; result
comments were posted to [Issue #12](https://github.com/Parumezatizu/PerfLens/issues/12#issuecomment-6060596662)
and [Issue #17](https://github.com/Parumezatizu/PerfLens/issues/17#issuecomment-6060597022).
Both Issues remain approved and open. #16 remains open but currently has no `approved`
label; its already-authorized Phases 0–2 work is retained, with no new #16 scope
started in this checkpoint. #12 Phase A is prepared and validated
as an observer only: its read-only PDH sampler and offline aggregator support
OFF / PresentMon-only / PresentMon+WPR comparisons, and the Windows no-game,
no-WPR 30-second smoke produced 30 samples at 0.981313–1.014328-second
intervals with 30.011481 seconds of coverage. The sampler itself used 0.3125
CPU seconds (about 0.0104 logical-CPU equivalents) over the window. This is
not a gameplay or capture-overhead result. The tool separates `wpr.exe` CPU
from provider/kernel/System/DPC/ISR work, and capture from stop/flush and
TraceProcessing. No live ETW session was queried or changed; real-game+WPR
Phase B still requires separate explicit approval.

For #17, the compact CLI path now avoids retaining per-ready-event detail
mappings while preserving the legacy `Candidate.correlated_ready` API through
the compatibility route. A reproducible 30,000-ready-row synthetic profile
completed under a 1 GiB address-space cap and 20-second CPU soft limit. Compact
peak RSS was 38,588,416 bytes versus 59,691,008 bytes through the compatibility
API; all five output hashes matched. The product wrapper's 25,000-row and
64-MiB expanded-data limits remain unchanged; new tests confirm explicit
`resource_rejected` outcomes above those limits. The 175-MiB saved Raw export
still does not complete: the capped run ended on its 55-second CPU soft limit
at 56.329 seconds with peak RSS 853,056 KiB and no complete output set. This
does not establish large-export success, bounded memory, or large-export
equivalence. The remaining architecture and evidence are recorded in
[`ETL analysis scaling`](../docs/ETL_ANALYSIS_SCALING.md). The active P0 ETW
investigation was not interrupted. Validation passed: 536 tests passed, 2
skipped; Windows package consistency, `compileall`, and `git diff --check`
passed. Independent review identified and the benchmark now rejects a temporary
directory root inside a read-only Raw export; candidate counting is timed
identically in both benchmark modes. Independent review found no remaining
blocker, major, or minor findings. No real-game+WPR run or existing ETW session
intervention was performed.

Latest checkpoint (2026-10-08 10:26 UTC / October 8 19:26 JST): GitHub Issue
#16 (`ETL-ANALYSIS-INTEGRATION-001`) is OPEN with `approved` and `P1` labels.
It authorizes Phases 0–2 and explicitly excludes Deep collection,
redistribution/release, and existing ETW session intervention. The active P0
peer-attribution investigation remains the priority and is unchanged; its
approved one-session experiment is still blocked before STOP by Enterprise
Code Integrity. Issue #16 Phase 0–2 implementation and Windows offline
integration are complete and independently reviewed. Phase 0
maps the standalone analyzer's A–G inputs and CLI outputs to TraceProcessing,
ETW, Run, history, and GUI boundaries. Phase 1 provides a packaged shared core,
immutable product DTOs, quality gates, and CLI compatibility goldens; all five
outputs on a real Light export match the pre-refactor CLI. Phase 2 adds bounded
Raw-export snapshot analysis, a post-stop separate derived Artifact, history
reuse or hash-verified private-scratch re-extraction, and worker-backed GUI
summaries for current and historical Runs. The GUI shows candidate evidence,
withheld rules, coverage/loss quality, limitations, and the source ETL Artifact
reference. Optional ETL failures now produce fixed outcomes without suppressing
the existing frame-time result. History uses WPR loss data only when the quality
record's ETL SHA-256 matches the selected ETL; malformed counter types remain
unknown. Independent review found no blocker or major issue after this fix.
The full Linux suite passes 515 tests with 2 skipped; package consistency
validation, `compileall`, and `git diff --check` pass. Windows
validation used a saved 16 MiB ETL and the existing local extractor: extraction
completed, the product history service persisted a result, then reused that
result without invoking the extractor. The fixture was a Python process, so it
produced no game-cause candidate and is not real-game acceptance. The old
175 MiB export from a 10.97 GB ETL still failed under 6 GiB and 8 GiB
address-space caps while loading `ready_threads`; large-export equivalence
remains unverified and no uncapped replay was made. The active P0 remains
unchanged; no ETW session, provider, service, or system policy was touched.
Phase 3 Deep collection, redistribution/release, and existing ETW session
intervention remain outside authorization. Design and evidence are recorded in
[`ETL_ANALYSIS_INTEGRATION.md`](../docs/ETL_ANALYSIS_INTEGRATION.md).

人向けの日本語による現状説明は[プロジェクトの現状と仕様](../docs/PROJECT_STATUS_JA.md)を参照してください。優先順位と作業状態の正本は引き続きこのファイルです。

Latest checkpoint (2026-10-08 06:28 UTC / October 8 15:28 JST): the user
approved one stop of the exact legacy logger
`20261005T150227Z_dwm.exe_b41992e7`. Windows MSVC builds for the gate and
event19 observer and both PowerShell script parses pass. A scheduled task
first exited before the Python runner because the original integrity-SID
extraction returned empty; its status is preserved, the task is unregistered,
and no experiment results directory was created. The SID extraction was
corrected to use `whoami /groups` and the scripts rebuilt, but Code Integrity
events 3033/3077 then confirmed that unsigned `trace_gate.exe` is blocked by
Enterprise signing policy `{0283ac0f-fff1-49ae-ada1-8a933130cad6}`. No persistent
policy, signing configuration, ETW session, service, or process was changed. No
observer or PresentMon cohort ran and no target STOP was issued. The latest
read-only `xperf -loggers` listing still shows target Logger Id `0x29`,
EventsLost 820,041,183, 256/256 buffers free, and buffer loss 0; the earlier
successful direct query reported the approved GUID/handle/mode and zero
consumers. Continuous session lifetime is not established. Focused safety
tests passed 25/25; full suite 454 passed/2 skipped; package validation,
compileall, and diff check passed. Independent review found that the
counterfactual runner only checked provider names and before/stop snapshot
stability, so its gate now pins the complete stable configuration and provider
masks to `baseline-peers.json`, and pins both helper executable SHA-256 values.
Correction: the Windows host's effective execution policy is `Restricted`,
with all scopes `Undefined`, so the task retains the process-scoped
`ExecutionPolicy Bypass` needed to start its local script. This does not change
persistent settings or bypass Code Integrity. Read-only checks found signed
Microsoft tools can inspect most session details,
but none exposes the session GUID while offering a GUID-bound stop; no usable
Enterprise Code Signing certificate or approved local signing path was found.
The exact-guard experiment remains blocked. Details and the decision needed to
resume are in
[`counterfactual execution blocker`](investigations/etw-attribution-20261007/counterfactual/EXECUTION-BLOCK-20261008.md).

Latest cycle checkpoint (2026-10-08 05:42 UTC / October 8 14:42 JST):
At task intake, fetched `origin`; local `master` matched `origin/master` at
`a5563d5`, and the worktree was clean. All 15 open GitHub Issues
were listed and viewed with comments. Only Issue #15 had the `approved` label;
it was the P1 Issue-workflow E2E task for that cycle; its review timestamp is
2026-10-08 05:35:23 UTC. The existing P0 ETW investigation
was not interrupted, and no other Issue was adopted as an implementation
instruction. Issue #15's result and commit `bb9dd08` were reported at
2026-10-08 05:41:09 UTC in
[`its result comment`](https://github.com/Parumezatizu/PerfLens/issues/15#issuecomment-6053185408),
and GitHub confirmed the Issue closed at 05:41:17 UTC. The documentation
commit was pushed normally. At the next-cycle check, GitHub auth remained active
and 14 Issues remained open; none had `approved`. The existing authorized P0
ETW investigation remains the active task.
The active-CLI-only boundary is explicit in `AGENTS.md`: it does not start a
stopped Codex process or monitor Issues continuously. The current authenticated
session and clean pre-work tree were verified; credentials were not invalidated
and an artificial Git conflict was not created. Unapproved and blocked Issues
were recorded but not adopted as implementation instructions.

A read-only Windows snapshot at about 05:32 UTC found the prior PerfLens
DWM-named logger `20261005T150227Z_dwm.exe_b41992e7` still enumerated as
LoggerId `0x29`, EventsLost 820,018,972, all 256 buffers free, 337 written, and
zero realtime consumers in three samples. Its loss count rose 221,958 from the
03:50 UTC snapshot. `PMService` (`0x1d`) had loss 0 and one consumer. RSX and
Discord loggers were absent from this one enumeration; AMD graphics services
were running, but no process named AMD PresentMon was in the filtered process
list. The Windows `PresentMonSharedService` process was about 14 MiB working
set. Filtered Event 19 lookup found no matching records in the prior 12 hours.
Current `sshd` workers were about 10–14 MiB each; that does not explain or
retrospectively characterize the earlier 21 GiB observation. These aggregate
snapshots do not uniquely attribute loss or exonerate vendor/provider traffic.
No ETW session or service was modified. Evidence and limits:
[`peer-snapshot-20261008.md`](investigations/etw-attribution-20261007/peer-snapshot-20261008.md).

The prepared single-session counterfactual against the legacy DWM-named logger
remains unrun. User approval is present, but Enterprise Code Integrity blocks
the unsigned helper needed to verify the approved GUID/handle before STOP. The
target's unflushed state would be discarded and cannot be restored; query-to-
stop races remain. No policy relaxation or signing exception will be attempted
within this investigation.

Latest governance sync (2026-10-08 05:20 UTC / October 8 14:20 JST):
Fetched `origin/master` and fast-forwarded local `master` from0d80fe1 to
175f33a. The remote commit changed only `AGENTS.md`; there were no preexisting
local changes to overwrite. GitHub CLI authentication is active as Parumezatizu,
and `gh issue list --state open --limit 100` returned zero issues. No approved
Issue task was available, so the ongoing P0 ETW peer attribution remains the
next task; the new Issue workflow is now followed at cycle boundaries.

Latest checkpoint (2026-10-08 04:16 UTC / October 8 13:16 JST): direct event19 and
isolated controls confirm DXGI42/43 failures and cross-session propagation
before PresentMon's callback. Supported PDH counters report zero current
realtime consumers in the DWM-named logger. Its exact name matches a saved
October 5 PerfLens trial manifest (empty CSV, state capturing). This identifies
prior PerfLens origin, not the historic exit or uninterrupted logger lifetime.
It is the strongest inspected failing-peer candidate; existing peers remain
untouched, so unique peer causation is not claimed.
A main-owned experiment confirmed that killing a new PresentMon child leaves
its unique ETW logger active with zero consumers; only that new probe logger
was stopped and its absence verified. Current forced-exit handling has no
PresentMon logger cleanup. A bounded PID-validated Windows message-window
stop adapter is implemented and passed main-agent Windows headless stop. Historical cleanup, fingerprint-based
logger stop and parent-crash recovery require separate ownership contracts.
Clean upstream Release isolation builds retain original provider filters and
restore CSV in both orders (509/506 rows versus standard zero). Reverse
queried loss is 0 versus standard 83,008. Main-agent cloned product-path E2E
passed all 11 checks: 206 live/Raw rows and one 267.4229 ms candidate.
WPR loss was zero; PresentMon loss was not reported in that product run.
Correlation stays partial; CPUStartQPC-to-detector span1,082.476ms includes
the267.4229ms frame. Older stage evidence places substantial delay before
callback, but the clean-run residual has not been uniquely attributed.
The bundled binary is unchanged. Offline replay produced identical269-row CSV; OS compatibility and package
signing/SBOM/redistribution gates remain before adoption. Evidence and Windows
paths: [attribution checkpoint](investigations/ETW-ATTRIBUTION-2026-10-07.md).
Independent 6.1-sol/medium reviewed the saved evidence and identified forced-
exit handling as major. The new adapter passed independent 6.1-sol/medium review and integrated
454 passed/2 skipped; package validation and compileall passed. Forced exit
and abrupt parent death remain uncovered; original bundled binary also passed headless normal stop and identical269-row
offline replay. The headless live E2E also passed all11 checks (208 rows, normal exit, logger
absent). Packaged Tk GUI/installer acceptance remains open.
A fingerprint/consumer-guarded counterfactual executor is staged at
`C:\PerfLens-E2E\investigation\orphan-counterfactual-20261008`.
New owned empty-session self-test passes mismatch refusal and exact-stop
absence; unrelated names, ProgID and handle overflow are rejected. The
existing DWM-named logger has only been queried. Its proposed one-session
stop requires user approval under the existing-peer restriction; parent-
crash recovery and arbitrary historical cleanup are still excluded.
Additional original-bundled baseline repeats zero CSV three times with
pre-stop loss23,829/24,100/23,966; independent control yields504 target rows
and pre-stop loss0. All four processes exit0 and their owned loggers disappear.
The existing DWM logger remains active with consumer0 in a post-run snapshot;
its intervention is still awaiting approval. Candidate dependency/license/SBOM
stage is reviewed and saved outside product files. Main Linux schema/self-test
and Windows deployed self-test pass6 negative cases; exact candidate SHA is
unchanged. Runtime redistribution/complete dependency/OS/product gates remain.
Persistent local stage: `artifacts/presentmon-package-stage-20261008/`; Windows:
`C:\PerfLens-E2E\investigation\presentmon-package-stage-20261008`.
Same-run phase instrumentation now passed main-owned11-check E2E with208
strict rows, zero ring/drop/PM loss and Raw byte identity. Main hitch total
1,809.272ms includes266.9872ms CPUStart→Present and1,510.9257ms
Present→callback; all-row processing/output tails remain. Independent
6.1-sol/medium reaggregation matches the full report and review has no
blocker/major/minor. Actual incremental-build provenance and unused future
rebuild helper are separated. This does not decompose older clean-run timing
or uniquely prove flush cause. Persistent evidence:
`artifacts/same-run-latency-20261008/`; Windows same-run-latency-20261008.
GitHub integration completed: https://github.com/Parumezatizu/PerfLens is Private,
account Parumezatizu, branch master, origin/master tracking. Normal Push at
19431c6 preserved all100 commits; local and remote SHA matched. Secrets/runtime
and large generated files are excluded; scan limits are documented in
`docs/GITHUB_WORKFLOW.md`. Subsequent reviewed checkpoints may be normally pushed.
Use Luna/max for routine investigation and implementation. New Sol agents use
medium or lower, with6.1-sol/medium retained for independent final evaluation.
Luna prepared a bounded own-session FLUSH diagnostic; main Windows comparison
passed in both orders,4 runs/210 strict rows each/zero loss and drops/normal
stop/logger absence. Callback medians OFF1,216.8/1,221.7ms vs ON152.3/150.9ms;
hitch total OFF1,738.7/1,745.4ms vs ON426.9/456.5ms. This strongly supports
ETW buffer delivery as a substantial contributor, not unique FlushTimer causation.
Periodic safety guards add workload; older processing/output tails are not explained.
22 diagnostic tests and native Windows ABI/QPC pass (one Windows compiler skip);
code review and final6.1-sol/medium evidence review have no blocker/major/minor.
Independent temporary-copy reaggregation matches all4 full phase reports;
all16 persisted checks, exact inputs and Raw hashes match. Compact report:
`investigations/etw-attribution-20261007/flush-delivery/`; persistent Raw/inputs:
`artifacts/flush-delivery-20261008/`; Windows successful base ends revision3.
Startup4201 and FLUSH234 diagnostic failures are preserved separately.
Product and existing peer sessions remain unchanged. A resume read-only snapshot
at03:50UTC reports old DWM name consumer0/loss819,797,014; RSX not enumerated.
The current xperf LoggerId `0x29` agrees with the 2026-10-07 14:58 and
2026-10-08 03:50 snapshots, while another older snapshot differed. Logger ID
reuse means these observations do not prove uninterrupted session lifetime;
always revalidate the exact session fingerprint before any proposed action.
The prior investigation history below remains chronological evidence, not
an assertion that provider/event loss is still wholly unidentified.

The source-neutral domain, immutable Raw storage, compatibility importer,
reanalysis, comparison, visualization, automation, and catalog slices remain
complete. `SRC-002` adds one-process PresentMon live candidate detection,
optional WPR Memory-mode Light capture, ETL Raw provenance, QPC/UTC validation,
and post-stop TraceProcessing normalization/correlation. WPR Light and clock
capture pass on the current Windows machine, and the B-004 recovery path passed
an abrupt-child-termination test. WIN-001 now has two distinct live failures
characterized. A short-run startup barrier can mark pending Presents with
PresentMon's internal lost reason 8; continuing after that barrier recovers
normal CSV output. Separately, matched same-source/build logger-mode A/B runs
in both orders show the same outcome: standard realtime accumulates lost
events and receives no target DXGI 42/43 callbacks, while
`EVENT_TRACE_INDEPENDENT_SESSION_MODE` receives the target sequence, reports
zero loss, and writes CSV. In the reverse-order run, the independent ETL held
267 target callbacks for each event ID and matched live/ETL source-timestamp
inter-event intervals within 0.5 microseconds; standard-mode ETL held 269 of each while PresentMon
received zero. This places the break before PresentMon's event callback and
strongly implicates cross-session ETW `EventWrite` interference, but does not
identify the peer session/provider or make the logger-wide `EventsLost`
counter provider-specific. An isolated `SessionOrchestrator` run using the
diagnostic IndependentSession build passed all E2E checks: 210 live/Raw rows,
one real hitch candidate matched to its CSV row, WPR ETL extraction, and a
candidate observation correlated with available CPU/disk ETW evidence. The
bundled PresentMon binary remains unchanged; read-only peer attribution and
package verification remain. The first-sync delay and one run's
roughly 901 ms source-to-observation QPC gap also remain unexplained. The
2026-10-07 read-only `EnumerateTraceGuidsEx` query found the DXGI provider
enabled in the Discord, DWM-named, and RSX sessions for 53 process registrations
plus one pre-enabled instance in each. This confirms broad shared enable
configuration, not event arrival, session ownership, or loss attribution; all
existing sessions and vendor processes remain untouched. Saved Windows build
scripts, records, and run reports now verify that the matched diagnostic A/B
had only one functional C++ difference: adding
`EVENT_TRACE_INDEPENDENT_SESSION_MODE`; both used the same source input and
Debug instrumentation, and the reports record the runtime logger mode. A
10:59:49 UTC read-only snapshot showed the Discord DXGI session in independent
mode with zero loss, while the DWM-named session and AMD-associated RSX session
had 722.4 million and 495.6 million logger-wide lost events respectively.
The AMD process explicitly names `RSXTraceSession`; the DWM session creator is
still unknown. Intel's service was running without a logger visibly owned by
Intel. A read-only resample through 11:16:49 UTC found the DWM and RSX
logger-wide loss counters rose by 349,779 and 349,737 respectively in 77
seconds, with similarly close increments in three consecutive intervals;
Discord remained at zero. This is a lead for shared high-rate event traffic,
not provider attribution or proof of cause. The three logger thread IDs map to
System PID 4, so this does not identify session creators. Existing sessions
and vendor processes remain untouched. An independent
`gpt-6.1-sol/medium` review found no blocker; its build-provenance question was
resolved from the saved scripts and reports. The
2026-10-06 UAC probe did not reproduce same-process Issue #441 recovery;
before/after were separate processes. Its independent PowerShell 5.1 JSON
aggregation bug is fixed and tested.

Reprocessing the saved independent ETL showed target DXGI events 42/43 are
`Level=0` (`LOG_ALWAYS`). The ETL-derived CSV renders `Keyword=0x2`, while raw
callback TSV records `0x8000000000000002`; the representation difference is
unexplained, and Discord's level 4 alone does not exclude these events. A
direct DXGI dual-sink pair with a corrected `xperf -loggers` parser repeated
the mode difference while the DWM-named and RSX peers were confirmed active:
standard mode had no target 42/43 in callback or ETL, 1,892 session-wide lost
events, and zero lost buffers; IndependentSession recorded 238 of each in both
streams with zero loss. DWM/RSX counters rose at similar rates in both runs,
which confirms peer overlap but not causation or provider-specific loss. The
first pair's `found=false` values came from a spacing-sensitive parser bug and
are not evidence of peer absence. At 12:04:35–12:04:51 UTC, another read-only
snapshot showed DWM/RSX loss rising by 64,332/64,318 while both buffer-loss
counters stayed zero; DWM showed all 256 buffers free and no change in buffers
written. Discord remained at zero loss. AMD PresentMon was in Session 3 and
Intel's service in Session 0, but the DWM logger creator is still unknown.
Pinned upstream v2.5.1 source uses a live real-time logger path and a separate
offline ETL path; it does not set the IndependentSession flag. See
`ops/investigations/WIN-001-2026-10-06.md`.

B-004's strict foreign-session guarantee remains limited by the local
ownership record trust boundary. The extractor is staged locally and opt-in
for packaging pending review of Microsoft's redistribution conditions.

## Architecture review (2026-10-07)

A read-only `gpt-6.1-sol/medium` review found no need for a full rewrite, but
reproduced five major cross-layer correctness gaps. The stop-path persistence
failure is fixed: PresentMon and WPR stop are now attempted even if writing
`state=stopping` fails, and the error is preserved after cleanup. Two focused
regression tests pass, and independent patch review found no blocker, major,
or minor issue; one non-blocking note is recorded in the review result. The
full suite passed (429 passed, 2 skipped), and package validation, compileall,
and `git diff --check` passed. ETW-COVERAGE-001 now prevents absence evidence
unless retained coverage is explicitly complete, both event and buffer loss
are verified zero, normalization is complete, and the full correlation window
fits inside capture bounds. The first independent review found a partial-
window boundary case; it was fixed and re-reviewed with no blocker, major, or
minor issues. The updated full suite passed (434 passed, 2 skipped), with
package validation, compileall, and diff check also passing. Stutter Light
remains retention-unknown because the circular ETL's exact retained time range
is not available; this is tracked separately as ETL-RETENTION-001. The safety
contract and tests are committed as `79c10c4`. The
remaining major items are: (3) Platform Raw normalization drops QPC frequency,
so a capture's timestamps differ between first analysis and history
reanalysis, while `Run.started_at` uses process creation time; (4) capture/ETW
quality is not preserved through history, comparison, and Raw-free exports;
and (5) concurrent writes to one Run can both succeed while the last manifest
replacement loses an Artifact reference.
The reviewer also noted that optional AI prompt failure currently marks an
otherwise saved capture failed, and that ETW target scoping could distinguish
target/system/other more explicitly. See `ops/BACKLOG.md`; priorities are
PresentMon session-mode validation, retained ETL extent, timestamp identity,
quality propagation, and Run-level writer exclusion.

## Baseline

- PresentMon/WPR integration commit: `780f53f`.
- WIN-001/B-004 follow-up commit: `9a51a2c`. Latest live-capture evidence is
  retained on Windows under
  `C:\PerfLens-E2E\results\20261006T033359Z_d028f39c`; abrupt-recovery evidence
  is under `C:\PerfLens-E2E\results\20261006T033409Z_wpr_recovery_df42562d`.
- Previous platform commit: `acef3e7`.
- Earlier platform commit: `0195673`.
- Existing v0.2 workflow: Windows process selection, bundled PresentMon,
  optional live stutter candidates/WPR Light, post-capture CSV and ETW
  normalization, deterministic analysis, session files, GUI/CLI, and manual AI.
- Existing runtime: Python 3.12+, standard-library production dependencies,
  pytest development dependency, Tkinter desktop UI.
- Existing raw source of truth: per-session `capture.csv` plus manifest/status.
- Prior verification baseline: `355 passed, 1 skipped`; see this task's final
  gate results and work log for current verification.
- Previous product-path verification: `427 passed, 2 skipped`; its
  `SessionOrchestrator` capture reported no PresentMon rows. The October 7
  isolated product-path repeat with the diagnostic IndependentSession build
  subsequently passed the live-row, candidate, WPR extraction, and correlation
  checks. The original bundled binary was preserved and not replaced.
- WIN-001 historical release-run baseline (2026-10-06): a 5-second graphics ETL (64 MiB circular file,
  SHA-256 `067789b37286b51ac9b110ba6431446456f239444ea3312078b756479f033679`)
  contained the workload's DXGI/DxgKrnl events, reported zero trace events
  lost, and replayed to 269 target rows in all three tested releases. A
  sequential live matrix with only one PerfLens probe logger at a time still
  produced zero stdout bytes/rows and 12,768–13,553 PresentMon-reported lost
  events per capture; those probe loggers reported zero lost buffers and were
  absent after normal exit. Pre-existing DWM and RSX graphics loggers also
  showed very large cumulative event-loss counters and were left untouched.
  This is evidence about the machine's ETW environment, not proof that those
  loggers caused PresentMon's failure. See the dated investigation log under
  `ops/investigations/WIN-001-2026-10-06.md` and `ops/BLOCKED.md` for remaining limits.
- WIN-001 manual UAC probe (2026-10-06): the normal-token parent ran at medium
  integrity in Session 3; `Start-Process -Verb RunAs` launched a high-integrity
  administrator child with the same user SID and Session 3. The visible D3D11
  workload produced 302 frames and a 266.9736 ms hitch after UAC. PresentMon
  wrote zero frame rows and reported 29,923 / 34,986 lost ETW events before and
  after. Its AFTER stdout was only a 2-byte UTF-16 BOM. The BEFORE process
  exited before UAC; AFTER used a newly started process. The Issue #441-style
  recovery behavior was not reproduced, while same-process recovery remains
  untested. The Security log's SSH `LogonType=3` records are not causal
  evidence. Windows PowerShell 5.1's default ANSI decoding caused the separate
  orchestration aggregation exception after the elevated child had completed
  with exit 0; a shared UTF-8 reader and regression test now cover the fix.
  See [the dated WIN-001 investigation](investigations/WIN-001-2026-10-06.md)
  and results at
  `C:\PerfLens-E2E\investigation\session-trigger-manual\results\20261006T124845Z_24f3e999`.
- WIN-001 live ETW diagnostic (2026-10-07): the instrumented PresentMon v2.5.1
  run with zero CSV rows tracked 314 target frames, then marked all 314 with
  its internal lost reason 8 when its first completion synchronization flushed pending queues.
  PM/graphics logger loss and the independent ETL loss were all zero. A run
  that continued after the same barrier tracked 479 frames, wrote 475 target
  rows, and retained a 267 ms hitch; the independent ETL had 617,290 events
  and zero loss. The live callback's triggering DxgKrnl event 273 matched the
  independent ETL within 0.6 microseconds after clock fitting. This explains
  the controlled short-run empty output, but not prior release runs' aggregate
  loss counters or the reason for the delayed first synchronization. The
  temporary diagnostic task and process are gone; pre-existing DWM/RSX,
  AMD PresentMon, and Intel service state was not changed. Results are under
  `C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\results\provider-filter-ab-20261007`.
- WIN-001 logger-mode A/B and isolated product E2E (2026-10-07): binaries
  built from the same instrumented source differed only in
  `EVENT_TRACE_REAL_TIME_MODE` versus that flag combined with
  `EVENT_TRACE_INDEPENDENT_SESSION_MODE`. The standard-mode run accumulated
  23,239 final EventsLost and received no target DXGI event 42/43 callbacks;
  the independent-mode run had zero loss and 270 CSV data rows. In a separate
  isolated PerfLens clone, the independent-mode diagnostic binary drove the
  real `SessionOrchestrator`: 210 live rows matched 210 Raw rows, one 268.4621
  ms candidate matched its CSV row, WPR saved a 15,990,784-byte ETL with zero
  lost events/buffers, and the candidate correlated with available CPU/disk
  evidence. Normalization/correlation quality remained partial because the
  profile did not supply every requested category, including memory. The
  packaged original binary (SHA-256
  `9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191`)
  remains unchanged. Evidence is under
  `C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\results\provider-filter-ab-20261007`
  and `...\results\pm-independent-product-20261007`.
- WIN-001 reverse-order logger-mode A/B (2026-10-07): IndependentSession ran
  first and standard realtime second, with matched instrumented builds and
  visible D3D11 workloads. Independent mode received and processed 267 target
  DXGI event 42 and 43 callbacks, wrote 265 CSV rows, and reported zero ETW
  loss; its independent ETL had 322,905 events and zero loss. The workload
  reported its injected hitch as 266.9277 ms, while the largest CSV FrameTime
  was 266.9095 ms. Source-timestamp inter-event intervals in the ETL and live
  callback sequence matched within 0.5 microseconds; this is not a comparison
  of callback arrival times. Standard mode's independent ETL
  had 269 of each target DXGI event and zero loss, while PresentMon received
  none, wrote no CSV, and its logger loss counter rose from 3,962 to 29,845 at
  end of capture (32,982 in the later diagnostic TSV). Existing DWM/RSX and
  AMD/Intel processes were left untouched. The result strengthens the
  cross-session-interference finding but does not identify the peer session
  or provider. The probe's `raw_csv` summary field checks an unused path
  because it used stdout output; actual rows were independently parsed from
  the recorded stdout. The temporary task/process are gone. Evidence is under
  `C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\results\reverse-order-ab-20261007`.
- Architecture review (2026-10-07) was read-only; it independently reproduced
  the five major issues listed above, including lost Run manifest references
  under two concurrent ArtifactStore writers. Existing targeted tests did not
  cover these failure cases. The stop cleanup fix is in progress; the other
  defects have not been changed.
- The canonical `docs/` and `ops/` structure, autonomous work order, and
  escalation rules are committed. Local CSV performance results remain
  engineering baselines, not release guarantees.

## Design decisions in force

- Pipeline: Collection → Raw Storage → Normalization → Analysis → Comparison
  → Visualization → Automation.
- Raw artifacts are retained and derived output is reproducible.
- Collector-specific schemas stop at normalization.
- Run/Environment/Machine/Sample/Event/Artifact/Derived Metric are the target
  vocabulary.
- Python and the current desktop workflow continue while ports are introduced.
- Filesystem raw artifacts come before SQLite catalog; remote HTTP comes later.
- Deterministic Analysis Engine precedes AI interpretation.
- `PLAT-001` keeps the new contracts additive; the existing collector, CSV,
  session, GUI, and CLI paths remain unchanged.
- `PLAT-002` keeps the existing v0 session directories untouched. The new
  ArtifactStore verifies stored raw bytes against manifest SHA-256 and size on
  open; missing/corrupt artifacts are errors, not silently accepted data.
- `PLAT-003` keeps SQLite as a disposable metadata/search read model. It stores
  no raw bytes, rejects incompatible schema versions, preserves artifact order,
  and rejects cross-Run artifact reuse or conflicting historical snapshots.
- `ANALYSIS-002` keeps `AnalysisPipeline` as a v0 compatibility facade while
  exposing a source-neutral `DeterministicAnalysisEngine`; unavailable
  normalized quality facts remain `None` rather than guessed values.
- `NORM-001` reuses `CsvReader` through an explicit binary stream boundary and
  retains parser quality as source-neutral data; the Raw Artifact is never
  rewritten.
- `REANALYZE-001` makes the storage boundary read-only for reanalysis and
  rejects Dataset/Report provenance outside the Run manifest.
- `IMPORT-001` reads legacy v0 files without modifying them, maps the capture
  to the stable `presentmon` source boundary, retains optional known files,
  and rejects partial existing-Run upgrades before any target write.
- `REPORT-001` stores normalized and deterministic analysis outputs as separate
  versioned JSON Derived Artifacts. IDs are Run-scoped and content-addressed;
  Raw artifacts are never eligible for rollback.
- `INTEGRATE-001` invokes the compatibility importer and Derived persistence
  only after v0 completion files are durable. GUI/CLI use a separate platform
  root; platform failure is a warning and never erases the v0 result.
- `COMPARE-001` compares Run/Environment/Machine snapshots and AnalysisReports
  without opening Raw Storage. Definition differences, missing metrics, and
  missing snapshots remain explicit warnings and result fields.
- `VIZ-001` keeps visualization as a validated read-model boundary. It uses
  immutable Run manifests, canonical Samples, and AnalysisReports; preserves
  quality/stutter provenance; and rejects invalid or ambiguous data rather
  than guessing. It performs deterministic endpoint-preserving decimation.
- `VIZ-002` keeps the capture page quiet. The stop worker creates the bounded
  frame-time view after optional platform reanalysis, and Tkinter draws it only
  on the post-capture result page. v0 statistics and AI output remain usable
  if platform persistence or view construction fails.
- `VIZ-003` starts history from validated Run manifests. The UI shows metadata
  only, does not parse CSV, and closes the history window before a new capture.
- `VIZ-004` reanalyzes a selected historical Run in a daemon worker and accepts
  the result only when its Run ID and request token still match the selection.
  Tk remains the only thread that updates the history Canvas.
- `VIZ-005` reanalyzes two selected Raw-backed Runs in one daemon worker,
  creates `ComparisonInput` only from returned manifests/reports, and renders a
  validated `ComparisonView`. The older Run is Baseline, the newer is Target;
  ordered pair and token checks discard stale results.
- `VIZ-006` filters only `SessionBrowserItem` projections by case-insensitive
  application, exact state, and inclusive timezone-aware start-date bounds.
  Filter changes clear selections and invalidate all historical worker results;
  malformed dates clear the visible list rather than showing stale rows.
- `AUTO-001` adds named CapturePresets, safe Raw-free JSON export, and pure
  threshold evaluation. The GUI offers built-in Presets; CLI export protects
  the Platform root and threshold rules have no executable action fields.
- `AUTO-002` retains the completed platform `ReanalysisResult` in the additive
  `SessionResult` contract and lets the result page save a Raw-free summary
  through the shared exporter. Platform, session, and current-session roots
  are protected; a v0-only result cannot open the save dialog.
- `AUTO-003` exports only the validated history `ComparisonView`; it retains
  metric definitions, deltas, evidence IDs, and warnings with bounded output,
  and discards stale, closed, or failed comparison results.
- `AUTO-004` carries the immutable historical `ReanalysisResult` through the
  existing worker queue and enables a Raw-free Run export only after the
  current selection succeeds. Legacy three-item events remain display-only.
- `AUTO-005` carries the same immutable historical `ReanalysisResult` into an
  offline AI handoff. The payload is bounded, JSON-strict, Raw/path-free, and
  sanitizes persisted strings before embedding them in the Markdown JSON block.
  The GUI copies it only for the current successful selection; it never reads
  Raw Storage from the copy action.
- `AUTO-006` adds a matching history AI prompt file export. It uses the same
  retained result, UTF-8 text writer, atomic replacement, and Platform/Session
  root protection; it is disabled whenever the selection has no current
  successful reanalysis.
- `AUTO-007` adds the matching prompt file export to the current completed
  result page. It reads only the already durable session prompt, protects the
  current session directory, and disables both result-page exports when a new
  capture starts or analysis fails.
- `CATALOG-001` makes SQLite a disposable history metadata cache. The first
  history load rebuilds from filesystem manifests; later loads reconstruct
  the same metadata projections, and initialization/query/schema failures
  fall back to the filesystem source of truth.
- `SRC-002` keeps one PresentMon producer for Raw stdout tee and the bounded
  25 ms/1.8× rolling-median detector; optional WPR Light owns a unique
  32 MiB circular buffer. Cause analysis stays post-stop and refuses
  cross-source joins without a validated QPC/UTC fit and WPR capture bounds.
  ETW empty categories are unavailable evidence, not proven zero activity.
  TraceProcessing packaging is self-contained but opt-in pending redistribution
  terms review; `StutterDeep` is not implemented.
- UI decoration is optional and non-character; the generated candidate is not
  loaded during capture and is not release-ready until compressed and rights-
  checked.
- `PERF-001` records CSV-path timings separately from synthetic generation and
  labels the combined `tracemalloc` peak as Python allocations, not RSS or
  native memory. Its Linux reference numbers are engineering baselines, not
  release guarantees.
- `PERF-002` measured the same 100k case without tracing at about 0.997 s for
  CSV read and 0.202 s for analysis. It limits the next optimization to
  internal row-processing mechanics and preserves public reader, quality,
  identity, unit, and model-validation behavior.

## Open evidence

- The 2026-10-02 WPR ETL analysis had no simultaneous PresentMon capture, so its
  431 full-trace intervals, 417 first/last-10-second-trimmed intervals, and
  412 candidates retained after restricting them to >=80%-coverage CPU
  bins with full ±250 ms CPU context are ETW candidates rather than confirmed
  frame hitches. The analysis scope is 10.000–128.220 s; the last candidate's
  correlation window ends at 128.210 s. Five unknown tail candidates fell
  outside CPU-bin coverage. Over 117.970 seconds of
  candidate-start exposure, the rate is 209.545/min. Fractional cause presence
  is 43.8% single-thread CPU, 10.1% storage (flush plus asset I/O), 2.0%
  paging, and 44.1% multi-core/DPC/unknown; unknown alone is 33.0%. Among severe
  candidates, single-thread CPU is 35.8%, storage 13.3%, paging 2.8%, and
  unknown 36.3%. The machine-wide bins have an extent of 0.005–128.225 s, with
  the last partial bin below the 80% threshold. Reproducible outputs are under
  ignored `artifacts/wpr_etl/trace_20261002_full-run/cpu_bins_10s/`. `SRC-002`
  was a separate ETW-only dataset and still cannot confirm PresentMon frame
  hitch causes.
- A prior short Windows capture produced 61 real DWM PresentMon rows with
  `FrameTime`/`CPUStartQPC`, but predates the live detector. The deterministic
  target uses a visible hardware D3D11/DXGI swap chain, clears its back buffer
  before `Present`, and logs successful QPC-timed Presents at about 60 Hz. In
  interactive Session 2 it produced 1,200 workload rows; frame 120's injected
  250 ms delay measured 267.0674 ms. Direct PresentMon production/PID,
  no-v2, v1, default session, all-process, file output, ETW-status, circular
  8,192, and reduced-tracking variants all exited 0 with zero CSV rows. Their
  latest event-loss counts were 12,348 / 6,692 / 6,636 / 6,597 / 6,426 /
  6,368 / 6,632 / 6,491 / 827. Reduced tracking lowered loss but did not
  restore rows.
  PresentMon started before a later process-name-matched target also emitted
  zero rows: the elevated runner and visible hardware workload were both in
  Session 2, the workload logged 187 rows and a 267.1457 ms hitch, and
  PresentMon exited 0 with 22,689 lost events. Status snapshots showed at most
  12 of 256 buffers in use, zero lost buffers, and zero overflowed Presents.
  In the latest PerfLens path the workload logged 267.378 ms at frame 120
  (QPC 4016332104121); the parser returned `no_csv_header`, with zero live/Raw
  rows and 13,148 PresentMon-reported lost events. Direct file output was also
  empty, narrowing the problem upstream of PerfLens parsing; the actual
  ETW/driver cause remains unproven. Existing DWM/RSX/Steam/Compat logger loss
  counters are separate cumulative sessions and were not stopped.
- In that same PerfLens Run, WPR Light saved a 16,777,216-byte ETL, measured
  its 33,554,432-byte logger buffer allocation, and reported zero lost events
  and buffers. Start/stop took 95.5/873.0 ms over a 4.843-second capture;
  the capture start call took 1,065.9 ms and stop plus post-processing took
  4,404.2 ms. QPC/UTC synchronization was valid with a 38,228 ns maximum
  residual. The bundled TraceProcessing 1.12.10 extractor found the target
  process and confirmed the ETL stayed unchanged. Its normalized stream
  contained 12,399 records across CPU sample, disk I/O, hard fault, and DPC/ISR
  categories; memory output was empty. Normalization quality was `partial`,
  with ETL SHA provenance. Re-normalization produced the same record count and
  byte-identical output as the Run's stored normalized file. The real
  correlation function was reached with an empty detector output and returned
  `no_candidates`; no synthetic event was substituted.
- During the 3.666-second loaded capture window (sampled every 200 ms and
  stopped at the stop request, before WPR stop or ETW work), the PerfLens Python
  process recorded 0 CPU seconds at the process-time sampling resolution and
  grew 126,976 bytes from a 38,858,752-byte working set. PresentMon used
  0.0312 CPU seconds (0.853% of one core) and peaked at 12,001,280 bytes; the
  workload used 0.1875 CPU seconds (5.115% of one core) and peaked at
  53,059,584 bytes. These are one instrumented run with an empty PresentMon
  stream, so they do not measure parser/detector work or isolate WPR overhead
  and are not a game benchmark. They do not show a large PerfLens working-set
  increase.
- The latest 8.7-second Windows WPR Light run verified TraceProcessing
  extraction/normalization of 61,114 records across CPU sample, DPC/ISR, and
  hard-fault categories, valid QPC/UTC mapping with 24,646 ns maximum fit
  residual, 32 MiB measured live WPR logger buffers, a 16 MiB ETL, 109 ms
  start, 812 ms stop, and zero WPR lost events/buffers. A synthetic candidate
  correlated against that real ETW trace with low confidence: 59.76 ms of
  DPC/ISR overlap, 45 CPU samples, no hard-fault observation, and unavailable
  disk/memory categories. This is not a real PresentMon-to-candidate join or
  proof of cause.
- A paired idle desktop measurement compared 8.00 s without WPR against 8.00 s
  with WPR Light. The Python collector reported 0 ms CPU at this sample
  resolution in both windows; working-set deltas were -1,007,616 and
  -1,716,224 bytes, with matching private-byte decreases. Approximate whole-
  system busy time was 8.56% vs. 8.89% (+0.33 percentage points), too noisy to
  attribute to WPR. The WPR-on trace lasted 8.46 s, produced a 19,922,944-byte
  ETL, measured 33,554,432 bytes of live logger buffers, and reported zero
  lost events/buffers; start/stop took 94/766 ms. Earlier idle-DWM testing
  measured PresentMon at 15.625 ms CPU over 8 s (0.1953% of one core) and
  6.9–7.2 MiB RSS. These idle checks found no clear application memory/CPU
  growth, but do not quantify loaded-game or WPR's isolated system CPU cost.
- WPR cleanup and startup recovery verify a durable local ownership record,
  owner PID plus creation FILETIME, machine/user/profile identity, stale grace,
  exact WPR/xperf instance status, and an exclusive recovery claim. A Windows
  integration test preserved a live owner, forcibly killed the child process,
  recovered its WPR instance to a 16,777,216-byte ETL with SHA/size validation,
  and confirmed the instance inactive. A live same-name foreign logger with
  only a `starting` marker remained active. The latest harness cleanup also
  verified the recovered instance inactive and left WPR not recording. `starting`
  or indeterminate ownership never authorizes a stop; a crash before the durable
  `recording` update can still leave a session. The JSON record is not a
  cryptographic attestation: because WPR exposes no independent owner PID, a
  hostile same-user process could forge a `recording` record for another
  logger. Normal stale-owner recovery is verified, but that literal
  same-user-proof guarantee remains open; see `ops/BLOCKED.md`.
- The extractor staging/build path is wired, but redistributing the Microsoft
  TraceProcessing package remains blocked on its license terms and distribution
  conditions. Windows installer, active game, and real hitch acceptance remain
  open; see `ops/BLOCKED.md`.
- `WIN-001` graphics ETL evidence (2026-10-06): PresentMon v2.5.1's source
  provider groups were enabled in a separate short xperf trace. The ETL had
  584,515 events, zero reported lost events, and target-PID DXGI Present
  Start/Stop plus DxgKrnl events; offline PresentMon replay reconstructed 269
  rows, including the injected 266.7878 ms hitch. The same ETL produced 269
  rows under 2.4.1 and 2.6.0. In a later sequential live test, all three
  release binaries exited 0 but wrote zero stdout bytes and zero frame rows.
  Their final stderr losses were 13,071 / 13,553 / 12,768; observed 64 KiB
  logger snapshots each had 256 buffers, 244 free, and zero log/real-time
  buffers lost. These counters are separate from WPR. The prior same-Run WPR
  Light capture had zero WPR events/buffers lost; this graphics investigation
  used xperf rather than WPR Light.
- Windows Session 3 had Windows 11 build 26200, AMD Radeon RX 9060 XT driver
  `32.0.31041.1004`, and WDDM 3.2. The 2026-10-06 manual interactive UAC
  probe did not reproduce Issue #441-style live-output recovery: the medium
  before and high-integrity after PresentMon captures were separate processes
  and each wrote zero rows (29,923 / 34,986 lost ETW events). An after-phase
  hardware D3D11 workload logged 302 frames and a 266.9736 ms hitch, while
  PresentMon stdout was only a UTF-16 BOM. SSH `LogonType=3` records are not
  causal evidence. Windows PowerShell 5.1 ANSI decoding caused a separate
  aggregation error after the elevated child completed successfully; the
  UTF-8 helper now passes its regression test and aggregates the saved result.
  Existing AMD RSX and old DWM logger loss counters continued increasing, with
  zero buffer loss; the AMD process, Intel service, and loggers were left
  untouched. A sidecar consumer attached to RSX saw no graphics records, which
  does not establish what the AMD PresentMon consumer received. See
  [the detailed WIN-001 investigation](investigations/WIN-001-2026-10-06.md).
  PerfLens runtime/parser/detector were not changed because no live PresentMon
  rows reached them.
- HWiNFO, StutterDeep, hardware telemetry, Linux source formats, and server
  deployment remain future adapters.
- The independent Luna review of PLAT-001 found no critical issue; required
  string validation and nanosecond rounding were fixed before commit.
- The independent PLAT-002 review found and verified fixes for raw mutation
  detection and complete Run/artifact ID consistency.
- The independent PLAT-003 review found no major or medium risk after checking
  artifact/snapshot immutability, transactional rebuild, schema rejection, and
  raw-data separation.
- The independent ANALYSIS-002 review found and verified the fix for preserving
  normalized input Events without silently attributing them to metrics; no
  major or medium risk remains.
- The independent NORM-001 review found no major or medium risk; the only
  deferred improvement is per-row quality attribution beyond the current
  bounded aggregate Event.
- The independent REANALYZE-001 review found and verified fixes for foreign
  Artifact evidence, malformed reports, and duplicate provenance references.
- The independent IMPORT-001 review found and verified fixes for invalid PIDs,
  status/process mismatches, new-Run rollback, and partial existing-Run
  upgrades; no major or medium risk remains.
- The independent REPORT-001 review found and verified fixes for dataset schema
  retention, Run-scoped IDs, derived-only rollback, and manifest-write failure
  cleanup; no major or medium risk remains.
- The independent INTEGRATE-001 review found no major or medium risk across
  v0 compatibility, GUI/CLI initialization, Raw provenance, failure warnings,
  and worker-thread behavior.
- The independent COMPARE-001 review found and verified fixes for nested input
  types, snapshot attributes, missing/empty metrics, definition mismatch
  evidence retention, and protocol alignment; no major or medium risk remains.
- The independent VIZ-001 review found and verified fixes for duplicate raw
  provenance, duplicate Sample/Event/Metric identities, invalid manifest
  schemas, negative percentile values, and non-canonical stutter frame
  indices. The review noted that normalized input events intentionally retain
  their IDs when copied into the AnalysisReport; this is not a collision.
- The independent VIZ-002 review found no critical or major issue. It noted
  only optional future coverage for direct Tk rendering and view-construction
  failure; both the fallback test and no-Tk fake-canvas test are now present.
- The independent VIZ-003 review found no critical or major issue. It noted
  that manifest enumeration currently scans all manifest files before applying
  the display limit; this is retained for deterministic Run-ID ordering and is
  a future catalog/index optimization, not a Raw-data risk.
- The independent VIZ-004 review found and verified the fix for stale worker
  results after Run changes, refresh, close/reopen, and repeated requests. No
  critical, major, or minor issue remains.
- The independent VIZ-005 review found no critical issue. It identified missing
  comparison failure/order integration coverage and shallow view validation;
  these were addressed with deterministic pair helper tests, worker failure and
  stale-failure tests, and strict metric/warning/evidence validation before the
  implementation commit.
- The independent VIZ-006 review found no critical or medium issue. It noted
  only that invalid filter input should not leave a misleading old list; the
  UI now clears the rows and explains the required date format.
- The independent AUTO-001 review found no critical or medium issue. Export
  destinations under the Platform root, unbounded limitations, and missing
  preset labels were addressed before the implementation commit; the remaining
  low-level `protected_roots` caller contract is documented.
- The independent PERF-001 review found no critical, medium, or remaining light
  issue after adding the `--output` path non-disclosure regression test. The
  benchmark's large cases are intentionally manual and are not part of pytest.
- PERF-002 was a read-only profile/documentation task; its cProfile evidence
  and optimization boundary are recorded in `docs/PERFORMANCE_TARGETS.md` and
  ADR-036. No production behavior changed.

## Resume command

```bash
cd /home/parumezatizu/Desktop/codex/PerfLens
sed -n '1,220p' docs/VISION.md
sed -n '1,320p' docs/ARCHITECTURE.md
sed -n '1,320p' docs/DECISIONS.md
sed -n '1,240p' ops/STATE.md
sed -n '1,260p' ops/BACKLOG.md
```
