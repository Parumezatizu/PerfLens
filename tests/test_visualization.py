from datetime import datetime, timezone
import math

import pytest

from perflens.artifact_store import RunManifest
from perflens.comparison import ComparisonResult, ComparisonWarning, MetricComparison
from perflens.domain import Artifact, AnalysisReport, DerivedMetric, Environment, Event, Machine, NormalizedDataset, Run, Sample
from perflens.visualization import (
    VisualizationError,
    SessionBrowserItem,
    build_comparison_view,
    build_frame_time_view,
    build_session_browser,
    filter_session_browser,
)


def _manifest(run_id="run:1", started=1, *, env=True, roles=("raw_capture", "analysis"), application="Game"):
    ids = tuple(f"artifact:{i}" for i in range(len(roles)))
    run = Run(run_id, state="analyzed", started_at=datetime.fromtimestamp(started, tz=timezone.utc), environment_id="env:1", machine_id="machine:1", artifact_ids=ids)
    artifacts = tuple(Artifact(i, run_id, role, "test", f"uri-{i}", "application/octet-stream") for i, role in zip(ids, roles))
    return RunManifest("2", run, artifacts, Environment("env:1", application, "1.0") if env else None, Machine("machine:1", "test"))


def _data(manifest, count=3):
    samples = tuple(Sample(f"sample:{i}", manifest.run.run_id, i * 1_000_000, values={"frame_time": 16 + i}, units={"frame_time": "ms"}, quality_flags=("missing",) if i == 1 else ()) for i in range(count))
    aid = manifest.artifacts[0].artifact_id
    return NormalizedDataset(manifest.run.run_id, samples=samples, source_artifact_ids=(aid,))


def test_frame_view_flags_events_metrics_and_preserves_quality():
    manifest = _manifest()
    data = _data(manifest)
    event = Event("event:1", manifest.run.run_id, "stutter_candidate", 2_000_000, attributes={"frame_index": "2"})
    report = AnalysisReport(manifest.run.run_id, (DerivedMetric("metric:1", manifest.run.run_id, "frame_time_p95_ms", 99.0, "ms", "run", "1"),), (event,))
    view = build_frame_time_view(manifest, data, report)
    assert view.points[1].quality_flags == ("missing",)
    assert view.points[2].stutter_candidate and view.frame_time_p95_ms == 99.0


def test_downsampling_is_deterministic_and_keeps_endpoints():
    manifest = _manifest()
    view = build_frame_time_view(manifest, _data(manifest, 10), AnalysisReport(manifest.run.run_id), 4)
    assert [p.sample_index for p in view.points] == [0, 3, 6, 9]
    assert view.downsampled and view.total_samples == 10


def test_downsampling_reserves_endpoints_and_strongest_stutters():
    manifest = _manifest()
    run_id = manifest.run.run_id
    aid = manifest.artifacts[0].artifact_id
    frame_times = (16, 40, 120, 16, 16, 16, 16, 16, 80, 16)
    samples = tuple(
        Sample(
            f"sample:{index}",
            run_id,
            index * 1_000_000,
            values={"frame_time": frame_time},
            units={"frame_time": "ms"},
        )
        for index, frame_time in enumerate(frame_times)
    )
    data = NormalizedDataset(run_id, samples=samples, source_artifact_ids=(aid,))
    events = tuple(
        Event(
            f"event:{index}",
            run_id,
            "stutter_candidate",
            index * 1_000_000,
            attributes={"frame_index": str(index)},
        )
        for index in (1, 2, 8)
    )

    view = build_frame_time_view(manifest, data, AnalysisReport(run_id, events=events), 4)

    assert [point.sample_index for point in view.points] == [0, 2, 8, 9]
    assert [point.stutter_candidate for point in view.points] == [False, True, True, False]


def test_downsampling_spreads_remaining_slots_across_the_window():
    manifest = _manifest()
    run_id = manifest.run.run_id
    data = _data(manifest, 10)
    event = Event("event:stutter", run_id, "stutter_candidate", 2_000_000, attributes={"frame_index": "2"})

    view = build_frame_time_view(manifest, data, AnalysisReport(run_id, events=(event,)), 4)

    assert [point.sample_index for point in view.points] == [0, 2, 6, 9]


def test_invalid_values_provenance_and_event_index_fail():
    manifest = _manifest()
    bad = _data(manifest)
    object.__setattr__(bad.samples[0], "values", {"frame_time": 0.0})
    with pytest.raises(VisualizationError):
        build_frame_time_view(manifest, bad, AnalysisReport(manifest.run.run_id))
    with pytest.raises(VisualizationError):
        build_frame_time_view(manifest, _data(manifest), AnalysisReport("run:other"))
    event = Event("event:1", manifest.run.run_id, "stutter_candidate", 0, attributes={"frame_index": "99"})
    with pytest.raises(VisualizationError):
        build_frame_time_view(manifest, _data(manifest), AnalysisReport(manifest.run.run_id, events=(event,)))


def test_browser_order_flags_unknown_environment_and_duplicates():
    first = _manifest("run:a", 1)
    second = _manifest("run:b", 2, env=False, roles=("normalized",))
    items = build_session_browser((first, second))
    assert [item.run_id for item in items] == ["run:b", "run:a"]
    assert items[0].application_name == "Unknown" and not items[0].has_raw_capture
    assert items[1].has_raw_capture and items[1].has_analysis
    with pytest.raises(VisualizationError):
        build_session_browser((first, first))


def test_browser_keeps_missing_snapshot_ids_explicitly() -> None:
    run = Run("run:missing-snapshots", state="failed")
    manifest = RunManifest("2", run)
    item = build_session_browser((manifest,))[0]
    assert item.application_name == "Unknown"
    assert item.environment_id is None and item.machine_id is None


def test_frame_view_rejects_sample_and_metric_provenance() -> None:
    manifest = _manifest()
    data = _data(manifest)
    object.__setattr__(data.samples[0], "source_artifact_id", "artifact:foreign")
    with pytest.raises(VisualizationError):
        build_frame_time_view(manifest, data, AnalysisReport(manifest.run.run_id))

    metric = DerivedMetric(
        "metric:1", manifest.run.run_id, "frame_time_p95_ms", 20.0, "ms", "run", "1",
        evidence_event_ids=("event:missing",),
    )
    with pytest.raises(VisualizationError):
        build_frame_time_view(
            manifest,
            _data(manifest),
            AnalysisReport(manifest.run.run_id, derived_metrics=(metric,)),
        )


@pytest.mark.parametrize("max_points, expected", [(1, [0]), (2, [0, 2])])
def test_frame_view_small_limits_keep_safe_endpoints(max_points, expected) -> None:
    manifest = _manifest()
    view = build_frame_time_view(manifest, _data(manifest), AnalysisReport(manifest.run.run_id), max_points)
    assert [point.sample_index for point in view.points] == expected


def test_frame_view_rejects_duplicate_provenance_and_negative_percentile() -> None:
    manifest = _manifest()
    data = _data(manifest)
    object.__setattr__(data, "source_artifact_ids", (manifest.artifacts[0].artifact_id,) * 2)
    with pytest.raises(VisualizationError):
        build_frame_time_view(manifest, data, AnalysisReport(manifest.run.run_id))

    sample = Sample("sample:0", manifest.run.run_id, 0, values={"frame_time": 16}, units={"frame_time": "ms"})
    duplicate_samples = NormalizedDataset(
        manifest.run.run_id,
        samples=(sample, sample),
        source_artifact_ids=(manifest.artifacts[0].artifact_id,),
    )
    with pytest.raises(VisualizationError):
        build_frame_time_view(manifest, duplicate_samples, AnalysisReport(manifest.run.run_id))

    metric = DerivedMetric(
        "metric:negative", manifest.run.run_id, "frame_time_p95_ms", -1.0, "ms", "run", "1"
    )
    with pytest.raises(VisualizationError):
        build_frame_time_view(
            manifest,
            _data(manifest),
            AnalysisReport(manifest.run.run_id, derived_metrics=(metric,)),
        )


def test_frame_view_rejects_invalid_manifest_schema() -> None:
    manifest = _manifest()
    invalid = RunManifest("3", manifest.run, manifest.artifacts, manifest.environment, manifest.machine)
    with pytest.raises(VisualizationError):
        build_session_browser((invalid,))


def test_browser_rejects_duplicate_artifacts() -> None:
    manifest = _manifest()
    duplicate = RunManifest(
        manifest.schema_version,
        manifest.run,
        manifest.artifacts + (manifest.artifacts[0],),
        manifest.environment,
        manifest.machine,
    )
    with pytest.raises(VisualizationError):
        build_session_browser((duplicate,))


def test_history_filter_is_manifest_only_case_insensitive_and_time_bounded() -> None:
    apex = build_session_browser((_manifest("run:apex", 2, application="APEX"),))[0]
    other = build_session_browser((_manifest("run:other", 1, application="Other"),))[0]
    missing_time = SessionBrowserItem("run:unknown", "analyzed", "APEX", None, None, None, None, None, 0, False, False)
    after = datetime.fromtimestamp(1.5, tz=timezone.utc)
    before = datetime.fromtimestamp(2.5, tz=timezone.utc)

    filtered = filter_session_browser(
        (other, missing_time, apex),
        application_query="apex",
        state="analyzed",
        started_after=after,
        started_before=before,
    )

    assert tuple(item.run_id for item in filtered) == ("run:apex",)


def test_history_filter_rejects_naive_or_reversed_dates_and_duplicate_ids() -> None:
    item = build_session_browser((_manifest(),))[0]
    aware = datetime.fromtimestamp(1, tz=timezone.utc)
    with pytest.raises(VisualizationError):
        filter_session_browser((item,), started_after=datetime(2026, 1, 1))
    with pytest.raises(VisualizationError):
        filter_session_browser((item,), started_after=aware, started_before=datetime.fromtimestamp(0, tz=timezone.utc))
    with pytest.raises(VisualizationError):
        filter_session_browser((item, item))


def test_comparison_view_retains_metrics_and_warnings_without_raw_access() -> None:
    metric = MetricComparison(
        "average_fps",
        "fps",
        "run",
        "1",
        60.0,
        72.0,
        12.0,
        0.2,
        ("artifact:baseline",),
        ("artifact:target",),
    )
    result = ComparisonResult(
        "run:baseline",
        "run:target",
        False,
        (metric,),
        (ComparisonWarning("MACHINE_MISMATCH", "Machine snapshots are incompatible"),),
    )

    view = build_comparison_view(result)

    assert view.baseline_run_id == "run:baseline"
    assert view.metrics[0] == metric
    assert view.warnings[0].blocking


def test_comparison_view_rejects_duplicate_keys_and_non_finite_values() -> None:
    first = MetricComparison("fps", "fps", "run", "1", 60, 60, 0, 0, (), ())
    duplicate = MetricComparison("fps", "fps", "run", "1", 60, 60, 0, 0, (), ())
    with pytest.raises(VisualizationError):
        build_comparison_view(ComparisonResult("run:a", "run:b", True, (first, duplicate), ()))

    invalid = MetricComparison("fps", "fps", "run", "1", math.nan, 60, None, None, (), ())
    with pytest.raises(VisualizationError):
        build_comparison_view(
            ComparisonResult(
                "run:a",
                "run:b",
                False,
                (invalid,),
                (ComparisonWarning("METRIC_INVALID", "invalid value"),),
            )
        )


def test_browser_prefers_display_name_but_stays_searchable() -> None:
    from perflens.domain import Environment

    manifest = _manifest("run:d", 3, application="Client-Win64-Shipping.exe")
    env = manifest.environment
    assert env is not None
    manifest = RunManifest(
        manifest.schema_version,
        manifest.run,
        manifest.artifacts,
        Environment(
            env.environment_id,
            env.application_name,
            env.application_version,
            attributes={"display_name": "Wuthering Waves Game"},
        ),
        manifest.machine,
    )
    (item,) = build_session_browser((manifest,))
    assert item.application_name == "Wuthering Waves Game（Client-Win64-Shipping.exe）"
    assert filter_session_browser((item,), application_query="wuthering")
    assert filter_session_browser((item,), application_query="client-win64")
