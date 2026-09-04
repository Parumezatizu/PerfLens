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
