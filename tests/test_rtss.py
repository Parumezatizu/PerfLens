"""RTSS frame-time handling that does not require Windows."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

from perflens.rtss import rtss_available, trim_frame_edges, write_csv


def test_trim_frame_edges_drops_both_edges() -> None:
    frames = [10.0] * 1000  # 10 seconds

    kept = trim_frame_edges(frames, 2.0)

    assert len(kept) == 600
    assert sum(kept) == pytest.approx(6000.0)


def test_trim_rejects_short_series() -> None:
    with pytest.raises(Exception):
        trim_frame_edges([10.0] * 300, 5.0)


def test_write_csv_uses_cumulative_timestamps(tmp_path: Path) -> None:
    target = write_csv(tmp_path / "rtss.csv", "bf6.exe", 4242, [10.0, 20.0, 30.0])

    rows = list(csv.reader(target.open(encoding="utf-8")))
    assert rows[0] == ["Application", "ProcessID", "TimeInSeconds", "MsBetweenPresents"]
    assert rows[1] == ["bf6.exe", "4242", "0.00000", "10.000"]
    assert rows[2] == ["bf6.exe", "4242", "0.01000", "20.000"]
    assert rows[3] == ["bf6.exe", "4242", "0.03000", "30.000"]


def test_rtss_is_unavailable_off_windows() -> None:
    if sys.platform == "win32":
        pytest.skip("Windows has real RTSS; checked by live probes instead")
    assert rtss_available() is False


def test_rtss_stop_timeout_does_not_close_memory_while_thread_alive() -> None:
    import threading
    from perflens.rtss import RtssError, RtssRecorder

    class _FakeMemory:
        def __init__(self) -> None:
            self.closed = False

        def close(self) -> None:
            self.closed = True

    blocker = threading.Event()
    recorder = RtssRecorder(1234, poll_seconds=0.05)
    mem = _FakeMemory()
    recorder._memory = mem  # type: ignore[assignment]
    recorder._thread = threading.Thread(target=blocker.wait, args=(5.0,), daemon=True)
    recorder._thread.start()
    recorder._poll_seconds = 0.01  # shorten join wait to ~2.0s

    try:
        with pytest.raises(RtssError, match="タイムアウト"):
            recorder.stop()
        assert mem.closed is False
    finally:
        blocker.set()
        recorder._thread.join(timeout=1.0)
