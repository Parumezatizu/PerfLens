"""Bounded, source-neutral real-time frame hitch candidate detection."""

from __future__ import annotations

import math
from bisect import bisect_left, insort
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StutterDetectorConfig:
    """Thresholds for the deliberately small capture-time detector."""

    absolute_threshold_ms: float = 25.0
    relative_multiplier: float = 1.8
    baseline_window_seconds: float = 2.0
    minimum_baseline_samples: int = 30
    minimum_frame_time_ms: float = 0.1
    maximum_frame_time_ms: float = 1000.0

    def __post_init__(self) -> None:
        for name, value in (
            ("absolute_threshold_ms", self.absolute_threshold_ms),
            ("relative_multiplier", self.relative_multiplier),
            ("baseline_window_seconds", self.baseline_window_seconds),
            ("minimum_frame_time_ms", self.minimum_frame_time_ms),
            ("maximum_frame_time_ms", self.maximum_frame_time_ms),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value <= 0:
                raise ValueError(f"{name}は有限の正数である必要があります")
        if self.relative_multiplier <= 1.0:
            raise ValueError("relative_multiplierは1より大きい必要があります")
        if isinstance(self.minimum_baseline_samples, bool) or not isinstance(self.minimum_baseline_samples, int) or self.minimum_baseline_samples < 3:
            raise ValueError("minimum_baseline_samplesは3以上の整数である必要があります")
        if self.minimum_frame_time_ms >= self.maximum_frame_time_ms:
            raise ValueError("minimum_frame_time_msはmaximum_frame_time_msより小さい必要があります")


@dataclass(frozen=True, slots=True)
class StutterCandidate:
    """One threshold crossing; it intentionally contains no cause assessment."""

    sequence: int
    frame_index: int
    process_id: int
    qpc_ticks: int
    frame_time_ms: float
    baseline_ms: float
    absolute_threshold_ms: float
    relative_threshold_ms: float
    relative_ratio: float
    kind: str = "stutter_candidate"


class StutterDetector:
    """Detect frame-time outliers using a rolling median and two thresholds."""

    def __init__(self, config: StutterDetectorConfig | None = None) -> None:
        self.config = config or StutterDetectorConfig()
        self._frames: deque[tuple[int, float]] = deque()
        self._sorted_frames: list[float] = []
        self._sequence = 0
        self._frame_index = 0
        self._qpc_frequency: int | None = None

    @property
    def baseline_samples(self) -> int:
        return len(self._frames)

    @property
    def current_baseline_ms(self) -> float | None:
        count = len(self._sorted_frames)
        if not count:
            return None
        middle = count // 2
        if count % 2:
            return self._sorted_frames[middle]
        return (self._sorted_frames[middle - 1] + self._sorted_frames[middle]) / 2

    def observe(
        self,
        frame_time_ms: float | int | None,
        *,
        qpc_ticks: int | None,
        process_id: int,
    ) -> StutterCandidate | None:
        """Consume one frame. Invalid values never affect rolling state."""

        if isinstance(process_id, bool) or not isinstance(process_id, int) or process_id <= 0:
            return None
        if isinstance(qpc_ticks, bool) or not isinstance(qpc_ticks, int) or qpc_ticks < 0:
            return None
        self._frame_index += 1
        if isinstance(frame_time_ms, bool) or not isinstance(frame_time_ms, (int, float)):
            return None
        frame_time = float(frame_time_ms)
        if (
            not math.isfinite(frame_time)
            or frame_time < self.config.minimum_frame_time_ms
            or frame_time > self.config.maximum_frame_time_ms
        ):
            return None

        self._expire(qpc_ticks)
        baseline = self.current_baseline_ms
        candidate: StutterCandidate | None = None
        if baseline is not None and len(self._frames) >= self.config.minimum_baseline_samples:
            relative_threshold = baseline * self.config.relative_multiplier
            if frame_time >= self.config.absolute_threshold_ms and frame_time >= relative_threshold:
                self._sequence += 1
                candidate = StutterCandidate(
                    sequence=self._sequence,
                    frame_index=self._frame_index,
                    process_id=process_id,
                    qpc_ticks=qpc_ticks,
                    frame_time_ms=frame_time,
                    baseline_ms=baseline,
                    absolute_threshold_ms=self.config.absolute_threshold_ms,
                    relative_threshold_ms=relative_threshold,
                    relative_ratio=frame_time / baseline if baseline > 0 else math.inf,
                )
        self._append(qpc_ticks, frame_time)
        return candidate

    def reset(self) -> None:
        self._frames.clear()
        self._sorted_frames.clear()
        self._sequence = 0
        self._frame_index = 0

    def _expire(self, current_qpc: int) -> None:
        # The caller supplies a common monotonic QPC domain; 10 MHz is not
        # assumed here, so keep the bounded sample count as the hard limit.
        # A 2-second duration window is maintained by the observer, which
        # supplies qpc_frequency when configured through set_frequency().
        if self._qpc_frequency is None:
            while len(self._frames) > 512:
                self._remove_oldest()
            return
        window_ticks = round(self.config.baseline_window_seconds * self._qpc_frequency)
        cutoff = current_qpc - window_ticks
        while self._frames and self._frames[0][0] < cutoff:
            self._remove_oldest()
        while len(self._frames) > 512:
            self._remove_oldest()

    def _append(self, qpc_ticks: int, frame_time_ms: float) -> None:
        self._frames.append((qpc_ticks, frame_time_ms))
        insort(self._sorted_frames, frame_time_ms)
        while len(self._frames) > 512:
            self._remove_oldest()

    def _remove_oldest(self) -> None:
        _ticks, frame_time = self._frames.popleft()
        index = bisect_left(self._sorted_frames, frame_time)
        if index < len(self._sorted_frames) and self._sorted_frames[index] == frame_time:
            self._sorted_frames.pop(index)

    def set_frequency(self, qpc_frequency: int | None) -> None:
        if qpc_frequency is not None and (
            isinstance(qpc_frequency, bool) or not isinstance(qpc_frequency, int) or qpc_frequency <= 0
        ):
            raise ValueError("qpc_frequencyは正の整数またはNoneである必要があります")
        self._qpc_frequency = qpc_frequency


__all__ = ["StutterCandidate", "StutterDetector", "StutterDetectorConfig"]
