"""Serviço Anti-AFK inteligente e discreto com Safety Release e suporte a foco/busy."""

from __future__ import annotations

import contextlib
import logging
import random
import threading
import time
from collections.abc import Callable
from typing import Literal

from macker.models import AntiAfkConfig, TargetWindowConfig
from macker.native.high_res_timer import wait_until
from macker.native.win32_input import InputBackend
from macker.native.win32_types import is_extended_vk, vk_to_scan_code
from macker.native.win32_window import (
    get_foreground_window_info,
    matches_target_window,
)

logger = logging.getLogger(__name__)

AntiAfkState = Literal["idle", "running", "paused"]
WaitFn = Callable[[float, threading.Event | None], bool]

_JIGGLE_HOLD_S = 0.040
_KEY_TAP_HOLD_S = 0.030
_SCROLL_HOLD_S = 0.040
_PAUSED_POLL_MAX_S = 1.0


class AntiAfkService:
    """Executa pulsos discretos anti-inatividade em thread daemon com Safety Release."""

    def __init__(
        self,
        input_backend: InputBackend,
        *,
        clock: Callable[[], float] = time.monotonic,
        wait_fn: WaitFn | None = None,
        focus_checker: Callable[[TargetWindowConfig], bool] | None = None,
        is_busy_fn: Callable[[], bool] | None = None,
        rng: random.Random | None = None,
        on_state_changed: Callable[[AntiAfkState], None] | None = None,
        on_pulse: Callable[[int], None] | None = None,
    ) -> None:
        self._input = input_backend
        self._clock = clock
        self._wait_fn: WaitFn = wait_fn or (
            lambda target, stop_ev: wait_until(
                target, stop_event=stop_ev, clock=clock, spin_window_s=0.0
            )
        )
        self._focus_checker = focus_checker or self._default_focus_check
        self._is_busy_fn = is_busy_fn
        self._rng = rng or random.Random()
        self._on_state_changed = on_state_changed
        self._on_pulse = on_pulse

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._run_id = 0
        self._state: AntiAfkState = "idle"
        self._pulse_count = 0

    @staticmethod
    def _default_focus_check(target: TargetWindowConfig) -> bool:
        if not target.is_window_targeted:
            return True
        return matches_target_window(target, get_foreground_window_info())

    @property
    def state(self) -> AntiAfkState:
        with self._lock:
            return self._state

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._state != "idle"

    @property
    def pulse_count(self) -> int:
        with self._lock:
            return self._pulse_count

    def _is_run_active(self, run_id: int) -> bool:
        with self._lock:
            return self._run_id == run_id and self._state != "idle"

    def _set_state(self, run_id: int, new_state: AntiAfkState) -> None:
        cb: Callable[[AntiAfkState], None] | None = None
        with self._lock:
            if self._run_id != run_id or self._state == new_state:
                return
            self._state = new_state
            cb = self._on_state_changed
        if cb is not None:
            try:
                cb(new_state)
            except Exception:
                logger.exception("Erro no callback on_state_changed do AntiAfkService")

    def _next_delay_s(self, config: AntiAfkConfig) -> float:
        jitter = float(config.jitter_s)
        offset = self._rng.uniform(-jitter, jitter) if jitter > 0.0 else 0.0
        return max(1.0, float(config.interval_s) + offset)

    def _should_pause(
        self, config: AntiAfkConfig, target: TargetWindowConfig
    ) -> bool:
        if self._is_busy_fn is not None:
            try:
                if bool(self._is_busy_fn()):
                    return True
            except Exception:
                logger.exception("Erro ao consultar is_busy_fn no AntiAfkService")
                return True
        if config.only_when_target_focused and target.is_window_targeted:
            try:
                if not bool(self._focus_checker(target)):
                    return True
            except Exception:
                logger.exception("Erro ao consultar focus_checker no AntiAfkService")
                return True
        return False

    def _execute_pulse(
        self, config: AntiAfkConfig, stop_event: threading.Event
    ) -> bool:
        mode = config.mode
        if mode == "mouse_jiggle":
            move_rel = getattr(self._input, "mouse_move_relative", None)
            if move_rel is None:
                return False
            dx = max(1, int(config.jiggle_px))
            moved = False
            try:
                move_rel(dx, 0)
                moved = True
                self._wait_fn(self._clock() + _JIGGLE_HOLD_S, stop_event)
            finally:
                if moved:
                    with contextlib.suppress(Exception):
                        move_rel(-dx, 0)
            return True

        if mode == "key_tap":
            vk = int(config.key_vk_code)
            scan = vk_to_scan_code(vk)
            ext = is_extended_vk(vk)
            pressed = False
            try:
                self._input.key_down(vk, scan, ext)
                pressed = True
                self._wait_fn(self._clock() + _KEY_TAP_HOLD_S, stop_event)
            finally:
                if pressed:
                    with contextlib.suppress(Exception):
                        self._input.key_up(vk, scan, ext)
            return True

        if mode == "scroll":
            scrolled = False
            try:
                self._input.mouse_wheel(1)
                scrolled = True
                self._wait_fn(self._clock() + _SCROLL_HOLD_S, stop_event)
            finally:
                if scrolled:
                    with contextlib.suppress(Exception):
                        self._input.mouse_wheel(-1)
            return True

        return False

    def start(
        self,
        config: AntiAfkConfig,
        *,
        target_window: TargetWindowConfig | None = None,
    ) -> bool:
        """Inicia o loop Anti-AFK em thread daemon. Retorna False se já estiver ativo."""
        cfg_copy = AntiAfkConfig.from_dict(config.to_dict())
        target = (
            TargetWindowConfig.from_dict(target_window.to_dict())
            if target_window is not None
            else TargetWindowConfig()
        )

        cb: Callable[[AntiAfkState], None] | None = None
        with self._lock:
            if self._state != "idle":
                return False
            self._run_id += 1
            run_id = self._run_id
            stop_event = threading.Event()
            self._stop_event = stop_event
            self._pulse_count = 0
            self._state = "running"
            cb = self._on_state_changed
            thread = threading.Thread(
                target=self._run_worker,
                args=(run_id, stop_event, cfg_copy, target),
                name=f"MackerAntiAfk-{run_id}",
                daemon=True,
            )
            self._thread = thread

        if cb is not None:
            try:
                cb("running")
            except Exception:
                logger.exception("Erro no callback on_state_changed do AntiAfkService")

        thread.start()
        return True

    def stop(self, *, wait: bool = False) -> None:
        """Interrompe o Anti-AFK imediatamente (Safety Release garantido no worker)."""
        cb: Callable[[AntiAfkState], None] | None = None
        with self._lock:
            self._run_id += 1
            self._stop_event.set()
            thread = self._thread
            self._thread = None
            if self._state != "idle":
                self._state = "idle"
                cb = self._on_state_changed

        if cb is not None:
            try:
                cb("idle")
            except Exception:
                logger.exception("Erro no callback on_state_changed do AntiAfkService")

        if (
            wait
            and thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=2.0)

    def _run_worker(
        self,
        run_id: int,
        stop_event: threading.Event,
        config: AntiAfkConfig,
        target: TargetWindowConfig,
    ) -> None:
        try:
            while not stop_event.is_set() and self._is_run_active(run_id):
                if self._should_pause(config, target):
                    self._set_state(run_id, "paused")
                    pause_wait_s = min(self._next_delay_s(config), _PAUSED_POLL_MAX_S)
                    if not self._wait_fn(self._clock() + pause_wait_s, stop_event):
                        break
                    continue

                self._set_state(run_id, "running")
                delay_s = self._next_delay_s(config)
                if not self._wait_fn(self._clock() + delay_s, stop_event):
                    break

                if stop_event.is_set() or not self._is_run_active(run_id):
                    break

                if self._should_pause(config, target):
                    self._set_state(run_id, "paused")
                    continue

                self._set_state(run_id, "running")
                executed = False
                try:
                    executed = self._execute_pulse(config, stop_event)
                except Exception:
                    logger.exception("Erro ao executar pulso Anti-AFK (%s)", config.mode)

                if executed and not stop_event.is_set() and self._is_run_active(run_id):
                    cb_pulse: Callable[[int], None] | None = None
                    count = 0
                    with self._lock:
                        if self._run_id == run_id and self._state != "idle":
                            self._pulse_count += 1
                            count = self._pulse_count
                            cb_pulse = self._on_pulse
                    if cb_pulse is not None and count > 0:
                        try:
                            cb_pulse(count)
                        except Exception:
                            logger.exception(
                                "Erro no callback on_pulse do AntiAfkService"
                            )
        finally:
            cb_idle: Callable[[AntiAfkState], None] | None = None
            with self._lock:
                if self._run_id == run_id:
                    self._thread = None
                    if self._state != "idle":
                        self._state = "idle"
                        cb_idle = self._on_state_changed
            if cb_idle is not None:
                try:
                    cb_idle("idle")
                except Exception:
                    logger.exception(
                        "Erro no callback on_state_changed do AntiAfkService"
                    )
