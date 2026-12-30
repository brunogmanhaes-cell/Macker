"""Testes v3.5 para atalhos dinâmicos, scroll wheel, duplo-toque, swallow, validação e fakes legados."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from macker.core.hotkey_validator import (
    validate_dynamic_hotkey_binding,
    validate_hotkey_binding,
)
from macker.core.hotkeys import GlobalHotkeyManager
from macker.models import DynamicHotkeyBinding, HotkeyBinding, HotkeyConfig
from macker.native.win32_hooks import RawKeyboardEvent, RawMouseEvent
from macker.native.win32_types import (
    VK_XBUTTON1,
    VK_XBUTTON2,
)

VK_LSHIFT = 0xA0
VK_LCONTROL = 0xA2
VK_LMENU = 0xA4


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _MinimalFakeHookManager:
    """Fake mínimo sem suporte a mouse, wheel= ou set_swallow_rules."""

    def __init__(self) -> None:
        self.kb_listeners: list[Callable[[RawKeyboardEvent], None]] = []
        self.capture_cb: Callable[[RawKeyboardEvent], None] | None = None

    def add_keyboard_listener(self, cb: Callable[[RawKeyboardEvent], None]) -> None:
        if cb not in self.kb_listeners:
            self.kb_listeners.append(cb)

    def remove_keyboard_listener(self, cb: Callable[[RawKeyboardEvent], None]) -> None:
        if cb in self.kb_listeners:
            self.kb_listeners.remove(cb)

    def set_key_capture_callback(
        self, cb: Callable[[RawKeyboardEvent], None] | None
    ) -> None:
        self.capture_cb = cb

    def emit_key(self, vk: int, *, is_down: bool, scan_code: int = 0) -> None:
        ev = RawKeyboardEvent(
            is_down=is_down,
            vk_code=vk,
            scan_code=scan_code,
            extended=False,
            perf_time=0.0,
        )
        if self.capture_cb is not None:
            self.capture_cb(ev)
            return
        for cb in list(self.kb_listeners):
            cb(ev)


class _LegacyMouseFakeHookManager(_MinimalFakeHookManager):
    """Fake legado com mouse e swallow antigos (sem parâmetros wheel / wheel_*_mods)."""

    def __init__(self) -> None:
        super().__init__()
        self.mouse_listeners: list[Callable[[RawMouseEvent], None]] = []
        self.mouse_capture_cb: Callable[[RawMouseEvent], None] | None = None
        self.mouse_sources: list[tuple[str, bool, bool]] = []
        self.swallow_calls: list[tuple[set[tuple[int, int]], set[tuple[int, int]]]] = []

    def add_mouse_listener(self, cb: Callable[[RawMouseEvent], None]) -> None:
        if cb not in self.mouse_listeners:
            self.mouse_listeners.append(cb)

    def remove_mouse_listener(self, cb: Callable[[RawMouseEvent], None]) -> None:
        if cb in self.mouse_listeners:
            self.mouse_listeners.remove(cb)

    def set_mouse_capture_callback(
        self, cb: Callable[[RawMouseEvent], None] | None
    ) -> None:
        self.mouse_capture_cb = cb

    def set_mouse_capture_source(
        self, source: str, *, buttons: bool, movement: bool = False
    ) -> None:
        self.mouse_sources.append((source, buttons, movement))

    def set_swallow_rules(
        self,
        kb_rules: object,
        mouse_x_rules: object,
    ) -> None:
        self.swallow_calls.append(
            (set(kb_rules), set(mouse_x_rules))  # type: ignore[arg-type]
        )

    def emit_mouse(self, event: RawMouseEvent) -> None:
        if self.mouse_capture_cb is not None:
            self.mouse_capture_cb(event)
            return
        for cb in list(self.mouse_listeners):
            cb(event)


class _LegacyRequirementFakeHookManager(_MinimalFakeHookManager):
    """Fake legado que implementa apenas set_mouse_requirement(source, buttons=, movement=)."""

    def __init__(self) -> None:
        super().__init__()
        self.mouse_listeners: list[Callable[[RawMouseEvent], None]] = []
        self.requirements: list[tuple[str, bool, bool]] = []

    def add_mouse_listener(self, cb: Callable[[RawMouseEvent], None]) -> None:
        if cb not in self.mouse_listeners:
            self.mouse_listeners.append(cb)

    def remove_mouse_listener(self, cb: Callable[[RawMouseEvent], None]) -> None:
        if cb in self.mouse_listeners:
            self.mouse_listeners.remove(cb)

    def set_mouse_requirement(
        self, source: str, *, buttons: bool, movement: bool = False
    ) -> None:
        self.requirements.append((source, buttons, movement))


class _FullFakeHookManager(_MinimalFakeHookManager):
    """Fake completo compatível com API v3.5 (wheel= e set_swallow_rules com wheel_*_mods)."""

    def __init__(self) -> None:
        super().__init__()
        self.mouse_listeners: list[Callable[[RawMouseEvent], None]] = []
        self.mouse_capture_cb: Callable[[RawMouseEvent], None] | None = None
        self.mouse_sources: dict[str, tuple[bool, bool, bool]] = {}
        self.mouse_source_history: list[tuple[str, bool, bool, bool]] = []
        self.swallow_history: list[
            tuple[
                frozenset[tuple[int, int]],
                frozenset[tuple[int, int]],
                frozenset[int],
                frozenset[int],
            ]
        ] = []

    def add_mouse_listener(self, cb: Callable[[RawMouseEvent], None]) -> None:
        if cb not in self.mouse_listeners:
            self.mouse_listeners.append(cb)

    def remove_mouse_listener(self, cb: Callable[[RawMouseEvent], None]) -> None:
        if cb in self.mouse_listeners:
            self.mouse_listeners.remove(cb)

    def set_mouse_capture_callback(
        self, cb: Callable[[RawMouseEvent], None] | None
    ) -> None:
        self.mouse_capture_cb = cb

    def set_mouse_capture_source(
        self,
        source: str,
        *,
        buttons: bool,
        movement: bool = False,
        wheel: bool = False,
    ) -> None:
        self.mouse_sources[source] = (buttons, movement, wheel)
        self.mouse_source_history.append((source, buttons, movement, wheel))

    def set_swallow_rules(
        self,
        kb_rules: object,
        mouse_x_rules: object,
        *,
        wheel_up_mods: object = (),
        wheel_down_mods: object = (),
    ) -> None:
        self.swallow_history.append(
            (
                frozenset(kb_rules),  # type: ignore[arg-type]
                frozenset(mouse_x_rules),  # type: ignore[arg-type]
                frozenset(wheel_up_mods),  # type: ignore[arg-type]
                frozenset(wheel_down_mods),  # type: ignore[arg-type]
            )
        )

    @property
    def last_swallow(
        self,
    ) -> tuple[
        frozenset[tuple[int, int]],
        frozenset[tuple[int, int]],
        frozenset[int],
        frozenset[int],
    ]:
        return self.swallow_history[-1]

    def emit_mouse(self, event: RawMouseEvent) -> None:
        if self.mouse_capture_cb is not None:
            self.mouse_capture_cb(event)
            return
        for cb in list(self.mouse_listeners):
            cb(event)


def _wheel_event(delta: int) -> RawMouseEvent:
    return RawMouseEvent(
        event_type="wheel",
        x=0,
        y=0,
        perf_time=0.0,
        button=None,
        wheel_delta=delta,
    )


def _xbtn_event(button: str, *, down: bool) -> RawMouseEvent:
    return RawMouseEvent(
        event_type="down" if down else "up",
        x=0,
        y=0,
        perf_time=0.0,
        button=button,
        wheel_delta=0,
    )


# --- DynamicHotkeyBinding dispatch ---


def test_dynamic_bindings_dispatch_all_target_kinds_and_copy_isolation() -> None:
    hooks = _FullFakeHookManager()
    mgr = GlobalHotkeyManager(hooks, HotkeyConfig())

    triggers: list[tuple[str, str]] = []
    hold_starts: list[str] = []
    hold_stops: list[str] = []

    def _on_trigger(item: DynamicHotkeyBinding) -> None:
        triggers.append((item.target_kind, item.target_ref))
        item.label = "MUTATED"

    mgr.set_callbacks(
        on_dynamic_trigger=_on_trigger,
        on_dynamic_hold_start=lambda item: hold_starts.append(item.id),
        on_dynamic_hold_stop=lambda item: hold_stops.append(item.id),
    )

    b_macro = DynamicHotkeyBinding(
        id="d_macro",
        target_kind="macro",
        target_ref="ComboA",
        binding=HotkeyBinding(vk_code=0x75),  # F6
        label="Orig",
    )
    b_preset = DynamicHotkeyBinding(
        id="d_preset",
        target_kind="autoclicker_preset",
        target_ref="FastClick",
        binding=HotkeyBinding(vk_code=0x76, ctrl=True),  # Ctrl+F7
    )
    b_slot = DynamicHotkeyBinding(
        id="d_slot",
        target_kind="keyholder_slot",
        target_ref="slot_w",
        binding=HotkeyBinding(vk_code=0x77, shift=True),  # Shift+F8
    )
    b_disabled = DynamicHotkeyBinding(
        id="d_disabled",
        target_kind="macro",
        target_ref="NeverRun",
        binding=HotkeyBinding(vk_code=0x78),  # F9
        enabled=False,
    )
    b_dup_id = DynamicHotkeyBinding(
        id="d_macro",
        target_kind="macro",
        target_ref="DuplicateIgnored",
        binding=HotkeyBinding(vk_code=0x79),  # F10
    )

    mgr.set_dynamic_bindings([b_macro, b_preset, b_slot, b_disabled, b_dup_id])

    # Macro trigger
    hooks.emit_key(0x75, is_down=True)
    hooks.emit_key(0x75, is_down=False)
    # Disabled & duplicate ID must not fire
    hooks.emit_key(0x78, is_down=True)
    hooks.emit_key(0x78, is_down=False)
    hooks.emit_key(0x79, is_down=True)
    hooks.emit_key(0x79, is_down=False)

    # Autoclicker preset trigger (Ctrl+F7)
    hooks.emit_key(VK_LCONTROL, is_down=True)
    hooks.emit_key(0x76, is_down=True)
    hooks.emit_key(0x76, is_down=False)
    hooks.emit_key(VK_LCONTROL, is_down=False)

    # KeyHolder slot trigger + hold start/stop (Shift+F8)
    hooks.emit_key(VK_LSHIFT, is_down=True)
    hooks.emit_key(0x77, is_down=True)
    assert hold_starts == ["d_slot"]
    assert hold_stops == []
    # Releasing modifier stops the dynamic hold
    hooks.emit_key(VK_LSHIFT, is_down=False)
    hooks.emit_key(0x77, is_down=False)

    assert triggers == [
        ("macro", "ComboA"),
        ("autoclicker_preset", "FastClick"),
        ("keyholder_slot", "slot_w"),
    ]
    assert hold_starts == ["d_slot"]
    assert hold_stops == ["d_slot"]
    # Internal copy was not mutated by callback
    assert mgr._dynamic_bindings[0].label == "Orig"
    mgr.close()


def test_dynamic_hold_drained_on_removal_signature_change_pause_and_close() -> None:
    hooks = _FullFakeHookManager()
    mgr = GlobalHotkeyManager(hooks, HotkeyConfig())

    starts: list[str] = []
    stops: list[str] = []
    mgr.set_callbacks(
        on_dynamic_hold_start=lambda item: starts.append(item.id),
        on_dynamic_hold_stop=lambda item: stops.append(item.id),
    )

    slot_a = DynamicHotkeyBinding(
        id="slot_a",
        target_kind="keyholder_slot",
        target_ref="s1",
        binding=HotkeyBinding(vk_code=0x74),  # F5
    )
    mgr.set_dynamic_bindings([slot_a])

    # 1. Drain on removal
    hooks.emit_key(0x74, is_down=True)
    assert starts == ["slot_a"]
    mgr.set_dynamic_bindings([])
    assert stops == ["slot_a"]
    hooks.emit_key(0x74, is_down=False)

    # 2. Drain on signature change
    mgr.set_dynamic_bindings([slot_a])
    hooks.emit_key(0x74, is_down=True)
    slot_a_changed = DynamicHotkeyBinding(
        id="slot_a",
        target_kind="keyholder_slot",
        target_ref="s1",
        binding=HotkeyBinding(vk_code=0x75),  # F6
    )
    mgr.set_dynamic_bindings([slot_a_changed])
    assert stops == ["slot_a", "slot_a"]
    hooks.emit_key(0x74, is_down=False)

    # 3. Drain on pause
    hooks.emit_key(0x75, is_down=True)
    mgr.pause()
    assert stops == ["slot_a", "slot_a", "slot_a"]
    mgr.resume()
    hooks.emit_key(0x75, is_down=False)

    # 4. Drain on close
    hooks.emit_key(0x75, is_down=True)
    assert starts == ["slot_a", "slot_a", "slot_a", "slot_a"]
    mgr.close()
    assert stops == ["slot_a", "slot_a", "slot_a", "slot_a"]


# --- Wheel triggers, momentary pulse, selective mouse hook & capture ---


def test_wheel_triggers_momentary_pulse_and_selective_mouse_requirement() -> None:
    hooks = _FullFakeHookManager()
    held_vks: set[int] = set()
    mgr = GlobalHotkeyManager(
        hooks,
        HotkeyConfig(),
        key_state_fn=lambda vk: vk in held_vks,
    )
    assert hooks.mouse_sources["hotkeys"] == (False, False, False)

    play_toggles = 0
    play_hold_starts = 0
    clicker_toggles = 0
    dyn_triggers: list[str] = []
    dyn_hold_starts: list[str] = []

    def _inc_play() -> None:
        nonlocal play_toggles
        play_toggles += 1

    def _inc_play_hold() -> None:
        nonlocal play_hold_starts
        play_hold_starts += 1

    def _inc_clicker() -> None:
        nonlocal clicker_toggles
        clicker_toggles += 1

    mgr.set_callbacks(
        on_play_toggle=_inc_play,
        on_play_hold_start=_inc_play_hold,
        on_autoclicker_toggle=_inc_clicker,
        on_dynamic_trigger=lambda item: dyn_triggers.append(item.id),
        on_dynamic_hold_start=lambda item: dyn_hold_starts.append(item.id),
        on_dynamic_hold_stop=lambda item: dyn_hold_starts.append(f"stop:{item.id}"),
    )

    mgr.set_playback_activation_mode("hold")
    mgr.set_config(
        HotkeyConfig(
            play_toggle=HotkeyBinding(trigger_kind="wheel_up", ctrl=True),
            autoclicker_toggle=HotkeyBinding(trigger_kind="wheel_down"),
        )
    )
    assert hooks.mouse_sources["hotkeys"] == (False, False, True)

    mgr.set_dynamic_bindings(
        [
            DynamicHotkeyBinding(
                id="kh_wheel",
                target_kind="keyholder_slot",
                target_ref="slot_1",
                binding=HotkeyBinding(trigger_kind="wheel_up", shift=True),
            )
        ]
    )

    # Zero delta wheel event ignored
    hooks.emit_mouse(_wheel_event(0))
    assert play_toggles == 0
    assert clicker_toggles == 0

    # Wheel up with Ctrl fires playback as momentary toggle (never stuck hold)
    held_vks.add(VK_LCONTROL)
    hooks.emit_mouse(_wheel_event(120))
    hooks.emit_mouse(_wheel_event(120))
    held_vks.clear()
    assert play_toggles == 2
    assert play_hold_starts == 0

    # Wheel down without modifiers fires autoclicker repeatedly
    hooks.emit_mouse(_wheel_event(-120))
    hooks.emit_mouse(_wheel_event(-120))
    assert clicker_toggles == 2

    # KeyHolder dynamic wheel binding triggers momentarily without starting hold
    held_vks.add(VK_LSHIFT)
    hooks.emit_mouse(_wheel_event(120))
    held_vks.clear()
    assert dyn_triggers == ["kh_wheel"]
    assert dyn_hold_starts == []

    # Wheel binding is never considered physically down
    assert (
        mgr._is_binding_physically_down(HotkeyBinding(trigger_kind="wheel_up")) is False
    )

    # Switching to mouse_x toggles buttons=True, wheel=False
    mgr.set_dynamic_bindings([])
    mgr.set_config(HotkeyConfig(play_toggle=HotkeyBinding(vk_code=VK_XBUTTON1)))
    assert hooks.mouse_sources["hotkeys"] == (True, False, False)

    mgr.close()
    assert hooks.mouse_sources["hotkeys"] == (False, False, False)


def test_wheel_capture_with_modifiers_and_zero_delta_ignored() -> None:
    hooks = _FullFakeHookManager()
    held_vks: set[int] = {VK_LCONTROL}
    mgr = GlobalHotkeyManager(
        hooks,
        HotkeyConfig(),
        key_state_fn=lambda vk: vk in held_vks,
    )

    captured: list[HotkeyBinding] = []
    mgr.start_binding_capture(captured.append)
    assert mgr.is_capturing is True
    assert hooks.mouse_sources["hotkey_capture"] == (True, False, True)

    # Delta 0 ignored, capture remains active
    hooks.emit_mouse(_wheel_event(0))
    assert captured == []
    assert mgr.is_capturing is True

    hooks.emit_mouse(_wheel_event(120))
    assert len(captured) == 1
    assert captured[0].trigger_kind == "wheel_up"
    assert captured[0].vk_code == 0
    assert captured[0].ctrl is True
    assert captured[0].shift is False
    assert captured[0].alt is False
    assert mgr.is_capturing is False
    assert hooks.mouse_sources["hotkey_capture"] == (False, False, False)

    # Also verify wheel_down capture
    held_vks.clear()
    held_vks.add(VK_LMENU)
    mgr.start_binding_capture(captured.append)
    hooks.emit_mouse(_wheel_event(-120))
    assert len(captured) == 2
    assert captured[1].trigger_kind == "wheel_down"
    assert captured[1].vk_code == 0
    assert captured[1].alt is True
    mgr.close()


# --- Double-tap window with fake clock ---


def test_double_tap_window_no_triple_fire_and_expired_reset() -> None:
    clock = _FakeClock(start=10.0)
    hooks = _FullFakeHookManager()
    mgr = GlobalHotkeyManager(
        hooks,
        HotkeyConfig(
            record_toggle=HotkeyBinding(
                vk_code=0x75, double_tap=True, double_tap_window_ms=300
            ),
            play_toggle=HotkeyBinding(
                trigger_kind="wheel_up", double_tap=True, double_tap_window_ms=250
            ),
        ),
        clock=clock,
    )

    rec_fires: list[float] = []
    play_fires: list[float] = []
    mgr.set_callbacks(
        on_record_toggle=lambda: rec_fires.append(clock.now),
        on_play_toggle=lambda: play_fires.append(clock.now),
    )

    # 1st tap suppressed
    hooks.emit_key(0x75, is_down=True)
    hooks.emit_key(0x75, is_down=False)
    assert rec_fires == []

    # 2nd tap within window (0.299s <= 0.300s) fires
    clock.advance(0.299)
    hooks.emit_key(0x75, is_down=True)
    hooks.emit_key(0x75, is_down=False)
    assert rec_fires == [pytest.approx(10.299)]

    # 3rd tap immediately after starts fresh (no triple-fire cascade)
    clock.advance(0.050)
    hooks.emit_key(0x75, is_down=True)
    hooks.emit_key(0x75, is_down=False)
    assert len(rec_fires) == 1

    # Expired window resets (0.301s after 3rd tap)
    clock.advance(0.301)
    hooks.emit_key(0x75, is_down=True)
    hooks.emit_key(0x75, is_down=False)
    assert len(rec_fires) == 1

    # Next tap within 0.200s fires
    clock.advance(0.200)
    hooks.emit_key(0x75, is_down=True)
    hooks.emit_key(0x75, is_down=False)
    assert len(rec_fires) == 2

    # Wheel double-tap
    hooks.emit_mouse(_wheel_event(120))
    assert play_fires == []
    clock.advance(0.100)
    hooks.emit_mouse(_wheel_event(120))
    assert len(play_fires) == 1
    clock.advance(0.050)
    hooks.emit_mouse(_wheel_event(120))
    assert len(play_fires) == 1

    # pause() clears pending first tap
    mgr.pause()
    mgr.resume()
    clock.advance(0.050)
    hooks.emit_mouse(_wheel_event(120))
    assert len(play_fires) == 1
    mgr.close()


# --- Swallow rule sync ---


def test_swallow_rules_bitmask_excludes_emergency_and_clears_on_pause_capture_close() -> None:
    hooks = _FullFakeHookManager()
    cfg = HotkeyConfig(
        record_toggle=HotkeyBinding(vk_code=0x70, ctrl=True, swallow=True),  # CTRL=1
        play_toggle=HotkeyBinding(vk_code=VK_XBUTTON2, shift=True, swallow=True),  # SHIFT=2
        autoclicker_toggle=HotkeyBinding(
            trigger_kind="wheel_up", alt=True, swallow=True
        ),  # ALT=4
        emergency_stop=HotkeyBinding(vk_code=0x1B, ctrl=True, swallow=True),  # NEVER swallowed
    )
    mgr = GlobalHotkeyManager(hooks, cfg)
    mgr.set_dynamic_bindings(
        [
            DynamicHotkeyBinding(
                id="d1",
                target_kind="macro",
                target_ref="M1",
                binding=HotkeyBinding(
                    vk_code=0x71, ctrl=True, shift=True, alt=True, swallow=True
                ),  # 1|2|4 = 7
            ),
            DynamicHotkeyBinding(
                id="d2",
                target_kind="macro",
                target_ref="M2",
                binding=HotkeyBinding(
                    trigger_kind="wheel_down", ctrl=True, alt=True, swallow=True
                ),  # 1|4 = 5
            ),
            DynamicHotkeyBinding(
                id="d3_disabled",
                target_kind="macro",
                target_ref="M3",
                binding=HotkeyBinding(vk_code=0x72, swallow=True),
                enabled=False,
            ),
            DynamicHotkeyBinding(
                id="d4_noswallow",
                target_kind="macro",
                target_ref="M4",
                binding=HotkeyBinding(vk_code=0x73, swallow=False),
            ),
        ]
    )

    kb, mx, wu, wd = hooks.last_swallow
    assert kb == frozenset({(0x70, 1), (0x71, 7)})
    assert mx == frozenset({(VK_XBUTTON2, 2)})
    assert wu == frozenset({4})
    assert wd == frozenset({5})
    assert (0x1B, 1) not in kb

    # Paused -> empty
    mgr.pause()
    assert hooks.last_swallow == (frozenset(), frozenset(), frozenset(), frozenset())

    # Resumed -> restored
    mgr.resume()
    assert hooks.last_swallow == (kb, mx, wu, wd)

    # Binding capture -> empty
    sid = mgr.start_binding_capture(lambda _b: None)
    assert hooks.last_swallow == (frozenset(), frozenset(), frozenset(), frozenset())
    mgr.cancel_capture(sid)
    assert hooks.last_swallow == (kb, mx, wu, wd)

    # Single-key capture -> empty
    sid2 = mgr.start_single_key_capture(lambda _e: None)
    assert hooks.last_swallow == (frozenset(), frozenset(), frozenset(), frozenset())
    mgr.cancel_capture(sid2)
    assert hooks.last_swallow == (kb, mx, wu, wd)

    # Closed -> empty
    mgr.close()
    assert hooks.last_swallow == (frozenset(), frozenset(), frozenset(), frozenset())

    # Reopen -> restored
    mgr.reopen()
    assert hooks.last_swallow == (kb, mx, wu, wd)
    mgr.close()


# --- Validator ---


def test_validator_emergency_swallow_wheel_swallow_double_tap_and_dynamic_duplicates() -> None:
    base_cfg = HotkeyConfig(
        record_toggle=HotkeyBinding(vk_code=0x75),  # F6
        play_toggle=HotkeyBinding(trigger_kind="wheel_up"),
    )

    # emergency_swallow error
    res_em = validate_hotkey_binding(
        "emergency_stop",
        HotkeyBinding(vk_code=0x1B, swallow=True),
        base_cfg,
    )
    assert res_em.severity == "error"
    assert res_em.code == "emergency_swallow"

    # wheel_swallow warning
    res_ws = validate_hotkey_binding(
        "autoclicker_toggle",
        HotkeyBinding(trigger_kind="wheel_down", swallow=True),
        base_cfg,
    )
    assert res_ws.severity == "warning"
    assert res_ws.code == "wheel_swallow"

    # double_tap_conflict warning against standard slot (key)
    res_dt = validate_hotkey_binding(
        "autoclicker_toggle",
        HotkeyBinding(vk_code=0x75, double_tap=True),
        base_cfg,
    )
    assert res_dt.severity == "warning"
    assert res_dt.code == "double_tap_conflict"
    assert res_dt.conflicting_slot == "record_toggle"

    # double_tap_conflict warning against standard slot (wheel)
    res_dt_w = validate_hotkey_binding(
        "autoclicker_toggle",
        HotkeyBinding(trigger_kind="wheel_up", double_tap=True),
        base_cfg,
    )
    assert res_dt_w.severity == "warning"
    assert res_dt_w.code == "double_tap_conflict"
    assert res_dt_w.conflicting_slot == "play_toggle"

    # Dynamic duplicate detection
    d1 = DynamicHotkeyBinding(
        id="dyn_1",
        target_kind="macro",
        target_ref="Alpha",
        binding=HotkeyBinding(vk_code=0x77),  # F8
        label="Macro Alpha",
    )
    d2 = DynamicHotkeyBinding(
        id="dyn_2",
        target_kind="autoclicker_preset",
        target_ref="Beta",
        binding=HotkeyBinding(vk_code=0x77),  # F8 duplicate
        label="Preset Beta",
    )
    d_disabled = DynamicHotkeyBinding(
        id="dyn_3",
        target_kind="macro",
        target_ref="Gamma",
        binding=HotkeyBinding(vk_code=0x75),  # matches record_toggle, but disabled
        enabled=False,
    )

    res_dup_std = validate_hotkey_binding(
        "autoclicker_toggle",
        HotkeyBinding(vk_code=0x77),
        base_cfg,
        dynamic_bindings=[d1],
    )
    assert res_dup_std.severity == "duplicate"
    assert res_dup_std.code == "duplicate_dynamic"
    assert res_dup_std.conflicting_slot == "dyn_1"

    # validate_dynamic_hotkey_binding detects duplicate across dynamics
    res_dyn_dup = validate_dynamic_hotkey_binding(d2, base_cfg, [d1, d2])
    assert res_dyn_dup.severity == "duplicate"
    assert res_dyn_dup.code == "duplicate_dynamic"
    assert res_dyn_dup.conflicting_slot == "dyn_1"

    # Self-ID is ignored when validating an item in the same list
    res_self_ok = validate_dynamic_hotkey_binding(d1, base_cfg, [d1])
    assert res_self_ok.severity == "ok"

    # Disabled dynamic binding always returns ok/disabled
    res_disabled = validate_dynamic_hotkey_binding(d_disabled, base_cfg, [d_disabled])
    assert res_disabled.severity == "ok"
    assert res_disabled.code == "disabled"


# --- FakeHookManager legacy compatibility ---


def test_fake_hook_manager_compatibility_without_wheel_or_swallow() -> None:
    # 1. Minimal fake: keyboard only, no mouse, no swallow
    minimal = _MinimalFakeHookManager()
    fired = 0

    def _on_rec() -> None:
        nonlocal fired
        fired += 1

    mgr_min = GlobalHotkeyManager(
        minimal,
        HotkeyConfig(record_toggle=HotkeyBinding(vk_code=0x74, swallow=True)),
    )
    mgr_min.set_callbacks(on_record_toggle=_on_rec)
    minimal.emit_key(0x74, is_down=True)
    minimal.emit_key(0x74, is_down=False)
    assert fired == 1
    mgr_min.close()

    # 2. Legacy mouse fake: no wheel= parameter, 2-arg set_swallow_rules
    legacy_ms = _LegacyMouseFakeHookManager()
    mgr_ms = GlobalHotkeyManager(
        legacy_ms,
        HotkeyConfig(
            record_toggle=HotkeyBinding(vk_code=0x74, swallow=True),
            play_toggle=HotkeyBinding(vk_code=VK_XBUTTON1, swallow=True),
            autoclicker_toggle=HotkeyBinding(trigger_kind="wheel_up", swallow=True),
        ),
    )
    assert legacy_ms.mouse_sources[0] == ("hotkeys", True, False)
    assert legacy_ms.swallow_calls[-1] == ({(0x74, 0)}, {(VK_XBUTTON1, 0)})
    mgr_ms.close()
    assert legacy_ms.mouse_sources[-1] == ("hotkeys", False, False)
    assert legacy_ms.swallow_calls[-1] == (set(), set())

    # 3. Legacy set_mouse_requirement fake (no wheel= parameter)
    legacy_req = _LegacyRequirementFakeHookManager()
    mgr_req = GlobalHotkeyManager(
        legacy_req,
        HotkeyConfig(play_toggle=HotkeyBinding(vk_code=VK_XBUTTON2)),
    )
    assert legacy_req.requirements[0] == ("hotkeys", True, False)
    mgr_req.close()
    assert legacy_req.requirements[-1] == ("hotkeys", False, False)
