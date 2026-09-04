"""Read PresentMon-like CSV files into the canonical capture model."""

from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from typing import Iterable

from .models import CaptureData, DetectedColumns, FrameSample, FrameTimeUnit


class CsvReadError(ValueError):
    """Raised when a CSV cannot produce a usable capture."""


def _normalize_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


_ALIASES: dict[str, tuple[str, ...]] = {
    "process_id": ("ProcessID", "ProcessId", "Process ID", "PID"),
    "frame_time": (
        "MsBetweenPresents",
        "MsBetweenDisplayChange",
        "FrameTime",
        "Frame Time",
        "FrameTimeMs",
        "FrameTimeMilliseconds",
        "FrameTimeSeconds",
        "FrameTimeSec",
        "Frame Time [s]",
    ),
    "time_seconds": ("TimeInSeconds", "Time Seconds", "TimestampSeconds"),
    "cpu_busy_ms": ("MsCPUBusy", "CPUBusy"),
    "gpu_busy_ms": ("MsGPUBusy", "GPUBusy"),
    "cpu_busy_percent": ("CPUBusy", "CPUUtilization"),
    "gpu_busy_percent": ("GPUBusy", "GPUUtilization"),
    "gpu_wait_ms": ("MsGPUWait", "GPU Wait", "GPU Wait [ms]", "GPUWait", "GPUWaitMs"),
}


def _find_column(headers: Iterable[str], aliases: tuple[str, ...]) -> str | None:
    normalized = {_normalize_header(header): header for header in headers}
    for alias in aliases:
        if match := normalized.get(_normalize_header(alias)):
            return match
    return None


def _is_explicit_percent(header: str) -> bool:
    normalized = _normalize_header(header)
    return "%" in header or "percent" in normalized or normalized.endswith("pct")


def _find_busy_ms_column(headers: Iterable[str], aliases: tuple[str, ...]) -> str | None:
    header_list = list(headers)
    for alias in aliases:
        normalized_alias = _normalize_header(alias)
        for header in header_list:
            if _normalize_header(header) == normalized_alias and not _is_explicit_percent(header):
                return header
    return None


def _find_busy_percent_column(headers: Iterable[str], aliases: tuple[str, ...]) -> str | None:
    normalized_aliases = {_normalize_header(alias) for alias in aliases}
    for header in headers:
        normalized = _normalize_header(header)
        metric_name = normalized
        for suffix in ("percentage", "percent", "pct"):
            metric_name = metric_name.removesuffix(suffix)
        if _is_explicit_percent(header) and metric_name in normalized_aliases:
            return header
    return None


def _frame_time_unit(header: str, ambiguous_unit: FrameTimeUnit) -> FrameTimeUnit:
    normalized = _normalize_header(header)
    if normalized.startswith("ms") or "millisecond" in normalized or normalized.endswith("ms"):
        return "milliseconds"
    if "second" in normalized or normalized.endswith("sec") or normalized == "frametimes":
        return "seconds"
    return ambiguous_unit


def _number(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


class CsvReader:
    """CSV adapter. Invalid frame rows are skipped; invalid telemetry is missing."""

    def __init__(self, ambiguous_frame_time_unit: FrameTimeUnit = "milliseconds") -> None:
        if ambiguous_frame_time_unit not in ("milliseconds", "seconds"):
            raise ValueError("ambiguous_frame_time_unitは'milliseconds'または'seconds'です")
        self._ambiguous_frame_time_unit = ambiguous_frame_time_unit

    def read(
        self,
        path: str | Path,
        *,
        expected_process_id: int | None = None,
    ) -> CaptureData:
        if expected_process_id is not None and (
            isinstance(expected_process_id, bool)
            or not isinstance(expected_process_id, int)
            or expected_process_id <= 0
        ):
            raise ValueError("expected_process_idは正の整数またはNoneである必要があります")
        try:
            source_path = Path(path).expanduser().resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise CsvReadError(f"CSVのパスを解決できません: {path!s}: {exc}") from exc
        try:
            with source_path.open("r", encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream, strict=True)
                rows = list(reader)
                fieldnames = reader.fieldnames
        except (OSError, UnicodeError, csv.Error) as exc:
            raise CsvReadError(f"CSVを読み取れません: {source_path}: {exc}") from exc

        if not fieldnames or not any(name.strip() for name in fieldnames):
            raise CsvReadError("CSVが空か、ヘッダーがありません")
        if not rows:
            raise CsvReadError("CSVにデータ行がありません")
        for row_number, row in enumerate(rows, start=2):
            if None in row:
                raise CsvReadError(
                    f"CSVの{row_number}行目にヘッダー数を超えるフィールドがあります"
                )
            if any(value is None for value in row.values()):
                raise CsvReadError(
                    f"CSVの{row_number}行目はヘッダー数よりフィールドが少なくなっています"
                )

        frame_column = _find_column(fieldnames, _ALIASES["frame_time"])
        if frame_column is None:
            raise CsvReadError("フレームタイム列を認識できません")

        unit = _frame_time_unit(frame_column, self._ambiguous_frame_time_unit)
        detected = DetectedColumns(
            frame_time=frame_column,
            frame_time_unit=unit,
            process_id=_find_column(fieldnames, _ALIASES["process_id"]),
            time_seconds=_find_column(fieldnames, _ALIASES["time_seconds"]),
            cpu_busy_ms=_find_busy_ms_column(fieldnames, _ALIASES["cpu_busy_ms"]),
            gpu_busy_ms=_find_busy_ms_column(fieldnames, _ALIASES["gpu_busy_ms"]),
            cpu_busy_percent=_find_busy_percent_column(
                fieldnames, _ALIASES["cpu_busy_percent"]
            ),
            gpu_busy_percent=_find_busy_percent_column(
                fieldnames, _ALIASES["gpu_busy_percent"]
            ),
            gpu_wait_ms=_find_column(fieldnames, _ALIASES["gpu_wait_ms"]),
        )

        samples: list[FrameSample] = []
        skipped = 0
        invalid_telemetry_counts: dict[str, int] = {}
        elapsed_seconds = 0.0
        for row_number, row in enumerate(rows, start=2):
            raw_frame_time = _number(row.get(frame_column))
            if expected_process_id is not None and detected.process_id is not None:
                raw_process_id = _number(row.get(detected.process_id))
                if (
                    raw_process_id is None
                    or raw_process_id <= 0
                    or not raw_process_id.is_integer()
                    or int(raw_process_id) != expected_process_id
                ):
                    raise CsvReadError(
                        f"CSVの{row_number}行目のProcessIDが計測対象PID"
                        f" {expected_process_id}と一致しません"
                    )
            if raw_frame_time is None or raw_frame_time <= 0:
                skipped += 1
                continue
            frame_time_ms = raw_frame_time * 1000.0 if unit == "seconds" else raw_frame_time
            if not math.isfinite(frame_time_ms):
                raise CsvReadError(
                    f"CSVの{row_number}行目でフレームタイムの単位変換結果が非有限値です"
                )
            source_time = self._validated_metric(
                row, detected.time_seconds, "time_seconds", invalid_telemetry_counts
            )
            time_seconds = source_time if source_time is not None else elapsed_seconds
            samples.append(
                FrameSample(
                    frame_index=len(samples),
                    frame_time_ms=frame_time_ms,
                    time_seconds=time_seconds,
                    cpu_busy_ms=self._validated_metric(
                        row, detected.cpu_busy_ms, "cpu_busy_ms", invalid_telemetry_counts
                    ),
                    gpu_busy_ms=self._validated_metric(
                        row, detected.gpu_busy_ms, "gpu_busy_ms", invalid_telemetry_counts
                    ),
                    cpu_busy_percent=self._validated_metric(
                        row,
                        detected.cpu_busy_percent,
                        "cpu_busy_percent",
                        invalid_telemetry_counts,
                        100.0,
                    ),
                    gpu_busy_percent=self._validated_metric(
                        row,
                        detected.gpu_busy_percent,
                        "gpu_busy_percent",
                        invalid_telemetry_counts,
                        100.0,
                    ),
                    gpu_wait_ms=self._validated_metric(
                        row, detected.gpu_wait_ms, "gpu_wait_ms", invalid_telemetry_counts
                    ),
                )
            )
            elapsed_seconds = time_seconds + frame_time_ms / 1000.0
            if not math.isfinite(elapsed_seconds):
                raise CsvReadError(
                    f"CSVの{row_number}行目で経過時刻の計算結果が非有限値です"
                )

        if not samples:
            raise CsvReadError("フレームタイム列に有効な正の数値がありません")
        return CaptureData(source_path, detected, tuple(samples), skipped, invalid_telemetry_counts)

    @staticmethod
    def _validated_metric(
        row: dict[str | None, str | list[str] | None],
        column: str | None,
        metric: str,
        invalid_counts: dict[str, int],
        maximum: float | None = None,
    ) -> float | None:
        if column is None:
            return None
        raw = row.get(column)
        if not isinstance(raw, str) or not raw.strip():
            return None
        number = _number(raw)
        if number is None or number < 0 or (maximum is not None and number > maximum):
            invalid_counts[metric] = invalid_counts.get(metric, 0) + 1
            return None
        return number
