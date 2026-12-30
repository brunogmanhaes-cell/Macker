"""Estruturas, constantes e utilitários Win32 seguros para Windows 64 bits."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from ctypes import wintypes

# Tipos de ponteiro compatíveis com 32 e 64 bits
ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t

# Assinatura exclusiva gravada em dwExtraInfo para prevenir loops infinitos
MACKER_EXTRA_INFO = 0x4D41434B  # "MACK" em ASCII

# Hook IDs
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14

# Mensagens de teclado
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

# Mensagens de mouse
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C

# Mensagens de controle da thread
WM_QUIT = 0x0012
WM_USER = 0x0400
PM_NOREMOVE = 0x0000

# Códigos de erro Win32
ERROR_ACCESS_DENIED = 5

# Flags dos hooks de baixo nível
LLKHF_EXTENDED = 0x0001
LLKHF_LOWER_IL_INJECTED = 0x0002
LLKHF_INJECTED = 0x0010
LLKHF_UP = 0x0080

LLMHF_INJECTED = 0x0001
LLMHF_LOWER_IL_INJECTED = 0x0002

# SendInput types e flags
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

XBUTTON1 = 0x0001
XBUTTON2 = 0x0002

# Virtual-Key codes para botões laterais do mouse (gatilhos Hold-to-Run / Hotkeys)
VK_XBUTTON1 = 0x05
VK_XBUTTON2 = 0x06

# Métricas do Virtual Desktop (suporte a múltiplos monitores)
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

# MapVirtualKey
MAPVK_VK_TO_VSC = 0

# DPI Awareness v2
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", INPUT_UNION),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

# DLLs Win32 com assinaturas tipadas
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

user32.SetWindowsHookExW.argtypes = [
    ctypes.c_int,
    HOOKPROC,
    wintypes.HINSTANCE,
    wintypes.DWORD,
]
user32.SetWindowsHookExW.restype = wintypes.HHOOK

user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL

user32.CallNextHookEx.argtypes = [
    wintypes.HHOOK,
    ctypes.c_int,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.CallNextHookEx.restype = LRESULT

user32.GetMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
]
user32.GetMessageW.restype = wintypes.BOOL

user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
    wintypes.UINT,
]
user32.PeekMessageW.restype = wintypes.BOOL

user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.TranslateMessage.restype = wintypes.BOOL

user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT

user32.PostThreadMessageW.argtypes = [
    wintypes.DWORD,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
]
user32.PostThreadMessageW.restype = wintypes.BOOL

user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT

user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int

user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL

user32.ClipCursor.argtypes = [ctypes.POINTER(wintypes.RECT)]
user32.ClipCursor.restype = wintypes.BOOL

user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT

user32.GetKeyNameTextW.argtypes = [wintypes.LONG, wintypes.LPWSTR, ctypes.c_int]
user32.GetKeyNameTextW.restype = ctypes.c_int

user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short

kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

winmm.timeBeginPeriod.argtypes = [wintypes.UINT]
winmm.timeBeginPeriod.restype = wintypes.UINT

winmm.timeEndPeriod.argtypes = [wintypes.UINT]
winmm.timeEndPeriod.restype = wintypes.UINT

shell32.IsUserAnAdmin.argtypes = []
shell32.IsUserAnAdmin.restype = wintypes.BOOL

shell32.ShellExecuteW.argtypes = [
    wintypes.HWND,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    ctypes.c_int,
]
shell32.ShellExecuteW.restype = ctypes.c_ssize_t

from macker.models.key_names import (
    ALT_VKS as _MODEL_ALT_VKS,
    CTRL_VKS as _MODEL_CTRL_VKS,
    MODIFIER_VKS as _MODEL_MODIFIER_VKS,
    SHIFT_VKS as _MODEL_SHIFT_VKS,
    VK_NAMES,
)

ALTGR_SYNTHETIC_LCTRL_SCANCODE = 0x21D


def is_vk_physically_down(vk_code: int) -> bool:
    """Consulta o estado físico atual da tecla via GetAsyncKeyState."""
    return bool(int(user32.GetAsyncKeyState(int(vk_code))) & 0x8000)

# Teclas que exigem KEYEVENTF_EXTENDEDKEY ao enviar Scan Code
EXTENDED_VKS: set[int] = {
    0x21,  # PageUp
    0x22,  # PageDown
    0x23,  # End
    0x24,  # Home
    0x25,  # Left
    0x26,  # Up
    0x27,  # Right
    0x28,  # Down
    0x2C,  # PrintScreen
    0x2D,  # Insert
    0x2E,  # Delete
    0x5B,  # LWin
    0x5C,  # RWin
    0x5D,  # Apps
    0x6F,  # Num/
    0x90,  # NumLock
    0xA3,  # RCtrl
    0xA5,  # RAlt
}

# Grupos de teclas modificadoras (reexportados do módulo puro)
CTRL_VKS: set[int] = set(_MODEL_CTRL_VKS)
SHIFT_VKS: set[int] = set(_MODEL_SHIFT_VKS)
ALT_VKS: set[int] = set(_MODEL_ALT_VKS)
MODIFIER_VKS: set[int] = set(_MODEL_MODIFIER_VKS)


def is_modifier_vk(vk_code: int) -> bool:
    """Retorna True se o Virtual Key for Ctrl, Shift ou Alt."""
    return int(vk_code) in MODIFIER_VKS


def vk_to_scan_code(vk_code: int) -> int:
    """Converte um Virtual Key code em Hardware Scan Code."""
    return int(user32.MapVirtualKeyW(int(vk_code), MAPVK_VK_TO_VSC))


def is_extended_vk(vk_code: int) -> bool:
    """Indica se o Virtual Key costuma ser uma tecla estendida."""
    return int(vk_code) in EXTENDED_VKS


def get_key_name(vk_code: int, scan_code: int = 0, extended: bool = False) -> str:
    """Retorna um nome legível para uma tecla Win32."""
    from macker.models.key_names import get_static_key_name

    vk = int(vk_code)
    if vk == 0x0D:
        return get_static_key_name(vk, extended=extended) or "Enter"
    if vk in VK_NAMES:
        return VK_NAMES[vk]

    sc = int(scan_code) or vk_to_scan_code(vk)
    if sc:
        lparam = (sc << 16) | ((1 << 24) if extended else 0)
        buf = ctypes.create_unicode_buffer(64)
        length = user32.GetKeyNameTextW(lparam, buf, len(buf))
        if length > 0 and buf.value.strip():
            return buf.value.strip()

    return f"VK_{vk:#04x}"


def get_cursor_pos() -> tuple[int, int]:
    """Obtém a posição atual do cursor em pixels físicos do Virtual Desktop."""
    pt = wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return 0, 0


def enable_dpi_awareness() -> None:
    """Ativa Per-Monitor DPI Awareness v2 para evitar deslocamento de coordenadas."""
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        if user32.SetProcessDpiAwarenessContext(
            DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        ):
            return
    except (AttributeError, OSError):
        pass

    try:
        user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


def is_running_as_admin() -> bool:
    """Retorna True se o processo atual estiver elevado (UAC / Administrador)."""
    try:
        return bool(shell32.IsUserAnAdmin())
    except OSError:
        return False


def restart_as_admin(extra_args: tuple[str, ...] = ()) -> bool:
    """Relança o Macker solicitando elevação UAC sem propagar arquivos posicionais antigos."""
    cleaned_args: list[str] = []
    for raw_arg in extra_args:
        arg = str(raw_arg)
        if arg and arg not in cleaned_args:
            cleaned_args.append(arg)

    from macker.core.app_paths import is_frozen_app

    if is_frozen_app():
        executable = sys.executable
        params = subprocess.list2cmdline(cleaned_args)
        work_dir = os.path.dirname(os.path.abspath(sys.executable)) or os.getcwd()
    else:
        executable = sys.executable
        params = subprocess.list2cmdline(["-m", "macker.main", *cleaned_args])
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
        work_dir = repo_root if os.path.isdir(os.path.join(repo_root, "src", "macker")) else os.getcwd()

    result = shell32.ShellExecuteW(None, "runas", executable, params, work_dir, 1)
    return int(result or 0) > 32
