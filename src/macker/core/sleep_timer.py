"""Serviço de Sleep Timer (duração/horário fixo) e gatilho de inatividade do sistema."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Literal

from macker.models import SleepTimerConfig, SleepTimerMode
from macker.native.high_res_timer import wait_until
from macker.native.win32_window import get_system_idle_seconds

logger = logging.getLogger(__name__)

SleepTriggerReason = Literal["duration", "clock_time", "idle"]
WaitFn = Callable[[float, threading.Event | None], bool]


def _parse_hhmm(value: str) -> tuple[int, int]:
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Horário HH:MM inválido: {value!r}")
    hour = int(parts[0])
    minute = int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Horário HH:MM fora do intervalo: {value!r}")
    return hour, minute


class SleepTimerService:
    """Controla parada programada por duração, horário HH:MM e inatividade do Windows."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        now_fn: Callable[[], datetime] = datetime.now,
        idle_seconds_fn: Callable[[], float] = get_system_idle_seconds,
        wait_fn: WaitFn | None = None,
        on_trigger: Callable[[SleepTriggerReason], None] | None = None,
        poll_interval_s: float = 0.5,
    ) -> None:
        self._clock = clock
        self._now_fn = now_fn
        self._idle_seconds_fn = idle_seconds_fn
        self._wait_fn: WaitFn = wait_fn or (
            lambda target, stop_ev: wait_until(
                target, stop_event=stop_ev, clock=clock, spin_window_s=0.0
            )
        )
        self._on_trigger = on_trigger
        self._poll_interval_s = max(0.005, float(poll_interval_s))

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._run_id = 0
        self._active = False
        self._active_mode: SleepTimerMode | None = None
        self._deadline: float | None = None

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._active

    @property
    def active_mode(self) -> SleepTimerMode | None:
        with self._lock:
            return self._active_mode

    def remaining_seconds(self) -> int | None:
        """Retorna segundos restantes arredondados para cima, ou None se inativo/idle-only."""
        with self._lock:
            if not self._active or self._deadline is None:
                return None
            deadline = self._deadline
        remaining = deadline - float(self._clock())
        if remaining <= 0.0:
            return 0
        return int(math.ceil(remaining))

    def _compute_clock_deadline(self, stop_at_hhmm: str) -> float:
        hour, minute = _parse_hhmm(stop_at_hhmm)
        now = self._now_fn()
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        delta_s = max(0.0, (target - now).total_seconds())
        return float(self._clock()) + delta_s

    def _arm_worker(
        self,
        *,
        active_mode: SleepTimerMode | None,
        deadline: float | None,
        deadline_reason: SleepTriggerReason | None,
        idle_threshold_s: float | None,
    ) -> bool:
        with self._lock:
            self._run_id += 1
            self._stop_event.set()
            run_id = self._run_id
            stop_event = threading.Event()
            self._stop_event = stop_event
            self._active = True
            self._active_mode = active_mode
            self._deadline = deadline
            thread = threading.Thread(
                target=self._run_worker,
                args=(
                    run_id,
                    stop_event,
                    deadline,
                    deadline_reason,
                    idle_threshold_s,
                ),
                name=f"MackerSleepTimer-{run_id}",
                daemon=True,
            )
            self._thread = thread
        thread.start()
        return True

    def start(self, config: SleepTimerConfig) -> bool:
        """Arma timer por duração/horário e/ou gatilho de inatividade conforme config."""
        cfg_copy = SleepTimerConfig.from_dict(config.to_dict())
        has_timer = cfg_copy.mode in ("duration", "clock_time")
        has_idle = bool(cfg_copy.idle_trigger_enabled)
        if not has_timer and not has_idle:
            self.stop()
            return False

        deadline: float | None = None
        deadline_reason: SleepTriggerReason | None = None
        active_mode: SleepTimerMode | None = None

        if cfg_copy.mode == "duration":
            deadline = float(self._clock()) + float(cfg_copy.duration_min) * 60.0
            deadline_reason = "duration"
            active_mode = "duration"
        elif cfg_copy.mode == "clock_time":
            try:
                deadline = self._compute_clock_deadline(cfg_copy.stop_at_hhmm)
            except ValueError:
                logger.warning("stop_at_hhmm inválido no SleepTimerService: %r", cfg_copy.stop_at_hhmm)
                if not has_idle:
                    self.stop()
                    return False
                deadline = None
            else:
                deadline_reason = "clock_time"
                active_mode = "clock_time"

        idle_threshold_s = float(cfg_copy.idle_trigger_s) if has_idle else None
        return self._arm_worker(
            active_mode=active_mode,
            deadline=deadline,
            deadline_reason=deadline_reason,
            idle_threshold_s=idle_threshold_s,
        )

    def arm_idle_only(self, config: SleepTimerConfig) -> bool:
        """Arma exclusivamente o gatilho de inatividade do sistema."""
        cfg_copy = SleepTimerConfig.from_dict(config.to_dict())
        if not cfg_copy.idle_trigger_enabled:
            self.stop()
            return False
        return self._arm_worker(
            active_mode=None,
            deadline=None,
            deadline_reason=None,
            idle_threshold_s=float(cfg_copy.idle_trigger_s),
        )

    def stop(self, *, wait: bool = False) -> None:
        """Desarma o timer e cancela a thread em segundo plano."""
        with self._lock:
            self._run_id += 1
            self._stop_event.set()
            thread = self._thread
            self._thread = None
            self._active = False
            self._active_mode = None
            self._deadline = None

        if (
            wait
            and thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=2.0)

    def _fire_once(self, run_id: int, reason: SleepTriggerReason) -> None:
        cb: Callable[[SleepTriggerReason], None] | None = None
        with self._lock:
            if not self._active or self._run_id != run_id:
                return
            self._active = False
            self._active_mode = None
            self._deadline = None
            self._thread = None
            self._stop_event.set()
            cb = self._on_trigger

        if cb is not None:
            try:
                cb(reason)
            except Exception:
                logger.exception("Erro no callback on_trigger do SleepTimerService")

    def _run_worker(
        self,
        run_id: int,
        stop_event: threading.Event,
        deadline: float | None,
        deadline_reason: SleepTriggerReason | None,
        idle_threshold_s: float | None,
    ) -> None:
        try:
            while not stop_event.is_set():
                with self._lock:
                    if not self._active or self._run_id != run_id:
                        return

                now_mono = float(self._clock())
                if deadline is not None and deadline_reason is not None:
                    if now_mono >= deadline:
                        self._fire_once(run_id, deadline_reason)
                        return

                if idle_threshold_s is not None:
                    try:
                        idle_s = float(self._idle_seconds_fn())
                    except Exception:
                        logger.exception(
                            "Erro ao consultar idle_seconds_fn no SleepTimerService"
                        )
                        idle_s = 0.0
                    if idle_s >= idle_threshold_s:
                        self._fire_once(run_id, "idle")
                        return

                wait_s = self._poll_interval_s
                if deadline is not None:
                    wait_s = min(wait_s, max(0.0, deadline - now_mono))

                if not self._wait_fn(now_mono + wait_s, stop_event):
                    return
        finally:
            with self._lock:
                if self._run_id == run_id:
                    self._thread = None
                    self._active = False
                    self._active_mode = None
                    self._deadline = None
