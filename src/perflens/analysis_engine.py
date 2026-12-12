"""Source-neutral deterministic analysis facade."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Mapping

from .analysis import AnalysisPipeline, AnalysisResult
from .domain import AnalysisReport, DerivedMetric, Environment, Event, NormalizedDataset, Run
from .metrics import ANALYSIS_DEFINITION_VERSION, get_metric_definition
from .models import CaptureData, DetectedColumns, FrameSample


class DeterministicAnalysisEngine:
    """Adapt canonical samples to the existing deterministic analysis pipeline."""

    engine_version = "perflens-analysis-engine-v1"
    definition_version = ANALYSIS_DEFINITION_VERSION

    def __init__(self, pipeline: AnalysisPipeline | None = None) -> None:
        self._pipeline = pipeline or AnalysisPipeline()

    def analyze(self, run: Run, dataset: NormalizedDataset, environment: Environment) -> AnalysisReport:
        self._validate_inputs(run, dataset, environment)
        capture = self._to_capture_data(dataset)
        result = self._pipeline.run(capture)
        return self.build_report(run, dataset, result)

    def build_report(
        self, run: Run, dataset: NormalizedDataset, result: AnalysisResult
    ) -> AnalysisReport:
        """Serialize the analysis of this dataset without sorting the frames again."""
        stutter_events = tuple(
            Event(
                event_id=_stable_id("event", f"{run.run_id}:stutter:{candidate.frame_index}"),
                run_id=run.run_id,
                kind="stutter_candidate",
                timestamp_ns=dataset.samples[candidate.frame_index].timestamp_ns,
                attributes={
                    "frame_index": str(candidate.frame_index),
                    "time_seconds": str(dataset.samples[candidate.frame_index].timestamp_ns / 1_000_000_000),
                    "frame_time_ms": str(candidate.frame_time_ms),
                    "threshold_ms": str(result.summary.stutter_threshold_ms),
                },
                derived=True,
            )
            for candidate in result.stutter_candidates
        )
        input_event_ids = tuple(event.event_id for event in dataset.events)
        if len(input_event_ids) != len(set(input_event_ids)):
            raise ValueError("NormalizedDataset.eventsに重複したevent_idがあります")
        stutter_event_ids = tuple(event.event_id for event in stutter_events)
        if set(input_event_ids) & set(stutter_event_ids):
            raise ValueError("入力Eventとderived Eventのevent_idが衝突しています")
        event_ids = tuple(event.event_id for event in stutter_events)
        summary = result.summary
        values: Mapping[str, int | float | None] = {
            "average_fps": summary.average_fps,
            "frame_time_p50_ms": summary.frame_time_p50_ms,
            "frame_time_p95_ms": summary.frame_time_p95_ms,
            "frame_time_p99_ms": summary.frame_time_p99_ms,
            "one_percent_low_fps": summary.one_percent_low_fps,
            "zero_one_percent_low_fps": summary.zero_one_percent_low_fps,
            "cpu_busy_average_percent": summary.cpu_busy_average_percent,
            "gpu_busy_average_percent": summary.gpu_busy_average_percent,
            "cpu_busy_average_ms": summary.cpu_busy_average_ms,
            "gpu_busy_average_ms": summary.gpu_busy_average_ms,
            "gpu_wait_average_ms": summary.gpu_wait_average_ms,
            "frame_count": summary.frame_count,
            # NormalizedDataset intentionally does not expose source parser
            # skip counts yet. Do not turn that absence into a false zero.
            "skipped_row_count": None,
            "stutter_threshold_ms": summary.stutter_threshold_ms,
        }
        metrics = tuple(
            DerivedMetric(
                metric_id=_stable_id("metric", f"{run.run_id}:{key}"),
                run_id=run.run_id,
                key=key,
                value=value,
                unit=get_metric_definition(key).unit,
                scope=get_metric_definition(key).scope,
                definition_version=get_metric_definition(key).definition_version,
                evidence_artifact_ids=dataset.source_artifact_ids,
                evidence_event_ids=event_ids if key == "stutter_threshold_ms" else (),
                confidence="high" if value is not None else "unknown",
            )
            for key, value in values.items()
        )
        limitations = tuple(
            [f"missing telemetry: {name}" for name in result.missing_telemetry]
            + ["skipped_row_count is unavailable at the NormalizedDataset boundary"]
            + (["normalized input events are preserved but not automatically attributed to metrics"] if dataset.events else [])
            + (["provenance不足: source_artifact_idsが空です"] if not dataset.source_artifact_ids else [])
        )
        return AnalysisReport(
            run_id=run.run_id,
            derived_metrics=metrics,
            events=dataset.events + stutter_events,
            engine_version=self.engine_version,
            definition_version=self.definition_version,
            limitations=limitations,
        )

    @staticmethod
    def _validate_inputs(run: Run, dataset: NormalizedDataset, environment: Environment) -> None:
        if not isinstance(run, Run) or not isinstance(dataset, NormalizedDataset) or not isinstance(environment, Environment):
            raise ValueError("run、dataset、environmentは対応するドメイン型である必要があります")
        if run.run_id != dataset.run_id:
            raise ValueError("run.run_idとdataset.run_idが一致しません")
        if run.environment_id != environment.environment_id:
            raise ValueError("run.environment_idとenvironment.environment_idが一致しません")
        if not dataset.samples:
            raise ValueError("解析対象のNormalizedDatasetが空です")

    @staticmethod
    def _to_capture_data(dataset: NormalizedDataset) -> CaptureData:
        allowed_units = {
            "frame_time": "ms",
            "cpu_busy": "%",
            "gpu_busy": "%",
            "cpu_busy_time": "ms",
            "gpu_busy_time": "ms",
            "gpu_wait": "ms",
        }
        samples: list[FrameSample] = []
        has_cpu_busy = has_gpu_busy = has_cpu_busy_time = has_gpu_busy_time = has_gpu_wait = False
        for index, sample in enumerate(dataset.samples):
            unknown = set(sample.values) - set(allowed_units)
            if unknown:
                raise ValueError(f"未知のcanonical metricです: {sorted(unknown)!r}")
            if "frame_time" not in sample.values:
                raise ValueError(f"sample {sample.sample_id}にframe_timeがありません")
            for key, value in sample.values.items():
                expected = allowed_units[key]
                if sample.units.get(key) != expected:
                    raise ValueError(f"metric {key}のunitは{expected}である必要があります")
            has_cpu_busy = has_cpu_busy or "cpu_busy" in sample.values
            has_gpu_busy = has_gpu_busy or "gpu_busy" in sample.values
            has_cpu_busy_time = has_cpu_busy_time or "cpu_busy_time" in sample.values
            has_gpu_busy_time = has_gpu_busy_time or "gpu_busy_time" in sample.values
            has_gpu_wait = has_gpu_wait or "gpu_wait" in sample.values
            samples.append(
                FrameSample(
                    frame_index=index,
                    frame_time_ms=sample.values["frame_time"],
                    time_seconds=sample.timestamp_ns / 1_000_000_000,
                    cpu_busy_percent=sample.values.get("cpu_busy"),
                    gpu_busy_percent=sample.values.get("gpu_busy"),
                    cpu_busy_ms=sample.values.get("cpu_busy_time"),
                    gpu_busy_ms=sample.values.get("gpu_busy_time"),
                    gpu_wait_ms=sample.values.get("gpu_wait"),
                )
            )
        return CaptureData(
            source_path=Path("normalized"),
            columns=DetectedColumns(
                frame_time="frame_time",
                frame_time_unit="milliseconds",
                time_seconds="timestamp_ns",
                cpu_busy_percent="cpu_busy" if has_cpu_busy else None,
                gpu_busy_percent="gpu_busy" if has_gpu_busy else None,
                gpu_wait_ms="gpu_wait" if has_gpu_wait else None,
                cpu_busy_ms="cpu_busy_time" if has_cpu_busy_time else None,
                gpu_busy_ms="gpu_busy_time" if has_gpu_busy_time else None,
                time_unit="seconds",
                time_reference="run_monotonic",
            ),
            samples=tuple(samples),
        )


def _stable_id(prefix: str, value: str) -> str:
    candidate = f"{prefix}:{value}"
    if len(candidate) <= 128:
        return candidate
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"


__all__ = ["DeterministicAnalysisEngine"]
