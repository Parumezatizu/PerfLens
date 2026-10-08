#!/usr/bin/env python3
"""Deterministic analysis of WprEtlExtractor JSONL exports.

All event times and durations are trace-relative nanoseconds in the raw export.
The analyzer emits candidate stalls only: without a simultaneous PresentMon
capture, it cannot establish that an ETW interval caused a presented-frame hitch.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Direct script execution sets sys.path[0] to tools/wpr_etl. Add the source
# package root so the analyzer remains runnable without an installed package.
_SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if _SOURCE_ROOT.is_dir() and str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from perflens import etl_analysis_core as _core  # noqa: E402
from perflens.etl_analysis_core import *  # noqa: E402,F403
from perflens.etl_analysis_core import _feature_seeds  # noqa: E402,F401


def __getattr__(name: str):
    """Keep legacy module-level helper imports resolving through this adapter."""
    return getattr(_core, name)


if __name__ == "__main__":
    raise SystemExit(_core.main())
