"""PerfLens ingestion and analysis primitives."""

from .analysis import AnalysisPipeline, AnalysisResult, AnalysisSummary, StutterCandidate
from .ai_export import (
    AiAnalysisPromptBuilder,
    AiExportOptions,
    AiPromptError,
    AiPromptOptions,
    build_ai_export_payload,
    build_ai_prompt,
    generate_ai_prompt,
    generate_prompt,
)
from .bundle import BundleError, PresentMonBundle, load_presentmon_bundle
from .collector import (
    CaptureArtifact,
    CaptureBackend,
    CaptureError,
    CaptureHandle,
    CaptureRequest,
    PresentMonCliCollector,
)
from .csv_reader import CsvReadError, CsvReader
from .diagnostics import (
    BottleneckAnalyzer,
    BottleneckDiagnostic,
    DiagnosticConfidence,
    DiagnosticEvidence,
    DiagnosticKind,
)
from .models import CaptureData, CaptureQuality, DetectedColumns, FrameSample, QualityIssue
from .processes import (
    ProcessCandidate,
    ProcessDiscoveryError,
    ProcessIdentity,
    ProcessProvider,
    WindowsProcessProvider,
    score_process_candidate,
)
from .session import (
    SessionError,
    SessionHandle,
    SessionOrchestrator,
    SessionPaths,
    SessionResult,
    SessionState,
    SessionStore,
    default_session_root,
)
from .status_reader import StatusDocument, StatusReadError, StatusReader

__all__ = [
    "AnalysisPipeline",
    "AnalysisResult",
    "AnalysisSummary",
    "AiAnalysisPromptBuilder",
    "AiExportOptions",
    "AiPromptError",
    "AiPromptOptions",
    "BottleneckAnalyzer",
    "BottleneckDiagnostic",
    "BundleError",
    "build_ai_export_payload",
    "build_ai_prompt",
    "CaptureData",
    "CaptureQuality",
    "QualityIssue",
    "CaptureArtifact",
    "CaptureBackend",
    "CaptureError",
    "CaptureHandle",
    "CaptureRequest",
    "CsvReadError",
    "CsvReader",
    "DiagnosticConfidence",
    "DiagnosticEvidence",
    "DiagnosticKind",
    "DetectedColumns",
    "FrameSample",
    "generate_ai_prompt",
    "generate_prompt",
    "PresentMonCliCollector",
    "PresentMonBundle",
    "ProcessCandidate",
    "ProcessDiscoveryError",
    "ProcessIdentity",
    "ProcessProvider",
    "score_process_candidate",
    "SessionError",
    "SessionHandle",
    "SessionOrchestrator",
    "SessionPaths",
    "SessionResult",
    "SessionState",
    "SessionStore",
    "default_session_root",
    "StatusDocument",
    "StatusReadError",
    "StatusReader",
    "StutterCandidate",
    "WindowsProcessProvider",
    "load_presentmon_bundle",
]
