"""Inspeção passiva de janelas Win32 (Foco Seguro), Dark Titlebar e AppUserModelID."""

from __future__ import annotations

import ctypes
import os
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from macker.models import TargetWindowConfig

from .win32_types import kernel32, shell32, user32

TargetWindowStatus = Literal["any", "focused", "unfocused", "minimized", "closed"]

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DWMWA_CLOAKED = 14
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY = 19
GW_OWNER = 4
SW_RESTORE = 9

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL

user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL

user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL

user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL

user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL

user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL

user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL

user32.AttachThreadInput.argtypes = [
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.BOOL,
]
user32.AttachThreadInput.restype = wintypes.BOOL

user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND

user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int

user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int

user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND

user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND,
    ctypes.POINTER(wintypes.DWORD),
]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE

kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

dwmapi: ctypes.WinDLL | None = None
try:
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
    dwmapi.DwmSetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
except OSError:
    dwmapi = None


@dataclass(frozen=True, slots=True)
class WindowInfo:
    """Metadados públicos de uma janela visível do Windows."""

    hwnd: int
    title: str
    process_name: str
    pid: int

    def display_label(self) -> str:
        if self.process_name:
            return f"{self.title} ({self.process_name})"
        return self.title


def _get_process_name(pid: int) -> str:
    if pid <= 0:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(512)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name
    finally:
        kernel32.CloseHandle(handle)
    return ""


def _get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value.strip()


def _get_window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def is_window_valid(hwnd: int) -> bool:
    return bool(hwnd and user32.IsWindow(int(hwnd)))


def is_window_minimized(hwnd: int) -> bool:
    """Retorna True se a janela estiver minimizada (IsIconic != 0)."""
    return bool(hwnd and user32.IsIconic(int(hwnd)))


def is_window_cloaked(hwnd: int) -> bool:
    """Retorna True se a janela estiver oculta (cloaked) pelo DWM (ex.: apps UWP suspensos)."""
    if dwmapi is None or not hwnd:
        return False
    cloaked = wintypes.DWORD(0)
    try:
        hr = dwmapi.DwmGetWindowAttribute(
            int(hwnd),
            DWMWA_CLOAKED,
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
    except (AttributeError, OSError):
        return False
    return hr == 0 and int(cloaked.value) != 0


def get_process_name_for_hwnd(hwnd: int) -> str:
    if not hwnd:
        return ""
    pid = _get_window_pid(int(hwnd))
    return _get_process_name(pid) if pid > 0 else ""


def get_owner_hwnd(hwnd: int) -> int:
    if not hwnd:
        return 0
    return int(user32.GetWindow(int(hwnd), GW_OWNER) or 0)


def _title_matches(target_title: str, candidate_title: str) -> bool:
    t = target_title.strip().lower()
    c = candidate_title.strip().lower()
    if not t or not c:
        return False
    return t == c or t in c


def list_visible_windows(*, exclude_pid: int | None = None) -> list[WindowInfo]:
    """Lista janelas top-level visíveis com título, ordenadas alfabeticamente."""
    results: list[WindowInfo] = []
    skip_pid = os.getpid() if exclude_pid is None else exclude_pid

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        if is_window_cloaked(hwnd):
            return True
        # Ignora janelas auxiliares pertencentes a outra janela
        if user32.GetWindow(hwnd, GW_OWNER):
            return True
        title = _get_window_title(hwnd)
        if not title:
            return True
        pid = _get_window_pid(hwnd)
        if skip_pid and pid == skip_pid:
            return True
        proc = _get_process_name(pid)
        results.append(WindowInfo(hwnd=int(hwnd), title=title, process_name=proc, pid=pid))
        return True

    enum_cb = WNDENUMPROC(_callback)
    user32.EnumWindows(enum_cb, 0)
    results.sort(key=lambda w: (w.title.lower(), w.process_name.lower()))
    return results


def get_foreground_window_info() -> WindowInfo | None:
    """Retorna informações da janela atualmente em foco no Windows."""
    hwnd = int(user32.GetForegroundWindow() or 0)
    if hwnd <= 0:
        return None
    title = _get_window_title(hwnd)
    pid = _get_window_pid(hwnd)
    proc = _get_process_name(pid)
    return WindowInfo(hwnd=hwnd, title=title, process_name=proc, pid=pid)


def _is_owned_by(
    fg_hwnd: int,
    target_hwnd: int,
    owner_hwnd_fn,
    *,
    max_depth: int = 8,
) -> bool:
    current = int(fg_hwnd or 0)
    visited: set[int] = {current}
    for _ in range(max_depth):
        owner = int(owner_hwnd_fn(current) or 0)
        if owner <= 0:
            return False
        if owner == target_hwnd:
            return True
        if owner in visited:
            return False
        visited.add(owner)
        current = owner
    return False


def matches_target_window(
    target: TargetWindowConfig,
    fg: WindowInfo | None,
    *,
    hwnd_exists_fn=is_window_valid,
    hwnd_process_fn=None,
    owner_hwnd_fn=get_owner_hwnd,
    hwnd_visible_fn=None,
) -> bool:
    """Verifica passivamente se a janela em foco corresponde ao alvo configurado."""
    if not target.is_window_targeted:
        return True
    if fg is None:
        return False

    target_proc = target.process_name.strip().lower()
    target_title = target.window_title.strip().lower()

    # Se target.hwnd ainda existir no Windows, valida também o dono do HWND contra reciclagem
    if target.hwnd > 0 and hwnd_exists_fn(target.hwnd):
        if fg.hwnd == target.hwnd:
            if not target_proc:
                return True
            return fg.process_name.strip().lower() == target_proc

        if hwnd_process_fn is not None:
            hwnd_proc = str(hwnd_process_fn(target.hwnd) or "").strip().lower()
        elif hwnd_exists_fn is is_window_valid:
            hwnd_proc = get_process_name_for_hwnd(target.hwnd).strip().lower()
        else:
            hwnd_proc = target_proc

        if hwnd_visible_fn is not None:
            target_visible = bool(hwnd_visible_fn(target.hwnd))
        elif hwnd_exists_fn is is_window_valid:
            target_visible = bool(user32.IsWindowVisible(int(target.hwnd))) and not is_window_cloaked(
                int(target.hwnd)
            )
        else:
            target_visible = True

        hwnd_still_belongs = (not target_proc) or (hwnd_proc == target_proc)
        if hwnd_still_belongs:
            if _is_owned_by(fg.hwnd, target.hwnd, owner_hwnd_fn):
                return True
            if target_visible:
                return False

    # Fallback quando o app foi reiniciado, HWND foi reciclado ou está oculto/cloaked
    fg_proc = fg.process_name.strip().lower()
    fg_title = fg.title.strip().lower()
    if target_proc:
        if fg_proc != target_proc:
            return False
        if target_title:
            return _title_matches(target_title, fg_title)
        return True

    if target_title:
        return _title_matches(target_title, fg_title)

    return False


def find_target_hwnd(target: TargetWindowConfig) -> int:
    """Localiza o HWND atual da janela alvo (exato ou por processo/título)."""
    if not target.is_window_targeted:
        return 0

    target_proc = target.process_name.strip().lower()
    target_title = target.window_title.strip().lower()

    if (
        target.hwnd > 0
        and is_window_valid(target.hwnd)
        and bool(user32.IsWindowVisible(target.hwnd))
        and not is_window_cloaked(target.hwnd)
    ):
        if not target_proc:
            return target.hwnd
        hwnd_proc = get_process_name_for_hwnd(target.hwnd).strip().lower()
        if hwnd_proc == target_proc:
            return target.hwnd

    for win in list_visible_windows():
        win_proc = win.process_name.strip().lower()
        win_title = win.title.strip().lower()
        if target_proc:
            if win_proc != target_proc:
                continue
            if not target_title or _title_matches(target_title, win_title):
                return win.hwnd
        elif target_title and _title_matches(target_title, win_title):
            return win.hwnd
    return 0


def inspect_target_window_status(
    target: TargetWindowConfig,
    fg: WindowInfo | None,
    *,
    hwnd_exists_fn: Callable[[int], bool] = is_window_valid,
    hwnd_minimized_fn: Callable[[int], bool] = is_window_minimized,
    hwnd_process_fn: Callable[[int], str] | None = None,
    find_hwnd_fn: Callable[[TargetWindowConfig], int] = find_target_hwnd,
    owner_hwnd_fn: Callable[[int], int] = get_owner_hwnd,
    hwnd_visible_fn: Callable[[int], bool] | None = None,
) -> TargetWindowStatus:
    """Classifica o alvo como any, focused, unfocused, minimized ou closed."""
    if not target.is_window_targeted:
        return "any"

    target_proc = target.process_name.strip().lower()

    def _hwnd_matches_process(hwnd: int) -> bool:
        if hwnd_process_fn is not None:
            hwnd_proc = str(hwnd_process_fn(hwnd) or "").strip().lower()
        elif hwnd_exists_fn is is_window_valid:
            hwnd_proc = get_process_name_for_hwnd(hwnd).strip().lower()
        else:
            hwnd_proc = target_proc
        return (not target_proc) or (hwnd_proc == target_proc)

    if matches_target_window(
        target,
        fg,
        hwnd_exists_fn=hwnd_exists_fn,
        hwnd_process_fn=hwnd_process_fn,
        owner_hwnd_fn=owner_hwnd_fn,
        hwnd_visible_fn=hwnd_visible_fn,
    ):
        resolved_hwnd = 0
        if (
            target.hwnd > 0
            and hwnd_exists_fn(target.hwnd)
            and _hwnd_matches_process(target.hwnd)
        ):
            resolved_hwnd = target.hwnd
        elif fg is not None:
            resolved_hwnd = fg.hwnd
        if resolved_hwnd > 0 and hwnd_minimized_fn(resolved_hwnd):
            return "minimized"
        return "focused"

    if (
        target.hwnd > 0
        and hwnd_exists_fn(target.hwnd)
        and _hwnd_matches_process(target.hwnd)
    ):
        return "minimized" if hwnd_minimized_fn(target.hwnd) else "unfocused"

    alt_hwnd = int(find_hwnd_fn(target) or 0)
    if alt_hwnd > 0:
        return "minimized" if hwnd_minimized_fn(alt_hwnd) else "unfocused"

    return "closed"


def focus_target_window(target: TargetWindowConfig) -> bool:
    """Traz a janela alvo (ex.: Roblox) para primeiro plano ao iniciar pelo PiP."""
    hwnd = find_target_hwnd(target)
    if hwnd <= 0:
        return False
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.BringWindowToTop(hwnd)
        if user32.SetForegroundWindow(hwnd):
            return True

        fg_hwnd = int(user32.GetForegroundWindow() or 0)
        ref_hwnd = fg_hwnd if fg_hwnd > 0 else hwnd
        ref_tid = int(user32.GetWindowThreadProcessId(ref_hwnd, None) or 0)
        cur_tid = int(kernel32.GetCurrentThreadId() or 0)
        if cur_tid > 0 and ref_tid > 0 and cur_tid != ref_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, ref_tid, True))
            try:
                user32.BringWindowToTop(hwnd)
                return bool(user32.SetForegroundWindow(hwnd))
            finally:
                if attached:
                    user32.AttachThreadInput(cur_tid, ref_tid, False)
        return False
    except OSError:
        return False


def is_point_in_pid(x: int, y: int, pid: int) -> bool:
    """Retorna True se o ponto (x, y) da tela pertencer a uma janela do processo `pid`."""
    if pid <= 0:
        return False
    pt = wintypes.POINT(int(x), int(y))
    hwnd = int(user32.WindowFromPoint(pt) or 0)
    if hwnd <= 0:
        return False
    return _get_window_pid(hwnd) == pid


def apply_titlebar_theme(hwnd: int, *, dark: bool) -> None:
    """Sincroniza a barra de título nativa do Windows 10/11 com o tema escuro/claro."""
    if dwmapi is None or not hwnd:
        return
    value = wintypes.BOOL(1 if dark else 0)
    for attr in (DWMWA_USE_IMMERSIVE_DARK_MODE, DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY):
        try:
            hr = dwmapi.DwmSetWindowAttribute(
                int(hwnd), attr, ctypes.byref(value), ctypes.sizeof(value)
            )
            if hr == 0:
                return
        except OSError:
            continue


def set_app_user_model_id(app_id: str = "Macker.App.2.0") -> None:
    """Define o AppUserModelID para agrupar corretamente ícone na barra de tarefas."""
    try:
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
        shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except (AttributeError, OSError):
        pass
