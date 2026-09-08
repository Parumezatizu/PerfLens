"""Safe, deterministic local automation primitives.

This module deliberately evaluates data and writes bounded local summaries. It
does not execute a shell, change graphics settings, upload files, or mutate a
Run's Raw artifacts.
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from .domain import AnalysisReport, DerivedMetric, Environment, Event, Machine, Run
from .reanalysis import ReanalysisResult


class AutomationError(ValueError):
    """Raised when a local preset, rule, or export is invalid."""


RuleOperator = Literal["lt", "lte", "gt", "gte", "eq", "ne"]
RuleSeverity = Literal["info", "warning", "critical"]
RuleStatus = Literal["triggered", "clear", "unavailable"]

_PRESET_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_MAX_PRESET_FILE_BYTES = 64 * 1024
_MAX_RULE_FILE_BYTES = 256 * 1024
_MAX_RULES = 100
_MAX_EXPORT_METRICS = 256
_MAX_EXPORT_EVENTS = 256
_MAX_EXPORT_MAPPING_ITEMS = 64
_MAX_EXPORT_LIMITATIONS = 64
_MAX_EXPORT_TEXT = 512


@dataclass(frozen=True, slots=True)
class CapturePreset:
    """Named PresentMon flags that can be reused for repeatable captures."""

    preset_id: str
    label: str
    v2_metrics: bool = True
    terminate_on_process_exit: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.preset_id, str) or _PRESET_ID.fullmatch(self.preset_id) is None:
            raise AutomationError("preset_idは英数字で始まる1..64文字の識別子である必要があります")
        if not isinstance(self.label, str) or not self.label.strip() or len(self.label) > 128:
            raise AutomationError("labelは1..128文字の文字列である必要があります")
        if any(ord(character) < 0x20 or ord(character) == 0x7F for character in self.label):
            raise AutomationError("labelに制御文字は使用できません")
        if not isinstance(self.v2_metrics, bool) or not isinstance(self.terminate_on_process_exit, bool):
            raise AutomationError("CapturePresetのフラグはboolである必要があります")
        object.__setattr__(self, "preset_id", self.preset_id.strip())
        object.__setattr__(self, "label", self.label.strip())


@dataclass(frozen=True, slots=True)
class ThresholdRule:
    """A pure metric threshold; a match never triggers an external action."""

    rule_id: str
    metric_key: str
    operator: RuleOperator
    threshold: int | float
    severity: RuleSeverity = "warning"
    message: str | None = None

    def __post_init__(self) -> None:
        for name, value in (("rule_id", self.rule_id), ("metric_key", self.metric_key)):
            if not isinstance(value, str) or not value.strip() or len(value) > 128:
                raise AutomationError(f"{name}は1..128文字の文字列である必要があります")
        if self.operator not in {"lt", "lte", "gt", "gte", "eq", "ne"}:
            raise AutomationError("operatorが不正です")
        if (
            isinstance(self.threshold, bool)
            or not isinstance(self.threshold, (int, float))
            or not math.isfinite(float(self.threshold))
        ):
            raise AutomationError("thresholdは有限の数値である必要があります")
        if self.severity not in {"info", "warning", "critical"}:
            raise AutomationError("severityが不正です")
        if self.message is not None and (
            not isinstance(self.message, str) or len(self.message) > _MAX_EXPORT_TEXT
        ):
            raise AutomationError("messageは512文字以内の文字列またはNoneである必要があります")
        object.__setattr__(self, "rule_id", self.rule_id.strip())
        object.__setattr__(self, "metric_key", self.metric_key.strip())
        if self.message is not None:
            object.__setattr__(self, "message", self.message.strip())


@dataclass(frozen=True, slots=True)
class RuleEvaluation:
    """One deterministic threshold outcome."""

    rule_id: str
    metric_key: str
    operator: RuleOperator
    threshold: int | float
    observed_value: int | float | None
    status: RuleStatus
    severity: RuleSeverity
    message: str


def builtin_capture_presets() -> tuple[CapturePreset, ...]:
    """Return immutable presets shipped with PerfLens."""

    return (
        CapturePreset("standard", "標準（v2メトリクス）"),
        CapturePreset("compatibility", "互換（v2メトリクスなし）", v2_metrics=False),
    )


def get_capture_preset(preset_id: str) -> CapturePreset:
    """Resolve one built-in preset by stable ID."""

    for preset in builtin_capture_presets():
        if preset.preset_id == preset_id:
            return preset
    raise AutomationError(f"組み込みCapturePresetが見つかりません: {preset_id}")


def load_capture_preset(path: str | Path) -> CapturePreset:
    """Load one local JSON preset without evaluating executable content."""

    payload = _load_json_object(path, _MAX_PRESET_FILE_BYTES, "CapturePreset")
    allowed = {"preset_id", "label", "v2_metrics", "terminate_on_process_exit"}
    if set(payload) - allowed:
        raise AutomationError("CapturePresetに未対応の項目があります")
    try:
        return CapturePreset(**payload)  # type: ignore[arg-type]
    except (TypeError, AutomationError) as exc:
        if isinstance(exc, AutomationError):
            raise
        raise AutomationError("CapturePresetの項目が不正です") from exc


def load_threshold_rules(path: str | Path) -> tuple[ThresholdRule, ...]:
    """Load a bounded JSON rule list; no code or command strings are accepted."""

    payload = _load_json_object(path, _MAX_RULE_FILE_BYTES, "threshold rule")
    raw_rules = payload.get("rules")
    if not isinstance(raw_rules, list) or len(raw_rules) > _MAX_RULES:
        raise AutomationError(f"rulesは配列（最大{_MAX_RULES}件）である必要があります")
    allowed = {"rule_id", "metric_key", "operator", "threshold", "severity", "message"}
    rules: list[ThresholdRule] = []
    for raw in raw_rules:
        if not isinstance(raw, dict) or set(raw) - allowed:
            raise AutomationError("threshold ruleの形式が不正です")
        try:
            rules.append(ThresholdRule(**raw))  # type: ignore[arg-type]
        except (TypeError, AutomationError) as exc:
            if isinstance(exc, AutomationError):
                raise
            raise AutomationError("threshold ruleの項目が不正です") from exc
    _validate_unique_rule_ids(rules)
    return tuple(rules)


def evaluate_threshold_rules(
    report: AnalysisReport,
    rules: Iterable[ThresholdRule],
) -> tuple[RuleEvaluation, ...]:
    """Evaluate rules against a report without guessing missing metric values."""

    if not isinstance(report, AnalysisReport):
        raise AutomationError("reportはAnalysisReportである必要があります")
    try:
        normalized_rules = tuple(rules)
    except TypeError as exc:
        raise AutomationError("rulesはThresholdRuleのiterableである必要があります") from exc
    if not all(isinstance(rule, ThresholdRule) for rule in normalized_rules):
        raise AutomationError("rulesにThresholdRule以外の値があります")
    _validate_unique_rule_ids(normalized_rules)
    metrics: dict[str, DerivedMetric] = {}
    for metric in report.derived_metrics:
        if metric.key in metrics:
            raise AutomationError(f"reportのmetric keyが重複しています: {metric.key}")
        metrics[metric.key] = metric

    evaluations: list[RuleEvaluation] = []
    for rule in normalized_rules:
        metric = metrics.get(rule.metric_key)
        observed = metric.value if metric is not None else None
        if observed is None:
            status: RuleStatus = "unavailable"
        else:
            status = "triggered" if _compare(float(observed), rule.operator, float(rule.threshold)) else "clear"
        evaluations.append(
            RuleEvaluation(
                rule.rule_id,
                rule.metric_key,
                rule.operator,
                rule.threshold,
                observed,
                status,
                rule.severity,
                rule.message or f"{rule.metric_key} {rule.operator} {rule.threshold:g}",
            )
        )
    return tuple(evaluations)


def build_run_export(
    result: ReanalysisResult,
    *,
    rules: Iterable[ThresholdRule] = (),
) -> dict[str, object]:
    """Build a bounded JSON-safe summary without embedding Raw bytes or paths."""

    if not isinstance(result, ReanalysisResult):
        raise AutomationError("resultはReanalysisResultである必要があります")
    manifest = result.manifest
    run = manifest.run
    if not isinstance(run, Run) or result.dataset.run_id != run.run_id or result.report.run_id != run.run_id:
        raise AutomationError("ReanalysisResultのRun provenanceが不正です")
    metrics = sorted(result.report.derived_metrics, key=lambda item: item.key)
    if len({metric.key for metric in metrics}) != len(metrics):
        raise AutomationError("export対象のmetric keyが重複しています")
    events = sorted(result.report.events, key=lambda item: (item.timestamp_ns, item.event_id))
    evaluations = evaluate_threshold_rules(result.report, rules)
    return {
        "schema_version": 1,
        "run": _run_json(run),
        "environment": _environment_json(manifest.environment),
        "machine": _machine_json(manifest.machine),
        "raw": {
            "artifact_ids": sorted(artifact.artifact_id for artifact in manifest.artifacts),
            "raw_bytes_embedded": False,
        },
        "normalization": {
            "schema_version": result.dataset.schema_version,
            "sample_count": len(result.dataset.samples),
            "event_count": len(result.dataset.events),
            "source_artifact_ids": sorted(result.dataset.source_artifact_ids),
        },
        "analysis": {
            "engine_version": result.report.engine_version,
            "definition_version": result.report.definition_version,
            "metric_count": len(metrics),
            "metrics": [_metric_json(metric) for metric in metrics[:_MAX_EXPORT_METRICS]],
            "metrics_omitted": max(0, len(metrics) - _MAX_EXPORT_METRICS),
            "events": [_event_json(event) for event in events[:_MAX_EXPORT_EVENTS]],
            "events_omitted": max(0, len(events) - _MAX_EXPORT_EVENTS),
            "limitations": [str(item)[:_MAX_EXPORT_TEXT] for item in result.report.limitations[:_MAX_EXPORT_LIMITATIONS]],
            "limitations_omitted": max(0, len(result.report.limitations) - _MAX_EXPORT_LIMITATIONS),
        },
        "threshold_rules": [_evaluation_json(item) for item in evaluations],
    }


def write_json_export(
    path: str | Path,
    payload: Mapping[str, object],
    *,
    protected_roots: Iterable[str | Path] = (),
) -> Path:
    """Atomically write one local JSON export; never invokes a shell."""

    if not isinstance(payload, Mapping):
        raise AutomationError("payloadはMappingである必要があります")
    try:
        candidate = Path(path).expanduser()
        if candidate.is_symlink():
            raise AutomationError("export先にsymlinkは指定できません")
        output = candidate.resolve()
        if output.is_symlink() or (output.exists() and output.is_dir()):
            raise AutomationError("export先には通常のファイルパスを指定してください")
        for root in protected_roots:
            protected = Path(root).expanduser().resolve()
            if output == protected or output.is_relative_to(protected):
                raise AutomationError("export先をRaw/Platform保存領域の配下には指定できません")
        output.parent.mkdir(parents=True, exist_ok=True)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        if isinstance(exc, AutomationError):
            raise
        raise AutomationError(f"export先を準備できません: {path}") from exc
    temporary = None
    try:
        fd, temporary = tempfile.mkstemp(prefix=f".{output.name}.", suffix=".tmp", dir=output.parent)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, output)
        temporary = None
    except (OSError, TypeError, ValueError) as exc:
        raise AutomationError(f"JSON exportを書き込めません: {output}") from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return output


def _compare(value: float, operator: RuleOperator, threshold: float) -> bool:
    return {
        "lt": value < threshold,
        "lte": value <= threshold,
        "gt": value > threshold,
        "gte": value >= threshold,
        "eq": value == threshold,
        "ne": value != threshold,
    }[operator]


def _validate_unique_rule_ids(rules: Iterable[ThresholdRule]) -> None:
    ids = [rule.rule_id for rule in rules]
    if len(ids) != len(set(ids)):
        raise AutomationError("threshold ruleのrule_idが重複しています")


def _load_json_object(path: str | Path, max_bytes: int, label: str) -> dict[str, object]:
    try:
        source = Path(path).expanduser()
        if source.is_symlink() or source.stat().st_size > max_bytes:
            raise AutomationError(f"{label}ファイルが不正または大きすぎます")
        payload = json.loads(source.read_text(encoding="utf-8"))
    except AutomationError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise AutomationError(f"{label}ファイルを読み込めません: {path}") from exc
    if not isinstance(payload, dict):
        raise AutomationError(f"{label}のJSONルートはオブジェクトである必要があります")
    return payload


def _run_json(run: Run) -> dict[str, object]:
    return {
        "run_id": run.run_id,
        "state": run.state,
        "started_at": _datetime_json(run.started_at),
        "ended_at": _datetime_json(run.ended_at),
        "environment_id": run.environment_id,
        "machine_id": run.machine_id,
        "collector_id": run.collector_id,
        "schema_version": run.schema_version,
    }


def _environment_json(environment: Environment | None) -> dict[str, object] | None:
    if environment is None:
        return None
    return {
        "environment_id": environment.environment_id,
        "application_name": environment.application_name,
        "application_version": environment.application_version,
        "graphics_api": environment.graphics_api,
        "resolution": environment.resolution,
        "settings": _bounded_mapping(environment.settings),
        "attributes": _bounded_mapping(environment.attributes),
    }


def _machine_json(machine: Machine | None) -> dict[str, object] | None:
    if machine is None:
        return None
    return {
        "machine_id": machine.machine_id,
        "platform": machine.platform,
        "cpu_model": machine.cpu_model,
        "gpu_model": machine.gpu_model,
        "memory_bytes": machine.memory_bytes,
        "os_name": machine.os_name,
        "os_version": machine.os_version,
        "driver_version": machine.driver_version,
        "attributes": _bounded_mapping(machine.attributes),
    }


def _metric_json(metric: DerivedMetric) -> dict[str, object]:
    return {
        "metric_id": metric.metric_id,
        "key": metric.key,
        "value": metric.value,
        "unit": metric.unit,
        "scope": metric.scope,
        "definition_version": metric.definition_version,
        "confidence": metric.confidence,
        "evidence_artifact_ids": list(metric.evidence_artifact_ids),
        "evidence_event_ids": list(metric.evidence_event_ids),
    }


def _event_json(event: Event) -> dict[str, object]:
    return {
        "event_id": event.event_id,
        "kind": event.kind,
        "timestamp_ns": event.timestamp_ns,
        "duration_ns": event.duration_ns,
        "attributes": _bounded_mapping(event.attributes),
        "source_artifact_id": event.source_artifact_id,
        "derived": event.derived,
    }


def _evaluation_json(evaluation: RuleEvaluation) -> dict[str, object]:
    return {
        "rule_id": evaluation.rule_id,
        "metric_key": evaluation.metric_key,
        "operator": evaluation.operator,
        "threshold": evaluation.threshold,
        "observed_value": evaluation.observed_value,
        "status": evaluation.status,
        "severity": evaluation.severity,
        "message": evaluation.message,
    }


def _bounded_mapping(values: Mapping[str, str]) -> dict[str, str]:
    return {
        str(key)[:_MAX_EXPORT_TEXT]: str(value)[:_MAX_EXPORT_TEXT]
        for key, value in sorted(values.items(), key=lambda item: item[0])[:_MAX_EXPORT_MAPPING_ITEMS]
    }


def _datetime_json(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


__all__ = [
    "AutomationError",
    "CapturePreset",
    "RuleEvaluation",
    "ThresholdRule",
    "build_run_export",
    "builtin_capture_presets",
    "evaluate_threshold_rules",
    "get_capture_preset",
    "load_capture_preset",
    "load_threshold_rules",
    "write_json_export",
]
