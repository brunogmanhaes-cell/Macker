"""Hooks globais Win32 (WH_KEYBOARD_LL e WH_MOUSE_LL) em thread dedicada."""

from __future__ import annotations

import contextlib
import ctypes
import logging
import queue
import threading
import time
from collections.abc import Callable, Iterable
from ctypes import wintypes
from dataclasses import dataclass

from .win32_types import (
    HOOKPROC,
    KBDLLHOOKSTRUCT,
    LLKHF_EXTENDED,
    LLKHF_INJECTED,
    LLKHF_LOWER_IL_INJECTED,
    LLMHF_INJECTED,
    LLMHF_LOWER_IL_INJECTED,
    MACKER_EXTRA_INFO,
    MSLLHOOKSTRUCT,
    PM_NOREMOVE,
    VK_XBUTTON1,
    VK_XBUTTON2,
    WH_KEYBOARD_LL,
    WH_MOUSE_LL,
    WM_KEYDOWN,
    WM_KEYUP,
    WM_LBUTTONDOWN,
    WM_LBUTTONUP,
    WM_MBUTTONDOWN,
    WM_MBUTTONUP,
    WM_MOUSEMOVE,
    WM_MOUSEWHEEL,
    WM_QUIT,
    WM_RBUTTONDOWN,
    WM_RBUTTONUP,
    WM_SYSKEYDOWN,
    WM_SYSKEYUP,
    WM_USER,
    WM_XBUTTONDOWN,
    WM_XBUTTONUP,
    kernel32,
    user32,
)

logger = logging.getLogger(__name__)
WM_MACKER_SYNC_HOOKS = WM_USER + 101
WM_MACKER_REINSTALL_HOOKS = WM_USER + 102

_MOD_CTRL = 1
_MOD_SHIFT = 2
_MOD_ALT = 4
_MOD_KEY_BITS: dict[int, int] = {
    0x11: 1 << 0,  # VK_CONTROL (fallback genérico)
    0xA2: 1 << 0,  # VK_LCONTROL
    0xA3: 1 << 1,  # VK_RCONTROL
    0x10: 1 << 2,  # VK_SHIFT (fallback genérico)
    0xA0: 1 << 2,  # VK_LSHIFT
    0xA1: 1 << 3,  # VK_RSHIFT
    0x12: 1 << 4,  # VK_MENU (fallback genérico)
    0xA4: 1 << 4,  # VK_LMENU
    0xA5: 1 << 5,  # VK_RMENU
}

SwallowSnapshot = tuple[
    frozenset[tuple[int, int]],
    frozenset[tuple[int, int]],
    frozenset[int],
    frozenset[int],
    bool,
]

_EMPTY_SWALLOW_SNAPSHOT: SwallowSnapshot = (
    frozenset(),
    frozenset(),
    frozenset(),
    frozenset(),
    False,
)


def _normalized_mods_from_keys(keys_mask: int) -> int:
    mods = 0
    if keys_mask & 0b000011:
        mods |= _MOD_CTRL
    if keys_mask & 0b001100:
        mods |= _MOD_SHIFT
    if keys_mask & 0b110000:
        mods |= _MOD_ALT
    return mods


@dataclass(frozen=True, slots=True)
class HookHealthStatus:
    """Snapshot de integridade das threads e hooks globais Win32."""

    running: bool
    hook_thread_alive: bool
    dispatch_thread_alive: bool
    kb_hook_installed: bool
    mouse_hook_installed: bool
    mouse_hook_required: bool
    queue_depth: int
    reinstall_count: int
    last_event_age_s: float | None
    last_error: str


@dataclass(frozen=True, slots=True)
class RawKeyboardEvent:
    """Evento bruto de teclado emitido pelo hook WH_KEYBOARD_LL."""

    is_down: bool
    vk_code: int
    scan_code: int
    extended: bool
    perf_time: float


@dataclass(frozen=True, slots=True)
class RawMouseEvent:
    """Evento bruto de mouse emitido pelo hook WH_MOUSE_LL."""

    event_type: str  # "move" | "down" | "up" | "wheel"
    x: int
    y: int
    perf_time: float
    button: str | None = None
    wheel_delta: int = 0


KeyboardListener = Callable[[RawKeyboardEvent], None]
MouseListener = Callable[[RawMouseEvent], None]


class Win32HookManager:
    """Gerencia hooks globais de baixo nível sem bloquear o Windows nem a UI.

    - O callback Win32 apenas filtra eventos injetados / filtros desmarcados,
      enfileira um objeto leve em `queue.Queue` e retorna imediatamente.
    - O hook de mouse `WH_MOUSE_LL` só é instalado quando realmente necessário.
    - Suporta captura exclusiva temporária (`set_key_capture_callback`) para
      diálogos de edição de tecla e configuração de atalhos compostos.
    """

    def __init__(
        self,
        *,
        ignore_external_injected: bool = False,
        on_hook_error: Callable[[str], None] | None = None,
    ) -> None:
        self._event_queue: queue.Queue[RawKeyboardEvent | RawMouseEvent | None] = (
            queue.Queue()
        )
        self._listeners_lock = threading.Lock()
        self._keyboard_listeners: list[KeyboardListener] = []
        self._mouse_listeners: list[MouseListener] = []
        self._key_capture_callback: KeyboardListener | None = None
        self._mouse_capture_callback: MouseListener | None = None
        self._ignore_external_injected = bool(ignore_external_injected)
        self._on_hook_error = on_hook_error

        # Estado de instalação e filtro na origem (tupla imutável lida atomicamente no callback)
        self._mouse_requirements: dict[str, tuple[bool, bool, bool, float]] = {}
        self._want_mouse_hook = False
        self._mouse_cfg: tuple[bool, bool, bool, float] = (False, False, False, 0.010)
        self._last_move_perf = 0.0

        # Snapshot imutável de swallow (trocado atomicamente sob lock, lido lock-free no hook)
        self._swallow_snapshot: SwallowSnapshot = _EMPTY_SWALLOW_SNAPSHOT
        # Estado exclusivo da HookThread (zero lock no caminho crítico)
        self._hook_mod_keys_mask: int = 0
        self._hook_mods_mask: int = 0
        self._swallowed_down_vks: set[int] = set()
        self._swallowed_down_mouse_vks: set[int] = set()

        self._kb_hook: wintypes.HHOOK | None = None
        self._mouse_hook: wintypes.HHOOK | None = None
        self._kb_proc: object | None = None
        self._mouse_proc: object | None = None

        self._hook_thread: threading.Thread | None = None
        self._dispatch_thread: threading.Thread | None = None
        self._hook_thread_id: int = 0
        self._kb_hook_installed = False
        self._mouse_hook_installed = False
        self._last_error = ""
        self._reinstall_count: int = 0
        self._last_event_perf: float = 0.0
        self._reinstall_done_event = threading.Event()
        self._ready_event = threading.Event()
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_mouse_hook_installed(self) -> bool:
        return self._mouse_hook_installed

    @property
    def last_error(self) -> str:
        return self._last_error

    def add_keyboard_listener(self, callback: KeyboardListener) -> None:
        with self._listeners_lock:
            if callback not in self._keyboard_listeners:
                self._keyboard_listeners.append(callback)

    def remove_keyboard_listener(self, callback: KeyboardListener) -> None:
        with self._listeners_lock:
            if callback in self._keyboard_listeners:
                self._keyboard_listeners.remove(callback)

    def add_mouse_listener(self, callback: MouseListener) -> None:
        with self._listeners_lock:
            if callback not in self._mouse_listeners:
                self._mouse_listeners.append(callback)

    def remove_mouse_listener(self, callback: MouseListener) -> None:
        with self._listeners_lock:
            if callback in self._mouse_listeners:
                self._mouse_listeners.remove(callback)

    def set_key_capture_callback(self, callback: KeyboardListener | None) -> None:
        """Define (ou limpa) um listener exclusivo temporário para captura de tecla/atalho."""
        with self._listeners_lock:
            self._key_capture_callback = callback

    def set_mouse_capture_callback(self, callback: MouseListener | None) -> None:
        """Define (ou limpa) listener temporário para captura de X1/X2 em atalhos."""
        with self._listeners_lock:
            self._mouse_capture_callback = callback

    def set_swallow_rules(
        self,
        kb_rules: Iterable[tuple[int, int]] = (),
        mouse_x_rules: Iterable[tuple[int, int]] = (),
        *,
        wheel_up_mods: Iterable[int] = (),
        wheel_down_mods: Iterable[int] = (),
        suppress_physical_mouse_move: bool = False,
    ) -> None:
        """Atualiza atomicamente as regras imutáveis de supressão (swallow) lock-free."""
        snapshot: SwallowSnapshot = (
            frozenset((int(vk), int(mask) & 0x7) for vk, mask in kb_rules),
            frozenset((int(vk), int(mask) & 0x7) for vk, mask in mouse_x_rules),
            frozenset(int(mask) & 0x7 for mask in wheel_up_mods),
            frozenset(int(mask) & 0x7 for mask in wheel_down_mods),
            bool(suppress_physical_mouse_move),
        )
        need_sync = False
        with self._listeners_lock:
            prev_suppress = self._swallow_snapshot[4]
            self._swallow_snapshot = snapshot
            if prev_suppress != snapshot[4]:
                self._recompute_mouse_cfg_locked()
                need_sync = True
        if need_sync:
            self._post_sync_mouse_hook()

    def _recompute_mouse_cfg_locked(self) -> None:
        suppress_move = self._swallow_snapshot[4]
        if not self._mouse_requirements:
            self._mouse_cfg = (False, False, False, 0.010)
            self._want_mouse_hook = suppress_move
            return
        any_buttons = any(req[0] for req in self._mouse_requirements.values())
        any_movement = any(req[1] for req in self._mouse_requirements.values())
        any_wheel = any(req[2] for req in self._mouse_requirements.values())
        min_throttle = min(req[3] for req in self._mouse_requirements.values())
        self._mouse_cfg = (any_buttons, any_movement, any_wheel, min_throttle)
        self._want_mouse_hook = any_buttons or any_movement or any_wheel or suppress_move

    def _post_sync_mouse_hook(self) -> None:
        if self._running and self._hook_thread_id:
            user32.PostThreadMessageW(self._hook_thread_id, WM_MACKER_SYNC_HOOKS, 0, 0)

    def set_mouse_requirement(
        self,
        owner: str,
        *,
        buttons: bool = False,
        movement: bool = False,
        wheel: bool = False,
        throttle_ms: int = 10,
    ) -> None:
        """Registra requisitos de captura WH_MOUSE_LL por proprietário (multi-owner)."""
        cap_buttons = bool(buttons)
        cap_movement = bool(movement)
        cap_wheel = bool(wheel)
        throttle_s = max(0, int(throttle_ms)) / 1000.0
        with self._listeners_lock:
            if cap_buttons or cap_movement or cap_wheel:
                self._mouse_requirements[owner] = (
                    cap_buttons,
                    cap_movement,
                    cap_wheel,
                    throttle_s,
                )
            else:
                self._mouse_requirements.pop(owner, None)
            self._recompute_mouse_cfg_locked()
        self._post_sync_mouse_hook()

    def set_mouse_capture_source(
        self,
        source: str,
        *,
        buttons: bool,
        movement: bool,
        wheel: bool = False,
        throttle_ms: int = 10,
    ) -> None:
        """Alias multi-consumidor (v3.2.0) sobre set_mouse_requirement."""
        self.set_mouse_requirement(
            source,
            buttons=buttons,
            movement=movement,
            wheel=wheel,
            throttle_ms=throttle_ms,
        )

    def clear_mouse_requirement(self, owner: str) -> None:
        """Remove os requisitos de captura WH_MOUSE_LL de um proprietário."""
        with self._listeners_lock:
            self._mouse_requirements.pop(owner, None)
            self._recompute_mouse_cfg_locked()
        self._post_sync_mouse_hook()

    def configure_mouse_capture(
        self,
        *,
        buttons: bool,
        movement: bool,
        wheel: bool = False,
        throttle_ms: int = 10,
    ) -> None:
        """Wrapper retrocompatível para o proprietário padrão ('default')."""
        if buttons or movement or wheel:
            self.set_mouse_requirement(
                "default",
                buttons=buttons,
                movement=movement,
                wheel=wheel,
                throttle_ms=throttle_ms,
            )
        else:
            self.clear_mouse_requirement("default")

    def get_health_status(self) -> HookHealthStatus:
        """Retorna snapshot de saúde das threads, hooks, fila e último evento."""
        hook_alive = bool(self._hook_thread is not None and self._hook_thread.is_alive())
        dispatch_alive = bool(
            self._dispatch_thread is not None and self._dispatch_thread.is_alive()
        )
        last_ev_perf = self._last_event_perf
        last_event_age_s: float | None = (
            max(0.0, time.perf_counter() - last_ev_perf)
            if last_ev_perf > 0.0
            else None
        )
        return HookHealthStatus(
            running=self._running,
            hook_thread_alive=hook_alive,
            dispatch_thread_alive=dispatch_alive,
            kb_hook_installed=self._kb_hook_installed,
            mouse_hook_installed=self._mouse_hook_installed,
            mouse_hook_required=self._want_mouse_hook,
            queue_depth=max(0, int(self._event_queue.qsize())),
            reinstall_count=self._reinstall_count,
            last_event_age_s=last_event_age_s,
            last_error=self._last_error,
        )

    def reinstall_hooks(self) -> bool:
        """Reinstala WH_KEYBOARD_LL/WH_MOUSE_LL ou reinicia threads preservando listeners."""
        if not self._running:
            return False

        hook_thread = self._hook_thread
        if hook_thread is not None and hook_thread.is_alive() and self._hook_thread_id:
            if hook_thread is threading.current_thread():
                return self._reinstall_hooks_on_thread()
            self._reinstall_done_event.clear()
            posted = bool(
                user32.PostThreadMessageW(
                    self._hook_thread_id, WM_MACKER_REINSTALL_HOOKS, 0, 0
                )
            )
            if not posted:
                return False
            self._reinstall_done_event.wait(timeout=1.5)
            return self._kb_hook_installed

        # HookThread morreu inesperadamente enquanto _running=True: reinicia preservando estado
        with self._listeners_lock:
            saved_kb = list(self._keyboard_listeners)
            saved_ms = list(self._mouse_listeners)
            saved_reqs = dict(self._mouse_requirements)
            saved_swallow = self._swallow_snapshot
            saved_key_cap = self._key_capture_callback
            saved_ms_cap = self._mouse_capture_callback

        self.stop()

        with self._listeners_lock:
            self._keyboard_listeners = saved_kb
            self._mouse_listeners = saved_ms
            self._mouse_requirements = saved_reqs
            self._swallow_snapshot = saved_swallow
            self._key_capture_callback = saved_key_cap
            self._mouse_capture_callback = saved_ms_cap
            self._recompute_mouse_cfg_locked()

        ok = self.start()
        if ok:
            self._reinstall_count += 1
        return ok

    def start(self) -> bool:
        if self._running:
            return True
        self._running = True
        self._last_error = ""
        self._kb_hook_installed = False
        self._ready_event.clear()

        self._dispatch_thread = threading.Thread(
            target=self._dispatch_loop,
            name="MackerHookDispatcher",
            daemon=True,
        )
        self._dispatch_thread.start()

        self._hook_thread = threading.Thread(
            target=self._hook_loop,
            name="MackerWin32HookThread",
            daemon=True,
        )
        self._hook_thread.start()

        if not self._ready_event.wait(timeout=3.0):
            self._last_error = "Timeout ao aguardar inicialização da thread de hooks Win32."
            self.stop()
            return False

        if not self._kb_hook_installed:
            if not self._last_error:
                self._last_error = "Falha ao instalar hook global de teclado (WH_KEYBOARD_LL)."
            self.stop()
            return False

        return True

    def stop(self) -> None:
        was_running = self._running
        has_threads = (
            self._hook_thread is not None or self._dispatch_thread is not None
        )
        if not was_running and not has_threads and not self._hook_thread_id:
            return

        self._running = False
        with self._listeners_lock:
            self._mouse_requirements.clear()
            self._swallow_snapshot = _EMPTY_SWALLOW_SNAPSHOT
            self._recompute_mouse_cfg_locked()
        self._hook_mod_keys_mask = 0
        self._hook_mods_mask = 0
        self._swallowed_down_vks.clear()
        self._swallowed_down_mouse_vks.clear()
        self._kb_hook_installed = False
        self._mouse_hook_installed = False
        self.set_key_capture_callback(None)
        self.set_mouse_capture_callback(None)

        if self._hook_thread_id:
            user32.PostThreadMessageW(self._hook_thread_id, WM_QUIT, 0, 0)

        if (
            self._hook_thread is not None
            and self._hook_thread is not threading.current_thread()
            and self._hook_thread.is_alive()
        ):
            self._hook_thread.join(timeout=2.0)

        self._event_queue.put_nowait(None)
        if (
            self._dispatch_thread is not None
            and self._dispatch_thread is not threading.current_thread()
            and self._dispatch_thread.is_alive()
        ):
            self._dispatch_thread.join(timeout=2.0)

        self._hook_thread = None
        self._dispatch_thread = None
        self._hook_thread_id = 0

    def _sync_mouse_hook_on_thread(self) -> None:
        """Deve rodar exclusivamente na HookThread."""
        if self._want_mouse_hook and not self._mouse_hook:
            ctypes.set_last_error(0)
            self._mouse_hook = user32.SetWindowsHookExW(
                WH_MOUSE_LL, self._mouse_proc, None, 0
            )
            if not self._mouse_hook:
                err = int(ctypes.get_last_error())
                msg = f"Falha ao instalar WH_MOUSE_LL (GetLastError={err})"
                self._last_error = msg
                self._mouse_hook_installed = False
                logger.error("%s", msg)
                if self._on_hook_error is not None:
                    with contextlib.suppress(Exception):
                        self._on_hook_error(msg)
            else:
                self._mouse_hook_installed = True
                if "WH_MOUSE_LL" in self._last_error:
                    self._last_error = ""
        elif not self._want_mouse_hook and self._mouse_hook:
            user32.UnhookWindowsHookEx(self._mouse_hook)
            self._mouse_hook = None
            self._mouse_hook_installed = False

    def _reinstall_hooks_on_thread(self) -> bool:
        """Deve rodar exclusivamente na HookThread."""
        if self._mouse_hook:
            user32.UnhookWindowsHookEx(self._mouse_hook)
            self._mouse_hook = None
        self._mouse_hook_installed = False

        if self._kb_hook:
            user32.UnhookWindowsHookEx(self._kb_hook)
            self._kb_hook = None
        self._kb_hook_installed = False

        self._hook_mod_keys_mask = 0
        self._hook_mods_mask = 0
        self._swallowed_down_vks.clear()
        self._swallowed_down_mouse_vks.clear()
        self._last_move_perf = 0.0

        ctypes.set_last_error(0)
        self._kb_hook = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._kb_proc, None, 0
        )
        if not self._kb_hook:
            err = int(ctypes.get_last_error())
            msg = f"Falha ao reinstalar WH_KEYBOARD_LL (GetLastError={err})"
            self._last_error = msg
            self._kb_hook_installed = False
            logger.error("%s", msg)
            if self._on_hook_error is not None:
                with contextlib.suppress(Exception):
                    self._on_hook_error(msg)
            return False

        self._kb_hook_installed = True
        self._reinstall_count += 1
        if "WH_KEYBOARD_LL" in self._last_error:
            self._last_error = ""
        self._sync_mouse_hook_on_thread()
        return True

    def _hook_loop(self) -> None:
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)
        self._hook_thread_id = int(kernel32.GetCurrentThreadId())

        self._kb_proc = HOOKPROC(self._keyboard_callback)
        self._mouse_proc = HOOKPROC(self._mouse_callback)

        ctypes.set_last_error(0)
        self._kb_hook = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._kb_proc, None, 0
        )
        if not self._kb_hook:
            err = int(ctypes.get_last_error())
            self._last_error = f"Falha ao instalar WH_KEYBOARD_LL (GetLastError={err})"
            logger.error("%s", self._last_error)
            self._kb_hook_installed = False
            self._ready_event.set()
            return

        self._kb_hook_installed = True
        self._last_move_perf = 0.0
        self._sync_mouse_hook_on_thread()
        self._ready_event.set()

        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_MACKER_SYNC_HOOKS:
                    self._last_move_perf = 0.0
                    self._sync_mouse_hook_on_thread()
                    continue
                if msg.message == WM_MACKER_REINSTALL_HOOKS:
                    try:
                        self._reinstall_hooks_on_thread()
                    finally:
                        self._reinstall_done_event.set()
                    continue
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self._mouse_hook:
                user32.UnhookWindowsHookEx(self._mouse_hook)
                self._mouse_hook = None
            self._mouse_hook_installed = False
            if self._kb_hook:
                user32.UnhookWindowsHookEx(self._kb_hook)
                self._kb_hook = None

    def _should_ignore_injected(
        self, dw_extra_info: int, flags: int, injected_mask: int
    ) -> bool:
        if int(dw_extra_info) == MACKER_EXTRA_INFO:
            return True
        if self._ignore_external_injected and bool(flags & injected_mask):
            return True
        return False

    def _keyboard_callback(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code >= 0 and l_param:
            if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN, WM_KEYUP, WM_SYSKEYUP):
                info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                flags = int(info.flags)
                if not self._should_ignore_injected(
                    info.dwExtraInfo,
                    flags,
                    LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED,
                ):
                    now = time.perf_counter()
                    self._last_event_perf = now
                    is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
                    vk = int(info.vkCode)
                    is_injected = bool(flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED))
                    should_swallow = False

                    if not is_injected:
                        kb_rules = self._swallow_snapshot[0]
                        if is_down:
                            if kb_rules and (vk, self._hook_mods_mask) in kb_rules:
                                self._swallowed_down_vks.add(vk)
                                should_swallow = True
                        elif vk in self._swallowed_down_vks:
                            self._swallowed_down_vks.discard(vk)
                            should_swallow = True

                        mod_bit = _MOD_KEY_BITS.get(vk, 0)
                        if mod_bit:
                            if is_down:
                                self._hook_mod_keys_mask |= mod_bit
                            else:
                                self._hook_mod_keys_mask &= ~mod_bit
                            self._hook_mods_mask = _normalized_mods_from_keys(
                                self._hook_mod_keys_mask
                            )

                    self._event_queue.put_nowait(
                        RawKeyboardEvent(
                            is_down=is_down,
                            vk_code=vk,
                            scan_code=int(info.scanCode),
                            extended=bool(flags & LLKHF_EXTENDED),
                            perf_time=now,
                        )
                    )
                    if should_swallow:
                        return 1
        return user32.CallNextHookEx(self._kb_hook, n_code, w_param, l_param)

    def _mouse_callback(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code >= 0 and l_param:
            cap_buttons, cap_movement, cap_wheel, throttle_s = self._mouse_cfg
            (
                _kb_rules,
                mouse_x_rules,
                wheel_up_mods,
                wheel_down_mods,
                suppress_move,
            ) = self._swallow_snapshot

            if w_param == WM_MOUSEMOVE:
                if suppress_move or cap_movement:
                    info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    flags = int(info.flags)
                    if int(info.dwExtraInfo) != MACKER_EXTRA_INFO:
                        is_injected = bool(
                            flags & (LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED)
                        )
                        if suppress_move and not is_injected:
                            return 1
                        if cap_movement and not (
                            self._ignore_external_injected and is_injected
                        ):
                            now = time.perf_counter()
                            if (now - self._last_move_perf) >= throttle_s:
                                self._last_move_perf = now
                                self._last_event_perf = now
                                self._event_queue.put_nowait(
                                    RawMouseEvent(
                                        event_type="move",
                                        x=int(info.pt.x),
                                        y=int(info.pt.y),
                                        perf_time=now,
                                    )
                                )
            elif w_param == WM_MOUSEWHEEL:
                if cap_buttons or cap_wheel or wheel_up_mods or wheel_down_mods:
                    info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                    flags = int(info.flags)
                    if not self._should_ignore_injected(
                        info.dwExtraInfo,
                        flags,
                        LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED,
                    ):
                        is_injected = bool(
                            flags & (LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED)
                        )
                        delta = ctypes.c_short(
                            (int(info.mouseData) >> 16) & 0xFFFF
                        ).value
                        should_swallow = False
                        if not is_injected:
                            if delta > 0 and self._hook_mods_mask in wheel_up_mods:
                                should_swallow = True
                            elif delta < 0 and self._hook_mods_mask in wheel_down_mods:
                                should_swallow = True

                        if cap_buttons or cap_wheel or should_swallow:
                            now = time.perf_counter()
                            self._last_event_perf = now
                            self._event_queue.put_nowait(
                                RawMouseEvent(
                                    "wheel",
                                    int(info.pt.x),
                                    int(info.pt.y),
                                    now,
                                    wheel_delta=int(delta),
                                )
                            )
                        if should_swallow:
                            return 1
            elif cap_buttons or (
                w_param in (WM_XBUTTONDOWN, WM_XBUTTONUP)
                and (mouse_x_rules or self._swallowed_down_mouse_vks)
            ):
                info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                flags = int(info.flags)
                if not self._should_ignore_injected(
                    info.dwExtraInfo,
                    flags,
                    LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED,
                ):
                    is_injected = bool(
                        flags & (LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED)
                    )
                    should_swallow = False
                    if not is_injected and w_param in (WM_XBUTTONDOWN, WM_XBUTTONUP):
                        xbtn = (int(info.mouseData) >> 16) & 0xFFFF
                        xvk = (
                            VK_XBUTTON1
                            if xbtn == 1
                            else (VK_XBUTTON2 if xbtn == 2 else 0)
                        )
                        if xvk:
                            if w_param == WM_XBUTTONDOWN:
                                if (
                                    mouse_x_rules
                                    and (xvk, self._hook_mods_mask) in mouse_x_rules
                                ):
                                    self._swallowed_down_mouse_vks.add(xvk)
                                    should_swallow = True
                            elif xvk in self._swallowed_down_mouse_vks:
                                self._swallowed_down_mouse_vks.discard(xvk)
                                should_swallow = True

                    if cap_buttons or should_swallow:
                        ev = self._parse_mouse_button_event(w_param, info)
                        if ev is not None:
                            self._last_event_perf = ev.perf_time
                            self._event_queue.put_nowait(ev)
                    if should_swallow:
                        return 1

        return user32.CallNextHookEx(self._mouse_hook, n_code, w_param, l_param)

    @staticmethod
    def _parse_mouse_button_event(
        w_param: int, info: MSLLHOOKSTRUCT
    ) -> RawMouseEvent | None:
        now = time.perf_counter()
        x = int(info.pt.x)
        y = int(info.pt.y)

        if w_param == WM_LBUTTONDOWN:
            return RawMouseEvent("down", x, y, now, button="left")
        if w_param == WM_LBUTTONUP:
            return RawMouseEvent("up", x, y, now, button="left")
        if w_param == WM_RBUTTONDOWN:
            return RawMouseEvent("down", x, y, now, button="right")
        if w_param == WM_RBUTTONUP:
            return RawMouseEvent("up", x, y, now, button="right")
        if w_param == WM_MBUTTONDOWN:
            return RawMouseEvent("down", x, y, now, button="middle")
        if w_param == WM_MBUTTONUP:
            return RawMouseEvent("up", x, y, now, button="middle")
        if w_param in (WM_XBUTTONDOWN, WM_XBUTTONUP):
            xbtn = (int(info.mouseData) >> 16) & 0xFFFF
            if xbtn == 1:
                btn = "x1"
            elif xbtn == 2:
                btn = "x2"
            else:
                return None
            etype = "down" if w_param == WM_XBUTTONDOWN else "up"
            return RawMouseEvent(etype, x, y, now, button=btn)
        if w_param == WM_MOUSEWHEEL:
            delta = ctypes.c_short((int(info.mouseData) >> 16) & 0xFFFF).value
            return RawMouseEvent("wheel", x, y, now, wheel_delta=int(delta))
        return None

    def _dispatch_loop(self) -> None:
        while True:
            event = self._event_queue.get()
            if event is None:
                break

            kb_listeners: list[KeyboardListener] = []
            ms_listeners: list[MouseListener] = []
            with self._listeners_lock:
                capture_cb = (
                    self._key_capture_callback
                    if isinstance(event, RawKeyboardEvent)
                    else None
                )
                mouse_capture_cb = (
                    self._mouse_capture_callback
                    if isinstance(event, RawMouseEvent)
                    else None
                )
                if isinstance(event, RawKeyboardEvent):
                    kb_listeners = list(self._keyboard_listeners)
                else:
                    ms_listeners = list(self._mouse_listeners)

            if capture_cb is not None and isinstance(event, RawKeyboardEvent):
                try:
                    capture_cb(event)
                except Exception:
                    logger.exception("Erro no callback de captura de tecla")
                if event.is_down:
                    continue

            if (
                mouse_capture_cb is not None
                and isinstance(event, RawMouseEvent)
                and (
                    (event.event_type == "down" and event.button in ("x1", "x2"))
                    or event.event_type == "wheel"
                )
            ):
                try:
                    mouse_capture_cb(event)
                except Exception:
                    logger.exception("Erro no callback de captura de mouse")
                continue

            if isinstance(event, RawKeyboardEvent):
                for kb_listener in kb_listeners:
                    try:
                        kb_listener(event)
                    except Exception:
                        logger.exception("Erro no listener de hook")
            else:
                for ms_listener in ms_listeners:
                    try:
                        ms_listener(event)
                    except Exception:
                        logger.exception("Erro no listener de hook")
