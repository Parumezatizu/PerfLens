"""Pipeline ports for collectors, storage, normalization, and analysis."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

from .comparison import ComparisonInput, ComparisonResult
from .domain import (
    AnalysisReport,
    Artifact,
    Environment,
    NormalizedDataset,
    Run,
)


@dataclass(frozen=True, slots=True)
class CollectionHandle:
    """Opaque collector state; source adapters may add private state."""

    run_id: str
    collector_id: str


@dataclass(frozen=True, slots=True)
class CollectionResult:
    """Raw collection output before normalization."""

    run: Run
    artifacts: tuple[Artifact, ...]
    source_event_ids: tuple[str, ...] = ()


class Collector(Protocol):
    """Collect raw artifacts without constructing analysis-domain Samples."""

    collector_id: str

    def start(self, run: Run, environment: Environment, output_directory: Path) -> CollectionHandle:
        ...

    def stop(self, handle: CollectionHandle) -> CollectionResult:
        ...


class ArtifactStore(Protocol):
    """Persist and retrieve immutable artifacts."""

    def put(self, artifact: Artifact, source: BinaryIO) -> Artifact:
        ...

    def open(self, artifact: Artifact) -> BinaryIO:
        ...

    def list_for_run(self, run_id: str) -> tuple[Artifact, ...]:
        ...


class Normalizer(Protocol):
    """Convert one source/schema into the source-neutral dataset."""

    source_id: str
    schema_version: str

    def normalize(self, run: Run, artifacts: tuple[Artifact, ...], store: ArtifactStore) -> NormalizedDataset:
        ...


class AnalysisEngine(Protocol):
    """Produce deterministic derived metrics and events."""

    engine_version: str
    definition_version: str

    def analyze(self, run: Run, dataset: NormalizedDataset, environment: Environment) -> AnalysisReport:
        ...


class ComparisonEngine(Protocol):
    """Compare completed reports after checking metric compatibility."""

    def compare(
        self,
        baseline: ComparisonInput,
        target: ComparisonInput,
        metric_keys: tuple[str, ...] | None = None,
    ) -> ComparisonResult:
        ...


__all__ = [
    "AnalysisEngine",
    "ArtifactStore",
    "CollectionHandle",
    "CollectionResult",
    "Collector",
    "ComparisonEngine",
    "ComparisonInput",
    "ComparisonResult",
    "Normalizer",
]
