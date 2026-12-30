"""Read RivaTuner Statistics Server (RTSS) shared-memory frame times.

RTSS exposes the frame times of the applications it hooks through
``RTSSSharedMemoryV2``.  This module is Windows-only; every entry point
degrades to :class:`RtssError` elsewhere so the UI can disable the mode.

RTSS is the lower-reliability fallback capture source: it exposes frame
times only (no CPU/GPU busy telemetry) and depends on RTSS actively
hooking the target application with its OSD enabled.  PresentMon (ETW)
stays the leading, most reliable capture path.
"""

from __future__ import annotations

import csv
import ctypes
import struct
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

_RTSS_SIGNATURE = 0x52545353  # MSVC multi-character 'RTSS'
_HEADER = struct.Struct("<9I")
# Offsets inside RTSS_SHARED_MEMORY_APP_ENTRY (RTSS 7.x, shared-memory v2.x).
_APP_PID = 0
_APP_NAME = 4
_APP_NAME_BYTES = 260
_APP_FRAME_TIME = 280
_APP_FRAME_TIME_BUF = 924
_APP_FRAME_TIME_BUF_POS = 5020
_FRAME_TIME_SLOTS = 1024
_MIN_ENTRY_SIZE = _APP_FRAME_TIME_BUF_POS + 8
_MAX_APPS = 256
_MAX_FRAMES = 2_000_000
_POLL_SECONDS = 0.2


class RtssError(RuntimeError):
    """RTSS is unavailable or its shared-memory layout is not usable."""


@dataclass(frozen=True, slots=True)
class RtssApp:
    pid: int
    name: str
    entry_offset: int


class RtssMemory:
    """One open view of ``RTSSSharedMemoryV2``."""

    def __init__(self, name: str = "RTSSSharedMemoryV2") -> None:
        if sys.platform != "win32":
            raise RtssError("RTSSの共有メモリはWindowsでのみ利用できます")
        from ctypes import wintypes

        class MEMORY_BASIC_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BaseAddress", ctypes.c_void_p),
                ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wintypes.DWORD),
                ("Alignment1", wintypes.DWORD),
                ("RegionSize", ctypes.c_size_t),
                ("State", wintypes.DWORD),
                ("Protect", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("Alignment2", wintypes.DWORD),
            ]

        kernel32 = ctypes.windll.kernel32
        kernel32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.OpenFileMappingW.restype = wintypes.HANDLE
        kernel32.MapViewOfFile.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t,
        ]
        kernel32.MapViewOfFile.restype = ctypes.c_void_p
        kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        kernel32.VirtualQuery.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(MEMORY_BASIC_INFORMATION), ctypes.c_size_t,
        ]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        self._kernel32 = kernel32
        self._handle = kernel32.OpenFileMappingW(0x0004, False, name)
        if not self._handle:
            raise RtssError("RTSSが起動していないか、共有メモリが無効です")
        self._view = kernel32.MapViewOfFile(self._handle, 0x0004, 0, 0, 0)
        if not self._view:
            kernel32.CloseHandle(self._handle)
            raise RtssError("RTSS共有メモリをマップできません")
        info = MEMORY_BASIC_INFORMATION()
        if not kernel32.VirtualQuery(self._view, ctypes.byref(info), ctypes.sizeof(info)):
            self.close()
            raise RtssError("RTSS共有メモリのサイズを取得できません")
        self._size = min(int(info.RegionSize), 64 * 1024 * 1024)
        header = ctypes.string_at(self._view, min(self._size, _HEADER.size))
        try:
            signature, version, entry_size, app_offset, app_count, osd_size, osd_offset, osd_count, _ = _HEADER.unpack_from(header)
        except struct.error as exc:
            self.close()
            raise RtssError("RTSS共有メモリのヘッダーが不正です") from exc
        if signature != _RTSS_SIGNATURE:
            self.close()
            raise RtssError("RTSS共有メモリの署名が一致しません")
        if entry_size < _MIN_ENTRY_SIZE or app_count < 1 or app_offset + entry_size > self._size:
            self.close()
            raise RtssError("RTSS共有メモリのアプリ領域が不正です")
        self.version = version
        self._entry_size = entry_size
        self._app_offset = app_offset
        self._app_count = min(app_count, _MAX_APPS, (self._size - app_offset) // entry_size)

    @property
    def version_text(self) -> str:
        return f"{self.version >> 16}.{self.version & 0xFFFF}"

    def close(self) -> None:
        view = getattr(self, "_view", None)
        handle = getattr(self, "_handle", None)
        self._view = None
        self._handle = None
        if view:
            self._kernel32.UnmapViewOfFile(view)
        if handle:
            self._kernel32.CloseHandle(handle)

    def __enter__(self) -> "RtssMemory":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _entry(self, app: RtssApp) -> bytes:
        if self._view is None:
            raise RtssError("RTSS共有メモリは閉じられています")
        return ctypes.string_at(self._view + app.entry_offset, self._entry_size)

    def find(self, pid: int) -> RtssApp | None:
        if self._view is None:
            raise RtssError("RTSS共有メモリは閉じられています")
        for index in range(self._app_count):
            offset = self._app_offset + index * self._entry_size
            raw = ctypes.string_at(self._view + offset, self._entry_size)
            entry_pid = struct.unpack_from("<I", raw, _APP_PID)[0]
            if entry_pid != pid:
                continue
            name = raw[_APP_NAME:_APP_NAME + _APP_NAME_BYTES].split(b"\x00", 1)[0]
            return RtssApp(pid=entry_pid, name=name.decode("mbcs", errors="replace"),
                           entry_offset=offset)
        return None

    def position(self, app: RtssApp) -> int:
        return struct.unpack_from("<I", self._entry(app), _APP_FRAME_TIME_BUF_POS)[0]

    def frame_us(self, app: RtssApp) -> int:
        return struct.unpack_from("<I", self._entry(app), _APP_FRAME_TIME)[0]

    def ring_frame_us(self, app: RtssApp, index: int) -> int:
        raw = self._entry(app)
        return struct.unpack_from(
            "<I", raw, _APP_FRAME_TIME_BUF + (index % _FRAME_TIME_SLOTS) * 4
        )[0]


def rtss_available() -> bool:
    """Whether the RTSS shared-memory section can be opened right now."""

    if sys.platform != "win32":
        return False
    try:
        memory = RtssMemory()
    except (RtssError, OSError, ctypes.ArgumentError):
        return False
    memory.close()
    return True


class RtssRecorder:
    """Collect frame times for one PID from RTSS's ring buffer."""

    def __init__(self, pid: int, *, poll_seconds: float = _POLL_SECONDS) -> None:
        self.pid = pid
        self._poll_seconds = max(0.05, float(poll_seconds))
        self._memory: RtssMemory | None = None
        self._app: RtssApp | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._frames: list[float] = []
        self._position = 0
        self.error: str | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        memory = RtssMemory()
        app = memory.find(self.pid)
        if app is None:
            memory.close()
            raise RtssError(
                "選択したゲームがRTSSに認識されていません。RTSSのOSDを有効にしてゲームを前面に出してください"
            )
        self._memory = memory
        self._app = app
        self._frames = []
        self.error = None
        self._stop.clear()
        self._position = memory.position(app)
        self._thread = threading.Thread(target=self._run, name="PerfLensRTSS", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        memory = self._memory
        app = self._app
        if memory is None or app is None:
            return
        while not self._stop.wait(self._poll_seconds):
            try:
                raw = memory._entry(app)
                position = struct.unpack_from("<I", raw, _APP_FRAME_TIME_BUF_POS)[0]
            except Exception as exc:
                self.error = f"RTSSの読み取りに失敗しました: {exc}"
                break
            with self._lock:
                delta = (position - self._position) % _FRAME_TIME_SLOTS
                if delta == 0:
                    continue
                if delta > _FRAME_TIME_SLOTS // 2:
                    self._position = position - (_FRAME_TIME_SLOTS // 2)
                    delta = _FRAME_TIME_SLOTS // 2
                for offset in range(delta):
                    frame_us = struct.unpack_from(
                        "<I", raw,
                        _APP_FRAME_TIME_BUF + ((self._position + offset) % _FRAME_TIME_SLOTS) * 4,
                    )[0]
                    if 100 <= frame_us <= 1_000_000:
                        self._frames.append(frame_us / 1000.0)
                self._position = position
                if len(self._frames) > _MAX_FRAMES:
                    del self._frames[: len(self._frames) - _MAX_FRAMES]

    def stop(self) -> list[float]:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=max(2.0, self._poll_seconds * 4))
            if thread.is_alive():
                # Keep memory mapped rather than risking UnmapViewOfFile while _run is still executing.
                self.error = "RTSS計測スレッドの停止がタイムアウトしました"
                raise RtssError(self.error)
        self._thread = None
        memory = self._memory
        self._memory = None
        app = self._app
        self._app = None
        if memory is not None:
            try:
                if app is not None:
                    self._drain(memory, app)
            finally:
                memory.close()
        with self._lock:
            return list(self._frames)

    def _drain(self, memory: RtssMemory, app: RtssApp) -> None:
        try:
            raw = memory._entry(app)
            position = struct.unpack_from("<I", raw, _APP_FRAME_TIME_BUF_POS)[0]
        except Exception:
            return
        with self._lock:
            delta = (position - self._position) % _FRAME_TIME_SLOTS
            if delta == 0 or delta > _FRAME_TIME_SLOTS // 2:
                return
            for offset in range(delta):
                frame_us = struct.unpack_from(
                    "<I", raw,
                    _APP_FRAME_TIME_BUF + ((self._position + offset) % _FRAME_TIME_SLOTS) * 4,
                )[0]
                if 100 <= frame_us <= 1_000_000:
                    self._frames.append(frame_us / 1000.0)
            self._position = position


def trim_frame_edges(frames: list[float], seconds: float) -> list[float]:
    """Drop the first/last ``seconds`` from a frame-time series."""

    if seconds <= 0 or not frames:
        return list(frames)
    total = sum(frames)
    start = seconds * 1000.0
    end = total - seconds * 1000.0
    if end <= start:
        raise RtssError(f"前後{seconds:g}秒を除外するとデータが残りません")
    kept: list[float] = []
    elapsed = 0.0
    for frame in frames:
        if elapsed >= start and elapsed + frame <= end:
            kept.append(frame)
        elapsed += frame
    if len(kept) < 2:
        raise RtssError(f"前後{seconds:g}秒を除外するとデータが残りません")
    return kept


def write_csv(path: Path, application: str, pid: int, frames_ms: list[float]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([
            "Application", "ProcessID", "TimeInSeconds", "MsBetweenPresents",
        ])
        elapsed = 0.0
        for frame_ms in frames_ms:
            writer.writerow([application, pid, f"{elapsed:.5f}", f"{frame_ms:.3f}"])
            elapsed += frame_ms / 1000.0
    return path
