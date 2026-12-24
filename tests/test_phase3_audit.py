"""Testes de regressão da Fase 3 (Auditoria v2.3.1): motores Core (Hotkeys, Recorder, Editor, Player e AutoClicker)."""

from __future__ import annotations

import random
import threading

import pytest

from macker.core.autoclicker import AutoClickerService
from macker.core.editor import MacroEditorService
from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.player import MacroPlayerService, build_schedule
from macker.core.recorder import MacroRecorderService
from macker.models import (
    AutoClickerConfig,
    CaptureFilters,
    HotkeyBinding,
    HotkeyConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    TargetWindowConfig,
)
from macker.native.win32_hooks import RawKeyboardEvent, RawMouseEvent


class _FakeHookManager:
    def __init__(self) -> None:
        self.kb_listeners: list = []
        self.mouse_listeners: list = []
        self.capture_cb = None
        self.mouse_configs: list[tuple[bool, bool, int]] = []

    def add_keyboard_listener(self, cb) -> None:
        if cb not in self.kb_listeners:
            self.kb_listeners.append(cb)

    def remove_keyboard_listener(self, cb) -> None:
        if cb in self.kb_listeners:
            self.kb_listeners.remove(cb)

    def add_mouse_listener(self, cb) -> None:
        if cb not in self.mouse_listeners:
            self.mouse_listeners.append(cb)

    def remove_mouse_listener(self, cb) -> None:
        if cb in self.mouse_listeners:
            self.mouse_listeners.remove(cb)

    def configure_mouse_capture(
        self, *, buttons: bool, movement: bool, throttle_ms: int = 10
    ) -> None:
        self.mouse_configs.append((buttons, movement, throttle_ms))

    def set_key_capture_callback(self, cb) -> None:
        self.capture_cb = cb

    def emit_key(self, event: RawKeyboardEvent) -> None:
        if self.capture_cb is not None:
            self.capture_cb(event)
            if event.is_down:
                return
        for cb in list(self.kb_listeners):
            cb(event)


class _RecordingBackend:
    def __init__(self, clock_fn=lambda: 0.0) -> None:
        self._clock = clock_fn
        self.calls: list[tuple] = []
        self.timed_calls: list[tuple[float, tuple]] = []

    def _rec(self, item: tuple) -> None:
        self.calls.append(item)
        self.timed_calls.append((self._clock(), item))

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self._rec(("key_down", vk_code, scan_code, extended))

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self._rec(("key_up", vk_code, scan_code, extended))

    def mouse_move(self, x: int, y: int) -> None:
        self._rec(("mouse_move", x, y))

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self._rec(("mouse_down", button, x, y))

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self._rec(("mouse_up", button, x, y))

    def mouse_click(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self._rec(("mouse_click", button, x, y))

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None:
        self._rec(("mouse_wheel", delta, x, y))

    def refresh_virtual_desktop_metrics(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)


def test_hotkeys_reconciles_stuck_modifier_after_uac_ignores_altgr_and_respects_emergency_when_idle() -> None:
    hooks = _FakeHookManager()
    physical_down: set[int] = set()
    fired: list[str] = []

    cfg = HotkeyConfig(
        record_toggle=HotkeyBinding(vk_code=0x70, ctrl=False),  # F1
        play_toggle=HotkeyBinding(vk_code=0x70, ctrl=True),     # Ctrl+F1
    )
    active = [False]
    mgr = GlobalHotkeyManager(
        hooks,  # type: ignore[arg-type]
        cfg,
        key_state_fn=lambda vk: vk in physical_down,
    )
    mgr.set_callbacks(
        on_record_toggle=lambda: fired.append("record"),
        on_play_toggle=lambda: fired.append("play"),
        on_emergency_stop=lambda: fired.append("emergency"),
        is_operation_active=lambda: active[0],
    )

    # AUD-40: Ctrl pressionado, depois KeyUp perdido durante UAC (estado físico limpa)
    physical_down.add(0xA2)
    hooks.emit_key(RawKeyboardEvent(True, 0xA2, 29, False, 1.0))
    physical_down.clear()
    physical_down.add(0x70)
    hooks.emit_key(RawKeyboardEvent(True, 0x70, 59, False, 1.1))
    physical_down.clear()
    hooks.emit_key(RawKeyboardEvent(False, 0x70, 59, False, 1.15))
    assert fired == ["record"]

    # AUD-41: AltGr LCtrl sintético (scan_code=0x21D) ignorado em _handle_key e captura
    hooks.emit_key(RawKeyboardEvent(True, 0xA2, 0x21D, False, 1.2))
    assert 0xA2 not in mgr.get_pressed_vks()

    # AUD-41: Modificador pré-segurado antes de start_binding_capture é semeado; sessão antiga não cancela nova
    physical_down.add(0xA2)
    hooks.emit_key(RawKeyboardEvent(True, 0xA2, 29, False, 1.3))
    cap1: list[HotkeyBinding] = []
    cap2: list[HotkeyBinding] = []
    session1 = mgr.start_binding_capture(cap1.append)
    hooks.emit_key(RawKeyboardEvent(True, 0x70, 59, False, 1.35))
    assert len(cap1) == 1
    assert (cap1[0].vk_code, cap1[0].ctrl) == (0x70, True)

    physical_down.clear()
    hooks.emit_key(RawKeyboardEvent(False, 0x70, 59, False, 1.4))
    hooks.emit_key(RawKeyboardEvent(False, 0xA2, 29, False, 1.41))

    s_old = mgr.start_binding_capture(cap1.append)
    s_new = mgr.start_binding_capture(cap2.append)
    assert mgr.cancel_capture(s_old) is False
    assert session1 != s_new
    hooks.emit_key(RawKeyboardEvent(True, 0xA2, 0x21D, False, 1.45))  # AltGr ignorado na captura
    hooks.emit_key(RawKeyboardEvent(True, 0x71, 60, False, 1.5))  # F2
    assert len(cap2) == 1
    assert (cap2[0].vk_code, cap2[0].ctrl) == (0x71, False)
    hooks.emit_key(RawKeyboardEvent(False, 0x71, 60, False, 1.55))

    # AUD-42: Mesmo binding em emergency_stop e record_toggle -> ocioso dispara record, ativo dispara emergency
    shared = HotkeyConfig(record_toggle=HotkeyBinding(vk_code=0x72))  # F3
    shared.emergency_stop = HotkeyBinding(vk_code=0x72)
    with mgr._lock:
        mgr._config = shared
    fired.clear()

    active[0] = False
    hooks.emit_key(RawKeyboardEvent(True, 0x72, 61, False, 2.0))
    hooks.emit_key(RawKeyboardEvent(False, 0x72, 61, False, 2.05))
    active[0] = True
    hooks.emit_key(RawKeyboardEvent(True, 0x72, 61, False, 2.1))
    hooks.emit_key(RawKeyboardEvent(False, 0x72, 61, False, 2.15))
    assert fired == ["record", "emergency"]


def test_recorder_closes_held_mouse_on_stop_and_allows_mouse_up_over_macker() -> None:
    now = 5.0
    recorder = MacroRecorderService(
        clock=lambda: now,
        point_in_pid_fn=lambda x, y, pid: x < 200 and pid == 999,
    )
    recorder.start(
        CaptureFilters(
            record_keyboard=False,
            record_mouse_buttons=True,
            record_mouse_movement=True,
            mouse_move_throttle_ms=0,
        ),
        ignore_pid=999,
    )

    # Pressiona esquerdo fora do Macker (600, 400) e solta sobre o Macker (100, 100) -> ambos gravados
    recorder.handle_mouse_event(RawMouseEvent("down", 600, 400, 5.010, button="left"))
    recorder.handle_mouse_event(RawMouseEvent("up", 100, 100, 5.080, button="left"))

    # Pressiona direito em (500, 300), move para (550, 350) e para sem MouseUp -> stop() fecha em (550, 350)
    recorder.handle_mouse_event(RawMouseEvent("down", 500, 300, 5.100, button="right"))
    recorder.handle_mouse_event(RawMouseEvent("move", 550, 350, 5.150))
    now = 5.200
    doc = recorder.stop()

    assert [(e.event_type, e.button, e.x, e.y, e.timestamp_ms) for e in doc.mouse_events] == [
        ("down", "left", 600, 400, 10),
        ("up", "left", 100, 100, 80),
        ("down", "right", 500, 300, 100),
        ("move", None, 550, 350, 150),
        ("up", "right", 550, 350, 200),
    ]


def test_recorder_preserves_long_held_shift_on_stop_combo_and_filters_pre_start_events() -> None:
    now = 10.0
    counts_seen: list[tuple[int, int]] = []
    recorder = MacroRecorderService(
        clock=lambda: now,
        on_counts_changed=lambda k, m: counts_seen.append((k, m)),
    )
    recorder.start(
        CaptureFilters(
            record_keyboard=True,
            record_mouse_buttons=True,
            record_mouse_movement=False,
        ),
        ignored_bindings=[HotkeyBinding(vk_code=0x1B, shift=True)],  # Shift+Esc
    )
    assert recorder.is_recording is True

    # AUD-45: eventos anteriores a _start_perf são descartados (não viram 0 ms)
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x41, 30, False, 9.950))
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0x41, 30, False, 9.980))
    recorder.handle_mouse_event(RawMouseEvent("down", 300, 300, 9.990, button="left"))

    # AUD-44: Shift segurado por 8000 ms enquanto joga, depois Shift+Esc para gravar
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0xA0, 42, False, 10.000))  # LShift down
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x57, 17, False, 10.100))  # W down
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0x57, 17, False, 10.200))  # W up
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x1B, 1, False, 18.000))   # Esc (stop)
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0x1B, 1, False, 18.020))
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0xA0, 42, False, 18.030))

    now = 18.050
    doc = recorder.stop()
    assert recorder.is_recording is False
    assert doc.mouse_events == []
    assert [(a.vk_code, a.start_ms, a.duration_ms) for a in doc.keyboard_actions] == [
        (0xA0, 0, 8000),
        (0x57, 100, 100),
    ]
    assert len(counts_seen) >= 2


def test_recorder_suppresses_pre_held_hotkey_modifier_and_initial_repeat() -> None:
    now = 20.0
    recorder = MacroRecorderService(clock=lambda: now)
    recorder.start(
        CaptureFilters(
            record_keyboard=True,
            record_mouse_buttons=False,
            record_mouse_movement=False,
        ),
        ignored_bindings=[HotkeyBinding(vk_code=0x70, ctrl=True)],  # Ctrl+F1
        initial_held_vks={0xA2, 0x70},
    )

    # Auto-repeat de Ctrl e F1 após o start e mesmo após Ctrl ser solto antes de F1
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0xA2, 29, False, 20.020))
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x70, 59, False, 20.030))
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0xA2, 29, False, 20.060))
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x70, 59, False, 20.080))  # Ainda repeat de F1!
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0x70, 59, False, 20.110))

    # AltGr sintético também deve ser ignorado
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0xA2, 0x21D, False, 20.150))

    # Novo aperto intencional de F1 depois do KeyUp deve ser gravado normalmente
    recorder.handle_keyboard_event(RawKeyboardEvent(True, 0x70, 59, False, 20.300))
    recorder.handle_keyboard_event(RawKeyboardEvent(False, 0x70, 59, False, 20.350))

    now = 20.400
    doc = recorder.stop()
    assert [(a.vk_code, a.start_ms, a.duration_ms) for a in doc.keyboard_actions] == [
        (0x70, 300, 50),
    ]


def test_editor_validates_mutations_and_restores_clean_dirty_flag_on_undo() -> None:
    doc = MacroDocument(
        keyboard_actions=[
            KeyboardAction(
                id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=100, duration_ms=50
            ),
        ]
    )
    editor = MacroEditorService(doc)
    assert editor.is_dirty is False

    # AUD-47: campos inválidos falham ANTES de empurrar undo ou mutar ação
    with pytest.raises(ValueError):
        editor.change_key("kb-1", vk_code=-1, scan_code=0, extended=False, key_name="Bad")
    with pytest.raises(ValueError):
        editor.update_keyboard_action(
            "kb-1",
            vk_code=999,
            scan_code=0,
            extended=False,
            key_name="",
            start_ms=0,
            duration_ms=10,
        )
    assert editor.can_undo is False
    assert editor.is_dirty is False
    assert editor.get_keyboard_action("kb-1").vk_code == 0x57

    # AUD-48: undo voltando ao ponto salvo restaura is_dirty = False
    editor.update_timing("kb-1", start_ms=200, duration_ms=60)
    assert editor.is_dirty is True
    assert editor.undo() is True
    assert editor.is_dirty is False

    assert editor.redo() is True
    assert editor.is_dirty is True
    editor.mark_saved()
    assert editor.is_dirty is False

    editor.update_timing("kb-1", start_ms=300, duration_ms=70)
    assert editor.is_dirty is True
    assert editor.undo() is True
    assert editor.is_dirty is False  # voltou ao ponto salvo (profundidade 1)
    assert editor.undo() is True
    assert editor.is_dirty is True   # anterior ao ponto salvo
    assert editor.redo() is True
    assert editor.is_dirty is False

    # Ramificar histórico descartando o futuro salvo invalida o save depth anterior
    assert editor.undo() is True
    editor.update_timing("kb-1", start_ms=400, duration_ms=80)
    assert editor.undo() is True
    assert editor.is_dirty is True


def test_build_schedule_preserves_same_ms_mouse_down_then_up_and_merges_overlapping_keys() -> None:
    doc = MacroDocument(
        keyboard_actions=[
            # W sobrepostos -> fundem para [0..550]
            KeyboardAction(id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=500),
            KeyboardAction(id="kb-2", vk_code=0x57, scan_code=17, key_name="W", start_ms=50, duration_ms=500),
            # Space sequenciais contíguos [0..100] + [100..200] -> preservam ambos os toques
            KeyboardAction(id="kb-3", vk_code=0x20, scan_code=57, key_name="Space", start_ms=0, duration_ms=100),
            KeyboardAction(id="kb-4", vk_code=0x20, scan_code=57, key_name="Space", start_ms=100, duration_ms=100),
        ],
        mouse_events=[
            MouseEvent(id="ms-1", event_type="down", timestamp_ms=100, x=10, y=20, button="left"),
            MouseEvent(id="ms-2", event_type="up", timestamp_ms=100, x=10, y=20, button="left"),
        ],
    )

    schedule = build_schedule(doc)

    mouse_seq = [(s.time_ms, s.kind) for s in schedule if s.kind.startswith("mouse_")]
    assert mouse_seq == [(100, "mouse_down"), (100, "mouse_up")]

    w_seq = [(s.time_ms, s.kind) for s in schedule if s.vk_code == 0x57]
    assert w_seq == [(0, "key_down"), (550, "key_up")]

    space_seq = [(s.time_ms, s.kind) for s in schedule if s.vk_code == 0x20]
    assert space_seq == [
        (0, "key_down"),
        (100, "key_up"),
        (100, "key_down"),
        (200, "key_up"),
    ]


def test_player_restores_held_keys_after_safe_focus_pause_releases_between_cycles_and_guards_0ms_infinite_loop() -> None:
    # AUD-51: restaura tecla segurada ao retomar foco
    doc_w = MacroDocument(
        keyboard_actions=[
            KeyboardAction(id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100),
        ]
    )
    target = TargetWindowConfig(
        mode="window", hwnd=10, process_name="game.exe", resume_delay_ms=0
    )
    now = 0.0
    focus_calls = 0

    def _wait_adv(t: float, _ev: threading.Event | None) -> bool:
        nonlocal now
        now = max(now, t)
        return True

    def _focus_toggle(_cfg: TargetWindowConfig) -> bool:
        nonlocal focus_calls
        focus_calls += 1
        return focus_calls not in (4, 5)

    backend1 = _RecordingBackend(lambda: now)
    player1 = MacroPlayerService(
        input_backend=backend1,
        clock=lambda: now,
        wait_fn=_wait_adv,
        focus_checker=_focus_toggle,
        use_high_res_timer=False,
    )
    player1.play_blocking(doc_w, repeat=1, speed=1.0, target_window=target)
    assert backend1.calls == [
        ("key_down", 0x57, 17, False),
        ("key_up", 0x57, 17, False),
        ("key_down", 0x57, 17, False),
        ("key_up", 0x57, 17, False),
    ]

    # AUD-52: NaN/Inf levantam ValueError
    with pytest.raises(ValueError):
        player1.play_blocking(doc_w, speed=float("nan"))
    with pytest.raises(ValueError):
        player1.play(doc_w, speed=float("inf"))

    # AUD2-06: macro 0ms em múltiplos ciclos respeita piso mínimo de 10 ms entre iterações
    doc_0ms = MacroDocument(
        mouse_events=[MouseEvent(id="ms-1", event_type="move", timestamp_ms=0, x=10, y=10)]
    )
    now2 = 0.0
    waits2: list[float] = []

    def _wait2(t: float, _ev: threading.Event | None) -> bool:
        nonlocal now2
        if t > now2:
            waits2.append(t - now2)
            now2 = t
        return True

    player2 = MacroPlayerService(
        input_backend=_RecordingBackend(lambda: now2),
        clock=lambda: now2,
        wait_fn=_wait2,
        use_high_res_timer=False,
    )
    player2.play_blocking(doc_0ms, repeat=3, speed=50.0, cycle_delay_ms=0)
    assert now2 >= 0.020 - 1e-9
    assert len([d for d in waits2 if d >= 0.010 - 1e-9]) >= 2

    # AUD2-10 & AUD2-15: botão órfão é solto ao fim do ciclo 1 antes do delay; play_blocking emite "running" e bloqueia reentrância
    doc_orphan = MacroDocument(
        mouse_events=[
            MouseEvent(id="ms-1", event_type="down", timestamp_ms=0, x=50, y=50, button="left"),
        ]
    )
    now3 = 0.0
    states3: list[str] = []
    backend3 = _RecordingBackend(lambda: now3)
    player3: MacroPlayerService

    def _wait3(t: float, _ev: threading.Event | None) -> bool:
        nonlocal now3
        # Tenta reentrância no meio do play_blocking -> deve ser ignorada
        player3.play_blocking(doc_orphan, repeat=1)
        now3 = max(now3, t)
        return True

    player3 = MacroPlayerService(
        input_backend=backend3,
        clock=lambda: now3,
        wait_fn=_wait3,
        use_high_res_timer=False,
        on_state_changed=states3.append,
    )
    player3.play_blocking(doc_orphan, repeat=2, speed=1.0, cycle_delay_ms=50)
    assert states3 == ["running", "idle"]
    assert backend3.timed_calls == [
        (0.0, ("mouse_down", "left", 50, 50)),
        (0.0, ("mouse_up", "left", None, None)),
        (0.050, ("mouse_down", "left", 50, 50)),
        (0.050, ("mouse_up", "left", None, None)),
    ]


def test_autoclicker_aborts_double_second_click_and_long_hold_on_focus_loss_and_prevents_zero_gap() -> None:
    target = TargetWindowConfig(
        mode="window", hwnd=77, process_name="game.exe", resume_delay_ms=0
    )

    # AUD-53 (double): perde foco durante gap_s -> não dispara o 2º clique
    now1 = 0.0
    focused1 = [True]
    checks1 = 0
    backend1 = _RecordingBackend(lambda: now1)
    svc1: AutoClickerService

    def _wait1(t: float, _ev: threading.Event | None) -> bool:
        nonlocal now1
        now1 = max(now1, t)
        return True

    def _focus1(_cfg: TargetWindowConfig) -> bool:
        nonlocal checks1
        checks1 += 1
        # 1a checagem (loop), 2a (pré-1o pulso), 3a (início 1o hold / fim) -> perde foco antes do 2o pulso
        if checks1 >= 3:
            focused1[0] = False
        return focused1[0]

    def _on_state1(st: str) -> None:
        if st == "paused_focus":
            svc1.stop(wait=False)

    svc1 = AutoClickerService(
        input_backend=backend1,
        clock=lambda: now1,
        wait_fn=_wait1,
        focus_checker=_focus1,
        use_high_res_timer=False,
        on_state_changed=_on_state1,
    )
    svc1.run_blocking(
        AutoClickerConfig(
            button="left",
            click_type="double",
            milliseconds=50,
            click_hold_ms=0,
            repeat_mode="count",
            repeat_count=1,
        ),
        target_window=target,
    )
    downs1 = [c for c in backend1.calls if c[0] in ("mouse_down", "mouse_click")]
    assert len(downs1) == 1

    # AUD-53 (long hold): perde foco após primeira fatia de 50 ms e solta botão antes dos 500 ms
    now2 = 0.0
    checks2 = 0
    backend2 = _RecordingBackend(lambda: now2)
    svc2: AutoClickerService

    def _wait2(t: float, _ev: threading.Event | None) -> bool:
        nonlocal now2
        now2 = max(now2, t)
        return True

    def _focus2(_cfg: TargetWindowConfig) -> bool:
        nonlocal checks2
        checks2 += 1
        return checks2 <= 2

    def _on_state2(st: str) -> None:
        if st == "paused_focus":
            svc2.stop(wait=False)

    svc2 = AutoClickerService(
        input_backend=backend2,
        clock=lambda: now2,
        wait_fn=_wait2,
        focus_checker=_focus2,
        use_high_res_timer=False,
        on_state_changed=_on_state2,
    )
    svc2.run_blocking(
        AutoClickerConfig(
            button="left",
            click_type="single",
            milliseconds=600,
            click_hold_ms=500,
            repeat_mode="count",
            repeat_count=1,
        ),
        target_window=target,
    )
    up_times = [t for t, c in backend2.timed_calls if c[0] == "mouse_up"]
    assert len(up_times) == 1
    assert up_times[0] < 0.200

    # AUD-54 & AUD2-15: garante gap mínimo >= 2 ms entre Up e próximo Down mesmo com jitter negativo
    now3 = 0.0
    states3: list[str] = []
    backend3 = _RecordingBackend(lambda: now3)
    svc3: AutoClickerService

    class _MinJitterRng(random.Random):
        def randint(self, a: int, b: int) -> int:
            return a

    def _wait3(t: float, _ev: threading.Event | None) -> bool:
        nonlocal now3
        assert svc3.run_blocking(AutoClickerConfig()) == 0
        now3 = max(now3, t)
        return True

    svc3 = AutoClickerService(
        input_backend=backend3,
        clock=lambda: now3,
        wait_fn=_wait3,
        rng=_MinJitterRng(0),
        use_high_res_timer=False,
        on_state_changed=states3.append,
    )
    count3 = svc3.run_blocking(
        AutoClickerConfig(
            button="left",
            click_type="single",
            milliseconds=20,
            jitter_ms=10,
            click_hold_ms=15,
            repeat_mode="count",
            repeat_count=3,
        )
    )
    assert count3 == 3
    assert states3 == ["running", "idle"]
    up1 = backend3.timed_calls[1]
    down2 = backend3.timed_calls[2]
    up2 = backend3.timed_calls[3]
    down3 = backend3.timed_calls[4]
    assert up1[1][0] == "mouse_up" and down2[1][0] == "mouse_down"
    assert (down2[0] - up1[0]) >= 0.002 - 1e-9
    assert (down3[0] - up2[0]) >= 0.002 - 1e-9
