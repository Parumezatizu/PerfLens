# Quality Gates

Every implementation task follows the gates below. Documentation-only tasks
run the applicable documentation and repository gates; they do not claim code
behavior that was not tested.

## Required before commit

1. Read `docs/VISION.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, and
   `ops/STATE.md`.
2. Select one executable task from `ops/BACKLOG.md` and record its status.
3. Inspect the existing implementation and tests before editing.
4. Run the smallest relevant tests, then the full suite for code changes.
5. Run `git diff --check` and inspect the final diff for unrelated changes.
6. Use an independent Luna review for non-trivial implementation changes.
7. Update `ops/STATE.md`, `ops/BACKLOG.md`, and `CHANGELOG.md` before commit.

## Code gates

From the repository root:

```bash
# Report each regression suite's pass/skip counts separately.
.venv/bin/python -m pytest -q tests
.venv/bin/python -m pytest -q tools/wpr_etl/tests
# The default full-suite command collects both directories above.
.venv/bin/python -m pytest -q
.venv/bin/python packaging/validate_windows_package.py
.venv/bin/python -m compileall -q src
git diff --check
```

The `testpaths` setting in `pyproject.toml` includes both `tests/` and
`tools/wpr_etl/tests/`. Keep the default full-suite command in routine quality
gates so ETL analyzer and CLI regressions cannot be silently omitted.

Windows equivalents:

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe packaging\validate_windows_package.py
.venv\Scripts\python.exe -m compileall -q src
git diff --check
```

On Windows, also run the documented PyInstaller/Inno Setup build when the
change touches packaging. A Linux pass never counts as a Windows smoke test.

## Data and analysis gates

- Raw artifacts remain byte-for-byte available and are never overwritten by
  re-analysis.
- Collector-specific names do not enter Analysis Engine contracts.
- Units, timebase, provenance, quality, and version are explicit.
- Deterministic results are finite, reproducible, and tested with missing and
  abnormal values.
- Comparison refuses incompatible definitions instead of silently mixing them.
- AI exports are bounded, redacted where required, and do not upload data.

## Release gates

Release claims require Windows executable/installer compilation, clean-machine
installation and uninstall, PresentMon signature/DLL checks, exact hashes,
third-party notices, and SBOM review. These are separate from Linux unit-test
success and remain open until performed.
