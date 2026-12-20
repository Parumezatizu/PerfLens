"""User-facing bottleneck diagnostics built from a completed capture."""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from typing import Iterable, Literal

from .analysis import AnalysisPipeline, AnalysisResult
from .models import CaptureData


DiagnosticKind = Literal["CPU", "GPU", "MIXED", "FRAME_PACING", "FPS_LIMIT", "UNDETERMINED"]
DiagnosticConfidence = Literal["HIGH", "MEDIUM", "LOW"]

_CPU_PERCENT_THRESHOLD = 85.0
_GPU_PERCENT_THRESHOLD = 90.0
_MS_BUSY_RATIO_THRESHOLD = 0.80
_MS_RATIO_MIN_SAMPLES = 2
_BUSY_GAP_CLEAR = 0.30
_BUSY_GAP_MEDIUM = 0.15
_FG_ALTERNATION_MIN_SAMPLES = 120
_FG_ALTERNATION_LAG1_THRESHOLD = -0.10
_GPU_WAIT_RATIO_EVIDENCE_THRESHOLD = 0.25
_P95_P50_RATIO_THRESHOLD = 1.50
_P99_P50_RATIO_THRESHOLD = 2.00
_SHORT_CAPTURE_FRAME_COUNT = 30
_MEDIUM_CAPTURE_FRAME_COUNT = 60
_FPS_LIMIT_MIN_FRAMES = 30
_FPS_LIMIT_P50_TOLERANCE = 0.02
_FPS_LIMIT_AVG_TOLERANCE = 0.03
_FPS_LIMIT_P95_P50_MAX = 1.25
_FPS_LIMIT_P99_P50_MAX = 1.50
_COMMON_FPS_LIMITS = (24, 30, 48, 50, 60, 72, 75, 90, 100, 120, 144, 165, 180, 200, 240, 300, 360)

_CONFIDENCE_RANK: dict[DiagnosticConfidence, int] = {
    "LOW": 0,
    "MEDIUM": 1,
    "HIGH": 2,
}


@dataclass(frozen=True, slots=True)
class DiagnosticEvidence:
    """One explainable observation supporting or qualifying a diagnosis."""

    code: str
    message: str
    value: float | None = None
    unit: str | None = None


@dataclass(frozen=True, slots=True)
class BottleneckDiagnostic:
    """A completed, user-facing diagnosis for one capture session."""

    kind: DiagnosticKind
    confidence: DiagnosticConfidence
    title: str
    summary: str
    evidence: tuple[DiagnosticEvidence, ...]
    limitations: tuple[str, ...]


def detect_frame_generation_alternation(
    gpu_busy_ms_values: Iterable[float | None],
) -> tuple[bool, float | None]:
    """Detect FG-like odd/even alternation in per-frame GPU busy times.

    With frame generation on, PresentMon observes alternating real and
    generated frames, which shows up as a negative lag-1 autocorrelation of
    per-frame GPU busy time (measured: around -0.3 on a 16k-frame FG capture
    vs +0.98 without FG on the same title). This is a hint, not proof:
    multi-GPU alternate-frame rendering can look similar.
    Returns (detected, lag1) with lag1 None when data is insufficient.
    """

    values = [value for value in gpu_busy_ms_values if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0]
    if len(values) < _FG_ALTERNATION_MIN_SAMPLES:
        return False, None
    # Correlation is scale-invariant: normalize first so extreme but finite
    # telemetry (e.g. 1e308) cannot overflow the summation.
    peak = max(values)
    if peak <= 0:
        return False, None
    scaled = [value / peak for value in values]
    mean = math.fsum(scaled) / len(scaled)
    numerator = math.fsum((a - mean) * (b - mean) for a, b in zip(scaled, scaled[1:]))
    denominator = math.fsum((value - mean) ** 2 for value in scaled)
    if denominator <= 0:
        return False, None
    lag1 = numerator / denominator
    return lag1 <= _FG_ALTERNATION_LAG1_THRESHOLD, lag1


def frame_generation_consistency_note(declared: str, detected: bool) -> str | None:
    """Compare the declared FG state with measured alternation.

    Returns a user-facing message when they disagree (or when FG-like
    alternation appears without a declaration), else None. Wording stays
    hedged: alternation is typical of FG but not exclusive proof.
    """

    if declared == "on" and not detected:
        return (
            "フレーム生成(FG)が有効と記録されていますが、交互パターンは "
            "検出されませんでした。設定を確認してください。"
        )
    if declared == "off" and detected:
        return (
            "フレーム生成(FG)のような交互パターンを検出しました。FGが有効な "
            "場合はチェックを入れてください。"
        )
    if declared == "unknown" and detected:
        return (
            "フレーム生成(FG)のような交互パターンを検出しました。FG使用時は "
            "計測設定で申告すると比較が正確になります。"
        )
    return None


class BottleneckAnalyzer:
    """Convert pipeline metrics into a conservative, explainable diagnosis."""

    def analyze(
        self,
        capture: CaptureData,
        analysis: AnalysisResult | None = None,
    ) -> BottleneckDiagnostic:
        """Analyze a completed capture; realtime collection is intentionally out of scope."""

        self._validate_capture(capture)
        result = analysis if analysis is not None else AnalysisPipeline().run(capture)
        summary = result.summary
        frame_count = len(capture.samples)

        evidence: list[DiagnosticEvidence] = [
            DiagnosticEvidence(
                code="FRAME_COUNT",
                message=f"{frame_count}フレームを解析しました。",
                value=float(frame_count),
                unit="frames",
            )
        ]
        limitations: list[str] = []
        quality = capture.quality
        if quality.identity_status == "mixed_swap_chains":
            limitations.append("複数の描画ストリームが混在しています。FPSは混在行の集計値で、単一ゲーム画面のFPS・部品診断には使えません。")
        elif quality.identity_status in {"unknown", "single_swap_chain"}:
            limitations.append("CSVに対象プロセスの識別情報がなく、単一ゲームのデータか確認できません。")
        if quality.timestamp_regression_count or quality.timestamp_duplicate_count:
            limitations.append("元CSVの時刻に逆行または重複があります。イベント時刻の解釈には注意が必要です。")
        if quality.timestamp_imputed_count:
            limitations.append(f"{quality.timestamp_imputed_count}フレームの時刻を補完しました。欠損フレーム自体は復元していません。")
        if capture.columns.frame_time_semantics == "display_change_interval":
            limitations.append("FPSは表示更新間隔に基づき、アプリのフレーム生成速度とは異なります。")

        cpu_percent = self._finite_value(summary.cpu_busy_average_percent)
        gpu_percent = self._finite_value(summary.gpu_busy_average_percent)
        cpu_percent_count = self._count_values(capture, "cpu_busy_percent")
        gpu_percent_count = self._count_values(capture, "gpu_busy_percent")
        for metric, count in (("CPU", cpu_percent_count), ("GPU", gpu_percent_count)):
            if 0 < count < frame_count:
                limitations.append(f"{metric}使用率の有効値は{frame_count}フレーム中{count}件です。欠損部分の負荷は不明です。")
        self._append_percent_evidence(
            evidence,
            "CPU",
            cpu_percent,
            _CPU_PERCENT_THRESHOLD,
        )
        self._append_percent_evidence(
            evidence,
            "GPU",
            gpu_percent,
            _GPU_PERCENT_THRESHOLD,
        )

        ms_ratios = self._duration_ratios(capture)
        self._append_duration_evidence(evidence, ms_ratios)
        ms_available = (
            (ms_ratios.cpu is not None and ms_ratios.cpu_count >= _MS_RATIO_MIN_SAMPLES)
            or (ms_ratios.gpu is not None and ms_ratios.gpu_count >= _MS_RATIO_MIN_SAMPLES)
        )
        busy_gap: float | None = None
        if (
            ms_ratios.cpu is not None and ms_ratios.gpu is not None
            and ms_ratios.cpu_count >= _MS_RATIO_MIN_SAMPLES
            and ms_ratios.gpu_count >= _MS_RATIO_MIN_SAMPLES
        ):
            long_ratio = max(ms_ratios.cpu, ms_ratios.gpu)
            short_ratio = min(ms_ratios.cpu, ms_ratios.gpu)
            if long_ratio > 0:
                busy_gap = (long_ratio - short_ratio) / long_ratio
            evidence.append(
                DiagnosticEvidence(
                    code="BUSY_TIME_GAP",
                    message=(
                        "CPU/GPUのBusy時間の差は相対"
                        f"{busy_gap * 100.0:.0f}%です"
                        f"（短い方 {short_ratio * 100.0:.1f}%、長い方 {long_ratio * 100.0:.1f}%）。"
                        "差が大きいほど律速は明確です。"
                    ),
                    value=busy_gap * 100.0,
                    unit="percent",
                )
            )

        pacing_signal, pacing_confidence = self._append_pacing_evidence(
            evidence,
            result,
            frame_count,
        )

        fps_limit = self._detect_fps_limit(summary, frame_count)
        if fps_limit is not None:
            cap_fps, p50_fps, average_fps, p95_p50, p99_p50 = fps_limit
            evidence.append(
                DiagnosticEvidence(
                    code="FPS_LIMIT_PATTERN",
                    message=(
                        f"フレーム時間の中央値は{summary.frame_time_p50_ms:.2f}ms"
                        f"（約{p50_fps:.1f}FPS）で、{cap_fps}Hz/FPS付近の上限に一致します。"
                        f"平均{average_fps:.1f}FPS、p95/p50={p95_p50:.2f}、p99/p50={p99_p50:.2f}で"
                        "フレーム間隔は安定しています。"
                    ),
                    value=float(cap_fps),
                    unit="FPS",
                )
            )

        if summary.bottleneck != "UNDETERMINED":
            evidence.append(
                DiagnosticEvidence(
                    code="ANALYSIS_BOTTLENECK_HINT",
                    message=f"既存解析のボトルネック候補は{summary.bottleneck}です。",
                )
            )

        self._append_data_quality(evidence, limitations, capture, result)

        percent_kind: DiagnosticKind | None = None
        percent_evidence_count = 0
        cpu_percent_high = (
            cpu_percent is not None
            and cpu_percent_count > 0
            and cpu_percent >= _CPU_PERCENT_THRESHOLD
        )
        gpu_percent_high = (
            gpu_percent is not None
            and gpu_percent_count > 0
            and gpu_percent >= _GPU_PERCENT_THRESHOLD
        )
        if cpu_percent_high and gpu_percent_high:
            percent_kind = "MIXED"
            percent_evidence_count = min(cpu_percent_count, gpu_percent_count)
        elif cpu_percent_high:
            percent_kind = "CPU"
            percent_evidence_count = cpu_percent_count
        elif gpu_percent_high:
            percent_kind = "GPU"
            percent_evidence_count = gpu_percent_count

        both_ms_headroom = (
            ms_ratios.cpu is not None
            and ms_ratios.gpu is not None
            and ms_ratios.cpu_count >= _MS_RATIO_MIN_SAMPLES
            and ms_ratios.gpu_count >= _MS_RATIO_MIN_SAMPLES
            and ms_ratios.cpu < _MS_BUSY_RATIO_THRESHOLD
            and ms_ratios.gpu < _MS_BUSY_RATIO_THRESHOLD
        )
        both_percent_headroom = (
            cpu_percent is not None
            and gpu_percent is not None
            and cpu_percent_count > 0
            and gpu_percent_count > 0
            and cpu_percent < _CPU_PERCENT_THRESHOLD
            and gpu_percent < _GPU_PERCENT_THRESHOLD
        )
        if both_ms_headroom:
            assert ms_ratios.cpu is not None and ms_ratios.gpu is not None
            evidence.append(
                DiagnosticEvidence(
                    code="CPU_GPU_HEADROOM",
                    message=(
                        "CPU/GPUのbusy時間はどちらもフレーム時間の80%未満です"
                        f"（CPU {ms_ratios.cpu * 100.0:.1f}%、GPU {ms_ratios.gpu * 100.0:.1f}%）。"
                        "両方に負荷の余裕があります。"
                    ),
                    value=max(ms_ratios.cpu, ms_ratios.gpu) * 100.0,
                    unit="percent_of_frame_time",
                )
            )
        elif not ms_available and both_percent_headroom:
            assert cpu_percent is not None and gpu_percent is not None
            evidence.append(
                DiagnosticEvidence(
                    code="CPU_GPU_HEADROOM",
                    message=(
                        f"CPU/GPU使用率の平均はCPU {cpu_percent:.1f}%（85%未満）、"
                        f"GPU {gpu_percent:.1f}%（90%未満）で、両方に負荷の余裕があります。"
                    ),
                    value=max(cpu_percent, gpu_percent),
                    unit="percent",
                )
            )

        ms_kind, ms_evidence_count = self._classify_duration_metrics(ms_ratios)
        if fps_limit is not None:
            kind = "FPS_LIMIT"
            confidence = self._cap_confidence(
                self._confidence_for_metric(frame_count, frame_count, provisional=False),
                "MEDIUM",
            )
            limitations.append(
                "PresentMonのCPUBusyはフレーム開始からPresent呼び出しまでの時間で、"
                "フレーム上限待ちを含む場合があります。フレーム間隔が特定の上限付近で"
                "安定しているため、CPU/GPUのbusy比率が高くてもFPS上限の可能性を優先しました。"
            )
            limitations.append(
                "FPS上限はV-Sync、ゲーム内設定、GPUドライバ、Windowsの省電力機能など"
                "複数の原因が考えられ、この解析だけでは特定できません。"
            )
        elif ms_kind is not None:
            # CPU/GPU busy time is the primary signal; utilization percentages
            # are only supporting evidence when busy time is available.
            kind = ms_kind
            confidence = self._confidence_for_metric(
                frame_count,
                ms_evidence_count,
                provisional=False,
            )
            evidence.append(
                DiagnosticEvidence(
                    code="BUSY_TIME_PRIMARY",
                    message=(
                        "CPU/GPUのbusy時間（フレーム時間に対する比率）を"
                        "主な根拠にしています。"
                    ),
                )
            )
            limitations.extend(
                (
                    "PresentMonのms値はフレーム内のbusy時間であり、CPU/GPU全体の使用率ではありません。",
                    "CPU/GPUのbusy区間は重なり得るため、単純合計を100%と解釈していません。",
                )
            )
            if cpu_percent is not None or gpu_percent is not None:
                limitations.append("使用率(%)は参考情報として扱い、busy時間を優先しました。")
            if busy_gap is not None:
                if kind == "MIXED":
                    confidence = self._cap_confidence(confidence, "MEDIUM")
                elif busy_gap < _BUSY_GAP_MEDIUM:
                    confidence = self._cap_confidence(confidence, "LOW")
                elif busy_gap < _BUSY_GAP_CLEAR:
                    confidence = self._cap_confidence(confidence, "MEDIUM")
                if busy_gap < _BUSY_GAP_CLEAR:
                    limitations.append(
                        "CPU/GPUのbusy時間の差が小さく、どちらが主因かは明確ではありません。"
                    )
        elif ms_available:
            # Busy time exists but neither side reaches the threshold: do not
            # fall back to utilization percentages, which are the weaker signal.
            if pacing_signal:
                kind = "FRAME_PACING"
                confidence = pacing_confidence
            elif both_ms_headroom:
                kind = "FPS_LIMIT"
                confidence = self._cap_confidence(
                    self._confidence_for_metric(
                        frame_count,
                        min(ms_ratios.cpu_count, ms_ratios.gpu_count),
                        provisional=False,
                    ),
                    "MEDIUM",
                )
            else:
                kind = "UNDETERMINED"
                confidence = "LOW"
            limitations.append(
                "busy時間がフレーム時間の80%未満のため、CPU/GPUの主因とは判定していません。"
            )
            if percent_kind is not None:
                limitations.append("使用率(%)が高くても、busy時間を優先しました。")
        elif both_percent_headroom:
            if pacing_signal:
                kind = "FRAME_PACING"
                confidence = pacing_confidence
            else:
                kind = "FPS_LIMIT"
                confidence = self._cap_confidence(
                    self._confidence_for_metric(
                        frame_count,
                        min(cpu_percent_count, gpu_percent_count),
                        provisional=False,
                    ),
                    "MEDIUM",
                )
        elif percent_kind is not None:
            kind = percent_kind
            confidence = self._confidence_for_metric(
                frame_count,
                percent_evidence_count,
                provisional=False,
            )
            if kind == "MIXED":
                limitations.append(
                    "CPU/GPUの計測区間は並行し得るため、両方の値を足して100%とは解釈していません。"
                )
        elif pacing_signal:
            kind = "FRAME_PACING"
            confidence = pacing_confidence
        else:
            kind = self._respect_summary_hint(summary.bottleneck)
            if kind is None:
                kind = "UNDETERMINED"
                confidence = "LOW"
            else:
                confidence = self._confidence_for_metric(
                    frame_count,
                    max(cpu_percent_count, gpu_percent_count, 1),
                    provisional=True,
                )

        if kind == "FRAME_PACING":
            limitations.append("フレームペーシングの乱れは症状であり、根本原因とは限りません。")
        elif kind == "FPS_LIMIT":
            limitations.append(
                "FPS上限はV-Sync、ゲーム内設定、GPUドライバ、Windowsの省電力機能など"
                "複数の原因が考えられ、この解析だけでは特定できません。"
            )
        elif pacing_signal and kind in {"CPU", "GPU", "MIXED"}:
            limitations.append(
                "スタッター候補も検出されていますが、フレームペーシングの乱れだけでは原因を特定できません。"
            )

        if ms_available and kind != "FPS_LIMIT":
            limitations.extend(
                (
                    "使用率(%)ではなく、busy時間の比率を主な根拠にしています。",
                    "GPUWaitは待ち状態を示す補助指標であり、単独ではCPU/GPUの根本原因を確定できません。",
                )
            )

        confidence = self._cap_confidence_for_quality(confidence, capture, result)
        if quality.identity_status == "mixed_swap_chains":
            kind = "UNDETERMINED"
            confidence = "LOW"
        if kind == "FRAME_PACING":
            # Frame pacing is a symptom classification, so it should not imply
            # a high-confidence root-cause attribution.
            confidence = self._cap_confidence(confidence, "MEDIUM")

        fps_limit_cap = fps_limit[0] if fps_limit is not None and kind == "FPS_LIMIT" else None
        return BottleneckDiagnostic(
            kind=kind,
            confidence=confidence,
            title=self._title(kind),
            summary=self._summary(kind, confidence, fps_limit_cap=fps_limit_cap),
            evidence=tuple(evidence),
            limitations=self._unique_strings(limitations),
        )

    @staticmethod
    def _detect_fps_limit(summary: object, frame_count: int) -> tuple[int, float, float, float, float] | None:
        """Detect a stable frame interval near a common FPS cap/refresh rate."""

        if frame_count < _FPS_LIMIT_MIN_FRAMES:
            return None
        p50 = BottleneckAnalyzer._finite_value(getattr(summary, "frame_time_p50_ms", None))
        p95 = BottleneckAnalyzer._finite_value(getattr(summary, "frame_time_p95_ms", None))
        p99 = BottleneckAnalyzer._finite_value(getattr(summary, "frame_time_p99_ms", None))
        average_fps = BottleneckAnalyzer._finite_value(getattr(summary, "average_fps", None))
        if (
            p50 is None or p50 <= 0.0
            or p95 is None or p95 <= 0.0
            or p99 is None or p99 <= 0.0
            or average_fps is None or average_fps <= 0.0
        ):
            return None
        p50_fps = 1000.0 / p50
        if not math.isfinite(p50_fps) or p50_fps <= 0.0:
            return None
        cap_fps = min(
            _COMMON_FPS_LIMITS,
            key=lambda cap: abs(p50_fps - cap) / cap,
        )
        if abs(p50_fps - cap_fps) / cap_fps > _FPS_LIMIT_P50_TOLERANCE:
            return None
        if abs(average_fps - cap_fps) / cap_fps > _FPS_LIMIT_AVG_TOLERANCE:
            return None
        p95_p50 = p95 / p50
        p99_p50 = p99 / p50
        if not math.isfinite(p95_p50) or not math.isfinite(p99_p50):
            return None
        if p95_p50 > _FPS_LIMIT_P95_P50_MAX or p99_p50 > _FPS_LIMIT_P99_P50_MAX:
            return None
        return cap_fps, p50_fps, average_fps, p95_p50, p99_p50

    @staticmethod
    def _validate_capture(capture: CaptureData) -> None:
        if not capture.samples:
            raise ValueError("解析対象のフレームがありません")
        # CaptureData is constructed from validated FrameSample instances. The
        # analysis pipeline validates the public boundary once; repeating the
        # full per-sample validation here doubled work on long captures.

    @staticmethod
    def _finite_value(value: float | None) -> float | None:
        if value is None or not math.isfinite(value):
            return None
        return float(value)

    @staticmethod
    def _count_values(capture: CaptureData, field_name: str) -> int:
        return sum(getattr(sample, field_name) is not None for sample in capture.samples)

    @staticmethod
    def _append_percent_evidence(
        evidence: list[DiagnosticEvidence],
        metric: str,
        value: float | None,
        threshold: float,
    ) -> None:
        if value is None:
            return
        metric_name = metric.upper()
        is_high = value >= threshold
        code = f"{metric_name}_PERCENT_HIGH" if is_high else f"{metric_name}_PERCENT_AVERAGE"
        if is_high:
            message = (
                f"{metric_name} Busy使用率の平均は{value:.1f}%で、"
                f"強い負荷の目安({threshold:.0f}%)以上です。"
            )
        else:
            message = f"{metric_name} Busy使用率の平均は{value:.1f}%です。"
        evidence.append(
            DiagnosticEvidence(code=code, message=message, value=value, unit="percent")
        )

    @staticmethod
    def _duration_ratios(capture: CaptureData) -> "_DurationRatios":
        cpu_sum = gpu_sum = wait_sum = 0.0
        cpu_count = gpu_count = wait_count = 0
        for sample in capture.samples:
            frame_time = sample.frame_time_ms
            for value, name in (
                (sample.cpu_busy_ms, "cpu"),
                (sample.gpu_busy_ms, "gpu"),
                (sample.gpu_wait_ms, "wait"),
            ):
                if value is None:
                    continue
                ratio = value / frame_time
                # The evidence is expressed as percent; both stages must be finite.
                if not math.isfinite(ratio) or ratio > sys.float_info.max / 100.0:
                    continue
                if name == "cpu":
                    cpu_sum += ratio
                    cpu_count += 1
                elif name == "gpu":
                    gpu_sum += ratio
                    gpu_count += 1
                else:
                    wait_sum += ratio
                    wait_count += 1
        return _DurationRatios(
            cpu=cpu_sum / cpu_count if cpu_count else None,
            gpu=gpu_sum / gpu_count if gpu_count else None,
            wait=wait_sum / wait_count if wait_count else None,
            cpu_count=cpu_count,
            gpu_count=gpu_count,
            wait_count=wait_count,
        )

    @staticmethod
    def _append_duration_evidence(
        evidence: list[DiagnosticEvidence],
        ratios: "_DurationRatios",
    ) -> None:
        duration_metrics = (
            ("CPU", ratios.cpu, ratios.cpu_count, "CPU_BUSY_FRAME_RATIO"),
            ("GPU", ratios.gpu, ratios.gpu_count, "GPU_BUSY_FRAME_RATIO"),
            ("GPUWait", ratios.wait, ratios.wait_count, "GPU_WAIT_FRAME_RATIO"),
        )
        for metric, ratio, count, code in duration_metrics:
            if ratio is None:
                continue
            metric_label = metric if metric == "GPUWait" else f"{metric} Busy"
            evidence.append(
                DiagnosticEvidence(
                    code=code,
                    message=(
                        f"{metric_label}はフレーム時間の平均{ratio * 100.0:.1f}%相当です "
                        f"({count}サンプル、使用率そのものではありません)。"
                    ),
                    value=ratio * 100.0,
                    unit="percent_of_frame_time",
                )
            )

    @staticmethod
    def _classify_duration_metrics(
        ratios: "_DurationRatios",
    ) -> tuple[DiagnosticKind | None, int]:
        cpu_ok = (
            ratios.cpu is not None
            and ratios.cpu_count >= _MS_RATIO_MIN_SAMPLES
        )
        gpu_ok = (
            ratios.gpu is not None
            and ratios.gpu_count >= _MS_RATIO_MIN_SAMPLES
        )
        if cpu_ok and gpu_ok:
            assert ratios.cpu is not None and ratios.gpu is not None
            long_ratio, long_kind, long_count = max(
                (ratios.cpu, "CPU", ratios.cpu_count),
                (ratios.gpu, "GPU", ratios.gpu_count),
                key=lambda item: item[0],
            )
            short_ratio = min(ratios.cpu, ratios.gpu)
            if long_ratio < _MS_BUSY_RATIO_THRESHOLD:
                return None, 0
            gap = (long_ratio - short_ratio) / long_ratio if long_ratio > 0 else 0.0
            if short_ratio >= _MS_BUSY_RATIO_THRESHOLD and gap < _BUSY_GAP_CLEAR:
                return "MIXED", min(ratios.cpu_count, ratios.gpu_count)
            return long_kind, long_count
        if gpu_ok:
            assert ratios.gpu is not None
            return ("GPU", ratios.gpu_count) if ratios.gpu >= _MS_BUSY_RATIO_THRESHOLD else (None, 0)
        if cpu_ok:
            assert ratios.cpu is not None
            return ("CPU", ratios.cpu_count) if ratios.cpu >= _MS_BUSY_RATIO_THRESHOLD else (None, 0)
        return None, 0

    @staticmethod
    def _append_pacing_evidence(
        evidence: list[DiagnosticEvidence],
        analysis: AnalysisResult,
        frame_count: int,
    ) -> tuple[bool, DiagnosticConfidence]:
        summary = analysis.summary
        stutter_count = len(analysis.stutter_candidates)
        pacing_signal = False
        p95_p50_ratio: float | None = None
        p99_p50_ratio: float | None = None

        p50 = BottleneckAnalyzer._finite_value(summary.frame_time_p50_ms)
        p95 = BottleneckAnalyzer._finite_value(summary.frame_time_p95_ms)
        p99 = BottleneckAnalyzer._finite_value(summary.frame_time_p99_ms)
        if p50 is not None and p50 > 0.0:
            if p95 is not None:
                p95_p50_ratio = p95 / p50
                if math.isfinite(p95_p50_ratio) and p95_p50_ratio >= _P95_P50_RATIO_THRESHOLD:
                    pacing_signal = True
                    evidence.append(
                        DiagnosticEvidence(
                            code="P95_P50_FRAME_TIME",
                            message=(
                                f"フレーム時間p95はp50の{p95_p50_ratio:.2f}倍です。"
                            ),
                            value=p95_p50_ratio,
                            unit="ratio",
                        )
                    )
            if p99 is not None:
                p99_p50_ratio = p99 / p50
                if math.isfinite(p99_p50_ratio) and p99_p50_ratio >= _P99_P50_RATIO_THRESHOLD:
                    pacing_signal = True
                    evidence.append(
                        DiagnosticEvidence(
                            code="P99_P50_FRAME_TIME",
                            message=(
                                f"フレーム時間p99はp50の{p99_p50_ratio:.2f}倍です。"
                            ),
                            value=p99_p50_ratio,
                            unit="ratio",
                        )
                    )

        if stutter_count:
            pacing_signal = True
            evidence.append(
                DiagnosticEvidence(
                    code="STUTTER_CANDIDATES",
                    message=f"{stutter_count}フレームがスタッター候補として検出されました。",
                    value=float(stutter_count),
                    unit="frames",
                )
            )

        if not pacing_signal:
            return False, "LOW"

        if frame_count >= _MEDIUM_CAPTURE_FRAME_COUNT and stutter_count >= 2:
            confidence: DiagnosticConfidence = "HIGH"
        elif frame_count >= _SHORT_CAPTURE_FRAME_COUNT:
            confidence = "MEDIUM"
        else:
            confidence = "LOW"
        return True, confidence

    @staticmethod
    def _respect_summary_hint(bottleneck: str) -> DiagnosticKind | None:
        if bottleneck in {"CPU", "GPU"}:
            return bottleneck
        return None

    @staticmethod
    def _append_data_quality(
        evidence: list[DiagnosticEvidence],
        limitations: list[str],
        capture: CaptureData,
        analysis: AnalysisResult,
    ) -> None:
        if analysis.missing_telemetry:
            missing = ", ".join(analysis.missing_telemetry)
            evidence.append(
                DiagnosticEvidence(
                    code="MISSING_TELEMETRY",
                    message=f"利用できる{missing}のテレメトリがありません。",
                )
            )
            limitations.append(f"欠損しているテレメトリ({missing})があり、判定の確度が下がっています。")
        if capture.skipped_row_count:
            evidence.append(
                DiagnosticEvidence(
                    code="SKIPPED_ROWS",
                    message=f"{capture.skipped_row_count}行を読み飛ばしました。",
                    value=float(capture.skipped_row_count),
                    unit="rows",
                )
            )
            limitations.append("読み飛ばした行があるため、収録全体を代表しない可能性があります。")
        invalid_count = sum(
            count for count in capture.invalid_telemetry_counts.values() if count > 0
        )
        if invalid_count:
            evidence.append(
                DiagnosticEvidence(
                    code="INVALID_TELEMETRY",
                    message=f"{invalid_count}件のテレメトリ値を無効値として除外しました。",
                    value=float(invalid_count),
                    unit="values",
                )
            )
            limitations.append("無効なテレメトリ値があるため、判定の確度が下がっています。")

        if any(
            value is not None and value / sample.frame_time_ms > sys.float_info.max / 100.0
            for sample in capture.samples
            for value in (sample.cpu_busy_ms, sample.gpu_busy_ms, sample.gpu_wait_ms)
        ):
            limitations.append("数値範囲を超えるbusy/wait比率は診断から除外しました。")

        if len(capture.samples) < _SHORT_CAPTURE_FRAME_COUNT:
            limitations.append(
                f"収録が短く({len(capture.samples)}フレーム)、一時的な挙動を含む可能性があります。"
            )

    @staticmethod
    def _confidence_for_metric(
        frame_count: int,
        evidence_count: int,
        *,
        provisional: bool,
    ) -> DiagnosticConfidence:
        usable_count = min(frame_count, evidence_count)
        if frame_count and usable_count / frame_count < 0.5:
            return "LOW"
        if provisional:
            if usable_count >= _MEDIUM_CAPTURE_FRAME_COUNT:
                return "MEDIUM"
            return "LOW"
        if usable_count >= _MEDIUM_CAPTURE_FRAME_COUNT:
            return "HIGH"
        if usable_count >= _SHORT_CAPTURE_FRAME_COUNT:
            return "MEDIUM"
        return "LOW"

    @staticmethod
    def _cap_confidence_for_quality(
        confidence: DiagnosticConfidence,
        capture: CaptureData,
        analysis: AnalysisResult,
    ) -> DiagnosticConfidence:
        cap: DiagnosticConfidence = "HIGH"
        missing_critical = set(analysis.missing_telemetry) & {"cpu_busy", "gpu_busy"}
        if missing_critical or capture.skipped_row_count or any(
            count > 0 for count in capture.invalid_telemetry_counts.values()
        ):
            cap = "MEDIUM"
        if capture.quality.timestamp_regression_count:
            cap = "MEDIUM"
        return BottleneckAnalyzer._cap_confidence(confidence, cap)

    @staticmethod
    def _cap_confidence(
        confidence: DiagnosticConfidence,
        cap: DiagnosticConfidence,
    ) -> DiagnosticConfidence:
        if _CONFIDENCE_RANK[confidence] <= _CONFIDENCE_RANK[cap]:
            return confidence
        return cap

    @staticmethod
    def _unique_strings(values: list[str]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(values))

    @staticmethod
    def _title(kind: DiagnosticKind) -> str:
        return {
            "CPU": "CPU側の負荷が高い可能性",
            "GPU": "GPU側の負荷が高い可能性",
            "MIXED": "CPUとGPUの両方が高負荷の可能性",
            "FRAME_PACING": "フレームペーシングの乱れ",
            "FPS_LIMIT": "FPS上限が定められている可能性",
            "UNDETERMINED": "ボトルネックを特定できません",
        }[kind]

    @staticmethod
    def _summary(
        kind: DiagnosticKind,
        confidence: DiagnosticConfidence,
        *,
        fps_limit_cap: int | None = None,
    ) -> str:
        confidence_text = {
            "HIGH": "高い確度",
            "MEDIUM": "中程度の確度",
            "LOW": "低い確度",
        }[confidence]
        if kind == "FPS_LIMIT" and fps_limit_cap is not None:
            return (
                f"{confidence_text}で、フレーム間隔が{fps_limit_cap}Hz/FPS付近で安定しています。"
                "CPU/GPUのbusy比率が高くてもフレーム上限待ちを含む場合があるため、"
                "ゲーム内のFPS上限、V-Sync、ドライバ設定、省電力機能など、"
                "何らかの原因でFPS上限が定められている可能性があります。"
            )
        return {
            "CPU": f"{confidence_text}で、CPU側がフレーム生成の律速になっている可能性があります。",
            "GPU": f"{confidence_text}で、GPU側がフレーム生成の律速になっている可能性があります。",
            "MIXED": f"{confidence_text}で、CPUとGPUの両方に強い負荷が見られ、単一の原因に絞れません。",
            "FRAME_PACING": f"{confidence_text}で、一部のフレームだけ時間が長く、スタッターの可能性があります。",
            "FPS_LIMIT": f"{confidence_text}で、CPUとGPUの両方に負荷の余裕があります。ゲーム内のFPS上限、V-Sync、ドライバ設定、省電力機能など、何らかの原因でFPS上限が定められている可能性があります。",
            "UNDETERMINED": "取得できたデータだけでは、CPU/GPUのどちらが主因か判断できません。",
        }[kind]


@dataclass(frozen=True, slots=True)
class _DurationRatios:
    cpu: float | None
    gpu: float | None
    wait: float | None
    cpu_count: int
    gpu_count: int
    wait_count: int

    @property
    def has_any(self) -> bool:
        return any(value is not None for value in (self.cpu, self.gpu, self.wait))


__all__ = [
    "BottleneckAnalyzer",
    "BottleneckDiagnostic",
    "DiagnosticConfidence",
    "DiagnosticEvidence",
    "DiagnosticKind",
]
