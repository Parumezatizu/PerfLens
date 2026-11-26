"""Edge trimming of frame samples for capture analysis."""

from __future__ import annotations

from dataclasses import replace

import pytest

from perflens.collector import CaptureRequest
from perflens.processes import ProcessIdentity
from perflens.presentation import build_demo_capture
from perflens.session import SessionError, trim_capture_edges


def test_trim_removes_both_edges_and_keeps_the_raw_sample_order() -> None:
    capture = build_demo_capture()
    first = capture.samples[0].time_seconds
    last = capture.samples[-1].time_seconds

    trimmed = trim_capture_edges(capture, 5.0)

    assert trimmed.samples[0].time_seconds >= first + 5.0
    assert trimmed.samples[-1].time_seconds <= last - 5.0
    assert len(trimmed.samples) < len(capture.samples)
    assert trimmed.samples[0].frame_index >= capture.samples[0].frame_index


def test_zero_trim_is_a_noop() -> None:
    capture = build_demo_capture()
    assert trim_capture_edges(capture, 0.0) is capture


def test_trim_rejects_short_captures() -> None:
    capture = build_demo_capture()
    short = replace(capture, samples=capture.samples[:3])

    with pytest.raises(SessionError):
        trim_capture_edges(short, 5.0)


def test_trim_rejects_invalid_seconds() -> None:
    capture = build_demo_capture()
    for value in (-1.0, float("nan")):
        with pytest.raises(SessionError):
            trim_capture_edges(capture, value)


def test_capture_request_validates_edge_trim(tmp_path) -> None:
    identity = ProcessIdentity(1234, "game.exe")
    request = CaptureRequest(identity, tmp_path / "capture.csv", edge_trim_seconds=5.0)
    assert request.edge_trim_seconds == 5.0

    with pytest.raises(ValueError):
        CaptureRequest(identity, tmp_path / "capture.csv", edge_trim_seconds=-1.0)
    with pytest.raises(ValueError):
        CaptureRequest(identity, tmp_path / "capture.csv", edge_trim_seconds=float("nan"))
