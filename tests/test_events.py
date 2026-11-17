"""Unit tests for deterministic stall-episode extraction and gameplay stats."""

from __future__ import annotations

from pathlib import Path

import pytest

from perflens import AnalysisPipeline, BottleneckAnalyzer, CaptureData
from perflens.events import (
    EventAnswer,
    EventAnswersError,
    current_timestamp,
    compute_gameplay_performance,
    episodes_to_json,
    extract_stall_episodes,
    format_offset,
    frames_from_capture,
    gameplay_excluded_intervals,
    gameplay_to_json,
    is_significant,
    pending_questions,
    question_text,
    read_answers,
    select_questions,
    write_answer,
    EpisodeFrame,
)
from perflens.models import DetectedColumns, FrameSample


def _frames() -> tuple[EpisodeFrame, ...]:
    # Two stall groups: a 3-frame hitch around t=20s and a single 500 ms
    # teleport-like stall at t=40s, plus gameplay-speed frames elsewhere.
    items: list[EpisodeFrame] = []
    index = 0
    for tenth in range(600):
        items.append(EpisodeFrame(index, tenth / 10, 16.6, 1.0))
        index += 1
    for offset, frame_ms in ((0.0, 120.0), (0.05, 200.0), (0.1, 150.0)):
        items.append(EpisodeFrame(index, 20.0 + offset, frame_ms, 100.0))
        index += 1
    items.append(EpisodeFrame(index, 40.0, 501.6, 492.4))
    return tuple(items)


def test_episodes_group_nearby_stalls_and_keep_facts() -> None:
    episodes = extract_stall_episodes(_frames(), stall_threshold_ms=30.0)

    assert len(episodes) == 2
    first, second = episodes
    assert first.stall_frame_count == 3
    assert second.max_frame_time_ms == pytest.approx(501.6)
    assert second.max_gpu_wait_ms == pytest.approx(492.4)
    assert second.total_stall_ms == pytest.approx(501.6)
    assert all("ロード" not in message for message in second.evidence)
    assert any("原因の特定ではありません" in message for message in second.evidence)
    assert second.episode_id.startswith("ep-")
    assert first.episode_id != second.episode_id


def test_episodes_split_on_gaps_and_validate_threshold() -> None:
    frames = (
        EpisodeFrame(0, 0.0, 100.0, None),
        EpisodeFrame(1, 5.0, 100.0, None),
    )
    episodes = extract_stall_episodes(frames, stall_threshold_ms=30.0)
    assert len(episodes) == 2

    with pytest.raises(ValueError):
        extract_stall_episodes(frames, stall_threshold_ms=0.0)
    with pytest.raises(ValueError):
        extract_stall_episodes(frames, stall_threshold_ms=float("nan"))


def test_significance_and_question_cap() -> None:
    episodes = extract_stall_episodes(_frames(), stall_threshold_ms=30.0)

    assert all(is_significant(episode) for episode in episodes)
    tiny = EpisodeFrame(999, 100.0, 35.0, None)
    (small,) = extract_stall_episodes((tiny,), stall_threshold_ms=30.0)
    assert not is_significant(small)
    assert select_questions(episodes, max_questions=1)[0].max_frame_time_ms == pytest.approx(501.6)
    with pytest.raises(ValueError):
        select_questions(episodes, max_questions=-1)


def test_question_text_names_time_and_size() -> None:
    (episode,) = select_questions(
        extract_stall_episodes(_frames(), stall_threshold_ms=30.0), max_questions=1
    )
    text = question_text(episode, 1, 2)

    assert "約40秒" in text
    assert "501.6ms" in text
    assert "ロードやエリア移動" in text
    assert "（1/2）" in text


def test_format_offset_units() -> None:
    assert format_offset(20.0) == "約20秒"
    assert format_offset(80.0) == "約1分20秒"
    assert format_offset(3725.0) == "約1時間2分"


def test_answers_round_trip_and_validation(tmp_path: Path) -> None:
    assert read_answers(tmp_path) == ()

    answer = EventAnswer("ep-000100-0003", "loading", current_timestamp())
    write_answer(tmp_path, answer)
    assert read_answers(tmp_path) == (answer,)

    replaced = EventAnswer("ep-000100-0003", "gameplay", current_timestamp())
    write_answer(tmp_path, replaced)
    assert read_answers(tmp_path) == (replaced,)

    with pytest.raises(ValueError):
        EventAnswer("ep-1", "maybe", current_timestamp())
    with pytest.raises(ValueError):
        EventAnswer("ep-1", "loading", current_timestamp(), events_version=999)

    (tmp_path / "event_answers.json").write_text("not json", encoding="utf-8")
    with pytest.raises(EventAnswersError):
        read_answers(tmp_path)


def test_pending_questions_skip_answered_and_dismissed() -> None:
    episodes = extract_stall_episodes(_frames(), stall_threshold_ms=30.0)
    assert len(pending_questions(episodes, ())) == 2

    answered = (
        EventAnswer(episodes[0].episode_id, "loading", current_timestamp()),
        EventAnswer(episodes[1].episode_id, "skipped", current_timestamp()),
    )
    assert pending_questions(episodes, answered) == ()


def test_only_loading_answers_exclude() -> None:
    episodes = extract_stall_episodes(_frames(), stall_threshold_ms=30.0)
    answers = (
        EventAnswer(episodes[0].episode_id, "gameplay", current_timestamp()),
        EventAnswer(episodes[1].episode_id, "skipped", current_timestamp()),
        EventAnswer("ep-unknown", "loading", current_timestamp()),
    )
    assert gameplay_excluded_intervals(episodes, answers) == ()

    loading = (EventAnswer(episodes[1].episode_id, "loading", current_timestamp()),)
    (interval,) = gameplay_excluded_intervals(episodes, loading)
    assert interval.episode_id == episodes[1].episode_id
    assert interval.basis == "user-confirmed-loading"


def _capture() -> CaptureData:
    samples = tuple(
        FrameSample(
            index,
            16.6 if index % 50 else 500.0,
            index * 0.016,
            30.0,
            50.0,
            (400.0 if index % 50 == 0 else 1.0),
        )
        for index in range(300)
    )
    columns = DetectedColumns(
        frame_time="FrameTime",
        frame_time_unit="milliseconds",
        time_seconds="TimeInSeconds",
        cpu_busy_percent="CPU Busy [%]",
        gpu_busy_percent="GPU Busy [%]",
        gpu_wait_ms="GPU Wait [ms]",
    )
    return CaptureData(Path("capture.csv"), columns, samples)


def test_gameplay_stats_exclude_only_confirmed_loading() -> None:
    capture = _capture()
    analysis = AnalysisPipeline().run(capture)
    frames = frames_from_capture(capture)
    episodes = extract_stall_episodes(frames, stall_threshold_ms=analysis.summary.stutter_threshold_ms)
    assert episodes

    # No answers: original statistics stand unchanged.
    assert compute_gameplay_performance(capture, episodes, ()) is None

    loading = tuple(
        EventAnswer(episode.episode_id, "loading", current_timestamp()) for episode in episodes
    )
    gameplay = compute_gameplay_performance(capture, episodes, loading)
    assert gameplay is not None
    assert gameplay.excluded_frame_count > 0
    assert gameplay.included_frame_count + gameplay.excluded_frame_count == len(capture.samples)
    # Removing the 500 ms stalls must improve every gameplay number.
    assert gameplay.summary.average_fps > analysis.summary.average_fps
    assert gameplay.summary.one_percent_low_fps > analysis.summary.one_percent_low_fps
    assert all(item.basis == "user-confirmed-loading" for item in gameplay.excluded_intervals)
    assert "元の統計はそのまま" in gameplay.note

    payload = gameplay_to_json(gameplay, loading)
    assert payload is not None
    assert payload["status"] == "ok"
    assert payload["average_fps"] == gameplay.summary.average_fps
    assert payload["excluded_frame_count"] == gameplay.excluded_frame_count
    assert payload["answered_episodes"] == sorted(item.episode_id for item in loading)
    assert payload["extraction"]["events_version"] == 1


def test_all_excluded_single_episode_reports_note() -> None:
    samples = tuple(
        FrameSample(index, 500.0, index * 0.5, 30.0, 50.0, 400.0) for index in range(10)
    )
    columns = DetectedColumns(
        frame_time="FrameTime",
        frame_time_unit="milliseconds",
        time_seconds="TimeInSeconds",
        cpu_busy_percent="CPU Busy [%]",
        gpu_busy_percent="GPU Busy [%]",
        gpu_wait_ms="GPU Wait [ms]",
    )
    capture = CaptureData(Path("all-loading.csv"), columns, samples)
    episodes = extract_stall_episodes(frames_from_capture(capture), stall_threshold_ms=30.0)
    assert len(episodes) == 1
    answers = (EventAnswer(episodes[0].episode_id, "loading", current_timestamp()),)
    gameplay = compute_gameplay_performance(capture, episodes, answers)
    assert gameplay is not None
    assert gameplay.summary is None
    assert gameplay.included_frame_count == 0
    assert "計算できません" in gameplay.note
    payload = gameplay_to_json(gameplay, answers)
    assert payload is not None
    assert payload["status"] == "unavailable"


def test_gameplay_json_is_none_without_loading() -> None:
    capture = _capture()
    analysis = AnalysisPipeline().run(capture)
    frames = frames_from_capture(capture)
    episodes = extract_stall_episodes(frames, stall_threshold_ms=analysis.summary.stutter_threshold_ms)

    assert gameplay_to_json(None, ()) is None
    assert episodes_to_json(())["episodes"] == []
    assert episodes_to_json(())["episodes_omitted"] == 0
    assert episodes_to_json(episodes, limit=1)["episodes"][0]["cause"] == "unknown (user confirmation required)"


def test_answers_reject_duplicates_and_bad_timestamps(tmp_path: Path) -> None:
    answer = EventAnswer("ep-000001-0001", "loading", current_timestamp())
    write_answer(tmp_path, answer)
    with pytest.raises(ValueError):
        EventAnswer("ep-1", "loading", "")
    with pytest.raises(ValueError):
        EventAnswer("ep-1", "loading", None)  # type: ignore[arg-type]
    (tmp_path / "event_answers.json").write_text(
        '{"version": 1, "answers": ['
        '{"episode_id": "ep-1", "label": "loading", "answered_at": "t"},'
        '{"episode_id": "ep-1", "label": "gameplay", "answered_at": "t"}]}',
        encoding="utf-8",
    )
    with pytest.raises(EventAnswersError):
        read_answers(tmp_path)


def test_corrupt_answers_are_not_silently_replaced(tmp_path: Path) -> None:
    (tmp_path / "event_answers.json").write_text("not json", encoding="utf-8")
    with pytest.raises(EventAnswersError):
        write_answer(tmp_path, EventAnswer("ep-1", "loading", current_timestamp()))


def test_single_frame_stall_reports_frame_time_not_zero_seconds() -> None:
    (episode,) = extract_stall_episodes(
        (EpisodeFrame(0, 61.5, 501.6, 492.4),), stall_threshold_ms=30.0
    )
    text = question_text(episode, 1, 1)
    assert "約0.5秒" in text
    assert "（1/1）" in text


def test_teleport_like_episode_is_questioned_first() -> None:
    """Mirror of the reported Wuthering Waves case: one huge stall + hitches."""

    frames: list[EpisodeFrame] = []
    for tenth in range(6150):
        time_s = tenth / 100
        frame_ms = 7.5
        if 2000 <= tenth < 2005:
            frame_ms = 120.0
        frames.append(EpisodeFrame(tenth, time_s, frame_ms, 2.0))
    frames.append(EpisodeFrame(6150, 61.5, 501.6, 492.4))
    episodes = extract_stall_episodes(tuple(frames), stall_threshold_ms=30.0)
    questions = select_questions(episodes)

    assert questions
    by_max = max(questions, key=lambda episode: episode.max_frame_time_ms)
    assert by_max.max_frame_time_ms == pytest.approx(501.6)
    assert "501.6ms" in question_text(by_max, 1, len(questions))
    # Worst-by-total-stall comes first; the teleport stall is still asked.
    assert questions[0].total_stall_ms >= by_max.total_stall_ms
    assert by_max in questions


def test_history_gameplay_text_from_stored_answers(tmp_path: Path) -> None:
    from datetime import datetime, timezone

    from perflens import gui
    from perflens.artifact_store import FilesystemArtifactStore, RunManifest
    from perflens.domain import (
        AnalysisReport,
        DerivedMetric,
        Environment,
        Machine,
        NormalizedDataset,
        Run,
        Sample,
    )

    run_id = "run:history-events"
    samples = tuple(
        Sample(f"frame:{index}", run_id, index * 16_000_000, values={"frame_time": 16.6}, units={"frame_time": "ms"})
        for index in range(600)
    )
    big = tuple(
        Sample(f"frame:{600 + offset}", run_id, 9_600_000_000 + offset * 10_000_000, values={"frame_time": 400.0}, units={"frame_time": "ms"})
        for offset in range(3)
    )
    started = datetime(2026, 11, 17, tzinfo=timezone.utc)
    run = Run(run_id, state="analyzed", started_at=started, ended_at=started, environment_id="env:1", machine_id="m:1", collector_id="c", schema_version="1", artifact_ids=())
    manifest = RunManifest(
        "2", run, (), Environment("env:1", "game", "1"), Machine("m:1", "windows", "c", "g", 1, "o", "1"),
    )
    dataset = NormalizedDataset(run_id, samples=samples + big)
    report = AnalysisReport(
        run_id,
        (DerivedMetric("m:st", run_id, "stutter_threshold_ms", 30.0, "ms", "run", "1"),),
    )
    from perflens.reanalysis import ReanalysisResult
    reanalysis = ReanalysisResult(manifest, dataset, report)

    store = FilesystemArtifactStore(tmp_path / "platform")

    from perflens.events import EventAnswer, current_timestamp, write_answer
    from perflens.events import extract_stall_episodes, frames_from_dataset
    episodes = extract_stall_episodes(
        frames_from_dataset(dataset),
        stall_threshold_ms=30.0,
    )
    assert len(episodes) == 1
    # The worker computes facts; the text renderer only formats them.
    facts = gui._history_event_facts(store, reanalysis)
    assert gui._history_gameplay_text(None) == ""
    assert gui._history_gameplay_text((None, None, None)) == ""
    assert "通常プレイ性能" not in gui._history_gameplay_text(facts)

    write_answer(store.answers_path(run_id).parent, EventAnswer(episodes[0].episode_id, "loading", current_timestamp()))
    facts = gui._history_event_facts(store, reanalysis)
    text = gui._history_gameplay_text(facts)
    assert "通常プレイ性能" in text
    assert "user-confirmed-loading" in text
    assert "約" in text


def test_extraction_context_round_trip_and_mismatch(tmp_path: Path) -> None:
    from perflens.events import read_extraction_context, write_extraction_context

    assert read_extraction_context(tmp_path) is None
    write_extraction_context(tmp_path, 30.0)
    context = read_extraction_context(tmp_path)
    assert context is not None
    assert context["stall_threshold_ms"] == 30.0
    assert context["events_version"] == 1
    # Answers recorded earlier are preserved, not wiped.
    answer = EventAnswer("ep-1", "loading", current_timestamp())
    write_answer(tmp_path, answer)
    assert read_answers(tmp_path) == (answer,)
    assert read_extraction_context(tmp_path)["stall_threshold_ms"] == 30.0
    with pytest.raises(EventAnswersError):
        write_extraction_context(tmp_path, float("nan"))


def test_episodes_json_reports_omitted_count() -> None:
    frames = tuple(EpisodeFrame(index, index * 1.0, 500.0, None) for index in range(10))
    episodes = extract_stall_episodes(frames, stall_threshold_ms=30.0)
    assert len(episodes) == 10
    payload = episodes_to_json(episodes, limit=8)
    assert len(payload["episodes"]) == 8
    assert payload["episodes_omitted"] == 2
    assert payload["extraction"]["merge_gap_s"] == 1.0
