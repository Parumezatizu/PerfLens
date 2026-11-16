from __future__ import annotations

import platform
from datetime import datetime, timezone

import pytest

from perflens.processes import (
    ProcessCandidate,
    ProcessDiscoveryError,
    ProcessIdentity,
    ProcessProvider,
    WindowsProcessProvider,
    _sort_candidates,
    score_process_candidate,
)


def test_process_identity_is_frozen_and_validates_required_fields() -> None:
    identity = ProcessIdentity(pid=42, name="game.exe")

    assert identity.pid == 42
    assert identity.name == "game.exe"
    with pytest.raises((AttributeError, TypeError)):
        identity.pid = 43  # type: ignore[misc]
    with pytest.raises(ValueError):
        ProcessIdentity(pid=0, name="game.exe")
    with pytest.raises(ValueError):
        ProcessIdentity(pid=42, name="  ")


def test_process_candidate_is_frozen_slots_and_has_typed_signals() -> None:
    candidate = ProcessCandidate(
        identity=ProcessIdentity(pid=42, name="game.exe"),
        window_title="Game",
        is_visible=True,
        is_foreground=True,
        score=100,
        reasons=("foreground window",),
    )

    assert candidate.score == 100
    assert not hasattr(candidate, "__dict__")
    with pytest.raises((AttributeError, TypeError)):
        candidate.score = 1  # type: ignore[misc]


def test_score_rewards_visible_foreground_and_non_system_path() -> None:
    ordinary_score, ordinary_reasons = score_process_candidate(
        "game.exe",
        r"C:\Games\game.exe",
        "Game",
        True,
        True,
    )
    background_score, _ = score_process_candidate(
        "game.exe",
        r"C:\Games\game.exe",
        None,
        False,
        False,
    )

    assert ordinary_score > background_score
    assert "visible window" in ordinary_reasons
    assert "foreground window" in ordinary_reasons
    assert "executable outside Windows system directory" in ordinary_reasons


def test_score_penalizes_system_perflens_presentmon_and_resident_processes() -> None:
    system_score, system_reasons = score_process_candidate(
        "svchost.exe",
        r"C:\Windows\System32\svchost.exe",
        None,
        False,
        False,
    )
    perflens_score, perflens_reasons = score_process_candidate(
        "PerfLens.exe",
        r"C:\Tools\PerfLens\PerfLens.exe",
        "PerfLens",
        True,
        True,
    )
    presentmon_score, presentmon_reasons = score_process_candidate(
        "PresentMon.exe",
        r"C:\Tools\PresentMon\PresentMon.exe",
        None,
        False,
        False,
    )
    resident_score, resident_reasons = score_process_candidate(
        "vendor_updater.exe",
        r"C:\Program Files\Vendor\vendor_updater.exe",
        None,
        False,
        False,
    )

    assert system_score < 0
    assert perflens_score < 50
    assert presentmon_score < 50
    assert resident_score < 50
    assert "system process" in system_reasons
    assert "PerfLens process" in perflens_reasons
    assert "PresentMon process" in presentmon_reasons
    assert "resident/background process" in resident_reasons


def test_windows_paths_are_classified_case_insensitively() -> None:
    system_score, _ = score_process_candidate(
        "ordinary.exe",
        r"D:\WINdows\System32\ordinary.exe",
        None,
        False,
        False,
    )
    external_score, reasons = score_process_candidate(
        "ordinary.exe",
        r"D:\Games\ordinary.exe",
        None,
        False,
        False,
    )

    assert external_score > system_score
    assert "executable outside Windows system directory" in reasons


def test_process_provider_protocol_is_runtime_checkable() -> None:
    class FakeProvider:
        def list_candidates(
            self, include_low_confidence: bool = False
        ) -> tuple[ProcessCandidate, ...]:
            return ()

        def validate_identity(self, identity: ProcessIdentity) -> bool:
            return identity.pid > 0

    assert isinstance(FakeProvider(), ProcessProvider)


def test_candidate_order_is_score_descending_then_pid_ascending() -> None:
    candidates = [
        ProcessCandidate(
            identity=ProcessIdentity(pid=30, name="same-score-late.exe"),
            window_title=None,
            is_visible=False,
            is_foreground=False,
            score=80,
            reasons=(),
        ),
        ProcessCandidate(
            identity=ProcessIdentity(pid=10, name="highest.exe"),
            window_title=None,
            is_visible=False,
            is_foreground=False,
            score=100,
            reasons=(),
        ),
        ProcessCandidate(
            identity=ProcessIdentity(pid=20, name="same-score-early.exe"),
            window_title=None,
            is_visible=False,
            is_foreground=False,
            score=80,
            reasons=(),
        ),
    ]

    ordered = _sort_candidates(candidates)

    assert [(candidate.score, candidate.identity.pid) for candidate in ordered] == [
        (100, 10),
        (80, 20),
        (80, 30),
    ]


@pytest.mark.skipif(platform.system() == "Windows", reason="Windows provider is available")
def test_non_windows_provider_fails_clearly_without_windll_import_side_effect() -> None:
    with pytest.raises(ProcessDiscoveryError, match="only on Windows"):
        WindowsProcessProvider()


def test_process_identity_start_time_can_be_aware_or_naive() -> None:
    aware = datetime(2026, 1, 1, tzinfo=timezone.utc)
    naive = datetime(2026, 1, 1)
    identity = ProcessIdentity(pid=7, name="game.exe", started_at=aware)
    naive_identity = ProcessIdentity(pid=8, name="game.exe", started_at=naive)

    assert identity.started_at == aware
    assert naive_identity.started_at == naive


def test_validate_identity_can_fall_back_to_pid_and_name_for_protected_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = object.__new__(WindowsProcessProvider)
    monkeypatch.setattr(
        provider,
        "_enumerate_process_entries",
        lambda: [(4321, "r5apex.exe")],
    )
    monkeypatch.setattr(provider, "_query_process_details", lambda _pid: (None, None))

    assert provider.validate_identity(ProcessIdentity(4321, "r5apex.exe")) is True
    assert provider.validate_identity(ProcessIdentity(4321, "other.exe")) is False


def test_display_name_skips_packaging_directories() -> None:
    from perflens.processes import display_name_for_executable

    assert (
        display_name_for_executable(
            "F:\\鳴潮\\Wuthering Waves Game\\Client\\Binaries\\Win64\\Client-Win64-Shipping.exe"
        )
        == "Wuthering Waves Game"
    )
    assert (
        display_name_for_executable("/games/BaldursGate3/bin/bg3.exe")
        == "BaldursGate3"
    )
    assert (
        display_name_for_executable(
            "D:\\SteamLibrary\\steamapps\\common\\ELDEN RING\\Game\\eldenring.exe"
        )
        == "ELDEN RING"
    )
    assert display_name_for_executable(None) is None
    assert display_name_for_executable("") is None
    assert display_name_for_executable("game.exe") is None
    assert display_name_for_executable("D:\\Games\\tool.exe") is None
    assert display_name_for_executable("C:\\evil\\..\\tool.exe") is None


def test_format_process_label_prefers_product_name() -> None:
    from perflens.processes import format_process_label

    assert format_process_label(
        "Client-Win64-Shipping.exe",
        "F:\\鳴潮\\Wuthering Waves Game\\Client\\Binaries\\Win64\\Client-Win64-Shipping.exe",
        "Wuthering Waves",
    ) == "Wuthering Waves Game（Client-Win64-Shipping.exe）"
    assert format_process_label("game.exe", None, "My Game Window  ") == "My Game Window（game.exe）"
    assert format_process_label("game.exe") == "game.exe"
    assert format_process_label("game.exe", None, "game.exe") == "game.exe"
    # Generic install folders fall back instead of producing noise labels.
    assert format_process_label("tool.exe", "C:\\Users\\me\\Desktop\\tool.exe", None) == "tool.exe"
    assert format_process_label("python3", "/usr/bin/python3", None) == "python3"


def test_combine_display_label_handles_edge_cases() -> None:
    from perflens.processes import combine_display_label

    assert combine_display_label("a.exe", "Game") == "Game（a.exe）"
    assert combine_display_label("a.exe", "a.exe") == "a.exe"
    assert combine_display_label("a.exe", "  ") == "a.exe"
    assert combine_display_label("a.exe", None) == "a.exe"
