"""Gerenciador de atalhos globais com suporte a combinações (Ctrl+F1, Shift+Esc) e captura Win32."""

from __future__ import annotations

import threading
from collections.abc import Callable

from macker.models import HotkeyBinding, HotkeyConfig
from macker.native.win32_hooks import RawKeyboardEvent, Win32HookManager
from macker.native.win32_types import (
    ALT_VKS,
    ALTGR_SYNTHETIC_LCTRL_SCANCODE,
    CTRL_VKS,
    MODIFIER_VKS,
    SHIFT_VKS,
    is_modifier_vk,
    is_vk_physically_down,
)


class GlobalHotkeyManager:
    """Escuta eventos do hook global de teclado e aciona callbacks de atalhos simples ou compostos."""

    def __init__(
        self,
        hook_manager: Win32HookManager,
        config: HotkeyConfig | None = None,
        *,
        key_state_fn: Callable[[int], bool] | None = None,
    ) -> None:
        self._hook_manager = hook_manager
        self._config = config or HotkeyConfig()
        if key_state_fn is not None:
            self._key_state_fn: Callable[[int], bool] | None = key_state_fn
        elif isinstance(hook_manager, Win32HookManager):
            self._key_state_fn = is_vk_physically_down
        else:
            self._key_state_fn = None

        self._lock = threading.Lock()
        self._paused = False
        self._pressed_vks: set[int] = set()

        self._on_record_toggle: Callable[[], None] | None = None
        self._on_play_toggle: Callable[[], None] | None = None
        self._on_autoclicker_toggle: Callable[[], None] | None = None
        self._on_emergency_stop: Callable[[], None] | None = None
        self._is_operation_active: Callable[[], bool] | None = None

        # Estado para captura direta de atalho/tecla via hook Win32
        self._capture_session_id = 0
        self._capture_held_vks: set[int] = set()
        self._binding_capture_cb: Callable[[HotkeyBinding], None] | None = None
        self._single_key_capture_cb: Callable[[RawKeyboardEvent], None] | None = None

        self._hook_manager.add_keyboard_listener(self._handle_key)

    def _reconcile_pressed_locked(self, *, exclude_vk: int | None = None) -> None:
        if self._key_state_fn is None:
            return
        for vk in list(self._pressed_vks):
            if vk == exclude_vk:
                continue
            if not self._key_state_fn(vk):
                self._pressed_vks.discard(vk)

    def get_pressed_vks(self) -> set[int]:
        """Retorna cópia reconciliada dos VKs atualmente pressionados."""
        with self._lock:
            self._reconcile_pressed_locked()
            held = set(self._pressed_vks)
            if self._key_state_fn is not None:
                for vk in MODIFIER_VKS:
                    if self._key_state_fn(vk):
                        held.add(vk)
            return held

    @property
    def config(self) -> HotkeyConfig:
        with self._lock:
            return HotkeyConfig.from_dict(self._config.to_dict())

    def set_config(self, config: HotkeyConfig) -> None:
        with self._lock:
            self._config = HotkeyConfig.from_dict(config.to_dict())

    def set_callbacks(
        self,
        *,
        on_record_toggle: Callable[[], None] | None = None,
        on_play_toggle: Callable[[], None] | None = None,
        on_autoclicker_toggle: Callable[[], None] | None = None,
        on_emergency_stop: Callable[[], None] | None = None,
        is_operation_active: Callable[[], bool] | None = None,
    ) -> None:
        with self._lock:
            self._on_record_toggle = on_record_toggle
            self._on_play_toggle = on_play_toggle
            self._on_autoclicker_toggle = on_autoclicker_toggle
            self._on_emergency_stop = on_emergency_stop
            self._is_operation_active = is_operation_active

    def pause(self) -> None:
        """Pausa temporariamente o disparo de hotkeys."""
        with self._lock:
            self._paused = True
            self._pressed_vks.clear()

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self._pressed_vks.clear()

    # --- Captura direta via hook Win32 (evita bug L/R Shift/Ctrl/Alt do Qt) ---

    def start_binding_capture(
        self, on_captured: Callable[[HotkeyBinding], None]
    ) -> int:
        """Captura a próxima combinação de atalho (ex.: Ctrl+F1 ou F8) diretamente do hook."""
        with self._lock:
            self._capture_session_id += 1
            session_id = self._capture_session_id
            self._reconcile_pressed_locked()
            pre_held = {vk for vk in self._pressed_vks if vk in MODIFIER_VKS}
            if self._key_state_fn is not None:
                pre_held |= {vk for vk in MODIFIER_VKS if self._key_state_fn(vk)}
            self._paused = True
            self._pressed_vks.clear()
            self._capture_held_vks = pre_held
            self._single_key_capture_cb = None
            self._binding_capture_cb = on_captured
            self._hook_manager.set_key_capture_callback(self._handle_capture_event)
            return session_id

    def start_single_key_capture(
        self, on_captured: Callable[[RawKeyboardEvent], None]
    ) -> int:
        """Captura qualquer tecla física (inclusive LShift/RCtrl) para o KeyEditDialog."""
        with self._lock:
            self._capture_session_id += 1
            session_id = self._capture_session_id
            self._paused = True
            self._pressed_vks.clear()
            self._capture_held_vks.clear()
            self._binding_capture_cb = None
            self._single_key_capture_cb = on_captured
            self._hook_manager.set_key_capture_callback(self._handle_capture_event)
            return session_id

    def cancel_capture(self, session_id: int | None = None) -> bool:
        with self._lock:
            if session_id is not None and session_id != self._capture_session_id:
                return False
            self._capture_session_id += 1
            self._binding_capture_cb = None
            self._single_key_capture_cb = None
            self._capture_held_vks.clear()
            self._paused = False
            self._pressed_vks.clear()
            self._hook_manager.set_key_capture_callback(None)
            return True

    @staticmethod
    def _is_altgr_synthetic_ctrl(event: RawKeyboardEvent) -> bool:
        return (
            event.vk_code == 0xA2
            and event.scan_code == ALTGR_SYNTHETIC_LCTRL_SCANCODE
        )

    def _handle_capture_event(self, event: RawKeyboardEvent) -> None:
        if self._is_altgr_synthetic_ctrl(event):
            return

        binding_result: tuple[Callable[[HotkeyBinding], None], HotkeyBinding] | None = None
        single_result: tuple[Callable[[RawKeyboardEvent], None], RawKeyboardEvent] | None = None

        with self._lock:
            if not event.is_down:
                self._capture_held_vks.discard(event.vk_code)
                return

            if event.vk_code in self._capture_held_vks:
                return
            self._capture_held_vks.add(event.vk_code)

            if self._single_key_capture_cb is not None:
                single_result = (self._single_key_capture_cb, event)
                self._single_key_capture_cb = None
                self._capture_held_vks.clear()
                self._paused = False
                self._hook_manager.set_key_capture_callback(None)
            elif self._binding_capture_cb is not None:
                if is_modifier_vk(event.vk_code):
                    # Aguarda a tecla principal da combinação (ex.: Ctrl + F1)
                    return
                ctrl = bool(self._capture_held_vks & CTRL_VKS)
                shift = bool(self._capture_held_vks & SHIFT_VKS)
                alt = bool(self._capture_held_vks & ALT_VKS)
                binding = HotkeyBinding(
                    vk_code=event.vk_code,
                    ctrl=ctrl,
                    shift=shift,
                    alt=alt,
                )
                binding_result = (self._binding_capture_cb, binding)
                self._binding_capture_cb = None
                self._capture_held_vks.clear()
                self._paused = False
                self._hook_manager.set_key_capture_callback(None)

        if single_result is not None:
            single_cb, ev = single_result
            single_cb(ev)
        elif binding_result is not None:
            bind_cb, binding = binding_result
            bind_cb(binding)

    def reopen(self) -> None:
        """Reanexa o listener de teclado após cancelamento de reinício elevado (UAC)."""
        with self._lock:
            self._paused = False
            self._pressed_vks.clear()
        self._hook_manager.add_keyboard_listener(self._handle_key)

    def close(self) -> None:
        self.cancel_capture()
        self._hook_manager.remove_keyboard_listener(self._handle_key)

    def _handle_key(self, event: RawKeyboardEvent) -> None:
        if self._is_altgr_synthetic_ctrl(event):
            return

        with self._lock:
            if not event.is_down:
                self._pressed_vks.discard(event.vk_code)
                return

            if self._paused:
                return

            self._reconcile_pressed_locked(exclude_vk=event.vk_code)
            if event.vk_code in self._pressed_vks:
                return

            self._pressed_vks.add(event.vk_code)
            ctrl = bool(self._pressed_vks & CTRL_VKS)
            shift = bool(self._pressed_vks & SHIFT_VKS)
            alt = bool(self._pressed_vks & ALT_VKS)

            # Não considera a própria tecla como modificador se ela mesma for um modificador
            if event.vk_code in CTRL_VKS:
                ctrl = False
            if event.vk_code in SHIFT_VKS:
                shift = False
            if event.vk_code in ALT_VKS:
                alt = False

            cfg = self._config
            active_check = self._is_operation_active
            em_cb = self._on_emergency_stop
            rec_cb = self._on_record_toggle
            play_cb = self._on_play_toggle
            ac_cb = self._on_autoclicker_toggle

        callback: Callable[[], None] | None = None
        if cfg.emergency_stop and cfg.emergency_stop.matches(
            event.vk_code, ctrl=ctrl, shift=shift, alt=alt
        ):
            is_active = True if active_check is None else active_check()
            if is_active:
                callback = em_cb

        if callback is None:
            if cfg.record_toggle and cfg.record_toggle.matches(
                event.vk_code, ctrl=ctrl, shift=shift, alt=alt
            ):
                callback = rec_cb
            elif cfg.play_toggle and cfg.play_toggle.matches(
                event.vk_code, ctrl=ctrl, shift=shift, alt=alt
            ):
                callback = play_cb
            elif cfg.autoclicker_toggle and cfg.autoclicker_toggle.matches(
                event.vk_code, ctrl=ctrl, shift=shift, alt=alt
            ):
                callback = ac_cb

        if callback is not None:
            callback()
