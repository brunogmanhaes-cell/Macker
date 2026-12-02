"""Testes unitários do MacroRecorderService v2.0 (Live Feed, chave física, filtros e combos)."""

from __future__ import annotations

from macker.core.recorder import MacroRecorderService
from macker.models import CaptureFilters, HotkeyBinding
from macker.native.win32_hooks import RawKeyboardEvent, RawMouseEvent


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now


class FakeHookManager:
    def __init__(self) -> None:
        self.kb_listeners = []
        self.mouse_listeners = []
        self.mouse_configs: list[tuple[bool, bool, int]] = []

    def add_keyboard_listener(self, cb) -> None:
        self.kb_listeners.append(cb)

    def remove_keyboard_listener(self, cb) -> None:
        if cb in self.kb_listeners:
            self.kb_listeners.remove(cb)

    def add_mouse_listener(self, cb) -> None:
        self.mouse_listeners.append(cb)

    def remove_mouse_listener(self, cb) -> None:
        if cb in self.mouse_listeners:
            self.mouse_listeners.remove(cb)

    def configure_mouse_capture(
        self, *, buttons: bool, movement: bool, throttle_ms: int = 10
    ) -> None:
        self.mouse_configs.append((buttons, movement, throttle_ms))


def test_records_held_w_with_multiple_spaces_and_live_snapshot() -> None:
    clock = FakeClock(10.0)
    recorder = MacroRecorderService(clock=clock)
    recorder.start(
        CaptureFilters(
            record_keyboard=True,
            record_mouse_buttons=False,
            record_mouse_movement=False,
        ),
        ignored_bindings=[HotkeyBinding(vk_code=0x70, ctrl=True)],  # Ctrl+F1
        name="W_Com_Pulos",
    )

    # W pressionado em t=0ms + auto-repeats que devem ser ignorados
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x57, 17, False, 10.000))
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x57, 17, False, 10.250))
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x57, 17, False, 10.280))

    # Primeiro Space concluído enquanto W ainda está segurado
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x20, 57, False, 10.300))
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0x20, 57, False, 10.380))

    # Verifica Live Feed em t=500ms: Space já concluído + W aparecendo como "segurando"
    clock.now = 10.500
    snap = recorder.get_live_snapshot()
    assert snap.elapsed_ms == 500
    assert len(snap.keyboard_actions) == 1
    assert snap.keyboard_actions[0].key_name == "Space"
    assert len(snap.active_keys) == 1
    assert snap.active_keys[0].key_name == "W"
    assert snap.active_keys[0].current_duration_ms == 500

    # Mais 2 Spaces + solta W em 1200ms
    for t_down, t_up in [(10.600, 10.675), (10.950, 11.040)]:
        recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x20, 57, False, t_down))
        recorder.handle_keyboard_event(RawKeyboardEvent(False, 0x20, 57, False, t_up))
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0x57, 17, False, 11.200))

    # Combo Ctrl+F1 usado para parar não deve vazar nem Ctrl nem F1 para a macro
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0xA2, 29, False, 11.240))
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x70, 59, False, 11.250))
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0x70, 59, False, 11.260))
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0xA2, 29, False, 11.270))

    clock.now = 11.300
    doc = recorder.stop()

    assert doc.name == "W_Com_Pulos"
    assert len(doc.mouse_events) == 0
    assert len(doc.keyboard_actions) == 4
    assert doc.keyboard_actions[0].key_name == "W"
    assert doc.keyboard_actions[0].duration_ms == 1200
    assert [(s.key_name, s.start_ms, s.duration_ms) for s in doc.keyboard_actions[1:]] == [
        ("Space", 300, 80),
        ("Space", 600, 75),
        ("Space", 950, 90),
    ]


def test_physical_key_closes_even_if_vk_changes_between_down_and_up() -> None:
    clock = FakeClock(1.0)
    recorder = MacroRecorderService(clock=clock)
    recorder.start(
        CaptureFilters(record_keyboard=True, record_mouse_buttons=False, record_mouse_movement=False)
    )

    # Mesmo scan_code=75 (Numpad4 / Left), VK muda entre Down e Up por causa do Shift
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x64, 75, False, 1.000))
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0x25, 75, False, 1.180))

    clock.now = 1.500
    doc = recorder.stop()
    assert len(doc.keyboard_actions) == 1
    assert doc.keyboard_actions[0].duration_ms == 180


def test_ignores_clicks_on_macker_window_and_orphan_initial_mouse_up() -> None:
    clock = FakeClock(2.0)

    # Considera ponto x < 200 como sendo a janela do Macker
    recorder = MacroRecorderService(
        clock=clock,
        point_in_pid_fn=lambda x, y, pid: x < 200 and pid == 999,
    )
    recorder.start(
        CaptureFilters(record_keyboard=False, record_mouse_buttons=True, record_mouse_movement=False),
        ignore_pid=999,
    )

    # MouseUp órfão (soltando botão Gravar fora do ponto) deve ser ignorado
    recorder.handle_mouse_event(RawMouseEvent("up", 500, 500, 2.010, button="left"))
    # Clique dentro da janela do Macker (x=100) deve ser ignorado
    recorder.handle_mouse_event(RawMouseEvent("down", 100, 100, 2.050, button="left"))
    recorder.handle_mouse_event(RawMouseEvent("up", 100, 100, 2.080, button="left"))
    # Clique real no jogo (x=600) deve ser gravado normalmente
    recorder.handle_mouse_event(RawMouseEvent("down", 600, 400, 2.150, button="left"))
    recorder.handle_mouse_event(RawMouseEvent("up", 600, 400, 2.200, button="left"))

    clock.now = 2.300
    doc = recorder.stop()
    assert [(e.event_type, e.x, e.timestamp_ms) for e in doc.mouse_events] == [
        ("down", 600, 150),
        ("up", 600, 200),
    ]


def test_keyboard_only_filter_never_enables_mouse_hook_and_discards_mouse() -> None:
    clock = FakeClock(1.0)
    hooks = FakeHookManager()
    recorder = MacroRecorderService(hook_manager=hooks, clock=clock)

    recorder.start(
        CaptureFilters(
            record_keyboard=True,
            record_mouse_buttons=False,
            record_mouse_movement=False,
        )
    )
    assert hooks.mouse_configs[-1] == (False, False, 10)
    assert len(hooks.mouse_listeners) == 0

    recorder.handle_mouse_event(RawMouseEvent("move", 100, 200, 1.050))
    recorder.handle_mouse_event(RawMouseEvent("down", 100, 200, 1.060, button="left"))

    clock.now = 1.200
    doc = recorder.stop()
    assert doc.mouse_events == []


def test_mouse_movement_only_filter_discards_keyboard_and_clicks_and_throttles() -> None:
    clock = FakeClock(2.0)
    hooks = FakeHookManager()
    recorder = MacroRecorderService(hook_manager=hooks, clock=clock)

    recorder.start(
        CaptureFilters(
            record_keyboard=False,
            record_mouse_buttons=False,
            record_mouse_movement=True,
            mouse_move_throttle_ms=20,
        )
    )
    assert hooks.mouse_configs[-1] == (False, True, 20)
    assert len(hooks.kb_listeners) == 0

    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x41, 30, False, 2.010))
    recorder.handle_mouse_event(RawMouseEvent("down", 10, 10, 2.020, button="left"))
    recorder.handle_mouse_event(RawMouseEvent("move", 100, 100, 2.000))
    recorder.handle_mouse_event(RawMouseEvent("move", 110, 110, 2.010))
    recorder.handle_mouse_event(RawMouseEvent("move", 130, 140, 2.025))

    clock.now = 2.100
    doc = recorder.stop()
    assert doc.keyboard_actions == []
    assert [(e.x, e.y, e.timestamp_ms, e.editable) for e in doc.mouse_events] == [
        (100, 100, 0, False),
        (130, 140, 25, False),
    ]
