"""IPC de instância única via Win32 Named Pipe (JSON UTF-8, sem QtNetwork e compatível com UAC)."""

from __future__ import annotations

import ctypes
import hashlib
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from ctypes import wintypes

logger = logging.getLogger(__name__)

MAX_IPC_PAYLOAD_BYTES = 16_384
_VALID_PUBLIC_ACTIONS = frozenset({"activate", "open_file"})
_SHUTDOWN_ACTION = "__shutdown__"

# SDDL de sessão local com Mandatory Integrity Label Medium (permite Explorer -> Admin/UAC)
IPC_PIPE_SDDL_WITH_IL = (
    "D:(A;;GRGW;;;SY)(A;;GRGW;;;BA)(A;;GRGW;;;IU)(A;;GRGW;;;OW)S:(ML;;NW;;;ME)"
)

_SDDL_REVISION_1 = 1
_PIPE_ACCESS_DUPLEX = 0x00000003
_PIPE_TYPE_BYTE = 0x00000000
_PIPE_READMODE_BYTE = 0x00000000
_PIPE_WAIT = 0x00000000
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
_PIPE_UNLIMITED_INSTANCES = 4

_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_OPEN_EXISTING = 3
_ERROR_FILE_NOT_FOUND = 2
_ERROR_PIPE_BUSY = 231
_ERROR_PIPE_CONNECTED = 535
_ERROR_BROKEN_PIPE = 109
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)


class _SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


_advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.POINTER(wintypes.ULONG),
]
_advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL

_kernel32.LocalFree.argtypes = [ctypes.c_void_p]
_kernel32.LocalFree.restype = ctypes.c_void_p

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

_kernel32.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
_kernel32.ConnectNamedPipe.restype = wintypes.BOOL

_kernel32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
_kernel32.DisconnectNamedPipe.restype = wintypes.BOOL

_kernel32.FlushFileBuffers.argtypes = [wintypes.HANDLE]
_kernel32.FlushFileBuffers.restype = wintypes.BOOL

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
    ctypes.c_void_p,
]
_kernel32.ReadFile.restype = wintypes.BOOL

_kernel32.WriteFile.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]
_kernel32.WriteFile.restype = wintypes.BOOL

_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


def get_default_pipe_name() -> str:
    """Nome determinístico de Named Pipe isolado por usuário local do Windows."""
    user = os.environ.get("USERNAME") or os.environ.get("USER") or "default"
    digest = hashlib.sha256(user.lower().encode("utf-8")).hexdigest()[:12]
    return rf"\\.\pipe\MackerSingleInstancePipe_{digest}"


def _is_valid_handle(handle: int | None) -> bool:
    return handle is not None and handle != 0 and int(handle) != _INVALID_HANDLE_VALUE


def _create_pipe_instance(pipe_name: str) -> int | None:
    """Cria uma instância do Named Pipe tentando SDDL com label de integridade média."""
    pipe_mode = (
        _PIPE_TYPE_BYTE
        | _PIPE_READMODE_BYTE
        | _PIPE_WAIT
        | _PIPE_REJECT_REMOTE_CLIENTS
    )
    for sddl in (IPC_PIPE_SDDL_WITH_IL, None):
        sd = ctypes.c_void_p()
        sa_ptr = None
        try:
            if sddl is not None:
                ok = _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                    sddl, _SDDL_REVISION_1, ctypes.byref(sd), None
                )
                if not ok or not sd.value:
                    continue
                sa = _SECURITY_ATTRIBUTES(ctypes.sizeof(_SECURITY_ATTRIBUTES), sd.value, False)
                sa_ptr = ctypes.byref(sa)

            ctypes.set_last_error(0)
            handle = _kernel32.CreateNamedPipeW(
                pipe_name,
                _PIPE_ACCESS_DUPLEX,
                pipe_mode,
                _PIPE_UNLIMITED_INSTANCES,
                MAX_IPC_PAYLOAD_BYTES,
                MAX_IPC_PAYLOAD_BYTES,
                1000,
                sa_ptr,
            )
            if _is_valid_handle(handle):
                return int(handle)
        finally:
            if sd.value:
                _kernel32.LocalFree(sd)
    return None


def _read_line_limited(handle: int, limit: int) -> tuple[bytes | None, bool]:
    """Lê bytes até '\\n' respeitando `limit`. Retorna (dados, overflow)."""
    buf = bytearray()
    chunk_size = 1024
    raw_buf = ctypes.create_string_buffer(chunk_size)
    read_count = wintypes.DWORD(0)

    while True:
        ok = _kernel32.ReadFile(
            wintypes.HANDLE(handle),
            raw_buf,
            chunk_size,
            ctypes.byref(read_count),
            None,
        )
        if not ok:
            err = ctypes.get_last_error()
            if err == _ERROR_BROKEN_PIPE:
                break
            return None, False
        n = int(read_count.value)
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


def _write_all(handle: int, payload: bytes) -> bool:
    written = wintypes.DWORD(0)
    ok = _kernel32.WriteFile(
        wintypes.HANDLE(handle),
        payload,
        len(payload),
        ctypes.byref(written),
        None,
    )
    return bool(ok) and int(written.value) == len(payload)


def _encode_command(
    action: str,
    file_path: str | None = None,
    *,
    allow_internal: bool = False,
) -> bytes | None:
    if not allow_internal and action not in _VALID_PUBLIC_ACTIONS:
        return None
    msg: dict[str, str | None] = {"action": action, "path": file_path}
    encoded = (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")
    if len(encoded) > MAX_IPC_PAYLOAD_BYTES:
        return None
    return encoded


def _send_raw_payload(payload: bytes, pipe_name: str, timeout_ms: int) -> bool:
    wait_ms = max(50, int(timeout_ms))
    deadline = time.perf_counter() + (wait_ms / 1000.0)
    while True:
        ctypes.set_last_error(0)
        handle = _kernel32.CreateFileW(
            pipe_name,
            _GENERIC_READ | _GENERIC_WRITE,
            0,
            None,
            _OPEN_EXISTING,
            0,
            None,
        )
        if _is_valid_handle(handle):
            try:
                if not _write_all(int(handle), payload):
                    return False
                resp, overflow = _read_line_limited(int(handle), 64)
                return (not overflow) and resp is not None and resp.strip() == b"OK"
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
    return False


def send_ipc_command(
    action: str,
    file_path: str | None = None,
    *,
    pipe_name: str | None = None,
    timeout_ms: int = 1500,
) -> bool:
    """Envia um comando JSON UTF-8 à instância principal do Macker via Named Pipe."""
    payload = _encode_command(action, file_path, allow_internal=False)
    if payload is None:
        return False
    target = pipe_name or get_default_pipe_name()
    return _send_raw_payload(payload, target, timeout_ms)


class SingleInstanceIpcServer:
    """Servidor Named Pipe leve para receber comandos de instância secundária / shell."""

    def __init__(
        self,
        on_message: Callable[[str, str | None], None],
        *,
        pipe_name: str | None = None,
    ) -> None:
        self._on_message = on_message
        self._pipe_name = pipe_name or get_default_pipe_name()
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_ok = False

    @property
    def pipe_name(self) -> str:
        return self._pipe_name

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.is_running:
            return True
        self._stop_event.clear()
        self._ready_event.clear()
        self._started_ok = False
        self._thread = threading.Thread(
            target=self._serve_loop,
            name="MackerIpcServer",
            daemon=True,
        )
        self._thread.start()
        self._ready_event.wait(timeout=1.0)
        return self._started_ok

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            ping = _encode_command(_SHUTDOWN_ACTION, None, allow_internal=True)
            if ping is not None:
                _send_raw_payload(ping, self._pipe_name, timeout_ms=250)
            thread.join(timeout=1.0)
        self._thread = None

    def _serve_loop(self) -> None:
        first_iteration = True
        while not self._stop_event.is_set():
            pipe = _create_pipe_instance(self._pipe_name)
            if pipe is None:
                err = ctypes.get_last_error()
                logger.warning("Falha ao criar Named Pipe IPC (%s): GetLastError=%s", self._pipe_name, err)
                if first_iteration:
                    self._started_ok = False
                    self._ready_event.set()
                break

            if first_iteration:
                self._started_ok = True
                self._ready_event.set()
                first_iteration = False

            try:
                ctypes.set_last_error(0)
                connected = _kernel32.ConnectNamedPipe(wintypes.HANDLE(pipe), None)
                if not connected and ctypes.get_last_error() != _ERROR_PIPE_CONNECTED:
                    continue

                if self._stop_event.is_set():
                    _write_all(pipe, b"OK\n")
                    _kernel32.FlushFileBuffers(wintypes.HANDLE(pipe))
                    break

                raw, overflow = _read_line_limited(pipe, MAX_IPC_PAYLOAD_BYTES)
                if overflow or not raw:
                    _write_all(pipe, b"ERR\n")
                    _kernel32.FlushFileBuffers(wintypes.HANDLE(pipe))
                    continue

                try:
                    decoded = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    _write_all(pipe, b"ERR\n")
                    _kernel32.FlushFileBuffers(wintypes.HANDLE(pipe))
                    continue

                if not isinstance(decoded, dict):
                    _write_all(pipe, b"ERR\n")
                    _kernel32.FlushFileBuffers(wintypes.HANDLE(pipe))
                    continue

                action = decoded.get("action")
                path_val = decoded.get("path")
                if action == _SHUTDOWN_ACTION:
                    _write_all(pipe, b"OK\n")
                    _kernel32.FlushFileBuffers(wintypes.HANDLE(pipe))
                    break

                if action not in _VALID_PUBLIC_ACTIONS or (
                    path_val is not None and not isinstance(path_val, str)
                ):
                    _write_all(pipe, b"ERR\n")
                    _kernel32.FlushFileBuffers(wintypes.HANDLE(pipe))
                    continue

                _write_all(pipe, b"OK\n")
                _kernel32.FlushFileBuffers(wintypes.HANDLE(pipe))

                try:
                    self._on_message(action, path_val)
                except Exception:
                    logger.exception("Erro ao processar comando IPC '%s'", action)
            finally:
                _kernel32.DisconnectNamedPipe(wintypes.HANDLE(pipe))
                _kernel32.CloseHandle(wintypes.HANDLE(pipe))
