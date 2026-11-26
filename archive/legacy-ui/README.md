# Legacy UI archive (one step before deletion)

This folder keeps the UI implementations that were replaced by the B
(command-palette) Qt Quick shell. Nothing here is loaded by the application
at runtime.

- `qml/` — the previous pocket Qt Quick shell (Pocket.qml and its pages,
  components and tab bar). Removed from `qml/` when B became the pocket UI.
- `tests/` — the pocket visual tests that targeted the archived QML. They are
  kept for reference and are outside the pytest `testpaths`.
- `tk-dpg/` — snapshots of the Tk (`gui.py`) and Dear PyGui (`dpg_*.py`)
  front ends. The live copies remain in `src/perflens` for now because they
  are still the PySide6-free fallback and the packaged Windows UI; they can be
  deleted together with their tests once the PySide6 packaging lands.

If the B shell has been accepted on Windows and the package ships PySide6,
delete this folder and the live Tk/DPG modules in one change.
