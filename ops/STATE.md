# PerfLens State

Updated: 2026-12-22

Older checkpoints are preserved in [v0.3.0](https://github.com/Parumezatizu/PerfLens/blob/v0.3.0/ops/STATE.md).
The Windows UI remains pocket. Tk is the source fallback. Removed duplicate
UI snapshots and the unused background. See README for GUI extras.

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
