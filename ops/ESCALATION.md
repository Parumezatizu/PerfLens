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
