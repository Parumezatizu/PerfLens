"""PerfLens ingestion and analysis primitives."""

from .analysis import AnalysisPipeline, AnalysisResult, AnalysisSummary, StutterCandidate
from .csv_reader import CsvReadError, CsvReader
from .models import CaptureData, DetectedColumns, FrameSample
from .status_reader import StatusDocument, StatusReadError, StatusReader

__all__ = [
    "AnalysisPipeline",
    "AnalysisResult",
    "AnalysisSummary",
    "CaptureData",
    "CsvReadError",
    "CsvReader",
    "DetectedColumns",
    "FrameSample",
    "StatusDocument",
    "StatusReadError",
    "StatusReader",
    "StutterCandidate",
]
