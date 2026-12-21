"""Deterministic, source-neutral comparison of two analyzed Runs."""

from __future__ import annotations

from dataclasses import dataclass

from .domain import AnalysisReport, DerivedMetric, Environment, Machine, Run


class ComparisonError(ValueError):
    """Raised when a comparison input violates its identity contract."""


@dataclass(frozen=True, slots=True)
class ComparisonInput:
    run: Run
    environment: Environment | None
    machine: Machine | None
    report: AnalysisReport


@dataclass(frozen=True, slots=True)
class ComparisonWarning:
    code: str
    message: str
    blocking: bool = True


# Environment keys that describe display or capture metadata rather than the
# measured conditions.  They are excluded from the strict equality check and
# reported through dedicated non-blocking warnings instead.
_VOLATILE_ENVIRONMENT_KEYS = frozenset({"display_name", "frame_generation", "original_filename"})


def _comparable_settings(environment: Environment) -> dict[str, str]:
    """Return environment settings/attributes relevant to comparability."""

    merged = dict(environment.settings)
    for key, value in environment.attributes.items():
        if key not in _VOLATILE_ENVIRONMENT_KEYS:
            merged[f"attr:{key}"] = value
    return merged


@dataclass(frozen=True, slots=True)
class MetricComparison:
    key: str
    unit: str
    scope: str
    definition_version: str
    baseline_value: int | float | None
    target_value: int | float | None
    delta: float | None
    relative_delta: float | None
    baseline_evidence_artifact_ids: tuple[str, ...]
    target_evidence_artifact_ids: tuple[str, ...]
    baseline_evidence_event_ids: tuple[str, ...] = ()
    target_evidence_event_ids: tuple[str, ...] = ()
    baseline_unit: str | None = None
    target_unit: str | None = None
    baseline_scope: str | None = None
    target_scope: str | None = None
    baseline_definition_version: str | None = None
    target_definition_version: str | None = None


@dataclass(frozen=True, slots=True)
class ComparisonResult:
    baseline_run_id: str
    target_run_id: str
    compatible: bool
    metrics: tuple[MetricComparison, ...]
    warnings: tuple[ComparisonWarning, ...]


class DeterministicComparisonEngine:
    """Compare immutable snapshots and reports without reading artifacts."""

    def compare(
        self,
        baseline: ComparisonInput,
        target: ComparisonInput,
        metric_keys: tuple[str, ...] | None = None,
    ) -> ComparisonResult:
        self._validate_input(baseline, "baseline")
        self._validate_input(target, "target")
        if baseline.run.run_id == target.run.run_id:
            raise ComparisonError("baselineとtargetのrun_idは異なる必要があります")
        keys = self._metric_keys(baseline.report, target.report, metric_keys)
        warnings: list[ComparisonWarning] = []
        if not keys:
            warnings.append(ComparisonWarning("METRICS_MISSING", "both reports contain no comparable metrics"))
        self._check_snapshots(baseline, target, warnings)
        baseline_metrics = self._index_metrics(baseline.report)
        target_metrics = self._index_metrics(target.report)
        comparisons: list[MetricComparison] = []
        for key in keys:
            left, right = baseline_metrics.get(key), target_metrics.get(key)
            if left is None or right is None:
                warnings.append(ComparisonWarning("METRIC_MISSING", f"metric '{key}' is missing from one report"))
                present = left or right
                if present is None:
                    comparisons.append(
                        MetricComparison(key, "unknown", "unknown", "unknown", None, None, None, None, (), ())
                    )
                    continue
                comparisons.append(
                    MetricComparison(
                        key,
                        present.unit,
                        present.scope,
                        present.definition_version,
                        left.value if left is not None else None,
                        right.value if right is not None else None,
                        None,
                        None,
                        left.evidence_artifact_ids if left is not None else (),
                        right.evidence_artifact_ids if right is not None else (),
                        left.evidence_event_ids if left is not None else (),
                        right.evidence_event_ids if right is not None else (),
                        left.unit if left is not None else None,
                        right.unit if right is not None else None,
                        left.scope if left is not None else None,
                        right.scope if right is not None else None,
                        left.definition_version if left is not None else None,
                        right.definition_version if right is not None else None,
                    )
                )
                continue
            if (left.unit, left.scope, left.definition_version) != (right.unit, right.scope, right.definition_version):
                warnings.append(ComparisonWarning("METRIC_DEFINITION_MISMATCH", f"metric '{key}' definition is incompatible"))
                comparisons.append(
                    MetricComparison(
                        key,
                        left.unit,
                        left.scope,
                        left.definition_version,
                        left.value,
                        right.value,
                        None,
                        None,
                        left.evidence_artifact_ids,
                        right.evidence_artifact_ids,
                        left.evidence_event_ids,
                        right.evidence_event_ids,
                        left.unit,
                        right.unit,
                        left.scope,
                        right.scope,
                        left.definition_version,
                        right.definition_version,
                    )
                )
                continue
            delta = relative = None
            if left.value is None or right.value is None:
                warnings.append(
                    ComparisonWarning(
                        "METRIC_VALUE_MISSING",
                        f"metric '{key}' has a missing value",
                        blocking=False,
                    )
                )
            else:
                delta = float(right.value) - float(left.value)
                relative = None if left.value == 0 else delta / float(left.value)
            comparisons.append(MetricComparison(key, left.unit, left.scope, left.definition_version,
                                                left.value, right.value, delta, relative,
                                                left.evidence_artifact_ids, right.evidence_artifact_ids,
                                                left.evidence_event_ids, right.evidence_event_ids,
                                                left.unit, right.unit, left.scope, right.scope,
                                                left.definition_version, right.definition_version))
        return ComparisonResult(baseline.run.run_id, target.run.run_id,
                                not any(item.blocking for item in warnings),
                                tuple(comparisons), tuple(warnings))

    @staticmethod
    def _validate_input(value: ComparisonInput, label: str) -> None:
        if not isinstance(value, ComparisonInput):
            raise ComparisonError(f"{label}はComparisonInputである必要があります")
        if not isinstance(value.run, Run):
            raise ComparisonError(f"{label}.runはRunである必要があります")
        if not isinstance(value.report, AnalysisReport):
            raise ComparisonError(f"{label}.reportはAnalysisReportである必要があります")
        if value.environment is not None and not isinstance(value.environment, Environment):
            raise ComparisonError(f"{label}.environmentはEnvironmentである必要があります")
        if value.machine is not None and not isinstance(value.machine, Machine):
            raise ComparisonError(f"{label}.machineはMachineである必要があります")
        if value.report.run_id != value.run.run_id:
            raise ComparisonError(f"{label}のrunとreportのrun_idが一致しません")
        if value.environment is not None and value.run.environment_id != value.environment.environment_id:
            raise ComparisonError(f"{label}のenvironment_idがRunと一致しません")
        if value.machine is not None and value.run.machine_id != value.machine.machine_id:
            raise ComparisonError(f"{label}のmachine_idがRunと一致しません")

    @staticmethod
    def _metric_keys(left: AnalysisReport, right: AnalysisReport, requested: tuple[str, ...] | None) -> tuple[str, ...]:
        if requested is not None:
            if not isinstance(requested, tuple) or not requested or any(not isinstance(k, str) or not k for k in requested):
                raise ComparisonError("metric_keysは空でない文字列tupleである必要があります")
            if len(set(requested)) != len(requested):
                raise ComparisonError("metric_keysに重複があります")
            return requested
        return tuple(sorted({metric.key for metric in (*left.derived_metrics, *right.derived_metrics)}))

    @staticmethod
    def _index_metrics(report: AnalysisReport) -> dict[str, DerivedMetric]:
        result: dict[str, DerivedMetric] = {}
        for metric in report.derived_metrics:
            if metric.key in result:
                raise ComparisonError(f"report内のmetric keyが重複しています: {metric.key}")
            result[metric.key] = metric
        return result

    @staticmethod
    def _check_snapshots(left: ComparisonInput, right: ComparisonInput, warnings: list[ComparisonWarning]) -> None:
        if left.environment is None or right.environment is None:
            # Missing snapshots must not block: CSV imports and legacy Runs
            # carry no snapshots even when measured on this same machine
            # (2026-11-17 human decision: compare the numbers, warn about the
            # unverified provenance instead of refusing).
            warnings.append(ComparisonWarning(
                "ENVIRONMENT_MISSING",
                "Environment情報が無いRunがあるため、同じ条件での計測か確認できません（数値は表示します）",
                blocking=False,
            ))
        elif (left.environment.application_name, left.environment.application_version, left.environment.graphics_api,
              left.environment.resolution, _comparable_settings(left.environment)) != (
              right.environment.application_name, right.environment.application_version, right.environment.graphics_api,
              right.environment.resolution, _comparable_settings(right.environment)):
            warnings.append(ComparisonWarning("ENVIRONMENT_MISMATCH", "Environment snapshots are incompatible"))
        elif left.environment.environment_id != right.environment.environment_id:
            warnings.append(ComparisonWarning(
                "ENVIRONMENT_ID_DIFFERENT",
                "Environment snapshot IDs differ, but comparable values match",
                blocking=False,
            ))
        left_fg = left.environment.attributes.get("frame_generation") if left.environment is not None else None
        right_fg = right.environment.attributes.get("frame_generation") if right.environment is not None else None
        if left_fg != right_fg:
            if {left_fg, right_fg} == {"on", "off"}:
                warnings.append(ComparisonWarning(
                    "FRAME_GENERATION_MISMATCH",
                    "frame_generation differs (on vs off): average FPS includes generated frames on one side only",
                    blocking=False,
                ))
            else:
                left_label = left_fg if left_fg in ("on", "off") else "unknown"
                right_label = right_fg if right_fg in ("on", "off") else "unknown"
                warnings.append(ComparisonWarning(
                    "FRAME_GENERATION_UNKNOWN",
                    f"frame_generation is {left_label} vs {right_label}: treat average FPS as not directly comparable",
                    blocking=False,
                ))
        if left.machine is None or right.machine is None:
            warnings.append(ComparisonWarning(
                "MACHINE_MISSING",
                "Machine情報が無いRunがあるため、同じPCでの計測か確認できません（数値は表示します）",
                blocking=False,
            ))
        else:
            if left.machine.machine_id != right.machine.machine_id:
                warnings.append(ComparisonWarning("MACHINE_ID_MISMATCH", "machine_id differs"))
            if tuple(getattr(left.machine, name) for name in ("platform", "cpu_model", "gpu_model", "memory_bytes", "os_name", "os_version", "driver_version")) != tuple(getattr(right.machine, name) for name in ("platform", "cpu_model", "gpu_model", "memory_bytes", "os_name", "os_version", "driver_version")) or dict(left.machine.attributes) != dict(right.machine.attributes):
                warnings.append(ComparisonWarning("MACHINE_MISMATCH", "Machine snapshots are incompatible"))


__all__ = ["ComparisonError", "ComparisonInput", "ComparisonWarning", "MetricComparison", "ComparisonResult", "DeterministicComparisonEngine"]
