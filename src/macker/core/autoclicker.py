"""Motor de Auto Clicker v2.0 com Foco Seguro, click_hold_ms, jitter de posição e Safety Release."""

from __future__ import annotations

import contextlib
import random
import threading
import time
from collections.abc import Callable
from typing import Literal

from macker.models import (
    MIN_AUTOCLICKER_INTERVAL_MS,
    AutoClickerConfig,
    TargetWindowConfig,
)
from macker.native.high_res_timer import HighResolutionTimer, wait_until
from macker.native.win32_input import InputBackend
from macker.native.win32_window import (
    get_foreground_window_info,
    matches_target_window,
)

ClickerState = Literal["idle", "running", "paused_focus", "paused_user"]
WaitFn = Callable[[float, threading.Event | None], bool]


class AutoClickerService:
    """Executa cliques automáticos em thread dedicada com Foco Seguro e Safety Release."""

    def __init__(
        self,
        input_backend: InputBackend,
        clock: Callable[[], float] = time.perf_counter,
        wait_fn: WaitFn | None = None,
        focus_checker: Callable[[TargetWindowConfig], bool] | None = None,
        rng: random.Random | None = None,
        use_high_res_timer: bool = True,
        on_state_changed: Callable[[ClickerState], None] | None = None,
        on_app_mouse_move: Callable[[int, int], None] | None = None,
    ) -> None:
        self._input = input_backend
        self._clock = clock
        self._wait_fn = wait_fn or (
            lambda target, stop_ev: wait_until(
                target, stop_event=stop_ev, clock=clock, spin_window_s=0.0
            )
        )
        self._focus_checker = focus_checker or self._default_focus_check
        self._rng = rng or random.Random()
        self._use_high_res_timer = use_high_res_timer
        self._on_state_changed = on_state_changed
        self._on_app_mouse_move = on_app_mouse_move

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._user_pause_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._run_id = 0
        self._state: ClickerState = "idle"
        self._clicks_performed = 0

    @staticmethod
    def _default_focus_check(target: TargetWindowConfig) -> bool:
        if not target.is_window_targeted:
            return True
        return matches_target_window(target, get_foreground_window_info())

    @property
    def state(self) -> ClickerState:
        with self._lock:
            return self._state

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._state != "idle"

    @property
    def is_paused_by_user(self) -> bool:
        with self._lock:
            return self._state == "paused_user"

    def pause(self) -> bool:
        """Pausa o Auto Clicker por entrada do usuário com Safety Release imediato."""
        with self._lock:
            if self._state != "running":
                return False
            self._user_pause_event.set()
            return True

    def resume(self) -> bool:
        """Retoma o Auto Clicker pausado pelo usuário."""
        with self._lock:
            if self._state != "paused_user" and not self._user_pause_event.is_set():
                return False
            self._user_pause_event.clear()
            return True

    @property
    def clicks_performed(self) -> int:
        with self._lock:
            return self._clicks_performed

    def _emit_state(self, run_id: int, new_state: ClickerState) -> None:
        with self._lock:
            if run_id != self._run_id:
                return
            if self._state == new_state:
                return
            self._state = new_state
        if self._on_state_changed is not None:
            self._on_state_changed(new_state)

    def start(
        self,
        config: AutoClickerConfig,
        *,
        target_window: TargetWindowConfig | None = None,
    ) -> bool:
        cfg_copy = AutoClickerConfig.from_dict(config.to_dict())
        target = (
            TargetWindowConfig.from_dict(target_window.to_dict())
            if target_window is not None
            else TargetWindowConfig()
        )

        with self._lock:
            if self._state != "idle":
                return False
            self._run_id += 1
            run_id = self._run_id
            stop_event = threading.Event()
            self._stop_event = stop_event
            self._user_pause_event.clear()
            self._clicks_performed = 0
            self._state = "running"

        if self._on_state_changed is not None:
            self._on_state_changed("running")

        self._thread = threading.Thread(
            target=self._run_worker,
            args=(run_id, stop_event, cfg_copy, target),
            name=f"MackerAutoClicker-{run_id}",
            daemon=True,
        )
        self._thread.start()
        return True

    def run_blocking(
        self,
        config: AutoClickerConfig,
        *,
        target_window: TargetWindowConfig | None = None,
    ) -> int:
        """Executa o Auto Clicker de forma síncrona (ideal para testes unitários)."""
        cfg_copy = AutoClickerConfig.from_dict(config.to_dict())
        target = (
            TargetWindowConfig.from_dict(target_window.to_dict())
            if target_window is not None
            else TargetWindowConfig()
        )
        with self._lock:
            if self._state != "idle":
                return 0
            self._run_id += 1
            run_id = self._run_id
            stop_event = threading.Event()
            self._stop_event = stop_event
            self._user_pause_event.clear()
            self._clicks_performed = 0
            self._state = "running"

        if self._on_state_changed is not None:
            self._on_state_changed("running")

        self._run_worker(run_id, stop_event, cfg_copy, target)
        return self.clicks_performed

    def stop(self, *, wait: bool = False) -> None:
        with self._lock:
            self._user_pause_event.clear()
            self._stop_event.set()
            thread = self._thread

        if (
            wait
            and thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=2.0)

    def _next_interval_seconds(self, config: AutoClickerConfig) -> float:
        interval_ms = max(MIN_AUTOCLICKER_INTERVAL_MS, config.base_interval_ms)
        if config.jitter_ms > 0:
            offset = self._rng.randint(-config.jitter_ms, config.jitter_ms)
            interval_ms = max(MIN_AUTOCLICKER_INTERVAL_MS, interval_ms + offset)
        return interval_ms / 1000.0

    def _resolve_position(
        self, config: AutoClickerConfig
    ) -> tuple[int | None, int | None]:
        if config.position_mode != "fixed":
            return None, None
        x = config.fixed_x
        y = config.fixed_y
        if config.position_jitter_px > 0:
            r = config.position_jitter_px
            x += self._rng.randint(-r, r)
            y += self._rng.randint(-r, r)
        return x, y

    def _release_button(self, held_ref: list[str | None]) -> None:
        if held_ref[0] is not None:
            btn = held_ref[0]
            held_ref[0] = None
            with contextlib.suppress(Exception):
                self._input.mouse_up(btn)

    def _ensure_focus(
        self,
        run_id: int,
        stop_event: threading.Event,
        target: TargetWindowConfig,
        held_ref: list[str | None],
    ) -> bool:
        while not stop_event.is_set():
            if self._user_pause_event.is_set():
                self._release_button(held_ref)
                self._emit_state(run_id, "paused_user")
                while self._user_pause_event.is_set() and not stop_event.is_set():
                    if not self._wait_fn(self._clock() + 0.050, stop_event):
                        return False
                if stop_event.is_set():
                    return False
                if target.is_window_targeted and not self._focus_checker(target):
                    continue
                self._emit_state(run_id, "running")
                return True

            if not target.is_window_targeted or self._focus_checker(target):
                return True

            self._release_button(held_ref)
            self._emit_state(run_id, "paused_focus")

            while not stop_event.is_set():
                if self._user_pause_event.is_set():
                    break
                if self._focus_checker(target):
                    if target.resume_delay_ms > 0:
                        if not self._wait_fn(
                            self._clock() + (target.resume_delay_ms / 1000.0), stop_event
                        ):
                            return False
                        if not self._focus_checker(target):
                            continue
                    if self._user_pause_event.is_set():
                        break
                    self._emit_state(run_id, "running")
                    return True
                if not self._wait_fn(self._clock() + 0.050, stop_event):
                    return False

        return False

    def _run_worker(
        self,
        run_id: int,
        stop_event: threading.Event,
        config: AutoClickerConfig,
        target: TargetWindowConfig,
    ) -> None:
        held_ref: list[str | None] = [None]
        timer_ctx = (
            HighResolutionTimer()
            if self._use_high_res_timer
            else contextlib.nullcontext()
        )

        try:
            refresh_metrics = getattr(
                self._input, "refresh_virtual_desktop_metrics", None
            )
            if callable(refresh_metrics):
                refresh_metrics()
            with timer_ctx:
                if config.click_type == "hold":
                    self._run_hold_loop(run_id, stop_event, config, target, held_ref)
                    return

                max_clicks = (
                    config.repeat_count if config.repeat_mode == "count" else None
                )
                count = 0
                while not stop_event.is_set():
                    if max_clicks is not None and count >= max_clicks:
                        break
                    if not self._ensure_focus(run_id, stop_event, target, held_ref):
                        break

                    cycle_start = self._clock()
                    delay_s = self._next_interval_seconds(config)
                    pos_x, pos_y = self._resolve_position(config)
                    clicked = self._perform_click(
                        config,
                        pos_x,
                        pos_y,
                        stop_event,
                        held_ref,
                        effective_interval_s=delay_s,
                        target=target,
                    )
                    if stop_event.is_set():
                        break
                    if not clicked:
                        continue

                    count += 1
                    with self._lock:
                        self._clicks_performed = count

                    if max_clicks is not None and count >= max_clicks:
                        break

                    end_wait = cycle_start + delay_s
                    if config.click_hold_ms > 0:
                        end_wait = max(end_wait, self._clock() + 0.002)
                    if target.is_window_targeted:
                        while not stop_event.is_set() and self._clock() < end_wait:
                            if not self._ensure_focus(
                                run_id, stop_event, target, held_ref
                            ):
                                return
                            step = min(end_wait, self._clock() + 0.050)
                            if not self._wait_fn(step, stop_event):
                                return
                    else:
                        if not self._wait_fn(end_wait, stop_event):
                            break
                        if self._user_pause_event.is_set():
                            if not self._ensure_focus(
                                run_id, stop_event, target, held_ref
                            ):
                                return
        finally:
            self._release_button(held_ref)
            self._emit_state(run_id, "idle")

    def _run_hold_loop(
        self,
        run_id: int,
        stop_event: threading.Event,
        config: AutoClickerConfig,
        target: TargetWindowConfig,
        held_ref: list[str | None],
    ) -> None:
        while not stop_event.is_set():
            if not self._ensure_focus(run_id, stop_event, target, held_ref):
                return
            if held_ref[0] is None:
                pos_x, pos_y = self._resolve_position(config)
                if (
                    self._on_app_mouse_move is not None
                    and pos_x is not None
                    and pos_y is not None
                ):
                    self._on_app_mouse_move(pos_x, pos_y)
                self._input.mouse_down(config.button, pos_x, pos_y)
                held_ref[0] = config.button
                with self._lock:
                    self._clicks_performed += 1
            if not self._wait_fn(self._clock() + 0.050, stop_event):
                return

    def _wait_with_focus_abort(
        self,
        duration_s: float,
        stop_event: threading.Event,
        target: TargetWindowConfig | None,
    ) -> bool:
        if duration_s <= 0.0:
            return not stop_event.is_set()
        end_t = self._clock() + duration_s
        if target is None or not target.is_window_targeted:
            return self._wait_fn(end_t, stop_event)

        while not stop_event.is_set():
            now = self._clock()
            if now >= end_t:
                return self._focus_checker(target)
            step = min(end_t, now + 0.050)
            if not self._wait_fn(step, stop_event):
                return False
            if not self._focus_checker(target):
                return False
        return False

    def _single_pulse(
        self,
        button: str,
        x: int | None,
        y: int | None,
        hold_s: float,
        stop_event: threading.Event,
        held_ref: list[str | None],
        *,
        target: TargetWindowConfig | None = None,
    ) -> bool:
        if target is not None and target.is_window_targeted:
            if not self._focus_checker(target):
                return False
        if self._user_pause_event.is_set():
            return False
        if self._on_app_mouse_move is not None and x is not None and y is not None:
            self._on_app_mouse_move(x, y)
        if hold_s <= 0.0:
            batch_click = getattr(self._input, "mouse_click", None)
            if callable(batch_click):
                batch_click(button, x, y)
                return True
        self._input.mouse_down(button, x, y)
        held_ref[0] = button
        ok = True
        if hold_s > 0.0:
            ok = self._wait_with_focus_abort(hold_s, stop_event, target)
        self._release_button(held_ref)
        return ok

    def _perform_click(
        self,
        config: AutoClickerConfig,
        x: int | None,
        y: int | None,
        stop_event: threading.Event,
        held_ref: list[str | None],
        *,
        effective_interval_s: float | None = None,
        target: TargetWindowConfig | None = None,
    ) -> bool:
        eff_s = (
            effective_interval_s
            if effective_interval_s is not None
            else (config.base_interval_ms / 1000.0)
        )
        max_hold_s = max(0.0, eff_s - 0.002)
        hold_s = min(config.click_hold_ms / 1000.0, max_hold_s) if config.click_hold_ms > 0 else 0.0

        if config.click_type == "single":
            return self._single_pulse(
                config.button, x, y, hold_s, stop_event, held_ref, target=target
            )
        if config.click_type == "double":
            double_max = max(0.0, (eff_s - 0.004) / 3.0)
            double_hold_s = min(hold_s, double_max) if hold_s > 0 else 0.0
            if not self._single_pulse(
                config.button,
                x,
                y,
                double_hold_s,
                stop_event,
                held_ref,
                target=target,
            ):
                return False
            if stop_event.is_set():
                return False
            gap_s = (
                min(0.025, max(0.002, eff_s / 4.0))
                if config.click_hold_ms > 0
                else min(0.025, eff_s / 4.0)
            )
            if gap_s > 0 and not self._wait_with_focus_abort(gap_s, stop_event, target):
                return False
            if target is not None and target.is_window_targeted:
                if not self._focus_checker(target):
                    return False
            return self._single_pulse(
                config.button,
                x,
                y,
                double_hold_s,
                stop_event,
                held_ref,
                target=target,
            )
        return True
