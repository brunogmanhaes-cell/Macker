"""Gerenciador de atalhos globais com suporte a combinações, scroll wheel, duplo-toque, swallow e dinâmicos."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence

from macker.models import (
    ActivationMode,
    DynamicHotkeyBinding,
    HotkeyBinding,
    HotkeyConfig,
    HotkeyTriggerKind,
)
from macker.models.key_names import MOUSE_TRIGGER_VKS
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

_MOD_CTRL_MASK = 1
_MOD_SHIFT_MASK = 2
_MOD_ALT_MASK = 4

_STANDARD_SWALLOW_SLOTS: tuple[str, ...] = (
    "record_toggle",
    "play_toggle",
    "autoclicker_toggle",
)

TriggerSignature = tuple[HotkeyTriggerKind, int, bool, bool, bool, bool]


def _binding_mod_mask(binding: HotkeyBinding) -> int:
    mask = 0
    if binding.ctrl:
        mask |= _MOD_CTRL_MASK
    if binding.shift:
        mask |= _MOD_SHIFT_MASK
    if binding.alt:
        mask |= _MOD_ALT_MASK
    return mask


def _copy_dynamic_binding(item: DynamicHotkeyBinding) -> DynamicHotkeyBinding:
    copied = DynamicHotkeyBinding.from_dict(item.to_dict())
    if copied is not None:
        return copied
    return item


def _make_dynamic_callback(
    cb: Callable[[DynamicHotkeyBinding], None],
    item: DynamicHotkeyBinding,
) -> Callable[[], None]:
    def _invoke() -> None:
        cb(item)

    return _invoke


class GlobalHotkeyManager:
    """Escuta eventos do hook global de teclado/mouse e aciona callbacks de atalhos."""

    def __init__(
        self,
        hook_manager: Win32HookManager,
        config: HotkeyConfig | None = None,
        *,
        key_state_fn: Callable[[int], bool] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._hook_manager = hook_manager
        self._config = config or HotkeyConfig()
        self._clock = clock
        if key_state_fn is not None:
            self._key_state_fn: Callable[[int], bool] | None = key_state_fn
        elif isinstance(hook_manager, Win32HookManager):
            self._key_state_fn = is_vk_physically_down
        else:
            self._key_state_fn = None

        self._lock = threading.Lock()
        self._paused = False
        self._closed = False
        self._pause_keep_emergency_stop = False
        self._pressed_vks: set[int] = set()
        self._dynamic_bindings: list[DynamicHotkeyBinding] = []
        self._last_tap_time: dict[TriggerSignature, float] = {}

        self._on_record_toggle: Callable[[], None] | None = None
        self._on_play_toggle: Callable[[], None] | None = None
        self._on_autoclicker_toggle: Callable[[], None] | None = None
        self._on_emergency_stop: Callable[[], None] | None = None
        self._is_operation_active: Callable[[], bool] | None = None
        self._on_autoclicker_hold_start: Callable[[], None] | None = None
        self._on_autoclicker_hold_stop: Callable[[], None] | None = None
        self._on_play_hold_start: Callable[[], None] | None = None
        self._on_play_hold_stop: Callable[[], None] | None = None
        self._on_dynamic_trigger: Callable[[DynamicHotkeyBinding], None] | None = None
        self._on_dynamic_hold_start: Callable[[DynamicHotkeyBinding], None] | None = None
        self._on_dynamic_hold_stop: Callable[[DynamicHotkeyBinding], None] | None = None

        self._autoclicker_activation_mode: ActivationMode = "toggle"
        self._playback_activation_mode: ActivationMode = "toggle"
        self._autoclicker_hold_active = False
        self._playback_hold_active = False
        self._active_autoclicker_hold_binding: HotkeyBinding | None = None
        self._active_playback_hold_binding: HotkeyBinding | None = None
        self._active_dynamic_holds: dict[str, DynamicHotkeyBinding] = {}

        # Estado para captura direta de atalho/tecla via hook Win32
        self._capture_session_id = 0
        self._capture_held_vks: set[int] = set()
        self._binding_capture_cb: Callable[[HotkeyBinding], None] | None = None
        self._single_key_capture_cb: Callable[[RawKeyboardEvent], None] | None = None

        self._hook_manager.add_keyboard_listener(self._handle_key)
        self._has_mouse_hook = callable(getattr(self._hook_manager, "add_mouse_listener", None))
        if self._has_mouse_hook:
            self._hook_manager.add_mouse_listener(self._handle_mouse)
        with self._lock:
            self._sync_mouse_capture_source_locked()
            self._sync_swallow_rules_locked()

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

    def _set_mouse_source(
        self, source: str, *, buttons: bool, wheel: bool = False
    ) -> None:
        set_src = getattr(self._hook_manager, "set_mouse_capture_source", None)
        if callable(set_src):
            try:
                set_src(source, buttons=buttons, movement=False, wheel=wheel)
            except TypeError:
                set_src(source, buttons=buttons, movement=False)
            return
        set_req = getattr(self._hook_manager, "set_mouse_requirement", None)
        if callable(set_req):
            if buttons or wheel:
                try:
                    set_req(
                        source,
                        buttons=buttons,
                        movement=False,
                        wheel=wheel,
                        throttle_ms=10,
                    )
                except TypeError:
                    try:
                        set_req(
                            source,
                            buttons=buttons,
                            movement=False,
                            throttle_ms=10,
                        )
                    except TypeError:
                        set_req(source, buttons=buttons, movement=False)
            else:
                clr_req = getattr(self._hook_manager, "clear_mouse_requirement", None)
                if callable(clr_req):
                    clr_req(source)
                else:
                    try:
                        set_req(
                            source,
                            buttons=False,
                            movement=False,
                            wheel=False,
                            throttle_ms=10,
                        )
                    except TypeError:
                        set_req(source, buttons=False, movement=False)

    def _sync_mouse_capture_source_locked(self) -> None:
        if not self._has_mouse_hook:
            return
        all_active_bindings = [
            *self._config.all_bindings(),
            *(item.binding for item in self._dynamic_bindings),
        ]
        need_buttons = any(b.is_mouse_button for b in all_active_bindings)
        need_wheel = any(b.is_wheel_trigger for b in all_active_bindings)
        self._set_mouse_source("hotkeys", buttons=need_buttons, wheel=need_wheel)

    def _sync_swallow_rules_locked(self) -> None:
        set_swallow = getattr(self._hook_manager, "set_swallow_rules", None)
        if not callable(set_swallow):
            return
        capturing = (
            self._binding_capture_cb is not None
            or self._single_key_capture_cb is not None
        )
        if self._closed or self._paused or capturing:
            try:
                set_swallow((), (), wheel_up_mods=(), wheel_down_mods=())
            except TypeError:
                set_swallow((), ())
            return

        kb_rules: set[tuple[int, int]] = set()
        mouse_x_rules: set[tuple[int, int]] = set()
        wheel_up_mods: set[int] = set()
        wheel_down_mods: set[int] = set()

        bindings_to_eval: list[HotkeyBinding] = []
        # NUNCA inclui emergency_stop nas regras de swallow
        for slot_name in _STANDARD_SWALLOW_SLOTS:
            b = getattr(self._config, slot_name, None)
            if b is not None:
                bindings_to_eval.append(b)
        for item in self._dynamic_bindings:
            if item.enabled:
                bindings_to_eval.append(item.binding)

        for binding in bindings_to_eval:
            if not binding.swallow:
                continue
            mask = _binding_mod_mask(binding)
            if binding.trigger_kind == "wheel_up":
                wheel_up_mods.add(mask)
            elif binding.trigger_kind == "wheel_down":
                wheel_down_mods.add(mask)
            elif binding.is_mouse_button or binding.trigger_kind == "mouse_x":
                mouse_x_rules.add((binding.vk_code, mask))
            else:
                kb_rules.add((binding.vk_code, mask))

        try:
            set_swallow(
                kb_rules,
                mouse_x_rules,
                wheel_up_mods=wheel_up_mods,
                wheel_down_mods=wheel_down_mods,
            )
        except TypeError:
            set_swallow(kb_rules, mouse_x_rules)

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
            self._set_mouse_source("hotkey_capture", buttons=False, wheel=False)

    def _drain_active_holds_locked(
        self,
        *,
        autoclicker: bool = True,
        playback: bool = True,
        dynamic: bool = True,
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
        if dynamic and self._active_dynamic_holds:
            items = list(self._active_dynamic_holds.values())
            self._active_dynamic_holds.clear()
            if self._on_dynamic_hold_stop is not None:
                stop_cb = self._on_dynamic_hold_stop
                for item in items:
                    copied = _copy_dynamic_binding(item)
                    to_call.append(_make_dynamic_callback(stop_cb, copied))
        return to_call

    def set_config(self, config: HotkeyConfig) -> None:
        with self._lock:
            self._config = HotkeyConfig.from_dict(config.to_dict())
            self._pressed_vks.clear()
            self._last_tap_time.clear()
            to_call = self._drain_active_holds_locked(
                autoclicker=True, playback=True, dynamic=False
            )
            self._sync_mouse_capture_source_locked()
            self._sync_swallow_rules_locked()
        for cb in to_call:
            cb()

    def set_dynamic_bindings(self, bindings: Sequence[DynamicHotkeyBinding]) -> None:
        """Atualiza os atalhos dinâmicos habilitados (cópia profunda, drena holds removidos)."""
        sanitized: list[DynamicHotkeyBinding] = []
        seen_ids: set[str] = set()
        for raw in bindings:
            if not isinstance(raw, DynamicHotkeyBinding):
                continue
            copied = DynamicHotkeyBinding.from_dict(raw.to_dict())
            if copied is None or not copied.enabled:
                continue
            if copied.id in seen_ids:
                continue
            seen_ids.add(copied.id)
            sanitized.append(copied)

        new_sigs = {item.id: item.binding.trigger_signature() for item in sanitized}
        to_call: list[Callable[[], None]] = []
        with self._lock:
            self._dynamic_bindings = sanitized
            self._last_tap_time.clear()
            for item_id in list(self._active_dynamic_holds):
                held_item = self._active_dynamic_holds[item_id]
                if new_sigs.get(item_id) != held_item.binding.trigger_signature():
                    self._active_dynamic_holds.pop(item_id, None)
                    if self._on_dynamic_hold_stop is not None:
                        stop_cb = self._on_dynamic_hold_stop
                        copied_held = _copy_dynamic_binding(held_item)
                        to_call.append(_make_dynamic_callback(stop_cb, copied_held))
            self._sync_mouse_capture_source_locked()
            self._sync_swallow_rules_locked()
        for cb in to_call:
            cb()

    def set_autoclicker_activation_mode(self, mode: ActivationMode) -> None:
        to_call: list[Callable[[], None]] = []
        with self._lock:
            self._autoclicker_activation_mode = "hold" if mode == "hold" else "toggle"
            if self._autoclicker_activation_mode != "hold":
                to_call = self._drain_active_holds_locked(
                    autoclicker=True, playback=False, dynamic=False
                )
        for cb in to_call:
            cb()

    def set_playback_activation_mode(self, mode: ActivationMode) -> None:
        to_call: list[Callable[[], None]] = []
        with self._lock:
            self._playback_activation_mode = "hold" if mode == "hold" else "toggle"
            if self._playback_activation_mode != "hold":
                to_call = self._drain_active_holds_locked(
                    autoclicker=False, playback=True, dynamic=False
                )
        for cb in to_call:
            cb()

    def reset_hold_states(self) -> None:
        with self._lock:
            self._autoclicker_hold_active = False
            self._playback_hold_active = False
            self._active_autoclicker_hold_binding = None
            self._active_playback_hold_binding = None
            self._active_dynamic_holds.clear()
            self._last_tap_time.clear()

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
        on_dynamic_trigger: Callable[[DynamicHotkeyBinding], None] | None = None,
        on_dynamic_hold_start: Callable[[DynamicHotkeyBinding], None] | None = None,
        on_dynamic_hold_stop: Callable[[DynamicHotkeyBinding], None] | None = None,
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
            self._on_dynamic_trigger = on_dynamic_trigger
            self._on_dynamic_hold_start = on_dynamic_hold_start
            self._on_dynamic_hold_stop = on_dynamic_hold_stop

    def pause(self, *, keep_emergency_stop: bool = False) -> None:
        """Pausa temporariamente o disparo de hotkeys (opcionalmente preservando kill-switch)."""
        with self._lock:
            self._paused = True
            self._pause_keep_emergency_stop = bool(keep_emergency_stop)
            self._pressed_vks.clear()
            self._last_tap_time.clear()
            to_call = self._drain_active_holds_locked()
            self._sync_swallow_rules_locked()
        for cb in to_call:
            cb()

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self._pause_keep_emergency_stop = False
            self._pressed_vks.clear()
            self._sync_swallow_rules_locked()

    # --- Captura direta via hook Win32 (evita bug L/R Shift/Ctrl/Alt do Qt) ---

    def start_binding_capture(
        self, on_captured: Callable[[HotkeyBinding], None]
    ) -> int:
        """Captura a próxima combinação de atalho (ex.: Ctrl+F1, X1 ou Wheel Up) via hook."""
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
            self._last_tap_time.clear()
            to_call = self._drain_active_holds_locked()
            self._capture_held_vks = pre_held
            self._single_key_capture_cb = None
            self._binding_capture_cb = on_captured
            self._hook_manager.set_key_capture_callback(self._handle_capture_event)
            set_ms_cap = getattr(self._hook_manager, "set_mouse_capture_callback", None)
            if callable(set_ms_cap):
                set_ms_cap(self._handle_mouse_capture_event)
            if self._has_mouse_hook:
                self._set_mouse_source("hotkey_capture", buttons=True, wheel=True)
            self._sync_swallow_rules_locked()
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
            self._last_tap_time.clear()
            to_call = self._drain_active_holds_locked()
            self._capture_held_vks.clear()
            self._binding_capture_cb = None
            self._single_key_capture_cb = on_captured
            self._hook_manager.set_key_capture_callback(self._handle_capture_event)
            self._clear_mouse_capture_locked()
            self._sync_swallow_rules_locked()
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
            self._sync_swallow_rules_locked()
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
                self._sync_swallow_rules_locked()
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
                self._sync_swallow_rules_locked()

        if single_result is not None:
            single_cb, ev = single_result
            single_cb(ev)
        elif binding_result is not None:
            bind_cb, binding = binding_result
            bind_cb(binding)

    def _handle_mouse_capture_event(self, event: RawMouseEvent) -> None:
        if event.event_type == "wheel":
            if event.wheel_delta > 0:
                trigger_kind: HotkeyTriggerKind = "wheel_up"
            elif event.wheel_delta < 0:
                trigger_kind = "wheel_down"
            else:
                return
            vk = 0
        elif event.event_type == "down" and event.button in _MOUSE_BTN_TO_VK:
            trigger_kind = "mouse_x"
            vk = _MOUSE_BTN_TO_VK[event.button]
        else:
            return

        binding_result: tuple[Callable[[HotkeyBinding], None], HotkeyBinding] | None = None
        with self._lock:
            if self._binding_capture_cb is None:
                self._clear_mouse_capture_locked()
                self._sync_swallow_rules_locked()
                return
            ctrl = bool(self._capture_held_vks & CTRL_VKS)
            shift = bool(self._capture_held_vks & SHIFT_VKS)
            alt = bool(self._capture_held_vks & ALT_VKS)
            if self._key_state_fn is not None:
                ctrl = ctrl or any(self._key_state_fn(v) for v in CTRL_VKS)
                shift = shift or any(self._key_state_fn(v) for v in SHIFT_VKS)
                alt = alt or any(self._key_state_fn(v) for v in ALT_VKS)
            binding = HotkeyBinding(
                vk_code=vk,
                ctrl=ctrl,
                shift=shift,
                alt=alt,
                trigger_kind=trigger_kind,
            )
            binding_result = (self._binding_capture_cb, binding)
            self._capture_session_id += 1
            self._binding_capture_cb = None
            self._capture_held_vks.clear()
            self._paused = False
            self._hook_manager.set_key_capture_callback(None)
            self._clear_mouse_capture_locked()
            self._sync_swallow_rules_locked()
        if binding_result is not None:
            binding_result[0](binding_result[1])

    def _is_binding_physically_down(self, binding: HotkeyBinding) -> bool:
        if binding.is_wheel_trigger:
            return False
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
            for item_id in list(self._active_dynamic_holds):
                held_item = self._active_dynamic_holds[item_id]
                if not self._is_binding_physically_down(held_item.binding):
                    self._active_dynamic_holds.pop(item_id, None)
                    if self._on_dynamic_hold_stop is not None:
                        stop_cb = self._on_dynamic_hold_stop
                        copied_held = _copy_dynamic_binding(held_item)
                        to_call.append(_make_dynamic_callback(stop_cb, copied_held))
        for cb in to_call:
            cb()

    def reopen(self) -> None:
        """Reanexa o listener de teclado/mouse após cancelamento de reinício elevado (UAC)."""
        with self._lock:
            self._closed = False
            self._paused = False
            self._pause_keep_emergency_stop = False
            self._pressed_vks.clear()
            self._last_tap_time.clear()
            self._autoclicker_hold_active = False
            self._playback_hold_active = False
            self._active_autoclicker_hold_binding = None
            self._active_playback_hold_binding = None
            self._active_dynamic_holds.clear()
            self._sync_mouse_capture_source_locked()
            self._sync_swallow_rules_locked()
        self._hook_manager.add_keyboard_listener(self._handle_key)
        if self._has_mouse_hook:
            self._hook_manager.add_mouse_listener(self._handle_mouse)

    def close(self) -> None:
        to_call: list[Callable[[], None]] = []
        try:
            with self._lock:
                self._closed = True
                to_call = self._drain_active_holds_locked()
                self._sync_swallow_rules_locked()
            self.cancel_capture()
            self._hook_manager.remove_keyboard_listener(self._handle_key)
            if self._has_mouse_hook:
                rm_ms = getattr(self._hook_manager, "remove_mouse_listener", None)
                if callable(rm_ms):
                    rm_ms(self._handle_mouse)
                self._set_mouse_source("hotkeys", buttons=False, wheel=False)
            with self._lock:
                self._sync_swallow_rules_locked()
        finally:
            for cb in to_call:
                cb()

    def _check_double_tap_locked(self, binding: HotkeyBinding, now: float) -> bool:
        if not binding.double_tap:
            return True
        sig = binding.trigger_signature()
        prev = self._last_tap_time.get(sig)
        window_s = binding.double_tap_window_ms / 1000.0
        if prev is not None and 0.0 <= (now - prev) <= window_s:
            self._last_tap_time.pop(sig, None)
            return True
        self._last_tap_time[sig] = now
        return False

    def _binding_lost_by_vk_locked(self, binding: HotkeyBinding, vk_code: int) -> bool:
        lost_main = vk_code == binding.vk_code
        lost_ctrl = (
            binding.ctrl
            and vk_code in CTRL_VKS
            and not (self._pressed_vks & CTRL_VKS)
        )
        lost_shift = (
            binding.shift
            and vk_code in SHIFT_VKS
            and not (self._pressed_vks & SHIFT_VKS)
        )
        lost_alt = (
            binding.alt
            and vk_code in ALT_VKS
            and not (self._pressed_vks & ALT_VKS)
        )
        return lost_main or lost_ctrl or lost_shift or lost_alt

    def _release_holds_for_vk_locked(self, vk_code: int) -> list[Callable[[], None]]:
        to_call: list[Callable[[], None]] = []
        if (
            self._autoclicker_hold_active
            and self._active_autoclicker_hold_binding is not None
            and self._binding_lost_by_vk_locked(
                self._active_autoclicker_hold_binding, vk_code
            )
        ):
            self._autoclicker_hold_active = False
            self._active_autoclicker_hold_binding = None
            if self._on_autoclicker_hold_stop is not None:
                to_call.append(self._on_autoclicker_hold_stop)

        if (
            self._playback_hold_active
            and self._active_playback_hold_binding is not None
            and self._binding_lost_by_vk_locked(
                self._active_playback_hold_binding, vk_code
            )
        ):
            self._playback_hold_active = False
            self._active_playback_hold_binding = None
            if self._on_play_hold_stop is not None:
                to_call.append(self._on_play_hold_stop)

        for item_id in list(self._active_dynamic_holds):
            held_item = self._active_dynamic_holds[item_id]
            if self._binding_lost_by_vk_locked(held_item.binding, vk_code):
                self._active_dynamic_holds.pop(item_id, None)
                if self._on_dynamic_hold_stop is not None:
                    stop_cb = self._on_dynamic_hold_stop
                    copied_held = _copy_dynamic_binding(held_item)
                    to_call.append(_make_dynamic_callback(stop_cb, copied_held))
        return to_call

    def _handle_mouse(self, event: RawMouseEvent) -> None:
        if event.event_type == "wheel":
            if event.wheel_delta > 0:
                trigger_kind: HotkeyTriggerKind = "wheel_up"
            elif event.wheel_delta < 0:
                trigger_kind = "wheel_down"
            else:
                return
            self._dispatch_trigger(trigger_kind, 0, is_down=True)
            return
        if event.event_type not in ("down", "up") or event.button not in _MOUSE_BTN_TO_VK:
            return
        vk = _MOUSE_BTN_TO_VK[event.button]
        self._dispatch_trigger("mouse_x", vk, is_down=(event.event_type == "down"))

    def _handle_key(self, event: RawKeyboardEvent) -> None:
        if self._is_altgr_synthetic_ctrl(event):
            return
        self._dispatch_trigger("key", event.vk_code, is_down=event.is_down)

    def _dispatch_trigger_vk(self, vk_code: int, *, is_down: bool) -> None:
        trigger_kind: HotkeyTriggerKind = (
            "mouse_x" if vk_code in MOUSE_TRIGGER_VKS else "key"
        )
        self._dispatch_trigger(trigger_kind, vk_code, is_down=is_down)

    def _dispatch_trigger(
        self,
        trigger_kind: HotkeyTriggerKind,
        vk_code: int,
        *,
        is_down: bool,
    ) -> None:
        is_wheel = trigger_kind in ("wheel_up", "wheel_down")
        callbacks_to_run: list[Callable[[], None]] = []

        with self._lock:
            if not is_down:
                self._pressed_vks.discard(vk_code)
                callbacks_to_run = self._release_holds_for_vk_locked(vk_code)
                if not callbacks_to_run:
                    return
            else:
                if self._paused and not self._pause_keep_emergency_stop:
                    return

                self._reconcile_pressed_locked(exclude_vk=None if is_wheel else vk_code)
                if not is_wheel:
                    if vk_code in self._pressed_vks:
                        return
                    self._pressed_vks.add(vk_code)

                ctrl = bool(self._pressed_vks & CTRL_VKS)
                shift = bool(self._pressed_vks & SHIFT_VKS)
                alt = bool(self._pressed_vks & ALT_VKS)

                if is_wheel and self._key_state_fn is not None:
                    ctrl = ctrl or any(self._key_state_fn(v) for v in CTRL_VKS)
                    shift = shift or any(self._key_state_fn(v) for v in SHIFT_VKS)
                    alt = alt or any(self._key_state_fn(v) for v in ALT_VKS)

                if not is_wheel:
                    if vk_code in CTRL_VKS:
                        ctrl = False
                    if vk_code in SHIFT_VKS:
                        shift = False
                    if vk_code in ALT_VKS:
                        alt = False

                now = self._clock()
                cfg = self._config
                active_check = self._is_operation_active

                # emergency_stop sempre avaliado PRIMEIRO (mesmo pausado se keep_emergency_stop)
                if cfg.emergency_stop and cfg.emergency_stop.matches_trigger(
                    trigger_kind, vk_code, ctrl=ctrl, shift=shift, alt=alt
                ):
                    if self._check_double_tap_locked(cfg.emergency_stop, now):
                        is_active = True if active_check is None else active_check()
                        if is_active and self._on_emergency_stop is not None:
                            callbacks_to_run.append(self._on_emergency_stop)

                if not self._paused and not callbacks_to_run:
                    matched_standard = False
                    if cfg.record_toggle and cfg.record_toggle.matches_trigger(
                        trigger_kind, vk_code, ctrl=ctrl, shift=shift, alt=alt
                    ):
                        matched_standard = True
                        if (
                            self._check_double_tap_locked(cfg.record_toggle, now)
                            and self._on_record_toggle is not None
                        ):
                            callbacks_to_run.append(self._on_record_toggle)
                    elif cfg.play_toggle and cfg.play_toggle.matches_trigger(
                        trigger_kind, vk_code, ctrl=ctrl, shift=shift, alt=alt
                    ):
                        matched_standard = True
                        if self._check_double_tap_locked(cfg.play_toggle, now):
                            if self._playback_activation_mode == "hold" and not is_wheel:
                                if not self._playback_hold_active:
                                    self._playback_hold_active = True
                                    self._active_playback_hold_binding = cfg.play_toggle
                                    if self._on_play_hold_start is not None:
                                        callbacks_to_run.append(self._on_play_hold_start)
                            elif self._on_play_toggle is not None:
                                callbacks_to_run.append(self._on_play_toggle)
                    elif (
                        cfg.autoclicker_toggle
                        and cfg.autoclicker_toggle.matches_trigger(
                            trigger_kind, vk_code, ctrl=ctrl, shift=shift, alt=alt
                        )
                    ):
                        matched_standard = True
                        if self._check_double_tap_locked(cfg.autoclicker_toggle, now):
                            if (
                                self._autoclicker_activation_mode == "hold"
                                and not is_wheel
                            ):
                                if not self._autoclicker_hold_active:
                                    self._autoclicker_hold_active = True
                                    self._active_autoclicker_hold_binding = (
                                        cfg.autoclicker_toggle
                                    )
                                    if self._on_autoclicker_hold_start is not None:
                                        callbacks_to_run.append(
                                            self._on_autoclicker_hold_start
                                        )
                            elif self._on_autoclicker_toggle is not None:
                                callbacks_to_run.append(self._on_autoclicker_toggle)

                    if not matched_standard:
                        for item in self._dynamic_bindings:
                            if not item.binding.matches_trigger(
                                trigger_kind, vk_code, ctrl=ctrl, shift=shift, alt=alt
                            ):
                                continue
                            if not self._check_double_tap_locked(item.binding, now):
                                continue
                            copied_item = _copy_dynamic_binding(item)
                            if self._on_dynamic_trigger is not None:
                                trig_cb = self._on_dynamic_trigger
                                callbacks_to_run.append(
                                    _make_dynamic_callback(trig_cb, copied_item)
                                )
                            if (
                                not is_wheel
                                and item.target_kind == "keyholder_slot"
                                and self._on_dynamic_hold_start is not None
                                and self._on_dynamic_hold_stop is not None
                            ):
                                if item.id not in self._active_dynamic_holds:
                                    self._active_dynamic_holds[item.id] = item
                                    hold_start_cb = self._on_dynamic_hold_start
                                    callbacks_to_run.append(
                                        _make_dynamic_callback(
                                            hold_start_cb, copied_item
                                        )
                                    )
                            break

        for cb in callbacks_to_run:
            cb()
