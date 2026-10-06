#!/usr/bin/env python3
"""Small, deterministic Win32 + D3D11/DXGI swap-chain workload.

It uses only the Windows APIs exposed by ctypes in the registered Python
runtime. This avoids a separately compiled or unsigned executable while still
calling the real IDXGISwapChain.Present method.
"""

from __future__ import annotations

import csv
import ctypes
import json
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path


_FPS = 60
_HITCH_FRAME = 120
_HITCH_MS = 250
_FEATURE_LEVELS = (0xB000, 0xA100, 0xA000, 0x9300)
_WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
_LRESULT = getattr(wintypes, "LRESULT", ctypes.c_ssize_t)
_HCURSOR = getattr(wintypes, "HCURSOR", ctypes.c_void_p)


class _Rational(ctypes.Structure):
    _fields_ = [("Numerator", wintypes.UINT), ("Denominator", wintypes.UINT)]


class _ModeDesc(ctypes.Structure):
    _fields_ = [
        ("Width", wintypes.UINT),
        ("Height", wintypes.UINT),
        ("RefreshRate", _Rational),
        ("Format", ctypes.c_int),
        ("ScanlineOrdering", ctypes.c_int),
        ("Scaling", ctypes.c_int),
    ]


class _SampleDesc(ctypes.Structure):
    _fields_ = [("Count", wintypes.UINT), ("Quality", wintypes.UINT)]


class _Guid(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


_IID_ID3D11_TEXTURE2D = _Guid(
    0x6F15AAF2, 0xD208, 0x4E89,
    (ctypes.c_ubyte * 8)(0x9A, 0xB4, 0x48, 0x95, 0x35, 0xD3, 0x4F, 0x9C),
)


class _SwapChainDesc(ctypes.Structure):
    _fields_ = [
        ("BufferDesc", _ModeDesc),
        ("SampleDesc", _SampleDesc),
        ("BufferUsage", wintypes.UINT),
        ("BufferCount", wintypes.UINT),
        ("OutputWindow", wintypes.HWND),
        ("Windowed", wintypes.BOOL),
        ("SwapEffect", ctypes.c_int),
        ("Flags", wintypes.UINT),
    ]


class _WndClassExW(ctypes.Structure):
    pass


_WNDPROC = _WINFUNCTYPE(_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_WndClassExW._fields_ = [
    ("cbSize", wintypes.UINT),
    ("style", wintypes.UINT),
    ("lpfnWndProc", _WNDPROC),
    ("cbClsExtra", ctypes.c_int),
    ("cbWndExtra", ctypes.c_int),
    ("hInstance", wintypes.HINSTANCE),
    ("hIcon", wintypes.HICON),
    ("hCursor", _HCURSOR),
    ("hbrBackground", wintypes.HBRUSH),
    ("lpszMenuName", wintypes.LPCWSTR),
    ("lpszClassName", wintypes.LPCWSTR),
    ("hIconSm", wintypes.HICON),
]


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _Msg(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", _Point),
        ("lPrivate", wintypes.DWORD),
    ]


class _Win32:
    def __init__(self) -> None:
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self.winmm = ctypes.WinDLL("winmm", use_last_error=True)
        self.d3d11 = ctypes.WinDLL("d3d11", use_last_error=True)
        self._configure()

    def _configure(self) -> None:
        self.kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        self.kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        self.kernel32.QueryPerformanceCounter.argtypes = [ctypes.POINTER(ctypes.c_longlong)]
        self.kernel32.QueryPerformanceCounter.restype = wintypes.BOOL
        self.kernel32.QueryPerformanceFrequency.argtypes = [ctypes.POINTER(ctypes.c_longlong)]
        self.kernel32.QueryPerformanceFrequency.restype = wintypes.BOOL
        self.user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WndClassExW)]
        self.user32.RegisterClassExW.restype = wintypes.ATOM
        self.user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        self.user32.CreateWindowExW.restype = wintypes.HWND
        self.user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user32.UpdateWindow.argtypes = [wintypes.HWND]
        self.user32.DestroyWindow.argtypes = [wintypes.HWND]
        self.user32.DestroyWindow.restype = wintypes.BOOL
        self.user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        self.user32.IsWindow.argtypes = [wintypes.HWND]
        self.user32.IsWindow.restype = wintypes.BOOL
        self.user32.IsWindowVisible.argtypes = [wintypes.HWND]
        self.user32.IsWindowVisible.restype = wintypes.BOOL
        self.user32.IsIconic.argtypes = [wintypes.HWND]
        self.user32.IsIconic.restype = wintypes.BOOL
        self.user32.PeekMessageW.argtypes = [ctypes.POINTER(_Msg), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        self.user32.PeekMessageW.restype = wintypes.BOOL
        self.user32.TranslateMessage.argtypes = [ctypes.POINTER(_Msg)]
        self.user32.DispatchMessageW.argtypes = [ctypes.POINTER(_Msg)]
        self.user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self.user32.DefWindowProcW.restype = _LRESULT
        self.user32.PostQuitMessage.argtypes = [ctypes.c_int]
        self.gdi32.GetStockObject.argtypes = [ctypes.c_int]
        self.gdi32.GetStockObject.restype = wintypes.HBRUSH
        self.winmm.timeBeginPeriod.argtypes = [wintypes.UINT]
        self.winmm.timeBeginPeriod.restype = wintypes.UINT
        self.winmm.timeEndPeriod.argtypes = [wintypes.UINT]
        self.winmm.timeEndPeriod.restype = wintypes.UINT
        self.d3d11.D3D11CreateDeviceAndSwapChain.argtypes = [
            wintypes.LPVOID, ctypes.c_int, wintypes.HMODULE, wintypes.UINT,
            ctypes.POINTER(wintypes.UINT), wintypes.UINT, wintypes.UINT,
            ctypes.POINTER(_SwapChainDesc), ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self.d3d11.D3D11CreateDeviceAndSwapChain.restype = ctypes.c_long

    def qpc(self) -> int:
        value = ctypes.c_longlong()
        if not self.kernel32.QueryPerformanceCounter(ctypes.byref(value)):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(value.value)

    def qpc_frequency(self) -> int:
        value = ctypes.c_longlong()
        if not self.kernel32.QueryPerformanceFrequency(ctypes.byref(value)):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(value.value)

    def pump_messages(self) -> None:
        message = _Msg()
        while self.user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            self.user32.TranslateMessage(ctypes.byref(message))
            self.user32.DispatchMessageW(ctypes.byref(message))


def _atomic_text(path: Path, value: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(value, encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def _create_window(api: _Win32) -> tuple[int, _WNDPROC]:
    class_name = "PerfLensDxgiSwapChainWorkload"
    instance = api.kernel32.GetModuleHandleW(None)

    @_WNDPROC
    def window_proc(hwnd, message, wparam, lparam):
        if message == 0x0002:  # WM_DESTROY
            api.user32.PostQuitMessage(0)
        return api.user32.DefWindowProcW(hwnd, message, wparam, lparam)

    descriptor = _WndClassExW()
    descriptor.cbSize = ctypes.sizeof(descriptor)
    descriptor.style = 0x0002 | 0x0001  # CS_HREDRAW | CS_VREDRAW
    descriptor.lpfnWndProc = window_proc
    descriptor.hInstance = instance
    descriptor.hbrBackground = api.gdi32.GetStockObject(4)  # BLACK_BRUSH
    descriptor.lpszClassName = class_name
    if not api.user32.RegisterClassExW(ctypes.byref(descriptor)):
        error = ctypes.get_last_error()
        if error != 1410:  # ERROR_CLASS_ALREADY_EXISTS
            raise ctypes.WinError(error)
    hwnd = api.user32.CreateWindowExW(
        0, class_name, "PerfLens DXGI Swap-Chain Workload",
        0x00CF0000, -2147483648, -2147483648, 656, 399,
        None, None, instance, None,
    )
    if not hwnd:
        raise ctypes.WinError(ctypes.get_last_error())
    api.user32.ShowWindow(hwnd, 5)
    api.user32.UpdateWindow(hwnd)
    api.user32.SetForegroundWindow(hwnd)
    api.pump_messages()
    return int(hwnd), window_proc


def _create_swapchain(api: _Win32, hwnd: int) -> tuple[ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, str, str]:
    descriptor = _SwapChainDesc()
    descriptor.BufferDesc.Width = 640
    descriptor.BufferDesc.Height = 360
    descriptor.BufferDesc.Format = 28  # DXGI_FORMAT_R8G8B8A8_UNORM
    descriptor.SampleDesc.Count = 1
    descriptor.BufferUsage = 0x20  # DXGI_USAGE_RENDER_TARGET_OUTPUT
    descriptor.BufferCount = 2
    descriptor.OutputWindow = hwnd
    descriptor.Windowed = 1
    descriptor.SwapEffect = 0  # DXGI_SWAP_EFFECT_DISCARD
    feature_levels = (wintypes.UINT * len(_FEATURE_LEVELS))(*_FEATURE_LEVELS)

    def create(driver: int):
        swapchain = ctypes.c_void_p()
        device = ctypes.c_void_p()
        context = ctypes.c_void_p()
        feature_level = wintypes.UINT()
        result = api.d3d11.D3D11CreateDeviceAndSwapChain(
            None, driver, None, 0, feature_levels, len(_FEATURE_LEVELS), 7,
            ctypes.byref(descriptor), ctypes.byref(swapchain), ctypes.byref(device),
            ctypes.byref(feature_level), ctypes.byref(context),
        )
        return result, swapchain, device, context, feature_level.value

    hr, swapchain, device, context, level = create(1)  # D3D_DRIVER_TYPE_HARDWARE
    if hr >= 0 and swapchain.value:
        return swapchain, device, context, "hardware", ""
    hardware_error = f"0x{hr & 0xFFFFFFFF:08X}"
    _release_com(context)
    _release_com(device)
    _release_com(swapchain)
    hr, swapchain, device, context, level = create(5)  # D3D_DRIVER_TYPE_WARP
    if hr < 0 or not swapchain.value:
        raise OSError(f"D3D11CreateDeviceAndSwapChain failed; hardware={hardware_error}, WARP=0x{hr & 0xFFFFFFFF:08X}")
    return swapchain, device, context, "warp", hardware_error


def _release_com(pointer: ctypes.c_void_p) -> None:
    if not pointer.value:
        return
    vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_void_p))[0]
    release_address = ctypes.cast(vtable, ctypes.POINTER(ctypes.c_void_p))[2]
    release = _WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(release_address)
    release(pointer)
    pointer.value = None


def _com_method(pointer: ctypes.c_void_p, index: int, result_type, argument_types):
    vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_void_p))[0]
    address = ctypes.cast(vtable, ctypes.POINTER(ctypes.c_void_p))[index]
    return _WINFUNCTYPE(result_type, *argument_types)(address)


def _create_render_target(device: ctypes.c_void_p, swapchain: ctypes.c_void_p) -> ctypes.c_void_p:
    back_buffer = ctypes.c_void_p()
    get_buffer = _com_method(
        swapchain, 9, ctypes.c_long,
        [ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p)],
    )
    result = get_buffer(swapchain, 0, ctypes.byref(_IID_ID3D11_TEXTURE2D), ctypes.byref(back_buffer))
    if result < 0 or not back_buffer.value:
        raise OSError(f"IDXGISwapChain.GetBuffer failed: HRESULT=0x{result & 0xFFFFFFFF:08X}")
    render_target = ctypes.c_void_p()
    create_view = _com_method(
        device, 9, ctypes.c_long,
        [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
    )
    result = create_view(device, back_buffer, None, ctypes.byref(render_target))
    _release_com(back_buffer)
    if result < 0 or not render_target.value:
        raise OSError(f"ID3D11Device.CreateRenderTargetView failed: HRESULT=0x{result & 0xFFFFFFFF:08X}")
    return render_target


def _bind_and_clear(context: ctypes.c_void_p, render_target: ctypes.c_void_p, frame_index: int) -> None:
    targets = (ctypes.c_void_p * 1)(render_target.value)
    set_targets = _com_method(
        context, 33, None,
        [ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p],
    )
    set_targets(context, 1, targets, None)
    clear = _com_method(
        context, 50, None,
        [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float)],
    )
    color = (ctypes.c_float * 4)(
        (frame_index % 5) / 5.0,
        ((frame_index + 2) % 5) / 5.0,
        ((frame_index + 4) % 5) / 5.0,
        1.0,
    )
    clear(context, render_target, color)


def _present_function(swapchain: ctypes.c_void_p):
    vtable = ctypes.cast(swapchain, ctypes.POINTER(ctypes.c_void_p))[0]
    address = ctypes.cast(vtable, ctypes.POINTER(ctypes.c_void_p))[8]
    return _WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.UINT, wintypes.UINT)(address)


def _process_id() -> int:
    return os.getpid()


def _json_text(value: dict[str, object]) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _wait_file(api: _Win32, hwnd: int, path: Path, timeout_seconds: float) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while not path.is_file() and time.monotonic() < deadline:
        api.pump_messages()
        if not api.user32.IsWindow(hwnd):
            return False
        time.sleep(0.025)
    return path.is_file()


def run(control: Path, output: Path) -> int:
    if os.name != "nt":
        raise OSError("This workload is Windows-only")
    control.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    for name in ("READY", "GO", "HITCH_DONE", "STOP", "DONE", "ERROR"):
        (control / name).unlink(missing_ok=True)

    api = _Win32()
    hwnd, window_proc = _create_window(api)
    swapchain = device = context = ctypes.c_void_p()
    render_target = ctypes.c_void_p()
    timer_raised = False
    selected_driver = "unknown"
    hardware_error = ""
    frames_written = 0
    hitch_qpc = -1
    hitch_frame = -1
    hitch_interval_ticks = 0
    qpc_frequency = api.qpc_frequency()
    try:
        swapchain, device, context, selected_driver, hardware_error = _create_swapchain(api, hwnd)
        render_target = _create_render_target(device, swapchain)
        timer_raised = api.winmm.timeBeginPeriod(1) == 0
        ready = {
            "pid": _process_id(),
            "driver": selected_driver,
            "hardware_error": hardware_error,
            "qpc_frequency": qpc_frequency,
            "target_fps": _FPS,
            "window_visible": bool(api.user32.IsWindowVisible(hwnd)),
            "window_minimized": bool(api.user32.IsIconic(hwnd)),
            "workload_executable": str(Path(sys.executable).resolve()),
        }
        _atomic_text(control / "READY", _json_text(ready))
        print(f"READY pid={_process_id()} driver={selected_driver} qpc_frequency={qpc_frequency}", flush=True)
        if not _wait_file(api, hwnd, control / "GO", 120.0):
            _atomic_text(control / "ERROR", "timed out waiting for GO or window closed")
            return 3

        present = _present_function(swapchain)
        frame_period = max(1, qpc_frequency // _FPS)
        next_deadline = api.qpc()
        previous_start = None
        with (output / "frames.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("workload_frame_index", "qpc_start", "qpc_end", "qpc_interval_ticks", "frame_time_ms", "present_hresult", "forced_hitch_ms"))
            stream.flush()
            while True:
                remaining = next_deadline - api.qpc()
                while remaining > 0:
                    milliseconds = remaining * 1000 / qpc_frequency
                    time.sleep(max(0.001, (milliseconds - 0.5) / 1000))
                    api.pump_messages()
                    if (control / "STOP").exists() or not api.user32.IsWindow(hwnd):
                        break
                    remaining = next_deadline - api.qpc()
                api.pump_messages()
                if (control / "STOP").exists() or not api.user32.IsWindow(hwnd):
                    break
                forced_hitch = _HITCH_MS if frames_written == _HITCH_FRAME else 0
                if forced_hitch:
                    time.sleep(forced_hitch / 1000)
                    api.pump_messages()
                    if (control / "STOP").exists() or not api.user32.IsWindow(hwnd):
                        break
                start_qpc = api.qpc()
                _bind_and_clear(context, render_target, frames_written)
                hresult = int(present(swapchain, 0, 0))
                end_qpc = api.qpc()
                if hresult < 0:
                    raise OSError(f"IDXGISwapChain.Present failed: HRESULT=0x{hresult & 0xFFFFFFFF:08X}")
                interval = 0 if previous_start is None else start_qpc - previous_start
                frame_time_ms = interval * 1000 / qpc_frequency
                frame_index = frames_written
                writer.writerow((frame_index, start_qpc, end_qpc, interval, f"{frame_time_ms:.6f}", hresult, forced_hitch))
                frames_written += 1
                if frames_written % 60 == 0 or forced_hitch:
                    stream.flush()
                if forced_hitch:
                    hitch_qpc, hitch_frame, hitch_interval_ticks = start_qpc, frame_index, interval
                    hitch_data = {
                        "pid": _process_id(), "driver": selected_driver,
                        "qpc_frequency": qpc_frequency, "frame_index": frame_index,
                        "injected_delay_ms": forced_hitch, "qpc_start": start_qpc,
                        "frame_time_ms": frame_time_ms,
                    }
                    _atomic_text(control / "HITCH_DONE", _json_text(hitch_data))
                    print(f"HITCH_DONE frame={frame_index} frame_time_ms={frame_time_ms:.3f} qpc={start_qpc}", flush=True)
                previous_start = start_qpc
                next_deadline += frame_period
                if next_deadline <= end_qpc:
                    next_deadline = end_qpc + frame_period

        workload_metadata = {
            "schema_version": 1, "state": "done", "pid": _process_id(),
            "driver": selected_driver, "hardware_error": hardware_error,
            "qpc_frequency": qpc_frequency, "target_fps": _FPS,
            "frame_count": frames_written, "hitch_frame_index": hitch_frame,
            "hitch_qpc": hitch_qpc,
            "hitch_frame_time_ms": hitch_interval_ticks * 1000 / qpc_frequency,
        }
        _atomic_text(output / "workload.json", _json_text(workload_metadata))
        _atomic_text(control / "DONE", f"frames={frames_written}")
        return 0
    except Exception as exc:
        _atomic_text(control / "ERROR", f"{type(exc).__name__}: {exc}")
        _atomic_text(output / "error.txt", f"{type(exc).__name__}: {exc}")
        raise
    finally:
        if timer_raised:
            api.winmm.timeEndPeriod(1)
        _release_com(render_target)
        _release_com(context)
        _release_com(device)
        _release_com(swapchain)
        api.user32.DestroyWindow(hwnd)
        _ = window_proc


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: swapchain_workload.py <control-directory> <output-directory>", file=sys.stderr)
        return 2
    try:
        return run(Path(sys.argv[1]), Path(sys.argv[2]))
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
