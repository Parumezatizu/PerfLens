# PerfLens Notices

PerfLens currently carries the PresentMon v2.5.1 x64 standalone CLI as an
internal component. The component directory includes the upstream asset's
SHA-256 manifest and the exact upstream `LICENSE.txt` and `THIRD_PARTY.txt`.
The actual release package must preserve those files without removing their
copyright or license text.

Current asset record:

- tag: `v2.5.1`
- commit: `3e06c7dcb922e411bae38503b51ab501be61c37f`
- asset: `PresentMon-2.5.1-x64.exe`
- SHA-256: `9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191`
- source: <https://github.com/GameTechDev/PresentMon/releases/tag/v2.5.1>

PerfLens also compares the manifest with a trusted v2.5.1 record in the
application code before automatic capture. A manifest and executable changed
together outside a signed/immutable application package are not considered a
trusted release; Windows Authenticode and installer/package verification remain
release gates.

Before creating a public or commercial package, update this notice with:

- the exact PresentMon tag and commit;
- the asset name, architecture, source URL, and SHA-256;
- the files actually included in the package;
- the generated SBOM and transitive dependency notices;
- the result of Windows signature and clean-machine dependency checks.

PresentMon, Intel, and other vendor names are component or trademark names,
not an indication that PerfLens is an official or endorsed product.

This file is a packaging checklist, not legal advice.
