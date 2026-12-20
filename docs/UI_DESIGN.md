# PerfLens UI — desktop workbench

The B shell was rebuilt from a centered-card layout into a desktop
workbench for frame-time analysis. The goal is information density and a
clear hierarchy, not a marketing page.

## Layout

```
┌──────────────┬──────────────────────────────────────────────┐
│ nav rail 208 │ top bar 52 (title · target · method · state) │
│              ├──────────────────────────────────────────────┤
│ 計測          │ content                                      │
│ 結果          │   select: process table | context inspector  │
│ 設定          │   results: report       | context inspector  │
│              │   settings: section rail| form               │
│ status / ver ├──────────────────────────────────────────────┤
│              │ status bar 28 (hotkeys · samples)            │
└──────────────┴──────────────────────────────────────────────┘
```

- The rail collapses entirely during measurement; the measure screen is
  full-window.
- `F11` and the top-bar **全画面** action toggle real full-screen. The
  window geometry is explicitly bound to `Screen.width/height` while
  full-screen, so the content fills the display instead of keeping the
  windowed size. The selected screen uses the whole content area (no
  max-width card).
- Minimum window 960×600; default is clamped and centered on the current
  monitor (multi-monitor safe).

## Tokens

| Token | Value |
| --- | --- |
| spacing | 8 / 12 / 16 / 24 |
| radius | 4 px (controls/panels), 6 px max |
| brand | flat oscilloscope mark (ring + frame-time trace), no letter tile |
| body font | Yu Gothic UI on Windows, Noto Sans CJK JP elsewhere |
| numeric font | Consolas / DejaVu Sans Mono |
| accent | red (default; selectable accents include teal/blue/indigo/purple/orange/rose), used for the active nav bar, primary action, chart line |
| severity | error red, warning amber, muted sub for info |
| borders | 1 px, one surface level; no card-inside-card |

## Capture method

PresentMon (ETW) stays the leading, most reliable capture path; RTSS is
presented everywhere (settings description, inspector, measure note,
anti-cheat hint) as the **lower-reliability fallback** that reads frame
times only. The persisted modes are **自動 / PresentMon / RTSS**:

- 自動: always PresentMon (2026-12-03 user decision). Auto never silently
  switches to RTSS. A non-elevated session shows the administrator warning
  and the restart-as-administrator action; when a capture fails (anti-cheat
  blocks ETW), the error hint points at the manual RTSS switch.
- PresentMon: explicit; CPU/GPU busy available when ETW is permitted.
- RTSS: explicit only; frame times only; requires RTSS OSD. The settings
  description and RTSS guidance state the lower reliability.

RTSS is a free external tool (bundled with MSI Afterburner). It is not
redistributed in the PerfLens package; the inspector/settings show a
download-page action or a "start RTSS" action when installed.

## Selection

- Toolbar: process search, refresh, count.
- Table columns: display name, executable, PID. Rows are 38 px with a
  selected accent bar and hover state; double-click starts the capture.
- Search filters rows by display name or executable.
- CSV: a visible button in the inspector plus drag-and-drop on the page.
- Inspector (right):
  - selected name, executable and PID;
  - capture method (PresentMon / RTSS), preset (default WPR diagnostics),
    frame generation, edge trim; the selected preset's impact (measured
    data, Windows/admin requirements, extra load/disk use) is shown below
    the selector;
  - primary **計測を開始** pinned at the bottom, hotkey hint, CSV, sample,
    settings.
- Capture failures, missing administrator rights and missing RTSS are shown
  in the inspector with an actionable message; the admin error can restart
  elevated.

## Results

Order of information:

1. session line: verdict, summary, confidence, source/duration/samples in
   the inspector;
2. KPI strip: average FPS, 1% Low, 95% frame time, stutter count (4 columns
   on wide windows, 2×2 under ~760 px of report width);
3. frame-time chart: axes with **ms** and **s** units, 4 horizontal and 4
   vertical grid lines, spike dots, hover crosshair/tooltip, mouse-wheel
   zoom (double-click resets);
4. bottleneck analysis: verdict, evidence list, limitations, next actions;
5. session details and environment findings in the inspector;
6. save Run, copy AI prompt, measure again, settings.

Environment findings are flat rows (severity dot, title, detail,
recommendation), not nested cards. RTSS results state explicitly that
CPU/GPU busy time is unavailable and that RTSS is the lower-reliability
fallback: the method limitation is a real entry in the limitations list
(「計測方法がRTSSのため…」), not only a small note.

Stopping a capture never blocks the GUI thread: CSV writing, analysis,
environment collection and result loading run on worker threads, and the
hover crosshair is a lightweight overlay item instead of a full Canvas
repaint per mouse move.

Loading states show `BSpinner` (a rotating arc drawn once on a Canvas and
spun by a cheap item rotation): the results screen overlays 解析中… on the
page while `results.busy`, and the measure screen swaps the stop button for
a spinner + message while a capture starts or stops. `PERFLENS_REDUCED_
MOTION=1` keeps the arc static.

## Settings

Section rail (表示 / 計測 / ホットキー / データ) plus dense rows:

- display: language, accent, background;
- capture: PresentMon/RTSS method, preset, frame generation, edge trim,
  auto-open;
- hotkeys: edit start hotkey, enable/disable start and stop;
- data: storage location, version, reset, back to measure.

## Measurement

Full-window dark surface: target and method at top-left, elapsed timer as
the only large object, notes for edge trimming/RTSS, one stop action, and
the stop hotkey hint. The navigation rail and status bar are hidden.

## Screenshots

- `artifacts/ui-redesign-20261128/select-1280.png`
- `artifacts/ui-redesign-20261128/results-1280.png`
- `artifacts/ui-redesign-20261128/results-960.png` (2×2 KPI)
- `artifacts/ui-redesign-20261128/results-1707.png` (fullscreen)
- `artifacts/ui-redesign-20261128/settings-1280.png`
- `artifacts/ui-redesign-20261128/measure-1280.png`
- `artifacts/ui-redesign-20261128/windows-packaged.png`

## Known limits

- Application icons are not available from the process provider, so the
  table shows names/executables/PIDs only.
- CPU/GPU busy time is PresentMon-only. RTSS provides frame times only and
  stays the lower-reliability fallback; PresentMon (ETW) remains the
  leading capture candidate.
- The chart tooltip and zoom operate on the downsampled `results.xs/ys`
  series that the bridge already exposes.
