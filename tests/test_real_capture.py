"""Opt-in acceptance test; no synthetic fixture is presented as a measurement."""

import json
import os
from dataclasses import asdict
from pathlib import Path

import pytest

from perflens import AnalysisPipeline, BottleneckAnalyzer, CsvReader
from perflens.ai_export import AiAnalysisPromptBuilder


def test_real_capture_pipeline_diagnostics_and_ai() -> None:
    configured = os.environ.get("PERFLENS_REAL_CSV")
    if not configured:
        pytest.skip("実測CSV未提供: PERFLENS_REAL_CSVで実PresentMon CSVを指定してください")
    path = Path(configured).expanduser()
    assert path.is_file(), "PERFLENS_REAL_CSV must point to an existing capture CSV"
    capture = CsvReader().read(path)
    result = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, result)
    prompt = AiAnalysisPromptBuilder().build(capture, result, diagnostic)
    payload = json.loads(prompt.split("```json\n", 1)[1].split("\n```", 1)[0])
    assert capture.samples
    assert result.summary.frame_count == len(capture.samples)
    assert capture.quality.total_row_count == len(capture.samples) + capture.skipped_row_count
    assert result.summary.average_fps > 0
    assert payload
    assert len(prompt) <= 120_000
    json.dumps(asdict(result), allow_nan=False)
    json.dumps(asdict(diagnostic), allow_nan=False)
    json.dumps(asdict(capture.quality), allow_nan=False)
