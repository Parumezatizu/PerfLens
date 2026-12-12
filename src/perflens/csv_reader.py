"""Read PresentMon-like CSV files into the canonical capture model."""

from __future__ import annotations

import csv
import io
import math
import re
from pathlib import Path
from typing import BinaryIO, Iterable

from .models import (
    CaptureData, CaptureQuality, DetectedColumns, FrameSample, FrameTimeUnit, QualityIssue,
)


class CsvReadError(ValueError):
    """Raised when a CSV cannot produce a usable capture."""


def _normalize_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


_ALIASES: dict[str, tuple[str, ...]] = {
    "process_id": ("ProcessID", "ProcessId", "Process ID", "PID"),
    "swap_chain": ("SwapChainAddress",),
    "frame_time": (
        "MsBetweenPresents",
        "FrameTime",
        "Frame Time",
        "FrameTimeMs",
        "FrameTimeMilliseconds",
        "FrameTimeSeconds",
        "FrameTimeSec",
        "Frame Time [s]",
        "MsBetweenAppStart",
        "MsBetweenDisplayChange",
    ),
    "time_seconds": (
        "TimeInSeconds", "Time Seconds", "TimestampSeconds", "CPUStartTime",
        "CPUStartTimeInSeconds", "TimeInMs", "CPUStartTimeInMs",
        "CPUStartQPCTime", "CPUStartQPCTimeInMs",
    ),
    "cpu_busy_ms": ("MsCPUBusy", "CPUBusy"),
    "gpu_busy_ms": ("MsGPUBusy", "GPUBusy", "msGPUActive"),
    "cpu_busy_percent": ("CPUBusy", "CPUUtilization"),
    "gpu_busy_percent": ("GPUBusy", "GPUUtilization"),
    "gpu_wait_ms": ("MsGPUWait", "GPU Wait", "GPU Wait [ms]", "GPUWait", "GPUWaitMs"),
}


def _find_column(headers: Iterable[str], aliases: tuple[str, ...]) -> str | None:
    normalized = {
        _normalize_header(header): header for header in headers
        if not _is_explicit_percent(header)
    }
    for alias in aliases:
        if match := normalized.get(_normalize_header(alias)):
            return match
    return None


def find_frame_time_column(headers: Iterable[str]) -> str | None:
    """Return the header used for frame times, or ``None`` if unrecognized."""

    return _find_column(headers, _ALIASES["frame_time"])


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


def _missing(value: str | None) -> bool:
    return value is None or value.strip().casefold() in ("", "na", "n/a", "null")


def _frame_value(value: str | None) -> tuple[str | None, float | None]:
    if _missing(value):
        return "missing_frame_time", None
    try:
        number = float(value)  # type: ignore[arg-type]
    except ValueError:
        return "invalid_frame_time", None
    if not math.isfinite(number):
        return "non_finite_frame_time", None
    if number <= 0:
        return "non_positive_frame_time", None
    return None, number


class CsvReader:
    """CSV adapter. Invalid frame rows are skipped; invalid telemetry is missing."""

    def __init__(
        self,
        ambiguous_frame_time_unit: FrameTimeUnit = "milliseconds",
        *,
        allow_truncated_final_row: bool = False,
    ) -> None:
        if ambiguous_frame_time_unit not in ("milliseconds", "seconds"):
            raise ValueError("ambiguous_frame_time_unitは'milliseconds'または'seconds'です")
        if not isinstance(allow_truncated_final_row, bool):
            raise TypeError("allow_truncated_final_rowはboolである必要があります")
        self._ambiguous_frame_time_unit = ambiguous_frame_time_unit
        self._allow_truncated_final_row = allow_truncated_final_row

    def read(
        self,
        path: str | Path,
        *,
        expected_process_id: int | None = None,
        qpc_frequency: int | None = None,
        qpc_range_ticks: tuple[int, int] | None = None,
    ) -> CaptureData:
        self._validate_expected_process_id(expected_process_id)
        self._validate_qpc_frequency(qpc_frequency)
        self._validate_qpc_range(qpc_range_ticks, qpc_frequency)
        try:
            source_path = Path(path).expanduser().resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise CsvReadError(f"CSVのパスを解決できません: {path!s}: {exc}") from exc
        try:
            with source_path.open("rb") as stream:
                return self.read_stream(
                    stream,
                    source_path=source_path,
                    expected_process_id=expected_process_id,
                    qpc_frequency=qpc_frequency,
                    qpc_range_ticks=qpc_range_ticks,
                )
        except (OSError, UnicodeError, csv.Error) as exc:
            raise CsvReadError(f"CSVを読み取れません: {source_path}: {exc}") from exc

    def read_stream(
        self,
        stream: BinaryIO,
        *,
        source_path: str | Path = "<stream>",
        expected_process_id: int | None = None,
        qpc_frequency: int | None = None,
        qpc_range_ticks: tuple[int, int] | None = None,
    ) -> CaptureData:
        """Read one UTF-8-SIG CSV from a binary stream.

        The stream is consumed and closed by this method.  Keeping the same
        ``_read_rows`` path as :meth:`read` ensures that source adapters do not
        have to duplicate column detection, unit conversion, or quality rules.
        """

        self._validate_expected_process_id(expected_process_id)
        self._validate_qpc_frequency(qpc_frequency)
        self._validate_qpc_range(qpc_range_ticks, qpc_frequency)
        try:
            display_path = Path(source_path)
        except (TypeError, ValueError) as exc:
            raise CsvReadError(f"CSVのパスが不正です: {source_path!s}: {exc}") from exc
        try:
            with io.TextIOWrapper(stream, encoding="utf-8-sig", newline="") as text_stream:
                reader = csv.DictReader(text_stream, strict=True)
                return self._read_rows(
                    display_path, reader, expected_process_id, qpc_frequency, qpc_range_ticks
                )
        except CsvReadError:
            raise
        except (OSError, UnicodeError, csv.Error, TypeError, ValueError) as exc:
            raise CsvReadError(f"CSVを読み取れません: {display_path}: {exc}") from exc

    @staticmethod
    def _validate_expected_process_id(expected_process_id: int | None) -> None:
        if expected_process_id is not None and (
            isinstance(expected_process_id, bool)
            or not isinstance(expected_process_id, int)
            or expected_process_id <= 0
        ):
            raise ValueError("expected_process_idは正の整数またはNoneである必要があります")

    @staticmethod
    def _validate_qpc_frequency(qpc_frequency: int | None) -> None:
        if qpc_frequency is not None and (
            isinstance(qpc_frequency, bool) or not isinstance(qpc_frequency, int) or qpc_frequency <= 0
        ):
            raise ValueError("qpc_frequencyは正の整数またはNoneである必要があります")

    @staticmethod
    def _validate_qpc_range(
        qpc_range_ticks: tuple[int, int] | None, qpc_frequency: int | None
    ) -> None:
        if qpc_range_ticks is None:
            return
        if (
            not isinstance(qpc_range_ticks, tuple)
            or len(qpc_range_ticks) != 2
            or any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in qpc_range_ticks)
            or qpc_range_ticks[0] >= qpc_range_ticks[1]
        ):
            raise ValueError("qpc_range_ticksは増加するQPC整数範囲である必要があります")
        if qpc_frequency is None:
            raise ValueError("QPC範囲の読み込みにはqpc_frequencyが必要です")

    def _read_rows(
        self,
        source_path: Path,
        reader: csv.DictReader,
        expected_process_id: int | None,
        qpc_frequency: int | None,
        qpc_range_ticks: tuple[int, int] | None,
    ) -> CaptureData:
        fieldnames = reader.fieldnames
        if not fieldnames or not any(name.strip() for name in fieldnames):
            raise CsvReadError("CSVが空か、ヘッダーがありません")
        # Keep explicit percent distinct from durations, even though punctuation
        # is otherwise ignored by the alias matching rules.
        keys = [(_normalize_header(name), _is_explicit_percent(name)) for name in fieldnames]
        if len(set(keys)) != len(keys):
            raise CsvReadError("CSVに重複したヘッダーがあります")
        if any(not name.strip() for name in fieldnames):
            raise CsvReadError("CSVに空のヘッダーがあります")

        frame_column = _find_column(fieldnames, _ALIASES["frame_time"])
        if frame_column is None:
            raise CsvReadError("フレームタイム列を認識できません")

        unit = _frame_time_unit(frame_column, self._ambiguous_frame_time_unit)
        time_column = _find_column(fieldnames, _ALIASES["time_seconds"])
        qpc_column = _find_column(fieldnames, ("CPUStartQPC",))
        if qpc_range_ticks is not None and qpc_column is None:
            raise CsvReadError("QPC範囲で切り出すにはCPUStartQPC列が必要です")
        uses_raw_qpc = time_column is None and qpc_frequency is not None and qpc_column is not None
        if uses_raw_qpc:
            time_column = qpc_column
        time_key = _normalize_header(time_column or "")
        time_unit: str | None = None
        if uses_raw_qpc:
            time_unit = "qpc_ticks"
        elif time_column is not None:
            time_unit = "milliseconds" if time_key in (
                "cpustarttime", "cpustarttimeinms", "cpustartqpctime",
                "cpustartqpctimeinms", "timeinms",
            ) else "seconds"
        frame_key = _normalize_header(frame_column)
        v2_frame = (
            frame_key == "frametime"
            and _find_column(fieldnames, (
                "CPUStartTime", "CPUStartTimeInMs", "CPUStartTimeInSeconds",
                "CPUStartQPC", "CPUStartQPCTime", "CPUStartQPCTimeInMs", "CPUStartDateTime",
            ))
            is not None
            and _find_busy_ms_column(fieldnames, ("CPUBusy", "CPUWait")) is not None
        )
        if v2_frame:
            unit = "milliseconds"
        semantics = {
            "msbetweenpresents": "present_interval",
            "msbetweendisplaychange": "display_change_interval",
            "msbetweenappstart": "cpu_frame_interval",
            "frametime": "cpu_frame_interval" if v2_frame else "unspecified_frame_interval",
        }.get(frame_key, "unspecified_frame_interval")
        detected = DetectedColumns(
            frame_time=frame_column,
            frame_time_unit=unit,
            process_id=_find_column(fieldnames, _ALIASES["process_id"]),
            swap_chain=_find_column(fieldnames, _ALIASES["swap_chain"]),
            time_seconds=time_column,
            time_unit=time_unit,  # type: ignore[arg-type]
            time_reference=(
                "qpc_ticks" if uses_raw_qpc
                else "qpc_milliseconds" if time_key in ("cpustartqpctime", "cpustartqpctimeinms")
                else "capture_relative" if time_column else "estimated_from_frame_times"
            ),
            frame_time_semantics=semantics,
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
        missing_counts: dict[str, int] = {}
        skipped_counts: dict[str, int] = {}
        issues: list[QualityIssue] = []
        issue_count = 0
        total = imputed = regressions = duplicates = 0
        identity: tuple[str | None, str | None] | None = None
        mixed_swap_chain = False
        previous_source_time: float | None = None
        qpc_origin: int | None = None

        def issue(row_number: int, code: str) -> None:
            nonlocal issue_count
            issue_count += 1
            if len(issues) < 20:
                issues.append(QualityIssue(row_number, code))

        if time_column is None and _find_column(
            fieldnames, ("CPUStartQPC", "CPUStartDateTime", "QPCTime", "TimeInQPC", "TimeInDateTime")
        ):
            issue(1, "unsupported_timestamp")

        elapsed_seconds = 0.0
        for row_number, row in enumerate(reader, start=2):
            total += 1
            if None in row or None in row.values():
                if self._allow_truncated_final_row and next(reader, None) is None:
                    skipped += 1
                    skipped_counts["truncated_final_row"] = skipped_counts.get("truncated_final_row", 0) + 1
                    issue(row_number, "truncated_final_row")
                    break
                if None in row:
                    raise CsvReadError(f"CSVの{row_number}行目にヘッダー数を超えるフィールドがあります")
                raise CsvReadError(f"CSVの{row_number}行目はヘッダー数よりフィールドが少なくなっています")
            if qpc_range_ticks is not None:
                raw_qpc = row.get(qpc_column) if qpc_column is not None else None
                if not isinstance(raw_qpc, str) or re.fullmatch(r"[0-9]+", raw_qpc.strip()) is None:
                    raise CsvReadError(f"CSVの{row_number}行目のCPUStartQPCが無効です")
                qpc_value = int(raw_qpc.strip())
                if not qpc_range_ticks[0] <= qpc_value <= qpc_range_ticks[1]:
                    # Crop first so excluded rows cannot affect PID/swap-chain
                    # identity checks or their quality diagnostics.
                    continue
            pid = row[detected.process_id].strip() if detected.process_id else None
            swap = row[detected.swap_chain].strip().casefold() if detected.swap_chain else None
            if detected.process_id and (
                not pid.isascii() or not pid.isdecimal() or len(pid) > 10
                or not 0 < int(pid) <= 4294967295
            ):
                raise CsvReadError(f"CSVの{row_number}行目のProcessIDが無効です")
            if pid is not None:
                pid = str(int(pid))
            if detected.swap_chain and _missing(swap):
                raise CsvReadError(f"CSVの{row_number}行目のSwapChainAddressが欠損しています")
            current_identity = (pid, swap)
            if identity is not None and identity[0] != pid:
                raise CsvReadError("異なるProcessIDが混在しています。単一PIDのCSVが必要です")
            if identity is not None and identity[1] != swap and not mixed_swap_chain:
                mixed_swap_chain = True
                issue(row_number, "mixed_swap_chain")
            if identity is None:
                identity = current_identity
            if expected_process_id is not None and detected.process_id is not None:
                if int(pid) != expected_process_id:
                    raise CsvReadError(
                        f"CSVの{row_number}行目のProcessIDが計測対象PID"
                        f" {expected_process_id}と一致しません"
                    )
            reason, raw_frame_time = _frame_value(row.get(frame_column))
            if reason is not None:
                skipped += 1
                skipped_counts[reason] = skipped_counts.get(reason, 0) + 1
                issue(row_number, reason)
                continue
            frame_time_ms = raw_frame_time * 1000.0 if unit == "seconds" else raw_frame_time
            if not math.isfinite(frame_time_ms):
                raise CsvReadError(
                    f"CSVの{row_number}行目でフレームタイムの単位変換結果が非有限値です"
                )
            if uses_raw_qpc:
                raw_qpc = row.get(qpc_column) if qpc_column is not None else None
                try:
                    qpc_value = int(raw_qpc) if isinstance(raw_qpc, str) and raw_qpc.strip() else None
                except ValueError:
                    qpc_value = None
                if qpc_value is None or qpc_value < 0:
                    source_time = None
                    if raw_qpc is None or _missing(raw_qpc):
                        missing_counts["time_seconds"] = missing_counts.get("time_seconds", 0) + 1
                    else:
                        invalid_telemetry_counts["time_seconds"] = invalid_telemetry_counts.get("time_seconds", 0) + 1
                else:
                    if qpc_origin is None:
                        qpc_origin = qpc_value
                    source_time = (qpc_value - qpc_origin) / qpc_frequency  # type: ignore[operator]
                    if source_time < 0:
                        source_time = None
                        invalid_telemetry_counts["time_seconds"] = invalid_telemetry_counts.get("time_seconds", 0) + 1
            else:
                source_time = self._validated_metric(
                    row, detected.time_seconds, "time_seconds", invalid_telemetry_counts, missing_counts
                )
                if source_time is not None and time_unit == "milliseconds":
                    source_time /= 1000.0
            if source_time is None:
                imputed += 1
                issue(row_number, "timestamp_imputed")
            elif previous_source_time is not None:
                if source_time < previous_source_time:
                    regressions += 1
                    issue(row_number, "timestamp_regression")
                elif source_time == previous_source_time:
                    duplicates += 1
                    issue(row_number, "timestamp_duplicate")
            if source_time is not None:
                previous_source_time = source_time
            time_seconds = source_time if source_time is not None else elapsed_seconds
            samples.append(
                FrameSample(
                    frame_index=len(samples),
                    frame_time_ms=frame_time_ms,
                    time_seconds=time_seconds,
                    cpu_busy_ms=self._validated_metric(
                        row, detected.cpu_busy_ms, "cpu_busy_ms", invalid_telemetry_counts, missing_counts
                    ),
                    gpu_busy_ms=self._validated_metric(
                        row, detected.gpu_busy_ms, "gpu_busy_ms", invalid_telemetry_counts, missing_counts
                    ),
                    cpu_busy_percent=self._validated_metric(
                        row,
                        detected.cpu_busy_percent,
                        "cpu_busy_percent",
                        invalid_telemetry_counts,
                        missing_counts,
                        100.0,
                    ),
                    gpu_busy_percent=self._validated_metric(
                        row,
                        detected.gpu_busy_percent,
                        "gpu_busy_percent",
                        invalid_telemetry_counts,
                        missing_counts,
                        100.0,
                    ),
                    gpu_wait_ms=self._validated_metric(
                        row, detected.gpu_wait_ms, "gpu_wait_ms", invalid_telemetry_counts, missing_counts
                    ),
                )
            )
            elapsed_seconds = time_seconds + frame_time_ms / 1000.0
            if not math.isfinite(elapsed_seconds):
                raise CsvReadError(
                    f"CSVの{row_number}行目で経過時刻の計算結果が非有限値です"
                )

        if total == 0:
            raise CsvReadError("CSVにデータ行がありません")
        if not samples:
            raise CsvReadError("フレームタイム列に有効な正の数値がありません")
        quality = CaptureQuality(
            total_row_count=total, skipped_frame_counts=skipped_counts,
            missing_telemetry_counts=missing_counts, timestamp_imputed_count=imputed,
            timestamp_regression_count=regressions, timestamp_duplicate_count=duplicates,
            issues=tuple(issues), issues_omitted_count=issue_count - len(issues),
            identity_status=(
                "mixed_swap_chains" if mixed_swap_chain
                else "single_process_and_swap_chain" if detected.process_id and detected.swap_chain
                else "single_process" if detected.process_id
                else "single_swap_chain" if detected.swap_chain else "unknown"
            ),
            mixed_swap_chain=mixed_swap_chain,
        )
        return CaptureData(source_path, detected, tuple(samples), skipped, invalid_telemetry_counts, quality)

    @staticmethod
    def _validated_metric(
        row: dict[str | None, str | list[str] | None],
        column: str | None,
        metric: str,
        invalid_counts: dict[str, int],
        missing_counts: dict[str, int] | None = None,
        maximum: float | None = None,
    ) -> float | None:
        if column is None:
            return None
        raw = row.get(column)
        if not isinstance(raw, str) or _missing(raw):
            if missing_counts is not None:
                missing_counts[metric] = missing_counts.get(metric, 0) + 1
            return None
        number = _number(raw)
        if number is None or number < 0 or (maximum is not None and number > maximum):
            invalid_counts[metric] = invalid_counts.get(metric, 0) + 1
            return None
        return number
