"""Gerenciador de atalhos globais com suporte a combinações (Ctrl+F1, Shift+Esc) e captura Win32."""

from __future__ import annotations

import threading
from collections.abc import Callable

from macker.models import ActivationMode, HotkeyBinding, HotkeyConfig
from macker.native.win32_hooks import (
    RawKeyboardEvent,
    RawMouseEvent,
    Win32HookManager,
)
from macker.native.win32_types import (
    ALT_VKS,
    ALTGR_SYNTHETIC_LCTRL_SCANCODE,
    CTRL_VKS,
    MODIFIER_VKS,
    SHIFT_VKS,
    VK_XBUTTON1,
    VK_XBUTTON2,
    is_modifier_vk,
    is_vk_physically_down,
)

_MOUSE_BTN_TO_VK: dict[str, int] = {
    "x1": VK_XBUTTON1,
    "x2": VK_XBUTTON2,
}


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
        self._pause_keep_emergency_stop = False
        self._pressed_vks: set[int] = set()

        self._on_record_toggle: Callable[[], None] | None = None
        self._on_play_toggle: Callable[[], None] | None = None
        self._on_autoclicker_toggle: Callable[[], None] | None = None
        self._on_emergency_stop: Callable[[], None] | None = None
        self._is_operation_active: Callable[[], bool] | None = None
        self._on_autoclicker_hold_start: Callable[[], None] | None = None
        self._on_autoclicker_hold_stop: Callable[[], None] | None = None
        self._on_play_hold_start: Callable[[], None] | None = None
        self._on_play_hold_stop: Callable[[], None] | None = None

        self._autoclicker_activation_mode: ActivationMode = "toggle"
        self._playback_activation_mode: ActivationMode = "toggle"
        self._autoclicker_hold_active = False
        self._playback_hold_active = False
        self._active_autoclicker_hold_binding: HotkeyBinding | None = None
        self._active_playback_hold_binding: HotkeyBinding | None = None

        # Estado para captura direta de atalho/tecla via hook Win32
        self._capture_session_id = 0
        self._capture_held_vks: set[int] = set()
        self._binding_capture_cb: Callable[[HotkeyBinding], None] | None = None
        self._single_key_capture_cb: Callable[[RawKeyboardEvent], None] | None = None

        self._hook_manager.add_keyboard_listener(self._handle_key)
        self._has_mouse_hook = callable(getattr(self._hook_manager, "add_mouse_listener", None))
        if self._has_mouse_hook:
            self._hook_manager.add_mouse_listener(self._handle_mouse)
        self._sync_mouse_capture_source_locked()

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

    def _set_mouse_source(self, source: str, *, buttons: bool) -> None:
        set_src = getattr(self._hook_manager, "set_mouse_capture_source", None)
        if callable(set_src):
            set_src(source, buttons=buttons, movement=False)
            return
        set_req = getattr(self._hook_manager, "set_mouse_requirement", None)
        if callable(set_req):
            if buttons:
                set_req(source, buttons=True, movement=False)
            else:
                clr_req = getattr(self._hook_manager, "clear_mouse_requirement", None)
                if callable(clr_req):
                    clr_req(source)

    def _sync_mouse_capture_source_locked(self) -> None:
        if not self._has_mouse_hook:
            return
        need_mouse = any(b.is_mouse_button for b in self._config.all_bindings())
        self._set_mouse_source("hotkeys", buttons=need_mouse)

    @property
    def is_capturing(self) -> bool:
        with self._lock:
            return (
                self._binding_capture_cb is not None
                or self._single_key_capture_cb is not None
            )

    def _clear_mouse_capture_locked(self) -> None:
        set_ms_cap = getattr(self._hook_manager, "set_mouse_capture_callback", None)
        if callable(set_ms_cap):
            set_ms_cap(None)
        if self._has_mouse_hook:
            self._set_mouse_source("hotkey_capture", buttons=False)

    def _drain_active_holds_locked(
        self, *, autoclicker: bool = True, playback: bool = True
    ) -> list[Callable[[], None]]:
        to_call: list[Callable[[], None]] = []
        if autoclicker and self._autoclicker_hold_active:
            self._autoclicker_hold_active = False
            self._active_autoclicker_hold_binding = None
            if self._on_autoclicker_hold_stop is not None:
                to_call.append(self._on_autoclicker_hold_stop)
        if playback and self._playback_hold_active:
            self._playback_hold_active = False
            self._active_playback_hold_binding = None
            if self._on_play_hold_stop is not None:
                to_call.append(self._on_play_hold_stop)
        return to_call

    def set_config(self, config: HotkeyConfig) -> None:
        with self._lock:
            self._config = HotkeyConfig.from_dict(config.to_dict())
            self._pressed_vks.clear()
            to_call = self._drain_active_holds_locked()
            self._sync_mouse_capture_source_locked()
        for cb in to_call:
            cb()

    def set_autoclicker_activation_mode(self, mode: ActivationMode) -> None:
        to_call: list[Callable[[], None]] = []
        with self._lock:
            self._autoclicker_activation_mode = "hold" if mode == "hold" else "toggle"
            if self._autoclicker_activation_mode != "hold":
                to_call = self._drain_active_holds_locked(autoclicker=True, playback=False)
        for cb in to_call:
            cb()

    def set_playback_activation_mode(self, mode: ActivationMode) -> None:
        to_call: list[Callable[[], None]] = []
        with self._lock:
            self._playback_activation_mode = "hold" if mode == "hold" else "toggle"
            if self._playback_activation_mode != "hold":
                to_call = self._drain_active_holds_locked(autoclicker=False, playback=True)
        for cb in to_call:
            cb()

    def reset_hold_states(self) -> None:
        with self._lock:
            self._autoclicker_hold_active = False
            self._playback_hold_active = False
            self._active_autoclicker_hold_binding = None
            self._active_playback_hold_binding = None

    def set_callbacks(
        self,
        *,
        on_record_toggle: Callable[[], None] | None = None,
        on_play_toggle: Callable[[], None] | None = None,
        on_autoclicker_toggle: Callable[[], None] | None = None,
        on_emergency_stop: Callable[[], None] | None = None,
        is_operation_active: Callable[[], bool] | None = None,
        on_autoclicker_hold_start: Callable[[], None] | None = None,
        on_autoclicker_hold_stop: Callable[[], None] | None = None,
        on_play_hold_start: Callable[[], None] | None = None,
        on_play_hold_stop: Callable[[], None] | None = None,
    ) -> None:
        with self._lock:
            self._on_record_toggle = on_record_toggle
            self._on_play_toggle = on_play_toggle
            self._on_autoclicker_toggle = on_autoclicker_toggle
            self._on_emergency_stop = on_emergency_stop
            self._is_operation_active = is_operation_active
            self._on_autoclicker_hold_start = on_autoclicker_hold_start
            self._on_autoclicker_hold_stop = on_autoclicker_hold_stop
            self._on_play_hold_start = on_play_hold_start
            self._on_play_hold_stop = on_play_hold_stop

    def pause(self, *, keep_emergency_stop: bool = False) -> None:
        """Pausa temporariamente o disparo de hotkeys (opcionalmente preservando kill-switch)."""
        with self._lock:
            self._paused = True
            self._pause_keep_emergency_stop = bool(keep_emergency_stop)
            self._pressed_vks.clear()
            to_call = self._drain_active_holds_locked()
        for cb in to_call:
            cb()

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self._pause_keep_emergency_stop = False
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
            self._pause_keep_emergency_stop = False
            self._pressed_vks.clear()
            to_call = self._drain_active_holds_locked()
            self._capture_held_vks = pre_held
            self._single_key_capture_cb = None
            self._binding_capture_cb = on_captured
            self._hook_manager.set_key_capture_callback(self._handle_capture_event)
            set_ms_cap = getattr(self._hook_manager, "set_mouse_capture_callback", None)
            if callable(set_ms_cap):
                set_ms_cap(self._handle_mouse_capture_event)
            if self._has_mouse_hook:
                self._set_mouse_source("hotkey_capture", buttons=True)
        for cb in to_call:
            cb()
        return session_id

    def start_single_key_capture(
        self, on_captured: Callable[[RawKeyboardEvent], None]
    ) -> int:
        """Captura qualquer tecla física (inclusive LShift/RCtrl) para o KeyEditDialog."""
        with self._lock:
            self._capture_session_id += 1
            session_id = self._capture_session_id
            self._paused = True
            self._pause_keep_emergency_stop = False
            self._pressed_vks.clear()
            to_call = self._drain_active_holds_locked()
            self._capture_held_vks.clear()
            self._binding_capture_cb = None
            self._single_key_capture_cb = on_captured
            self._hook_manager.set_key_capture_callback(self._handle_capture_event)
            self._clear_mouse_capture_locked()
        for cb in to_call:
            cb()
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
            self._pause_keep_emergency_stop = False
            self._pressed_vks.clear()
            self._hook_manager.set_key_capture_callback(None)
            self._clear_mouse_capture_locked()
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
                self._capture_session_id += 1
                self._single_key_capture_cb = None
                self._capture_held_vks.clear()
                self._paused = False
                self._hook_manager.set_key_capture_callback(None)
                self._clear_mouse_capture_locked()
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
                self._capture_session_id += 1
                self._binding_capture_cb = None
                self._capture_held_vks.clear()
                self._paused = False
                self._hook_manager.set_key_capture_callback(None)
                self._clear_mouse_capture_locked()

        if single_result is not None:
            single_cb, ev = single_result
            single_cb(ev)
        elif binding_result is not None:
            bind_cb, binding = binding_result
            bind_cb(binding)

    def _handle_mouse_capture_event(self, event: RawMouseEvent) -> None:
        if event.event_type != "down" or event.button not in _MOUSE_BTN_TO_VK:
            return
        vk = _MOUSE_BTN_TO_VK[event.button]
        binding_result: tuple[Callable[[HotkeyBinding], None], HotkeyBinding] | None = None
        with self._lock:
            if self._binding_capture_cb is None:
                self._clear_mouse_capture_locked()
                return
            ctrl = bool(self._capture_held_vks & CTRL_VKS)
            shift = bool(self._capture_held_vks & SHIFT_VKS)
            alt = bool(self._capture_held_vks & ALT_VKS)
            if self._key_state_fn is not None:
                ctrl = ctrl or any(self._key_state_fn(v) for v in CTRL_VKS)
                shift = shift or any(self._key_state_fn(v) for v in SHIFT_VKS)
                alt = alt or any(self._key_state_fn(v) for v in ALT_VKS)
            binding = HotkeyBinding(vk_code=vk, ctrl=ctrl, shift=shift, alt=alt)
            binding_result = (self._binding_capture_cb, binding)
            self._capture_session_id += 1
            self._binding_capture_cb = None
            self._capture_held_vks.clear()
            self._paused = False
            self._hook_manager.set_key_capture_callback(None)
            self._clear_mouse_capture_locked()
        if binding_result is not None:
            binding_result[0](binding_result[1])

    def _is_binding_physically_down(self, binding: HotkeyBinding) -> bool:
        if self._key_state_fn is None:
            return True
        if not self._key_state_fn(binding.vk_code):
            return False
        if binding.ctrl and not any(self._key_state_fn(v) for v in CTRL_VKS):
            return False
        if binding.shift and not any(self._key_state_fn(v) for v in SHIFT_VKS):
            return False
        if binding.alt and not any(self._key_state_fn(v) for v in ALT_VKS):
            return False
        return True

    def reconcile_hold_states(self, *, skip_autoclicker_vk: int | None = None) -> None:
        """Detecta KeyUp/MouseUp perdido (ex.: UAC/Alt+Tab) via GetAsyncKeyState."""
        if self._key_state_fn is None:
            return
        to_call: list[Callable[[], None]] = []
        with self._lock:
            if (
                self._autoclicker_hold_active
                and self._active_autoclicker_hold_binding is not None
            ):
                b = self._active_autoclicker_hold_binding
                if skip_autoclicker_vk is None or b.vk_code != skip_autoclicker_vk:
                    if not self._is_binding_physically_down(b):
                        self._autoclicker_hold_active = False
                        self._active_autoclicker_hold_binding = None
                        if self._on_autoclicker_hold_stop is not None:
                            to_call.append(self._on_autoclicker_hold_stop)
            if (
                self._playback_hold_active
                and self._active_playback_hold_binding is not None
            ):
                b = self._active_playback_hold_binding
                if not self._is_binding_physically_down(b):
                    self._playback_hold_active = False
                    self._active_playback_hold_binding = None
                    if self._on_play_hold_stop is not None:
                        to_call.append(self._on_play_hold_stop)
        for cb in to_call:
            cb()

    def reopen(self) -> None:
        """Reanexa o listener de teclado/mouse após cancelamento de reinício elevado (UAC)."""
        with self._lock:
            self._paused = False
            self._pause_keep_emergency_stop = False
            self._pressed_vks.clear()
            self._autoclicker_hold_active = False
            self._playback_hold_active = False
            self._active_autoclicker_hold_binding = None
            self._active_playback_hold_binding = None
            self._sync_mouse_capture_source_locked()
        self._hook_manager.add_keyboard_listener(self._handle_key)
        if self._has_mouse_hook:
            self._hook_manager.add_mouse_listener(self._handle_mouse)

    def close(self) -> None:
        to_call: list[Callable[[], None]] = []
        try:
            with self._lock:
                to_call = self._drain_active_holds_locked()
            self.cancel_capture()
            self._hook_manager.remove_keyboard_listener(self._handle_key)
            if self._has_mouse_hook:
                rm_ms = getattr(self._hook_manager, "remove_mouse_listener", None)
                if callable(rm_ms):
                    rm_ms(self._handle_mouse)
                self._set_mouse_source("hotkeys", buttons=False)
        finally:
            for cb in to_call:
                cb()

    def _release_holds_for_vk_locked(self, vk_code: int) -> list[Callable[[], None]]:
        to_call: list[Callable[[], None]] = []
        if (
            self._autoclicker_hold_active
            and self._active_autoclicker_hold_binding is not None
        ):
            b = self._active_autoclicker_hold_binding
            lost_main = vk_code == b.vk_code
            lost_ctrl = b.ctrl and vk_code in CTRL_VKS and not (self._pressed_vks & CTRL_VKS)
            lost_shift = b.shift and vk_code in SHIFT_VKS and not (self._pressed_vks & SHIFT_VKS)
            lost_alt = b.alt and vk_code in ALT_VKS and not (self._pressed_vks & ALT_VKS)
            if lost_main or lost_ctrl or lost_shift or lost_alt:
                self._autoclicker_hold_active = False
                self._active_autoclicker_hold_binding = None
                if self._on_autoclicker_hold_stop is not None:
                    to_call.append(self._on_autoclicker_hold_stop)

        if (
            self._playback_hold_active
            and self._active_playback_hold_binding is not None
        ):
            b = self._active_playback_hold_binding
            lost_main = vk_code == b.vk_code
            lost_ctrl = b.ctrl and vk_code in CTRL_VKS and not (self._pressed_vks & CTRL_VKS)
            lost_shift = b.shift and vk_code in SHIFT_VKS and not (self._pressed_vks & SHIFT_VKS)
            lost_alt = b.alt and vk_code in ALT_VKS and not (self._pressed_vks & ALT_VKS)
            if lost_main or lost_ctrl or lost_shift or lost_alt:
                self._playback_hold_active = False
                self._active_playback_hold_binding = None
                if self._on_play_hold_stop is not None:
                    to_call.append(self._on_play_hold_stop)
        return to_call

    def _handle_mouse(self, event: RawMouseEvent) -> None:
        if event.event_type not in ("down", "up") or event.button not in _MOUSE_BTN_TO_VK:
            return
        vk = _MOUSE_BTN_TO_VK[event.button]
        self._dispatch_trigger_vk(vk, is_down=(event.event_type == "down"))

    def _handle_key(self, event: RawKeyboardEvent) -> None:
        if self._is_altgr_synthetic_ctrl(event):
            return
        self._dispatch_trigger_vk(event.vk_code, is_down=event.is_down)

    def _dispatch_trigger_vk(self, vk_code: int, *, is_down: bool) -> None:
        with self._lock:
            if not is_down:
                self._pressed_vks.discard(vk_code)
                stop_cbs = self._release_holds_for_vk_locked(vk_code)
                if stop_cbs:
                    callbacks_to_run = stop_cbs
                else:
                    return
            else:
                if self._paused and not self._pause_keep_emergency_stop:
                    return

                self._reconcile_pressed_locked(exclude_vk=vk_code)
                if vk_code in self._pressed_vks:
                    return

                self._pressed_vks.add(vk_code)
                ctrl = bool(self._pressed_vks & CTRL_VKS)
                shift = bool(self._pressed_vks & SHIFT_VKS)
                alt = bool(self._pressed_vks & ALT_VKS)

                if vk_code in CTRL_VKS:
                    ctrl = False
                if vk_code in SHIFT_VKS:
                    shift = False
                if vk_code in ALT_VKS:
                    alt = False

                cfg = self._config
                active_check = self._is_operation_active
                callbacks_to_run = []

                if cfg.emergency_stop and cfg.emergency_stop.matches(
                    vk_code, ctrl=ctrl, shift=shift, alt=alt
                ):
                    is_active = True if active_check is None else active_check()
                    if is_active and self._on_emergency_stop is not None:
                        callbacks_to_run.append(self._on_emergency_stop)

                if self._paused:
                    pass
                elif not callbacks_to_run:
                    if cfg.record_toggle and cfg.record_toggle.matches(
                        vk_code, ctrl=ctrl, shift=shift, alt=alt
                    ):
                        if self._on_record_toggle is not None:
                            callbacks_to_run.append(self._on_record_toggle)
                    elif cfg.play_toggle and cfg.play_toggle.matches(
                        vk_code, ctrl=ctrl, shift=shift, alt=alt
                    ):
                        if self._playback_activation_mode == "hold":
                            if not self._playback_hold_active:
                                self._playback_hold_active = True
                                self._active_playback_hold_binding = cfg.play_toggle
                                if self._on_play_hold_start is not None:
                                    callbacks_to_run.append(self._on_play_hold_start)
                        elif self._on_play_toggle is not None:
                            callbacks_to_run.append(self._on_play_toggle)
                    elif cfg.autoclicker_toggle and cfg.autoclicker_toggle.matches(
                        vk_code, ctrl=ctrl, shift=shift, alt=alt
                    ):
                        if self._autoclicker_activation_mode == "hold":
                            if not self._autoclicker_hold_active:
                                self._autoclicker_hold_active = True
                                self._active_autoclicker_hold_binding = cfg.autoclicker_toggle
                                if self._on_autoclicker_hold_start is not None:
                                    callbacks_to_run.append(self._on_autoclicker_hold_start)
                        elif self._on_autoclicker_toggle is not None:
                            callbacks_to_run.append(self._on_autoclicker_toggle)

        for cb in callbacks_to_run:
            cb()
