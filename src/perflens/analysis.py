"""Analysis pipeline operating only on canonical frame samples."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from statistics import fmean
from typing import Literal

from .models import CaptureData


Bottleneck = Literal["CPU", "GPU", "GPU_WAIT", "UNDETERMINED"]


def _percentile(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    return _ordered_percentile(ordered, quantile)


def _ordered_percentile(ordered: list[float], quantile: float) -> float:
    index = (len(ordered) - 1) * quantile
    lower = math.floor(index)
    upper = math.ceil(index)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def _finite_mean(values: list[float]) -> float:
    # Scaling avoids fsum overflow for finite nonnegative samples. Ordinary
    # captures retain fmean's existing rounding behavior.
    try:
        result = fmean(values)
    except OverflowError:
        scale = max(values)
        result = fmean(value / scale for value in values) * scale
    if not math.isfinite(result):
        raise ValueError("有限の平均値を計算できません")
    return result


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
    metadata: dict[str, str | None] = field(default_factory=dict)


def trim_capture_edges(capture: CaptureData, seconds: float) -> CaptureData:
    """Drop the first and last ``seconds`` of frame samples.

    The raw CSV artifact is never modified; only the analysis input is
    trimmed.  The caller is expected to surface the exclusion in warnings.
    """

    if (
        isinstance(seconds, bool)
        or not isinstance(seconds, (int, float))
        or not math.isfinite(seconds)
        or seconds < 0
    ):
        raise ValueError("除外秒数は0以上の有限値である必要があります")
    if seconds == 0 or not capture.samples:
        return capture
    first = capture.samples[0].time_seconds
    last = capture.samples[-1].time_seconds
    start = first + float(seconds)
    end = last - float(seconds)
    if end <= start:
        raise ValueError(
            f"前後{seconds:g}秒を除外すると計測データが残りません。"
            f"{(float(seconds) * 2):g}秒以上計測してください。"
        )
    samples = tuple(
        sample for sample in capture.samples
        if start <= sample.time_seconds <= end
    )
    if len(samples) < 2:
        raise ValueError(
            f"前後{seconds:g}秒を除外すると計測データが残りません。"
            f"{(float(seconds) * 2):g}秒以上計測してください。"
        )
    return replace(capture, samples=samples)


class AnalysisPipeline:
    """Stable boundary between ingestion and analysis."""

    def run(self, capture: CaptureData) -> AnalysisResult:
        if not capture.samples:
            raise ValueError("解析対象のフレームがありません")

        # Validate one sample at the public boundary as a cheap sanity check.
        # Re-running __post_init__ for every frame added a full pass on long
        # captures; FrameSample is frozen and validated at construction.
        capture.samples[0].__post_init__()
        frame_times = sorted(sample.frame_time_ms for sample in capture.samples)
        p50 = _ordered_percentile(frame_times, 0.50)
        p95 = _ordered_percentile(frame_times, 0.95)
        p99 = _ordered_percentile(frame_times, 0.99)
        threshold = max(p50 * 2.0, 30.0)
        if not math.isfinite(threshold):
            raise ValueError("有限のスタッター閾値を計算できません")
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
        cpu_ms_average = _finite_mean(cpu_ms) if cpu_ms else None
        gpu_ms_average = _finite_mean(gpu_ms) if gpu_ms else None
        cpu_average = _finite_mean(cpu) if cpu else None
        gpu_average = _finite_mean(gpu) if gpu else None
        wait_average = _finite_mean(wait) if wait else None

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
        if capture.quality.mixed_swap_chain:
            bottleneck = "UNDETERMINED"
        mean_frame_time = _finite_mean(frame_times)
        summary = AnalysisSummary(
            average_fps=self._fps_from_frame_time(mean_frame_time),
            frame_time_p50_ms=p50,
            frame_time_p95_ms=p95,
            frame_time_p99_ms=p99,
            one_percent_low_fps=self._ordered_low_fps(frame_times, 0.01),
            zero_one_percent_low_fps=self._ordered_low_fps(frame_times, 0.001),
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
        columns = capture.columns
        metadata = {
            "frame_time_source": columns.frame_time,
            "frame_time_source_unit": columns.frame_time_unit,
            "frame_time_semantics": columns.frame_time_semantics,
            "timestamp_source": columns.time_seconds,
            "timestamp_source_unit": columns.time_unit,
            "timestamp_reference": columns.time_reference,
            "fps_basis": "1000 / mean(frame_time_ms)",
            "percentile_method": "linear_interpolation_(n-1)*q",
            "low_fps_method": "1000 / mean(slowest_ceil(n*fraction)_frame_times_ms)",
            "aggregation_scope": (
                "mixed_swap_chains" if capture.quality.mixed_swap_chain else "all_accepted_rows"
            ),
        }
        return AnalysisResult(summary, stutters, missing, metadata)

    @staticmethod
    def _low_fps(frame_times: list[float], fraction: float) -> float:
        return AnalysisPipeline._ordered_low_fps(sorted(frame_times), fraction)

    @staticmethod
    def _ordered_low_fps(frame_times: list[float], fraction: float) -> float:
        count = max(1, math.ceil(len(frame_times) * fraction))
        return AnalysisPipeline._fps_from_frame_time(_finite_mean(frame_times[-count:]))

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
