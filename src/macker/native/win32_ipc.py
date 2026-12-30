"""IPC de instância única via Win32 Named Pipe overlapped (JSON UTF-8, SID do usuário + Medium IL)."""

from __future__ import annotations

import ctypes
import hashlib
import json
import logging
import math
import os
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from typing import Any

logger = logging.getLogger(__name__)

MAX_IPC_PAYLOAD_BYTES = 16_384
_VALID_LEGACY_ACTIONS = frozenset({"activate", "open_file"})
_VALID_NEW_ACTIONS = frozenset(
    {"play_macro", "stop_all", "switch_profile", "clicker_control", "status"}
)
_VALID_PUBLIC_ACTIONS = _VALID_LEGACY_ACTIONS | _VALID_NEW_ACTIONS
_VALID_MACRO_SUFFIXES = (".macker.json", ".macker", ".json")
_VALID_CLICKER_COMMANDS = frozenset({"start", "stop", "toggle"})
_MAX_STRING_FIELD_LEN = 4096
_MAX_PROFILE_ID_LEN = 256
_MIN_REPEAT = 1
_MAX_REPEAT = 10_000_000
_MIN_SPEED = 0.1
_MAX_SPEED = 10.0

_SDDL_REVISION_1 = 1
_TOKEN_QUERY = 0x0008
_TOKEN_USER_CLASS = 1

_PIPE_ACCESS_DUPLEX = 0x00000003
_FILE_FLAG_OVERLAPPED = 0x40000000
_FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
_PIPE_TYPE_BYTE = 0x00000000
_PIPE_READMODE_BYTE = 0x00000000
_PIPE_WAIT = 0x00000000
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008

_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_OPEN_EXISTING = 3
_ERROR_FILE_NOT_FOUND = 2
_ERROR_ACCESS_DENIED = 5
_ERROR_BROKEN_PIPE = 109
_ERROR_PIPE_BUSY = 231
_ERROR_PIPE_CONNECTED = 535
_ERROR_IO_PENDING = 997
_ERROR_OPERATION_ABORTED = 995
_ERROR_INSUFFICIENT_BUFFER = 122

_WAIT_OBJECT_0 = 0x00000000
_WAIT_TIMEOUT = 0x00000102
_WAIT_FAILED = 0xFFFFFFFF
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)


class _SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


class _OVERLAPPED(ctypes.Structure):
    """OVERLAPPED compatível com Win64 (Internal/InternalHigh como c_size_t)."""

    _fields_ = [
        ("Internal", ctypes.c_size_t),
        ("InternalHigh", ctypes.c_size_t),
        ("Offset", wintypes.DWORD),
        ("OffsetHigh", wintypes.DWORD),
        ("hEvent", wintypes.HANDLE),
    ]


class _SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Sid", ctypes.c_void_p),
        ("Attributes", wintypes.DWORD),
    ]


class _TOKEN_USER(ctypes.Structure):
    _fields_ = [
        ("User", _SID_AND_ATTRIBUTES),
    ]


_advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.POINTER(wintypes.ULONG),
]
_advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL

_advapi32.OpenProcessToken.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
]
_advapi32.OpenProcessToken.restype = wintypes.BOOL

_advapi32.GetTokenInformation.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
_advapi32.GetTokenInformation.restype = wintypes.BOOL

_advapi32.ConvertSidToStringSidW.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(wintypes.LPWSTR),
]
_advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL

_kernel32.GetCurrentProcess.argtypes = []
_kernel32.GetCurrentProcess.restype = wintypes.HANDLE

_kernel32.GetCurrentProcessId.argtypes = []
_kernel32.GetCurrentProcessId.restype = wintypes.DWORD

_kernel32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
_kernel32.ProcessIdToSessionId.restype = wintypes.BOOL

_kernel32.LocalFree.argtypes = [ctypes.c_void_p]
_kernel32.LocalFree.restype = ctypes.c_void_p

_kernel32.CreateEventW.argtypes = [
    ctypes.c_void_p,
    wintypes.BOOL,
    wintypes.BOOL,
    wintypes.LPCWSTR,
]
_kernel32.CreateEventW.restype = wintypes.HANDLE

_kernel32.SetEvent.argtypes = [wintypes.HANDLE]
_kernel32.SetEvent.restype = wintypes.BOOL

_kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
_kernel32.ResetEvent.restype = wintypes.BOOL

_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.WaitForSingleObject.restype = wintypes.DWORD

_kernel32.WaitForMultipleObjects.argtypes = [
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
    wintypes.BOOL,
    wintypes.DWORD,
]
_kernel32.WaitForMultipleObjects.restype = wintypes.DWORD

_kernel32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(_OVERLAPPED)]
_kernel32.CancelIoEx.restype = wintypes.BOOL

_kernel32.GetOverlappedResult.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(_OVERLAPPED),
    ctypes.POINTER(wintypes.DWORD),
    wintypes.BOOL,
]
_kernel32.GetOverlappedResult.restype = wintypes.BOOL

_kernel32.CreateNamedPipeW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.POINTER(_SECURITY_ATTRIBUTES),
]
_kernel32.CreateNamedPipeW.restype = wintypes.HANDLE

_kernel32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.POINTER(_OVERLAPPED)]
_kernel32.ConnectNamedPipe.restype = wintypes.BOOL

_kernel32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
_kernel32.DisconnectNamedPipe.restype = wintypes.BOOL

_kernel32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
_kernel32.WaitNamedPipeW.restype = wintypes.BOOL

_kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
]
_kernel32.CreateFileW.restype = wintypes.HANDLE

_kernel32.ReadFile.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(_OVERLAPPED),
]
_kernel32.ReadFile.restype = wintypes.BOOL

_kernel32.WriteFile.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(_OVERLAPPED),
]
_kernel32.WriteFile.restype = wintypes.BOOL

_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


def _is_valid_handle(handle: int | None) -> bool:
    return handle is not None and handle != 0 and int(handle) != _INVALID_HANDLE_VALUE


def _get_current_session_id() -> int:
    session_id = wintypes.DWORD(0)
    ok = _kernel32.ProcessIdToSessionId(
        _kernel32.GetCurrentProcessId(), ctypes.byref(session_id)
    )
    return int(session_id.value) if ok else 0


def _get_current_user_sid() -> str | None:
    token = wintypes.HANDLE()
    if not _advapi32.OpenProcessToken(
        _kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)
    ):
        return None
    try:
        needed = wintypes.DWORD(0)
        _advapi32.GetTokenInformation(
            token, _TOKEN_USER_CLASS, None, 0, ctypes.byref(needed)
        )
        if needed.value == 0:
            return None
        buf = ctypes.create_string_buffer(int(needed.value))
        if not _advapi32.GetTokenInformation(
            token, _TOKEN_USER_CLASS, buf, needed, ctypes.byref(needed)
        ):
            return None
        token_user = ctypes.cast(buf, ctypes.POINTER(_TOKEN_USER)).contents
        sid_ptr = wintypes.LPWSTR()
        if not _advapi32.ConvertSidToStringSidW(
            token_user.User.Sid, ctypes.byref(sid_ptr)
        ):
            return None
        try:
            return str(sid_ptr.value) if sid_ptr.value else None
        finally:
            if sid_ptr:
                _kernel32.LocalFree(ctypes.cast(sid_ptr, ctypes.c_void_p))
    finally:
        if token:
            _kernel32.CloseHandle(token)


def build_ipc_pipe_sddl(user_sid: str | None = None) -> str:
    """Constrói SDDL restrito ao dono + Medium Mandatory Integrity Level (Explorer -> Admin/UAC)."""
    sid = user_sid if user_sid is not None else _get_current_user_sid()
    owner_ace = f"(A;;GRGW;;;{sid})" if sid else "(A;;GRGW;;;OW)"
    return f"D:(A;;GA;;;SY)(A;;GA;;;BA){owner_ace}S:(ML;;NW;;;ME)"


# Compatibilidade simbólica para inspeção externa
IPC_PIPE_SDDL_WITH_IL = build_ipc_pipe_sddl()


def get_default_pipe_name() -> str:
    """Nome determinístico de Named Pipe isolado por sessão TS e SID/usuário do Windows."""
    session_id = _get_current_session_id()
    identity = _get_current_user_sid() or os.environ.get("USERNAME") or os.environ.get("USER") or "default"
    digest = hashlib.sha256(identity.lower().encode("utf-8")).hexdigest()[:12]
    return rf"\\.\pipe\MackerSingleInstancePipe_s{session_id}_{digest}"


def _create_pipe_instance(pipe_name: str) -> int | None:
    """Cria instância única persistente com SDDL por TokenUser SID e Medium IL."""
    pipe_mode = (
        _PIPE_TYPE_BYTE
        | _PIPE_READMODE_BYTE
        | _PIPE_WAIT
        | _PIPE_REJECT_REMOTE_CLIENTS
    )
    open_mode = (
        _PIPE_ACCESS_DUPLEX
        | _FILE_FLAG_FIRST_PIPE_INSTANCE
        | _FILE_FLAG_OVERLAPPED
    )
    sddl = build_ipc_pipe_sddl()
    sd = ctypes.c_void_p()
    sa_ptr = None
    try:
        ok = _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, _SDDL_REVISION_1, ctypes.byref(sd), None
        )
        if not ok or not sd.value:
            return None
        sa = _SECURITY_ATTRIBUTES(ctypes.sizeof(_SECURITY_ATTRIBUTES), sd.value, False)
        sa_ptr = ctypes.byref(sa)

        ctypes.set_last_error(0)
        handle = _kernel32.CreateNamedPipeW(
            pipe_name,
            open_mode,
            pipe_mode,
            1,
            MAX_IPC_PAYLOAD_BYTES,
            MAX_IPC_PAYLOAD_BYTES,
            1000,
            sa_ptr,
        )
        if _is_valid_handle(handle):
            return int(handle)
        err = ctypes.get_last_error()
        if err == _ERROR_ACCESS_DENIED:
            logger.warning(
                "Acesso negado ao criar Named Pipe IPC '%s' (possível colisão de privilégio/squatting).",
                pipe_name,
            )
        return None
    finally:
        if sd.value:
            _kernel32.LocalFree(sd)


def _cancel_and_drain_overlapped(handle: int, ov: _OVERLAPPED) -> None:
    """Cancela I/O pendente e aguarda o kernel liberar os buffers (previne use-after-free)."""
    _kernel32.CancelIoEx(wintypes.HANDLE(handle), ctypes.byref(ov))
    transferred = wintypes.DWORD(0)
    _kernel32.GetOverlappedResult(
        wintypes.HANDLE(handle), ctypes.byref(ov), ctypes.byref(transferred), True
    )


def _wait_overlapped(
    handle: int,
    ov: _OVERLAPPED,
    io_event: int,
    timeout_ms: int,
    stop_event: int | None = None,
) -> tuple[str, int]:
    """Aguarda conclusão de I/O overlapped. Retorna ('done'|'timeout'|'stop'|'error', bytes)."""
    wait_ms = max(0, int(timeout_ms))
    if stop_event is not None:
        handles = (wintypes.HANDLE * 2)(wintypes.HANDLE(stop_event), wintypes.HANDLE(io_event))
        res = int(_kernel32.WaitForMultipleObjects(2, handles, False, wait_ms))
        if res == _WAIT_OBJECT_0:
            _cancel_and_drain_overlapped(handle, ov)
            return "stop", 0
        if res != _WAIT_OBJECT_0 + 1:
            _cancel_and_drain_overlapped(handle, ov)
            return ("timeout" if res == _WAIT_TIMEOUT else "error"), 0
    else:
        res = int(_kernel32.WaitForSingleObject(wintypes.HANDLE(io_event), wait_ms))
        if res != _WAIT_OBJECT_0:
            _cancel_and_drain_overlapped(handle, ov)
            return ("timeout" if res == _WAIT_TIMEOUT else "error"), 0

    transferred = wintypes.DWORD(0)
    ctypes.set_last_error(0)
    ok = _kernel32.GetOverlappedResult(
        wintypes.HANDLE(handle), ctypes.byref(ov), ctypes.byref(transferred), False
    )
    if not ok:
        err = ctypes.get_last_error()
        if err in (_ERROR_BROKEN_PIPE, _ERROR_OPERATION_ABORTED):
            return "eof", int(transferred.value)
        return "error", 0
    return "done", int(transferred.value)


def _connect_named_pipe_overlapped(
    handle: int, io_event: int, stop_event: int
) -> str:
    """Retorna 'connected', 'stop' ou 'error'."""
    _kernel32.ResetEvent(wintypes.HANDLE(io_event))
    ov = _OVERLAPPED()
    ov.hEvent = wintypes.HANDLE(io_event)

    ctypes.set_last_error(0)
    ok = _kernel32.ConnectNamedPipe(wintypes.HANDLE(handle), ctypes.byref(ov))
    if ok:
        return "connected"
    err = ctypes.get_last_error()
    if err == _ERROR_PIPE_CONNECTED:
        return "connected"
    if err != _ERROR_IO_PENDING:
        return "error"

    handles = (wintypes.HANDLE * 2)(wintypes.HANDLE(stop_event), wintypes.HANDLE(io_event))
    res = int(_kernel32.WaitForMultipleObjects(2, handles, False, 0xFFFFFFFF))
    if res == _WAIT_OBJECT_0:
        _cancel_and_drain_overlapped(handle, ov)
        return "stop"
    if res == _WAIT_OBJECT_0 + 1:
        transferred = wintypes.DWORD(0)
        if _kernel32.GetOverlappedResult(
            wintypes.HANDLE(handle), ctypes.byref(ov), ctypes.byref(transferred), False
        ):
            return "connected"
        return "error"
    _cancel_and_drain_overlapped(handle, ov)
    return "error"


def _read_line_overlapped(
    handle: int,
    limit: int,
    *,
    io_event: int,
    timeout_ms: int,
    stop_event: int | None = None,
) -> tuple[bytes | None, bool]:
    """Lê bytes até '\\n' com deadline e suporte a cancelamento overlapped."""
    buf = bytearray()
    chunk_size = 1024
    raw_buf = ctypes.create_string_buffer(chunk_size)
    deadline = time.perf_counter() + (max(10, int(timeout_ms)) / 1000.0)

    while True:
        remaining_ms = int((deadline - time.perf_counter()) * 1000.0)
        if remaining_ms <= 0:
            return None, False

        _kernel32.ResetEvent(wintypes.HANDLE(io_event))
        ov = _OVERLAPPED()
        ov.hEvent = wintypes.HANDLE(io_event)
        read_count = wintypes.DWORD(0)

        ctypes.set_last_error(0)
        ok = _kernel32.ReadFile(
            wintypes.HANDLE(handle),
            raw_buf,
            chunk_size,
            ctypes.byref(read_count),
            ctypes.byref(ov),
        )
        if ok:
            n = int(read_count.value)
        else:
            err = ctypes.get_last_error()
            if err == _ERROR_BROKEN_PIPE:
                break
            if err != _ERROR_IO_PENDING:
                return None, False
            status, n = _wait_overlapped(
                handle, ov, io_event, remaining_ms, stop_event=stop_event
            )
            if status == "eof":
                break
            if status != "done":
                return None, False

        if n <= 0:
            break
        data = raw_buf.raw[:n]
        nl = data.find(b"\n")
        if nl >= 0:
            buf.extend(data[:nl])
            if len(buf) > limit:
                return None, True
            return bytes(buf), False
        buf.extend(data)
        if len(buf) > limit:
            return None, True

    return (bytes(buf) if buf else None), False


def _write_all_overlapped(
    handle: int,
    payload: bytes,
    *,
    io_event: int,
    timeout_ms: int,
    stop_event: int | None = None,
) -> bool:
    """Escreve todos os bytes com deadline e cancelamento overlapped."""
    total = len(payload)
    sent = 0
    deadline = time.perf_counter() + (max(10, int(timeout_ms)) / 1000.0)

    while sent < total:
        remaining_ms = int((deadline - time.perf_counter()) * 1000.0)
        if remaining_ms <= 0:
            return False

        chunk = payload[sent:]
        _kernel32.ResetEvent(wintypes.HANDLE(io_event))
        ov = _OVERLAPPED()
        ov.hEvent = wintypes.HANDLE(io_event)
        written = wintypes.DWORD(0)

        ctypes.set_last_error(0)
        ok = _kernel32.WriteFile(
            wintypes.HANDLE(handle),
            chunk,
            len(chunk),
            ctypes.byref(written),
            ctypes.byref(ov),
        )
        if ok:
            n = int(written.value)
        else:
            err = ctypes.get_last_error()
            if err != _ERROR_IO_PENDING:
                return False
            status, n = _wait_overlapped(
                handle, ov, io_event, remaining_ms, stop_event=stop_event
            )
            if status != "done":
                return False

        if n <= 0:
            return False
        sent += n
    return True


def _drain_client_close_overlapped(
    handle: int, *, io_event: int, timeout_ms: int = 80, stop_event: int | None = None
) -> None:
    """Aguarda brevemente o cliente ler a resposta/fechar o pipe (substitui FlushFileBuffers)."""
    _kernel32.ResetEvent(wintypes.HANDLE(io_event))
    ov = _OVERLAPPED()
    ov.hEvent = wintypes.HANDLE(io_event)
    probe = ctypes.create_string_buffer(1)
    read_count = wintypes.DWORD(0)
    ctypes.set_last_error(0)
    ok = _kernel32.ReadFile(
        wintypes.HANDLE(handle), probe, 1, ctypes.byref(read_count), ctypes.byref(ov)
    )
    if ok:
        return
    err = ctypes.get_last_error()
    if err != _ERROR_IO_PENDING:
        return
    _wait_overlapped(handle, ov, io_event, timeout_ms, stop_event=stop_event)


def _is_unc_path(raw: str) -> bool:
    text = raw.strip()
    if text.startswith("\\\\") or text.startswith("//"):
        return True
    upper = text.upper()
    return upper.startswith("\\\\?\\UNC\\") or upper.startswith("//?/UNC/")


def _has_valid_macro_suffix(raw: str) -> bool:
    lower = raw.strip().lower()
    return any(lower.endswith(suffix) for suffix in _VALID_MACRO_SUFFIXES)


def _validate_macro_path_field(path_val: object) -> tuple[str | None, str]:
    if path_val is None:
        return None, ""
    if not isinstance(path_val, str):
        return None, "invalid_path"
    if not path_val.strip() or len(path_val) > _MAX_STRING_FIELD_LEN:
        return None, "invalid_path"
    if _is_unc_path(path_val):
        return None, "unc_path_rejected"
    if not _has_valid_macro_suffix(path_val):
        return None, "invalid_extension"
    return path_val, ""


def _validate_ipc_payload(obj: object) -> tuple[dict[str, Any] | None, str]:
    """Valida estritamente um payload JSON IPC antes do despacho."""
    if not isinstance(obj, dict):
        return None, "invalid_payload"

    action = obj.get("action")
    if not isinstance(action, str) or action not in _VALID_PUBLIC_ACTIONS:
        return None, "invalid_action"

    reply_json = obj.get("reply_json")
    if reply_json is not None and not isinstance(reply_json, bool):
        return None, "invalid_reply_json"

    result: dict[str, Any] = {"action": action}

    if action == "activate":
        path_val = obj.get("path")
        if path_val is not None:
            if not isinstance(path_val, str) or len(path_val) > _MAX_STRING_FIELD_LEN:
                return None, "invalid_path"
        result["path"] = path_val
    elif action == "open_file":
        path_val, err = _validate_macro_path_field(obj.get("path"))
        if err:
            return None, err
        result["path"] = path_val
    elif action == "play_macro":
        path_val, err = _validate_macro_path_field(obj.get("path"))
        if err:
            return None, err
        result["path"] = path_val

        repeat_raw = obj.get("repeat", 1)
        if isinstance(repeat_raw, bool) or not isinstance(repeat_raw, int):
            return None, "invalid_repeat"
        if repeat_raw < _MIN_REPEAT or repeat_raw > _MAX_REPEAT:
            return None, "invalid_repeat"
        result["repeat"] = repeat_raw

        speed_raw = obj.get("speed", 1.0)
        if isinstance(speed_raw, bool) or not isinstance(speed_raw, (int, float)):
            return None, "invalid_speed"
        speed_f = float(speed_raw)
        if not math.isfinite(speed_f) or speed_f < _MIN_SPEED or speed_f > _MAX_SPEED:
            return None, "invalid_speed"
        result["speed"] = speed_f
    elif action == "switch_profile":
        profile_raw = obj.get("profile_id")
        if (
            not isinstance(profile_raw, str)
            or not profile_raw.strip()
            or len(profile_raw.strip()) > _MAX_PROFILE_ID_LEN
        ):
            return None, "invalid_profile_id"
        result["profile_id"] = profile_raw.strip()
    elif action == "clicker_control":
        cmd = obj.get("command")
        if not isinstance(cmd, str) or cmd not in _VALID_CLICKER_COMMANDS:
            return None, "invalid_command"
        result["command"] = cmd
    elif action in ("stop_all", "status"):
        pass

    if reply_json is True:
        result["reply_json"] = True

    return result, ""


def _encode_command(
    action: str,
    file_path: str | None = None,
) -> bytes | None:
    if action not in _VALID_PUBLIC_ACTIONS:
        return None
    msg: dict[str, str | None] = {"action": action, "path": file_path}
    encoded = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
    if len(encoded) > MAX_IPC_PAYLOAD_BYTES:
        return None
    return encoded


def _exchange_raw_payload(
    payload: bytes, pipe_name: str, timeout_ms: int, *, reply_limit: int
) -> tuple[bytes | None, bool]:
    wait_ms = max(50, int(timeout_ms))
    deadline = time.perf_counter() + (wait_ms / 1000.0)
    io_event = int(_kernel32.CreateEventW(None, True, False, None) or 0)
    if not _is_valid_handle(io_event):
        return None, False
    try:
        while True:
            ctypes.set_last_error(0)
            handle = _kernel32.CreateFileW(
                pipe_name,
                _GENERIC_READ | _GENERIC_WRITE,
                0,
                None,
                _OPEN_EXISTING,
                _FILE_FLAG_OVERLAPPED,
                None,
            )
            if _is_valid_handle(handle):
                try:
                    rem_write = int((deadline - time.perf_counter()) * 1000.0)
                    if rem_write <= 0:
                        return None, False
                    if not _write_all_overlapped(
                        int(handle), payload, io_event=io_event, timeout_ms=rem_write
                    ):
                        return None, False
                    rem_read = int((deadline - time.perf_counter()) * 1000.0)
                    if rem_read <= 0:
                        return None, False
                    return _read_line_overlapped(
                        int(handle), reply_limit, io_event=io_event, timeout_ms=rem_read
                    )
                finally:
                    _kernel32.CloseHandle(wintypes.HANDLE(handle))

            err = ctypes.get_last_error()
            remaining_ms = int((deadline - time.perf_counter()) * 1000.0)
            if remaining_ms <= 0:
                break
            if err == _ERROR_PIPE_BUSY:
                _kernel32.WaitNamedPipeW(pipe_name, min(remaining_ms, 200))
                continue
            if err == _ERROR_FILE_NOT_FOUND:
                time.sleep(0.015)
                continue
            break
        return None, False
    finally:
        _kernel32.CloseHandle(wintypes.HANDLE(io_event))


def _send_raw_payload(payload: bytes, pipe_name: str, timeout_ms: int) -> bool:
    resp, overflow = _exchange_raw_payload(
        payload, pipe_name, timeout_ms, reply_limit=64
    )
    return (not overflow) and resp is not None and resp.strip() == b"OK"


def send_ipc_command(
    action: str,
    file_path: str | None = None,
    *,
    pipe_name: str | None = None,
    timeout_ms: int = 1500,
) -> bool:
    """Envia um comando JSON UTF-8 à instância principal do Macker via Named Pipe."""
    payload = _encode_command(action, file_path)
    if payload is None:
        return False
    target = pipe_name or get_default_pipe_name()
    return _send_raw_payload(payload, target, timeout_ms)


def send_ipc_request(
    payload: dict[str, Any],
    *,
    pipe_name: str | None = None,
    timeout_ms: int = 1500,
) -> dict[str, Any] | None:
    """Envia requisição JSON UTF-8 e retorna a resposta JSON decodificada como ``dict``."""
    if not isinstance(payload, dict):
        return None
    wire_obj = dict(payload)
    wire_obj.setdefault("reply_json", True)
    try:
        encoded = (
            json.dumps(wire_obj, ensure_ascii=False, separators=(",", ":")) + "\n"
        ).encode("utf-8")
    except (TypeError, ValueError):
        return None
    if len(encoded) > MAX_IPC_PAYLOAD_BYTES:
        return None
    target = pipe_name or get_default_pipe_name()
    resp, overflow = _exchange_raw_payload(
        encoded, target, timeout_ms, reply_limit=MAX_IPC_PAYLOAD_BYTES
    )
    if overflow or not resp:
        return None
    try:
        parsed = json.loads(resp.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


class SingleInstanceIpcServer:
    """Servidor Named Pipe persistente overlapped com desligamento por Win32 Event."""

    def __init__(
        self,
        on_message: Callable[[str, str | None], None] | None = None,
        *,
        on_request: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        pipe_name: str | None = None,
    ) -> None:
        self._on_message = on_message
        self._on_request = on_request
        self._pipe_name = pipe_name or get_default_pipe_name()
        self._stop_event = threading.Event()
        self._stop_win_event: int | None = None
        self._ready_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_ok = False
        self._state_lock = threading.Lock()

    @property
    def pipe_name(self) -> str:
        return self._pipe_name

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        with self._state_lock:
            if self.is_running:
                return True
            self._stop_event.clear()
            self._ready_event.clear()
            self._started_ok = False
            ev = int(_kernel32.CreateEventW(None, True, False, None) or 0)
            if not _is_valid_handle(ev):
                return False
            self._stop_win_event = ev
            thread = threading.Thread(
                target=self._serve_loop,
                args=(ev,),
                name="MackerIpcServer",
                daemon=True,
            )
            self._thread = thread
            thread.start()
        self._ready_event.wait(timeout=1.0)
        return self._started_ok

    def stop(self) -> None:
        with self._state_lock:
            self._stop_event.set()
            win_ev = self._stop_win_event
            thread = self._thread
            if win_ev is not None:
                _kernel32.SetEvent(wintypes.HANDLE(win_ev))
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)
        with self._state_lock:
            if self._thread is thread:
                self._thread = None
            if self._stop_win_event is win_ev and win_ev is not None:
                _kernel32.CloseHandle(wintypes.HANDLE(win_ev))
                self._stop_win_event = None

    def _reply_and_drain(
        self, pipe: int, data: bytes, *, io_event: int, stop_win_event: int
    ) -> None:
        if _write_all_overlapped(
            pipe, data, io_event=io_event, timeout_ms=250, stop_event=stop_win_event
        ):
            _drain_client_close_overlapped(
                pipe, io_event=io_event, timeout_ms=80, stop_event=stop_win_event
            )

    def _serve_loop(self, stop_win_event: int) -> None:
        pipe = _create_pipe_instance(self._pipe_name)
        if pipe is None:
            err = ctypes.get_last_error()
            logger.warning(
                "Falha ao criar Named Pipe IPC (%s): GetLastError=%s",
                self._pipe_name,
                err,
            )
            self._started_ok = False
            self._ready_event.set()
            return

        io_event = int(_kernel32.CreateEventW(None, True, False, None) or 0)
        if not _is_valid_handle(io_event):
            _kernel32.CloseHandle(wintypes.HANDLE(pipe))
            self._started_ok = False
            self._ready_event.set()
            return

        self._started_ok = True
        self._ready_event.set()

        try:
            while not self._stop_event.is_set():
                status = _connect_named_pipe_overlapped(pipe, io_event, stop_win_event)
                if status == "stop":
                    break
                if status != "connected":
                    if self._stop_event.is_set():
                        break
                    continue

                try:
                    if self._stop_event.is_set():
                        break

                    raw, overflow = _read_line_overlapped(
                        pipe,
                        MAX_IPC_PAYLOAD_BYTES,
                        io_event=io_event,
                        timeout_ms=500,
                        stop_event=stop_win_event,
                    )
                    if self._stop_event.is_set():
                        break
                    if overflow or not raw:
                        self._reply_and_drain(
                            pipe, b"ERR\n", io_event=io_event, stop_win_event=stop_win_event
                        )
                        continue

                    try:
                        decoded = json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        self._reply_and_drain(
                            pipe, b"ERR\n", io_event=io_event, stop_win_event=stop_win_event
                        )
                        continue

                    if not isinstance(decoded, dict):
                        self._reply_and_drain(
                            pipe, b"ERR\n", io_event=io_event, stop_win_event=stop_win_event
                        )
                        continue

                    action = decoded.get("action")
                    reply_as_json = (action in _VALID_NEW_ACTIONS) or (
                        decoded.get("reply_json") is True
                    )
                    validated, err_code = _validate_ipc_payload(decoded)
                    if validated is None:
                        if reply_as_json:
                            err_bytes = (
                                json.dumps(
                                    {"ok": False, "error": err_code},
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                )
                                + "\n"
                            ).encode("utf-8")
                            self._reply_and_drain(
                                pipe,
                                err_bytes,
                                io_event=io_event,
                                stop_win_event=stop_win_event,
                            )
                        else:
                            self._reply_and_drain(
                                pipe,
                                b"ERR\n",
                                io_event=io_event,
                                stop_win_event=stop_win_event,
                            )
                        continue

                    if not reply_as_json:
                        self._reply_and_drain(
                            pipe,
                            b"OK\n",
                            io_event=io_event,
                            stop_win_event=stop_win_event,
                        )
                        try:
                            if self._on_message is not None:
                                self._on_message(
                                    validated["action"], validated.get("path")
                                )
                            elif self._on_request is not None:
                                self._on_request(validated)
                        except Exception:
                            logger.exception(
                                "Erro ao processar comando IPC '%s'",
                                validated["action"],
                            )
                        continue

                    if self._on_request is not None:
                        try:
                            resp_obj = self._on_request(validated)
                            if not isinstance(resp_obj, dict):
                                resp_obj = {"ok": True}
                        except Exception:
                            logger.exception(
                                "Erro ao processar requisição IPC '%s'",
                                validated["action"],
                            )
                            resp_obj = {"ok": False, "error": "handler_error"}
                    elif self._on_message is not None:
                        try:
                            self._on_message(
                                validated["action"], validated.get("path")
                            )
                            resp_obj = {"ok": True}
                        except Exception:
                            logger.exception(
                                "Erro ao processar comando IPC '%s'",
                                validated["action"],
                            )
                            resp_obj = {"ok": False, "error": "handler_error"}
                    else:
                        resp_obj = {"ok": True}

                    resp_bytes = (
                        json.dumps(
                            resp_obj,
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )
                        + "\n"
                    ).encode("utf-8")
                    if len(resp_bytes) > MAX_IPC_PAYLOAD_BYTES:
                        resp_bytes = b'{"ok":false,"error":"response_too_large"}\n'
                    self._reply_and_drain(
                        pipe,
                        resp_bytes,
                        io_event=io_event,
                        stop_win_event=stop_win_event,
                    )
                finally:
                    _kernel32.DisconnectNamedPipe(wintypes.HANDLE(pipe))
        finally:
            _kernel32.CloseHandle(wintypes.HANDLE(io_event))
            _kernel32.CloseHandle(wintypes.HANDLE(pipe))
