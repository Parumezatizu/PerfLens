# PerfLens Roadmap

## v0.1 — data foundation

- Normalize PresentMon-like CSV files.
- Read provisional JSON and `key=value` status files safely.
- Calculate frame-time and basic telemetry summaries.

## v0.2 — one-tool post-capture workflow

- Enumerate Windows processes and rank likely game candidates.
- Let the user select a process and revalidate its identity.
- Start and stop the bundled PresentMon standalone CLI.
- Save the raw CSV and session metadata without manual file preparation.
- Analyze the CSV after stop and explain bottleneck evidence and limitations.
- Generate a privacy-conscious, fixed-format AI analysis prompt for manual
  copy/paste to the user's preferred AI.
- Provide a usable CLI during core development and a simple desktop flow before
  public packaging.
- Verify the exact PresentMon asset, licenses, notices, hashes, dependencies,
  and clean-machine behavior.

## v0.3 — packaging and richer evidence

- Produce a Windows x64 portable package or installer containing PresentMon.
- Bind the collector to the PerfLens lifetime on Windows (for example with a
  Job Object) so an abnormal PerfLens exit cannot leave PresentMon orphaned.
- Add session browsing and graph views.
- Add sampled hardware telemetry where it can be collected reliably without
  requiring another user-installed tool.
- Stream or otherwise bound very large CSV imports without changing the raw CSV
  source-of-truth contract.
- Add a tested upgrade path for the bundled collector.

## v0.4+ — optional advanced collector

- Evaluate PresentMon Service/SDK for richer telemetry and longer-running
  collection.
- Keep it behind the `CaptureBackend` boundary; it must not regress the simple
  standalone CLI workflow.
- Re-audit all redistributed files and third-party notices before release.

## Explicitly out of scope for the first workflow

- Live overlay or live diagnosis.
- Automatic graphics-setting changes.
- Cloud upload or account management.
- Anti-cheat bypasses or DLL injection.
