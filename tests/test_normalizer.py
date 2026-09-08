from io import BytesIO
from pathlib import Path

import pytest

from perflens.artifact_store import ArtifactStoreError
from perflens.domain import Artifact, Run
from perflens.normalizer import NormalizationError, PresentMonNormalizer


FIXTURES = Path(__file__).parent / "fixtures"


class MemoryStore:
    def __init__(self, data: bytes, *, error: Exception | None = None) -> None:
        self.data = data
        self.error = error

    def open(self, artifact: Artifact) -> BytesIO:
        if self.error is not None:
            raise self.error
        return BytesIO(self.data)


def _artifact(run_id: str, *, artifact_id: str = "artifact:presentmon") -> Artifact:
    return Artifact(artifact_id, run_id, "raw_capture", "presentmon", "capture.csv", "text/csv")


def _run(artifact: Artifact) -> Run:
    return Run("run:normalize", artifact_ids=(artifact.artifact_id,))


def test_normalizes_existing_fixtures_through_stream_and_preserves_provenance() -> None:
    artifact = _artifact("run:normalize")
    run = _run(artifact)
    data = FIXTURES / "presentmon_official.csv"

    dataset = PresentMonNormalizer().normalize(run, (artifact,), MemoryStore(data.read_bytes()))

    assert dataset.schema_version == "presentmon-normalized-v1"
    assert dataset.source_artifact_ids == (artifact.artifact_id,)
    assert dataset.samples[0].source_artifact_id == artifact.artifact_id
    assert dataset.samples[0].values == {
        "frame_time": 16.0,
        "cpu_busy": 42.0,
        "gpu_busy": 91.0,
        "cpu_busy_time": 5.0,
        "gpu_busy_time": 14.0,
        "gpu_wait": 1.0,
    }
    assert dataset.samples[0].units["frame_time"] == "ms"
    assert dataset.samples[0].timestamp_ns == 0
    assert dataset.samples[0].duration_ns == 16_000_000
    assert dataset.events[0].kind == "normalization_quality"
    assert dataset.events[0].source_artifact_id == artifact.artifact_id
    assert dataset.events[0].derived is False
    assert dataset.events[0].attributes["summary.accepted_rows"] == "2"


def test_normalized_values_match_csv_reader_for_seconds_fixture() -> None:
    artifact = _artifact("run:normalize")
    run = _run(artifact)
    dataset = PresentMonNormalizer().normalize(
        run,
        (artifact,),
        MemoryStore((FIXTURES / "seconds.csv").read_bytes()),
    )

    assert [sample.values["frame_time"] for sample in dataset.samples] == [10.0, 20.0, 30.0]
    assert [sample.timestamp_ns for sample in dataset.samples] == [0, 10_000_000, 30_000_000]


def test_duration_telemetry_is_not_reported_as_wholly_missing_in_v2() -> None:
    artifact = _artifact("run:normalize")
    run = _run(artifact)
    dataset = PresentMonNormalizer().normalize(
        run,
        (artifact,),
        MemoryStore((FIXTURES / "presentmon_v2.csv").read_bytes()),
    )

    assert all("missing:cpu_busy" not in sample.quality_flags for sample in dataset.samples)
    assert all("missing:gpu_busy" not in sample.quality_flags for sample in dataset.samples)
    assert all("missing:gpu_wait" not in sample.quality_flags for sample in dataset.samples)


def test_missing_and_invalid_quality_is_canonical_and_bounded(tmp_path: Path) -> None:
    artifact = _artifact("run:normalize")
    run = _run(artifact)
    raw = (
        "FrameTime,TimeInSeconds,CPU Busy [%],GPU Busy [%]\n"
        ",0,,\nNA,0,nope,\n16,,50,\n"
    ).encode("utf-8-sig")

    dataset = PresentMonNormalizer().normalize(run, (artifact,), MemoryStore(raw))

    assert len(dataset.samples) == 1
    assert set(dataset.samples[0].quality_flags) == {"missing:gpu_busy", "missing:gpu_wait"}
    attributes = dataset.events[0].attributes
    assert attributes["summary.skipped_rows"] == "2"
    assert attributes["skip.missing_frame_time"] == "2"
    assert attributes["missing_telemetry.time_seconds"] == "1"
    assert attributes["quality.timestamp_imputed"] == "1"


@pytest.mark.parametrize(
    "artifacts,run",
    [
        ((), Run("run:normalize")),
        ((_artifact("run:normalize", artifact_id="a"), _artifact("run:normalize", artifact_id="b")), Run("run:normalize", artifact_ids=("a", "b"))),
        ((_artifact("other"),), Run("run:normalize", artifact_ids=("artifact:presentmon",))),
        ((_artifact("run:normalize"),), Run("run:normalize")),
    ],
)
def test_rejects_invalid_artifact_selection(artifacts: tuple[Artifact, ...], run: Run) -> None:
    with pytest.raises(NormalizationError):
        PresentMonNormalizer().normalize(run, artifacts, MemoryStore(b""))


def test_wraps_store_and_csv_errors() -> None:
    artifact = _artifact("run:normalize")
    run = _run(artifact)
    with pytest.raises(NormalizationError):
        PresentMonNormalizer().normalize(run, (artifact,), MemoryStore(b"", error=ArtifactStoreError("no")))
    with pytest.raises(NormalizationError) as error:
        PresentMonNormalizer().normalize(run, (artifact,), MemoryStore(b"not,csv\n1,2\n"))
    assert isinstance(error.value.__cause__, ValueError)


def test_raw_bytes_are_not_modified_and_event_id_is_reproducible() -> None:
    artifact = _artifact("run:normalize")
    run = _run(artifact)
    raw = (FIXTURES / "presentmon.csv").read_bytes()
    store = MemoryStore(raw)

    first = PresentMonNormalizer().normalize(run, (artifact,), store)
    second = PresentMonNormalizer().normalize(run, (artifact,), store)

    assert store.data == raw
    assert first.events == second.events
    assert len(first.events[0].event_id) <= 128
