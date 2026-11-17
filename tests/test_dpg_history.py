"""Unit tests for the DPG history browser's pure helpers.

Dear PyGui screens themselves cannot run headless here (no display and the
package is optional), so this file covers the copy/formatting helpers that
the widgets call.  The worker functions are exercised indirectly through
``test_reanalysis``/``test_comparison``.
"""

from __future__ import annotations

from datetime import datetime, timezone

from perflens.comparison import ComparisonWarning
from perflens.dpg_history import (
    comparison_verdict_text,
    comparison_warning_text,
    format_comparison_value,
    format_history_date,
)


def test_comparison_verdict_text_is_plain_japanese() -> None:
    assert comparison_verdict_text(True) == "比べられます"
    assert comparison_verdict_text(False) == "単純な比較はできません"


def test_blocking_warning_gets_important_prefix() -> None:
    warning = ComparisonWarning("ENVIRONMENT_MISMATCH", "Environment snapshots are incompatible")
    text = comparison_warning_text(warning)
    assert text.startswith("【重要】")
    assert "計測条件" in text
    assert "Environment" not in text


def test_non_blocking_warning_has_no_prefix_and_is_translated() -> None:
    warning = ComparisonWarning(
        "FRAME_GENERATION_MISMATCH",
        "frame_generation differs",
        blocking=False,
    )
    text = comparison_warning_text(warning)
    assert not text.startswith("【重要】")
    assert "フレーム生成" in text


def test_unknown_warning_falls_back_to_message() -> None:
    warning = ComparisonWarning("SOMETHING_NEW", "a new warning", blocking=False)
    assert comparison_warning_text(warning) == "a new warning"


def test_format_comparison_value_keeps_unknown_explicit() -> None:
    assert format_comparison_value(None) == "—"
    assert format_comparison_value(float("nan")) == "—"
    assert format_comparison_value(1.23456) == "1.235"
    assert format_comparison_value(123.456) == "123.5"


def test_format_history_date_handles_missing_and_local_time() -> None:
    assert format_history_date(None) == "—"
    started = datetime(2026, 11, 17, 12, 34, tzinfo=timezone.utc)
    assert format_history_date(started) == started.astimezone().strftime("%Y-%m-%d %H:%M")
