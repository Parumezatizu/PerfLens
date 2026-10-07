import ctypes
from ctypes import wintypes

import pytest

from perflens.windows_presentmon import WindowsPresentMonStopAdapter


class Child:
    pid = 1234

    def __init__(self, *, polls: tuple[int | None, ...] = (None, None)) -> None:
        self._polls = iter(polls)

    def poll(self) -> int | None:
        return next(self._polls)


class Windows:
    def __init__(self, pids: tuple[int, ...], *, post_success: bool = True) -> None:
        self.pids = pids
        self.post_success = post_success
        self.posts: list[tuple[int, int, int, int]] = []
        self.find_calls = 0

    def FindWindowExW(self, parent: int, previous: int | None, name: str, title: str) -> int:
        assert parent == -3
        assert (name, title) == ("PresentMon", "PresentMonWnd")
        self.find_calls += 1
        candidate = (previous or 0) + 1
        return candidate if candidate <= len(self.pids) else 0

    def GetWindowThreadProcessId(self, window: int, pid: object) -> int:
        ctypes.cast(pid, ctypes.POINTER(wintypes.DWORD)).contents.value = self.pids[window - 1]
        return 5678

    def PostMessageW(self, window: int, message: int, wparam: int, lparam: int) -> bool:
        self.posts.append((window, message, wparam, lparam))
        return self.post_success


def test_quit_targets_current_child_after_skipping_foreign_presentmon() -> None:
    windows = Windows((2222, 1234, 3333))
    adapter = WindowsPresentMonStopAdapter(user32_loader=lambda: windows)

    assert adapter.request_stop(Child()) is True
    assert windows.posts == [(2, 0x0012, 0, 0)]


def test_foreign_presentmon_windows_receive_no_quit() -> None:
    windows = Windows((2222, 3333))
    adapter = WindowsPresentMonStopAdapter(user32_loader=lambda: windows)

    assert adapter.request_stop(Child()) is False
    assert windows.posts == []


def test_exited_child_is_rejected_before_native_api_load() -> None:
    def unavailable() -> object:
        pytest.fail("native API must not load for an exited child")

    adapter = WindowsPresentMonStopAdapter(user32_loader=unavailable)
    assert adapter.request_stop(Child(polls=(0,))) is False


def test_child_exit_after_window_lookup_prevents_quit() -> None:
    windows = Windows((1234,))
    adapter = WindowsPresentMonStopAdapter(user32_loader=lambda: windows)

    assert adapter.request_stop(Child(polls=(None, 0))) is False
    assert windows.posts == []


def test_post_failure_is_reported_for_signal_fallback() -> None:
    windows = Windows((1234,), post_success=False)
    adapter = WindowsPresentMonStopAdapter(user32_loader=lambda: windows)

    assert adapter.request_stop(Child()) is False
    assert len(windows.posts) == 1


def test_native_load_failure_is_reported_for_signal_fallback() -> None:
    def unavailable() -> object:
        raise OSError("user32 unavailable")

    adapter = WindowsPresentMonStopAdapter(user32_loader=unavailable)
    assert adapter.request_stop(Child()) is False


@pytest.mark.parametrize("pid", [None, True, 0, -1, "1234", 0x100000000])
def test_invalid_child_pid_cannot_select_a_window(pid: object) -> None:
    child = Child()
    child.pid = pid
    windows = Windows((1234,))
    adapter = WindowsPresentMonStopAdapter(user32_loader=lambda: windows)

    assert adapter.request_stop(child) is False
    assert windows.find_calls == 0
    assert windows.posts == []


def test_window_search_is_bounded_for_unrelated_collectors() -> None:
    windows = Windows((2222,) * 100)
    adapter = WindowsPresentMonStopAdapter(user32_loader=lambda: windows)

    assert adapter.request_stop(Child()) is False
    assert windows.find_calls == 64
    assert windows.posts == []
