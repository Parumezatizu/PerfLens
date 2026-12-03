# PerfLens Notices

PerfLens is Copyright (c) 2026 parumezatizu and is licensed under the MIT
License (`LICENSE` in the repository root; `licenses\PerfLens\LICENSE.txt`
in the installed product). This file lists the third-party
components it is built and distributed with. It is a packaging checklist,
not legal advice.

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

## TraceProcessing extractor (opt-in, not bundled by default)

The optional Windows extractor `tools/wpr_etl/windows/WprEtlExtractor.csproj`
is built from NuGet package
`Microsoft.Windows.EventTracing.Processing.All` 1.12.10 (proprietary
TraceProcessing EULA, NOT MIT — do not confuse with the MIT-licensed
eventtracing-processing GitHub repo).

- EULA snapshot: `licenses/TraceProcessing/traceprocessing-eula.rtf`
  (see `licenses/TraceProcessing/SOURCE.txt` for URL, date, SHA-256).
- 2026-11-17 human decision: the extractor is NOT bundled in distributions.
  Releases ship PresentMon measurement only; the extractor remains a
  developer-built extra. The unmet EULA conditions (own EULA, copyright
  notice, indemnification) therefore do not apply to distributions, and the
  WPT native DLL question is deferred until a release actually needs it
  (see `ops/ESCALATION.md`).
- The EULA allows distributing the object code inside applications you
  develop, subject to conditions that are NOT yet all met: your own EULA
  with protective terms, your own copyright notice displayed on the
  application, and indemnification. Until a release actually distributes the
  extractor, it stays opt-in (`PERFLENS_INCLUDE_TRACEPROCESSING=1`) and is
  NEVER distributed standalone.
- A self-contained publish would embed .NET runtime parts; the verbatim
  notices live in `licenses/dotnet/` (see `licenses/dotnet/SOURCE.txt`) and
  would have to ship next to the bundle if the extractor were distributed.
- TraceProcessing, Microsoft, Windows, and .NET names are component or
  trademark names, not an indication that PerfLens is an official or
  endorsed product.

## Native runtime libraries bundled with the distribution

These DLLs arrive inside the PySide6 / CPython runtime that PyInstaller copies
into the onedir bundle. Their versions were read from the built Windows bundle
on 2026-12-03; each component's verbatim license and provenance is under
`licenses/<component>/`.

- **OpenSSL 3.0.16** (`libcrypto-3.dll`, Apache-2.0; `licenses/openssl/`):
  the Apache-2.0 text ships with the distribution.
- **zlib 1.3.1** (`zlib1.dll`, Zlib license; `licenses/zlib/`): the notice is
  retained.
- **SQLite 3.49.1** (`sqlite3.dll`, public domain / blessing;
  `licenses/sqlite/`): the dedication statement ships for completeness.
- **libffi** (`libffi-8.dll`, MIT; `licenses/libffi/`): the copyright and
  permission notice ships.
- **Microsoft Visual C++ runtime 14.42.34438** (`VCRUNTIME140.dll`,
  `VCRUNTIME140_1.dll`): redistributed as part of the CPython runtime under
  Microsoft's Visual Studio redistribution terms; no license text is
  reproduced here. See the Microsoft redistributable page referenced by the
  SBOM entry.

If the PySide6 or CPython pins move, re-read the DLL versions from the built
bundle and re-check the `licenses/*/SOURCE.txt` hashes.

This file is a packaging checklist, not legal advice.

## Runtimes bundled by PyInstaller (always distributed)

The Windows executable is built with PyInstaller 6.22.2, which embeds the
following runtimes. Verbatim license texts ship in the repository and in the
distribution's `licenses\` directory; provenance (URL, date, SHA-256) is in
each directory's `SOURCE.txt`.

- **CPython 3.12.10** — PSF License Version 2
  (`licenses/python/LICENSE.cpython`, SPDX: PSF-2.0). The PSF license
  requires retaining the copyright and license notice.
- **Tcl 8.6.15 / Tk 8.6.15** — Tcl/Tk License (SPDX: TCL), used by the
  tkinter GUI (`licenses/tcltk/tcl-license.terms`, `tk-license.terms`).
  Tcl and Tk have separate verbatim terms; both are shipped.
- **PyInstaller 6.22.2** — GPL-2.0-or-later WITH Bootloader-exception
  (`licenses/pyinstaller/COPYING.txt`). PyInstaller is a build-time tool;
  only its bootloader and run-time hooks are embedded in PerfLens.exe, and
  the upstream bootloader exception explicitly permits distributing that
  combined executable without applying the GPL to PerfLens itself.

## Qt for Python (PySide6) — QML desktop UI

- **PySide6 6.10.3, shiboken6 6.10.3, Qt 6.10.3** — LGPL-3.0-only for the
  modules used (QtCore, QtGui, QtQml, QtQuick, QtQuick.Controls,
  QtQuick.Dialogs, QtQuick.Layouts, QtQuick.Window, QtQuick.Templates,
  QtNetwork). Upstream metadata also offers GPL-2.0/GPL-3.0; PerfLens uses
  the LGPL option. Verbatim texts and provenance:
  `licenses/pyside6/LICENSE.LGPLv3`, `GPL-3.0.txt`, `QT-NOTICE.txt`,
  `SOURCE.txt`.
- The Qt DLLs are shipped as separate dynamically loaded libraries in the
  onedir bundle, so they can be replaced for relinking. PerfLens does not
  modify PySide6 or Qt.
- **Release gate, not cleared:** a source offer (or equivalent LGPL
  compliance measure) and legal sign-off are still required before a public
  QML release. The checklist is in `licenses/pyside6/SOURCE.txt`. Do not
  publish a QML bundle as a final release until this is cleared.
