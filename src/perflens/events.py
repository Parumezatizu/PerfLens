"""Deterministic stall-episode extraction and user-confirmed gameplay stats.

A stall episode is an *observation*, never a cause: grouping uses only frame
times and time gaps, so an episode cannot tell loading apart from a gameplay
hitch. Loading-vs-gameplay labels come exclusively from user answers, and
gameplay statistics exclude only user-confirmed loading intervals. Nothing
is ever auto-excluded, and every exclusion records its interval and basis.

All functions are pure and deterministic: the same Raw frames always yield
the same episodes, and the same answers always yield the same gameplay
statistics.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping

from .analysis import AnalysisPipeline, AnalysisSummary
from .domain import NormalizedDataset
from .models import CaptureData, DetectedColumns, FrameSample


EVENTS_VERSION = 1
ANSWERS_FILENAME = "event_answers.json"

# Consecutive stall frames separated by less than this gap belong to one
# episode (one loading/in-hitch event can span several threshold crossings).
EPISODE_MERGE_GAP_S = 1.0
# Only stalls a person would notice and remember are worth a question:
# a quarter-second of wall-clock stall, or a single frame of 100 ms+.
QUESTION_MIN_WALL_MS = 250.0
QUESTION_MIN_MAX_FRAME_MS = 100.0
MAX_QUESTIONS_PER_SESSION = 3


class EventAnswersError(ValueError):
    """Raised when a stored event-answers file is unreadable or invalid."""


@dataclass(frozen=True, slots=True)
class EpisodeFrame:
    """The minimal per-frame view needed for episode extraction."""

    frame_index: int
    time_seconds: float
    frame_time_ms: float
    gpu_wait_ms: float | None = None


@dataclass(frozen=True, slots=True)
class StallEpisode:
    """One observed stall interval. Contains no cause assessment."""

    episode_id: str
    start_frame_index: int
    end_frame_index: int
    start_seconds: float
    end_seconds: float
    frame_count: int
    stall_frame_count: int
    total_stall_ms: float
    max_frame_time_ms: float
    max_gpu_wait_ms: float | None = None
    mean_gpu_wait_ms: float | None = None
    stall_threshold_ms: float = 0.0
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EventAnswer:
    """One user label for an episode. Only "loading" affects statistics."""

    episode_id: str
    label: str
    answered_at: str
    source: str = "user"
    events_version: int = EVENTS_VERSION

    def __post_init__(self) -> None:
        if self.label not in ("loading", "gameplay", "skipped"):
            raise ValueError("labelはloading/gameplay/skippedである必要があります")
        if not isinstance(self.episode_id, str) or not self.episode_id:
            raise ValueError("episode_idが不正です")
        if self.source != "user":
            raise ValueError("sourceはuserである必要があります")
        if self.events_version != EVENTS_VERSION:
            raise ValueError("events_versionが現在の抽出と一致しません")


@dataclass(frozen=True, slots=True)
class ExcludedInterval:
    """One time range removed from gameplay statistics, with its basis."""

    start_seconds: float
    end_seconds: float
    episode_id: str
    basis: str


@dataclass(frozen=True, slots=True)
class GameplayPerformance:
    """Gameplay-only statistics with a full exclusion record."""

    summary: AnalysisSummary
    included_frame_count: int
    excluded_frame_count: int
    excluded_intervals: tuple[ExcludedInterval, ...] = ()
    note: str = ""


def frames_from_capture(capture: CaptureData) -> tuple[EpisodeFrame, ...]:
    """Project normalized frames to the episode extractor's view."""

    return tuple(
        EpisodeFrame(
            frame_index=sample.frame_index,
            time_seconds=sample.time_seconds,
            frame_time_ms=sample.frame_time_ms,
            gpu_wait_ms=sample.gpu_wait_ms,
        )
        for sample in capture.samples
    )


def frames_from_dataset(dataset: NormalizedDataset) -> tuple[EpisodeFrame, ...]:
    """Project canonical dataset samples to the episode extractor's view."""

    frames: list[EpisodeFrame] = []
    for position, sample in enumerate(dataset.samples):
        values = sample.values
        frame_time = values.get("frame_time")
        if isinstance(frame_time, bool) or not isinstance(frame_time, (int, float)):
            continue
        gpu_wait = values.get("gpu_wait")
        if isinstance(gpu_wait, bool) or not isinstance(gpu_wait, (int, float)):
            gpu_wait_value: float | None = None
        else:
            gpu_wait_value = float(gpu_wait)
        index = position
        if isinstance(sample.sample_id, str) and sample.sample_id.startswith("frame:"):
            try:
                index = int(sample.sample_id.split(":", 1)[1])
            except ValueError:
                index = position
        frames.append(
            EpisodeFrame(
                frame_index=index,
                time_seconds=sample.timestamp_ns / 1_000_000_000,
                frame_time_ms=float(frame_time),
                gpu_wait_ms=gpu_wait_value,
            )
        )
    return tuple(frames)


def extract_stall_episodes(
    frames: Iterable[EpisodeFrame],
    *,
    stall_threshold_ms: float,
) -> tuple[StallEpisode, ...]:
    """Group threshold-crossing frames into stall episodes.

    Two stall frames belong to one episode when less than
    EPISODE_MERGE_GAP_S seconds pass between them; anything else starts a
    new episode. Only facts are recorded: times, counts, durations, and the
    observed GPUWait values. No cause is inferred.
    """

    if isinstance(stall_threshold_ms, bool) or not isinstance(stall_threshold_ms, (int, float)):
        raise ValueError("stall_threshold_msは数値である必要があります")
    threshold = float(stall_threshold_ms)
    if not math.isfinite(threshold) or threshold <= 0:
        raise ValueError("stall_threshold_msは有限の正数である必要があります")
    ordered = sorted(frames, key=lambda item: (item.time_seconds, item.frame_index))
    episodes: list[StallEpisode] = []
    current: list[EpisodeFrame] = []
    for frame in ordered:
        if frame.frame_time_ms < threshold:
            continue
        if current and frame.time_seconds - current[-1].time_seconds >= EPISODE_MERGE_GAP_S:
            episodes.append(_close_episode(len(episodes), current, threshold))
            current = []
        current.append(frame)
    if current:
        episodes.append(_close_episode(len(episodes), current, threshold))
    return tuple(episodes)


def _close_episode(
    index: int, frames: list[EpisodeFrame], threshold: float
) -> StallEpisode:
    first = frames[0]
    last = frames[-1]
    waits = [item.gpu_wait_ms for item in frames if item.gpu_wait_ms is not None]
    total = math.fsum(item.frame_time_ms for item in frames)
    maximum = max(item.frame_time_ms for item in frames)
    evidence = [
        f"計測開始から{format_offset(first.time_seconds)}〜{format_offset(last.time_seconds)}に"
        f"停止（{len(frames)}フレーム、最大フレーム{maximum:.1f}ms）",
    ]
    if waits:
        evidence.append(f"同区間のGPUWait最大値は{max(waits):.1f}msです（観測値であり原因の特定ではありません）")
    return StallEpisode(
        episode_id=f"ep-{first.frame_index:06d}-{len(frames):04d}",
        start_frame_index=first.frame_index,
        end_frame_index=last.frame_index,
        start_seconds=first.time_seconds,
        end_seconds=last.time_seconds,
        frame_count=last.frame_index - first.frame_index + 1,
        stall_frame_count=len(frames),
        total_stall_ms=total,
        max_frame_time_ms=maximum,
        max_gpu_wait_ms=max(waits) if waits else None,
        mean_gpu_wait_ms=(math.fsum(waits) / len(waits)) if waits else None,
        stall_threshold_ms=threshold,
        evidence=tuple(evidence),
    )


def is_significant(episode: StallEpisode) -> bool:
    """Whether a stall is big enough that a person could remember it."""

    wall_ms = (episode.end_seconds - episode.start_seconds) * 1000.0
    return wall_ms >= QUESTION_MIN_WALL_MS or episode.max_frame_time_ms >= QUESTION_MIN_MAX_FRAME_MS


def select_questions(
    episodes: Iterable[StallEpisode],
    *,
    max_questions: int = MAX_QUESTIONS_PER_SESSION,
) -> tuple[StallEpisode, ...]:
    """Pick at most max_questions significant episodes, worst first."""

    if isinstance(max_questions, bool) or not isinstance(max_questions, int) or max_questions < 0:
        raise ValueError("max_questionsは0以上の整数である必要があります")
    significant = [episode for episode in episodes if is_significant(episode)]
    significant.sort(key=lambda episode: (-episode.total_stall_ms, episode.start_seconds))
    return tuple(significant[:max_questions])


def format_offset(seconds: float) -> str:
    """Format a capture offset the way questions address it ("約20秒")."""

    total = max(0, int(round(seconds)))
    if total < 60:
        return f"約{total}秒"
    minutes, rest = divmod(total, 60)
    if minutes < 60:
        return f"約{minutes}分{rest}秒"
    hours, minutes = divmod(minutes, 60)
    return f"約{hours}時間{minutes}分"


def question_text(episode: StallEpisode, position: int, total: int) -> str:
    """Build the user-facing confirmation question for one episode."""

    wall_ms = (episode.end_seconds - episode.start_seconds) * 1000.0
    return (
        f"計測開始から{format_offset(episode.start_seconds)}の地点で"
        f"大きな処理停止がありました（約{wall_ms / 1000.0:.1f}秒、"
        f"最大フレーム{episode.max_frame_time_ms:.1f}ms）。"
        f"この時間帯にロードやエリア移動を行いましたか？（{position}/{total}）"
    )


def answers_path(directory: str | Path) -> Path:
    """Return the answers file path inside a session or run directory."""

    return Path(directory).expanduser() / ANSWERS_FILENAME


def read_answers(directory: str | Path) -> tuple[EventAnswer, ...]:
    """Read stored answers; a missing file means "not answered yet".

    Accepts the run/session directory or the answers file itself, so callers
    holding either form cannot double-append the filename.
    """

    path = Path(directory).expanduser()
    if path.is_file() and path.name == ANSWERS_FILENAME:
        return read_answers_file(path)
    return read_answers_file(answers_path(path))


def read_answers_file(path: str | Path) -> tuple[EventAnswer, ...]:
    """Read stored answers from an explicit file path (CLI --event-answers)."""

    target = Path(path).expanduser()
    try:
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ()
    except OSError as exc:
        raise EventAnswersError(f"回答ファイルを読み込めません: {path}") from exc
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise EventAnswersError(f"回答ファイルが壊れています: {path}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("answers"), list):
        raise EventAnswersError(f"回答ファイルの形式が不正です: {path}")
    if payload.get("version") != EVENTS_VERSION:
        raise EventAnswersError(f"回答ファイルのversionが一致しません: {path}")
    answers: list[EventAnswer] = []
    for item in payload["answers"]:
        if not isinstance(item, dict):
            raise EventAnswersError(f"回答ファイルの形式が不正です: {path}")
        try:
            answers.append(
                EventAnswer(
                    episode_id=item["episode_id"],
                    label=item["label"],
                    answered_at=item["answered_at"],
                    source=item.get("source", "user"),
                    events_version=item.get("events_version", EVENTS_VERSION),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise EventAnswersError(f"回答ファイルの形式が不正です: {path}") from exc
    return tuple(answers)


def write_answer(directory: str | Path, answer: EventAnswer) -> EventAnswer:
    """Append or replace one answer atomically (validated on write)."""

    if not isinstance(answer, EventAnswer):
        raise EventAnswersError("answerはEventAnswerである必要があります")
    try:
        target = answers_path(directory)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink():
            raise EventAnswersError("回答ファイルにsymlinkは指定できません")
        try:
            existing = read_answers(target.parent)
        except EventAnswersError:
            existing = ()
        merged = [item for item in existing if item.episode_id != answer.episode_id]
        merged.append(answer)
        merged.sort(key=lambda item: item.episode_id)
        payload = {
            "version": EVENTS_VERSION,
            "answers": [
                {
                    "episode_id": item.episode_id,
                    "label": item.label,
                    "answered_at": item.answered_at,
                    "source": item.source,
                    "events_version": item.events_version,
                }
                for item in merged
            ],
        }
        text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        descriptor, temporary = tempfile.mkstemp(
            prefix=".event_answers.", suffix=".tmp", dir=str(target.parent)
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
    except EventAnswersError:
        raise
    except (OSError, TypeError, ValueError) as exc:
        raise EventAnswersError(f"回答ファイルを保存できません: {answer.episode_id}") from exc
    return answer


def current_timestamp() -> str:
    """Return a UTC ISO-8601 timestamp for new answers."""

    return datetime.now(timezone.utc).isoformat()


def pending_questions(
    episodes: Iterable[StallEpisode],
    answers: Iterable[EventAnswer],
    *,
    max_questions: int = MAX_QUESTIONS_PER_SESSION,
) -> tuple[StallEpisode, ...]:
    """Return significant episodes that still need a user answer."""

    answered = {answer.episode_id for answer in answers}
    return tuple(
        episode
        for episode in select_questions(episodes, max_questions=max_questions)
        if episode.episode_id not in answered
    )


def gameplay_excluded_intervals(
    episodes: Iterable[StallEpisode],
    answers: Iterable[EventAnswer],
) -> tuple[ExcludedInterval, ...]:
    """Map user-confirmed loading answers to excluded time ranges.

    Only label "loading" excludes. "gameplay" and "skipped" never remove
    frames; answers for unknown episodes or other extraction versions are
    ignored instead of failing, because the extractor may evolve.
    """

    by_id = {episode.episode_id: episode for episode in episodes}
    intervals: list[ExcludedInterval] = []
    for answer in answers:
        if answer.label != "loading":
            continue
        if answer.events_version != EVENTS_VERSION:
            continue
        episode = by_id.get(answer.episode_id)
        if episode is None:
            continue
        intervals.append(
            ExcludedInterval(
                start_seconds=episode.start_seconds,
                end_seconds=episode.end_seconds,
                episode_id=episode.episode_id,
                basis="user-confirmed-loading",
            )
        )
    intervals.sort(key=lambda item: (item.start_seconds, item.end_seconds))
    return tuple(intervals)


def compute_gameplay_performance(
    capture: CaptureData,
    episodes: Iterable[StallEpisode],
    answers: Iterable[EventAnswer],
) -> GameplayPerformance | None:
    """Recompute statistics on frames outside user-confirmed loading.

    Returns None when no loading interval is confirmed, so callers show the
    original statistics unchanged. The summary math is the same
    AnalysisPipeline code path as the original statistics.
    """

    intervals = gameplay_excluded_intervals(episodes, answers)
    if not intervals:
        return None
    kept = tuple(
        sample
        for sample in capture.samples
        if not any(item.start_seconds <= sample.time_seconds <= item.end_seconds for item in intervals)
    )
    excluded_count = len(capture.samples) - len(kept)
    if not kept:
        return GameplayPerformance(
            summary=AnalysisPipeline().run(capture).summary,
            included_frame_count=0,
            excluded_frame_count=excluded_count,
            excluded_intervals=intervals,
            note="確認されたロード区間が全フレームを覆うため、通常プレイ性能を計算できません。",
        )
    filtered = CaptureData(
        capture.source_path,
        capture.columns,
        kept,
        skipped_row_count=capture.skipped_row_count,
        invalid_telemetry_counts=dict(capture.invalid_telemetry_counts),
        quality=capture.quality,
    )
    summary = AnalysisPipeline().run(filtered).summary
    return GameplayPerformance(
        summary=summary,
        included_frame_count=len(kept),
        excluded_frame_count=excluded_count,
        excluded_intervals=intervals,
        note=(
            f"ユーザー確認のロード{len(intervals)}区間（{excluded_count}フレーム）を除いて再計算しました。"
            "元の統計はそのまま残ります。"
        ),
    )


def engine_stutter_threshold_ms(report: object) -> float | None:
    """Read the engine's stutter threshold from a reanalysis report, if present."""

    metrics = getattr(report, "derived_metrics", None)
    if not isinstance(metrics, tuple):
        return None
    for metric in metrics:
        if getattr(metric, "key", None) == "stutter_threshold_ms":
            value = getattr(metric, "value", None)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            result = float(value)
            return result if math.isfinite(result) and result > 0 else None
    return None


def gameplay_capture_from_dataset(dataset: NormalizedDataset) -> CaptureData | None:
    """Rebuild minimal frames from a history dataset for gameplay statistics.

    Only summary numbers are reused; the synthetic columns carry no
    provenance claims. Returns None when frame times are missing.
    """

    samples: list[FrameSample] = []
    for position, sample in enumerate(dataset.samples):
        values = sample.values if isinstance(sample.values, Mapping) else {}
        frame_time = values.get("frame_time")
        if isinstance(frame_time, bool) or not isinstance(frame_time, (int, float)):
            return None
        index = position
        if isinstance(sample.sample_id, str) and sample.sample_id.startswith("frame:"):
            try:
                index = int(sample.sample_id.split(":", 1)[1])
            except ValueError:
                index = position
        samples.append(
            FrameSample(
                index,
                float(frame_time),
                sample.timestamp_ns / 1_000_000_000,
                _optional_number(values.get("cpu_busy")),
                _optional_number(values.get("gpu_busy")),
                _optional_number(values.get("gpu_wait")),
                _optional_number(values.get("cpu_busy_time")),
                _optional_number(values.get("gpu_busy_time")),
            )
        )
    if not samples:
        return None
    columns = DetectedColumns(frame_time="frame_time", frame_time_unit="milliseconds")
    return CaptureData(Path("history"), columns, tuple(samples))


def _optional_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def episodes_to_json(episodes: Iterable[StallEpisode], *, limit: int = 8) -> list[dict[str, object]]:
    """Serialize episodes for AI handoffs and exports (bounded, facts only)."""

    items: list[dict[str, object]] = []
    for episode in list(episodes)[: max(0, limit)]:
        items.append(
            {
                "episode_id": episode.episode_id,
                "start_seconds": round(episode.start_seconds, 3),
                "end_seconds": round(episode.end_seconds, 3),
                "wall_ms": round((episode.end_seconds - episode.start_seconds) * 1000.0, 1),
                "stall_frame_count": episode.stall_frame_count,
                "total_stall_ms": round(episode.total_stall_ms, 1),
                "max_frame_time_ms": round(episode.max_frame_time_ms, 1),
                "max_gpu_wait_ms": (
                    round(episode.max_gpu_wait_ms, 1) if episode.max_gpu_wait_ms is not None else None
                ),
                "evidence": list(episode.evidence),
                "cause": "unknown (user confirmation required)",
            }
        )
    return items


def gameplay_to_json(
    gameplay: GameplayPerformance | None,
    answers: Iterable[EventAnswer],
) -> dict[str, object] | None:
    """Serialize gameplay statistics with their exclusion record."""

    if gameplay is None:
        return None
    summary = gameplay.summary
    return {
        "average_fps": summary.average_fps,
        "one_percent_low_fps": summary.one_percent_low_fps,
        "zero_one_percent_low_fps": summary.zero_one_percent_low_fps,
        "frame_time_p95_ms": summary.frame_time_p95_ms,
        "included_frame_count": gameplay.included_frame_count,
        "excluded_frame_count": gameplay.excluded_frame_count,
        "excluded_intervals": [
            {
                "start_seconds": round(item.start_seconds, 3),
                "end_seconds": round(item.end_seconds, 3),
                "episode_id": item.episode_id,
                "basis": item.basis,
            }
            for item in gameplay.excluded_intervals
        ],
        "answered_episodes": sorted({answer.episode_id for answer in answers}),
        "note": gameplay.note,
    }


__all__ = [
    "ANSWERS_FILENAME",
    "EPISODE_MERGE_GAP_S",
    "EVENTS_VERSION",
    "MAX_QUESTIONS_PER_SESSION",
    "EventAnswer",
    "EventAnswersError",
    "ExcludedInterval",
    "GameplayPerformance",
    "StallEpisode",
    "compute_gameplay_performance",
    "current_timestamp",
    "engine_stutter_threshold_ms",
    "episodes_to_json",
    "format_offset",
    "frames_from_capture",
    "frames_from_dataset",
    "extract_stall_episodes",
    "gameplay_capture_from_dataset",
    "gameplay_excluded_intervals",
    "gameplay_to_json",
    "is_significant",
    "pending_questions",
    "question_text",
    "read_answers",
    "select_questions",
    "write_answer",
]
