"""Motor de Auto Clicker v2.0 com Foco Seguro, click_hold_ms, jitter de posição e Safety Release."""

from __future__ import annotations

import contextlib
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from macker.models import (
    MIN_AUTOCLICKER_INTERVAL_MS,
    AutoClickerConfig,
    KeySequenceStep,
    TargetWindowConfig,
)
from macker.native.high_res_timer import HighResolutionTimer, wait_until
from macker.native.win32_input import CursorLockManager, InputBackend
from macker.native.win32_window import (
    TargetWindowStatus,
    get_foreground_window_info,
    matches_target_window,
)

from .target_safety import TargetLostCallback, TargetLostTracker

ClickerState = Literal["idle", "running", "paused_focus", "paused_user"]
WaitFn = Callable[[float, threading.Event | None], bool]


@dataclass
class _HeldState:
    mouse_button: str | None = None
    key: tuple[int, int, bool] | None = None

    @property
    def is_held(self) -> bool:
        return self.mouse_button is not None or self.key is not None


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
        cursor_lock: CursorLockManager | None = None,
        target_status_checker: Callable[[TargetWindowConfig], TargetWindowStatus]
        | None = None,
        on_target_lost: TargetLostCallback | None = None,
        client_origin_fn: Callable[[int], tuple[int, int] | None] | None = None,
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
        self._cursor_lock = cursor_lock
        self._target_status_checker = target_status_checker
        self._on_target_lost = on_target_lost
        self._client_origin_fn = client_origin_fn
        self._target_lost_tracker = TargetLostTracker()
        self._current_target: TargetWindowConfig | None = None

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
        self._unlock_cursor()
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
            self._target_lost_tracker.reset()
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
            self._target_lost_tracker.reset()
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
        self,
        config: AutoClickerConfig,
        target: TargetWindowConfig | None = None,
    ) -> tuple[int | None, int | None]:
        if config.target_kind == "keyboard" or config.position_mode != "fixed":
            return None, None
        x = config.fixed_x
        y = config.fixed_y
        effective_target = target if target is not None else self._current_target
        if (
            config.coord_mode == "window_relative"
            and effective_target is not None
            and effective_target.hwnd > 0
            and self._client_origin_fn is not None
        ):
            origin = self._client_origin_fn(effective_target.hwnd)
            if origin is not None:
                x = int(origin[0]) + int(config.rel_x)
                y = int(origin[1]) + int(config.rel_y)
        if config.position_jitter_px > 0:
            r = config.position_jitter_px
            x += self._rng.randint(-r, r)
            y += self._rng.randint(-r, r)
        return x, y

    def _release_held(self, held: _HeldState) -> None:
        if held.mouse_button is not None:
            btn = held.mouse_button
            held.mouse_button = None
            with contextlib.suppress(Exception):
                self._input.mouse_up(btn)
        if held.key is not None:
            vk, sc, ext = held.key
            held.key = None
            with contextlib.suppress(Exception):
                self._input.key_up(vk, sc, ext)

    def _lock_cursor_if_enabled(self, config: AutoClickerConfig | None) -> None:
        if (
            config is None
            or not config.cursor_lock_enabled
            or config.target_kind != "mouse"
            or self._cursor_lock is None
        ):
            return
        if self._cursor_lock.is_locked:
            return
        if config.position_mode == "fixed":
            tx: int | None = config.fixed_x
            ty: int | None = config.fixed_y
        else:
            tx, ty = None, None
        with contextlib.suppress(Exception):
            self._cursor_lock.lock_at(tx, ty)

    def _unlock_cursor(self) -> None:
        if self._cursor_lock is None:
            return
        with contextlib.suppress(Exception):
            self._cursor_lock.unlock()

    def _is_target_focused(self, target: TargetWindowConfig) -> bool:
        if not target.is_window_targeted:
            return True
        if self._target_status_checker is not None:
            return self._target_status_checker(target) in ("any", "focused")
        return self._focus_checker(target)

    def _emit_target_lost(
        self,
        status: TargetWindowStatus,
        reason: Literal["minimized", "closed", "timeout", "alert"],
    ) -> None:
        if self._on_target_lost is not None:
            self._on_target_lost(status, reason)

    def _ensure_focus(
        self,
        run_id: int,
        stop_event: threading.Event,
        target: TargetWindowConfig,
        held: _HeldState,
        config: AutoClickerConfig | None = None,
    ) -> bool:
        while not stop_event.is_set():
            if self._user_pause_event.is_set():
                self._release_held(held)
                self._unlock_cursor()
                self._emit_state(run_id, "paused_user")
                while self._user_pause_event.is_set() and not stop_event.is_set():
                    if not self._wait_fn(self._clock() + 0.050, stop_event):
                        return False
                if stop_event.is_set():
                    return False
                if target.is_window_targeted and not self._is_target_focused(target):
                    continue
                self._emit_state(run_id, "running")
                self._lock_cursor_if_enabled(config)
                return True

            if not target.is_window_targeted:
                return True

            if self._target_status_checker is None:
                if self._focus_checker(target):
                    return True

                self._release_held(held)
                self._unlock_cursor()
                self._emit_state(run_id, "paused_focus")

                while not stop_event.is_set():
                    if self._user_pause_event.is_set():
                        break
                    if self._focus_checker(target):
                        if target.resume_delay_ms > 0:
                            if not self._wait_fn(
                                self._clock() + (target.resume_delay_ms / 1000.0),
                                stop_event,
                            ):
                                return False
                            if not self._focus_checker(target):
                                continue
                        if self._user_pause_event.is_set():
                            break
                        self._emit_state(run_id, "running")
                        self._lock_cursor_if_enabled(config)
                        return True
                    if not self._wait_fn(self._clock() + 0.050, stop_event):
                        return False
                continue

            status = self._target_status_checker(target)
            transition = self._target_lost_tracker.evaluate(
                status, target, self._clock()
            )
            if not transition.should_pause and not transition.should_stop:
                return True

            self._release_held(held)
            self._unlock_cursor()

            if transition.should_stop:
                if transition.alert_reason is not None:
                    self._emit_target_lost(
                        transition.status, transition.alert_reason
                    )
                return False

            self._emit_state(run_id, "paused_focus")
            if transition.alert_reason is not None:
                self._emit_target_lost(transition.status, transition.alert_reason)

            while not stop_event.is_set():
                if self._user_pause_event.is_set():
                    break
                cur_status = self._target_status_checker(target)
                cur_tr = self._target_lost_tracker.evaluate(
                    cur_status, target, self._clock()
                )
                if cur_tr.should_stop:
                    if cur_tr.alert_reason is not None:
                        self._emit_target_lost(cur_tr.status, cur_tr.alert_reason)
                    return False
                if not cur_tr.should_pause:
                    if target.resume_delay_ms > 0:
                        if not self._wait_fn(
                            self._clock() + (target.resume_delay_ms / 1000.0),
                            stop_event,
                        ):
                            return False
                        re_status = self._target_status_checker(target)
                        re_tr = self._target_lost_tracker.evaluate(
                            re_status, target, self._clock()
                        )
                        if re_tr.should_stop:
                            if re_tr.alert_reason is not None:
                                self._emit_target_lost(
                                    re_tr.status, re_tr.alert_reason
                                )
                            return False
                        if re_tr.should_pause:
                            if re_tr.alert_reason is not None:
                                self._emit_target_lost(
                                    re_tr.status, re_tr.alert_reason
                                )
                            continue
                    if self._user_pause_event.is_set():
                        break
                    self._emit_state(run_id, "running")
                    self._lock_cursor_if_enabled(config)
                    return True
                if cur_tr.alert_reason is not None:
                    self._emit_target_lost(cur_tr.status, cur_tr.alert_reason)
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
        held = _HeldState()
        self._current_target = target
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
                    self._run_hold_loop(run_id, stop_event, config, target, held)
                    return

                max_clicks = (
                    config.repeat_count if config.repeat_mode == "count" else None
                )
                count = 0
                burst_done = 0
                seq_idx = 0
                key_seq = (
                    config.key_sequence
                    if config.target_kind == "keyboard" and config.key_sequence
                    else ()
                )
                while not stop_event.is_set():
                    if max_clicks is not None and count >= max_clicks:
                        break
                    if not self._ensure_focus(
                        run_id, stop_event, target, held, config
                    ):
                        break
                    self._lock_cursor_if_enabled(config)

                    current_step = (
                        key_seq[seq_idx % len(key_seq)] if key_seq else None
                    )
                    active_hold_ms = (
                        current_step.hold_ms
                        if current_step is not None
                        else (
                            config.key_hold_ms
                            if config.target_kind == "keyboard"
                            else config.click_hold_ms
                        )
                    )

                    cycle_start = self._clock()
                    delay_s = self._next_interval_seconds(config)
                    pos_x, pos_y = self._resolve_position(config, target)
                    clicked = self._perform_action(
                        config,
                        pos_x,
                        pos_y,
                        stop_event,
                        held,
                        effective_interval_s=delay_s,
                        target=target,
                        key_step=current_step,
                    )
                    if stop_event.is_set():
                        break
                    if not clicked:
                        continue

                    count += 1
                    if current_step is not None:
                        seq_idx += 1
                    with self._lock:
                        self._clicks_performed = count

                    if max_clicks is not None and count >= max_clicks:
                        break

                    if config.burst_enabled:
                        burst_done += 1
                        if burst_done >= config.burst_count:
                            burst_done = 0
                            burst_pause_s = config.burst_pause_ms / 1000.0
                            if burst_pause_s > 0.0:
                                ok = self._wait_with_focus_abort(
                                    burst_pause_s, stop_event, target
                                )
                                if not ok and stop_event.is_set():
                                    break
                                continue

                    end_wait = cycle_start + delay_s
                    if active_hold_ms > 0:
                        end_wait = max(end_wait, self._clock() + 0.002)
                    if target.is_window_targeted:
                        while not stop_event.is_set() and self._clock() < end_wait:
                            if not self._ensure_focus(
                                run_id, stop_event, target, held, config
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
                                run_id, stop_event, target, held, config
                            ):
                                return
        finally:
            self._current_target = None
            self._release_held(held)
            self._unlock_cursor()
            self._emit_state(run_id, "idle")

    def _run_hold_loop(
        self,
        run_id: int,
        stop_event: threading.Event,
        config: AutoClickerConfig,
        target: TargetWindowConfig,
        held: _HeldState,
    ) -> None:
        while not stop_event.is_set():
            if not self._ensure_focus(run_id, stop_event, target, held, config):
                return
            self._lock_cursor_if_enabled(config)
            if not held.is_held:
                if config.target_kind == "keyboard":
                    if config.key_sequence:
                        first_step = config.key_sequence[0]
                        key_sig = (
                            first_step.vk_code,
                            first_step.scan_code,
                            first_step.extended,
                        )
                    else:
                        key_sig = (
                            config.key_vk_code,
                            config.key_scan_code,
                            config.key_extended,
                        )
                    self._input.key_down(*key_sig)
                    held.key = key_sig
                else:
                    pos_x, pos_y = self._resolve_position(config, target)
                    if (
                        self._on_app_mouse_move is not None
                        and pos_x is not None
                        and pos_y is not None
                    ):
                        self._on_app_mouse_move(pos_x, pos_y)
                    self._input.mouse_down(config.button, pos_x, pos_y)
                    held.mouse_button = config.button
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
        targeted = target is not None and target.is_window_targeted
        remaining_s = duration_s
        while not stop_event.is_set() and remaining_s > 0.0:
            if self._user_pause_event.is_set():
                return False
            now = self._clock()
            chunk_s = min(remaining_s, 0.050)
            if not self._wait_fn(now + chunk_s, stop_event):
                return False
            if targeted and target is not None and not self._is_target_focused(target):
                return False
            elapsed = self._clock() - now
            remaining_s -= elapsed if elapsed > 0.0 else chunk_s
        if stop_event.is_set():
            return False
        if targeted and target is not None:
            return self._is_target_focused(target)
        return True

    def _single_pulse(
        self,
        config: AutoClickerConfig,
        x: int | None,
        y: int | None,
        hold_s: float,
        stop_event: threading.Event,
        held: _HeldState,
        *,
        target: TargetWindowConfig | None = None,
        key_step: KeySequenceStep | None = None,
    ) -> bool:
        if target is not None and target.is_window_targeted:
            if not self._is_target_focused(target):
                return False
        if self._user_pause_event.is_set():
            return False

        if config.target_kind == "keyboard":
            if key_step is not None:
                vk, sc, ext = key_step.vk_code, key_step.scan_code, key_step.extended
            else:
                vk, sc, ext = (
                    config.key_vk_code,
                    config.key_scan_code,
                    config.key_extended,
                )
            if hold_s <= 0.0:
                tap_fn = getattr(self._input, "key_tap", None)
                if callable(tap_fn):
                    tap_fn(vk, sc, ext)
                    return True
            self._input.key_down(vk, sc, ext)
            held.key = (vk, sc, ext)
            ok = True
            if hold_s > 0.0:
                ok = self._wait_with_focus_abort(hold_s, stop_event, target)
            self._release_held(held)
            return ok

        if self._on_app_mouse_move is not None and x is not None and y is not None:
            self._on_app_mouse_move(x, y)
        if hold_s <= 0.0:
            batch_click = getattr(self._input, "mouse_click", None)
            if callable(batch_click):
                batch_click(config.button, x, y)
                return True
        self._input.mouse_down(config.button, x, y)
        held.mouse_button = config.button
        ok = True
        if hold_s > 0.0:
            ok = self._wait_with_focus_abort(hold_s, stop_event, target)
        self._release_held(held)
        return ok

    def _perform_action(
        self,
        config: AutoClickerConfig,
        x: int | None,
        y: int | None,
        stop_event: threading.Event,
        held: _HeldState,
        *,
        effective_interval_s: float | None = None,
        target: TargetWindowConfig | None = None,
        key_step: KeySequenceStep | None = None,
    ) -> bool:
        eff_s = (
            effective_interval_s
            if effective_interval_s is not None
            else (config.base_interval_ms / 1000.0)
        )
        raw_hold_ms = (
            key_step.hold_ms
            if key_step is not None
            else (
                config.key_hold_ms
                if config.target_kind == "keyboard"
                else config.click_hold_ms
            )
        )
        max_hold_s = max(0.0, eff_s - 0.002)
        hold_s = min(raw_hold_ms / 1000.0, max_hold_s) if raw_hold_ms > 0 else 0.0

        if config.click_type == "single":
            return self._single_pulse(
                config,
                x,
                y,
                hold_s,
                stop_event,
                held,
                target=target,
                key_step=key_step,
            )
        if config.click_type == "double":
            double_max = max(0.0, (eff_s - 0.004) / 3.0)
            double_hold_s = min(hold_s, double_max) if hold_s > 0 else 0.0
            if not self._single_pulse(
                config,
                x,
                y,
                double_hold_s,
                stop_event,
                held,
                target=target,
                key_step=key_step,
            ):
                return False
            if stop_event.is_set():
                return False
            gap_s = (
                min(0.025, max(0.002, eff_s / 4.0))
                if raw_hold_ms > 0
                else min(0.025, eff_s / 4.0)
            )
            if gap_s > 0 and not self._wait_with_focus_abort(gap_s, stop_event, target):
                return False
            if target is not None and target.is_window_targeted:
                if not self._is_target_focused(target):
                    return False
            return self._single_pulse(
                config,
                x,
                y,
                double_hold_s,
                stop_event,
                held,
                target=target,
                key_step=key_step,
            )
        return True
