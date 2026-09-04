"""Analysis pipeline operating only on canonical frame samples."""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import fmean
from typing import Literal

from .models import CaptureData


Bottleneck = Literal["CPU", "GPU", "GPU_WAIT", "UNDETERMINED"]


def _percentile(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    index = (len(ordered) - 1) * quantile
    lower = math.floor(index)
    upper = math.ceil(index)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


@dataclass(frozen=True, slots=True)
class StutterCandidate:
    frame_index: int
    time_seconds: float
    frame_time_ms: float


@dataclass(frozen=True, slots=True)
class AnalysisSummary:
    average_fps: float
    frame_time_p50_ms: float
    frame_time_p95_ms: float
    frame_time_p99_ms: float
    one_percent_low_fps: float
    zero_one_percent_low_fps: float
    cpu_busy_average_percent: float | None
    gpu_busy_average_percent: float | None
    gpu_wait_average_ms: float | None
    bottleneck: Bottleneck
    stutter_threshold_ms: float
    frame_count: int
    skipped_row_count: int
    cpu_busy_average_ms: float | None = None
    gpu_busy_average_ms: float | None = None


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    summary: AnalysisSummary
    stutter_candidates: tuple[StutterCandidate, ...]
    missing_telemetry: tuple[str, ...]


class AnalysisPipeline:
    """Stable boundary between ingestion and analysis."""

    def run(self, capture: CaptureData) -> AnalysisResult:
        if not capture.samples:
            raise ValueError("解析対象のフレームがありません")

        for sample in capture.samples:
            # FrameSample normally enforces this at construction. Keep validation
            # here as the public analysis boundary's explicit error contract.
            sample.__post_init__()
        frame_times = [sample.frame_time_ms for sample in capture.samples]
        p50 = _percentile(frame_times, 0.50)
        p95 = _percentile(frame_times, 0.95)
        p99 = _percentile(frame_times, 0.99)
        threshold = max(p50 * 2.0, 30.0)
        stutters = tuple(
            StutterCandidate(sample.frame_index, sample.time_seconds, sample.frame_time_ms)
            for sample in capture.samples
            if sample.frame_time_ms >= threshold
        )

        cpu_ms = [value for sample in capture.samples if (value := sample.cpu_busy_ms) is not None]
        gpu_ms = [value for sample in capture.samples if (value := sample.gpu_busy_ms) is not None]
        cpu = [value for sample in capture.samples if (value := sample.cpu_busy_percent) is not None]
        gpu = [value for sample in capture.samples if (value := sample.gpu_busy_percent) is not None]
        wait = [value for sample in capture.samples if (value := sample.gpu_wait_ms) is not None]
        cpu_ms_average = fmean(cpu_ms) if cpu_ms else None
        gpu_ms_average = fmean(gpu_ms) if gpu_ms else None
        cpu_average = fmean(cpu) if cpu else None
        gpu_average = fmean(gpu) if gpu else None
        wait_average = fmean(wait) if wait else None

        missing = tuple(
            name
            for name, value_groups in (
                ("cpu_busy", (cpu_ms, cpu)),
                ("gpu_busy", (gpu_ms, gpu)),
                ("gpu_wait_ms", (wait,)),
            )
            if not any(value_groups)
        )
        bottleneck = self._bottleneck(cpu_average, gpu_average)
        mean_frame_time = fmean(frame_times)
        summary = AnalysisSummary(
            average_fps=self._fps_from_frame_time(mean_frame_time),
            frame_time_p50_ms=p50,
            frame_time_p95_ms=p95,
            frame_time_p99_ms=p99,
            one_percent_low_fps=self._low_fps(frame_times, 0.01),
            zero_one_percent_low_fps=self._low_fps(frame_times, 0.001),
            cpu_busy_average_ms=cpu_ms_average,
            gpu_busy_average_ms=gpu_ms_average,
            cpu_busy_average_percent=cpu_average,
            gpu_busy_average_percent=gpu_average,
            gpu_wait_average_ms=wait_average,
            bottleneck=bottleneck,
            stutter_threshold_ms=threshold,
            frame_count=len(capture.samples),
            skipped_row_count=capture.skipped_row_count,
        )
        return AnalysisResult(summary, stutters, missing)

    @staticmethod
    def _low_fps(frame_times: list[float], fraction: float) -> float:
        count = max(1, math.ceil(len(frame_times) * fraction))
        slowest = sorted(frame_times, reverse=True)[:count]
        return AnalysisPipeline._fps_from_frame_time(fmean(slowest))

    @staticmethod
    def _fps_from_frame_time(frame_time_ms: float) -> float:
        fps = 1000.0 / frame_time_ms
        if not math.isfinite(fps):
            raise ValueError("フレームタイムから有限のFPSを計算できません")
        return fps

    @staticmethod
    def _bottleneck(cpu: float | None, gpu: float | None) -> Bottleneck:
        if gpu is not None and gpu >= 90.0:
            return "GPU"
        if cpu is not None and cpu >= 85.0 and (gpu is None or gpu < 90.0):
            return "CPU"
        return "UNDETERMINED"
