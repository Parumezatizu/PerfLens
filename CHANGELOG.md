# Changelog

## Unreleased

- Removed unused background and duplicate UI snapshots. Documented GUI extras and PresentMon verification.
- Split Windows releases into **Product** (`PerfLens`, installer
  `PerfLens-Setup-0.3.0.exe`) and **Developer** (`PerfLens Developer`,
  installer `PerfLens-Developer-Setup-0.3.0.exe`). Product edition shelves
  WPR analysis for now: it defaults to PresentMon (`standard`), hides the WPR
  diagnostics preset, and ships without the WPR profile/extractor. Developer
  edition keeps the experimental WPR diagnostics preset and profile; neither
  public bundle distributes the TraceProcessing extractor. Both installers
  create Start-menu and desktop shortcuts and launch a working `PerfLens.exe`.
  The build script/validator/installer definitions now validate the edition
  marker, edition-specific payloads, and version consistency; source checkouts
  default to the developer edition (`PERFLENS_EDITION=product` overrides).

- Added automatic non-gameplay frame exclusion with an auditable record.
  Live Windows captures record a best-effort foreground-window timeline
  (`foreground_timeline.json`, 200 ms polling) and exclude intervals where the
  game was not foreground. Telemetry-only detection also excludes intervals of
  at least 2 seconds where GPU Busy is clearly low (<=50% of frame time, or
  <=50% utilization fallback) and frame pacing is stable (p95/p50<=1.12,
  p99/p50<=1.25, mean within 8% of p50), catching waiting/loading/background
  screens without removing 144 Hz capped gameplay at ~60-70% GPU load. Stall
  episodes adjacent to such low-power intervals or with both CPU/GPU clearly
  idle are marked loading-like and excluded. Raw CSV is never modified; every
  excluded interval records its time range, basis, detail, and frame count in
  `analysis.json`/`manifest.json`, and history reanalysis reapplies the same
  stored intervals. If an interval would cover every frame, PerfLens keeps the
  original statistics and shows an explicit note instead of emptying the
  result. Isolated stalls without low-power context remain candidates rather
  than being unconditionally discarded.

- Added an `FPS_LIMIT` bottleneck classification ("FPS上限が定められている
  可能性") when both CPU and GPU busy-time ratios (or utilization percentages
  when busy time is unavailable) have headroom below their thresholds, or when
  the median frame interval is stable near a common FPS/refresh cap
  (60/120/144Hz etc.). The cap-pattern path overrides high CPUBusy ratios
  because PresentMon's CPUBusy measures frame-start to Present and can include
  waiting for a frame limiter. The summary lists possible causes without
  claiming one; frame-pacing signals still take precedence for jittery data.
- Fixed capture start after a game restart: if the selected process PID/start
  time is stale, PerfLens re-resolves the current process for the same
  executable path (preferring foreground/visible/highest-score candidate)
  instead of failing immediately with "selected process cannot be revalidated".
- Redesigned the pocket UI for a lighter, easier workflow (implemented by the
  delegated GPT-6.3 Astra UI task): the selection screen centers target choice
  and one start action, advanced capture settings move to Settings, results put
  verdict/KPIs/chart/next-actions first, pages and dialogs are lazy-loaded,
  the chart reads one detached LOD snapshot and uses binary-search hover, and
  keyboard/focus/accessibility, help, settings, and color contrast were
  improved. Added local AI prompt file save from Results. Linux offscreen
  measurements: root QObject descendants 215 → 97, three hover checks on the
  sample chart ~7.7 s → ~0.6 ms. Full suite: 906 passed, 2 skipped.
- Added the PerfLens oscilloscope logo as `assets/perflens.ico` (multi-size
  ICO), wired it into the PyInstaller executable, and pointed the desktop
  shortcut at the branded icon instead of the generic Python/PyInstaller icon.
- Default capture preset is now WPR diagnostics (`stutter_light`) for GUI,
  settings defaults, and CLI capture. Renamed preset labels to
  `軽量（PresentMon）` / `旧環境（簡易メトリクス）` / `WPR診断（ETW/ETL）`
  and show the selected preset's impact (measured data, Windows/admin
  requirements, extra load/disk use, extractor need) in Settings and the
  selection inspector. Added `docs/WPR_LIGHTENING.md` with a measured A/B
  plan for lowering WPR overhead without breaking CSwitch/ReadyThread
  classification.
- Completed P0 Windows native spike standalone launch: added
  `native/build_windows.ps1` (stub regeneration, CMake/Ninja build,
  `windeployqt --qmldir qml`, application QML copy, clean-PATH smoke) and
  `native/README.md`. Fixed the hand-deploy omission of Qt Quick runtime
  modules, defaulted the native host to `<exe>/qml` with an explicit import
  root, and regenerated `native/stubs_generated.h` with string/comment
  stripping. Clean-PATH smoke `loaded=1` (101.6 MiB bundle, warm startup
  261–271 ms; interactive startup 438 ms).
- Thinned the pocket process picker: it now requests only confident Windows
  candidates, drops hidden/low-score processes below the confidence threshold,
  and excludes PerfLens's own process while keeping visible/foreground windows
  selectable.
- Re-applied the DWM caption colours on window visibility changes so the
  white native title bar does not return after fullscreen/maximize transitions;
  replaced the bright native disabled-nav tooltip with a dark theme-matched
  hint.
- Changed default appearance to black background + red accent (`red` added to
  accent choices); reset-to-defaults uses the same theme.
- The Results navigation entry is visibly disabled before any result exists
  (dimmed row, forbidden cursor, explanatory tooltip) and becomes active once
  a capture/CSV result is ready.
- Windows pocket launches now request administrator rights by default (UAC):
  source runs relaunch themselves through ShellExecuteW `runas` with their
  arguments/paths preserved (`PERFLENS_NO_ELEVATE=1` opts out), the restart
  button works for source runs too, and the PyInstaller bundle embeds a
  requireAdministrator manifest (`uac_admin=True`).
- Matched the Windows native title bar to the Qt Quick theme using DWM dark
  mode and caption/text/border colours. The white caption strip above the
  pocket shell is gone and follows accent/background theme changes.
- Added the saved-Run History screen to the pocket shell: navigation entry,
  selectable Run list, open-on-worker handoff to Results, and a side comparison
  panel with baseline/target values, per-metric deltas, compatibility verdict,
  and warnings. Same-game Runs include their capture date/time in the
  comparison title, and dismissing the panel clears retained comparison state.
- CI now installs the pinned PySide6-Essentials (`.[dev,qt]`) so the QML/pocket
  tests run on Linux and Windows instead of being skipped. Added read-only
  workflow permissions and duplicate-run cancellation.
- Pocket history uses the same 10,000-Run scan limit as the Tk history and
  accepts an injected platform root; opening a saved Run also reads its Raw
  artifact from the configured root. The QML settings bridge exposes the
  package version instead of hardcoding `0.2.0` in QML.
- Corrected the user/specification documents to match the shipped Windows
  launcher (pocket with bundled PySide6/Qt 6.10.3 and its SBOM/NOTICE/license
  entries), documented the remaining pocket feature gaps, removed duplicated
  checklist entries, and replaced machine-specific paths in the specification.
- New Runs retain edge trimming and QPC timing when reopened or compared.
  Saving a standard capture now reuses the first analysis.
- Frame-time charts prioritize stutter markers during downsampling. QPC crops
  ignore process and swap-chain changes outside the selection.
- CSV import rejects size changes before publishing the raw artifact. History
  refreshes reuse ordering metadata for unchanged manifests.

- Hardened Windows packaging against TraceProcessing payloads in release
  bundles and installers. Distribution validation now checks the QML shell
  files and required runtime imports.
- Closing the Qt app while PresentMon is starting now stops the capture
  even when Qt has yet to deliver the start notification.
- ETW correlation counts each slow I/O operation once per full window,
  assigns boundary point events to one segment, and reports elapsed
  DPC/ISR coverage separately from accumulated CPU time.
- Closed the third-party notice gap found by the PKG-001 DLL inventory: the
  bundle ships OpenSSL 3.0.16, zlib 1.3.1, SQLite 3.49.1, libffi and the
  Microsoft VC++ runtime, none of which had a license snapshot or an SBOM
  entry. Added verbatim snapshots with provenance and hashes
  (`licenses/openssl|zlib|sqlite|libffi/`), NOTICE entries, SBOM components,
  PyInstaller/installer shipping entries, and validator checks. The VC++
  runtime is recorded as a notice (Microsoft redistribution terms) rather
  than a reproduced license.
- Fixed the Inno Setup definition (`Excludes` was written as two quoted
  parameters) so the installer can be compiled at all; with Inno Setup 6.7.3
  the installer now builds, installs non-elevated to
  `%LOCALAPPDATA%\Programs\PerfLens`, launches, reinstalls over itself, and
  uninstalls cleanly (user data under `%LOCALAPPDATA%\PerfLens` is kept).
  Verified on Windows 11 x64; the artifact is unsigned because no
  code-signing certificate exists yet.
- Results inspector: captures are now named by application and time
  (`r5apex_dx12.exe · 2026-08-22 21:45`) instead of the raw
  `pmcap-…-260822-214519.csv` name; the application comes from the CSV
  `Application` column (falling back to a `pmcap-<app>-<stamp>` file name),
  and the original file name is kept on a smaller line below. The inspector
  is 20 px wider and reserves bottom padding so the last action button no
  longer sits against the panel edge.
- Fixed the results screen re-breaking its layout while no frame was being
  painted (user report after c7729bf): the KPI strip now places its cells with
  explicit x/y bindings instead of a Grid, and the verdict plus the evidence/
  limitation/recommendation lists are single wrapped texts chained below
  their headings instead of Repeater children of a Column. A results page
  built while the window was hidden had laid its children out once at zero
  width, so the four metrics stacked at x=0 and the lists printed over the
  title. The layout is now correct without another paint pass; regression
  test added (`test_b_results_layout_does_not_wait_for_another_frame`).
- P0 native spike (RUNTIME-001/ADR-047) — Linux AND Windows halves: the real
  QML shell loads from a minimal C++20/Qt 6 host (`native/`) with generated
  stub bridges. Linux (same box next to the PySide6 build): engine.load
  101–121 ms vs 149 ms, process start → ready ≈70–170 ms vs ≈400 ms, idle
  RSS ≈62 MiB vs 126 MiB (≈half). Windows: the full toolchain installed
  user-side over SSH without admin rights (aqtinstall Qt 6.10.3
  win64_llvm_mingw + LLVM-MinGW + pip cmake/ninja); the shell loads from the
  native host (warm 129–142 ms), and the deployed subset bundle measures
  50.6 MB vs the 162.5 MB PyInstaller onedir. Open: standalone deployed
  bundle hits a Windows QML-plugin trust error outside the Qt install
  (「信頼されていないマウントポイント」), windeployqt aborts on
  llvm-mingw.
- Python脱却 (RUNTIME-001) moved from direction to READY: the design round
  (ADR-047) decided on a C++20/Qt 6 native host that reuses the QML shell
  unchanged, with a phased plan (P0 size/RSS spike → pipeline → storage →
  periphery → ETW/WPR → packaging) and per-phase parity gates; ≈240
  person-days per the module audit (32,907 lines: 22,350-line PySide6-free
  core, 3,701-line GUI adapter layer, 3,258 QML lines reused 1:1). Rust
  stays the documented fallback if the P0 spike fails. The Python product
  remains the shipped application until P5 parity passes.
- Fixed the Linux environment probe aborting with a `NameError`
  (ENV-001): it silently returned an all-None snapshot (no memory, disks,
  power, or CPU clock); it now collects real data with honest empty fields
  where Linux has no one-shot probe, plus a regression test.
- Recorded ENV-002 (READY): replacing the per-capture PowerShell WMI probe
  with native PDH/NtQuerySystemInformation — the measured main lever for
  capture-time disturbance (300–800 ms, 40–150 MB transient per capture).
- Fixed overlapping text on the results screen (user report): the frame-time
  chart header description no longer overflows its column onto the inspector
  panel (right-anchored, width-capped, elided); the KPI value no longer
  touches its label in the narrow 2-column layout; and the session line grows
  to fit a wrapped long verdict instead of spilling over the KPI strip. The
  chart description text is now a generic operation hint instead of the
  sample-specific "16ms前後の推移に3回の突出。" wording.
- Added a loading spinner (`BSpinner`, rotating arc; static under
  PERFLENS_REDUCED_MOTION): the results screen shows 解析中… while results
  load, and the measure screen shows spinner + message while a capture
  starts or stops.
- Fixed the abnormally heavy app after a measurement: stopping an RTSS
  capture no longer runs CSV analysis and environment collection on the GUI
  thread (worker pool + async results load with a completion callback), and
  the results chart hover crosshair became a lightweight overlay item instead
  of repainting the whole Canvas on every mouse move.
- Auto capture method now resolves to PresentMon in every case (user
  decision): it never silently switches to RTSS. RTSS is manual-only, the
  non-elevated session shows the administrator warning/restart action, and
  capture failures point at the manual RTSS switch.
- RTSS results now carry an explicit limitations entry stating that the
  capture method itself prevents CPU/GPU busy/utilization evidence
  (「計測方法がRTSSのため…」), in addition to the session note.
- Recorded the long-term direction to remove the Python runtime dependency
  (BACKLOG RUNTIME-001; design round required, not started).
- Guided RTSS as the lower-reliability measurement method across the UI and
  docs: the settings/inspector backend description, measure note, anti-cheat
  hint, RTSS setup text, capture/recording messages and the saved-Run note
  now state that RTSS is a fallback with frame times only, while
  PresentMon (ETW) stays the leading, most reliable capture candidate.
  `docs/MANUAL_JA.md` and `docs/UI_DESIGN.md` document the reliability
  ranking and the measured RTSS shared-memory caveats (stale entries for
  non-OSD apps, untrustworthy `dwStatFrameTime*` on RTSS 7.3.5 v2.21).
- Added automatic backend selection (auto -> PresentMon/RTSS), RTSS
  launch/download guidance, a flat oscilloscope logo, screen-bound
  full-screen geometry, and an effective-backend admin warning fix.
- Rebuilt the QML UI as a desktop workbench: navigation rail, process
  table with inspector, KPI grid, chart axes/zoom/tooltip, evidence and
  environment panes, sectioned settings, and full-window measurement.
  F11/top-bar fullscreen now fills the screen. Rendered and reviewed at
  960×600, 1280×820 and 1707×912.
- Added a manually selectable RTSS capture backend: poll RTSS shared-memory
  frame times, trim the edges, analyse through the normal pipeline, attach
  environment findings and save Runs. RTSS needs no ETW or administrator
  rights but provides FPS/frame time only. PresentMon remains the default.
- Surface capture failures on the selection screen with administrator and
  anti-cheat guidance (plus a restart-as-administrator action), add a
  "Show results" button when auto-open is off, make CSV opening a visible
  button with drag-and-drop, and add F11 fullscreen with fluid content
  widths. BF6/EA Anti-Cheat blocks PresentMon's ETW session, so that game
  cannot be measured.
- Fixed the QML window opening off-screen on multi-monitor desktops:
  placement now uses the current screen's width and virtual origin instead of
  the whole virtual desktop, with a clamped centered size and a reachable
  title bar.
- Windows packaging now bundles PySide6/Qt and the B QML shell (agent-free
  standalone exe), with PySide6/Qt license snapshots, SBOM and build-info.
  Portable release-candidate zip produced; installer and LGPL source-offer
  sign-off remain release gates.
- Removed HWiNFO shared-memory and LibreHardwareMonitor/OpenHardwareMonitor
  readers. Temperature is now native-only (ACPI when exposed), with
  driver-free CPU throttle and Windows thermal-event detection; no external
  temperature tool is required.
- Release thermal policy: driver-free CPU throttle/thermal-event detection
  with optional HWiNFO or LibreHardwareMonitor temperatures (no installation
  required). A signed thermal driver is deferred to a future release.
- Added driver-free CPU throttling detection: `% Processor Performance` under
  load and Windows Kernel-Processor-Power 37/38 events. Numeric CPU
  temperature still requires a driver-based source (HWiNFO/LHM) and remains
  optional; no installation is required for the throttle warnings.
- CPU temperature now comes from HWiNFO shared memory, LibreHardwareMonitor/
  OpenHardwareMonitor WMI, or ACPI; Windows shows guidance when no source is
  available (HWiNFO shared memory must be enabled).
- Verified environment screening and hotkeys on Windows (suite 833 passed /
  6 skipped): real memory/pagefile/disk/drive/power/clock probes, background
  CPU detection under load, interactive hotkey registration/removal, and the
  B results layout. Thermal sensors were unavailable on the test laptop.
- Added environment screening for non-CPU/GPU causes: memory/pagefile
  pressure, disk free space, HDD game installs, battery power, power-saver
  mode, CPU temperature, clock limits and background processes. Multiple
  findings are reported together in the B results screen as an
  "環境チェック" report, written to `environment.json` and included in the AI
  prompt. The game path falls back to the session drive with an explicit note.
- Busy-time diagnosis now scales confidence with the gap between CPU and GPU
  busy time: the longer side is the candidate, ≥30% relative gap keeps full
  confidence, 15-30% caps at medium, <15% caps at low, and two high busy times
  with a small gap become MIXED. New `BUSY_TIME_GAP` evidence and tests.
- Bottleneck diagnosis now prioritises CPU/GPU busy time (busy_ms /
  frame_time, 80% threshold) over utilization percentages; percentages are
  only the fallback when busy time is absent. High confidence is possible for
  busy-time diagnoses with clean, sufficient data. Percent-only and
  frame-pacing paths remain; tests and manuals updated.
- Captures analysed through the B UI now drop the first and last five
  seconds by default (settings switch, raw CSV preserved; Tk/CLI remain
  untrimmed). Short captures report a clear error. Trimming helper,
  `CaptureRequest.edge_trim_seconds`, settings and QML plumbing added with
  tests.
- B hints hide disabled start/stop hotkeys, and a QML test covers the
  press-to-set start hotkey (Ctrl+Shift+F10, Escape cancels). 1 new test.
- The B results screen can copy the deterministic AI prompt
  (`ResultsBridge.copyAiPrompt`) for sessions, CSV files, stored Runs and the
  sample; the prompt stays offline. 1 new test.
- Made the B shell the default pocket UI (`PerfLens.qml`); archived the old
  pocket QML and its visual tests under `archive/legacy-ui/`, added Tk/DPG
  snapshots there, and rewrote `docs/UI_DESIGN.md` for the B design.
- Wired the start hotkey into the app (`StartHotkeyBridge`): it registers the
  configured key while idle, starts a capture for the selected game, restores
  the window when nothing is selected, and re-registers on settings changes.
  The stop hotkey honours the settings toggle. 4 new tests.
- Added the B Qt Quick front end (`PerfLens.qml` with `BSelect`,
  `BMeasure`, `BResults`, `BSettings` and shared components), loadable with
  `perflens gui --toolkit b`. Language, accent and background changes rebind
  live through `SettingsBridge`; pocket remains the default for now.
- Started applying the adopted B design to the app: the old mock variants
  (A, C, previous) moved to `design/mockup/archive/`; added persisted
  preferences (`perflens.settings`) and a multi-hotkey Windows listener
  (`perflens.hotkeys`) with canonical parsing; `WindowsStopHotkey` now wraps
  the listener. Added `perflens.qml_settings.SettingsBridge` exposing the
  persisted preferences, the B palette and the ja/en UI strings to QML.
  19 new tests (779/21 plain, 809/2 with PySide6).
- UI refresh direction (command tower, 2026-11-25): light paper base with a
  single #0E7C86 accent, Yu Gothic UI / Noto Sans JP with tabular numerals,
  an 8px spacing scale (48px screen margins), card-12 / button-8 radii, no
  shadows, 150ms ease-out motion, and a dark #0B0D10 measurement screen with
  one stop action. Delivered as three candidate compositions (選択/計測/結果
  each), sharing one token file: A 紙面 (`pattern-a.html`), B コマンドパレット
  (`pattern-b.html`), C 2ペイン (`pattern-c.html`), with `index.html` as the
  chooser and the first mock archived under `design/mockup/previous/`. Pattern
  B is the chosen base and now has a 計測/設定 tab bar plus a settings screen
  (language 日本語/English, accent-colour and background presets; the default
  is ダークブルー + 橙;
  preset, frame generation, stop/start hotkeys, auto-open results, session
  folder, version) with working controls,
  and an "AI用プロンプトをコピー" action on the results screen. All tokens are CSS variables and the chart
  is inline SVG. Pages were rendered and inspected at 1200/900/640px. QML
  application waits for the tower's OK; Tk and existing tests are unchanged.

- pocket now supports live capture, saved-Run history, and deterministic
  two-Run comparison: Home starts/stops PresentMon with an elapsed timer, a
  global Ctrl+Shift+F12 stop hotkey, and auto-minimize; Results renders the
  completed session; History lists stored Runs, opens one (re-analyzing its
  Raw CSV), and compares two with metric deltas, verdicts, and warnings.
  Windows-only work runs in worker threads and is disabled with an explicit
  message on Linux. Capture settings mirror Tk (標準/互換/WPR診断), and CSV
  results can be saved as a Raw Run so History lists them. Capture minimizes
  before PresentMon starts and restores on failure, records a focus warning
  when the game was not foreground, and surfaces ETL/ETW plus capture warnings
  on the results card. A capture-options sheet records frame generation
  (不明/あり/なし) for the analysis notes. Tests: 790 passed / 2 skipped
  (Linux, PySide6).

- The pocket (Qt Quick) shell is now the provisional default desktop UI:
  `perflens gui` opens it and falls back to Tk with a hint when PySide6 is
  missing; `--toolkit tk|dpg|qml|pocket` still selects explicitly. The
  Windows bundle keeps launching Tk until PySide6 packaging and licensing are
  verified. Adopted the oscilloscope mark (ring + 12 ticks + frame-time trace
  + coral spike dot) for the window/taskbar icon, `qml/PerfLensLogo.qml`, the
  pocket header, and the home watermark; ticks drop below 48 px (icon) and
  30 px (QML). Live capture and saved-run history remain Tk-only and are
  labelled as such in the pocket shell. The window now sizes to the available
  desktop (minimum 600x420) so a 1024x768 screen at 150% (683x512 logical)
  fits, and the icon ships 1.5x/2x sizes (36/40/72/96/144/192). Tests: 778
  passed / 2 skipped (Linux, PySide6 installed) and 774 passed / 6 skipped on
  Windows headless (PySide6); small layouts verified at 640x460 and 683x512.
  The interactive Windows check on a 1024x768 screen at 150% passed (window
  fits; icon, fonts, tabs, sample flow, and chart interactions look correct).

- iPhone-style "pocket" preview (`perflens gui --toolkit pocket`): a light-only
  Qt Quick shell with a floating tab bar, capsule buttons, grouped list rows,
  soft-shadow cards, and a frame-time chart with an optional area fill. The
  addition is opt-in: Tk stays the default and packaged UI, `--toolkit qml`
  and its `main.qml` screens are unchanged, and the shared chart item only
  gains fill/grid tokens that the existing palettes do not set. Rendered
  offscreen at 1180x820 and 900x660; full suite 776 passed / 2 skipped on
  Linux with PySide6 installed.

- QML (Qt/PySide6) preview frontend merged into master from
  `feature/qml-ui` (`f2c3d52`): `perflens gui --toolkit qml` opens the QML
  screens. Tk remains the default and packaged UI. The toolkit decision
  (Tk / DPG / QML) is still open and needs a follow-up ADR; PySide6 is not
  yet declared as an optional dependency or bundled by the Windows
  packaging.

- Hardening pass for GUI results, catalog, CSV import, and artifact
  manifests (`a1bbcdd`, 2026-11-21): the results screen no longer crashes
  with `TypeError` (a 2026-11-16 regression that stayed in 48 commits),
  catalog handles are closed when replaced, CSV import validates headers
  instead of importing mismatched files silently, and manifest writes take
  a cross-process lock with a two-process regression test. Tests: 751
  passed / 2 skipped (Linux).

- Started the Dear PyGui desktop frontend (ADR-045, human-approved): new
  `dpg_*` presentation layer with a game-launcher feel and plain Japanese
  copy, reusing all core services. Tk stays default (`perflens gui`;
  preview via `perflens gui --toolkit dpg`) until visual parity is
  confirmed on Windows, then Tk is removed. Shared Win32 helpers moved to
  `src/perflens/winutils.py` with no behavior change.

- Review fixes for event-aware diagnosis (independent review, fix-first):
  writing answers to the run directory no longer creates a nested
  `event_answers.json/event_answers.json` directory (B1, with regression
  test); all-excluded gameplay reports "cannot compute" instead of the
  original numbers (M1); skipped answers are reported as unverified rather
  than as "no loading" (M2); results-screen summary JSON and all AI handoffs
  now include episode facts (M3); history event facts are computed in the
  existing history worker, never on the Tk thread (M4); answers given after
  save-as-run persist into the saved Run (M5); extraction parameters are
  stored with answers and mismatches warn instead of silently dropping
  labels (M6); CLI reports pending questions against loaded answers and
  errors on missing `--event-answers` files; corrupt/duplicate answers are
  rejected, never silently replaced.

- Event-aware performance diagnosis: stall episodes are extracted
  deterministically from frame times alone (observations, never causes);
  the results screen asks up to 3 confirmation questions after capture
  ("was this loading/area transition?"), skippable, stored in
  `event_answers.json` (session dir, carried into saved Runs); gameplay
  statistics recompute with the same pipeline math excluding only
  user-confirmed loading intervals, with full interval+basis traceability.
  Original statistics are untouched. CLI prints episodes and accepts
  `--event-answers`; AI handoffs and Raw-free JSON exports include episodes
  and gameplay when available; history shows stored answers read-only.
  Never auto-excludes; unknown stays unknown.

- Real-machine finding: a foreign file-mode "NT Kernel Logger" session
  (running since boot, ETL at its 100 MB cap, no autologger/scheduled task)
  makes WPR start fail with 0xc5585011. No stale PerfLens ownership records.
  Product now maps that error to guidance (inspect with `logman query -ets`,
  stop the foreign session at the user's discretion, normal PresentMon
  capture continues) instead of the raw message. PerfLens still never stops
  foreign sessions itself.

- `build-info.json` toolchain stamping verified on the real Windows build
  machine (Python 3.12.10, Tcl/Tk 8.6.15 from shipped library scripts,
  PyInstaller 6.22.2); `--dist` validation passes end to end. Tcl/Tk DLL
  version resources are stale at 8.6.2 and must not be used as the version
  source.
- Fixed CI Windows failures: GitHub runners check out with
  `core.autocrlf=true`, which rewrote PresentMon `LICENSE.txt` line endings
  and broke manifest hash checks. Added
  `/src/perflens/components/presentmon/* -text` to `.gitattributes` (same
  class as the existing `licenses/**` and SBOM rules); verified with an
  `autocrlf=true` clone.

- Comparison semantics (2026-11-17 human decision): missing Environment /
  Machine snapshots no longer block comparison. Own imported CSVs and
  legacy Runs carry no snapshots even on the same PC, so the numbers are
  now compared with an explicit "same machine/conditions unverified"
  warning instead of refusing. Confirmed-different machines or settings
  still block. Spec updated.

- External review fixes (GPT-6.1, verdict fix-first; 7 majors + 8 minors):
  - Privacy: session status window titles and artifact stdout/stderr no
    longer reach the manual AI prompt (`_sanitize_status_for_prompt`;
    titles always excluded, logs honor `include_collector_logs`). Matches
    the documented "titles stay local" promise. Regressions added.
  - Export safety: `analyze --json/--markdown` can no longer overwrite its
    own source CSV; `export` also protects the legacy session root; GUI
    report save protects the presentation's source path. Regressions added.
  - `--dist` validation now hash-verifies shipped legal files against repo
    sources (LICENSE, NOTICE, SBOM, runtime snapshots), requires the
    interpreter DLL names matching pinned versions, and verifies
    `build-info.json` (stamped by new `packaging/stamp_build_info.py` in
    `build_windows.ps1`) against pinned Python/Tcl-Tk/PyInstaller versions.
    Fake-dist negative tests added (missing/corrupt/drifted files fail).
  - FG auto-check no longer warns on unavailable data (lag-1 None skips
    silently in GUI, reports omission in CLI) and survives extreme finite
    values via scale-invariant computation.
  - Docs corrected: CSwitch/ReadyThread presence (ARCHITECTURE, ADR-038),
    circular-buffer coverage-unknown wording (spec), CEF BSD notice in
    ADR-044, TraceProcessing opt-in never-release build warning.
  - Backlog: cross-process store locking, catalog freshness fingerprints,
    WPR ownership-persistence warning, legacy Run start-time folded into
    TIME-001. Comparison default-metric/machine-provenance semantics left
    for a human decision (review major #4).

- Windows build verified: PyInstaller onedir builds on the Windows machine
  and `--dist` validation passes (licenses, SBOM, PresentMon hashes in the
  bundle; DLL set is CPython 3.12 + Tcl/Tk 8.6 + VC runtime only).
  Signature check: NotSigned — a code-signing certificate is still a human
  decision. Installer compilation awaits Inno Setup 6 (human decision).

- Fixed 12 Windows-only test failures (no product code changes; Linux suite
  was already green): explicit UTF-8 in the full-width-PID CSV test (Windows
  locale encoding otherwise feeds the reader cp932 bytes), skip the POSIX
  default-roots test on Windows (`pathlib.Path` dispatches on `os.name`),
  hermetic default WPR recovery root on Windows (tests no longer write
  ownership markers into the real `%LOCALAPPDATA%` sessions dir), and
  disabled the live xperf probe in start/stop call-counting tests (real
  `xperf.exe -loggers` runs on machines with Windows Kits installed).
  Windows suite: 689 passed / 3 skipped; Linux suite: 690 passed / 2 skipped.

- Independent review fixes (DeepSeek, no blockers): corrected the
  TraceProcessing EULA condition wording (the EULA requires PerfLens's *own*
  copyright notice, not Microsoft's), hardened `validate_windows_package.py`
  with exact per-file snapshot hashes (instead of hash-in-file matching),
  SBOM component version checks against `EXPECTED_BUNDLED_VERSIONS`,
  installer-entry checks proving the project LICENSE is actually installed
  (not just shown on the license page), SBOM presence/license checks for the
  generated bundle, `pyproject.toml` MIT license metadata, the project
  LICENSE inside the onedir tree, and byte-stability `.gitattributes` rules
  for `licenses/**` and the SBOM. All four reviewer mutants now fail
  validation as they should.

- PerfLens itself is now MIT licensed: added `LICENSE` (MIT, Copyright (c)
  2026 parumezatizu), pointed the installer license page at it (was
  PresentMon's MIT), set `AppPublisher`/`AppCopyright`, and added
  `perflens --version` plus a version/copyright/license line in the GUI help.
- Added deterministic CycloneDX SBOM generation
  (`packaging/generate_sbom.py` → `packaging/sbom.cdx.json`); the SBOM ships
  in the distribution tree and installer, with validator checks: component
  versions, PresentMon hash vs component manifest, SBOM presence in the
  generated bundle, and TraceProcessing/.NET marked as excluded (not
  distributed).
- Added verbatim license snapshots for PyInstaller-bundled runtimes:
  CPython 3.12.10 (PSF-2.0), Tcl/Tk 8.6.15 (TCL), PyInstaller 6.22.2
  (bootloader exception); each with `SOURCE.txt` provenance (URL, date,
  SHA-256). They ship in the distribution's `licenses\` directory via the
  PyInstaller spec and the Inno Setup script, verified by the validator.
- Recorded the 2026-11-17 human decisions: MIT license, copyright holder
  parumezatizu, TraceProcessing extractor not distributed (opt-in developer
  build only), WPT DLL written confirmation deferred until a release needs
  it (`ops/ESCALATION.md`, ADR-044, spec 3.1-3.3).
- `validate_windows_package.py` now also verifies the project license text,
  all license snapshot hashes against their provenance, the SBOM, and
  `perflens.__version__` consistency.

- Spec/manual paths are now absolute (Windows full paths with Linux
  equivalents where both OSes apply).

- Added `docs/SPECIFICATION_JA.md`: a plain-language spec (what PerfLens
  does, how measurement works, bundled components and rights, release
  checklist, local-first data handling, honest limitations). Linked from README.

- WPR ETL pipeline unblocked (test machine; release bundling still gated):
  - `StutterLight.wprp` now collects `CSwitch` + `ReadyThread` (the old
    profile yielded zero context switches, making classification impossible).
  - `publish-extractor.sh` no longer uses single-file publish (it broke wpt/
    native resolution); `PerfLens.spec` bundles the publish tree recursively.
  - `licenses/TraceProcessing/` (SHA-verified EULA snapshot + terms record)
    and `licenses/dotnet/` (verbatim MIT + third-party notices) recorded;
    NOTICE.md and package validator extended. Standalone distribution remains
    prohibited; installer bundling awaits human license decisions.

- Validation (WPR cycle): 680 passed / 2 skipped; `compileall`, Windows
  package consistency, and `git diff --check` passed. Analyzer pre-trace-IO
  fix verified against the user's real game ETL before commit.

- Game identification and frame-generation tracking:
  - Installed-folder product names (e.g. "Wuthering Waves Game") and window
    titles are recorded in session manifests and platform environments;
    history and results prefer combined "Display（exe）" labels. No claim
    that a process is a game.
  - Frame generation state ("on"/"off"/"unknown") recorded via CLI
    `--frame-generation` and a GUI checkbox (untouched = "unknown"),
    displayed in results and history, with non-blocking comparison warnings
    on mismatch. Per-frame FG separation is infeasible with PresentMon
    v2.5.1 data (no flag column, no bimodal signature), so metadata tracking
    is the honest approach.
  - Selection action bar is fixed at the bottom of the selection page.

- Validation (game labels + FG): 675 tests passed with 2 skipped; `compileall`,
  Windows package consistency, and `git diff --check` passed. GUI main screen
  re-verified under Xvfb.

- Efficiency and release-readiness audit (2026-11-16):
  - AI prompt generation now streams statistics and keeps only a bounded
    slow-frame heap (200k rows: 1.50 s -> 0.25 s; 1M-row projection ~8.3 s ->
    ~1.3 s).
  - Analysis validates one boundary sample instead of every frame (200k rows:
    0.44 s -> 0.09 s); diagnostics no longer repeats the full validation pass.
  - Derived normalized artifacts are streamed to disk instead of being
    materialized as a tuple, JSON string, and bytes copy (200k-row peak RSS
    532 MB -> 210 MB). The normalized JSON size itself remains a known limit.
  - Per-Run manifest locks prevent concurrent `put()`/`register_run()` writes
    from losing artifacts; an 8-thread regression is included. Artifact hash
    verification is cached per store instance by path/size/mtime.
  - History loading uses the catalog first, compares catalog/disk counts,
    skips corrupt or symlinked manifests with a visible skipped count, and no
    longer rebuilds the catalog on every app start.
  - GUI process enumeration and search filtering run off the Tk thread; worker
    polling reschedules in `finally`; a post-start UI error stops an already
    started collector in the background; analysis shows a slow warning after
    15 s; chart resize redraws are debounced.
  - CSV analysis can be saved as a Raw Run from the result screen or with
    `perflens analyze --save-run`, enabling Linux history and comparison.
  - Analysis JSON bounds persisted stutter candidates to 1,000 with omitted
    counts; history charts no longer materialize every point before
    downsampling.
  - Live/import CSV parsing can keep the valid prefix when PresentMon leaves a
    truncated final line; the strict default remains for direct API callers.
  - Added a Linux/Windows GitHub Actions test workflow, pytest to the Windows
    build requirements, and a version-consistency check across `pyproject.toml`,
    Inno Setup, and the build script. README now documents the opt-in ETL
    classifier, source-only CLI, `platform/` store, and Windows quality gates.
  - Licensing, Linux distribution channel, and TraceProcessing redistribution
    are recorded as human decisions in `ops/ESCALATION.md`.

- Validation: 659 tests passed with 2 skipped; `compileall`, Windows package
  consistency, and `git diff --check` passed.

- Added `docs/WINDOWS_REAL_TEST.md`: Windows file placement, source/installer
  test procedure, acceptance IDs W1–W15, evidence collection commands, and
  known limitations. Linked from README and `WINDOWS_SETUP.md`.

- Usability overhaul for the Windows/Linux desktop GUI. The first screen now
  explains the three-step flow, offers CSV analysis and a game-free sample, and
  shows a dedicated card instead of an empty process table on Linux. Results
  are scrollable and lead with the verdict, confidence, and deterministic
  "next steps", followed by explained metrics and a full-width frame-time chart.
  Added an in-app Japanese help window (F1), Windows DPI awareness, readable
  preset labels, translated process-candidate reasons, and Markdown report
  saving. See [`docs/MANUAL_JA.md`](docs/MANUAL_JA.md) and
  [`docs/images`](docs/images).

- Added `src/perflens/presentation.py`, a source-neutral view model shared by
  live sessions, imported PresentMon CSVs, and the bundled sample. It owns
  metric wording, confidence labels, bounded chart downsampling that preserves
  stutter points, recommendations, and Raw-free JSON/Markdown reports.

- Added `perflens analyze <csv>` / `perflens analyze --demo` with optional
  `--json` and `--markdown` outputs. Fixed CLI dispatch so `perflens gui` no
  longer constructs the Windows-only process provider before starting on Linux.

- Audit fixes:
  - An AI-prompt build or write failure now records a warning and keeps the
    completed session, CSV, analysis, and manifest instead of marking the Run
    failed (Issue #10 behavior).
  - History listing orders Runs by `started_at` descending before applying the
    limit, so newer Runs are not dropped when history exceeds the cap
    (Issue #11 symptom). The catalog query uses the same order.
  - Non-Windows default storage moved from a relative `sessions/` directory to
    `~/.local/share/PerfLens` (respecting `XDG_DATA_HOME`).
  - `WINDOWS_SETUP.md` now reflects the configured GitHub remote.

- Docs: user-first README, new `docs/MANUAL_JA.md`, UI screenshots, updated
  `docs/UI_DESIGN.md` and `docs/PROJECT_STATUS_JA.md`.

- Validation: 653 tests passed with 2 skipped; `compileall`, Windows package
  consistency, and `git diff --check` passed. GUI screenshots were rendered on
  Linux under Xvfb; Windows live capture was not re-run in this cycle.

- Independent review found no blocker. Fixed before commit: the Tk worker
  poller now reschedules in `finally` and reports dispatch errors; the selection
  page scrolls and window geometry is scaled/clamped for high DPI and small
  screens; CSV import is bounded to 256 MiB; Linux storage falls back to legacy
  `sessions/`/`platform/` directories; PageUp/PageDown scroll results; the
  offline card is Linux-only; UNDETERMINED and CSV-specific recommendations
  were added; file dialogs use the main window as parent; CLI exports protect
  the session root; and a missing AI prompt shows a clear status instead of a
  path. Full history paging (Issue #11), ISO-text catalog ordering, and Windows
  live-capture validation remain open.

- Recovered the P0 ETW investigation after the forced local-session restart.
  `master` remains aligned with `origin/master`; existing untracked evidence
  and active Codex/Blender SSH processes were preserved. A 13:02 UTC
  read-only Windows snapshot found WPR inactive and 40 loggers; only
  `WindowsUpdate_trace_log` disappeared since 12:29. The DWM-named logger and
  HWiNFO64 retained large session-wide loss counters with zero buffer-loss
  counts; this does not attribute provider/event loss. A 13:04 process check
  included the exact `PresentMon-x64.exe` name and found none. Windows itself
  remained booted since October 1. The identity-guarded STOP remains blocked
  before execution by Enterprise Code Integrity.

- Independently re-scanned the pinned observer CSV across all 71,694 Event 19
  rows. Retained DXGI `STATUS_NO_MEMORY` notices for event IDs 42/43 occur in
  DWM, RSX, and Standard session rows; no matching HWiNFO/PMService notice
  occurs in that bounded subset. All three sessions include the target
  PID/TID, so the result does not identify the initiating peer. Independent
  review verified the source hash, row layout, field mapping, and counts. The
  review also found that the one-way STOP runner checks current peer stability,
  not full equality with the October 7 peer set. Its plan and generated inputs
  now state that any successful result applies to test-time conditions and
  does not alone establish the October 7 cause. All 248 files in 50 local
  recovery manifests verify. After correcting for the three relative-path
  formats used by existing manifests, all 50 manifests and 248 references
  verified. The focused counterfactual suite passed 17 tests; core pytest
  passed 600 with 2 skipped, ETL pytest passed 34, and integrated pytest
  passed 634 with 2 skipped. Package consistency, compileall, and diff checks
  passed, and independent follow-up found no blocker, major, or minor issue.

- Reconciled a completed read-only Windows process-memory query after local
  artifact persistence failed. Its displayed result showed 19 `sshd.exe`
  processes totaling 319.3 MiB working set / 53.8 MiB private bytes at
  12:48:41 UTC. Raw stdout was not saved; the explicitly reconstructed summary
  is hash-verified and the query was not repeated. Because it ran over SSH, its
  server-side `sshd.exe` may be included; missing process rows prevent
  separating it. This snapshot does not explain the earlier 21 GiB report or
  identify the ETW failure cause. All 232 files referenced by 47 recovery
  manifests verify.

- Resumed P0 ETW recovery after the OS restart. A bounded read-only
  `Microsoft-Windows-Kernel-EventTracing/Admin` query returned no matching
  Event ID 19 for 12:23–12:40:17.5955327 UTC; the enabled circular channel had
  278 retained records. This does not imply that ETW loss stopped. A
  12:41:58Z read-only process/WPR check reported WPR inactive and the selected
  PresentMon, HWiNFO, AMD, and OpenSSH processes/services running; its raw
  output was not archived. A later read-only xperf query could not be saved
  because the local wrapper failed during output serialization, so those
  values were excluded and the query was not repeated. All 223 files
  referenced by 45 recovery manifests verify. Exact peer attribution remains
  unresolved; no ETW session was modified.

- Continued read-only ETW peer investigation. A 12:23 complete logger
  inventory found 41 sessions vs 42 at 12:06: RSXTraceSession and
  discord_game_perf were absent, WindowsUpdate_trace_log was new, and the
  other 40 logger names/IDs matched. DWM and HWiNFO still listed DXGI with
  zero buffer loss but rising session-wide event-loss totals; PMService stayed
  at zero. WPR was not recording. Three RSX/Discord PDH attempts comprised
  one malformed-path query and two identical invalid-data queries; none of
  their values was interpreted. All 201 files in 41 recovery manifests verify.
  Independent review found no blocker or major issue. No pre-existing target
  process, service, ETW, or policy state was modified; exact peer attribution
  remains unresolved.

- A fresh read-only ~12:29 Windows inventory found WPR inactive and the same
  41 ETW logger identities and provider/static settings as the 12:23 snapshot
  (a transient change-and-revert between snapshots cannot be ruled out).
  DWM and HWiNFO session-wide event-loss totals increased, with zero
  logged-buffer loss and all buffers free; no rate or provider attribution is
  inferred. Selected process
  categories/counts were stable; transient SSH query PIDs differed. All 207
  evidence files referenced by 42 local recovery manifests verify; new raw
  evidence remains local for independent review. No pre-existing target
  process or ETW state was modified.

- A read-only 12:35 PDH retry using the previously successful six counters
  succeeded. Consumer counts remain DWM=0, HWiNFO64=1, PMService=1; session-wide
  loss counters are 1,144,544,136 / 201,344,866 / 0. Consumer ownership and
  provider/event attribution remain unknown; no precise loss rate is inferred.
  All 213 files in 43 local recovery manifests verify by SHA-256.

- Continued read-only P0 ETW recovery. A five-session PDH query failed with
  `0xC0000BC6` and emitted mismatched header/row field counts, so its values
  are unassigned and retained as inconclusive. A separate validated six-counter
  read at 12:16:27 UTC reports DWM-named consumers=0 / Events Lost
  1,143,258,324, HWiNFO64=1 / 200,170,190, and PMService=1 / 0. The counters
  are session-wide and do not identify the process owning a consumer or the
  lost provider/event. All 173 files in 37 available recovery manifests verify.
  Independent Luna review found no blocker, major, or minor issue.
  No process, service, ETW session, provider, or policy changed; the approved
  identity-guarded STOP remains unperformed.

- Resumed P0 ETW peer attribution after local OS recovery. A fresh read-only
  Windows query found WPR inactive and no wpr.exe, xperf.exe, trace_gate.exe,
  or PresentMon-x64.exe process; the Intel PresentMon service, HWiNFO64, and
  13 sshd processes (including the query's own two-process SSH chain) remain
  present. A full logger inventory comparison shows the
  same 42 logger identities and selected configuration fields at 11:51 and
  12:06 UTC. DWM/RSX/HWiNFO64 share a broad DXGI level mask and rising
  session-wide loss counters, while a narrower independent Discord DXGI
  logger has no loss. This remains correlation only; the October 7 initiating
  peer is unproven and the approved single-logger STOP remains unissued.
  All 159 files covered by 35 available recovery manifests verify; no ETW
  session or Windows process was changed.

- Continued the ETW P0 recovery with a read-only Windows snapshot at 12:00 UTC.
  WPR remains inactive; DWM-named, RSX, HWiNFO64, and PMService logger-wide
  loss counters continue to rise without buffer-loss counts. The deltas remain
  aggregate, and their approximately 561-second rate window is based on
  wrapper timestamps rather than exact xperf read times. They do not identify
  the October 7 provider/event or initiating peer. Preserved a failed UTF-8
  output-decoding attempt separately from a successful byte-preserving retry;
  no Windows process or session changed.

- Reconciled the active ETW P0 after the local OS restart. `master` still
  matches `origin/master`, all 136 entries in 31 recovery manifests verify,
  and no P0 collector or analysis process resumed. A read-only Windows query
  found WPR inactive and DWM-named, RSX, HWiNFO64, and PMService loggers still
  present. Their session-wide loss counters increased at similar rates for
  DWM/RSX/HWiNFO64 over about 988–990 seconds, but provide no provider/event attribution.
  The one-logger counterfactual remains incomplete because Enterprise Code
  Integrity blocks the unsigned guard; no Windows process or session changed.

- Extended the read-only post-restart Windows inventory: the Intel
  `PresentMonSharedService` process has run since October 1 and the saved
  October 7 post-capture PDH sample shows one `PMService` realtime consumer,
  making Intel PresentMon a historically present peer without attributing the
  lost DXGI events to it. The AMD-signed Radeon Software `PresentMon-x64.exe`
  started on October 9, after the incident. In the earlier 11:34–11:37 UTC
  inventory, 13 `sshd.exe` processes had a combined 220.09 MiB working set and
  36.68 MiB private bytes. A separate 12:48:41.8915980Z snapshot later showed
  19 processes at 319.33 MiB working set / 53.77 MiB private. Neither
  point-in-time result explains the earlier 21 GiB figure's unverified timing,
  source, or metric. No process or ETW session was changed.

- After the local environment restart, rechecked the original October 7
  observer, Standard, and Independent ETL paths on Windows using read-only
  file metadata only. All three files remain present and their byte sizes and
  modification times match the saved original inventory. The ETL contents
  were not read or hashed, so this preserves the option for bounded follow-up
  analysis but does not add peer-attribution evidence. The first query attempt
  produced no output and is marked inconclusive; a separate encoded-command
  retry is the valid record.

- Confirmed the reproduced PresentMon live zero-row failure mechanism against
  Microsoft's ETW logging-mode documentation and the saved no-consumer control.
  A failed provider write in one enabled non-independent session can suppress
  the event in other non-independent sessions; the matched PresentMon A/B
  localizes loss before its callback. The synthetic control lost 141 events in
  both the failing and healthy Standard sessions, none in Independent, and
  delivered 16 events to both healthy sessions after the failing provider was
  disabled.
  This establishes cross-session failure propagation, not the initiating peer
  in the October 7 host capture. DWM/RSX/Standard all report losses and the
  timestamp order is System Time; unique peer attribution remains blocked
  until an approved signed identity-guard helper is available. Existing ETW
  sessions and policies were not changed. A hash-verified offline parse of
  the saved control's 282 Event 19 rows found Small first in all 141 adjacent
  pairs, but Small was also started first, so the order is confounded and does
  not independently identify a failing peer. Independent Luna review
  reproduced the counts and found a residual “ordering calibration” phrase;
  that wording has been corrected. No blocker or major finding remains.

- Reviewed Microsoft's `QueryAllTracesW`, `WNODE_HEADER`, and `ControlTraceW`
  documentation for a safer way to stop the approved historical ETW logger.
  Enumeration provides the current session handle and supports handle-addressed
  control, but Microsoft documents no atomic identity-conditional STOP or
  session-ID generation guarantee; the existing guard already uses the pinned
  handle. Independent Luna review confirms this route does not remove the
  check-to-STOP race. No Windows command, process, helper execution, policy, or
  ETW session was changed. Exact-peer attribution remains blocked pending an
  approved Enterprise-signed guard.

- After local OS recovery, a read-only Windows snapshot confirmed WPR was not
  recording and found no WPR/xperf/PresentMon CLI/trace_gate process. The
  DWM-named, HWiNFO, and PMService loggers remained present; RSXTraceSession
  was absent. Their cumulative session-wide Events Lost values were
  1,095,498,995 / 154,766,408 / 0 with buffers free and no buffer-loss count.
  This does not identify the source of the loss. All snapshot hashes verify,
  and no process, service, ETW session, provider, or policy was changed.

- Revalidated the active P0 investigation after the reported OS restart. The
  local execution environment restarted; the Windows host remained available
  and a fresh read-only snapshot again found WPR inactive, no PresentMon CLI,
  DWM/HWiNFO/PMService loggers present, and RSXTraceSession absent. DWM and
  HWiNFO cumulative session-wide loss rose by 386,134/386,116 between the
  10:25 and 10:44 UTC snapshots, while PMService stayed at zero. This remains
  correlation only. A bounded Resource-Exhaustion log query returned no
  matching records; a Japanese no-match response was mislabeled `query_error`
  by its English-only classifier. The saved raw result was preserved, and
  docs now state the limited conclusion. A 10:47 PDH sample reports DWM
  realtime consumer=0, HWiNFO=1, PMService=1, with near-equal DWM/HWiNFO loss
  increments; one process-memory snapshot found no `sshd.exe` near 21 GB.
  These current aggregate/point-in-time values do not attribute the historical
  failure. No ETW session/process/service was changed; product code and tests
  remain untouched.

- Continued recovery of the P0 ETW peer-attribution investigation using only
  already-saved event CSVs and source. The three target ETLs and the exact
  session source use System Time (`ClientContext=2` / `ClockType=0x2`), not
  QPC. One-to-one timestamp joins pair all 257 target DXGI 42/43 events with
  loss notices naming DWM, RSX, and Standard, with recorded timestamps in
  DWM→RSX→Standard order; a same-status owned-session control records its known
  failing sink first in 141/141 pairs. Independent review caught a generic
  tracerpt CSV row-layout shift: Event 19 omits the generic Type field, so the
  earlier summary mislabeled TID 2300 as PID. Re-parsing raw rows confirms
  target event ID and PID/TID 42724/2300 for 257/257 notices per ID in DWM,
  RSX, and Standard, uniquely joined with no ties. A separate follow-up parser
  validates the selected Event 19 provider GUID and refuses to overwrite its
  output. Independent review found no blocker or major issue. Recorded
  timestamps still order DWM→RSX→Standard. Event 19 has no unique source-event Activity ID. All three sessions report
  loss, and Microsoft warns System Time may be too coarse for high-rate
  ordering. DWM remains the earliest-notice lead, not a
  proven unique cause. A fresh read-only Windows snapshot found WPR inactive,
  DWM/HWiNFO/PMService present, and RSX absent; no ETW session was started,
  stopped, or changed; `xperf -loggers` only queried logger state. Product
  code and raw inputs remain unchanged; raw snapshots and the corrected local
  parser/output were not pushed. A read-only provider metadata query classifies
  Event 19 as `ETW_TASK_LOST_EVENT`; status `0xC0000017` is `STATUS_NO_MEMORY`,
  which narrows the failure class but does not identify the cause.
  Evidence is recorded in
  `ops/investigations/ETW-ATTRIBUTION-2026-10-07.md`.

- Recovered the active P0 ETW peer-attribution investigation after a local
  execution-environment restart. A read-only Windows WMI query confirmed the
  workstation last booted on October 1; WPR was not recording, and no existing
  ETW/vendor session or service was changed. A
  read-only snapshot found matching current DXGI masks and near-equal aggregate
  loss-counter growth in the DWM-named and HWiNFO64 loggers. This does not
  identify the provider/event or causal peer. The October 7 Event ID 4688 query
  returned `query_error`; the current audit policy was `No Auditing` at
  09:54 UTC and does not establish the historical setting. HWiNFO's process
  state during the failing capture remains unknown: the current process
  instance began on October 9, after the capture, and an earlier instance is
  still possible. P0 remains open.
  Evidence is recorded in `ops/investigations/ETW-RECOVERY-2026-10-09.md`.

- Added a bounded, read-only validator for Issue #12 Phase B results. It binds
  PresentMon/WPR quality records, Run and Artifact IDs, profile/CSV/ETL hashes,
  WPR lifecycle and measured loss state, and QPC-to-UTC capture windows.
  It cross-checks each sample QPC against elapsed/counter time, binds WPR
  identity and quality to Run status, and records a unique `capture_id` for
  every sampler invocation, including OFF. Reused capture/Run IDs are rejected;
  older schema-v2 records without a capture ID remain readable but partial and
  cannot count toward acceptance. Verified frame CSV data is cropped to the
  PDH window from the same SHA-256-verified byte snapshot used for analysis;
  skipped frame rows mark frame metrics partial and block frame comparisons,
  and reused WPR/ETL identities across C runs invalidate every affected run.
  Negative loss counters are invalid, and WPR lifecycle errors must agree
  between the quality Artifact and Run diagnostics. Incomplete or
  contradictory evidence retains reason-coded partial/unknown/invalid states.
  ETL hashing is bounded per Run (1 GiB by default, 16 GiB maximum), so total
  disk I/O scales with the number of submitted WPR runs. Short-lived
  WPR-controller and TraceProcessing process CPU remain unmeasured. A fresh
  independent review found no remaining blocker, major, or minor findings.
  Linux validation: root suite 600 passed / 2 skipped, ETL/CLI suite 34 passed,
  combined suite 634 passed / 2 skipped;
  Windows package consistency, `compileall`, `git diff --check`, and current
  Windows-host PowerShell syntax parsing passed. No real-game, WPR, or ETW
  capture was run; Phase B remains gated on the active P0 and explicit approval.

- Completed the approved Issue #12 Phase A benchmark preparation. The offline
  aggregator now reports p99.9 with the product percentile method and includes
  CPU Busy, GPU Busy, and GPU Wait metrics with source metadata; it emits
  per-metric paired telemetry deltas only when that metric's source column and
  unit match. Deltas remain descriptive and window alignment remains
  unverified. The run card balances three OFF / PresentMon-only /
  PresentMon+WPR repetitions, specifies stop/review gates, and excludes
  interrupted runs. Exact WPR-controller and TraceProcessing process CPU,
  game-time overhead, frame impact, and ETW loss remain unmeasured. Phase B is
  still gated by the unresolved P0, missing game parameters, and separate
  explicit approval. Linux validation: root suite 546 passed / 2 skipped,
  ETL/CLI suite 34 passed, combined suite 580 passed / 2 skipped; Windows
  package consistency, `compileall`, and `git diff --check` pass. No game,
  WPR capture, or ETW session operation was performed. Independent Luna review
  found no preparation blocker or major; WPR success/profile identity remain a
  manual pre-aggregation check.

- Reproduced and fixed the additional #17 review finding that product evidence
  gates could change a category while leaving the analyzer's confidence
  attached to the result. The DTO now keeps `confidence` as analyzer
  confidence and adds `product_confidence` for the final product category;
  unknown/withheld categories use unknown product confidence, fully supported
  categories retain analyzer confidence, and partially withheld mixed results
  or observed G with incomplete DPC input cap high product confidence at
  medium. The GUI labels these meanings separately. Product Artifact schema/
  producer advanced from v2 to v3, so v2 results are retained in history but
  reanalyzed; cache validation rejects missing quality rows and G when DPC is
  missing or empty. Regression coverage includes A/F, G, unknown, mixed,
  analyzer confidence, history reuse, old v2 artifacts, DTO positional
  compatibility, and GUI presentation. Final Linux validation: root suite 543
  passed / 2 skipped, ETL/CLI suite 34 passed, combined suite 577 passed / 2
  skipped (579 collected); package consistency, `compileall`, and diff checks
  pass. Independent Luna review found no blocker, major, or minor issue.
  Committed and pushed normally as
  `d761f0f68110df9fcb0c4a286de0c1a315c06d35`. Results are on [Issue
  #17](https://github.com/Parumezatizu/PerfLens/issues/17#issuecomment-6070329937)
  and [Issue #16](https://github.com/Parumezatizu/PerfLens/issues/16#issuecomment-6070332656).
  Both Issues remain open.

- Reproduced and fixed the two independent review findings on Issue #17. The
  shared ETL analyzer now records semantically rejected DPC/ISR fragments as
  incomplete input quality after legacy candidate classification, preserving
  the standalone CLI's five output hashes and categories. Product analysis
  withholds A/F when negative DPC evidence is incomplete, retains G only with
  surviving DPC evidence and system CPU context, and displays the global
  `input_quality_incomplete` limitation. Product ETL artifacts moved to schema
  and producer v2 so old derived results are not reused; old artifacts remain
  in the manifest and are replaced by a new analysis when reprocessed. Pytest
  defaults now collect `tests/` and `tools/wpr_etl/tests/`. Linux validation:
  root suite 537 passed / 2 skipped, ETL suite 34 passed, combined suite 571
  passed / 2 skipped (573 collected); Windows package consistency,
  `compileall`, and diff checks pass. Independent Luna review found no blocker
  or major issue. Code and regression tests are committed as
  `bb03837907a5f4e5e4a2192071f1feedacbd007f`, and pytest discovery/gate updates
  are in `c1205a5`. Results are recorded on [Issue #17](https://github.com/Parumezatizu/PerfLens/issues/17#issuecomment-6063389345)
  and [Issue #16](https://github.com/Parumezatizu/PerfLens/issues/16#issuecomment-6063391763).
  Both issues remain open; no game/WPR capture or ETW session intervention was
  performed.

- Continued approved Issue #17 after the separate #12 capture-overhead
  preparation. The CLI/product analyzer now uses private SQLite scratch for
  ready, schedule, and DPC/ISR event rows and streams DPC hitch seeds during
  clustering; the legacy detail-bearing `analyze()` API and existing product
  input limits remain intact. A dense 30,000-row DPC synthetic case reduced
  peak RSS by 49.87 MiB with identical hashes for all five outputs. The final
  reviewed code completed the bounded 175 MiB saved-Raw replay with 431
  candidates in 115.76 seconds wall, 115.68 seconds process CPU, and 419,532
  KiB peak RSS. Four CSVs matched the old saved outputs; the saved Markdown
  report uses an earlier format already superseded before this change. The
  report records one rejected invalid DPC fragment and states that paired
  PresentMon frame timing is unavailable. Independent review found and the
  implementation fixed a negative-relative-time clustering mismatch and
  strengthened DPC sort-order coverage; the Raw-level regression compares all
  five outputs byte-for-byte. Full suite: 536 passed, 2 skipped; package
  consistency, `compileall`, and diff checks pass. This offline work does not
  measure game-time WPR/ETW overhead; no real-game+WPR run or ETW session
  intervention was performed. Committed and pushed as
  `918c46587b80683fc0887994a0e48341ef4e4ac6`; results are recorded in
  [Issue #17](https://github.com/Parumezatizu/PerfLens/issues/17#issuecomment-6061962635).
  Issues #12, #16, and #17 remain approved and open; P0 work was not
  interrupted.

- Prepared the approved Phase A scope of GitHub Issue #12. Added a read-only
  Windows PDH sampler and an offline aggregator for measurement-off,
  PresentMon-only, and PresentMon+WPR runs. The audit distinguishes
  `wpr.exe` process time from provider/kernel/System/DPC/ISR CPU, and capture
  time from stop/flush and TraceProcessing. It reports per-logical-CPU
  saturation, paired core-equivalent thresholds, memory/Commit, session loss,
  and frame metrics only when their source and timing semantics are reviewed.
  Windows accepted the PowerShell syntax, repeated C# type registration, and
  PDH baseline/collection. A no-game/no-WPR 30-second one-second-plan sampler
  smoke produced 30 samples at 0.981313–1.014328-second intervals, covering
  30.011481 seconds; the offline aggregator accepted the JSON. The observer
  used 0.3125 CPU seconds over the window. This does not measure game or WPR
  overhead. No game+WPR run or live ETW query/change was performed;
  real-game CPU/frame-time/loss acceptance remains unmeasured and requires
  separate approval. The full suite passes (536 passed, 2 skipped), package
  consistency, `compileall`, and diff checks pass.

- Advanced approved GitHub Issue #17 with compact ready-event retention on the
  CLI/product path while retaining the legacy `Candidate.correlated_ready`
  details in the compatibility API. Added a reusable bounded synthetic
  profiler and tests that reject inputs above the existing 25,000-row and
  64-MiB expanded-data product limits. On a 30,000-ready-row synthetic case,
  compact peak RSS was 38,588,416 bytes versus 59,691,008 bytes through the
  compatibility API; all five outputs had identical hashes. The analyzer still
  retains row-proportional state. A capped 175-MiB saved Raw export run ended
  on its CPU-time limit at 56.329 seconds (peak RSS 853,056 KiB) without
  complete outputs, so large-export feasibility and equivalence remain
  unverified. Focused profiling/resource-boundary tests and the full suite pass
  (536 passed, 2 skipped); package consistency, `compileall`, and diff checks
  pass. See `docs/ETL_ANALYSIS_SCALING.md`; Issue #17 remains open.

- Advanced approved GitHub Issue #16 through Phase 2 alongside the active P0
  ETW investigation. The product now analyzes a bounded private snapshot of the
  TraceProcessing export, persists ETL classifications as a separate derived
  Artifact, reuses or safely rebuilds them in history, and shows bounded
  candidate/evidence/quality summaries for current and historical Runs. The
  existing extractor is guarded by ETL/output/resource/time limits, exact
  process cleanup, and private scratch cleanup. Optional ETL failure does not
  suppress the established frame-time result; confirmed loss is distinguished
  from unknown loss, history binds WPR quality to the selected ETL SHA-256, and
  the UI references the source ETL Artifact. Linux tests cover the product and
  adapter paths; the full suite passes 515 tests with 2 skipped. On Windows, a
  saved 16 MiB ETL completed
  extraction and product persistence, and history reused the result without
  starting the extractor. That Python-process fixture yielded no game-cause
  candidate and is not real-game acceptance. The old 175 MiB export from a
  10.97 GB ETL still failed under 6 GiB and 8 GiB address-space caps during
  `ready_threads` loading; large-export equivalence remains unverified, with no
  uncapped replay. Raw/CSV/legacy `analysis.json` contracts remain unchanged.
  Deep collection, redistribution/release, and existing ETW intervention
  remain outside authorization.

- Prepared and Windows-built a guarded one-session ETW counterfactual after
  explicit approval for the exact legacy logger. The first scheduled task
  stopped before the probe because its integrity-SID lookup was empty; the
  lookup now uses `whoami /groups`. Code Integrity events 3033/3077 then showed
  Enterprise signing policy blocking the unsigned native gate. No persistent
  policy was changed and no existing ETW session was stopped; the target remained listed
  in the latest read-only snapshot. Independent review led to exact matching of
  provider levels/keywords/masks and static logger configuration against the
  saved baseline, plus SHA-256 pins for both native helpers. A read-only check
  found the host's effective PowerShell policy is Restricted, so the task keeps
  a process-scoped ExecutionPolicy override to launch its local script without
  changing persistent policy; Code Integrity remains enforced. Added zero-event
  tracerpt schema handling and refusal/uncertain-stop result
  classification. Focused tests: 25 passed; full suite: 454 passed, 2 skipped;
  package validation, compileall, Windows MSVC build and PowerShell parsing
  pass. Read-only checks found signed Microsoft CLI tools do not expose the
  session GUID needed by the approved stop guard, and no usable local approved
  signer was found. The counterfactual remains blocked pending an approved
  signing path or explicit approval of a weaker, separately reviewed guard.

- Completed the first approved GitHub Issue E2E cycle for Issue #15. At receipt,
  all 15 open Issues and their comments were inspected; #15 was the only approved
  Issue, and #1–14 were reconciled without adopting them as new instructions.
  The existing P0 ETW task remains active. A read-only Windows peer snapshot
  keeps the legacy DWM-named logger as a strong lead, not a proven unique cause;
  no ETW session or service was changed. `AGENTS.md` explicitly limits polling
  to active Codex CLI cycles. Current auth and the pre-work clean tree were
  confirmed; credential invalidation and artificial Git-conflict injection
  were not performed. Documentation commit `bb9dd08` was normally pushed,
  reported on [Issue #15](https://github.com/Parumezatizu/PerfLens/issues/15),
  and the Issue was closed after verifying the result comment.

- Applied the approved GitHub Issue workflow from `175f33a` by fast-forwarding
  only the inspected `AGENTS.md` commit. At that earlier check, the authenticated
  `Parumezatizu` CLI found zero open Issues; the existing P0 task remained
  unchanged.


- Verified a diagnostic-only own-session periodic ETW FLUSH comparison on Windows
  in both orders:4 runs,210 strict rows each, zero loss/drops and normal cleanup.
  Callback median falls from1.22s to0.15s; hitch detection total1.74s to0.43–0.46s.
  Fixed diagnostic readiness/output-buffer errors, preserved failed attempts,
  and passed22 focused tests. Product and existing peer sessions are unchanged.

- Connected the existing master history to Private `Parumezatizu/PerfLens` and
  verified normal Push. Added reviewed secret/runtime/generated-file ignore
  boundaries and future commit/Push guidance. Preserved existing files/history.

- Added isolated same-run stage diagnostics and verified the main-owned Windows
  E2E: all11 checks,208 exact CSV/phase joins, zero ring/drop/PM loss and Raw
  byte identity. Preserved source/callback/completion/output long tails and
  separated actual incremental-build provenance from unused future helpers.
  Independent6.1-sol/medium review and5 diagnostic tests pass. Product binary
  and existing peers remain unchanged; unique flush cause is not claimed.

- Saved a reviewed candidate package stage with exact build/header provenance,
  preserved notices, extra dependency notices and a partial SPDX2.3 inventory.
  Hardened candidate SBOM coverage validation; main Linux schema and Windows
  deployed self-test pass all6 negative cases. Formal redistribution/OS/product
  integration gates remain open; bundled component/pins are unchanged.

- Repeated the original bundled live failure three times (zero CSV rows);
  the clean independent control returned504 rows and pre-stop loss0. Retained
  separate final loss values, existing-peer snapshot and executed harness.
  Hardened the future investigation runner against failed logger queries and
  interrupted child cleanup, with five failure-injection tests. Existing-peer
  intervention still awaits approval; product packaging remains unchanged.

- Prepared a bounded investigation-only counterfactual gate with exact name,
  GUID/handle, fresh realtime mode and zero-consumer checks. Windows self-test
  stopped only its newly created empty session after verifying mismatch
  refusal. Existing-peer intervention is not executed or authorized yet.

- Clarified that observed CPUStartQPC-to-detector latency includes the hitch
  frame itself. Reaggregated older stage timestamps: median573.1801 ms
  source-to-callback and0.041 ms CSV write; retained outliers and cross-run
  limitations. Same-run delivery/processing/pipe attribution remains open.

- Added PID-validated message-window graceful shutdown for the current
  Windows PresentMon child, with existing signal fallback. Main-agent
  headless tests confirmed clean child exit and logger removal; the live
  product repeat passed all11 checks with208 Raw/live rows. Independent
  review and all454 tests passed (2 skipped). Forced exit and parent crashes
  still require a separate recovery contract. Clean isolation and standard
  builds also replay the saved ETL to byte-identical269-row CSV. The original
  bundled executable passed the same normal headless stop and replay check.

- Linked the active DWM-named ETW logger to a saved prior PerfLens trial;
  supported counters report zero current realtime consumers. A new owned-
  child kill reproduced an orphan logger. Existing peers remain untouched;
  the prior interruption is unproven. Clean Release isolation restores
  509/506 CSV rows in both orders; a main-agent cloned product run passed
  all 11 checks with 206 live/Raw rows. Saved evidence and limitations;
  the bundled binary remains unchanged.

- Directly observed DXGI42/43 lost-write notifications (`0xC0000017`) with
  an independent Kernel-EventTracing event19 recorder. A simultaneous
  standard/independent file-only comparison yielded zero/257 target events
  per ID, with loss 2,282/0. An isolated nonconsumer realtime control reproduced
  that same failure status and its propagation to a healthy standard file
  session; the independent sink retained all 256 events and the standard sink
  recovered after disabling only the synthetic failing provider. Saved compact
  reports, counts and C++ investigation inputs. Original peer attribution
  remains open; existing DWM/RSX/vendor state and product binary are unchanged.

- Prevented ETW correlation from treating missing observations as
  counter-evidence unless the retained interval is explicitly complete, both
  WPR loss counters are verified zero, and normalization is complete. The
  current circular Memory profile now reports coverage as unknown and
  correlation as partial while retaining positive observations. Added tests
  for unknown retention, reported loss, and partial normalization.
- Fixed a stop-path failure where inability to save the intermediate
  `stopping` status could skip both PresentMon and WPR shutdown while marking
  the session inactive. The stop path now attempts owned collector cleanup
  before returning the persistence error; a regression test injects the status
  write failure and verifies both collectors stop.
- Reproduced a PresentMon live ETW session-mode A/B on Windows using matched
  instrumented v2.5.1 builds. Standard realtime mode accumulated 23,239 lost
  events and received no target DXGI 42/43 callbacks; adding
  `EVENT_TRACE_INDEPENDENT_SESSION_MODE` produced zero reported loss and 270
  CSV rows. A reverse-order repeat confirmed the result and aligned all 267
  target callbacks for each DXGI event ID 42/43 in IndependentSession mode;
  source-timestamp inter-event intervals in the live callbacks and independent
  ETL differed by at most 0.5 microseconds. In
  standard mode, the ETL contained 269 of each event while PresentMon received
  zero; its EventsLost counter rose from 3,962 to 29,845 by end of capture.
  This places the failure before PresentMon's callback and supports
  cross-session ETW interference, but does not identify the peer
  session/provider. A cloned PerfLens product-path E2E with the diagnostic
  binary passed 11 checks: 210 live/Raw rows, one candidate joined to its Raw
  row, WPR ETL extraction, and partial correlation with available CPU/disk
  evidence. The original packaged binary remains unchanged; read-only
  attribution and package verification remain in progress.
- Queried active DXGI provider registrations and session enable settings on
  Windows without changing ETW state. Three existing peer sessions each had
  DXGI enabled for 53 registered process instances plus one pre-enabled
  instance, across 37 executable image paths (plus the PID-0 placeholder).
  The session filters differ, and the query cannot identify event arrival,
  session creators, or provider-specific loss; AMD/Intel/DWM/RSX components
  and sessions remain untouched.
- Independently verified the PresentMon live logger-mode A/B source/build
  difference from the saved Windows build scripts, source hashes, binary
  hashes, and runtime logger reports. A later read-only snapshot found the
  Discord DXGI session running in IndependentSession mode with zero loss, while
  the DWM-named and AMD-associated RSX loggers had high aggregate loss. The
  AMD process explicitly names RSXTraceSession; the DWM session creator remains
  unknown. These counters do not identify a provider or causal peer, and no
  existing logger or vendor process was changed.
- A subsequent read-only ETW counter series found the DWM-named and RSX
  `EventsLost` totals rising by 349,779 and 349,737 over 77 seconds, with
  closely matched growth in three consecutive intervals. This is a lead for
  shared high-rate event traffic, not provider attribution. Logger thread IDs
  mapped to System PID 4 and did not reveal the session creators.
- Reprocessed the saved independent ETL and confirmed target DXGI events 42/43
  use `Level=0` (`LOG_ALWAYS`). The ETL-derived CSV renders `Keyword=0x2`, while
  raw callback records show `0x8000000000000002`; this representation difference
  is unexplained. Discord's level 4 alone does not exclude these events, though
  provider enablement does not prove event arrival. A corrected same-binary
  direct DXGI dual-sink repeat reproduced the session-mode difference while
  the DWM-named and RSX peers were verified active: standard mode saw no target
  42/43 in callback or same-session ETL and reported 1,892 session-wide lost
  events; IndependentSession recorded 238 of each in both streams with zero
  loss. Both peers' logger-wide loss counters rose during both runs at similar
  rates. An earlier `found=false` result was caused by a spacing-sensitive
  `xperf -loggers` parser and is invalid evidence about peer presence. Active
  overlap does not establish causation or identify which provider/event was
  lost. A later read-only 16-second sample found their loss counters rising by
  64,332 and 64,318, respectively, while both reported zero lost buffers;
  DWM displayed all 256 buffers free and no new buffers written. Discord
  remained at zero loss. AMD PresentMon was in Session 3 and Intel's service
  in Session 0, but the DWM logger creator remains unknown. Pinned upstream
  v2.5.1 source uses separate live ETW and offline ETL consumption paths and
  does not set IndependentSession. Existing sessions were left unchanged;
  attribution remains open.
- A read-only architecture review reproduced additional major gaps in ETL
  circular-buffer coverage/loss handling, QPC timestamp consistency across
  reanalysis, quality propagation into history/exports, and concurrent
  same-Run manifest writes. These are recorded as follow-up work; the review
  found no need for a full architectural rewrite.
- Built and ran the pinned PresentMon v2.5.1 Debug instrumentation on Windows.
  The direct cause of the controlled short-run zero-row output was the first
  `CompletePresent` synchronization marking all pending target Presents with
  PresentMon's internal reason 8 before CSV writing; that run had 314 target frames and zero ETW
  logger/ETL loss. A delayed-start run wrote 271 target rows, and an active-tail
  run wrote 475 rows including the injected ~267 ms hitch. The trigger's
  DxgKrnl event 273 was matched in PresentMon's callback and an independent ETL
  within 0.6 microseconds after clock fitting. This isolates the zero-row
  mechanism for these short controlled runs, not the high aggregate loss from
  older release captures or the trigger's delay. Existing DWM/RSX and vendor
  services were not stopped or changed; the packaged PresentMon and source
  were restored after testing. No PerfLens runtime code changed.

### Historical entries (status as of 2026-10-06)

- Added a plain-language Japanese project status and specification at
  `docs/PROJECT_STATUS_JA.md`, with links from the README and project records.
- Added one-process PresentMon stdout teeing, bounded live stutter-candidate
  detection, QPC/UTC clock validation, optional circular WPR Stutter Light
  capture, immutable ETL quality/provenance, and post-stop TraceProcessing
  normalization/correlation. Windows stderr decoding now retains PresentMon's
  reported ETW event-loss count and surfaces it in CLI/GUI completion warnings;
  successful scoped WPR stop retries are reported as success. A visible,
  rendered DXGI test workload verified real 60 Hz Presents and an injected
  hitch, but PresentMon 2.5.1 emitted no frame rows and reported ETW loss over
  direct and PerfLens-mediated runs; at that point WIN-001 remained open
  because no live candidate was emitted. The same Run's 16 MiB WPR ETL was extracted and
  normalized under a valid QPC/UTC fit; the extractor confirmed the ETL stayed
  unchanged, and a byte-identical normalization recheck matched the 12,399
  stored records. Correlation returned `no_candidates`. Stutter Light measured
  a 32 MiB logger buffer and zero WPR lost events/buffers. Added fail-closed WPR
  startup recovery with a durable owner record, PID plus creation FILETIME,
  exact-instance checks, and scoped stop; Windows abrupt-kill recovery and
  same-name foreign-session preservation passed. A crash before the successful
  start state is durable remains fail-closed. The local owner record is not
  independently attested by WPR, so strict protection from hostile same-user
  metadata forgery remains open.
  TraceProcessing packaging is opt-in pending redistribution review.
- Investigated WIN-001 with a bounded graphics ETL and sequential live
  PresentMon release comparison. The same ETL replayed to 269 rows in 2.4.1,
  2.5.1, and 2.6.0, while live stdout remained empty with ETW event-loss
  reports; the failure is somewhere in PresentMon's live ETW-to-output path,
  before PerfLens parsing, but collection/event delivery, frame reconstruction,
  and CSV/stdout output have not been isolated. A manual UAC probe confirmed a
  high-integrity child with the same user SID and Session 3. Separate fresh
  medium- and high-integrity PresentMon captures still produced zero rows
  (29,923 / 34,986 reported lost ETW events); the same-process recovery
  described by Issue #441 remains untested. Fixed the Windows-only harness's
  UTF-8 JSON decoding and bounded its console summary; no PerfLens runtime code
  changed.
- The manual interactive UAC probe did not reproduce Issue #441-style live
  output recovery: the before/after captures were separate processes and both
  emitted zero rows. Fixed the independent PowerShell 5.1 JSON aggregation bug
  with a shared UTF-8 reader and a Windows-only regression test; the saved
  child result now aggregates successfully. A read-only consumer attached to
  the AMD RSX session saw no graphics events, which does not establish what
  PresentMon itself received. Existing DWM/RSX sessions, AMD PresentMon, and
  Intel's service were left running; their aggregate event-loss counters do
  not prove causality. Staged a pinned v2.5.1 debug-source patch that records
  callback-to-CSV stages, host QPC, and one-second aggregate loss/buffer
  snapshots. Windows exposes only session-wide EventsLost, so provider/event
  attribution remains inferential against the independent ETL. At that point,
  native build tools were missing and the patch had not been compiled. See
  `ops/investigations/WIN-001-2026-10-06.md`.
- Added `tools/wpr_etl/`, a read-only Windows TraceProcessing CLI and repeatable
  Ubuntu ETW analyzer for WPA-compatible WPR traces. Analyzed the 2026-10-02
  Wuthering Waves capture into compressed raw exports, a 5 ms normalized
  timeline, candidate/cause CSVs, and a report under ignored
  `artifacts/wpr_etl/`; the trace did not include PresentMon frame intervals.
- Added symmetric `--exclude-edge-seconds` analysis using ETL time zero and the
  last valid event, and ignored the capture's malformed negative DPC fragment
  while retaining its valid fragments. The 10-second edge-trimmed view contains
  417 candidates versus 431 in the full export, commit `30845ac`.
- Added `--require-cpu-bin-context` to intersect the analysis with system CPU
  bins meeting the 80% coverage threshold and require complete ±250 ms context.
  Re-evaluation retained 412 candidates over 117.970 seconds of candidate-start
  exposure (209.545/min); five unknown tail candidates were excluded. Candidate
  rates use the same eligible exposure in the Markdown report and cause CSV,
  commit `b08c37e`.
- Added the platform vision and the Collection → Raw Storage → Normalization
  → Analysis → Comparison → Visualization → Automation pipeline.
- Added persistent operations records under `ops/` for state, backlog,
  blockers, escalation, and autonomous work order.
- Added quality and performance gate documents under `docs/`.
- Recorded the source-neutral domain, local-first storage, technology, timebase,
  remote boundary, and deterministic-AI decisions.
- Added additive source-neutral domain models, pipeline ports, legacy mappings,
  validation, and contract tests in commit `19dddd4`.
- Added immutable filesystem ArtifactStore and versioned Run manifest with
  raw-byte SHA-256/size revalidation in commit `f14799c`.
- Added a disposable SQLite metadata catalog for Run/Artifact/Environment/
  Machine search and rebuild, with schema rejection, transactional updates,
  and no raw bytes in the database in commit `ba22abd`.
- Added immutable versioned metric definitions and a source-neutral
  `NormalizedDataset` → `AnalysisReport` engine with evidence-backed derived
  metrics, stutter events, and explicit missing-quality limitations in commit
  `1e567a2`.
- Added a PresentMon stream normalizer that maps Raw Artifacts to canonical
  Samples, provenance, grouped quality flags, and a bounded normalization
  quality Event without rewriting raw bytes in commit `8d1e97c`.
- Added a read-only reanalysis service that loads Run manifests, validates
  Environment and evidence provenance, and connects normalization to the
  deterministic AnalysisReport without writing Raw Storage in commit
  `1489651`.
- Added a read-only v0 SessionStore importer that copies known legacy files
  into immutable Run/Artifact storage, preserves the source, validates PID and
  status identity, detects source changes, and prevents partial target imports
  in commit `bbaeffe`.
- Added deterministic versioned `normalized` and `analysis` JSON Derived
  Artifacts with complete provenance, Run-scoped content IDs, idempotent
  persistence, and derived-only rollback in commit `3b28d03`.
- Connected completed capture sessions to Run/Raw/Normalized/Analysis Artifact
  persistence in GUI and CLI, with a configurable CLI platform root and
  failure warnings that preserve the v0 result, in commit `6dfce0e`.
- Added a Raw-independent same-machine A/B comparison read model with
  snapshot compatibility checks, explicit missing/definition warnings,
  delta/relative-delta values, and evidence retention in commit `aab6b42`.
- Added validated source-neutral session-browser and frame-time read models
  with quality/stutter provenance, deterministic decimation, and no CSV or
  Collector access in commit `9bc21fc`.
- Added a post-capture Tkinter frame-time chart that consumes the bounded read
  model, keeps capture-time UI quiet, and falls back to the existing v0 result
  when optional platform/view work fails in commit `b4ab9d6`.
- Added a manifest-backed local history browser that displays Run metadata
  without reading Raw/CSV data and closes before a new capture in commits
  `9218181` and `7028d37`.
- Added worker-backed historical Run reanalysis with the shared frame-time
  view, UI-thread-only Canvas updates, and request-token protection against
  stale results in commit `3973d90`.
- Added a two-Run history comparison workflow in commit `7a8e8c6`: one worker
  reanalyzes both selected Runs, the deterministic Comparison Engine produces a
  validated `ComparisonView`, and the UI renders Baseline/Target values,
  deltas, definitions, and compatibility warnings without parsing CSV or
  opening Raw Storage in the UI. Ordered pair/token checks discard stale
  results.
- Added manifest-only history filters in commit `36fa1a7`: case-insensitive
  application matching, exact Run-state matching, inclusive timezone-aware
  start-date bounds, deterministic ordering, and request invalidation. Invalid
  date input clears the visible list instead of showing stale rows.
- Added read-only local automation in commit `326389b`: named GUI/CLI
  CapturePresets, bounded Raw-free JSON export, deterministic threshold rules,
  atomic writes, and Platform-root protection. Rules report missing metrics as
  `unavailable` and cannot execute external actions.
- Added completed-result GUI summary export in commit `1950946`: the UI reuses
  the already-produced deterministic reanalysis, writes a bounded Raw-free
  JSON summary atomically, and protects Platform/session storage roots. The
  action is disabled when the optional Platform bridge is unavailable.
- Added history comparison JSON export in commit `49fb5ad`: the comparison
  window exports validated metric definitions, deltas, evidence IDs, and
  warnings without reopening Raw Storage; stale and failed comparison results
  cannot be saved.
- Added historical single-Run JSON export in commit `e208324`: the history
  worker carries its existing immutable ReanalysisResult to the GUI, and the
  export action is enabled only for the current successful selection. No Raw
  reread or second analysis pass is performed.
- Added historical single-Run AI handoff in commit `cffbca8`: the GUI copies a
  deterministic, bounded prompt from the retained ReanalysisResult without
  reopening Raw Storage. Persisted metadata is path-redacted and Markdown-fence
  safe, while the fixed response format keeps observation separate from
  hypotheses.
- Added historical AI prompt file export in commit `6ba6ddf`: the GUI saves
  the same retained-result prompt as bounded UTF-8 Markdown/text using atomic
  replacement, symlink rejection, and Platform/Session root protection.
- Added current completed-result AI prompt file export in commit `d0f982e`:
  the GUI saves the durable session prompt without reopening Raw/CSV and
  protects the current session directory in addition to Platform/Session roots.
- Added catalog-backed history metadata in commit `0195673`: the first browser
  load rebuilds SQLite from validated manifests, later loads reconstruct
  metadata-only RunManifest projections, and catalog failures fall back to the
  filesystem source of truth. Raw bytes and CSV remain outside the catalog.
- Added the reproducible CSV-path benchmark in commit `acef3e7`: deterministic
  PresentMon-compatible synthetic input, separate CSV-read/analysis timings,
  strict bounded JSON, explicit `tracemalloc` scope, and regression tests for
  determinism and safe `--output` reporting. The local 100k/1M reference
  numbers are documented as environment-dependent baselines, not release
  guarantees.
- Profiled the CSV path for `PERF-002`: an untraced 100k-row run measured about
  0.997 s for CSV read and 0.202 s for analysis, and the documented first
  optimization boundary is limited to internal row-processing mechanics. No
  production behavior changed; the profile procedure and boundary are recorded
  in commit `b3f12ee`. Windows capture and packaging verification remain
  external gates.
- Added UI state/visual design documentation and a non-character generated
  background candidate; it is not loaded at runtime yet.
- Local performance investigation is complete. The next acceptance tasks are
  the blocked Windows real-capture and installer verification.
