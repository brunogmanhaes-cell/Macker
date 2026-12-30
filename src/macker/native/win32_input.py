"""Simulação de entradas de teclado e mouse via Win32 SendInput."""

from __future__ import annotations

import atexit
import contextlib
import ctypes
import logging
import math
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from ctypes import wintypes
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from .win32_types import (
    ERROR_ACCESS_DENIED,
    INPUT,
    INPUT_KEYBOARD,
    INPUT_MOUSE,
    KEYBDINPUT,
    KEYEVENTF_EXTENDEDKEY,
    KEYEVENTF_KEYUP,
    KEYEVENTF_SCANCODE,
    KEYEVENTF_UNICODE,
    MACKER_EXTRA_INFO,
    MODIFIER_VKS,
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
    get_cursor_pos,
    is_extended_vk,
    is_vk_physically_down,
    user32,
    vk_to_scan_code,
)


logger = logging.getLogger(__name__)
_VK_ONLY_KEYS: frozenset[int] = frozenset({0x13, *range(0xA6, 0xB8)})


@runtime_checkable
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

    def mouse_click(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None: ...

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None: ...

    def refresh_virtual_desktop_metrics(self) -> tuple[int, int, int, int]: ...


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

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        metrics_ttl_s: float = 2.0,
        on_input_blocked: Callable[[int, int], None] | None = None,
    ) -> None:
        self._clock = clock
        self._metrics_ttl_s = max(0.0, float(metrics_ttl_s))
        self._on_input_blocked = on_input_blocked
        self._virtual_desktop_cache: tuple[int, int, int, int] | None = None
        self._virtual_desktop_cache_ts: float | None = None
        self._blocked_send_count = 0
        self._uipi_denied_count = 0
        self._last_send_error = 0
        self._last_blocked_log_time = -math.inf

    @property
    def blocked_send_count(self) -> int:
        return self._blocked_send_count

    def get_uipi_stats(self) -> dict[str, int]:
        """Retorna métricas de bloqueio SendInput / UIPI (ERROR_ACCESS_DENIED)."""
        return {
            "blocked_send_count": self._blocked_send_count,
            "uipi_denied_count": self._uipi_denied_count,
            "last_send_error": self._last_send_error,
        }

    def reset_uipi_stats(self) -> None:
        """Zera contadores locais de bloqueio SendInput / UIPI."""
        self._blocked_send_count = 0
        self._uipi_denied_count = 0
        self._last_send_error = 0

    @staticmethod
    def _send(inp: INPUT) -> int:
        ctypes.set_last_error(0)
        return int(user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)))

    @staticmethod
    def _send_batch(inputs: list[INPUT]) -> int:
        count = len(inputs)
        if count == 0:
            return 0
        if count == 1:
            return Win32InputSimulator._send(inputs[0])
        arr = (INPUT * count)(*inputs)
        ctypes.set_last_error(0)
        return int(user32.SendInput(count, arr, ctypes.sizeof(INPUT)))

    def _record_send_result(self, sent: int | None, expected: int) -> None:
        if not isinstance(sent, int) or expected <= 0 or sent >= expected:
            return
        missed = expected - sent
        err = int(ctypes.get_last_error())
        self._last_send_error = err
        self._blocked_send_count += missed
        if err == ERROR_ACCESS_DENIED:
            self._uipi_denied_count += missed
        now = float(self._clock())
        if (now - self._last_blocked_log_time) >= 5.0:
            self._last_blocked_log_time = now
            logger.warning(
                "SendInput bloqueado ou parcial (%s/%s enviados, GetLastError=%s)",
                sent,
                expected,
                err,
            )
        if self._on_input_blocked is not None:
            try:
                self._on_input_blocked(missed, err)
            except Exception:
                logger.exception("Erro no callback on_input_blocked")

    def _dispatch_send(self, inp: INPUT) -> None:
        sent = self._send(inp)
        self._record_send_result(sent, 1)

    def _dispatch_send_batch(self, inputs: list[INPUT]) -> None:
        if not inputs:
            return
        sent = self._send_batch(inputs)
        self._record_send_result(sent, len(inputs))

    @staticmethod
    def _validate_optional_xy(x: int | None, y: int | None) -> None:
        if (x is None) != (y is None):
            raise ValueError(
                "As coordenadas x e y devem ser informadas juntas ou ambas omitidas."
            )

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
        self._virtual_desktop_cache_ts = float(self._clock())
        return self._virtual_desktop_cache

    def _get_cached_metrics(self) -> tuple[int, int, int, int]:
        now = float(self._clock())
        if (
            self._virtual_desktop_cache is None
            or self._virtual_desktop_cache_ts is None
            or (self._metrics_ttl_s > 0.0 and (now - self._virtual_desktop_cache_ts) >= self._metrics_ttl_s)
        ):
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

    def _build_key_input(
        self, vk_code: int, scan_code: int, extended: bool, is_up: bool
    ) -> INPUT:
        vk = int(vk_code)
        sc = 0 if vk in _VK_ONLY_KEYS else (int(scan_code) or vk_to_scan_code(vk))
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
                wVk=vk,
                wScan=0,
                dwFlags=flags,
                time=0,
                dwExtraInfo=MACKER_EXTRA_INFO,
            )

        inp = INPUT(type=INPUT_KEYBOARD)
        inp.union.ki = ki
        return inp

    def _send_key(
        self, vk_code: int, scan_code: int, extended: bool, is_up: bool
    ) -> None:
        self._dispatch_send(self._build_key_input(vk_code, scan_code, extended, is_up))

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self._send_key(vk_code, scan_code, extended, is_up=False)

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self._send_key(vk_code, scan_code, extended, is_up=True)

    def key_tap(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        """Envia key_down + key_up em um único lote SendInput com MACKER_EXTRA_INFO."""
        batch = [
            self._build_key_input(vk_code, scan_code, extended, is_up=False),
            self._build_key_input(vk_code, scan_code, extended, is_up=True),
        ]
        self._dispatch_send_batch(batch)

    @staticmethod
    def _build_unicode_inputs(code_unit: int) -> list[INPUT]:
        cu = int(code_unit) & 0xFFFF
        down = INPUT(type=INPUT_KEYBOARD)
        down.union.ki = KEYBDINPUT(
            wVk=0,
            wScan=cu,
            dwFlags=KEYEVENTF_UNICODE,
            time=0,
            dwExtraInfo=MACKER_EXTRA_INFO,
        )
        up = INPUT(type=INPUT_KEYBOARD)
        up.union.ki = KEYBDINPUT(
            wVk=0,
            wScan=cu,
            dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
            time=0,
            dwExtraInfo=MACKER_EXTRA_INFO,
        )
        return [down, up]

    def type_unicode_char(
        self, char: str, *, use_return_for_newline: bool = True
    ) -> None:
        """Digita um caractere Unicode (BMP ou par substituto UTF-16) com MACKER_EXTRA_INFO."""
        if not char:
            return
        if char == "\r" and use_return_for_newline:
            return
        if char == "\n" and use_return_for_newline:
            self.key_tap(0x0D, vk_to_scan_code(0x0D), False)
            return
        raw = char.encode("utf-16-le")
        batch: list[INPUT] = []
        for idx in range(0, len(raw), 2):
            code_unit = int.from_bytes(raw[idx : idx + 2], "little")
            batch.extend(self._build_unicode_inputs(code_unit))
        self._dispatch_send_batch(batch)

    def type_unicode_text(
        self, text: str, *, use_return_for_newline: bool = True
    ) -> None:
        """Digita uma string Unicode completa via ``KEYEVENTF_UNICODE``."""
        if not text:
            return
        normalized = text.replace("\r\n", "\n") if use_return_for_newline else text
        for ch in normalized:
            self.type_unicode_char(ch, use_return_for_newline=use_return_for_newline)

    def mouse_move_relative(self, dx: int, dy: int) -> None:
        """Envia movimento relativo de mouse (sem ``MOUSEEVENTF_ABSOLUTE``) com MACKER_EXTRA_INFO."""
        inp = INPUT(type=INPUT_MOUSE)
        inp.union.mi = MOUSEINPUT(
            dx=int(dx),
            dy=int(dy),
            mouseData=0,
            dwFlags=MOUSEEVENTF_MOVE,
            time=0,
            dwExtraInfo=MACKER_EXTRA_INFO,
        )
        self._dispatch_send(inp)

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
        self._dispatch_send(inp)

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self._validate_optional_xy(x, y)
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
        self._dispatch_send(inp)

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self._validate_optional_xy(x, y)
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
        self._dispatch_send(inp)

    def mouse_click(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        """Envia move (opcional) + mouse_down + mouse_up em um único SendInput em lote."""
        self._validate_optional_xy(x, y)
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

        self._dispatch_send_batch(batch)

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None:
        self._validate_optional_xy(x, y)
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
        self._dispatch_send(inp)


def _default_clip_cursor(rect: wintypes.RECT) -> bool:
    if sys.platform != "win32":
        return True
    return bool(user32.ClipCursor(ctypes.byref(rect)))


def _default_unclip_cursor() -> None:
    if sys.platform != "win32":
        return
    user32.ClipCursor(None)


class CursorLockManager:
    """Gerencia bloqueio temporário 1x1 do cursor via ClipCursor com unlock seguro."""

    def __init__(
        self,
        *,
        clip_fn: Callable[[wintypes.RECT], bool] | None = None,
        unclip_fn: Callable[[], None] | None = None,
        get_cursor_fn: Callable[[], tuple[int, int]] = get_cursor_pos,
        hook_move_suppress_fn: Callable[[bool], None] | None = None,
    ) -> None:
        self._clip_fn: Callable[[wintypes.RECT], bool] = (
            clip_fn if clip_fn is not None else _default_clip_cursor
        )
        self._unclip_fn: Callable[[], None] = (
            unclip_fn if unclip_fn is not None else _default_unclip_cursor
        )
        self._get_cursor_fn = get_cursor_fn
        self._hook_move_suppress_fn = hook_move_suppress_fn
        self._lock = threading.Lock()
        self._locked = False
        self._lock_pos: tuple[int, int] | None = None
        self._atexit_registered = False

    @property
    def is_locked(self) -> bool:
        with self._lock:
            return self._locked

    @property
    def lock_pos(self) -> tuple[int, int] | None:
        with self._lock:
            return self._lock_pos

    def lock_at(self, x: int | None = None, y: int | None = None) -> bool:
        """Trava o cursor em um retângulo 1x1 em (x, y) ou na posição atual."""
        if x is None or y is None:
            cx, cy = self._get_cursor_fn()
            tx = int(cx if x is None else x)
            ty = int(cy if y is None else y)
        else:
            tx = int(x)
            ty = int(y)

        rect = wintypes.RECT(tx, ty, tx + 1, ty + 1)
        try:
            ok = bool(self._clip_fn(rect))
        except Exception:
            logger.exception("Falha ao aplicar ClipCursor em (%s, %s)", tx, ty)
            return False

        if not ok:
            return False

        with self._lock:
            self._locked = True
            self._lock_pos = (tx, ty)
            register_atexit = not self._atexit_registered
            if register_atexit:
                self._atexit_registered = True

        if register_atexit:
            atexit.register(self.unlock)

        if self._hook_move_suppress_fn is not None:
            try:
                self._hook_move_suppress_fn(True)
            except Exception:
                logger.exception("Falha ao ativar supressão de movimento no hook")
        return True

    def unlock(self) -> None:
        """Libera o cursor de forma idempotente; nunca lança exceção."""
        with self._lock:
            was_locked = self._locked
            self._locked = False
            self._lock_pos = None

        if not was_locked:
            return

        if self._hook_move_suppress_fn is not None:
            with contextlib.suppress(Exception):
                self._hook_move_suppress_fn(False)

        try:
            self._unclip_fn()
        except Exception:
            logger.exception("Falha ao liberar ClipCursor")

    @contextlib.contextmanager
    def locked(
        self, x: int | None = None, y: int | None = None
    ) -> Iterator[bool]:
        """Context manager que garante unlock() mesmo em exceções."""
        ok = self.lock_at(x, y)
        try:
            yield ok
        finally:
            self.unlock()


@dataclass(frozen=True, slots=True)
class PanicFlushReport:
    """Resumo estruturado da rotina de emergência panic_unstick_all()."""

    released_vks: tuple[int, ...]
    released_buttons: tuple[str, ...]
    cursor_unclipped: bool


def panic_unstick_all(
    *,
    input_backend: InputBackend,
    key_state_fn: Callable[[int], bool] = is_vk_physically_down,
    unclip_fn: Callable[[], None] | None = None,
    tracked_vks: Iterable[int] = (),
    tracked_buttons: Iterable[str] = (),
) -> PanicFlushReport:
    """Solta teclas/botões potencialmente presos e sempre libera o ClipCursor."""
    released_vks: list[int] = []
    released_buttons: list[str] = []
    cursor_unclipped = False

    candidate_vks = sorted(
        {int(vk) for vk in tracked_vks if 1 <= int(vk) <= 0xFF}
        | MODIFIER_VKS
        | {0x5B, 0x5C}
    )
    default_buttons = ("left", "right", "middle", "x1", "x2")
    candidate_buttons = sorted({*default_buttons, *(str(b) for b in tracked_buttons)})

    try:
        for vk in candidate_vks:
            try:
                if key_state_fn(vk):
                    input_backend.key_up(vk, vk_to_scan_code(vk), is_extended_vk(vk))
                    released_vks.append(vk)
            except Exception:
                logger.exception("Erro ao liberar VK %s durante panic_unstick_all", vk)

        for button in candidate_buttons:
            try:
                input_backend.mouse_up(button)
                released_buttons.append(button)
            except Exception:
                logger.exception(
                    "Erro ao liberar botão '%s' durante panic_unstick_all", button
                )
    finally:
        try:
            if unclip_fn is not None:
                unclip_fn()
                cursor_unclipped = True
            elif sys.platform == "win32":
                user32.ClipCursor(None)
                cursor_unclipped = True
        except Exception:
            logger.exception("Erro ao desbloquear cursor durante panic_unstick_all")

    return PanicFlushReport(
        released_vks=tuple(released_vks),
        released_buttons=tuple(released_buttons),
        cursor_unclipped=cursor_unclipped,
    )
