# Legacy UI archive (one step before deletion)

This folder keeps the UI implementations that were replaced by the B
(command-palette) Qt Quick shell. Nothing here is loaded by the application
at runtime.

- `qml/` — the previous pocket Qt Quick shell (Pocket.qml and its pages,
  components and tab bar). Removed from `qml/` when B became the pocket UI.
- `tests/` — the pocket visual tests that targeted the archived QML. They are
  kept for reference and are outside the pytest `testpaths`.
Tk and Dear PyGui snapshots remain available under tk-dpg/ in tag v0.3.0.
Maintain only src/perflens for the Tk fallback and optional Dear PyGui UI.
Windows installers use qml/PerfLens.qml (pocket).
