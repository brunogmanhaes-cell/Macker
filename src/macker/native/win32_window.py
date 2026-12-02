"""Inspeção passiva de janelas Win32 (Foco Seguro), Dark Titlebar e AppUserModelID."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from macker.models import TargetWindowConfig

from .win32_types import kernel32, shell32, user32

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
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

try:
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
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


def list_visible_windows(*, exclude_pid: int | None = None) -> list[WindowInfo]:
    """Lista janelas top-level visíveis com título, ordenadas alfabeticamente."""
    results: list[WindowInfo] = []
    skip_pid = os.getpid() if exclude_pid is None else exclude_pid

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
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


def matches_target_window(
    target: TargetWindowConfig,
    fg: WindowInfo | None,
    *,
    hwnd_exists_fn=is_window_valid,
) -> bool:
    """Verifica passivamente se a janela em foco corresponde ao alvo configurado."""
    if not target.is_window_targeted:
        return True
    if fg is None:
        return False

    # Se o HWND selecionado ainda existir no Windows, exige correspondência exata
    if target.hwnd > 0 and hwnd_exists_fn(target.hwnd):
        return fg.hwnd == target.hwnd

    # Fallback quando o jogo/app foi reiniciado (novo HWND com mesmo executável)
    if target.process_name and fg.process_name:
        if fg.process_name.lower() == target.process_name.lower():
            return True

    if target.window_title and fg.title:
        return fg.title.lower() == target.window_title.lower()

    return False


def find_target_hwnd(target: TargetWindowConfig) -> int:
    """Localiza o HWND atual da janela alvo (exato ou por processo/título)."""
    if not target.is_window_targeted:
        return 0
    if target.hwnd > 0 and is_window_valid(target.hwnd):
        return target.hwnd

    for win in list_visible_windows():
        if (
            target.process_name
            and win.process_name
            and win.process_name.lower() == target.process_name.lower()
        ):
            return win.hwnd
        if (
            target.window_title
            and win.title
            and win.title.lower() == target.window_title.lower()
        ):
            return win.hwnd
    return 0


def focus_target_window(target: TargetWindowConfig) -> bool:
    """Traz a janela alvo (ex.: Roblox) para primeiro plano ao iniciar pelo PiP."""
    hwnd = find_target_hwnd(target)
    if hwnd <= 0:
        return False
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.BringWindowToTop(hwnd)
        return bool(user32.SetForegroundWindow(hwnd))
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
