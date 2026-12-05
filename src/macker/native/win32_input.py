"""Simulação de entradas de teclado e mouse via Win32 SendInput."""

from __future__ import annotations

import ctypes
from typing import Protocol

from .win32_types import (
    INPUT,
    INPUT_KEYBOARD,
    INPUT_MOUSE,
    KEYBDINPUT,
    KEYEVENTF_EXTENDEDKEY,
    KEYEVENTF_KEYUP,
    KEYEVENTF_SCANCODE,
    MACKER_EXTRA_INFO,
    MOUSEEVENTF_ABSOLUTE,
    MOUSEEVENTF_LEFTDOWN,
    MOUSEEVENTF_LEFTUP,
    MOUSEEVENTF_MIDDLEDOWN,
    MOUSEEVENTF_MIDDLEUP,
    MOUSEEVENTF_MOVE,
    MOUSEEVENTF_RIGHTDOWN,
    MOUSEEVENTF_RIGHTUP,
    MOUSEEVENTF_VIRTUALDESK,
    MOUSEEVENTF_WHEEL,
    MOUSEEVENTF_XDOWN,
    MOUSEEVENTF_XUP,
    MOUSEINPUT,
    SM_CXVIRTUALSCREEN,
    SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN,
    SM_YVIRTUALSCREEN,
    XBUTTON1,
    XBUTTON2,
    user32,
    vk_to_scan_code,
)


class InputBackend(Protocol):
    """Protocolo de simulação de entrada para desacoplar Core e testes."""

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None: ...

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None: ...

    def mouse_move(self, x: int, y: int) -> None: ...

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None: ...

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None: ...

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None: ...


_BUTTON_DOWN_MAP: dict[str, tuple[int, int]] = {
    "left": (MOUSEEVENTF_LEFTDOWN, 0),
    "right": (MOUSEEVENTF_RIGHTDOWN, 0),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, 0),
    "x1": (MOUSEEVENTF_XDOWN, XBUTTON1),
    "x2": (MOUSEEVENTF_XDOWN, XBUTTON2),
}

_BUTTON_UP_MAP: dict[str, tuple[int, int]] = {
    "left": (MOUSEEVENTF_LEFTUP, 0),
    "right": (MOUSEEVENTF_RIGHTUP, 0),
    "middle": (MOUSEEVENTF_MIDDLEUP, 0),
    "x1": (MOUSEEVENTF_XUP, XBUTTON1),
    "x2": (MOUSEEVENTF_XUP, XBUTTON2),
}


class Win32InputSimulator:
    """Envia eventos reais de teclado (Scan Codes) e mouse (Virtual Desktop) via SendInput."""

    def __init__(self) -> None:
        self._virtual_desktop_cache: tuple[int, int, int, int] | None = None

    @staticmethod
    def _send(inp: INPUT) -> None:
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    @staticmethod
    def _send_batch(inputs: list[INPUT]) -> None:
        count = len(inputs)
        if count == 0:
            return
        if count == 1:
            Win32InputSimulator._send(inputs[0])
            return
        arr = (INPUT * count)(*inputs)
        user32.SendInput(count, arr, ctypes.sizeof(INPUT))

    @staticmethod
    def _query_virtual_desktop_metrics() -> tuple[int, int, int, int]:
        vx = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        vy = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
        vw = max(1, int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)))
        vh = max(1, int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)))
        return vx, vy, vw, vh

    def refresh_virtual_desktop_metrics(self) -> tuple[int, int, int, int]:
        """Atualiza o cache das métricas do Virtual Desktop (chamado ao iniciar execuções)."""
        self._virtual_desktop_cache = self._query_virtual_desktop_metrics()
        return self._virtual_desktop_cache

    def _get_cached_metrics(self) -> tuple[int, int, int, int]:
        if self._virtual_desktop_cache is None:
            return self.refresh_virtual_desktop_metrics()
        return self._virtual_desktop_cache

    @staticmethod
    def _normalize_virtual_desktop(
        x: int,
        y: int,
        metrics: tuple[int, int, int, int] | None = None,
    ) -> tuple[int, int]:
        """Normaliza pixels físicos (inclusive múltiplos monitores) para [0..65535]."""
        vx, vy, vw, vh = (
            metrics
            if metrics is not None
            else Win32InputSimulator._query_virtual_desktop_metrics()
        )

        denom_x = max(1, vw - 1)
        denom_y = max(1, vh - 1)
        norm_x = int(round(((x - vx) * 65535) / denom_x))
        norm_y = int(round(((y - vy) * 65535) / denom_y))
        return max(0, min(65535, norm_x)), max(0, min(65535, norm_y))

    def _send_key(
        self, vk_code: int, scan_code: int, extended: bool, is_up: bool
    ) -> None:
        sc = int(scan_code) or vk_to_scan_code(vk_code)
        flags = KEYEVENTF_KEYUP if is_up else 0
        if extended:
            flags |= KEYEVENTF_EXTENDEDKEY

        if sc > 0:
            flags |= KEYEVENTF_SCANCODE
            ki = KEYBDINPUT(
                wVk=0,
                wScan=sc,
                dwFlags=flags,
                time=0,
                dwExtraInfo=MACKER_EXTRA_INFO,
            )
        else:
            ki = KEYBDINPUT(
                wVk=int(vk_code),
                wScan=0,
                dwFlags=flags,
                time=0,
                dwExtraInfo=MACKER_EXTRA_INFO,
            )

        inp = INPUT(type=INPUT_KEYBOARD)
        inp.union.ki = ki
        self._send(inp)

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self._send_key(vk_code, scan_code, extended, is_up=False)

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self._send_key(vk_code, scan_code, extended, is_up=True)

    def mouse_move(self, x: int, y: int) -> None:
        nx, ny = self._normalize_virtual_desktop(
            int(x), int(y), metrics=self._get_cached_metrics()
        )
        inp = INPUT(type=INPUT_MOUSE)
        inp.union.mi = MOUSEINPUT(
            dx=nx,
            dy=ny,
            mouseData=0,
            dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
            time=0,
            dwExtraInfo=MACKER_EXTRA_INFO,
        )
        self._send(inp)

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        if button not in _BUTTON_DOWN_MAP:
            raise ValueError(f"Botão de mouse desconhecido: {button}")
        if x is not None and y is not None:
            self.mouse_move(x, y)
        flag, mouse_data = _BUTTON_DOWN_MAP[button]
        inp = INPUT(type=INPUT_MOUSE)
        inp.union.mi = MOUSEINPUT(
            dx=0,
            dy=0,
            mouseData=mouse_data,
            dwFlags=flag,
            time=0,
            dwExtraInfo=MACKER_EXTRA_INFO,
        )
        self._send(inp)

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        if button not in _BUTTON_UP_MAP:
            raise ValueError(f"Botão de mouse desconhecido: {button}")
        if x is not None and y is not None:
            self.mouse_move(x, y)
        flag, mouse_data = _BUTTON_UP_MAP[button]
        inp = INPUT(type=INPUT_MOUSE)
        inp.union.mi = MOUSEINPUT(
            dx=0,
            dy=0,
            mouseData=mouse_data,
            dwFlags=flag,
            time=0,
            dwExtraInfo=MACKER_EXTRA_INFO,
        )
        self._send(inp)

    def mouse_click(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        """Envia move (opcional) + mouse_down + mouse_up em um único SendInput em lote."""
        if button not in _BUTTON_DOWN_MAP or button not in _BUTTON_UP_MAP:
            raise ValueError(f"Botão de mouse desconhecido: {button}")

        batch: list[INPUT] = []
        if x is not None and y is not None:
            nx, ny = self._normalize_virtual_desktop(
                int(x), int(y), metrics=self._get_cached_metrics()
            )
            move_inp = INPUT(type=INPUT_MOUSE)
            move_inp.union.mi = MOUSEINPUT(
                dx=nx,
                dy=ny,
                mouseData=0,
                dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                time=0,
                dwExtraInfo=MACKER_EXTRA_INFO,
            )
            batch.append(move_inp)

        down_flag, down_data = _BUTTON_DOWN_MAP[button]
        down_inp = INPUT(type=INPUT_MOUSE)
        down_inp.union.mi = MOUSEINPUT(
            dx=0,
            dy=0,
            mouseData=down_data,
            dwFlags=down_flag,
            time=0,
            dwExtraInfo=MACKER_EXTRA_INFO,
        )
        batch.append(down_inp)

        up_flag, up_data = _BUTTON_UP_MAP[button]
        up_inp = INPUT(type=INPUT_MOUSE)
        up_inp.union.mi = MOUSEINPUT(
            dx=0,
            dy=0,
            mouseData=up_data,
            dwFlags=up_flag,
            time=0,
            dwExtraInfo=MACKER_EXTRA_INFO,
        )
        batch.append(up_inp)

        self._send_batch(batch)

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None:
        if x is not None and y is not None:
            self.mouse_move(x, y)
        inp = INPUT(type=INPUT_MOUSE)
        inp.union.mi = MOUSEINPUT(
            dx=0,
            dy=0,
            mouseData=ctypes.c_uint32(int(delta)).value,
            dwFlags=MOUSEEVENTF_WHEEL,
            time=0,
            dwExtraInfo=MACKER_EXTRA_INFO,
        )
        self._send(inp)
