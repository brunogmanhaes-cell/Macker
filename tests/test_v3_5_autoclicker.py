"""Testes v3.5.0 do AutoClickerService: Burst, Sequencer, CursorLock e target-lost."""

from __future__ import annotations

import threading
from ctypes import wintypes

import pytest

from macker.core.autoclicker import AutoClickerService, ClickerState
from macker.models import AutoClickerConfig, KeySequenceStep, TargetWindowConfig
from macker.native.win32_input import CursorLockManager
from macker.native.win32_window import TargetWindowStatus


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self._now = start

    def __call__(self) -> float:
        return self._now

    def advance_to(self, target_t: float) -> None:
        if target_t > self._now:
            self._now = target_t


class _RecordingBackend:
    def __init__(self, *, fail_after_calls: int | None = None) -> None:
        self.calls: list[tuple] = []
        self._fail_after = fail_after_calls

    def _maybe_fail(self) -> None:
        if self._fail_after is not None and len(self.calls) >= self._fail_after:
            raise RuntimeError("boom")

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self._maybe_fail()
        self.calls.append(("key_down", vk_code, scan_code, extended))

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.calls.append(("key_up", vk_code, scan_code, extended))

    def mouse_move(self, x: int, y: int) -> None:
        self._maybe_fail()
        self.calls.append(("mouse_move", x, y))

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self._maybe_fail()
        self.calls.append(("mouse_down", button, x, y))

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.calls.append(("mouse_up", button, x, y))

    def mouse_click(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self._maybe_fail()
        self.calls.append(("mouse_click", button, x, y))

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None:
        self._maybe_fail()
        self.calls.append(("mouse_wheel", delta, x, y))

    def refresh_virtual_desktop_metrics(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)


def test_turbo_burst_pauses_and_honors_repeat_count_mid_burst() -> None:
    backend = _RecordingBackend()
    clock = _FakeClock()
    click_times: list[float] = []

    def fake_wait(target_t: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        clock.advance_to(target_t)
        return True

    orig_click = backend.mouse_click

    def timed_click(button: str, x: int | None = None, y: int | None = None) -> None:
        click_times.append(round(clock(), 4))
        orig_click(button, x, y)

    backend.mouse_click = timed_click  # type: ignore[method-assign]

    cfg = AutoClickerConfig(
        button="left",
        click_type="single",
        milliseconds=20,
        click_hold_ms=0,
        repeat_mode="count",
        repeat_count=5,  # corta no meio da 2ª rajada (3 + 2)
        burst_enabled=True,
        burst_count=3,
        burst_pause_ms=200,
    )
    svc = AutoClickerService(
        backend,
        clock=clock,
        wait_fn=fake_wait,
        use_high_res_timer=False,
    )
    performed = svc.run_blocking(cfg)
    assert performed == 5
    assert len(click_times) == 5
    # Intervalo intra-rajada ~20ms; pausa entre clique 3 e clique 4 = 200ms
    assert click_times[1] - click_times[0] == pytest.approx(0.020, abs=0.002)
    assert click_times[2] - click_times[1] == pytest.approx(0.020, abs=0.002)
    assert click_times[3] - click_times[2] == pytest.approx(0.200, abs=0.005)
    assert click_times[4] - click_times[3] == pytest.approx(0.020, abs=0.002)
    # Não adiciona burst_pause extra após atingir repeat_count
    assert clock() == pytest.approx(click_times[4], abs=0.005)


def test_turbo_burst_is_disabled_in_hold_mode() -> None:
    backend = _RecordingBackend()
    clock = _FakeClock()
    wait_deltas: list[float] = []

    def fake_wait(target_t: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        wait_deltas.append(round(target_t - clock(), 4))
        clock.advance_to(target_t)
        return len(wait_deltas) < 3

    cfg = AutoClickerConfig(
        button="left",
        click_type="hold",
        burst_enabled=True,
        burst_count=1,
        burst_pause_ms=500,
    )
    svc = AutoClickerService(
        backend,
        clock=clock,
        wait_fn=fake_wait,
        use_high_res_timer=False,
    )
    svc.run_blocking(cfg)
    # hold mantém botão pressionado sem pausa de burst de 500ms
    assert backend.calls == [
        ("mouse_down", "left", None, None),
        ("mouse_up", "left", None, None),
    ]
    assert all(dt < 0.1 for dt in wait_deltas)


def test_cyclic_key_sequencer_order_wrap_around_and_hold_ms() -> None:
    backend = _RecordingBackend()
    clock = _FakeClock()
    down_up_durations: list[tuple[int, float]] = []
    down_times: dict[int, float] = {}

    orig_down = backend.key_down
    orig_up = backend.key_up

    def timed_down(vk: int, sc: int, ext: bool = False) -> None:
        down_times[vk] = clock()
        orig_down(vk, sc, ext)

    def timed_up(vk: int, sc: int, ext: bool = False) -> None:
        if vk in down_times:
            down_up_durations.append((vk, round(clock() - down_times.pop(vk), 4)))
        orig_up(vk, sc, ext)

    backend.key_down = timed_down  # type: ignore[method-assign]
    backend.key_up = timed_up  # type: ignore[method-assign]

    cfg = AutoClickerConfig(
        target_kind="keyboard",
        click_type="single",
        milliseconds=100,
        repeat_mode="count",
        repeat_count=5,  # 1, 2, 3, 1, 2
        key_sequence=[
            KeySequenceStep(vk_code=0x31, scan_code=2, key_name="1", hold_ms=10),
            KeySequenceStep(vk_code=0x32, scan_code=3, key_name="2", hold_ms=25),
            KeySequenceStep(vk_code=0x33, scan_code=4, key_name="3", hold_ms=40),
        ],
    )
    svc = AutoClickerService(
        backend,
        clock=clock,
        wait_fn=lambda target_t, stop_ev: (clock.advance_to(target_t) or True) if not (stop_ev and stop_ev.is_set()) else False,
        use_high_res_timer=False,
    )
    performed = svc.run_blocking(cfg)
    assert performed == 5
    assert [vk for vk, _ in down_up_durations] == [0x31, 0x32, 0x33, 0x31, 0x32]
    assert down_up_durations[0][1] == pytest.approx(0.010, abs=0.002)
    assert down_up_durations[1][1] == pytest.approx(0.025, abs=0.002)
    assert down_up_durations[2][1] == pytest.approx(0.040, abs=0.002)


def test_cyclic_key_sequencer_hold_mode_uses_first_step() -> None:
    backend = _RecordingBackend()
    clock = _FakeClock()
    ticks = {"n": 0}

    def fake_wait(target_t: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        clock.advance_to(target_t)
        ticks["n"] += 1
        return ticks["n"] < 2

    cfg = AutoClickerConfig(
        target_kind="keyboard",
        click_type="hold",
        key_sequence=[
            KeySequenceStep(vk_code=0x51, scan_code=0x10, key_name="Q"),
            KeySequenceStep(vk_code=0x45, scan_code=0x12, key_name="E"),
        ],
    )
    svc = AutoClickerService(
        backend,
        clock=clock,
        wait_fn=fake_wait,
        use_high_res_timer=False,
    )
    svc.run_blocking(cfg)
    assert backend.calls == [
        ("key_down", 0x51, 0x10, False),
        ("key_up", 0x51, 0x10, False),
    ]


def test_cursor_lock_lifecycle_stop_pause_focus_user_target_lost_and_exception() -> None:
    events: list[str] = []
    locked_rects: list[tuple[int, int, int, int]] = []

    def make_lock() -> CursorLockManager:
        return CursorLockManager(
            clip_fn=lambda r: (
                events.append("lock")
                or locked_rects.append((r.left, r.top, r.right, r.bottom))
                or True
            ),
            unclip_fn=lambda: events.append("unlock"),
            get_cursor_fn=lambda: (320, 240),
        )

    # 1) Stop normal
    lock1 = make_lock()
    svc1 = AutoClickerService(
        _RecordingBackend(),
        clock=_FakeClock(),
        wait_fn=lambda _t, ev: not (ev and ev.is_set()),
        cursor_lock=lock1,
        use_high_res_timer=False,
    )
    cfg = AutoClickerConfig(
        position_mode="fixed",
        fixed_x=100,
        fixed_y=150,
        repeat_mode="count",
        repeat_count=2,
        cursor_lock_enabled=True,
    )
    assert svc1.run_blocking(cfg) == 2
    assert events == ["lock", "unlock"]
    assert locked_rects[-1] == (100, 150, 101, 151)
    assert lock1.is_locked is False

    # 2) paused_focus e paused_user liberam cursor
    events.clear()
    lock2 = make_lock()
    focus = {"ok": True}
    states: list[ClickerState] = []
    step = {"i": 0}
    target = TargetWindowConfig(mode="window", process_name="game.exe", resume_delay_ms=0)

    svc2_ref: list[AutoClickerService] = []

    def wait_pause(target_t: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        step["i"] += 1
        if step["i"] == 1:
            focus["ok"] = False  # dispara paused_focus
        elif step["i"] == 3:
            focus["ok"] = True  # volta running e re-trava
        elif step["i"] == 5:
            svc2_ref[0].pause()  # dispara paused_user
        elif step["i"] == 7:
            svc2_ref[0].stop()
            return False
        return True

    svc2 = AutoClickerService(
        _RecordingBackend(),
        clock=_FakeClock(),
        wait_fn=wait_pause,
        focus_checker=lambda _tw: focus["ok"],
        on_state_changed=states.append,
        cursor_lock=lock2,
        use_high_res_timer=False,
    )
    svc2_ref.append(svc2)
    svc2.run_blocking(
        AutoClickerConfig(
            position_mode="current",
            repeat_mode="infinite",
            cursor_lock_enabled=True,
        ),
        target_window=target,
    )
    assert "paused_focus" in states
    assert "paused_user" in states
    assert lock2.is_locked is False
    assert events.count("unlock") >= 2

    # 3) target_lost (stop) libera cursor
    events.clear()
    lock3 = make_lock()
    status = {"val": "focused"}
    step3 = {"i": 0}

    def wait_tl(_t: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        step3["i"] += 1
        if step3["i"] == 1:
            status["val"] = "closed"
        return True

    svc3 = AutoClickerService(
        _RecordingBackend(),
        clock=_FakeClock(),
        wait_fn=wait_tl,
        target_status_checker=lambda _tw: status["val"],  # type: ignore[return-value]
        cursor_lock=lock3,
        use_high_res_timer=False,
    )
    svc3.run_blocking(
        AutoClickerConfig(cursor_lock_enabled=True, repeat_mode="infinite"),
        target_window=TargetWindowConfig(
            mode="window",
            process_name="game.exe",
            on_target_lost_action="stop",
        ),
    )
    assert events == ["lock", "unlock"]
    assert lock3.is_locked is False

    # 4) Exceção simulada no backend ainda libera cursor no finally
    events.clear()
    lock4 = make_lock()
    svc4 = AutoClickerService(
        _RecordingBackend(fail_after_calls=0),
        clock=_FakeClock(),
        wait_fn=lambda _t, _ev: True,
        cursor_lock=lock4,
        use_high_res_timer=False,
    )
    with pytest.raises(RuntimeError, match="boom"):
        svc4.run_blocking(AutoClickerConfig(cursor_lock_enabled=True))
    assert events == ["lock", "unlock"]
    assert lock4.is_locked is False


def test_target_lost_actions_pause_timeout_stop_and_alert() -> None:
    # pause + timeout -> stop com reason="timeout"
    clock_a = _FakeClock()
    alerts_a: list[tuple[TargetWindowStatus, str]] = []
    status_a = {"val": "minimized"}
    svc_a = AutoClickerService(
        _RecordingBackend(),
        clock=clock_a,
        wait_fn=lambda target_t, _ev: (clock_a.advance_to(target_t) or True),
        target_status_checker=lambda _tw: status_a["val"],  # type: ignore[return-value]
        on_target_lost=lambda st, r: alerts_a.append((st, r)),
        use_high_res_timer=False,
    )
    svc_a.run_blocking(
        AutoClickerConfig(),
        target_window=TargetWindowConfig(
            mode="window",
            process_name="game.exe",
            on_target_lost_action="pause",
            target_lost_timeout_s=1,
            resume_delay_ms=0,
        ),
    )
    assert alerts_a == [("minimized", "timeout")]
    assert svc_a.state == "idle"

    # stop -> encerra imediatamente
    alerts_b: list[tuple[TargetWindowStatus, str]] = []
    svc_b = AutoClickerService(
        _RecordingBackend(),
        clock=_FakeClock(),
        wait_fn=lambda _t, _ev: True,
        target_status_checker=lambda _tw: "closed",
        on_target_lost=lambda st, r: alerts_b.append((st, r)),
        use_high_res_timer=False,
    )
    svc_b.run_blocking(
        AutoClickerConfig(),
        target_window=TargetWindowConfig(
            mode="window",
            process_name="game.exe",
            on_target_lost_action="stop",
        ),
    )
    assert alerts_b == [("closed", "closed")]

    # alert -> one-shot enquanto permanece perdido
    clock_c = _FakeClock()
    alerts_c: list[tuple[TargetWindowStatus, str]] = []
    ticks = {"n": 0}

    def wait_c(target_t: float, _ev: threading.Event | None) -> bool:
        clock_c.advance_to(target_t)
        ticks["n"] += 1
        return ticks["n"] < 5

    svc_c = AutoClickerService(
        _RecordingBackend(),
        clock=clock_c,
        wait_fn=wait_c,
        target_status_checker=lambda _tw: "closed",
        on_target_lost=lambda st, r: alerts_c.append((st, r)),
        use_high_res_timer=False,
    )
    svc_c.run_blocking(
        AutoClickerConfig(),
        target_window=TargetWindowConfig(
            mode="window",
            process_name="game.exe",
            on_target_lost_action="alert",
        ),
    )
    assert alerts_c == [("closed", "closed")]


def test_cursor_lock_rect_type_is_wintypes_rect() -> None:
    captured: list[wintypes.RECT] = []
    mgr = CursorLockManager(
        clip_fn=lambda r: (captured.append(r) or True),
        unclip_fn=lambda: None,
        get_cursor_fn=lambda: (50, 75),
    )
    assert mgr.lock_at() is True
    assert isinstance(captured[0], wintypes.RECT)
    assert (captured[0].left, captured[0].top, captured[0].right, captured[0].bottom) == (
        50,
        75,
        51,
        76,
    )
    mgr.unlock()
