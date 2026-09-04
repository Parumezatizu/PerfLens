# Architecture Decisions

## ADR-001: post-capture analysis

PerfLens collects while the game runs and parses the resulting CSV only after
the user stops. This keeps the capture path small and predictable and matches
the product goal of user-controlled measurement duration.

## ADR-002: bundled PresentMon standalone CLI first

The shipped PerfLens package will contain a verified PresentMon standalone CLI;
users will not install PresentMon separately. The CLI is selected before the
Service/SDK because it maps directly to the existing CSV reader and avoids
service registration, IPC, and API-DLL compatibility work.

The current development component is the PresentMon v2.5.1 x64 CLI. It is not
selected by an unverified `latest` lookup. The checked-in manifest records its
upstream tag, commit, architecture, URL, and SHA-256; the release process must
also record the SBOM and Windows verification results.

## ADR-003: explainable game candidates

Windows process metadata cannot prove that a process is a game. PerfLens ranks
visible, foreground, user-application candidates and shows the reasons. A
low-confidence/all-process fallback remains available so a legitimate game is
not silently hidden.

## ADR-004: raw CSV remains authoritative

The capture CSV is retained even when analysis fails. Derived JSON can be
regenerated as analysis rules improve, without measuring the game again.

## ADR-005: no guessed hardware facts

When telemetry is missing or only supports a weaker frame-pipeline inference,
the report says so and lowers confidence. It does not invent total CPU/GPU
utilization, temperature, power, or a hardware-part diagnosis.

## ADR-006: manual AI handoff for detailed interpretation

PerfLens performs a small deterministic diagnosis locally so a user can see a
minimum useful result without an external service. Detailed interpretation is
exported as `ai_analysis_prompt.md` for the user's preferred AI. The prompt
contains a fixed response format, measured facts, bounded statistical detail,
data-quality limitations, and instructions to separate observations from
hypotheses. The session status is included through the existing safe reader,
subject to a bounded status-file and prompt size. PerfLens does not upload
captures or require an AI API key.
