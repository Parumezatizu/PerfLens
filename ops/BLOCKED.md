# Blocked Work

No core implementation task is currently blocked.

The following external verification items are open but do not block local
domain design:

- `B-001` Windows real-game capture and `PERFLENS_REAL_CSV` acceptance test
  require the user's Windows environment and a captured CSV.
- `B-002` executable installer, clean-machine install/uninstall, Authenticode,
  DLL dependency, and SBOM checks require Windows build tools.
- `B-003` HWiNFO/ETW integration requires a selected source format, license
  review, and representative data.

Move an item here only with the exact external dependency and the next
unblocking action. Remove it when evidence is available.
