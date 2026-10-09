import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("peer_counterfactual", Path(__file__).with_name("run_peer_counterfactual.py"))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def snapshot():
    return {
        "gate": {
            "name": runner.TARGET,
            "guid": runner.EXPECTED_GUID,
            "handle": runner.EXPECTED_HANDLE,
            "mode": runner.EXPECTED_MODE,
            "consumer_query_ok": True,
            "consumers": 0,
        },
        "target_present_in_xperf": True,
        "target_trace_flags": runner.EXPECTED_TARGET_CONFIG["Trace Flags"],
        "target_config": dict(runner.EXPECTED_TARGET_CONFIG),
        "dxgi_enable_destinations": [
            {"logger": runner.TARGET, "provider_flags": '"Microsoft-Windows-DXGI":0x2'},
            {"logger": "PMService", "provider_flags": '"Microsoft-Windows-DXGI":0x2'},
        ],
        "prior_files": {"manifest.json": {"sha256": "m"}, "status.json": {"sha256": "s"}},
    }


class PeerCounterfactualGuards(unittest.TestCase):
    def test_probe_artifact_marks_historical_attribution_as_unsupported(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(runner, "sha256_file", return_value="a" * 64), patch.object(
                runner,
                "assert_binary_hash",
                side_effect=lambda _path, expected, _label: expected,
            ):
                artifact = runner.build_probe_artifact(Path(temp))
            saved = json.loads((Path(temp) / "inputs.json").read_text(encoding="utf-8"))

        interpretation = artifact["interpretation"]
        self.assertEqual(interpretation["scope"], "current_conditions_only")
        self.assertEqual(interpretation["historical_peer_set_comparison"], "not_performed")
        self.assertFalse(interpretation["historical_attribution_supported"])
        self.assertEqual(saved["interpretation"], interpretation)
        self.assertTrue(any("RSXTraceSession" in item for item in interpretation["limitations"]))
        self.assertTrue(any("A-B-A" in item for item in interpretation["limitations"]))

    def test_logger_parser_preserves_exact_target_configuration(self):
        text = """Logger Name : 20261005T150227Z_dwm.exe_b41992e7
Buffer Size : 64
Trace Flags : "Microsoft-Windows-DXGI":0x2:0xff

Logger Name : RSXTraceSession
Trace Flags : "Microsoft-Windows-DXGI":0x2:0xff
"""
        inventory = runner.parse_logger_inventory(text)
        target = runner.one_logger(inventory, runner.TARGET)
        self.assertEqual(target["fields"]["Buffer Size"], "64")
        self.assertEqual(runner.dxgi_enable_destinations(inventory)[0]["logger"], runner.TARGET)
        inventory[runner.TARGET.casefold()].append(target)
        with self.assertRaisesRegex(RuntimeError, "duplicate exact"):
            runner.one_logger(inventory, runner.TARGET)

    def test_identity_requires_exact_guid_handle_mode_and_zero_consumer(self):
        state = snapshot()
        runner.assert_target_identity(state)
        state["gate"]["consumers"] = 1
        with self.assertRaisesRegex(RuntimeError, "consumer_query_ok|consumers"):
            runner.assert_target_identity(state)

    def test_config_or_dxgi_destination_drift_blocks_stop(self):
        initial = snapshot()
        changed = snapshot()
        changed["target_config"]["Flush Timer"] = "2"
        with self.assertRaisesRegex(RuntimeError, "reviewed historical baseline for Flush Timer"):
            runner.assert_pre_stop_unchanged(initial, changed)
        changed = snapshot()
        changed["dxgi_enable_destinations"].append({"logger": "new-peer", "provider_flags": "DXGI"})
        with self.assertRaisesRegex(RuntimeError, "DXGI provider enable destinations changed"):
            runner.assert_pre_stop_unchanged(initial, changed)

    def test_historical_provider_masks_and_static_settings_must_match_exactly(self):
        state = snapshot()
        state["target_config"]["Trace Flags"] = state["target_config"]["Trace Flags"].replace(":0xff", ":0x1", 1)
        state["target_trace_flags"] = state["target_config"]["Trace Flags"]
        with self.assertRaisesRegex(RuntimeError, "reviewed historical baseline for Trace Flags"):
            runner.assert_target_identity(state)

        state = snapshot()
        state["target_config"]["Minimum Buffers"] = "128"
        with self.assertRaisesRegex(RuntimeError, "reviewed historical baseline for Minimum Buffers"):
            runner.assert_target_identity(state)

    def test_binary_hash_pin_accepts_exact_reviewed_artifact_and_rejects_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "helper.exe"
            path.write_bytes(b"reviewed executable")
            digest = runner.sha256_file(path)
            self.assertEqual(runner.assert_binary_hash(path, digest, "helper"), digest)
            with self.assertRaisesRegex(RuntimeError, "reviewed build"):
                runner.assert_binary_hash(path, "0" * 64, "helper")

    def test_failed_before_cohort_never_calls_snapshot_or_stop(self):
        events = []

        def before():
            events.append("before")
            raise RuntimeError("cohort failure")

        def capture():
            events.append("snapshot")
            return snapshot()

        def stop(_gate):
            events.append("stop")

        with self.assertRaisesRegex(RuntimeError, "cohort failure"):
            runner.run_before_then_intervene(snapshot(), snapshot()["prior_files"], before, capture, stop)
        self.assertEqual(events, ["before"])

    def test_intervention_order_is_before_then_snapshot_then_exact_stop(self):
        events = []
        initial = snapshot()
        current = snapshot()

        def before():
            events.append("before")
            return {"runs": 4}

        def capture():
            events.append("snapshot")
            return current

        def stop(gate):
            events.append("stop")
            self.assertEqual(gate["guid"], runner.EXPECTED_GUID)
            self.assertEqual(gate["handle"], runner.EXPECTED_HANDLE)
            return {"returncode": 0}

        result = runner.run_before_then_intervene(initial, initial["prior_files"], before, capture, stop)
        self.assertEqual(events, ["before", "snapshot", "stop"])
        self.assertEqual(result[0], {"runs": 4})

    def test_before_evidence_is_persisted_before_stop_callback(self):
        initial = snapshot()
        events = []
        with tempfile.TemporaryDirectory() as temp:
            report_path = Path(temp) / "experiment-report.json"
            report = {}

            def save_before(value):
                report["before_cohort"] = value
                runner.persist_report(report, report_path)
                events.append("save_before")

            def save_snapshot(value):
                report["before_stop_snapshot"] = value
                runner.persist_report(report, report_path)
                events.append("save_snapshot")

            def stop(_gate):
                events.append("stop")
                saved = json.loads(report_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["before_cohort"], {"runs": 4})
                self.assertEqual(saved["before_stop_snapshot"]["gate"]["handle"], runner.EXPECTED_HANDLE)
                return {"returncode": 0}

            runner.run_before_then_intervene(
                initial,
                initial["prior_files"],
                lambda: {"runs": 4},
                lambda: initial,
                stop,
                record_before=save_before,
                record_before_stop=save_snapshot,
            )
        self.assertEqual(events, ["save_before", "save_snapshot", "stop"])

    def test_stop_intent_and_result_are_durable_without_running_a_stop(self):
        with tempfile.TemporaryDirectory() as temp:
            report_path = Path(temp) / "experiment-report.json"
            report = {"state": "before_cohort", "stop_command_invoked": False}

            def fake_run(command, **_kwargs):
                saved = json.loads(report_path.read_text(encoding="utf-8"))
                self.assertTrue(saved["stop_command_invoked"])
                self.assertEqual(saved["state"], "intervention_in_progress")
                self.assertEqual(command[1:3], ["--stop", runner.TARGET])
                return SimpleNamespace(returncode=5, stdout=b"", stderr=b"refused")

            with patch.object(runner.subprocess, "run", side_effect=fake_run):
                with self.assertRaisesRegex(RuntimeError, "stop gate refused"):
                    runner.stop_approved_target(
                        {"guid": runner.EXPECTED_GUID, "handle": runner.EXPECTED_HANDLE, "mode": runner.EXPECTED_MODE},
                        report,
                        report_path,
                    )
            saved = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertTrue(saved["stop_command_invoked"])
            self.assertEqual(saved["stop_result"]["returncode"], 5)
            self.assertEqual(saved["stop_result"]["stderr"], "refused")

    def test_manifest_hash_drift_blocks_stop(self):
        initial = snapshot()
        changed = snapshot()
        changed["prior_files"]["status.json"]["sha256"] = "changed"
        calls = []
        with self.assertRaisesRegex(RuntimeError, "prior manifest/status hashes"):
            runner.run_before_then_intervene(
                initial,
                initial["prior_files"],
                lambda: {"ok": True},
                lambda: changed,
                lambda _gate: calls.append("stop"),
            )
        self.assertEqual(calls, [])

    def test_event19_csv_extracts_lost_session_status_and_source_id(self):
        csv_text = (
            '"Event Name","Event ID","Provider GUID","Timestamp","StatusCode","EventId","SessionName"\n'
            '"Microsoft-Windows-Kernel-EventTracing","19","{b675ec37-bdb6-4648-bc92-f3fdc74d3ca2}",'
            '"2026-10-08T06:00:00.0000000Z","0xC0000017","42","20261005T150227Z_dwm.exe_b41992e7"\n'
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "events.csv"
            path.write_text(csv_text, encoding="utf-8")
            result = runner.summarize_event19_csv(path)
        self.assertEqual(result["event19_count"], 1)
        self.assertEqual(result["source_event_id_counts"], {"42": 1})
        self.assertEqual(result["session_counts"], {runner.TARGET: 1})
        self.assertEqual(result["status_counts"], {"0XC0000017": 1})

    def test_event_record_id_is_not_misreported_as_lost_source_event_id(self):
        csv_text = (
            '"Event Name","Event ID","Provider GUID","Timestamp","StatusCode","SessionName"\n'
            '"Microsoft-Windows-Kernel-EventTracing","19","{b675ec37-bdb6-4648-bc92-f3fdc74d3ca2}",'
            '"2026-10-08T06:00:00.0000000Z","0xC0000017","20261005T150227Z_dwm.exe_b41992e7"\n'
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "events.csv"
            path.write_text(csv_text, encoding="utf-8")
            result = runner.summarize_event19_csv(path)
        self.assertEqual(result["event19_count"], 1)
        self.assertEqual(result["source_event_id_counts"], {})

    def test_zero_event19_rows_are_valid_with_a_recognizable_tracerpt_schema(self):
        csv_text = '"Event Name","Event ID","Provider GUID","Timestamp","User Data"\n'
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "events.csv"
            path.write_text(csv_text, encoding="utf-8")
            result = runner.summarize_event19_csv(path)
        self.assertEqual(result["event19_count"], 0)
        self.assertEqual(result["source_event_id_counts"], {})
        self.assertEqual(result["session_counts"], {})
        self.assertEqual(result["status_counts"], {})
        self.assertFalse(result["event_payload_schema_observed"])
        self.assertEqual(result["csv_header_fields"][-1], "User Data")

    def test_empty_event19_csv_still_requires_etw_header_schema(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "events.csv"
            path.write_text('"Column A","Column B"\n', encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "missing required ETW columns"):
                runner.summarize_event19_csv(path)

    def test_analyze_observer_accepts_valid_zero_event19_etl(self):
        with tempfile.TemporaryDirectory() as temp:
            phase_dir = Path(temp)
            (phase_dir / "event19-observer.etl").write_bytes(b"etl")

            def fake_tracerpt(command, **_kwargs):
                csv_path = Path(command[command.index("-o") + 1])
                csv_path.write_text(
                    '"Event Name","Event ID","Provider GUID","Timestamp","User Data"\n',
                    encoding="utf-8",
                )
                return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

            record = {"observer_stdout": "", "tracerpt_stdout": "", "tracerpt_stderr": ""}
            with patch.object(runner.subprocess, "run", side_effect=fake_tracerpt):
                runner.analyze_observer(phase_dir, record)
        summary = record["event19_analysis"]
        self.assertEqual(summary["event19_count"], 0)
        self.assertEqual(summary["source_event_id_counts"], {})

    def test_failed_run_state_distinguishes_refusal_from_uncertain_stop(self):
        self.assertEqual(runner.failed_run_state({"stop_command_invoked": True, "stop_result": {"returncode": 3}}, False), "aborted_before_intervention")
        self.assertEqual(runner.failed_run_state({"stop_command_invoked": True, "stop_result": {"returncode": 64}}, False), "aborted_before_intervention")
        self.assertEqual(runner.failed_run_state({"stop_command_invoked": True, "stop_result": {"returncode": 5}}, False), "intervention_outcome_unknown")
        self.assertEqual(runner.failed_run_state({"stop_command_invoked": True, "stop_result": {"returncode": 6, "gate_stop_status": 0}}, False), "partial_after_intervention")
        self.assertEqual(runner.failed_run_state({"stop_command_invoked": True}, False), "intervention_outcome_unknown")
        self.assertEqual(runner.failed_run_state({"stop_result": {"returncode": 0}}, False), "partial_after_intervention")


if __name__ == "__main__":
    unittest.main()
