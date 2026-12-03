"""Generate a deterministic CycloneDX 1.5 SBOM for the PerfLens distribution.

The SBOM describes what a default release package contains (PerfLens code,
the PyInstaller-bundled Python/Tcl/Tk runtime, and the bundled PresentMon
CLI) and what is explicitly NOT distributed (the opt-in TraceProcessing
extractor and the .NET runtime pack it embeds).

Output is byte-stable for a given source tree: no timestamps, sorted keys,
only standard-library code. Re-run after touching component versions or the
PresentMon manifest, then commit the result so releases are reproducible.
"""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SBOM_PATH = REPO_ROOT / "packaging" / "sbom.cdx.json"

# Runtimes bundled by PyInstaller. Versions must match the Windows build
# machine (verified 2026-11-17); update together with the licenses/ snapshots.
BUNDLED_RUNTIME_VERSIONS = {
    "python": "3.12.10",
    "tcl": "8.6.15",
    "tk": "8.6.15",
    "pyinstaller": "6.22.2",
    "pyside6": "6.10.3",
    "shiboken6": "6.10.3",
    "qt": "6.10.3",
}

# Opt-in components that are never part of a default distribution
# (2026-11-17 human decision: the extractor stays a developer-built extra).
EXCLUDED_COMPONENTS = (
    {
        "type": "library",
        "bom-ref": "pkg:generic/microsoft-windows-eventtracing-traceprocessing@1.12.10",
        "name": "Microsoft.Windows.EventTracing.Processing.All",
        "version": "1.12.10",
        "scope": "excluded",
        "publisher": "Microsoft Corporation",
        "licenses": [{"license": {"name": "Microsoft TraceProcessing EULA (proprietary)"}}],
        "properties": [
            {
                "name": "perflens:distribution",
                "value": "opt-in developer build only; never distributed standalone or bundled by default (see NOTICE.md and ops/ESCALATION.md)",
            },
            {
                "name": "perflens:eula-snapshot",
                "value": "licenses/TraceProcessing/traceprocessing-eula.rtf (SHA-256 in SOURCE.txt)",
            },
        ],
    },
    {
        "type": "framework",
        "bom-ref": "pkg:generic/microsoft-netcore-app-runtime-win-x64@8.0.34",
        "name": "Microsoft.NETCore.App.Runtime.win-x64",
        "version": "8.0.34",
        "scope": "excluded",
        "publisher": ".NET Foundation and Contributors",
        "licenses": [{"license": {"id": "MIT"}}],
        "properties": [
            {
                "name": "perflens:distribution",
                "value": "embedded only when the opt-in extractor is self-contained published; notices ship next to the bundle (licenses/dotnet/)",
            },
        ],
    },
)


def _pyproject_version() -> str:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = data["project"]["version"]
    if not isinstance(version, str):
        raise SystemExit("pyproject.toml project.version is not a string")
    return version


def _presentmon_manifest() -> dict[str, object]:
    path = REPO_ROOT / "src" / "perflens" / "components" / "presentmon" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise SystemExit(f"PresentMon manifest is not an object: {path}")
    return manifest


def build_sbom() -> dict[str, object]:
    from perflens import __copyright__, __license__, __version__

    version = _pyproject_version()
    if __version__ != version:
        raise SystemExit(
            f"perflens.__version__ ({__version__}) does not match pyproject.toml ({version})"
        )
    manifest = _presentmon_manifest()
    presentmon_version = str(manifest["version"])
    presentmon_sha256 = str(manifest["sha256"])

    components: list[dict[str, object]] = [
        {
            "type": "framework",
            "bom-ref": "pkg:generic/cpython@3.12.10",
            "name": "python",
            "version": BUNDLED_RUNTIME_VERSIONS["python"],
            "publisher": "Python Software Foundation",
            "licenses": [{"license": {"id": "PSF-2.0"}}],
            "copyright": "Copyright (c) 2001-2023 Python Software Foundation",
            "externalReferences": [{"type": "website", "url": "https://www.python.org/"}],
            "properties": [
                {
                    "name": "perflens:license-snapshot",
                    "value": "licenses/python/LICENSE.cpython",
                },
            ],
        },
        {
            "type": "library",
            "bom-ref": "pkg:generic/tcl@8.6.15",
            "name": "tcl",
            "version": BUNDLED_RUNTIME_VERSIONS["tcl"],
            "licenses": [{"license": {"id": "TCL"}}],
            "externalReferences": [{"type": "website", "url": "https://www.tcl-lang.org/"}],
            "properties": [
                {
                    "name": "perflens:license-snapshot",
                    "value": "licenses/tcltk/tcl-license.terms",
                },
            ],
        },
        {
            "type": "library",
            "bom-ref": "pkg:generic/tk@8.6.15",
            "name": "tk",
            "version": BUNDLED_RUNTIME_VERSIONS["tk"],
            "licenses": [{"license": {"id": "TCL"}}],
            "externalReferences": [{"type": "website", "url": "https://www.tcl-lang.org/"}],
            "properties": [
                {
                    "name": "perflens:license-snapshot",
                    "value": "licenses/tcltk/tk-license.terms",
                },
            ],
        },
        {
            "type": "framework",
            "bom-ref": "pkg:pypi/pyside6@6.10.3",
            "name": "PySide6",
            "version": BUNDLED_RUNTIME_VERSIONS["pyside6"],
            "publisher": "The Qt Company",
            "licenses": [{"expression": "LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only"}],
            "copyright": "Copyright (C) The Qt Company Ltd. and contributors",
            "externalReferences": [
                {"type": "website", "url": "https://www.qt.io/qt-for-python"},
            ],
            "properties": [
                {
                    "name": "perflens:distribution",
                    "value": "QML desktop UI; dynamically loaded Qt DLLs in the onedir bundle",
                },
                {
                    "name": "perflens:license-snapshot",
                    "value": "licenses/pyside6/LICENSE.LGPLv3, GPL-3.0.txt and QT-NOTICE.txt",
                },
            ],
        },
        {
            "type": "library",
            "bom-ref": "pkg:pypi/shiboken6@6.10.3",
            "name": "shiboken6",
            "version": BUNDLED_RUNTIME_VERSIONS["shiboken6"],
            "publisher": "The Qt Company",
            "licenses": [{"expression": "LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only"}],
            "externalReferences": [
                {"type": "website", "url": "https://www.qt.io/qt-for-python"},
            ],
            "properties": [
                {
                    "name": "perflens:license-snapshot",
                    "value": "licenses/pyside6/LICENSE.LGPLv3",
                },
            ],
        },
        {
            "type": "framework",
            "bom-ref": "pkg:generic/qt@6.10.3",
            "name": "Qt",
            "version": BUNDLED_RUNTIME_VERSIONS["qt"],
            "publisher": "The Qt Company",
            "licenses": [{"expression": "LGPL-3.0-only OR GPL-3.0-only"}],
            "copyright": "Copyright (C) The Qt Company Ltd. and contributors",
            "externalReferences": [
                {"type": "website", "url": "https://www.qt.io/"},
            ],
            "properties": [
                {
                    "name": "perflens:distribution",
                    "value": "Qt Core/Gui/Qml/Quick/Controls/Dialogs/Layouts/Window/Network DLLs and QML modules",
                },
                {
                    "name": "perflens:license-snapshot",
                    "value": "licenses/pyside6/LICENSE.LGPLv3 and QT-NOTICE.txt",
                },
            ],
        },
        {
            "type": "application",
            "bom-ref": "pkg:generic/pyinstaller@6.22.2",
            "name": "pyinstaller",
            "version": BUNDLED_RUNTIME_VERSIONS["pyinstaller"],
            "publisher": "PyInstaller Development Team",
            "licenses": [
                {"license": {"name": "GPL-2.0-or-later WITH Bootloader-exception"}},
            ],
            "externalReferences": [{"type": "website", "url": "https://pyinstaller.org/"}],
            "properties": [
                {
                    "name": "perflens:distribution",
                    "value": "build tool; only the bootloader and run-time hooks are embedded in PerfLens.exe",
                },
                {
                    "name": "perflens:license-snapshot",
                    "value": "licenses/pyinstaller/COPYING.txt",
                },
            ],
        },
        {
            "type": "application",
            "bom-ref": f"pkg:github/GameTechDev/PresentMon@{presentmon_version}",
            "name": "PresentMon",
            "version": presentmon_version,
            "publisher": "Intel Corporation",
            "hashes": [{"alg": "SHA-256", "content": presentmon_sha256.lower()}],
            "licenses": [{"license": {"id": "MIT"}}],
            "copyright": "Copyright (C) 2017-2024 Intel Corporation",
            "externalReferences": [
                {
                    "type": "distribution",
                    "url": str(manifest["source_url"]),
                },
            ],
            "properties": [
                {
                    "name": "perflens:distribution",
                    "value": "bundled CLI (src/perflens/components/presentmon)",
                },
                {
                    "name": "perflens:license-snapshot",
                    "value": "LICENSE.txt and THIRD_PARTY.txt ship next to the executable",
                },
            ],
        },
        {
            "type": "library",
            "bom-ref": "pkg:generic/openssl@3.0.16",
            "name": "OpenSSL",
            "version": "3.0.16",
            "publisher": "The OpenSSL Project",
            "licenses": [{"license": {"id": "Apache-2.0"}}],
            "copyright": "Copyright 1995-2025 The OpenSSL Project Authors",
            "externalReferences": [{"type": "website", "url": "https://www.openssl.org/"}],
            "properties": [
                {
                    "name": "perflens:distribution",
                    "value": "libcrypto-3.dll copied from the PySide6 wheel (Qt Network TLS) into the onedir bundle",
                },
                {
                    "name": "perflens:license-snapshot",
                    "value": "licenses/openssl/LICENSE.txt (Apache-2.0 text from the OpenSSL 3.0.16 tag)",
                },
            ],
        },
        {
            "type": "library",
            "bom-ref": "pkg:generic/zlib@1.3.1",
            "name": "zlib",
            "version": "1.3.1",
            "publisher": "Jean-loup Gailly and Mark Adler",
            "licenses": [{"license": {"id": "Zlib"}}],
            "externalReferences": [{"type": "website", "url": "https://zlib.net/"}],
            "properties": [
                {
                    "name": "perflens:distribution",
                    "value": "zlib1.dll arrives with the CPython/PySide6 runtime in the onedir bundle",
                },
                {
                    "name": "perflens:license-snapshot",
                    "value": "licenses/zlib/LICENSE.txt",
                },
            ],
        },
        {
            "type": "library",
            "bom-ref": "pkg:generic/sqlite@3.49.1",
            "name": "SQLite",
            "version": "3.49.1",
            "publisher": "SQLite authors (public domain)",
            "licenses": [{"license": {"id": "blessing"}}],
            "externalReferences": [{"type": "website", "url": "https://www.sqlite.org/"}],
            "properties": [
                {
                    "name": "perflens:distribution",
                    "value": "sqlite3.dll compiled into the CPython Windows runtime and shipped in the onedir bundle",
                },
                {
                    "name": "perflens:license-snapshot",
                    "value": "licenses/sqlite/PUBLIC-DOMAIN.txt",
                },
            ],
        },
        {
            "type": "library",
            "bom-ref": "pkg:generic/libffi@8",
            "name": "libffi",
            "version": "8 (ABI)",
            "publisher": "libffi contributors",
            "licenses": [{"license": {"id": "MIT"}}],
            "copyright": "Copyright (c) 1996-2025 Anthony Green, Red Hat, Inc and others",
            "externalReferences": [{"type": "website", "url": "https://github.com/libffi/libffi"}],
            "properties": [
                {
                    "name": "perflens:distribution",
                    "value": "libffi-8.dll arrives with the CPython runtime (ctypes) in the onedir bundle",
                },
                {
                    "name": "perflens:license-snapshot",
                    "value": "licenses/libffi/LICENSE.txt",
                },
            ],
        },
        {
            "type": "library",
            "bom-ref": "pkg:generic/microsoft-vcruntime@14.42.34438",
            "name": "Microsoft Visual C++ Redistributable runtime",
            "version": "14.42.34438.0",
            "publisher": "Microsoft Corporation",
            "licenses": [
                {"license": {"name": "Microsoft Visual Studio redistributable license (proprietary)"}}
            ],
            "externalReferences": [
                {
                    "type": "website",
                    "url": "https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist",
                },
            ],
            "properties": [
                {
                    "name": "perflens:distribution",
                    "value": "VCRUNTIME140.dll and VCRUNTIME140_1.dll are redistributed as part of the CPython runtime under Microsoft's Visual Studio redistribution terms; no license text is reproduced here",
                },
            ],
        },
    ]
    components.extend(EXCLUDED_COMPONENTS)

    # Fixed serial number on purpose: the SBOM is deterministic (no timestamps,
    # sorted keys) so it can be committed and diffed. CycloneDX prefers a
    # unique serialNumber per BOM; we trade that for byte-stability.
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": "urn:uuid:6b1e0e2a-0000-4000-8000-000000000001",
        "version": 1,
        "metadata": {
            "component": {
                "type": "application",
                "bom-ref": "pkg:generic/perflens",
                "name": "PerfLens",
                "version": version,
                "copyright": __copyright__,
                "publisher": "parumezatizu",
                "licenses": [{"license": {"id": __license__}}],
                "externalReferences": [
                    {"type": "vcs", "url": "https://github.com/Parumezatizu/PerfLens"},
                ],
                "properties": [
                    {
                        "name": "perflens:local-first",
                        "value": "all analysis runs locally; no telemetry or uploads",
                    },
                ],
            },
            "properties": [
                {
                    "name": "perflens:generator",
                    "value": "packaging/generate_sbom.py (deterministic; no timestamps)",
                },
            ],
        },
        "components": components,
    }


def main() -> int:
    sbom = build_sbom()
    text = json.dumps(sbom, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    SBOM_PATH.write_text(text, encoding="utf-8")
    print(f"OK: wrote {SBOM_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
