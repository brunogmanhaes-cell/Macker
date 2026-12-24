"""Timer de alta resolução para esperas precisas (< 1 ms) no Windows."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from .win32_types import winmm

_TIMER_LOCK = threading.Lock()
_ACTIVE_TIMER_USERS = 0


class HighResolutionTimer:
    """Context manager thread-safe que ativa winmm.timeBeginPeriod(1) sob demanda."""

    def __enter__(self) -> HighResolutionTimer:
        global _ACTIVE_TIMER_USERS
        with _TIMER_LOCK:
            if _ACTIVE_TIMER_USERS == 0:
                winmm.timeBeginPeriod(1)
            _ACTIVE_TIMER_USERS += 1
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        global _ACTIVE_TIMER_USERS
        with _TIMER_LOCK:
            if _ACTIVE_TIMER_USERS > 0:
                _ACTIVE_TIMER_USERS -= 1
                if _ACTIVE_TIMER_USERS == 0:
                    winmm.timeEndPeriod(1)


def wait_until(
    target_time: float,
    stop_event: threading.Event | None = None,
    clock: Callable[[], float] = time.perf_counter,
    *,
    spin_window_s: float = 0.003,
) -> bool:
    """Aguarda até atingir `target_time` (híbrido ou 100% kernel com `spin_window_s=0.0`).

    Quando `spin_window_s > 0`, usa espera híbrida (dorme até faltar poucos ms e faz
    um curto spin-wait no final). Quando `spin_window_s <= 0`, usa apenas espera
    via kernel (`stop_event.wait` / `time.sleep`) para uso mínimo de CPU.

    Retorna True se chegou ao alvo ou False se interrompido por `stop_event`.
    """
    spin_window = min(0.005, max(0.0, float(spin_window_s)))
    while True:
        if stop_event is not None and stop_event.is_set():
            return False

        remaining = target_time - clock()
        if remaining <= 0.0:
            return True

        if spin_window <= 0.0:
            sleep_chunk = min(remaining, 0.020)
            if stop_event is not None:
                if stop_event.wait(sleep_chunk):
                    return False
            else:
                time.sleep(sleep_chunk)
        elif remaining > spin_window:
            sleep_chunk = min(remaining - spin_window, 0.020)
            if sleep_chunk >= 0.0015:
                if stop_event is not None:
                    if stop_event.wait(sleep_chunk):
                        return False
                else:
                    time.sleep(sleep_chunk)
                continue
            # Gap < 1.5 ms antes da janela de spin: entra direto no spin-wait
            while clock() < target_time:
                if stop_event is not None and stop_event.is_set():
                    return False
            return True
        else:
            # Micro spin-wait nos últimos <= 5 ms para precisão real no Windows
            while clock() < target_time:
                if stop_event is not None and stop_event.is_set():
                    return False
            return True


def precise_sleep(
    duration_s: float,
    stop_event: threading.Event | None = None,
    clock: Callable[[], float] = time.perf_counter,
    *,
    spin_window_s: float = 0.003,
) -> bool:
    """Dorme `duration_s` segundos usando espera cancelável."""
    if duration_s <= 0.0:
        return not (stop_event is not None and stop_event.is_set())
    return wait_until(
        clock() + duration_s,
        stop_event=stop_event,
        clock=clock,
        spin_window_s=spin_window_s,
    )
