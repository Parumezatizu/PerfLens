"""Product/developer edition selection.

The source checkout runs as the developer edition by default.  Packaged
Windows builds ship an ``edition-*.json`` marker next to the executable:
product builds omit WPR diagnostics, while developer builds keep the
experimental WPR path.  ``PERFLENS_EDITION`` overrides the marker for tests
and local experiments.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Literal


Edition = Literal["product", "developer"]
PRODUCT: Edition = "product"
DEVELOPER: Edition = "developer"
_VALID = frozenset({PRODUCT, DEVELOPER})


def _normalized(value: object) -> Edition | None:
    if isinstance(value, str):
        candidate = value.strip().lower()
        if candidate in _VALID:
            return candidate  # type: ignore[return-value]
    return None


def _packaged_edition() -> Edition | None:
    if not getattr(sys, "frozen", False):
        return None
    roots = []
    executable_root = Path(sys.executable).resolve().parent
    roots.append(executable_root)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
    for root in roots:
        try:
            candidates = sorted(root.glob("edition-*.json"))
        except OSError:
            continue
        for candidate in candidates:
            try:
                payload = json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
                continue
            if isinstance(payload, dict):
                edition = _normalized(payload.get("edition"))
                if edition is not None:
                    return edition
    return None


def current_edition() -> Edition:
    """Return the active edition without caching (tests may change env)."""

    override = _normalized(os.environ.get("PERFLENS_EDITION"))
    if override is not None:
        return override
    packaged = _packaged_edition()
    if packaged is not None:
        return packaged
    return DEVELOPER


def is_product_edition() -> bool:
    return current_edition() == PRODUCT


def is_developer_edition() -> bool:
    return current_edition() == DEVELOPER


def supports_wpr_diagnostics() -> bool:
    """WPR capture/ETL analysis is shelved in the product edition."""

    return current_edition() == DEVELOPER


def edition_label() -> str:
    return "PerfLens Developer" if is_developer_edition() else "PerfLens"


def edition_suffix() -> str:
    return " Developer" if is_developer_edition() else ""


__all__ = [
    "DEVELOPER",
    "Edition",
    "PRODUCT",
    "current_edition",
    "edition_label",
    "edition_suffix",
    "is_developer_edition",
    "is_product_edition",
    "supports_wpr_diagnostics",
]
