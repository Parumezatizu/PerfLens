# Escalation Rules

Continue autonomously when the change is reversible, local, covered by the
architecture, and does not alter a user-facing contract unexpectedly.

Ask the human when a decision would materially change product direction or
create an irreversible commitment, including:

- replacing the current language, desktop UI, or collector strategy;
- changing raw-artifact retention or deleting/rewriting user data;
- selecting a mandatory server, account, cloud upload, or remote telemetry;
- changing public JSON/API compatibility or metric definitions for old Runs;
- licensing, redistribution, privacy, or anti-cheat questions that evidence
  cannot settle;
- release/publishing/external communication actions;
- missing real hardware or Windows evidence that cannot be safely simulated.

Before escalating, complete the repository investigation and present concrete
options, evidence, affected files, and a recommended choice. Do not escalate
for routine implementation details already covered by `docs/DECISIONS.md`.

## Pending human decisions (2026-11-16 audit; resolved 2026-11-17)

- **Project license — RESOLVED (2026-11-17).** Human decision: MIT with
  copyright holder "parumezatizu". Implemented: `LICENSE` added,
  `packaging/installer/PerfLens.iss` `LicenseFile` now points at the project
  LICENSE (no longer PresentMon's MIT), `AppPublisher`/`AppCopyright` set,
  and the version/license/copyright are shown in the GUI help, CLI
  `--version`, and the SBOM. Validators keep pyproject, `__version__`, the
  Inno Setup script, and the build script in sync.
- **TraceProcessing redistribution — RESOLVED (2026-11-17): do not bundle.**
  The extractor stays an opt-in developer build; releases ship PresentMon
  measurement only. The unmet EULA conditions (own protective EULA, own
  copyright notice, Microsoft indemnification) do not apply while the
  extractor is not distributed. Never distribute the extractor standalone.
- **WPT native DLL written confirmation — DEFERRED by human decision
  (2026-11-17): revisit only when a release actually needs to distribute the
  extractor.** With the extractor not bundled, `perf*.dll` files are not
  part of any distribution.
- **Linux distribution channel.** The README now documents source
  installation only. Publishing a wheel/AppImage/.deb (and whether the
  private repository is made public) remains an external release decision.
