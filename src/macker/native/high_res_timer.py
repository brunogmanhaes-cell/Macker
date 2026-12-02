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
) -> bool:
    """Aguarda com precisão sub-milissegundo até atingir `target_time`.

    Usa espera híbrida: dorme (ou aguarda `stop_event`) até faltar ~2 ms e faz
    um curto spin-wait nos últimos milissegundos.

    Retorna True se chegou ao alvo ou False se interrompido por `stop_event`.
    """
    while True:
        if stop_event is not None and stop_event.is_set():
            return False

        remaining = target_time - clock()
        if remaining <= 0.0:
            return True

        if remaining > 0.003:
            sleep_chunk = min(remaining - 0.002, 0.020)
            if stop_event is not None:
                if stop_event.wait(sleep_chunk):
                    return False
            else:
                time.sleep(sleep_chunk)
        else:
            # Micro spin-wait nos últimos ~2-3 ms para precisão real no Windows
            while clock() < target_time:
                if stop_event is not None and stop_event.is_set():
                    return False
            return True


def precise_sleep(
    duration_s: float,
    stop_event: threading.Event | None = None,
    clock: Callable[[], float] = time.perf_counter,
) -> bool:
    """Dorme `duration_s` segundos usando espera híbrida cancelável."""
    if duration_s <= 0.0:
        return not (stop_event is not None and stop_event.is_set())
    return wait_until(clock() + duration_s, stop_event=stop_event, clock=clock)
