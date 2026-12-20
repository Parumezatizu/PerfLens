"""Plain-language presentation of one frame-time analysis.

This module turns the deterministic analysis objects into a view model that a
GUI or CLI can render without re-implementing thresholds, formatting, or
recommendations.  It is deliberately source-neutral: a live session, an
imported PresentMon CSV, and the bundled sample all produce the same shape.

The recommendations are heuristic hints, not causal claims.  They never imply
that PerfLens identified a game process or a root cause with certainty.
"""

from __future__ import annotations

import csv
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

from .activity import filter_capture_activity
from .analysis import AnalysisPipeline, AnalysisResult
from .csv_reader import CsvReader
from .diagnostics import BottleneckAnalyzer, BottleneckDiagnostic
from .models import CaptureData, CaptureQuality, DetectedColumns, FrameSample, QualityIssue

MAX_CHART_POINTS = 800
MAX_REPORT_TEXT = 4000
MAX_CSV_BYTES = 256 * 1024 * 1024


class PresentationError(ValueError):
    """Raised when a capture cannot be turned into a safe presentation."""


@dataclass(frozen=True, slots=True)
class PresentationMetric:
    """One headline metric with a short explanation."""

    key: str
    label: str
    value: float | int | None
    unit: str
    hint: str

    @property
    def display(self) -> str:
        if self.value is None:
            return "--"
        if isinstance(self.value, int):
            return str(self.value)
        return f"{self.value:.1f}"


@dataclass(frozen=True, slots=True)
class PresentationPoint:
    """One bounded chart point."""

    time_seconds: float
    frame_time_ms: float
    stutter_candidate: bool


@dataclass(frozen=True, slots=True)
class AnalysisPresentation:
    """Everything a result screen needs, in user-facing language."""

    title: str
    summary: str
    confidence_label: str
    source_label: str
    metrics: tuple[PresentationMetric, ...]
    evidence: tuple[str, ...]
    limitations: tuple[str, ...]
    recommendations: tuple[str, ...]
    points: tuple[PresentationPoint, ...]
    total_samples: int
    shown_samples: int
    frame_time_p95_ms: float | None
    stutter_count: int
    warnings: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    path: Path | None = None
    kind: str = "analysis"

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-ready, Raw-free summary."""

        return {
            "schema_version": 1,
            "kind": self.kind,
            "title": self.title,
            "summary": self.summary,
            "confidence": self.confidence_label,
            "source": self.source_label,
            "metrics": [
                {
                    "key": metric.key,
                    "label": metric.label,
                    "value": metric.value,
                    "unit": metric.unit,
                    "hint": metric.hint,
                }
                for metric in self.metrics
            ],
            "evidence": list(self.evidence),
            "limitations": list(self.limitations),
            "recommendations": list(self.recommendations),
            "total_samples": self.total_samples,
            "stutter_count": self.stutter_count,
            "frame_time_p95_ms": self.frame_time_p95_ms,
            "warnings": list(self.warnings),
            "notes": list(self.notes),
            "path": self.path.name if self.path is not None else None,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    def to_markdown(self) -> str:
        """Render a compact shareable report (no Raw rows)."""

        lines = [
            "# PerfLens 解析レポート",
            "",
            f"- 対象: {_bounded(self.source_label)}",
            f"- 判定: {_bounded(self.title)}",
            f"- 確信度: {_bounded(self.confidence_label)}",
            f"- フレーム数: {self.total_samples:,}",
            "",
            "## 結論",
            "",
            _bounded(self.summary),
            "",
            "## 主要指標",
            "",
            "| 指標 | 値 | 補足 |",
            "| --- | --- | --- |",
        ]
        for metric in self.metrics:
            lines.append(
                f"| {_bounded(metric.label)} | {metric.display} {_bounded(metric.unit)} | {_bounded(metric.hint)} |"
            )
        if self.recommendations:
            lines.extend(["", "## 次に試すこと", ""])
            lines.extend(f"- {_bounded(item)}" for item in self.recommendations)
        if self.evidence:
            lines.extend(["", "## 根拠", ""])
            lines.extend(f"- {_bounded(item)}" for item in self.evidence)
        if self.limitations:
            lines.extend(["", "## 注意点", ""])
            lines.extend(f"- {_bounded(item)}" for item in self.limitations)
        if self.warnings or self.notes:
            lines.extend(["", "## 補足", ""])
            lines.extend(f"- {_bounded(item)}" for item in (*self.notes, *self.warnings))
        lines.extend(
            [
                "",
                "---",
                "このレポートは計測値の傾向を示すもので、原因を確定するものではありません。",
            ]
        )
        return "\n".join(lines)


_CONFIDENCE_LABELS = {"HIGH": "高", "MEDIUM": "中", "LOW": "低"}


def _bounded(text: str) -> str:
    if not isinstance(text, str):
        text = str(text)
    text = " ".join(text.split())
    if len(text) > MAX_REPORT_TEXT:
        return text[: MAX_REPORT_TEXT - 1] + "…"
    return text


def _build_metrics(result: AnalysisResult) -> tuple[PresentationMetric, ...]:
    summary = result.summary
    return (
        PresentationMetric(
            "average_fps",
            "平均FPS",
            float(summary.average_fps),
            "FPS",
            "計測区間の平均。数字が高いほど滑らかです。",
        ),
        PresentationMetric(
            "one_percent_low",
            "1% Low",
            float(summary.one_percent_low_fps),
            "FPS",
            "最も重い1%のフレームだけで見たFPS。平均との差が大きいほど引っかかりがあります。",
        ),
        PresentationMetric(
            "p95",
            "95%フレーム時間",
            float(summary.frame_time_p95_ms),
            "ms",
            "全体の95%がこの時間以内に描画された目安。小さいほど安定しています。",
        ),
        PresentationMetric(
            "stutters",
            "スタッター候補",
            len(result.stutter_candidates),
            "件",
            "通常より極端に長いフレーム。原因の確定ではなく、確認する候補です。",
        ),
    )


def _downsample(
    capture: CaptureData,
    stutters: Sequence,
    limit: int = MAX_CHART_POINTS,
) -> tuple[PresentationPoint, ...]:
    samples = capture.samples
    if not samples:
        return ()
    stutter_indices = {item.frame_index for item in stutters}
    if len(samples) <= limit:
        selected = samples
    else:
        # Keep a readable baseline shape and reserve room for rare spikes.
        # A pathological capture where most frames are stutters must still
        # produce a bounded chart.
        base_limit = max(1, limit * 4 // 5)
        stride = max(1, math.ceil(len(samples) / base_limit))
        picked: dict[int, FrameSample] = {}
        for index in range(0, len(samples), stride):
            picked[index] = samples[index]
        remaining = max(0, limit - len(picked))
        if remaining:
            ordered = sorted(index for index in stutter_indices if 0 <= index < len(samples))
            if len(ordered) > remaining:
                step = max(1, math.ceil(len(ordered) / remaining))
                ordered = ordered[::step][:remaining]
            for index in ordered:
                picked[index] = samples[index]
        selected = tuple(picked[index] for index in sorted(picked))
    return tuple(
        PresentationPoint(
            time_seconds=sample.time_seconds,
            frame_time_ms=sample.frame_time_ms,
            stutter_candidate=sample.frame_index in stutter_indices,
        )
        for sample in selected
    )


def _recommendations(
    capture: CaptureData,
    result: AnalysisResult,
    diagnostic: BottleneckDiagnostic,
    *,
    kind: str = "analysis",
) -> tuple[str, ...]:
    summary = result.summary
    items: list[str] = []
    missing = set(result.missing_telemetry)
    if {"cpu_busy", "gpu_busy"} & missing:
        if kind == "csv":
            items.append(
                "CSVにCPU/GPU使用率の列がありません。PresentMon v2のCPUBusy/GPUBusy(ms)や"
                "使用率(%)を含めて再取得すると、負荷の内訳まで表示できます。"
            )
        else:
            items.append(
                "CPU/GPU使用率が記録されていません。計測設定を「軽量（PresentMon）」または「WPR診断」にすると、次回は負荷の内訳まで表示できます。"
            )
    if summary.frame_count < 60:
        items.append(
            "フレーム数が少なめです。30秒以上を目安に、同じ場面をもう一度計測すると判定が安定します。"
        )
    if diagnostic.kind == "GPU":
        items.append(
            "GPU負荷が高い状態です。解像度、画質プリセット、レイトレーシング、フレーム上限の順に1つだけ変えて再計測してください。"
        )
    elif diagnostic.kind == "CPU":
        items.append(
            "CPU負荷が高い状態です。ゲーム中の常駐アプリ、配信ソフト、ブラウザのタブを減らして再計測してください。"
        )
    elif diagnostic.kind == "MIXED":
        items.append(
            "CPUとGPUの両方が高負荷です。まず画質を1段下げ、次に常駐アプリを減らすと切り分けやすくなります。"
        )
    elif diagnostic.kind == "FRAME_PACING":
        items.append(
            "フレーム時間が周期的に乱れています。V-Sync、可変リフレッシュ、フレーム上限、シェーダーコンパイルの有無を確認してください。"
        )
    elif diagnostic.kind == "FPS_LIMIT":
        items.append(
            "CPU/GPUには負荷の余裕があります。ゲーム内のFPS上限、V-Sync、GPUドライバのフレームレート制限、"
            "Windowsの電源・省電力設定を確認し、上限を外して同じ場面で再計測してください。"
        )
    else:
        items.append(
            "データだけではCPU/GPUの主因を絞れません。CPU/GPU使用率を含む計測にするか、"
            "より長い区間を同じ場面で記録してください。"
        )
    if result.stutter_candidates:
        items.append(
            "スタッター候補が発生した時刻をメモし、その瞬間の操作（移動、戦闘、画面切替）と照らし合わせてください。"
        )
    if summary.frame_time_p95_ms and summary.frame_time_p50_ms:
        ratio = summary.frame_time_p95_ms / summary.frame_time_p50_ms
        if ratio >= 1.5:
            items.append(
                "平均だけでなく1% Lowと95%フレーム時間に差があります。体感の引っかかりはこの重いフレームが原因かもしれません。"
            )
    items.append(
        "設定を1つ変えたら、同じゲーム・同じ場面・同じ時間帯でもう一度計測し、保存済みの計測と比較してください。"
    )
    seen: set[str] = set()
    unique: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return tuple(unique)


def build_presentation(
    capture: CaptureData,
    analysis: AnalysisResult,
    diagnostic: BottleneckDiagnostic,
    *,
    source_label: str | None = None,
    warnings: Iterable[str] = (),
    notes: Iterable[str] = (),
    path: Path | None = None,
    kind: str = "analysis",
) -> AnalysisPresentation:
    """Build the user-facing view model from already-computed objects."""

    if not isinstance(capture, CaptureData) or not capture.samples:
        raise PresentationError("表示できるフレームがありません")
    if not isinstance(analysis, AnalysisResult) or not isinstance(diagnostic, BottleneckDiagnostic):
        raise PresentationError("解析結果の型が不正です")
    if path is not None and not isinstance(path, Path):
        path = Path(path)
    points = _downsample(capture, analysis.stutter_candidates)
    evidence = tuple(_bounded(item.message) for item in diagnostic.evidence[:8])
    limitations = tuple(_bounded(item) for item in diagnostic.limitations[:8])
    return AnalysisPresentation(
        title=diagnostic.title,
        summary=diagnostic.summary,
        confidence_label=_CONFIDENCE_LABELS.get(diagnostic.confidence, diagnostic.confidence),
        source_label=source_label or str(capture.source_path),
        metrics=_build_metrics(analysis),
        evidence=evidence,
        limitations=limitations,
        recommendations=_recommendations(capture, analysis, diagnostic, kind=kind),
        points=points,
        total_samples=len(capture.samples),
        shown_samples=len(points),
        frame_time_p95_ms=analysis.summary.frame_time_p95_ms,
        stutter_count=len(analysis.stutter_candidates),
        warnings=tuple(_bounded(item) for item in warnings),
        notes=tuple(_bounded(item) for item in notes),
        path=path,
        kind=kind,
    )


_PMCAP_NAME = re.compile(
    r"^pmcap-(?P<application>.+)-(?P<date>\d{6})-(?P<time>\d{6})$",
    re.IGNORECASE,
)
_LOCAL_STAMP_NAME = re.compile(r"-(?P<date>\d{6})-(?P<time>\d{6})$")
_UTC_STAMP_NAME = re.compile(r"-(?P<date>\d{8})T(?P<time>\d{6})Z$")


def _csv_application(path: Path) -> str:
    """First ``Application`` cell of a frame CSV, read with a hard bound."""

    try:
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as stream:
            rows = csv.reader(stream)
            header = next(rows, [])
            columns = [cell.strip().casefold() for cell in header]
            if "application" not in columns:
                return ""
            index = columns.index("application")
            row = next(rows, [])
    except (OSError, csv.Error):
        return ""
    value = " ".join((row[index] if index < len(row) else "").split())
    if not value or value.casefold() in {"-", "none", "null"}:
        return ""
    return value[:80]


def _capture_stamp(path: Path) -> str:
    """Capture time encoded in the file name, formatted for display."""

    stem = path.stem
    match = _UTC_STAMP_NAME.search(stem)
    if match:
        try:
            moment = datetime.strptime(
                match.group("date") + match.group("time"), "%Y%m%d%H%M%S"
            ).replace(tzinfo=timezone.utc)
        except ValueError:
            moment = None
        if moment is not None:
            return moment.astimezone().strftime("%Y-%m-%d %H:%M")
    match = _LOCAL_STAMP_NAME.search(stem)
    if match:
        try:
            moment = datetime.strptime(
                match.group("date") + match.group("time"), "%y%m%d%H%M%S"
            )
        except ValueError:
            moment = None
        if moment is not None:
            return moment.strftime("%Y-%m-%d %H:%M")
    return ""


def capture_display_label(path: str | Path) -> str:
    """User-facing capture name: which application, then when it ran.

    ``pmcap-r5apex_dx12.exe-260822-214519.csv`` becomes
    ``r5apex_dx12.exe · 2026-08-22 21:45``.  The application comes from the
    CSV ``Application`` column when it exists, otherwise from the capture
    file name.  Names that carry neither stay unchanged.
    """

    selected = Path(path)
    application = _csv_application(selected)
    match = _PMCAP_NAME.match(selected.stem)
    if not application and match:
        application = " ".join(match.group("application").split())
    stamp = _capture_stamp(selected)
    if application and not stamp:
        try:
            stamp = datetime.fromtimestamp(selected.stat().st_mtime).strftime(
                "%Y-%m-%d %H:%M"
            )
        except OSError:
            stamp = ""
    if application and stamp:
        return f"{application} · {stamp}"
    if application:
        return application
    return selected.name


def analyze_capture_file(
    path: str | Path,
    *,
    reader: CsvReader | None = None,
    pipeline: AnalysisPipeline | None = None,
    analyzer: BottleneckAnalyzer | None = None,
    source_label: str | None = None,
) -> AnalysisPresentation:
    """Analyze one PresentMon-compatible CSV without starting a capture."""

    presentation, _capture, _analysis = analyze_capture_file_with_data(
        path,
        reader=reader,
        pipeline=pipeline,
        analyzer=analyzer,
        source_label=source_label,
    )
    return presentation


def analyze_capture_file_with_data(
    path: str | Path,
    *,
    reader: CsvReader | None = None,
    pipeline: AnalysisPipeline | None = None,
    analyzer: BottleneckAnalyzer | None = None,
    source_label: str | None = None,
) -> tuple[AnalysisPresentation, CaptureData, AnalysisResult]:
    """Analyze one CSV and also return the capture/analysis for event checks."""

    selected = Path(path).expanduser()
    if not selected.is_file():
        raise PresentationError(f"CSVが見つかりません: {selected}")
    try:
        size = selected.stat().st_size
    except OSError as exc:
        raise PresentationError(f"CSVの情報を読み取れません: {selected}") from exc
    if size > MAX_CSV_BYTES:
        raise PresentationError(
            f"CSVが大きすぎます（{size / (1024 * 1024):.1f} MiB）。"
            f"{MAX_CSV_BYTES // (1024 * 1024)} MiB以下のCSVを使用してください"
        )
    try:
        capture = (reader or CsvReader(allow_truncated_final_row=True)).read(selected)
        activity = filter_capture_activity(capture)
        capture = activity.capture
        analysis = (pipeline or AnalysisPipeline()).run(capture)
        diagnostic = (analyzer or BottleneckAnalyzer()).analyze(capture, analysis)
    except PresentationError:
        raise
    except Exception as exc:
        raise PresentationError(f"CSVを解析できません: {exc}") from exc
    notes = (
        "読み込んだCSVを解析しました。計測条件（ゲーム設定・解像度・時間帯）は、このCSVを作成したときと同じ条件です。",
    )
    warnings = (activity.report.note,) if activity.report.note else ()
    return (
        build_presentation(
            capture,
            analysis,
            diagnostic,
            source_label=source_label or selected.name,
            warnings=warnings,
            notes=notes,
            path=selected.resolve(),
            kind="csv",
        ),
        capture,
        analysis,
    )


def build_demo_capture() -> CaptureData:
    """Create a deterministic sample capture so the GUI works without a game.

    The pattern intentionally contains a few long frames so the result screen
    demonstrates stutter detection.  No file is written.
    """

    samples: list[FrameSample] = []
    frame_count = 1800
    time_seconds = 0.0
    for index in range(frame_count):
        # 90 fps baseline with a mild saw-tooth and three scene-hit stutters.
        frame_ms = 11.11 + (index % 30) * 0.02
        if index in {420, 421, 900, 1260}:
            frame_ms += 26.0
        time_seconds += frame_ms / 1000.0
        samples.append(
            FrameSample(
                frame_index=index,
                frame_time_ms=frame_ms,
                time_seconds=time_seconds,
                cpu_busy_ms=6.2 + (index % 17) * 0.03,
                gpu_busy_ms=9.6 + (index % 23) * 0.04,
                gpu_wait_ms=0.8 + (index % 5) * 0.05,
            )
        )
    columns = DetectedColumns(
        frame_time="MsBetweenPresents",
        frame_time_unit="milliseconds",
        time_seconds="TimeInSeconds",
        time_unit="seconds",
        time_reference="start",
        cpu_busy_ms="MsCPUBusy",
        gpu_busy_ms="MsGPUBusy",
        gpu_wait_ms="MsGPUWait",
        frame_time_semantics="present_interval",
    )
    issues = (QualityIssue(row_number=0, code="sample_data"),)
    return CaptureData(
        source_path=Path("<sample>"),
        columns=columns,
        samples=tuple(samples),
        quality=CaptureQuality(
            total_row_count=frame_count,
            issues=issues,
            identity_status="unknown",
        ),
    )


def build_demo_presentation() -> AnalysisPresentation:
    """Return the bundled sample analysis used by the GUI's "try it" action."""

    capture = build_demo_capture()
    analysis = AnalysisPipeline().run(capture)
    diagnostic = BottleneckAnalyzer().analyze(capture, analysis)
    return build_presentation(
        capture,
        analysis,
        diagnostic,
        source_label="サンプルデータ（ゲーム不要）",
        notes=(
            "これは画面と判定の流れを確認するための合成データです。実際のゲーム性能ではありません。",
        ),
        kind="sample",
    )


__all__ = [
    "AnalysisPresentation",
    "PresentationError",
    "PresentationMetric",
    "PresentationPoint",
    "analyze_capture_file",
    "build_demo_capture",
    "build_demo_presentation",
    "build_presentation",
]
