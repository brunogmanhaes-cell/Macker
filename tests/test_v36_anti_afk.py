"""Testes v3.6.0 (Feature 5.2): AntiAfkService com fake InputBackend e Safety Release."""

from __future__ import annotations

import random
import threading
import time

from macker.core.anti_afk import AntiAfkService, AntiAfkState
from macker.models import AntiAfkConfig, TargetWindowConfig
from macker.native.win32_types import is_extended_vk, vk_to_scan_code


class _FakeInputBackend:
    """Backend fake em memória para capturar pulsos Anti-AFK sem SendInput real."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.ops: list[tuple] = []

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        with self.lock:
            self.ops.append(("key_down", vk_code, scan_code, extended))

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        with self.lock:
            self.ops.append(("key_up", vk_code, scan_code, extended))

    def mouse_move(self, x: int, y: int) -> None:
        with self.lock:
            self.ops.append(("mouse_move", x, y))

    def mouse_move_relative(self, dx: int, dy: int) -> None:
        with self.lock:
            self.ops.append(("mouse_move_relative", dx, dy))

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        with self.lock:
            self.ops.append(("mouse_down", button, x, y))

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        with self.lock:
            self.ops.append(("mouse_up", button, x, y))

    def mouse_click(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        with self.lock:
            self.ops.append(("mouse_click", button, x, y))

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None:
        with self.lock:
            self.ops.append(("mouse_wheel", delta, x, y))

    def refresh_virtual_desktop_metrics(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)

    def snapshot(self) -> list[tuple]:
        with self.lock:
            return list(self.ops)


def _instant_wait(target: float, stop_ev: threading.Event | None) -> bool:
    if stop_ev is not None and stop_ev.is_set():
        return False
    return True


def test_anti_afk_mouse_jiggle_pulse_and_return() -> None:
    fake = _FakeInputBackend()
    pulsed = threading.Event()
    states: list[AntiAfkState] = []

    svc = AntiAfkService(
        fake,
        clock=lambda: 10.0,
        wait_fn=_instant_wait,
        rng=random.Random(42),
        on_state_changed=states.append,
        on_pulse=lambda count: pulsed.set() if count >= 1 else None,
    )
    cfg = AntiAfkConfig(enabled=True, mode="mouse_jiggle", interval_s=10, jitter_s=0, jiggle_px=5)

    assert svc.start(cfg) is True
    assert svc.start(cfg) is False  # não inicia duplicado
    assert pulsed.wait(timeout=2.0) is True
    svc.stop(wait=True)

    assert not svc.is_running
    assert svc.state == "idle"
    assert svc.pulse_count >= 1
    assert "running" in states
    assert states[-1] == "idle"

    ops = fake.snapshot()
    assert len(ops) >= 2
    assert ops[0] == ("mouse_move_relative", 5, 0)
    assert ops[1] == ("mouse_move_relative", -5, 0)


def test_anti_afk_key_tap_pulse_down_then_up() -> None:
    fake = _FakeInputBackend()
    pulsed = threading.Event()
    vk = 0x7E  # F15

    svc = AntiAfkService(
        fake,
        clock=lambda: 10.0,
        wait_fn=_instant_wait,
        on_pulse=lambda count: pulsed.set() if count >= 1 else None,
    )
    cfg = AntiAfkConfig(enabled=True, mode="key_tap", interval_s=10, jitter_s=0, key_vk_code=vk)

    assert svc.start(cfg) is True
    assert pulsed.wait(timeout=2.0) is True
    svc.stop(wait=True)

    expected_scan = vk_to_scan_code(vk)
    expected_ext = is_extended_vk(vk)
    ops = fake.snapshot()
    assert len(ops) >= 2
    assert ops[0] == ("key_down", vk, expected_scan, expected_ext)
    assert ops[1] == ("key_up", vk, expected_scan, expected_ext)


def test_anti_afk_scroll_pulse_up_then_down() -> None:
    fake = _FakeInputBackend()
    pulsed = threading.Event()

    svc = AntiAfkService(
        fake,
        clock=lambda: 10.0,
        wait_fn=_instant_wait,
        on_pulse=lambda count: pulsed.set() if count >= 1 else None,
    )
    cfg = AntiAfkConfig(enabled=True, mode="scroll", interval_s=10, jitter_s=0)

    assert svc.start(cfg) is True
    assert pulsed.wait(timeout=2.0) is True
    svc.stop(wait=True)

    ops = fake.snapshot()
    assert len(ops) >= 2
    assert ops[0] == ("mouse_wheel", 1, None, None)
    assert ops[1] == ("mouse_wheel", -1, None, None)


def test_anti_afk_safety_release_on_forced_stop_mid_pulse() -> None:
    for mode, expected_pair in (
        ("mouse_jiggle", (("mouse_move_relative", 4, 0), ("mouse_move_relative", -4, 0))),
        (
            "key_tap",
            (
                ("key_down", 0x10, vk_to_scan_code(0x10), is_extended_vk(0x10)),
                ("key_up", 0x10, vk_to_scan_code(0x10), is_extended_vk(0x10)),
            ),
        ),
        ("scroll", (("mouse_wheel", 1, None, None), ("mouse_wheel", -1, None, None))),
    ):
        fake = _FakeInputBackend()
        entered_hold = threading.Event()
        wait_calls = 0

        def _hold_wait(target: float, stop_ev: threading.Event | None) -> bool:
            nonlocal wait_calls
            wait_calls += 1
            if wait_calls == 1:
                # Primeiro wait é o delay antes do pulso.
                return not (stop_ev is not None and stop_ev.is_set())
            # Segundo wait é o hold no meio do pulso: trava até stop(wait=True).
            entered_hold.set()
            if stop_ev is not None:
                stop_ev.wait(timeout=2.0)
            return False

        svc = AntiAfkService(
            fake,
            clock=lambda: 0.0,
            wait_fn=_hold_wait,
        )
        cfg = AntiAfkConfig(
            enabled=True,
            mode=mode,  # type: ignore[arg-type]
            interval_s=10,
            jitter_s=0,
            jiggle_px=4,
            key_vk_code=0x10,
        )
        assert svc.start(cfg) is True
        assert entered_hold.wait(timeout=2.0) is True
        svc.stop(wait=True)

        assert not svc.is_running
        assert svc.state == "idle"
        assert svc.pulse_count == 0
        ops = fake.snapshot()
        assert ops == [expected_pair[0], expected_pair[1]]


def test_anti_afk_pauses_when_target_unfocused_and_resumes_when_focused() -> None:
    fake = _FakeInputBackend()
    focused = threading.Event()
    paused_seen = threading.Event()
    pulsed = threading.Event()
    states: list[AntiAfkState] = []

    def _on_state(st: AntiAfkState) -> None:
        states.append(st)
        if st == "paused":
            paused_seen.set()

    def _slow_when_unfocused(target: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        if not focused.is_set():
            time.sleep(0.01)
        return not (stop_ev is not None and stop_ev.is_set())

    svc = AntiAfkService(
        fake,
        clock=lambda: 0.0,
        wait_fn=_slow_when_unfocused,
        focus_checker=lambda _target: focused.is_set(),
        on_state_changed=_on_state,
        on_pulse=lambda count: pulsed.set() if count >= 1 else None,
    )
    target = TargetWindowConfig(
        mode="window", process_name="game.exe", window_title="Game"
    )
    cfg = AntiAfkConfig(
        enabled=True,
        mode="mouse_jiggle",
        interval_s=10,
        jitter_s=0,
        jiggle_px=2,
        only_when_target_focused=True,
    )

    assert svc.start(cfg, target_window=target) is True
    assert paused_seen.wait(timeout=2.0) is True
    assert fake.snapshot() == []
    assert svc.pulse_count == 0

    focused.set()
    assert pulsed.wait(timeout=2.0) is True
    svc.stop(wait=True)

    assert "paused" in states
    assert svc.pulse_count >= 1
    assert fake.snapshot()[:2] == [
        ("mouse_move_relative", 2, 0),
        ("mouse_move_relative", -2, 0),
    ]


def test_anti_afk_skips_pulse_when_busy_and_resumes_when_idle() -> None:
    fake = _FakeInputBackend()
    busy_flag = threading.Event()
    busy_flag.set()
    paused_seen = threading.Event()
    pulsed = threading.Event()

    def _on_state(st: AntiAfkState) -> None:
        if st == "paused":
            paused_seen.set()

    def _controlled_wait(target: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        if busy_flag.is_set():
            time.sleep(0.01)
        return not (stop_ev is not None and stop_ev.is_set())

    svc = AntiAfkService(
        fake,
        clock=lambda: 0.0,
        wait_fn=_controlled_wait,
        is_busy_fn=busy_flag.is_set,
        on_state_changed=_on_state,
        on_pulse=lambda count: pulsed.set() if count >= 1 else None,
    )
    cfg = AntiAfkConfig(
        enabled=True,
        mode="scroll",
        interval_s=10,
        jitter_s=0,
        only_when_target_focused=False,
    )

    assert svc.start(cfg) is True
    assert paused_seen.wait(timeout=2.0) is True
    time.sleep(0.03)
    assert fake.snapshot() == []
    assert svc.pulse_count == 0

    busy_flag.clear()
    assert pulsed.wait(timeout=2.0) is True
    svc.stop(wait=True)

    assert svc.state == "idle"
    assert svc.pulse_count >= 1
    assert fake.snapshot()[:2] == [
        ("mouse_wheel", 1, None, None),
        ("mouse_wheel", -1, None, None),
    ]


def test_anti_afk_clean_stop_wait_true_is_idempotent() -> None:
    fake = _FakeInputBackend()
    svc = AntiAfkService(fake, clock=lambda: 0.0)
    cfg = AntiAfkConfig(enabled=True, mode="mouse_jiggle", interval_s=60, jitter_s=0)

    assert svc.start(cfg) is True
    assert svc.is_running is True
    t0 = time.perf_counter()
    svc.stop(wait=True)
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.0
    assert svc.is_running is False
    assert svc.state == "idle"
    # Chamar stop novamente não falha
    svc.stop(wait=True)
    assert svc.state == "idle"
