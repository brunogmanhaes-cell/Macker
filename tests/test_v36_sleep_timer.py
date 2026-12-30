"""Testes v3.6.0 (Feature 5.3): SleepTimerService e wrap-around 32-bit de GetTickCount."""

from __future__ import annotations

import threading
import time
from datetime import datetime

import pytest

from macker.core.sleep_timer import SleepTimerService, SleepTriggerReason
from macker.models import SleepTimerConfig
from macker.native.win32_window import compute_idle_seconds


def test_sleep_timer_off_and_idle_disabled_returns_false() -> None:
    triggered: list[SleepTriggerReason] = []
    svc = SleepTimerService(on_trigger=triggered.append)
    cfg = SleepTimerConfig(mode="off", idle_trigger_enabled=False)

    assert svc.start(cfg) is False
    assert svc.is_active is False
    assert svc.active_mode is None
    assert svc.remaining_seconds() is None
    assert svc.arm_idle_only(cfg) is False
    assert triggered == []


def test_sleep_timer_duration_monotonic_deadline_and_remaining() -> None:
    now_mono = [100.0]
    triggered: list[SleepTriggerReason] = []
    fired = threading.Event()

    def _on_trigger(reason: SleepTriggerReason) -> None:
        triggered.append(reason)
        fired.set()

    def _advance_wait(target: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        now_mono[0] = target
        return True

    svc = SleepTimerService(
        clock=lambda: now_mono[0],
        wait_fn=_advance_wait,
        on_trigger=_on_trigger,
        poll_interval_s=30.0,
    )
    cfg = SleepTimerConfig(mode="duration", duration_min=2, idle_trigger_enabled=False)

    assert svc.start(cfg) is True
    assert fired.wait(timeout=2.0) is True
    svc.stop(wait=True)

    assert triggered == ["duration"]
    assert svc.is_active is False
    assert svc.remaining_seconds() is None
    # 2 minutos avançados a partir de 100.0 -> 220.0
    assert now_mono[0] == pytest.approx(220.0)


def test_sleep_timer_duration_remaining_seconds_rounds_up_before_fire() -> None:
    now_mono = [100.0]
    gate = threading.Event()

    def _blocked_wait(target: float, stop_ev: threading.Event | None) -> bool:
        gate.wait(timeout=2.0)
        return not (stop_ev is not None and stop_ev.is_set())

    svc = SleepTimerService(
        clock=lambda: now_mono[0],
        wait_fn=_blocked_wait,
    )
    cfg = SleepTimerConfig(mode="duration", duration_min=5, idle_trigger_enabled=False)

    assert svc.start(cfg) is True
    try:
        assert svc.active_mode == "duration"
        assert svc.remaining_seconds() == 300
        now_mono[0] = 100.2
        assert svc.remaining_seconds() == 300
        now_mono[0] = 160.1
        assert svc.remaining_seconds() == 240
        now_mono[0] = 450.0
        assert svc.remaining_seconds() == 0
    finally:
        gate.set()
        svc.stop(wait=True)
    assert svc.remaining_seconds() is None


def test_sleep_timer_clock_time_same_day_and_next_day_rollover() -> None:
    # Mesmo dia: 14:15:30 -> alvo 15:00:00 (44m30s = 2670s)
    now_same = datetime(2026, 12, 30, 14, 15, 30)
    gate = threading.Event()

    def _blocked_wait(target: float, stop_ev: threading.Event | None) -> bool:
        gate.wait(timeout=2.0)
        return not (stop_ev is not None and stop_ev.is_set())

    svc_same = SleepTimerService(
        clock=lambda: 50.0,
        now_fn=lambda: now_same,
        wait_fn=_blocked_wait,
    )
    cfg_same = SleepTimerConfig(mode="clock_time", stop_at_hhmm="15:00")
    assert svc_same.start(cfg_same) is True
    try:
        assert svc_same.active_mode == "clock_time"
        assert svc_same.remaining_seconds() == 2670
    finally:
        gate.set()
        svc_same.stop(wait=True)

    # Virada para o dia seguinte: 15:00:00 (target <= now) -> +1 dia (86400s)
    gate2 = threading.Event()
    now_equal = datetime(2026, 12, 30, 15, 0, 0)

    def _blocked_wait2(target: float, stop_ev: threading.Event | None) -> bool:
        gate2.wait(timeout=2.0)
        return not (stop_ev is not None and stop_ev.is_set())

    svc_next = SleepTimerService(
        clock=lambda: 50.0,
        now_fn=lambda: now_equal,
        wait_fn=_blocked_wait2,
    )
    assert svc_next.start(cfg_same) is True
    try:
        assert svc_next.active_mode == "clock_time"
        assert svc_next.remaining_seconds() == 86400
    finally:
        gate2.set()
        svc_next.stop(wait=True)

    # Passou da hora: 23:30:00 -> alvo 02:00:00 (+2h30m = 9000s)
    gate3 = threading.Event()
    now_late = datetime(2026, 12, 30, 23, 30, 0)

    def _blocked_wait3(target: float, stop_ev: threading.Event | None) -> bool:
        gate3.wait(timeout=2.0)
        return not (stop_ev is not None and stop_ev.is_set())

    svc_late = SleepTimerService(
        clock=lambda: 10.0,
        now_fn=lambda: now_late,
        wait_fn=_blocked_wait3,
    )
    cfg_late = SleepTimerConfig(mode="clock_time", stop_at_hhmm="02:00")
    assert svc_late.start(cfg_late) is True
    try:
        assert svc_late.remaining_seconds() == 9000
    finally:
        gate3.set()
        svc_late.stop(wait=True)


def test_sleep_timer_clock_time_triggers_with_reason_clock_time() -> None:
    now_mono = [0.0]
    now_wall = datetime(2026, 12, 30, 10, 0, 0)
    triggered: list[SleepTriggerReason] = []
    fired = threading.Event()

    def _on_trigger(reason: SleepTriggerReason) -> None:
        triggered.append(reason)
        fired.set()

    def _advance_wait(target: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        now_mono[0] = target
        return True

    svc = SleepTimerService(
        clock=lambda: now_mono[0],
        now_fn=lambda: now_wall,
        wait_fn=_advance_wait,
        on_trigger=_on_trigger,
        poll_interval_s=100.0,
    )
    cfg = SleepTimerConfig(mode="clock_time", stop_at_hhmm="10:01")
    assert svc.start(cfg) is True
    assert fired.wait(timeout=2.0) is True
    svc.stop(wait=True)
    assert triggered == ["clock_time"]
    assert now_mono[0] == pytest.approx(60.0)


def test_sleep_timer_idle_trigger_fires_once() -> None:
    idle_val = [0.0]
    triggered: list[SleepTriggerReason] = []
    fired = threading.Event()

    def _on_trigger(reason: SleepTriggerReason) -> None:
        triggered.append(reason)
        fired.set()

    def _fast_wait(target: float, stop_ev: threading.Event | None) -> bool:
        if stop_ev is not None and stop_ev.is_set():
            return False
        time.sleep(0.005)
        return not (stop_ev is not None and stop_ev.is_set())

    svc = SleepTimerService(
        clock=lambda: 0.0,
        idle_seconds_fn=lambda: idle_val[0],
        wait_fn=_fast_wait,
        on_trigger=_on_trigger,
        poll_interval_s=0.01,
    )
    cfg = SleepTimerConfig(mode="off", idle_trigger_enabled=True, idle_trigger_s=30)

    assert svc.arm_idle_only(cfg) is True
    assert svc.is_active is True
    assert svc.remaining_seconds() is None
    time.sleep(0.03)
    assert triggered == []

    idle_val[0] = 35.0
    assert fired.wait(timeout=2.0) is True
    time.sleep(0.05)
    svc.stop(wait=True)

    assert triggered == ["idle"]
    assert svc.is_active is False


def test_compute_idle_seconds_handles_32bit_get_tick_count_wraparound() -> None:
    assert compute_idle_seconds(500, 0xFFFFFE00) == pytest.approx(1.012)
    assert compute_idle_seconds(10_000, 5_500) == pytest.approx(4.5)
    assert compute_idle_seconds(0, 0xFFFFFFFF) == pytest.approx(0.001)
    assert compute_idle_seconds(1234, 1234) == pytest.approx(0.0)
