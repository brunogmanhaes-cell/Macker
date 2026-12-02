"""Testes do MacroPlayerService, AutoClickerService, Modo Foco Seguro e Safety Release."""

from __future__ import annotations

import ctypes
import random
import threading
import time

from macker.core.autoclicker import AutoClickerService
from macker.core.player import MacroPlayerService, build_schedule
from macker.models import (
    AutoClickerConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    TargetWindowConfig,
)
from macker.native.win32_types import INPUT


class MockInputBackend:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.calls.append(("key_down", vk_code, scan_code, extended))

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.calls.append(("key_up", vk_code, scan_code, extended))

    def mouse_move(self, x: int, y: int) -> None:
        self.calls.append(("mouse_move", x, y))

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.calls.append(("mouse_down", button, x, y))

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.calls.append(("mouse_up", button, x, y))

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None:
        self.calls.append(("mouse_wheel", delta, x, y))


def test_win32_input_struct_size_on_64bit_windows() -> None:
    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(INPUT) == expected


def test_build_schedule_flattens_overlapping_w_and_space_with_mouse_in_order() -> None:
    doc = MacroDocument(
        keyboard_actions=[
            KeyboardAction(
                id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=1200
            ),
            KeyboardAction(
                id="kb-2", vk_code=0x20, scan_code=57, key_name="Space", start_ms=300, duration_ms=80
            ),
            KeyboardAction(
                id="kb-3", vk_code=0x20, scan_code=57, key_name="Space", start_ms=700, duration_ms=80
            ),
        ],
        mouse_events=[
            MouseEvent(id="ms-1", event_type="move", timestamp_ms=150, x=960, y=540),
        ],
    )

    schedule = build_schedule(doc)
    assert [(s.time_ms, s.kind, s.vk_code) for s in schedule] == [
        (0, "key_down", 0x57),
        (150, "mouse_move", 0),
        (300, "key_down", 0x20),
        (380, "key_up", 0x20),
        (700, "key_down", 0x20),
        (780, "key_up", 0x20),
        (1200, "key_up", 0x57),
    ]


def test_player_safe_focus_pauses_with_safety_release_and_resumes() -> None:
    doc = MacroDocument(
        keyboard_actions=[
            KeyboardAction(
                id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100
            ),
            KeyboardAction(
                id="kb-2", vk_code=0x20, scan_code=57, key_name="Space", start_ms=120, duration_ms=40
            ),
        ]
    )
    target = TargetWindowConfig(
        mode="window", hwnd=1234, process_name="RobloxPlayerBeta.exe", window_title="Roblox", resume_delay_ms=0
    )

    backend = MockInputBackend()
    states: list[str] = []
    now = 0.0
    focus_checks = 0

    def fake_clock() -> float:
        return now

    def fake_wait(t: float, _ev: threading.Event | None) -> bool:
        nonlocal now
        now = max(now, t)
        return True

    def fake_focus(_cfg: TargetWindowConfig) -> bool:
        nonlocal focus_checks
        focus_checks += 1
        # Perde foco temporariamente depois que W já foi pressionado
        return focus_checks not in (5, 6)

    player = MacroPlayerService(
        input_backend=backend,
        clock=fake_clock,
        wait_fn=fake_wait,
        focus_checker=fake_focus,
        use_high_res_timer=False,
        on_state_changed=states.append,
    )
    player.play_blocking(doc, repeat=1, speed=1.0, target_window=target)

    # Deve ter entrado em paused_focus, aplicado Safety Release em W, retomado e finalizado
    assert "paused_focus" in states
    assert states[-1] == "idle"
    assert ("key_down", 0x57, 17, False) in backend.calls
    assert ("key_up", 0x57, 17, False) in backend.calls
    assert ("key_down", 0x20, 57, False) in backend.calls
    assert ("key_up", 0x20, 57, False) in backend.calls


def test_player_safety_release_frees_held_key_and_mouse_button_on_abort() -> None:
    doc = MacroDocument(
        keyboard_actions=[
            KeyboardAction(
                id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=5000
            ),
        ],
        mouse_events=[
            MouseEvent(id="ms-1", event_type="down", timestamp_ms=10, x=100, y=100, button="left"),
            MouseEvent(id="ms-2", event_type="up", timestamp_ms=4000, x=100, y=100, button="left"),
        ],
    )

    backend = MockInputBackend()
    wait_calls = 0

    def abort_on_third_wait(_target: float, _stop_ev: threading.Event | None) -> bool:
        nonlocal wait_calls
        wait_calls += 1
        return wait_calls <= 2

    player = MacroPlayerService(
        input_backend=backend,
        clock=lambda: 0.0,
        wait_fn=abort_on_third_wait,
        use_high_res_timer=False,
    )
    player.play_blocking(doc, repeat=1, speed=1.0)

    assert backend.calls == [
        ("key_down", 0x57, 17, False),
        ("mouse_down", "left", 100, 100),
        ("key_up", 0x57, 17, False),
        ("mouse_up", "left", None, None),
    ]


def test_autoclicker_supports_left_middle_right_hold_ms_and_position_jitter() -> None:
    for button in ("left", "middle", "right"):
        backend = MockInputBackend()
        now = 0.0

        def fake_clock() -> float:
            return now

        def fake_wait(target: float, _stop_ev: threading.Event | None) -> bool:
            nonlocal now
            now = max(now, target)
            return True

        service = AutoClickerService(
            input_backend=backend,
            clock=fake_clock,
            wait_fn=fake_wait,
            rng=random.Random(42),
            use_high_res_timer=False,
        )
        cfg = AutoClickerConfig(
            button=button,
            click_type="single",
            milliseconds=50,
            jitter_ms=10,
            click_hold_ms=8,
            repeat_mode="count",
            repeat_count=3,
            position_mode="fixed",
            fixed_x=320,
            fixed_y=240,
            position_jitter_px=5,
        )
        count = service.run_blocking(cfg)

        assert count == 3
        downs = [c for c in backend.calls if c[0] == "mouse_down"]
        ups = [c for c in backend.calls if c[0] == "mouse_up"]
        assert len(downs) == 3 and len(ups) == 3
        assert all(c[1] == button for c in downs)
        assert all(315 <= c[2] <= 325 and 235 <= c[3] <= 245 for c in downs)


def test_autoclicker_safe_focus_releases_hold_button_and_resumes() -> None:
    backend = MockInputBackend()
    states: list[str] = []
    focused = [True]
    target = TargetWindowConfig(
        mode="window", hwnd=555, process_name="RobloxPlayerBeta.exe", resume_delay_ms=0
    )

    svc = AutoClickerService(
        input_backend=backend,
        focus_checker=lambda _cfg: focused[0],
        use_high_res_timer=False,
        on_state_changed=states.append,
    )
    svc.start(
        AutoClickerConfig(button="middle", click_type="hold", position_mode="current"),
        target_window=target,
    )

    deadline = time.perf_counter() + 1.0
    while svc.clicks_performed == 0 and time.perf_counter() < deadline:
        time.sleep(0.005)

    # Perde foco -> deve soltar botão middle e entrar em paused_focus
    focused[0] = False
    deadline = time.perf_counter() + 1.0
    while svc.state != "paused_focus" and time.perf_counter() < deadline:
        time.sleep(0.005)
    assert svc.state == "paused_focus"
    assert ("mouse_up", "middle", None, None) in backend.calls

    # Recupera foco -> deve segurar novamente
    focused[0] = True
    deadline = time.perf_counter() + 1.0
    while svc.clicks_performed < 2 and time.perf_counter() < deadline:
        time.sleep(0.005)

    svc.stop(wait=True)
    assert svc.state == "idle"
    assert backend.calls.count(("mouse_down", "middle", None, None)) >= 2
    assert backend.calls[-1] == ("mouse_up", "middle", None, None)
