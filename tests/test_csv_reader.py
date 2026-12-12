from pathlib import Path

import pytest

from perflens import CsvReadError, CsvReader


FIXTURES = Path(__file__).parent / "fixtures"


def test_reads_presentmon_columns_and_skips_invalid_frame_rows() -> None:
    capture = CsvReader().read(FIXTURES / "presentmon.csv")

    assert capture.columns.frame_time == "MsBetweenPresents"
    assert capture.columns.frame_time_unit == "milliseconds"
    assert capture.columns.cpu_busy_percent == "CPU Busy [%]"
    assert capture.columns.gpu_busy_percent == "GPU Busy [%]"
    assert capture.columns.gpu_wait_ms == "GPU Wait [ms]"
    assert capture.columns.missing_telemetry == ()
    assert [sample.frame_time_ms for sample in capture.samples] == [16.0, 17.0, 15.0, 50.0]
    assert capture.skipped_row_count == 1


def test_reads_official_presentmon_time_columns_separately_from_percent() -> None:
    capture = CsvReader().read(FIXTURES / "presentmon_official.csv")

    assert capture.columns.process_id == "ProcessID"
    assert capture.columns.cpu_busy_ms == "MsCPUBusy"
    assert capture.columns.gpu_busy_ms == "MsGPUBusy"
    assert capture.columns.gpu_wait_ms == "MsGPUWait"
    assert capture.samples[0].cpu_busy_ms == 5.0
    assert capture.samples[0].gpu_busy_ms == 14.0
    assert capture.samples[0].gpu_wait_ms == 1.0
    assert capture.samples[0].cpu_busy_percent == 42.0
    assert capture.samples[0].gpu_busy_percent == 91.0


def test_validates_presentmon_process_id_when_expected_pid_is_supplied() -> None:
    capture = CsvReader().read(
        FIXTURES / "presentmon_official.csv",
        expected_process_id=1234,
    )

    assert capture.columns.process_id == "ProcessID"

    with pytest.raises(CsvReadError, match="計測対象PID"):
        CsvReader().read(FIXTURES / "presentmon_official.csv", expected_process_id=9999)


def test_reads_capture_application_v2_busy_columns_as_ms() -> None:
    capture = CsvReader().read(FIXTURES / "presentmon_v2.csv")

    assert capture.columns.cpu_busy_ms == "CPUBusy"
    assert capture.columns.gpu_busy_ms == "GPUBusy"
    assert capture.columns.gpu_wait_ms == "GPUWait"
    assert capture.columns.cpu_busy_percent is None
    assert capture.columns.gpu_busy_percent is None
    assert capture.samples[0].cpu_busy_ms == 5.0
    assert capture.samples[0].gpu_busy_ms == 14.0
    assert capture.samples[0].gpu_wait_ms == 12.0


def test_distinguishes_unitless_busy_from_explicit_percent_headers(tmp_path: Path) -> None:
    path = tmp_path / "busy-units.csv"
    path.write_text(
        "FrameTime,CPU Busy,GPUBusy,CPUBusyPercent,GPUBusyPercent\n"
        "16,5,14,40,90\n",
        encoding="utf-8",
    )

    capture = CsvReader().read(path)
    sample = capture.samples[0]
    assert capture.columns.cpu_busy_ms == "CPU Busy"
    assert capture.columns.gpu_busy_ms == "GPUBusy"
    assert capture.columns.cpu_busy_percent == "CPUBusyPercent"
    assert capture.columns.gpu_busy_percent == "GPUBusyPercent"
    assert sample.cpu_busy_ms == 5.0
    assert sample.gpu_busy_ms == 14.0
    assert sample.cpu_busy_percent == 40.0
    assert sample.gpu_busy_percent == 90.0


def test_reads_bom_and_missing_or_invalid_telemetry(tmp_path: Path) -> None:
    path = tmp_path / "bom.csv"
    path.write_text(
        "\ufeffMsBetweenDisplayChange,CPU Busy [%],GPU Busy [%],GPU Wait\n"
        "16,50,,bad\n17,nope,80,2\n",
        encoding="utf-8",
    )

    capture = CsvReader().read(path)

    assert capture.columns.frame_time == "MsBetweenDisplayChange"
    assert capture.samples[0].cpu_busy_percent == 50.0
    assert capture.samples[0].gpu_busy_percent is None
    assert capture.samples[0].gpu_wait_ms is None
    assert capture.samples[1].cpu_busy_percent is None


def test_converts_explicit_seconds_to_milliseconds() -> None:
    capture = CsvReader().read(FIXTURES / "seconds.csv")

    assert capture.columns.frame_time_unit == "seconds"
    assert [sample.frame_time_ms for sample in capture.samples] == [10.0, 20.0, 30.0]


def test_ambiguous_frame_time_defaults_to_ms_and_can_be_configured(tmp_path: Path) -> None:
    path = tmp_path / "ambiguous.csv"
    path.write_text("FrameTime\n0.5\n", encoding="utf-8")

    assert CsvReader().read(path).samples[0].frame_time_ms == 0.5
    assert CsvReader("seconds").read(path).samples[0].frame_time_ms == 500.0


def test_invalid_telemetry_is_missing_and_counted(tmp_path: Path) -> None:
    path = tmp_path / "invalid-telemetry.csv"
    path.write_text(
        "MsBetweenPresents,MsCPUBusy,MsGPUBusy,MsGPUWait,CPU Busy [%],GPU Busy [%]\n"
        "16,-1,nan,-2,-1,150\n",
        encoding="utf-8",
    )

    capture = CsvReader().read(path)
    sample = capture.samples[0]
    assert sample.cpu_busy_ms is None
    assert sample.gpu_busy_ms is None
    assert sample.gpu_wait_ms is None
    assert sample.cpu_busy_percent is None
    assert sample.gpu_busy_percent is None
    assert capture.invalid_telemetry_counts == {
        "cpu_busy_ms": 1,
        "gpu_busy_ms": 1,
        "cpu_busy_percent": 1,
        "gpu_busy_percent": 1,
        "gpu_wait_ms": 1,
    }
    assert capture.columns.missing_telemetry == ()


@pytest.mark.parametrize("content", ["", "MsBetweenPresents\n", "Other\n1\n", "MsBetweenPresents\nbad\n"])
def test_rejects_empty_or_unusable_csv(tmp_path: Path, content: str) -> None:
    path = tmp_path / "bad.csv"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(CsvReadError):
        CsvReader().read(path)


def test_rejects_malformed_csv(tmp_path: Path) -> None:
    path = tmp_path / "malformed.csv"
    path.write_text('MsBetweenPresents\n"16\n', encoding="utf-8")

    with pytest.raises(CsvReadError):
        CsvReader().read(path)


def test_rejects_rows_with_more_fields_than_headers(tmp_path: Path) -> None:
    path = tmp_path / "extra.csv"
    path.write_text("MsBetweenPresents\n16,unexpected\n", encoding="utf-8")

    with pytest.raises(CsvReadError, match="ヘッダー数"):
        CsvReader().read(path)


def test_rejects_rows_with_fewer_fields_than_headers(tmp_path: Path) -> None:
    path = tmp_path / "short.csv"
    path.write_text("MsBetweenPresents,MsCPUBusy\n16\n", encoding="utf-8")

    with pytest.raises(CsvReadError, match="フィールドが少なく"):
        CsvReader().read(path)


def test_wraps_path_resolution_errors(tmp_path: Path) -> None:
    with pytest.raises(CsvReadError):
        CsvReader().read("capture\0.csv")

    loop = tmp_path / "loop.csv"
    try:
        loop.symlink_to("loop.csv")
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"この環境ではシンボリックリンクを作成できません: {exc}")
    with pytest.raises(CsvReadError):
        CsvReader().read(loop)


@pytest.mark.parametrize(
    "content",
    [
        "FrameTimeSeconds\n1e308\n",
        "TimeInSeconds,FrameTime\n1.797e308,1e308\n",
    ],
)
def test_rejects_non_finite_derived_values(tmp_path: Path, content: str) -> None:
    path = tmp_path / "overflow.csv"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(CsvReadError, match="非有限値"):
        CsvReader().read(path)


@pytest.mark.parametrize("headers", [
    "FrameTime,FrameTime", "FrameTime, frame time ",
    "FrameTime,CPUBusy,CPU Busy", "FrameTime,CPU Busy [%],CPUBusy%",
])
def test_rejects_duplicate_headers_before_values_are_lost(tmp_path: Path, headers: str) -> None:
    path = tmp_path / "duplicate.csv"
    path.write_text(headers + "\n" + ",".join("16" for _ in headers.split(",")) + "\n")
    with pytest.raises(CsvReadError, match="重複"):
        CsvReader().read(path)


def test_percent_and_duration_columns_can_coexist(tmp_path: Path) -> None:
    path = tmp_path / "units.csv"
    path.write_text("FrameTime,CPUBusy,CPUBusy%\n16,5,80\n")
    sample = CsvReader().read(path).samples[0]
    assert (sample.cpu_busy_ms, sample.cpu_busy_percent) == (5, 80)


@pytest.mark.parametrize(("column", "value", "seconds", "unit", "reference"), [
    ("TimeInSeconds", "1.25", 1.25, "seconds", "capture_relative"),
    ("CPUStartTime", "1250", 1.25, "milliseconds", "capture_relative"),
    ("CPUStartTimeInMs", "1250", 1.25, "milliseconds", "capture_relative"),
    ("CPUStartTimeInSeconds", "1.25", 1.25, "seconds", "capture_relative"),
    ("TimeInMs", "1250", 1.25, "milliseconds", "capture_relative"),
    ("CPUStartQPCTime", "125000", 125, "milliseconds", "qpc_milliseconds"),
    ("CPUStartQPCTimeInMs", "125000", 125, "milliseconds", "qpc_milliseconds"),
])
def test_timestamp_units_are_explicit(
    tmp_path: Path, column: str, value: str, seconds: float, unit: str, reference: str
) -> None:
    path = tmp_path / "time.csv"
    path.write_text(f"FrameTime,{column}\n16,{value}\n")
    capture = CsvReader().read(path)
    assert capture.samples[0].time_seconds == seconds
    assert capture.columns.time_unit == unit
    assert capture.columns.time_reference == reference
    assert capture.quality.timestamp_imputed_count == 0


@pytest.mark.parametrize("column", ["CPUStartQPC", "QPCTime", "CPUStartDateTime"])
def test_unsupported_timestamp_is_estimated_and_flagged(tmp_path: Path, column: str) -> None:
    path = tmp_path / "qpc.csv"
    path.write_text(f"FrameTime,{column}\n10,12345\n20,67890\n")
    capture = CsvReader().read(path)
    assert [sample.time_seconds for sample in capture.samples] == [0, 0.01]
    assert capture.quality.timestamp_imputed_count == 2
    assert capture.quality.issues[0].code == "unsupported_timestamp"


def test_raw_qpc_timestamps_use_the_explicit_frequency_when_available(tmp_path: Path) -> None:
    path = tmp_path / "qpc.csv"
    path.write_text("FrameTime,CPUStartQPC\n16,100000000\n17,100166667\n")

    capture = CsvReader().read(path, qpc_frequency=10_000_000)

    assert [sample.time_seconds for sample in capture.samples] == [0.0, pytest.approx(0.0166667)]
    assert capture.columns.time_unit == "qpc_ticks"
    assert capture.columns.time_reference == "qpc_ticks"
    assert capture.quality.timestamp_imputed_count == 0


def test_qpc_window_filters_rows_using_raw_cpu_start_qpc(tmp_path: Path) -> None:
    path = tmp_path / "qpc-window.csv"
    path.write_text(
        "MsBetweenPresents,TimeInSeconds,CPUStartQPC,ProcessID\n"
        "100,0.0,1000,7\n"
        "10,0.1,1100,7\n"
        "20,0.2,1200,7\n"
        "200,0.3,1300,7\n",
        encoding="utf-8",
    )

    capture = CsvReader().read(path, qpc_frequency=1000, qpc_range_ticks=(1100, 1200))

    assert [sample.frame_time_ms for sample in capture.samples] == [10.0, 20.0]
    assert capture.columns.time_reference == "capture_relative"


def test_qpc_window_excludes_rows_before_pid_and_swap_chain_checks(tmp_path: Path) -> None:
    path = tmp_path / "qpc-window-identity.csv"
    path.write_text(
        "MsBetweenPresents,TimeInSeconds,CPUStartQPC,ProcessID,SwapChainAddress\n"
        "100,0.0,1000,not-a-pid,\n"
        "10,0.1,1100,7,0x10\n"
        "20,0.2,1200,7,0x10\n"
        "200,0.3,1300,9,0x20\n",
        encoding="utf-8",
    )

    capture = CsvReader().read(
        path,
        expected_process_id=7,
        qpc_frequency=1000,
        qpc_range_ticks=(1100, 1200),
    )

    assert [sample.frame_time_ms for sample in capture.samples] == [10.0, 20.0]
    assert capture.quality.identity_status == "single_process_and_swap_chain"
    assert capture.quality.mixed_swap_chain is False
    assert all(issue.code != "mixed_swap_chain" for issue in capture.quality.issues)


def test_qpc_window_requires_qpc_column_and_valid_bounds(tmp_path: Path) -> None:
    path = tmp_path / "relative-time.csv"
    path.write_text("MsBetweenPresents,TimeInSeconds\n16,0\n", encoding="utf-8")
    with pytest.raises(CsvReadError, match="CPUStartQPC"):
        CsvReader().read(path, qpc_frequency=1000, qpc_range_ticks=(1, 2))
    with pytest.raises(ValueError, match="QPC"):
        CsvReader().read(path, qpc_frequency=1000, qpc_range_ticks=(2, 2))


@pytest.mark.parametrize("timestamp_column", ["CPUStartTime", "CPUStartTimeInMs"])
def test_true_v2_frame_schema_and_generic_frame_semantics(tmp_path: Path, timestamp_column: str) -> None:
    path = tmp_path / "v2.csv"
    path.write_text(
        f"Application,ProcessID,SwapChainAddress,{timestamp_column},FrameTime,CPUBusy,GPUBusy,GPUWait\n"
        "synthetic.exe,42,0x10,1000,16,4,10,2\n"
    )
    capture = CsvReader("seconds").read(path)
    assert capture.columns.frame_time_semantics == "cpu_frame_interval"
    assert capture.samples[0].frame_time_ms == 16
    assert capture.samples[0].time_seconds == 1
    assert capture.quality.identity_status == "single_process_and_swap_chain"
    path.write_text("FrameTime\n16\n")
    assert CsvReader().read(path).columns.frame_time_semantics == "unspecified_frame_interval"


def test_legacy_gpu_active_and_new_app_start_aliases(tmp_path: Path) -> None:
    path = tmp_path / "legacy.csv"
    path.write_text("msBetweenPresents,msGPUActive\n16,12\n")
    capture = CsvReader().read(path)
    assert capture.samples[0].gpu_busy_ms == 12
    assert capture.columns.frame_time_semantics == "present_interval"
    path.write_text("MsBetweenAppStart,CPUStartTimeInSeconds,MsCPUBusy\n16,1,5\n")
    capture = CsvReader().read(path)
    assert capture.columns.frame_time_semantics == "cpu_frame_interval"
    assert capture.samples[0].time_seconds == 1


def test_quality_reasons_counts_and_bounded_examples(tmp_path: Path) -> None:
    path = tmp_path / "quality.csv"
    path.write_text(
        "FrameTime,TimeInSeconds,CPUBusy\n"
        ",0,1\nNA,0,1\nbad,0,1\nnan,0,1\ninf,0,1\n0,0,1\n-1,0,1\n"
        + "10,,NA\n" * 30
    )
    capture = CsvReader().read(path)
    quality = capture.quality
    assert quality.total_row_count == 37
    assert capture.skipped_row_count == 7
    assert quality.skipped_frame_counts == {
        "missing_frame_time": 2, "invalid_frame_time": 1,
        "non_finite_frame_time": 2, "non_positive_frame_time": 2,
    }
    assert quality.timestamp_imputed_count == 30
    assert quality.missing_telemetry_counts == {"time_seconds": 30, "cpu_busy_ms": 30}
    assert capture.invalid_telemetry_counts == {}
    assert len(quality.issues) == 20
    assert quality.issues_omitted_count == 17
    assert quality.issues[0].row_number == 2
    assert len(capture.samples) == 30  # No automatic trim.


def test_timestamp_repairs_preserve_observed_regressions(tmp_path: Path) -> None:
    path = tmp_path / "regression.csv"
    path.write_text("FrameTime,TimeInSeconds\n10,2\n10,\n10,bad\n10,1\n10,1\n")
    capture = CsvReader().read(path)
    assert [sample.time_seconds for sample in capture.samples] == pytest.approx([2, 2.01, 2.02, 1, 1])
    assert capture.quality.timestamp_regression_count == 1
    assert capture.quality.timestamp_duplicate_count == 1
    assert capture.quality.timestamp_imputed_count == 2
    assert capture.invalid_telemetry_counts == {"time_seconds": 1}
    assert capture.quality.missing_telemetry_counts == {"time_seconds": 1}


def test_mixed_pid_rejected_even_on_invalid_frame(tmp_path: Path) -> None:
    path = tmp_path / "mixed.csv"
    path.write_text("FrameTime,ProcessID\n16,1\nbad,2\n")
    with pytest.raises(CsvReadError, match="ProcessID.*混在"):
        CsvReader().read(path)


def test_mixed_swapchains_are_explicit_and_not_trimmed(tmp_path: Path) -> None:
    path = tmp_path / "swapchains.csv"
    path.write_text("FrameTime,ProcessID,SwapChainAddress\n16,1,0xA\n20,1,0xa\n30,1,0xB\n")
    capture = CsvReader().read(path)
    assert len(capture.samples) == 3
    assert capture.quality.mixed_swap_chain is True
    assert capture.quality.identity_status == "mixed_swap_chains"
    assert sum(issue.code == "mixed_swap_chain" for issue in capture.quality.issues) == 1


@pytest.mark.parametrize("pid", ["", "NA", "nan", "-1", "0", "1.5", "９９", "9" * 5000])
def test_bad_identity_is_rejected(tmp_path: Path, pid: str) -> None:
    path = tmp_path / "identity.csv"
    # Explicit UTF-8: the default locale encoding differs by platform
    # (cp932 on Japanese Windows) and must not change what the test feeds
    # the reader.
    path.write_text(f"FrameTime,ProcessID\n16,{pid}\n", encoding="utf-8")
    with pytest.raises(CsvReadError, match="ProcessID"):
        CsvReader().read(path)


@pytest.mark.parametrize("header", ["FrameTime[%]", "Frame Time Percent", "MsBetweenPresents%"])
def test_percent_frame_time_is_not_a_duration(tmp_path: Path, header: str) -> None:
    path = tmp_path / "percent-frame.csv"
    path.write_text(f"{header}\n16\n")
    with pytest.raises(CsvReadError, match="フレームタイム列"):
        CsvReader().read(path)


@pytest.mark.parametrize("percent_first", [False, True])
def test_percent_columns_cannot_shadow_durations_or_timestamps(tmp_path: Path, percent_first: bool) -> None:
    path = tmp_path / "percent-shadow.csv"
    pairs = [("FrameTime", "16"), ("TimeInSeconds", "2"), ("GPUWait", "3")]
    fake = [("FrameTime[%]", "99"), ("TimeInSeconds[%]", "99"), ("GPUWait[%]", "99")]
    fields = fake + pairs if percent_first else pairs + fake
    path.write_text(",".join(key for key, _ in fields) + "\n" + ",".join(value for _, value in fields) + "\n")
    sample = CsvReader().read(path).samples[0]
    assert (sample.frame_time_ms, sample.time_seconds, sample.gpu_wait_ms) == (16, 2, 3)


def test_display_interval_is_only_a_fallback(tmp_path: Path) -> None:
    path = tmp_path / "intervals.csv"
    path.write_text("MsBetweenDisplayChange,FrameTime\n30,16\n")
    assert CsvReader().read(path).samples[0].frame_time_ms == 16
    path.write_text("MsBetweenDisplayChange\n30\n")
    capture = CsvReader().read(path)
    assert capture.samples[0].frame_time_ms == 30
    assert capture.columns.frame_time_semantics == "display_change_interval"


def test_allow_truncated_final_row_keeps_valid_prefix(tmp_path: Path) -> None:
    path = tmp_path / "truncated.csv"
    path.write_text(
        "MsBetweenPresents,MsCPUBusy\n16.0,5.0\n17.0\n",
        encoding="utf-8",
    )

    capture = CsvReader(allow_truncated_final_row=True).read(path)

    assert len(capture.samples) == 1
    assert capture.skipped_row_count == 1
    assert capture.quality.skipped_frame_counts["truncated_final_row"] == 1
