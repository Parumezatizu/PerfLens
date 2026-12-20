"""PresentMon-to-domain normalization adapter."""

from __future__ import annotations

import hashlib
import json

from .activity import activity_intervals_from_json, filter_capture_activity
from .analysis import trim_capture_edges
from .csv_reader import CsvReadError, CsvReader
from .domain import Artifact, Event, NormalizedDataset, Run, Sample
from .domain_compat import sample_from_frame
from .models import CaptureData
from .ports import ArtifactStore


class NormalizationError(ValueError):
    """Raised when a raw artifact cannot be normalized safely."""


def _stable_event_id(run_id: str, artifact_id: str) -> str:
    digest = hashlib.sha256(f"{run_id}\0{artifact_id}\0normalization_quality".encode("utf-8")).hexdigest()
    return f"event:normalization-quality:{digest}"


def _count_attributes(prefix: str, values: dict[str, int]) -> dict[str, str]:
    return {f"{prefix}.{key}": str(values[key]) for key in sorted(values)}


class PresentMonNormalizer:
    """Normalize one PresentMon CSV while preserving parser quality facts."""

    source_id = "presentmon"
    schema_version = "presentmon-normalized-v1"

    def normalize(
        self,
        run: Run,
        artifacts: tuple[Artifact, ...],
        store: ArtifactStore,
    ) -> NormalizedDataset:
        self._validate_inputs(run, artifacts, store)
        capture_artifacts = tuple(
            artifact
            for artifact in artifacts
            if artifact.role == "raw_capture" and artifact.source == self.source_id
        )
        if len(capture_artifacts) != 1:
            raise NormalizationError(
                "PresentMonのraw_capture artifactは正確に1件必要です"
            )
        artifact = capture_artifacts[0]
        if artifact.run_id != run.run_id:
            raise NormalizationError("artifact.run_idとrun.run_idが一致しません")
        if artifact.artifact_id not in run.artifact_ids:
            raise NormalizationError("raw artifactがRun.artifact_idsから参照されていません")

        return self.from_capture(run, artifact, self.read_capture(artifact, store, artifacts))

    def read_capture(
        self, artifact: Artifact, store: ArtifactStore, artifacts: tuple[Artifact, ...]
    ) -> CaptureData:
        # Timing and process identity belong to the capture, not comparison
        # settings. Older imports already retain them in the original manifest.
        trim_seconds = 0.0
        frequency = pid = None
        activity_payload = None
        for item in artifacts:
            if (item.role, item.source, item.schema_version) == ("manifest", "legacy-session", "legacy-session-v1"):
                if item.run_id != artifact.run_id:
                    raise NormalizationError("計測設定のRunが一致しません")
                with store.open(item) as stream:
                    metadata = json.load(stream)
                recorded = metadata.get("artifact")
                if isinstance(recorded, dict):
                    frequency = recorded.get("qpc_frequency")
                pid = metadata["process"]["pid"]
                trim_seconds = metadata["capture"].get("edge_trim_seconds", 0.0)
                activity_payload = metadata.get("activity_filter")
                break
        try:
            stream = store.open(artifact)
        except Exception as exc:
            raise NormalizationError("raw PresentMon artifactを開けません") from exc
        try:
            capture = CsvReader(allow_truncated_final_row=True).read_stream(
                stream,
                source_path=artifact.uri,
                qpc_frequency=frequency,
                expected_process_id=pid,
            )
        except CsvReadError as exc:
            raise NormalizationError("PresentMon CSVの読み取りに失敗しました") from exc
        except Exception as exc:
            raise NormalizationError("PresentMon CSVのストリーム処理に失敗しました") from exc

        capture = trim_capture_edges(capture, trim_seconds)
        stored = activity_intervals_from_json(activity_payload)
        if stored is not None:
            return filter_capture_activity(capture, stored_intervals=stored).capture
        return filter_capture_activity(capture).capture

    def from_capture(self, run: Run, artifact: Artifact, capture: CaptureData) -> NormalizedDataset:
        samples = tuple(self._sample(run, artifact, capture, index) for index in range(len(capture.samples)))
        quality_event = self._quality_event(run, artifact, capture)
        return NormalizedDataset(
            run_id=run.run_id,
            samples=samples,
            events=(quality_event,),
            schema_version=self.schema_version,
            source_artifact_ids=(artifact.artifact_id,),
        )

    @staticmethod
    def _validate_inputs(
        run: Run, artifacts: tuple[Artifact, ...], store: ArtifactStore
    ) -> None:
        if not isinstance(run, Run):
            raise NormalizationError("runはRun型である必要があります")
        if not isinstance(artifacts, tuple) or not all(isinstance(item, Artifact) for item in artifacts):
            raise NormalizationError("artifactsはArtifactのtupleである必要があります")
        if not hasattr(store, "open"):
            raise NormalizationError("storeはArtifactStore互換のopenを提供する必要があります")

    @staticmethod
    def _sample(run: Run, artifact: Artifact, capture: CaptureData, index: int) -> Sample:
        frame = capture.samples[index]
        missing_flags = tuple(
            flag
            for flag, present in (
                ("missing:cpu_busy", frame.cpu_busy_percent is not None or frame.cpu_busy_ms is not None),
                ("missing:gpu_busy", frame.gpu_busy_percent is not None or frame.gpu_busy_ms is not None),
                ("missing:gpu_wait", frame.gpu_wait_ms is not None),
            )
            if not present
        )
        return sample_from_frame(
            run.run_id,
            frame,
            source_artifact_id=artifact.artifact_id,
            quality_flags=missing_flags,
        )

    @staticmethod
    def _quality_event(run: Run, artifact: Artifact, capture: CaptureData) -> Event:
        quality = capture.quality
        attributes: dict[str, str] = {
            "summary.total_rows": str(quality.total_row_count),
            "summary.accepted_rows": str(len(capture.samples)),
            "summary.skipped_rows": str(capture.skipped_row_count),
            "summary.issues": str(len(quality.issues) + quality.issues_omitted_count),
            "summary.issues_omitted": str(quality.issues_omitted_count),
            "summary.identity_status": quality.identity_status,
            "summary.mixed_swap_chain": str(quality.mixed_swap_chain).lower(),
            "quality.timestamp_imputed": str(quality.timestamp_imputed_count),
            "quality.timestamp_regression": str(quality.timestamp_regression_count),
            "quality.timestamp_duplicate": str(quality.timestamp_duplicate_count),
            "quality.issues_count": str(len(quality.issues)),
        }
        attributes.update(_count_attributes("skip", quality.skipped_frame_counts))
        attributes.update(_count_attributes("invalid_telemetry", capture.invalid_telemetry_counts))
        attributes.update(_count_attributes("missing_telemetry", quality.missing_telemetry_counts))
        for index, issue in enumerate(quality.issues):
            attributes[f"issue.{index}.row_number"] = str(issue.row_number)
            attributes[f"issue.{index}.code"] = issue.code
        return Event(
            event_id=_stable_event_id(run.run_id, artifact.artifact_id),
            run_id=run.run_id,
            kind="normalization_quality",
            timestamp_ns=0,
            attributes=attributes,
            source_artifact_id=artifact.artifact_id,
            derived=False,
        )


__all__ = ["NormalizationError", "PresentMonNormalizer"]
