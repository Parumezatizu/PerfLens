"""Durable, fail-closed ownership metadata for WPR instance recovery."""

from __future__ import annotations

import ctypes
import contextlib
import errno
import getpass
import json
import os
import platform
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Literal

if os.name == "nt":
    import msvcrt
else:
    import fcntl


_SCHEMA_VERSION = 1
_INSTANCE_PATTERN = re.compile(r"^PerfLens-[0-9a-f]{32}$")
_SESSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_MAX_RECORD_BYTES = 16 * 1024
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_ERROR_INVALID_PARAMETER = 87
_ERROR_NOT_FOUND = 1168
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


@dataclass(frozen=True, slots=True)
class ProcessCreationIdentity:
    """PID plus the raw creation FILETIME that prevents PID-reuse confusion."""

    pid: int
    creation_filetime: int

    def __post_init__(self) -> None:
        if isinstance(self.pid, bool) or not isinstance(self.pid, int) or self.pid <= 0:
            raise ValueError("process PID must be a positive integer")
        if (
            isinstance(self.creation_filetime, bool)
            or not isinstance(self.creation_filetime, int)
            or self.creation_filetime <= 0
        ):
            raise ValueError("process creation FILETIME must be a positive integer")


@dataclass(frozen=True, slots=True)
class ProcessProbe:
    """Result of querying a process identity without guessing on access errors."""

    status: Literal["present", "gone", "unknown"]
    creation_filetime: int | None = None
    error_code: int | None = None


@dataclass(frozen=True, slots=True)
class WprOwnershipRecord:
    """Minimal durable record created before a PerfLens WPR start command."""

    session_id: str
    instance_name: str
    owner_pid: int
    owner_creation_filetime: int
    created_utc_ns: int
    machine_id: str
    user_id: str
    profile_sha256: str
    state: str = "starting"
    recovery_status: str | None = None
    recovery_completed_utc_ns: int | None = None
    recovery_etl_size_bytes: int | None = None
    recovery_etl_sha256: str | None = None
    recovery_message: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.session_id, str) or not _SESSION_PATTERN.fullmatch(self.session_id):
            raise ValueError("ownership session_id is invalid")
        if not isinstance(self.instance_name, str) or not _INSTANCE_PATTERN.fullmatch(self.instance_name):
            raise ValueError("ownership instance_name is invalid")
        ProcessCreationIdentity(self.owner_pid, self.owner_creation_filetime)
        for name, value, pattern in (
            ("profile_sha256", self.profile_sha256, _SHA256_PATTERN),
            ("machine_id", self.machine_id, None),
            ("user_id", self.user_id, None),
        ):
            if not isinstance(value, str) or not value or len(value) > 256:
                raise ValueError(f"ownership {name} is invalid")
            if pattern is not None and not pattern.fullmatch(value):
                raise ValueError(f"ownership {name} is invalid")
        if isinstance(self.created_utc_ns, bool) or not isinstance(self.created_utc_ns, int) or self.created_utc_ns <= 0:
            raise ValueError("ownership created_utc_ns is invalid")
        if self.state not in {"starting", "recording", "start_indeterminate", "recovery_failed", "recovered", "inactive"}:
            raise ValueError("ownership state is invalid")
        if self.recovery_status is not None and (
            not isinstance(self.recovery_status, str) or len(self.recovery_status) > 128
        ):
            raise ValueError("ownership recovery_status is invalid")
        if self.recovery_completed_utc_ns is not None and (
            isinstance(self.recovery_completed_utc_ns, bool)
            or not isinstance(self.recovery_completed_utc_ns, int)
            or self.recovery_completed_utc_ns <= 0
        ):
            raise ValueError("ownership recovery_completed_utc_ns is invalid")
        if self.recovery_etl_size_bytes is not None and (
            isinstance(self.recovery_etl_size_bytes, bool)
            or not isinstance(self.recovery_etl_size_bytes, int)
            or self.recovery_etl_size_bytes <= 0
        ):
            raise ValueError("ownership recovery_etl_size_bytes is invalid")
        if self.recovery_etl_sha256 is not None and (
            not isinstance(self.recovery_etl_sha256, str)
            or not _SHA256_PATTERN.fullmatch(self.recovery_etl_sha256)
        ):
            raise ValueError("ownership recovery_etl_sha256 is invalid")
        if self.recovery_message is not None and (
            not isinstance(self.recovery_message, str) or len(self.recovery_message) > 512
        ):
            raise ValueError("ownership recovery_message is invalid")

    def to_json(self) -> dict[str, object]:
        return {
            "schema_version": _SCHEMA_VERSION,
            "session_id": self.session_id,
            "instance_name": self.instance_name,
            "owner_pid": self.owner_pid,
            "owner_creation_filetime": self.owner_creation_filetime,
            "created_utc_ns": self.created_utc_ns,
            "machine_id": self.machine_id,
            "user_id": self.user_id,
            "profile_sha256": self.profile_sha256,
            "recovery_etl_name": "wpr_aborted.etl",
            "state": self.state,
            "recovery_status": self.recovery_status,
            "recovery_completed_utc_ns": self.recovery_completed_utc_ns,
            "recovery_etl_size_bytes": self.recovery_etl_size_bytes,
            "recovery_etl_sha256": self.recovery_etl_sha256,
            "recovery_message": self.recovery_message,
        }

    @classmethod
    def from_json(cls, value: object, *, record_path: Path) -> "WprOwnershipRecord":
        if not isinstance(value, dict):
            raise ValueError("ownership record must be an object")
        required = {
            "schema_version", "session_id", "instance_name", "owner_pid",
            "owner_creation_filetime", "created_utc_ns", "machine_id", "user_id",
            "profile_sha256", "recovery_etl_name", "state", "recovery_status",
            "recovery_completed_utc_ns", "recovery_etl_size_bytes",
            "recovery_etl_sha256", "recovery_message",
        }
        schema_version = value.get("schema_version")
        if (
            set(value) != required
            or isinstance(schema_version, bool)
            or not isinstance(schema_version, int)
            or schema_version != _SCHEMA_VERSION
        ):
            raise ValueError("ownership record schema is unsupported")
        if value.get("recovery_etl_name") != "wpr_aborted.etl":
            raise ValueError("ownership recovery output name is not the fixed session artifact")
        record = cls(
            session_id=value["session_id"],
            instance_name=value["instance_name"],
            owner_pid=value["owner_pid"],
            owner_creation_filetime=value["owner_creation_filetime"],
            created_utc_ns=value["created_utc_ns"],
            machine_id=value["machine_id"],
            user_id=value["user_id"],
            profile_sha256=value["profile_sha256"],
            state=value["state"],
            recovery_status=value["recovery_status"],
            recovery_completed_utc_ns=value["recovery_completed_utc_ns"],
            recovery_etl_size_bytes=value["recovery_etl_size_bytes"],
            recovery_etl_sha256=value["recovery_etl_sha256"],
            recovery_message=value["recovery_message"],
        )
        if record_path.name != "wpr_recovery.json" or record_path.parent.name != record.session_id:
            raise ValueError("ownership record path does not match its session identity")
        return record


def current_process_identity() -> ProcessCreationIdentity | None:
    """Read this process's creation FILETIME using the Windows process API."""

    if os.name != "nt":
        return None
    kernel32, filetime_type = _kernel32()
    handle = kernel32.GetCurrentProcess()
    return _process_creation_time(kernel32, filetime_type, handle, os.getpid())


def probe_process_identity(pid: int) -> ProcessProbe:
    """Return present/gone/unknown; permission errors never imply stale."""

    if os.name != "nt" or isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return ProcessProbe("unknown")
    kernel32, filetime_type = _kernel32()
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error in {_ERROR_INVALID_PARAMETER, _ERROR_NOT_FOUND}:
            return ProcessProbe("gone", error_code=error)
        return ProcessProbe("unknown", error_code=error)
    try:
        created, exited = _query_process_times(kernel32, filetime_type, handle)
        return _process_probe_from_filetimes(pid, created, exited)
    except OSError as exc:
        return ProcessProbe("unknown", error_code=getattr(exc, "winerror", None))
    finally:
        kernel32.CloseHandle(handle)


def current_machine_id() -> str:
    """Use the Windows MachineGuid, falling back to the host name."""

    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
                value, _kind = winreg.QueryValueEx(key, "MachineGuid")
            if isinstance(value, str) and value.strip():
                return value.strip().casefold()
        except (ImportError, OSError):
            pass
    value = platform.node().strip()
    if not value:
        raise OSError("machine identity is unavailable")
    return value.casefold()


def current_user_id() -> str:
    if os.name == "nt":
        return _current_windows_user_sid()
    domain = os.environ.get("USERDOMAIN", "").strip()
    username = os.environ.get("USERNAME", "").strip() or getpass.getuser().strip()
    if not username:
        raise OSError("user identity is unavailable")
    return f"{domain}\\{username}".casefold() if domain else username.casefold()


def _current_windows_user_sid() -> str:
    """Read the stable token SID; USERDOMAIN varies between SSH and desktop logons."""

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]

    class _SidAndAttributes(ctypes.Structure):
        _fields_ = [("sid", ctypes.c_void_p), ("attributes", ctypes.c_uint32)]

    token = ctypes.c_void_p()
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    advapi32.OpenProcessToken.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.OpenProcessToken.restype = ctypes.c_int
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        required = ctypes.c_uint32()
        advapi32.GetTokenInformation.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        advapi32.GetTokenInformation.restype = ctypes.c_int
        advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(required))  # TokenUser sizing query
        if required.value <= 0 or required.value > 64 * 1024:
            raise OSError("Windows returned an invalid TokenUser size")
        buffer = ctypes.create_string_buffer(required.value)
        if not advapi32.GetTokenInformation(
            token, 1, buffer, required.value, ctypes.byref(required)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        token_user = ctypes.cast(buffer, ctypes.POINTER(_SidAndAttributes)).contents
        if not token_user.sid:
            raise OSError("Windows TokenUser has no SID")
        sid_text = ctypes.c_wchar_p()
        advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
        advapi32.ConvertSidToStringSidW.restype = ctypes.c_int
        if not advapi32.ConvertSidToStringSidW(token_user.sid, ctypes.byref(sid_text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            value = sid_text.value
            if not value or not value.startswith("S-"):
                raise OSError("Windows returned an invalid user SID")
            return "sid:" + value.casefold()
        finally:
            kernel32.LocalFree.argtypes = [ctypes.c_void_p]
            kernel32.LocalFree.restype = ctypes.c_void_p
            kernel32.LocalFree(ctypes.cast(sid_text, ctypes.c_void_p))
    finally:
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        kernel32.CloseHandle(token)


def write_record_exclusive(path: Path, record: WprOwnershipRecord) -> None:
    """Durably create a marker without replacing any existing file."""

    _validate_record_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if _is_reparse_point(path.parent):
        raise OSError("ownership directory is a reparse point")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(record.to_json(), stream, ensure_ascii=False, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def replace_record(path: Path, record: WprOwnershipRecord) -> None:
    """Atomically replace a validated ownership marker."""

    _validate_record_path(path)
    if _is_reparse_point(path.parent) or _is_reparse_point(path):
        raise OSError("ownership path is a reparse point")
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    descriptor = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(record.to_json(), stream, ensure_ascii=False, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def read_record(path: Path) -> WprOwnershipRecord:
    """Strictly load a small, regular, non-reparse ownership marker."""

    _validate_record_path(path)
    if _is_reparse_point(path.parent) or _is_reparse_point(path):
        raise ValueError("ownership path is a reparse point")
    if not path.is_file() or path.stat().st_size > _MAX_RECORD_BYTES:
        raise ValueError("ownership record is missing or exceeds its size limit")
    with path.open("r", encoding="utf-8") as stream:
        value = json.load(stream, object_pairs_hook=_unique_object)
    return WprOwnershipRecord.from_json(value, record_path=path)


@contextlib.contextmanager
def recovery_claim(path: Path) -> Iterator[bool]:
    """Take a kernel-released per-record lock; a crashed recovery cannot strand it."""

    if _is_reparse_point(path):
        yield False
        return
    flags = os.O_RDWR | os.O_CREAT
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor: int | None = None
    locked = False
    try:
        descriptor = os.open(path, flags, 0o600)
        if not os.path.isfile(path) or _is_reparse_point(path):
            yield False
            return
        if os.fstat(descriptor).st_size == 0:
            os.write(descriptor, b"\0")
            os.fsync(descriptor)
        os.lseek(descriptor, 0, os.SEEK_SET)
        try:
            if os.name == "nt":
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
        except OSError as exc:
            if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK, errno.EPERM}:
                raise
        yield locked
    finally:
        if descriptor is not None:
            if locked:
                try:
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    if os.name == "nt":
                        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(descriptor, fcntl.LOCK_UN)
                except OSError:
                    pass
            os.close(descriptor)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("ownership record contains duplicate keys")
        result[key] = value
    return result


def _validate_record_path(path: Path) -> None:
    if path.name != "wpr_recovery.json":
        raise ValueError("ownership marker must be named wpr_recovery.json")
    if not path.parent.name or not _SESSION_PATTERN.fullmatch(path.parent.name):
        raise ValueError("ownership marker is outside a valid session directory")


def _is_reparse_point(path: Path) -> bool:
    try:
        info = path.lstat()
    except AttributeError:
        return path.is_symlink()
    except FileNotFoundError:
        return False
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & _FILE_ATTRIBUTE_REPARSE_POINT) or path.is_symlink()


def _kernel32() -> tuple[Any, type[ctypes.Structure]]:
    if os.name != "nt":
        raise OSError("Windows process identity APIs are unavailable")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]

    class _FileTime(ctypes.Structure):
        _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]

    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.GetProcessTimes.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime),
    ]
    kernel32.GetProcessTimes.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    return kernel32, _FileTime


def _process_creation_time(
    kernel32: Any,
    filetime_type: type[ctypes.Structure],
    handle: Any,
    pid: int,
) -> ProcessCreationIdentity:
    created, _exited = _query_process_times(kernel32, filetime_type, handle)
    return ProcessCreationIdentity(pid, created)


def _query_process_times(
    kernel32: Any,
    filetime_type: type[ctypes.Structure],
    handle: Any,
) -> tuple[int, int]:
    created = filetime_type()
    exited = filetime_type()
    kernel = filetime_type()
    user = filetime_type()
    if not kernel32.GetProcessTimes(
        handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    created_value = (int(created.high) << 32) | int(created.low)
    exited_value = (int(exited.high) << 32) | int(exited.low)
    return created_value, exited_value


def _process_probe_from_filetimes(pid: int, created: int, exited: int) -> ProcessProbe:
    identity = ProcessCreationIdentity(pid, created)
    # A terminated process object can remain open in another process, so
    # OpenProcess succeeding is not proof that its PID is still active.
    if exited > 0:
        return ProcessProbe("gone", creation_filetime=identity.creation_filetime)
    return ProcessProbe("present", creation_filetime=identity.creation_filetime)


__all__ = [
    "ProcessCreationIdentity",
    "ProcessProbe",
    "WprOwnershipRecord",
    "current_machine_id",
    "current_process_identity",
    "current_user_id",
    "probe_process_identity",
    "read_record",
    "replace_record",
    "write_record_exclusive",
]
