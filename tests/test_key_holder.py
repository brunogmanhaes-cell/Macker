"""Testes unitários e de concorrência do KeyHolderService (v3.5.0, offline)."""

from __future__ import annotations

import threading
import time
from typing import Callable

from macker.core.autoclicker import AutoClickerService
from macker.core.key_holder import KeyHolderService, KeyHolderState
from macker.models import (
    AutoClickerConfig,
    KeyHolderConfig,
    KeyHolderSlot,
    TargetWindowConfig,
)
from macker.native.win32_window import TargetWindowStatus


class _FakeInputBackend:
    """Backend thread-safe em memória sem qualquer chamada Win32."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.events: list[tuple] = []

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        with self._lock:
            self.events.append(("key_down", vk_code, scan_code, extended))

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        with self._lock:
            self.events.append(("key_up", vk_code, scan_code, extended))

    def mouse_move(self, x: int, y: int) -> None:
        with self._lock:
            self.events.append(("mouse_move", x, y))

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        with self._lock:
            self.events.append(("mouse_down", button, x, y))

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        with self._lock:
            self.events.append(("mouse_up", button, x, y))

    def mouse_click(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        with self._lock:
            self.events.append(("mouse_click", button, x, y))

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None:
        with self._lock:
            self.events.append(("mouse_wheel", delta, x, y))

    def refresh_virtual_desktop_metrics(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)

    def snapshot(self) -> list[tuple]:
        with self._lock:
            return list(self.events)


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self._lock = threading.Lock()
        self._now = start

    def __call__(self) -> float:
        with self._lock:
            return self._now

    def advance_to(self, target_t: float) -> None:
        with self._lock:
            if target_t > self._now:
                self._now = target_t


def _wait_until_cond(cond: Callable[[], bool], timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(0.002)
    return cond()


def test_multi_slot_simultaneous_keyboard_and_mouse_holds() -> None:
    backend = _FakeInputBackend()
    cfg = KeyHolderConfig(
        slots=[
            KeyHolderSlot(id="w", target_kind="keyboard", vk_code=0x57, scan_code=0x11),
            KeyHolderSlot(id="mb", target_kind="mouse", mouse_button="left"),
            KeyHolderSlot(id="off", target_kind="keyboard", vk_code=0x41, enabled=False),
        ]
    )
    states: list[KeyHolderState] = []
    svc = KeyHolderService(
        backend,
        config=cfg,
        wait_fn=lambda target, stop_ev: not stop_ev.wait(timeout=0.005),
        on_state_changed=states.append,
    )

    try:
        assert svc.set_slot_active("off", True) is False
        assert svc.set_slot_active("missing", True) is False
        assert svc.start_all() == 2
        assert _wait_until_cond(lambda: svc.get_held_vks_and_buttons() == ({0x57}, {"left"}))

        snap = svc.get_snapshot()
        assert snap["w"].held_down is True
        assert snap["mb"].held_down is True
        assert snap["off"].active is False

        # toggle_slot desativa apenas "w" mantendo "mb" segurado
        assert svc.toggle_slot("w") is True
        assert svc.get_held_vks_and_buttons() == (set(), {"left"})
        assert svc.state == "running"

        # stop_all libera "mb" e volta para idle
        svc.stop_all(wait=True)
        assert svc.state == "idle"
        assert svc.get_held_vks_and_buttons() == (set(), set())
        events = backend.snapshot()
        assert ("key_down", 0x57, 0x11, False) in events
        assert ("key_up", 0x57, 0x11, False) in events
        assert ("mouse_down", "left", None, None) in events
        assert ("mouse_up", "left", None, None) in events
        assert "running" in states
        assert states[-1] == "idle"
    finally:
        svc.stop_all(wait=True)


def test_concurrency_key_holder_and_autoclicker_simultaneous() -> None:
    backend = _FakeInputBackend()
    clock = _FakeClock()
    kh_cfg = KeyHolderConfig(
        slots=[KeyHolderSlot(id="hold_w", target_kind="keyboard", vk_code=0x57, scan_code=0x11)]
    )
    ac_cfg = AutoClickerConfig(
        target_kind="mouse",
        button="left",
        click_type="single",
        milliseconds=10,
        click_hold_ms=0,
        repeat_mode="count",
        repeat_count=8,
    )

    kh = KeyHolderService(
        backend,
        config=kh_cfg,
        clock=clock,
        wait_fn=lambda _t, stop_ev: not stop_ev.wait(timeout=0.002),
    )
    ac = AutoClickerService(
        backend,
        clock=clock,
        wait_fn=lambda target, stop_ev: (clock.advance_to(target) or True) if not stop_ev.is_set() else False,
        use_high_res_timer=False,
    )

    try:
        assert kh.set_slot_active("hold_w", True) is True
        assert _wait_until_cond(lambda: kh.get_held_vks_and_buttons()[0] == {0x57})

        performed = ac.run_blocking(ac_cfg)
        assert performed == 8
        # Key Holder continua segurando W enquanto o Auto Clicker termina
        assert kh.state == "running"
        assert kh.get_held_vks_and_buttons()[0] == {0x57}
    finally:
        ac.stop(wait=True)
        kh.stop_all(wait=True)

    events = backend.snapshot()
    click_events = [e for e in events if e[0] == "mouse_click" and e[1] == "left"]
    assert len(click_events) == 8
    assert ("key_down", 0x57, 0x11, False) in events
    assert ("key_up", 0x57, 0x11, False) in events


def test_auto_repress_sequence_and_repress_count() -> None:
    backend = _FakeInputBackend()
    clock = _FakeClock()
    cfg = KeyHolderConfig(
        slots=[
            KeyHolderSlot(
                id="r1",
                target_kind="keyboard",
                vk_code=0x57,
                scan_code=0x11,
                auto_repress_ms=100,
            )
        ]
    )
    done = threading.Event()
    wait_calls: list[float] = []

    def fake_wait(target_t: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        wait_calls.append(round(target_t - clock(), 4))
        clock.advance_to(target_t)
        if svc.get_snapshot()["r1"].repress_count >= 2:
            done.set()
            return False
        return True

    svc = KeyHolderService(backend, config=cfg, clock=clock, wait_fn=fake_wait)
    try:
        assert svc.set_slot_active("r1", True) is True
        assert done.wait(timeout=2.0)
        svc.stop_all(wait=True)
    finally:
        svc.stop_all(wait=True)

    events = backend.snapshot()
    # Sequência inicial down -> (up -> gap 2ms -> down) x 2 -> up final
    assert events[:5] == [
        ("key_down", 0x57, 0x11, False),
        ("key_up", 0x57, 0x11, False),
        ("key_down", 0x57, 0x11, False),
        ("key_up", 0x57, 0x11, False),
        ("key_down", 0x57, 0x11, False),
    ]
    assert events[-1] == ("key_up", 0x57, 0x11, False)
    assert svc.get_snapshot()["r1"].repress_count >= 2
    assert any(abs(dt - 0.002) < 0.0005 for dt in wait_calls)


def test_press_to_release_per_slot_and_global_with_debounce() -> None:
    backend = _FakeInputBackend()
    clock = _FakeClock()
    pressed_vks: set[int] = set()
    stage = {"step": 0}
    re_pressed = threading.Event()

    cfg = KeyHolderConfig(
        slots=[
            KeyHolderSlot(
                id="s_slot",
                target_kind="keyboard",
                vk_code=0x57,
                scan_code=0x11,
                press_to_release_vks=[0x10],  # Shift libera apenas s_slot
            ),
            KeyHolderSlot(
                id="s_other",
                target_kind="keyboard",
                vk_code=0x45,
                scan_code=0x12,
                press_to_release_vks=[],
            ),
        ],
        global_pause_vks=[0x0D],  # Enter libera todos os slots
    )

    def fake_wait(target_t: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        clock.advance_to(target_t)
        s = stage["step"]
        if s == 0:
            # Ambos segurados -> pressionar Shift (slot-local)
            snap = svc.get_snapshot()
            if snap["s_slot"].held_down and snap["s_other"].held_down:
                pressed_vks.add(0x10)
                stage["step"] = 1
        elif s == 1:
            # s_slot liberado, s_other continua segurado -> soltar Shift
            snap = svc.get_snapshot()
            if snap["s_slot"].paused_by_key and not snap["s_slot"].held_down and snap["s_other"].held_down:
                pressed_vks.discard(0x10)
                stage["step"] = 2
        elif s == 2:
            # Após debounce de 15ms, s_slot volta -> pressionar Enter (global)
            snap = svc.get_snapshot()
            if not snap["s_slot"].paused_by_key and snap["s_slot"].held_down:
                pressed_vks.add(0x0D)
                stage["step"] = 3
        elif s == 3:
            # Ambos liberados pelo global_pause_vks -> soltar Enter
            snap = svc.get_snapshot()
            if snap["s_slot"].paused_by_key and snap["s_other"].paused_by_key:
                pressed_vks.discard(0x0D)
                stage["step"] = 4
        elif s == 4:
            # Após debounce, ambos restaurados
            snap = svc.get_snapshot()
            if snap["s_slot"].held_down and snap["s_other"].held_down:
                re_pressed.set()
                return False
        return True

    svc = KeyHolderService(
        backend,
        config=cfg,
        clock=clock,
        wait_fn=fake_wait,
        key_state_fn=lambda vk: vk in pressed_vks,
    )
    try:
        assert svc.start_all() == 2
        assert re_pressed.wait(timeout=2.0)
        assert stage["step"] == 4
    finally:
        svc.stop_all(wait=True)

    # Verifica que W teve múltiplos ciclos down/up (inicial, pause slot, pause global, stop)
    w_ups = [e for e in backend.snapshot() if e == ("key_up", 0x57, 0x11, False)]
    e_ups = [e for e in backend.snapshot() if e == ("key_up", 0x45, 0x12, False)]
    assert len(w_ups) >= 3
    assert len(e_ups) >= 2


def test_safety_release_on_focus_user_update_config_and_forced_stop() -> None:
    backend = _FakeInputBackend()
    clock = _FakeClock()
    focus = {"ok": True}
    target = TargetWindowConfig(
        mode="window",
        process_name="game.exe",
        resume_delay_ms=0,
    )
    cfg = KeyHolderConfig(
        slots=[
            KeyHolderSlot(id="a", target_kind="keyboard", vk_code=0x57, scan_code=0x11),
            KeyHolderSlot(id="b", target_kind="mouse", mouse_button="right"),
        ]
    )

    svc = KeyHolderService(
        backend,
        config=cfg,
        target_window=target,
        clock=clock,
        wait_fn=lambda target_t, stop_ev: (clock.advance_to(target_t) or True) if not stop_ev.wait(timeout=0.004) else False,
        focus_checker=lambda _tw: focus["ok"],
    )

    try:
        assert svc.start_all() == 2
        assert _wait_until_cond(lambda: svc.get_held_vks_and_buttons() == ({0x57}, {"right"}))

        # 1) Safety Release em paused_focus
        focus["ok"] = False
        assert _wait_until_cond(lambda: svc.state == "paused_focus")
        assert svc.get_held_vks_and_buttons() == (set(), set())

        focus["ok"] = True
        assert _wait_until_cond(lambda: svc.state == "running" and svc.get_held_vks_and_buttons() == ({0x57}, {"right"}))

        # 2) Safety Release em paused_user
        assert svc.pause_by_user() is True
        assert svc.state == "paused_user"
        assert svc.get_held_vks_and_buttons() == (set(), set())

        assert svc.resume_by_user() is True
        assert _wait_until_cond(lambda: svc.state == "running" and svc.get_held_vks_and_buttons() == ({0x57}, {"right"}))

        # 3) Safety Release ao desabilitar slot "a" e remover slot "b" em update_config
        new_cfg = KeyHolderConfig(
            slots=[
                KeyHolderSlot(
                    id="a",
                    enabled=False,
                    target_kind="keyboard",
                    vk_code=0x57,
                    scan_code=0x11,
                ),
            ]
        )
        svc.update_config(new_cfg)
        assert svc.get_held_vks_and_buttons() == (set(), set())
        assert svc.state == "idle"
    finally:
        svc.stop_all(wait=True)

    # 4) Forced stop libera tudo
    svc2 = KeyHolderService(
        backend,
        config=cfg,
        wait_fn=lambda _t, stop_ev: not stop_ev.wait(timeout=0.005),
    )
    assert svc2.start_all() == 2
    assert _wait_until_cond(lambda: svc2.get_held_vks_and_buttons() == ({0x57}, {"right"}))
    svc2.stop_all(wait=True)
    assert svc2.get_held_vks_and_buttons() == (set(), set())
    assert svc2.state == "idle"


def test_target_lost_pause_timeout_stop_and_one_shot_alert() -> None:
    # A) "pause" com escalonamento para stop após target_lost_timeout_s
    backend_a = _FakeInputBackend()
    clock_a = _FakeClock()
    alerts_a: list[tuple[TargetWindowStatus, str]] = []
    status_a = {"val": "focused"}
    target_a = TargetWindowConfig(
        mode="window",
        process_name="game.exe",
        on_target_lost_action="pause",
        target_lost_timeout_s=1,
        resume_delay_ms=0,
    )
    svc_a = KeyHolderService(
        backend_a,
        config=KeyHolderConfig(slots=[KeyHolderSlot(id="w", vk_code=0x57, scan_code=0x11)]),
        target_window=target_a,
        clock=clock_a,
        wait_fn=lambda target_t, stop_ev: (clock_a.advance_to(target_t) or True) if not stop_ev.wait(timeout=0.002) else False,
        target_status_checker=lambda _tw: status_a["val"],  # type: ignore[return-value]
        on_target_lost=lambda st, r: alerts_a.append((st, r)),
    )
    try:
        assert svc_a.set_slot_active("w", True) is True
        assert _wait_until_cond(lambda: svc_a.get_held_vks_and_buttons()[0] == {0x57})
        status_a["val"] = "minimized"
        assert _wait_until_cond(lambda: svc_a.state == "idle", timeout=3.0)
    finally:
        svc_a.stop_all(wait=True)
    assert alerts_a == [("minimized", "timeout")]

    # B) "stop" encerra imediatamente
    backend_b = _FakeInputBackend()
    clock_b = _FakeClock()
    alerts_b: list[tuple[TargetWindowStatus, str]] = []
    status_b = {"val": "focused"}
    target_b = TargetWindowConfig(
        mode="window",
        process_name="game.exe",
        on_target_lost_action="stop",
        resume_delay_ms=0,
    )
    svc_b = KeyHolderService(
        backend_b,
        config=KeyHolderConfig(slots=[KeyHolderSlot(id="w", vk_code=0x57, scan_code=0x11)]),
        target_window=target_b,
        clock=clock_b,
        wait_fn=lambda target_t, stop_ev: (clock_b.advance_to(target_t) or True) if not stop_ev.wait(timeout=0.002) else False,
        target_status_checker=lambda _tw: status_b["val"],  # type: ignore[return-value]
        on_target_lost=lambda st, r: alerts_b.append((st, r)),
    )
    try:
        assert svc_b.set_slot_active("w", True) is True
        assert _wait_until_cond(lambda: svc_b.get_held_vks_and_buttons()[0] == {0x57})
        status_b["val"] = "closed"
        assert _wait_until_cond(lambda: svc_b.state == "idle", timeout=2.0)
    finally:
        svc_b.stop_all(wait=True)
    assert alerts_b == [("closed", "closed")]

    # C) "alert" emite exatamente uma vez por transição enquanto permanece perdido
    backend_c = _FakeInputBackend()
    clock_c = _FakeClock()
    alerts_c: list[tuple[TargetWindowStatus, str]] = []
    status_c = {"val": "closed"}
    ticks = {"n": 0}
    done_c = threading.Event()
    target_c = TargetWindowConfig(
        mode="window",
        process_name="game.exe",
        on_target_lost_action="alert",
        resume_delay_ms=0,
    )

    def wait_c(target_t: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        clock_c.advance_to(target_t)
        ticks["n"] += 1
        if ticks["n"] >= 5:
            done_c.set()
            return False
        return True

    svc_c = KeyHolderService(
        backend_c,
        config=KeyHolderConfig(slots=[KeyHolderSlot(id="w", vk_code=0x57, scan_code=0x11)]),
        target_window=target_c,
        clock=clock_c,
        wait_fn=wait_c,
        target_status_checker=lambda _tw: status_c["val"],  # type: ignore[return-value]
        on_target_lost=lambda st, r: alerts_c.append((st, r)),
    )
    try:
        assert svc_c.set_slot_active("w", True) is True
        assert done_c.wait(timeout=2.0)
    finally:
        svc_c.stop_all(wait=True)
    assert alerts_c == [("closed", "closed")]
