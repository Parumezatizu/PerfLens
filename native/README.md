# Native Qt 6 P0 spike (RUNTIME-001 / ADR-047)

Minimal C++20/Qt 6 host that loads the existing `qml/` shell with generated
stub bridges. This is a feasibility spike, not the product yet: analysis,
collection, storage and bridge logic still live in Python (`src/perflens`).

## Linux

```bash
cmake -S native -B native/build -DCMAKE_PREFIX_PATH=~/Qt/6.10.3/gcc_64
cmake --build native/build
./native/build/perflens-spike ../qml
```

## Windows (LLVM-MinGW toolchain)

Prerequisites: Qt 6.10.3 `llvm-mingw_64`, LLVM-MinGW, CMake and Ninja, and a
Python 3.12+ interpreter for `generate_stubs.py`. A typical invocation:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File native\build_windows.ps1 `
  -QtDir "$env:USERPROFILE\Qt\6.10.3\llvm-mingw_64" `
  -MingwBin "$env:USERPROFILE\Tools\Tools\llvm-mingw2217_64\bin" `
  -Python ".\.venv\Scripts\python.exe"
```

The script:

1. regenerates `native/stubs_generated.h`;
2. configures/builds with CMake + Ninja into `native/build-win/`;
3. runs `windeployqt --qmldir qml` into `native/deploy/` (with Qt's `bin` and
   LLVM-MinGW's `bin` on `PATH`), copies the application `qml/*.qml` files
   into `deploy/qml/`, and adds the offscreen platform plugin;
4. runs a clean-`PATH` standalone smoke with `SPIKE_EXIT_EARLY=1` and checks
   `loaded=1`.

The executable defaults to `<exe directory>/qml`, so `native\deploy\perflens-spike.exe`
works standalone from any working directory. For the interactive shell run it
without arguments; the spike exits after about two seconds and prints
`loaded=... startup_ms=... issues=...`.

### P0 Windows standalone result (2026-12-20)

- `windeployqt` with the proper Qt + LLVM-MinGW `PATH` succeeds; the earlier
  hand-copied deploy failed because it omitted required Qt Quick runtime
  modules (for example `Qt6QuickControls2.dll`, `Qt6QuickLayouts.dll`,
  `QtQuickTemplates2`/`Dialogs` and `libc++.dll`), not because of a Windows
  plugin-trust block.
- Deployed bundle: **101.6 MiB** vs 162.5 MiB PyInstaller onedir.
- Standalone clean-`PATH` smoke (`QT_QPA_PLATFORM=offscreen`,
  `SPIKE_EXIT_EARLY=1`): `loaded=1`, warm `startup_ms` 261–271 ms.
- Interactive desktop launch: `loaded=1 startup_ms=438`, 458 expected
  stub-QML warnings (`native/spike-qml-issues.txt` checklist for P4).

Remaining P1+ work: replace the stub bridges with the real read-only pipeline,
then collection/storage/ETW/WPR ports and MSVC-based shipping packaging.
