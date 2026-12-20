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

from .comparison import ComparisonWarning, MetricComparison
from .domain import AnalysisReport, DerivedMetric, Environment, Event, Machine, Run
from .edition import supports_wpr_diagnostics
from .reanalysis import ReanalysisResult
from .visualization import ComparisonView


class AutomationError(ValueError):
    """Raised when a local preset, rule, or export is invalid."""


RuleOperator = Literal["lt", "lte", "gt", "gte", "eq", "ne"]
RuleSeverity = Literal["info", "warning", "critical"]
RuleStatus = Literal["triggered", "clear", "unavailable"]
DiagnosticsMode = Literal["off", "stutter_light"]

_PRESET_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_MAX_PRESET_FILE_BYTES = 64 * 1024
_MAX_RULE_FILE_BYTES = 256 * 1024
_MAX_RULES = 100
_MAX_EXPORT_METRICS = 256
_MAX_EXPORT_EVENTS = 256
_MAX_EXPORT_MAPPING_ITEMS = 64
_MAX_EXPORT_LIMITATIONS = 64
_MAX_EXPORT_TEXT = 512
_MAX_COMPARISON_WARNINGS = 64
_MAX_TEXT_EXPORT_CHARS = 1024 * 1024


@dataclass(frozen=True, slots=True)
class CapturePreset:
    """Named capture settings that can be reused for repeatable measurements."""

    preset_id: str
    label: str
    v2_metrics: bool = True
    terminate_on_process_exit: bool = True
    diagnostics_mode: DiagnosticsMode = "off"

    def __post_init__(self) -> None:
        if not isinstance(self.preset_id, str) or _PRESET_ID.fullmatch(self.preset_id) is None:
            raise AutomationError("preset_idは英数字で始まる1..64文字の識別子である必要があります")
        if not isinstance(self.label, str) or not self.label.strip() or len(self.label) > 128:
            raise AutomationError("labelは1..128文字の文字列である必要があります")
        if any(ord(character) < 0x20 or ord(character) == 0x7F for character in self.label):
            raise AutomationError("labelに制御文字は使用できません")
        if not isinstance(self.v2_metrics, bool) or not isinstance(self.terminate_on_process_exit, bool):
            raise AutomationError("CapturePresetのフラグはboolである必要があります")
        if not isinstance(self.diagnostics_mode, str) or self.diagnostics_mode not in {"off", "stutter_light"}:
            raise AutomationError("diagnostics_modeはoffまたはstutter_lightである必要があります")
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
    """Return immutable presets available in the active edition."""

    presets = [
        CapturePreset("standard", "軽量（PresentMon）"),
        CapturePreset("compatibility", "旧環境（簡易メトリクス）", v2_metrics=False),
    ]
    if supports_wpr_diagnostics():
        presets.append(
            CapturePreset("stutter_light", "WPR診断（ETW/ETL）", diagnostics_mode="stutter_light")
        )
    return tuple(presets)


def get_capture_preset(preset_id: str) -> CapturePreset:
    """Resolve one built-in preset by stable ID."""

    if preset_id == "stutter_light" and not supports_wpr_diagnostics():
        raise AutomationError("WPR診断は製品版では利用できません")
    for preset in builtin_capture_presets():
        if preset.preset_id == preset_id:
            return preset
    raise AutomationError(f"組み込みCapturePresetが見つかりません: {preset_id}")


def load_capture_preset(path: str | Path) -> CapturePreset:
    """Load one local JSON preset without evaluating executable content."""

    payload = _load_json_object(path, _MAX_PRESET_FILE_BYTES, "CapturePreset")
    allowed = {"preset_id", "label", "v2_metrics", "terminate_on_process_exit", "diagnostics_mode"}
    if set(payload) - allowed:
        raise AutomationError("CapturePresetに未対応の項目があります")
    try:
        preset = CapturePreset(**payload)  # type: ignore[arg-type]
    except (TypeError, AutomationError) as exc:
        if isinstance(exc, AutomationError):
            raise
        raise AutomationError("CapturePresetの項目が不正です") from exc
    if preset.diagnostics_mode == "stutter_light" and not supports_wpr_diagnostics():
        raise AutomationError("WPR診断は製品版では利用できません")
    return preset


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
    episode_facts: Mapping[str, object] | list[object] | None = None,
    gameplay_facts: Mapping[str, object] | None = None,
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
        "stall_episodes": episode_facts,
        "gameplay_performance": gameplay_facts,
    }


def build_comparison_export(view: ComparisonView) -> dict[str, object]:
    """Build a bounded, Raw-free JSON summary from a validated comparison view."""

    if not isinstance(view, ComparisonView):
        raise AutomationError("viewはComparisonViewである必要があります")
    if not view.baseline_run_id or not view.target_run_id or view.baseline_run_id == view.target_run_id:
        raise AutomationError("comparisonのRun IDが不正です")
    if not isinstance(view.compatible, bool):
        raise AutomationError("comparisonのcompatibleが不正です")
    if not isinstance(view.metrics, tuple) or not all(isinstance(item, MetricComparison) for item in view.metrics):
        raise AutomationError("comparisonのmetricsが不正です")
    metrics = sorted(view.metrics, key=lambda item: getattr(item, "key", ""))
    if len({metric.key for metric in metrics}) != len(metrics):
        raise AutomationError("comparison metric keyが重複しています")
    if not isinstance(view.warnings, tuple):
        raise AutomationError("comparisonのwarningsが不正です")
    if not all(isinstance(warning, ComparisonWarning) for warning in view.warnings):
        raise AutomationError("comparison warningが不正です")
    if view.compatible == any(warning.blocking for warning in view.warnings):
        raise AutomationError("comparisonのcompatibleとwarningが不整合です")
    warnings = sorted(view.warnings, key=lambda item: (item.code, item.message))
    return {
        "schema_version": 1,
        "comparison": {
            "baseline_run_id": view.baseline_run_id,
            "target_run_id": view.target_run_id,
            "compatible": view.compatible,
        },
        "raw": {
            "raw_bytes_embedded": False,
            "paths_embedded": False,
        },
        "metrics": [_comparison_metric_json(metric) for metric in metrics[:_MAX_EXPORT_METRICS]],
        "metrics_omitted": max(0, len(metrics) - _MAX_EXPORT_METRICS),
        "warnings": [_comparison_warning_json(warning) for warning in warnings[:_MAX_COMPARISON_WARNINGS]],
        "warnings_omitted": max(0, len(warnings) - _MAX_COMPARISON_WARNINGS),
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
    output = _prepare_export_path(path, protected_roots)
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


def write_text_export(
    path: str | Path,
    text: str,
    *,
    protected_roots: Iterable[str | Path] = (),
) -> Path:
    """Atomically write one bounded UTF-8 text export without invoking a shell."""

    if not isinstance(text, str):
        raise AutomationError("textは文字列である必要があります")
    if len(text) > _MAX_TEXT_EXPORT_CHARS:
        raise AutomationError(
            f"text exportは最大{_MAX_TEXT_EXPORT_CHARS}文字である必要があります"
        )
    output = _prepare_export_path(path, protected_roots)
    temporary = None
    try:
        fd, temporary = tempfile.mkstemp(
            prefix=f".{output.name}.",
            suffix=".tmp",
            dir=output.parent,
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, output)
        temporary = None
    except OSError as exc:
        raise AutomationError(f"text exportを書き込めません: {output}") from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return output


def _prepare_export_path(
    path: str | Path,
    protected_roots: Iterable[str | Path],
) -> Path:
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


def _comparison_metric_json(metric: object) -> dict[str, object]:
    for name in ("key", "unit", "scope", "definition_version"):
        value = getattr(metric, name, None)
        if not isinstance(value, str) or not value:
            raise AutomationError(f"comparison metricの{name}が不正です")
    optional_fields = (
        "baseline_unit",
        "target_unit",
        "baseline_scope",
        "target_scope",
        "baseline_definition_version",
        "target_definition_version",
    )
    for name in optional_fields:
        value = getattr(metric, name, None)
        if value is not None and (not isinstance(value, str) or not value):
            raise AutomationError(f"comparison metricの{name}が不正です")
    result: dict[str, object] = {
        "key": metric.key,
        "unit": metric.unit,
        "scope": metric.scope,
        "definition_version": metric.definition_version,
        "baseline_value": _comparison_number(metric.baseline_value, "baseline_value"),
        "target_value": _comparison_number(metric.target_value, "target_value"),
        "delta": _comparison_number(metric.delta, "delta"),
        "relative_delta": _comparison_number(metric.relative_delta, "relative_delta"),
        "baseline_unit": metric.baseline_unit,
        "target_unit": metric.target_unit,
        "baseline_scope": metric.baseline_scope,
        "target_scope": metric.target_scope,
        "baseline_definition_version": metric.baseline_definition_version,
        "target_definition_version": metric.target_definition_version,
        "evidence": {
            "baseline_artifact_ids": _comparison_strings(metric.baseline_evidence_artifact_ids, "baseline artifact IDs"),
            "target_artifact_ids": _comparison_strings(metric.target_evidence_artifact_ids, "target artifact IDs"),
            "baseline_event_ids": _comparison_strings(metric.baseline_evidence_event_ids, "baseline event IDs"),
            "target_event_ids": _comparison_strings(metric.target_evidence_event_ids, "target event IDs"),
        },
    }
    return result


def _comparison_warning_json(warning: object) -> dict[str, object]:
    code = getattr(warning, "code", None)
    message = getattr(warning, "message", None)
    blocking = getattr(warning, "blocking", None)
    if not isinstance(code, str) or not code or not isinstance(message, str) or not message:
        raise AutomationError("comparison warningの内容が不正です")
    if not isinstance(blocking, bool):
        raise AutomationError("comparison warningのblockingが不正です")
    return {"code": code[:_MAX_EXPORT_TEXT], "message": message[:_MAX_EXPORT_TEXT], "blocking": blocking}


def _comparison_number(value: object, name: str) -> int | float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise AutomationError(f"comparison metricの{name}が不正です")
    return value


def _comparison_strings(values: object, name: str) -> list[str]:
    if not isinstance(values, tuple) or any(not isinstance(value, str) or not value for value in values):
        raise AutomationError(f"comparisonの{name}が不正です")
    return [value[:_MAX_EXPORT_TEXT] for value in values[:_MAX_EXPORT_MAPPING_ITEMS]]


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
    "build_comparison_export",
    "build_run_export",
    "builtin_capture_presets",
    "evaluate_threshold_rules",
    "get_capture_preset",
    "load_capture_preset",
    "load_threshold_rules",
    "write_json_export",
    "write_text_export",
]
