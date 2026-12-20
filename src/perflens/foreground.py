"""Best-effort foreground-window timeline for one live capture.

The monitor only observes which process owns the foreground window while a
capture runs.  It never changes focus and never fails a capture: unsupported
platforms, missing Win32 APIs, or reader errors are recorded explicitly in the
timeline and leave the frame analysis unchanged.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Literal


ForegroundState = Literal["foreground", "background", "unknown"]


@dataclass(frozen=True, slots=True)
class ForegroundInterval:
    """One contiguous observed state interval in raw QPC ticks."""

    start_qpc: int
    end_qpc: int
    state: ForegroundState
    foreground_pid: int | None = None
    initially_background: bool = False

    def to_json(self) -> dict[str, object]:
        return {
            "start_qpc": self.start_qpc,
            "end_qpc": self.end_qpc,
            "state": self.state,
            "foreground_pid": self.foreground_pid,
            "initially_background": self.initially_background,
        }


@dataclass(frozen=True, slots=True)
class ForegroundTimeline:
    """Recorded foreground observations for one live session."""

    target_pid: int
    supported: bool
    reason: str = ""
    sample_interval_ms: int = 200
    qpc_frequency: int | None = None
    started_at: str | None = None
    ended_at: str | None = None
    observation_count: int = 0
    intervals: tuple[ForegroundInterval, ...] = ()
    error: str | None = None

    def to_json(self) -> dict[str, object]:
        return {
            "schema_version": 1,
            "target_pid": self.target_pid,
            "supported": self.supported,
            "reason": self.reason,
            "sample_interval_ms": self.sample_interval_ms,
            "qpc_frequency": self.qpc_frequency,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "observation_count": self.observation_count,
            "intervals": [item.to_json() for item in self.intervals],
            "error": self.error,
        }


def build_foreground_timeline(
    target_pid: int,
    observations: list[tuple[int, ForegroundState, int | None]],
    *,
    supported: bool,
    sample_interval_ms: int,
    started_at: str | None = None,
    ended_at: str | None = None,
    reason: str = "",
    error: str | None = None,
    qpc_frequency: int | None = None,
) -> ForegroundTimeline:
    """Collapse ordered observations into contiguous state intervals."""

    intervals: list[ForegroundInterval] = []
    first = True
    for index, (ticks, state, foreground_pid) in enumerate(observations):
        next_ticks = observations[index + 1][0] if index + 1 < len(observations) else ticks
        if intervals and intervals[-1].state == state:
            previous = intervals[-1]
            intervals[-1] = ForegroundInterval(
                start_qpc=previous.start_qpc,
                end_qpc=max(previous.end_qpc, next_ticks),
                state=state,
                foreground_pid=foreground_pid if foreground_pid is not None else previous.foreground_pid,
                initially_background=previous.initially_background,
            )
            first = False
            continue
        intervals.append(
            ForegroundInterval(
                start_qpc=ticks,
                end_qpc=next_ticks,
                state=state,
                foreground_pid=foreground_pid,
                initially_background=first and state == "background",
            )
        )
        first = False
    return ForegroundTimeline(
        target_pid=target_pid,
        supported=supported,
        reason=reason,
        sample_interval_ms=sample_interval_ms,
        qpc_frequency=qpc_frequency,
        started_at=started_at,
        ended_at=ended_at,
        observation_count=len(observations),
        intervals=tuple(intervals),
        error=error,
    )


def _classify(pid: int | None, target_pid: int) -> ForegroundState:
    if pid == target_pid:
        return "foreground"
    if pid is None:
        return "unknown"
    return "background"


class ForegroundMonitor:
    """Poll the foreground window while a capture is active.

    Sampling is intentionally low-cost (default 200 ms).  The first background
    sample marks the start of a background interval; callers may pad that
    boundary by one sample interval to cover the unknown transition instant.
    """

    def __init__(
        self,
        target_pid: int,
        *,
        interval_ms: int = 200,
        foreground_pid_reader: Callable[[], int | None] | None = None,
        qpc_reader: Callable[[], int | None] | None = None,
        platform_name: str | None = None,
    ) -> None:
        if isinstance(target_pid, bool) or not isinstance(target_pid, int) or target_pid <= 0:
            raise ValueError("target_pidは正の整数である必要があります")
        if isinstance(interval_ms, bool) or not isinstance(interval_ms, int) or interval_ms < 10 or interval_ms > 5000:
            raise ValueError("interval_msは10..5000の整数である必要があります")
        self.target_pid = target_pid
        self.interval_ms = interval_ms
        self._platform = os.name if platform_name is None else platform_name
        self._foreground_pid_reader = foreground_pid_reader
        self._qpc_reader = qpc_reader
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._observations: list[tuple[int, ForegroundState, int | None]] = []
        self._supported = False
        self._reason = ""
        self._error: str | None = None
        self._started_at: str | None = None
        self._ended_at: str | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        if self._platform != "nt":
            self._reason = "unsupported_platform"
            return
        if self._foreground_pid_reader is None:
            from .winutils import foreground_process_id

            self._foreground_pid_reader = foreground_process_id
        if self._qpc_reader is None:
            from .winutils import query_qpc_ticks

            self._qpc_reader = query_qpc_ticks
        # Verify the QPC reader before spawning a thread so unsupported test
        # environments and unusual Windows API failures stay explicit.
        try:
            probe = self._qpc_reader()
        except Exception as exc:
            self._error = f"qpc_reader_failed:{type(exc).__name__}"
            return
        if probe is None:
            self._reason = "qpc_unavailable"
            return
        self._supported = True
        self._started_at = datetime.now(timezone.utc).isoformat()
        self._stop_event.clear()
        with self._lock:
            self._record_locked(probe)
        self._thread = threading.Thread(
            target=self._run,
            name="PerfLensForegroundMonitor",
            daemon=True,
        )
        self._thread.start()

    def _record_locked(self, ticks: int, pid: int | None = None) -> None:
        if pid is None:
            try:
                pid = self._foreground_pid_reader() if self._foreground_pid_reader else None
            except Exception as exc:
                self._error = f"foreground_reader_failed:{type(exc).__name__}"
                return
        state = _classify(pid, self.target_pid)
        if self._observations and self._observations[-1][0] == ticks:
            # Coalesce identical tick values so zero-width duplicates do not
            # create artificial intervals.
            if self._observations[-1][1] == state:
                self._observations[-1] = (ticks, state, pid)
                return
        self._observations.append((ticks, state, pid))

    def _run(self) -> None:
        wait_seconds = self.interval_ms / 1000.0
        while not self._stop_event.wait(wait_seconds):
            if self._error is not None:
                break
            try:
                ticks = self._qpc_reader() if self._qpc_reader else None
            except Exception as exc:
                self._error = f"qpc_reader_failed:{type(exc).__name__}"
                break
            if ticks is None:
                self._error = "qpc_unavailable"
                break
            with self._lock:
                self._record_locked(ticks)
        self._ended_at = datetime.now(timezone.utc).isoformat()

    def stop(self) -> ForegroundTimeline:
        thread = self._thread
        if thread is not None:
            self._stop_event.set()
            thread.join(timeout=2.0)
            if thread.is_alive():
                self._error = self._error or "monitor_thread_did_not_stop"
            # Record a final observation so a background interval reaches the
            # capture stop instant.
            if self._supported and self._error is None:
                try:
                    ticks = self._qpc_reader() if self._qpc_reader else None
                except Exception as exc:
                    self._error = f"qpc_reader_failed:{type(exc).__name__}"
                else:
                    if ticks is None:
                        self._error = "qpc_unavailable"
                    else:
                        with self._lock:
                            self._record_locked(ticks)
            self._ended_at = datetime.now(timezone.utc).isoformat()
            self._thread = None
        with self._lock:
            observations = list(self._observations)
        return build_foreground_timeline(
            self.target_pid,
            observations,
            supported=self._supported,
            sample_interval_ms=self.interval_ms,
            started_at=self._started_at,
            ended_at=self._ended_at,
            reason=self._reason,
            error=self._error,
        )


__all__ = [
    "ForegroundInterval",
    "ForegroundMonitor",
    "ForegroundState",
    "ForegroundTimeline",
    "build_foreground_timeline",
]
