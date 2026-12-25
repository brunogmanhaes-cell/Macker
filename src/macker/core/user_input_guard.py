"""Guarda leve de Stop/Pause on User Movement (1.13) sem falsos positivos pós-SendInput."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable

from macker.models import HotkeyConfig, UserInputAction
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
    get_cursor_pos,
    is_vk_physically_down,
)

GUARD_MOUSE_OWNER = "stop_on_move"


class UserInputGuard:
    """Monitora entrada física real durante playback/Auto Clicker com disparo one-shot."""

    def __init__(
        self,
        hook_manager: Win32HookManager,
        on_trigger: Callable[[str, str], None],
        *,
        cursor_pos_fn: Callable[[], tuple[int, int]] = get_cursor_pos,
        clock: Callable[[], float] = time.perf_counter,
        grace_ms: int = 200,
        key_state_fn: Callable[[int], bool] | None = None,
    ) -> None:
        self._hook_manager = hook_manager
        self._on_trigger = on_trigger
        self._cursor_pos_fn = cursor_pos_fn
        self._clock = clock
        self._grace_s = max(0, int(grace_ms)) / 1000.0
        self._key_state_fn = key_state_fn

        self._lock = threading.Lock()
        self._armed = False
        self._triggered = False
        self._action: UserInputAction = "stop"
        self._threshold_px = 40
        self._anchor_x = 0
        self._anchor_y = 0
        self._armed_at = 0.0
        self._hotkeys = HotkeyConfig()
        self._initial_held_vks: set[int] = set()
        self._held_mods: set[int] = set()

    @property
    def is_armed(self) -> bool:
        with self._lock:
            return self._armed

    def _effective_key_state_fn(self) -> Callable[[int], bool] | None:
        if self._key_state_fn is not None:
            return self._key_state_fn
        if (
            isinstance(self._hook_manager, Win32HookManager)
            and self._hook_manager.is_running
        ):
            return is_vk_physically_down
        return None

    def _reconcile_held_mods_locked(self) -> None:
        fn = self._effective_key_state_fn()
        if fn is None:
            return
        self._held_mods = {vk for vk in MODIFIER_VKS if fn(vk)}

    def arm(
        self,
        *,
        action: UserInputAction,
        threshold_px: int,
        hotkeys: HotkeyConfig,
        initial_held_vks: set[int] | None = None,
    ) -> None:
        """Ativa monitoramento de mouse e teclado físicos para uma sessão em execução."""
        ax, ay = self._cursor_pos_fn()
        now = self._clock()
        hk_copy = HotkeyConfig.from_dict(hotkeys.to_dict())
        held = set(initial_held_vks) if initial_held_vks else set()

        with self._lock:
            self._action = "pause" if action == "pause" else "stop"
            self._threshold_px = max(10, min(500, int(threshold_px)))
            self._anchor_x = int(ax)
            self._anchor_y = int(ay)
            self._armed_at = now
            self._hotkeys = hk_copy
            self._initial_held_vks = held
            self._held_mods = {vk for vk in held if vk in MODIFIER_VKS}
            self._reconcile_held_mods_locked()
            self._triggered = False
            self._armed = True

        self._hook_manager.add_keyboard_listener(self._on_keyboard_event)
        self._hook_manager.add_mouse_listener(self._on_mouse_event)
        set_src = getattr(self._hook_manager, "set_mouse_capture_source", None)
        if callable(set_src):
            set_src(
                GUARD_MOUSE_OWNER,
                buttons=True,
                movement=True,
                throttle_ms=15,
            )
        else:
            self._hook_manager.set_mouse_requirement(
                GUARD_MOUSE_OWNER,
                buttons=True,
                movement=True,
                throttle_ms=15,
            )

    def disarm(self) -> None:
        """Desativa o monitoramento e libera o requisito WH_MOUSE_LL imediatamente."""
        with self._lock:
            self._armed = False
            self._initial_held_vks.clear()
            self._held_mods.clear()

        self._hook_manager.remove_keyboard_listener(self._on_keyboard_event)
        self._hook_manager.remove_mouse_listener(self._on_mouse_event)
        self._hook_manager.clear_mouse_requirement(GUARD_MOUSE_OWNER)

    def notify_app_mouse_move(self, x: int, y: int) -> None:
        """Atualiza a âncora quando o próprio Macker move o cursor via SendInput."""
        with self._lock:
            if not self._armed:
                return
            self._anchor_x = int(x)
            self._anchor_y = int(y)

    def _fire_once(self, reason: str) -> None:
        with self._lock:
            if not self._armed or self._triggered:
                return
            self._triggered = True
            action = self._action

        self.disarm()
        self._on_trigger(action, reason)

    def _matches_any_hotkey_locked(self, vk_code: int) -> bool:
        self._reconcile_held_mods_locked()
        ctrl = bool(self._held_mods & CTRL_VKS)
        shift = bool(self._held_mods & SHIFT_VKS)
        alt = bool(self._held_mods & ALT_VKS)
        if vk_code in CTRL_VKS:
            ctrl = False
        if vk_code in SHIFT_VKS:
            shift = False
        if vk_code in ALT_VKS:
            alt = False

        slots = (
            self._hotkeys.record_toggle,
            self._hotkeys.play_toggle,
            self._hotkeys.autoclicker_toggle,
            self._hotkeys.emergency_stop,
        )
        for binding in slots:
            if binding is None:
                continue
            if binding.matches(vk_code, ctrl=ctrl, shift=shift, alt=alt):
                return True
            if vk_code in CTRL_VKS and binding.ctrl:
                return True
            if vk_code in SHIFT_VKS and binding.shift:
                return True
            if vk_code in ALT_VKS and binding.alt:
                return True
        return False

    def _on_mouse_event(self, ev: RawMouseEvent) -> None:
        with self._lock:
            if not self._armed or self._triggered:
                return
            if (ev.perf_time - self._armed_at) < self._grace_s:
                return
            if ev.event_type == "move":
                dist = math.hypot(ev.x - self._anchor_x, ev.y - self._anchor_y)
                if dist < self._threshold_px:
                    return
                reason = "mouse_move"
            elif ev.event_type in ("down", "wheel"):
                if ev.event_type == "down" and ev.button in ("x1", "x2"):
                    btn_vk = VK_XBUTTON1 if ev.button == "x1" else VK_XBUTTON2
                    if self._matches_any_hotkey_locked(btn_vk):
                        return
                reason = f"mouse_{ev.event_type}"
            else:
                return

        self._fire_once(reason)

    def _on_keyboard_event(self, ev: RawKeyboardEvent) -> None:
        if ev.vk_code == 0xA2 and ev.scan_code == ALTGR_SYNTHETIC_LCTRL_SCANCODE:
            return

        with self._lock:
            if not self._armed or self._triggered:
                return
            if not ev.is_down:
                self._held_mods.discard(ev.vk_code)
                self._initial_held_vks.discard(ev.vk_code)
                return

            if ev.vk_code in MODIFIER_VKS:
                self._held_mods.add(ev.vk_code)

            if (ev.perf_time - self._armed_at) < self._grace_s:
                return
            if ev.vk_code in self._initial_held_vks:
                return
            if self._matches_any_hotkey_locked(ev.vk_code):
                return

        self._fire_once("keyboard")
