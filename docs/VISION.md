# PerfLens Vision

PerfLens is a PC performance analysis platform for understanding why a game
feels slow, unstable, or inconsistent. The user should be able to select a
process, measure for a chosen period, stop, and receive an evidence-based
explanation without installing a separate collector or preparing a CSV.

The platform pipeline is:

```text
Collection -> Raw Storage -> Normalization -> Analysis
           -> Comparison -> Visualization -> Automation
```

PresentMon is the first collector. HWiNFO, ETW, hardware telemetry, and Linux
sources must be able to join later through collector and normalizer adapters.
Source-specific formats end at normalization; analysis operates on canonical
metrics, units, timestamps, provenance, and quality flags.

The raw measurement is never replaced by a derived result. Analysis, charts,
comparisons, reports, and AI handoffs can be regenerated from raw artifacts
plus versioned code and configuration.

PerfLens is local-first. Windows collection and a future Linux analysis,
storage, or Web UI service are optional deployment boundaries, not mandatory
runtime dependencies for the desktop product.

AI is an interpretation layer over deterministic Analysis Engine output. It
may explain evidence, uncertainty, and possible next checks; it does not
invent measurements or replace deterministic metrics.

## Core concepts

`Run`, `Environment`, `Machine`, `Sample`, `Event`, `Artifact`, and
`Derived Metric` are the long-lived domain vocabulary. A Run is one
user-controlled measurement. An Artifact is an immutable source or derived
file. A Sample and Event are source-neutral observations. A Derived Metric is
a versioned result with evidence and confidence.

## Product boundaries

The first releases preserve Raw capture and reliable re-analysis while allowing
a bounded, low-cost live frame-hitch detector. WPR/ETW collection is an
optional diagnostic mode; cause analysis and cross-source correlation run only
after capture stops. Live cause classification, automatic tuning, anti-cheat
interaction, forced cloud upload, and AI API requirements are outside the
initial boundary.
