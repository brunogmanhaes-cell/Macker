"""Motor de reprodução cronológica com Foco Seguro, run_id assíncrono e Safety Release."""

from __future__ import annotations

import contextlib
import math
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from macker.models import MacroDocument, TargetWindowConfig
from macker.native.high_res_timer import HighResolutionTimer, wait_until
from macker.native.win32_input import InputBackend
from macker.native.win32_window import (
    get_foreground_window_info,
    matches_target_window,
)

ScheduledKind = Literal[
    "key_down",
    "key_up",
    "mouse_move",
    "mouse_down",
    "mouse_up",
    "mouse_wheel",
]
PlaybackState = Literal["idle", "running", "paused_focus", "paused_user"]
WaitFn = Callable[[float, threading.Event | None], bool]
MIN_PLAYBACK_CYCLE_MS = 10


def _sanitize_speed(speed: float) -> float:
    if isinstance(speed, bool):
        raise ValueError(f"Velocidade inválida: {speed!r}")
    val = float(speed)
    if not math.isfinite(val):
        raise ValueError(f"Velocidade não finita: {speed!r}")
    return max(0.1, min(10.0, val))


@dataclass(frozen=True, slots=True)
class ScheduledInput:
    """Evento atômico agendado para reprodução em ordem cronológica."""

    time_ms: int
    priority: int
    order: int
    kind: ScheduledKind
    vk_code: int = 0
    scan_code: int = 0
    extended: bool = False
    x: int = 0
    y: int = 0
    button: str | None = None
    wheel_delta: int = 0


def _build_cubic_bezier_points(
    x0: int,
    y0: int,
    x3: int,
    y3: int,
    steps: int,
    rng: random.Random,
) -> list[tuple[int, int]]:
    """Gera `steps` pontos intermediários em arco Bézier cúbico suave (exclui t=0 e t=1)."""
    dx = x3 - x0
    dy = y3 - y0
    dist = math.hypot(dx, dy)
    if dist <= 0.0 or steps <= 0:
        return []
    px = -dy / dist
    py = dx / dist
    sign = -1.0 if rng.random() < 0.5 else 1.0
    amp1 = dist * rng.uniform(0.05, 0.18) * sign
    amp2 = dist * rng.uniform(0.05, 0.18) * sign
    c1x = x0 + dx / 3.0 + px * amp1
    c1y = y0 + dy / 3.0 + py * amp1
    c2x = x0 + (2.0 * dx) / 3.0 + px * amp2
    c2y = y0 + (2.0 * dy) / 3.0 + py * amp2

    pts: list[tuple[int, int]] = []
    for i in range(1, steps + 1):
        t = i / (steps + 1)
        u = 1.0 - t
        bx = (u**3) * x0 + 3.0 * (u**2) * t * c1x + 3.0 * u * (t**2) * c2x + (t**3) * x3
        by = (u**3) * y0 + 3.0 * (u**2) * t * c1y + 3.0 * u * (t**2) * c2y + (t**3) * y3
        pts.append((int(round(bx)), int(round(by))))
    return pts


def build_schedule(
    document: MacroDocument,
    *,
    rng: random.Random | None = None,
) -> list[ScheduledInput]:
    """Achata KeyboardAction (fundindo sobreposições da mesma tecla física) e MouseEvent em ordem cronológica."""
    items: list[ScheduledInput] = []
    seq = 0
    hum = document.humanization
    use_hum = hum.is_active
    r = rng if rng is not None else (random.Random() if use_hum else None)

    grouped_keys: dict[tuple[int, int, bool], list[tuple[int, int]]] = {}
    for action in document.keyboard_actions:
        dur = action.duration_ms
        if use_hum and hum.key_duration_jitter_ms > 0 and r is not None:
            j = hum.key_duration_jitter_ms
            dur = max(1, dur + r.randint(-j, j))
        key_sig = (action.vk_code, action.scan_code, action.extended)
        grouped_keys.setdefault(key_sig, []).append((action.start_ms, action.start_ms + dur))

    for (vk_code, scan_code, extended), intervals in grouped_keys.items():
        intervals.sort(key=lambda pair: (pair[0], pair[1]))
        merged: list[tuple[int, int]] = []
        for st, en in intervals:
            if merged and st < merged[-1][1]:
                prev_st, prev_en = merged[-1]
                merged[-1] = (prev_st, max(prev_en, en))
            else:
                merged.append((st, en))

        for st, en in merged:
            items.append(
                ScheduledInput(
                    time_ms=st,
                    priority=2,
                    order=seq,
                    kind="key_down",
                    vk_code=vk_code,
                    scan_code=scan_code,
                    extended=extended,
                )
            )
            seq += 1
            items.append(
                ScheduledInput(
                    time_ms=en,
                    priority=0,
                    order=seq,
                    kind="key_up",
                    vk_code=vk_code,
                    scan_code=scan_code,
                    extended=extended,
                )
            )
            seq += 1

    prev_mouse: tuple[int, int, int] | None = None
    for ev in sorted(document.mouse_events, key=lambda item: item.timestamp_ms):
        if (
            use_hum
            and hum.smooth_mouse_curves
            and r is not None
            and prev_mouse is not None
            and ev.event_type in ("move", "down", "up", "wheel")
        ):
            prev_t, prev_x, prev_y = prev_mouse
            dist = math.hypot(ev.x - prev_x, ev.y - prev_y)
            if dist > 40.0:
                curve_pts = _build_cubic_bezier_points(
                    prev_x, prev_y, ev.x, ev.y, hum.curve_steps, r
                )
                dt = max(0, ev.timestamp_ms - prev_t)
                span = min(dt, max(hum.curve_steps * 4, min(dt, 250))) if dt > 0 else 0
                start_t = max(prev_t, ev.timestamp_ms - span)
                n_pts = len(curve_pts)
                for idx, (cx, cy) in enumerate(curve_pts, start=1):
                    t_ms = (
                        start_t + int(round((span * idx) / (n_pts + 1)))
                        if span > 0
                        else ev.timestamp_ms
                    )
                    items.append(
                        ScheduledInput(
                            time_ms=t_ms,
                            priority=1,
                            order=seq,
                            kind="mouse_move",
                            x=cx,
                            y=cy,
                        )
                    )
                    seq += 1

        if ev.event_type == "move":
            kind: ScheduledKind = "mouse_move"
        elif ev.event_type == "down":
            kind = "mouse_down"
        elif ev.event_type == "up":
            kind = "mouse_up"
        else:
            kind = "mouse_wheel"

        items.append(
            ScheduledInput(
                time_ms=ev.timestamp_ms,
                priority=1,
                order=seq,
                kind=kind,
                x=ev.x,
                y=ev.y,
                button=ev.button,
                wheel_delta=ev.wheel_delta,
            )
        )
        seq += 1
        prev_mouse = (ev.timestamp_ms, ev.x, ev.y)

    items.sort(key=lambda entry: (entry.time_ms, entry.priority, entry.order))
    return items


class MacroPlayerService:
    """Executa macros com suporte a teclas simultâneas, Foco Seguro e Safety Release."""

    def __init__(
        self,
        input_backend: InputBackend,
        clock: Callable[[], float] = time.perf_counter,
        wait_fn: WaitFn | None = None,
        focus_checker: Callable[[TargetWindowConfig], bool] | None = None,
        use_high_res_timer: bool = True,
        on_state_changed: Callable[[PlaybackState], None] | None = None,
        on_app_mouse_move: Callable[[int, int], None] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._input = input_backend
        self._clock = clock
        self._custom_wait_fn = wait_fn is not None
        self._wait_interrupt_event = threading.Event()
        self._wait_fn = wait_fn or (
            lambda target, stop_ev: wait_until(target, stop_event=stop_ev, clock=clock)
        )
        self._focus_checker = focus_checker or self._default_focus_check
        self._use_high_res_timer = use_high_res_timer
        self._on_state_changed = on_state_changed
        self._on_app_mouse_move = on_app_mouse_move
        self._rng = rng or random.Random()

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._user_pause_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._run_id = 0
        self._state: PlaybackState = "idle"
        self._current_cycle = 0
        self._total_cycles = 0

    @staticmethod
    def _default_focus_check(target: TargetWindowConfig) -> bool:
        if not target.is_window_targeted:
            return True
        return matches_target_window(target, get_foreground_window_info())

    @property
    def state(self) -> PlaybackState:
        with self._lock:
            return self._state

    @property
    def is_playing(self) -> bool:
        with self._lock:
            return self._state != "idle"

    @property
    def is_paused_by_user(self) -> bool:
        with self._lock:
            return self._state == "paused_user"

    def pause(self) -> bool:
        """Solicita pausa por entrada do usuário com Safety Release imediato."""
        with self._lock:
            if self._state != "running":
                return False
            self._user_pause_event.set()
            self._wait_interrupt_event.set()
            return True

    def resume(self) -> bool:
        """Retoma a execução pausada pelo usuário."""
        with self._lock:
            if self._state != "paused_user" and not self._user_pause_event.is_set():
                return False
            self._user_pause_event.clear()
            if not self._stop_event.is_set():
                self._wait_interrupt_event.clear()
            return True

    @property
    def current_cycle(self) -> int:
        with self._lock:
            return self._current_cycle

    @property
    def total_cycles(self) -> int:
        with self._lock:
            return self._total_cycles

    def _emit_state(self, run_id: int, new_state: PlaybackState) -> None:
        with self._lock:
            if run_id != self._run_id:
                return
            if self._state == new_state:
                return
            self._state = new_state
        if self._on_state_changed is not None:
            self._on_state_changed(new_state)

    def play(
        self,
        document: MacroDocument,
        *,
        repeat: int | None = None,
        speed: float | None = None,
        cycle_delay_ms: int | None = None,
        target_window: TargetWindowConfig | None = None,
    ) -> bool:
        """Inicia a reprodução da macro em thread dedicada sem bloquear a UI."""
        if document.is_empty:
            return False

        cycles = document.effective_cycles if repeat is None else max(0, int(repeat))
        rate = _sanitize_speed(document.playback_speed if speed is None else speed)
        delay_ms = (
            document.cycle_delay_ms
            if cycle_delay_ms is None
            else max(0, int(cycle_delay_ms))
        )
        target = (
            TargetWindowConfig.from_dict(target_window.to_dict())
            if target_window is not None
            else TargetWindowConfig()
        )
        doc_copy = MacroDocument.from_dict(document.to_dict())
        schedule = (
            build_schedule(doc_copy)
            if not doc_copy.humanization.is_active
            else []
        )

        with self._lock:
            if self._state != "idle":
                return False
            self._run_id += 1
            run_id = self._run_id
            stop_event = threading.Event()
            self._stop_event = stop_event
            self._user_pause_event.clear()
            self._wait_interrupt_event.clear()
            self._current_cycle = 0
            self._total_cycles = cycles
            self._state = "running"

        if self._on_state_changed is not None:
            self._on_state_changed("running")

        self._thread = threading.Thread(
            target=self._run_worker,
            args=(run_id, stop_event, schedule, cycles, rate, delay_ms, target, doc_copy),
            name=f"MackerMacroPlayer-{run_id}",
            daemon=True,
        )
        self._thread.start()
        return True

    def play_blocking(
        self,
        document: MacroDocument,
        *,
        repeat: int | None = None,
        speed: float | None = None,
        cycle_delay_ms: int | None = None,
        target_window: TargetWindowConfig | None = None,
    ) -> None:
        """Executa a reprodução de forma síncrona (ideal para testes unitários)."""
        if document.is_empty:
            return
        cycles = document.effective_cycles if repeat is None else max(0, int(repeat))
        rate = _sanitize_speed(document.playback_speed if speed is None else speed)
        delay_ms = (
            document.cycle_delay_ms
            if cycle_delay_ms is None
            else max(0, int(cycle_delay_ms))
        )
        target = (
            TargetWindowConfig.from_dict(target_window.to_dict())
            if target_window is not None
            else TargetWindowConfig()
        )
        doc_copy = MacroDocument.from_dict(document.to_dict())
        schedule = (
            build_schedule(doc_copy)
            if not doc_copy.humanization.is_active
            else []
        )

        with self._lock:
            if self._state != "idle":
                return
            self._run_id += 1
            run_id = self._run_id
            stop_event = threading.Event()
            self._stop_event = stop_event
            self._user_pause_event.clear()
            self._wait_interrupt_event.clear()
            self._current_cycle = 0
            self._total_cycles = cycles
            self._state = "running"

        if self._on_state_changed is not None:
            self._on_state_changed("running")

        self._run_worker(run_id, stop_event, schedule, cycles, rate, delay_ms, target, doc_copy)

    def stop(self, *, wait: bool = False) -> None:
        """Sinaliza parada imediata sem travar a thread da UI (join opcional no shutdown)."""
        with self._lock:
            self._user_pause_event.clear()
            self._stop_event.set()
            self._wait_interrupt_event.set()
            thread = self._thread

        if (
            wait
            and thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=2.0)

    def _safety_release(
        self,
        active_keys: list[tuple[int, int, bool]],
        active_mouse_buttons: set[str],
    ) -> None:
        for vk, sc, ext in reversed(active_keys):
            with contextlib.suppress(Exception):
                self._input.key_up(vk, sc, ext)
        active_keys.clear()

        for button in list(active_mouse_buttons):
            with contextlib.suppress(Exception):
                self._input.mouse_up(button)
        active_mouse_buttons.clear()

    def _restore_suspended_inputs(
        self,
        stop_event: threading.Event,
        suspended_keys: list[tuple[int, int, bool]],
        suspended_buttons: list[str],
        active_keys: list[tuple[int, int, bool]],
        active_mouse_buttons: set[str],
        last_mouse_pos: list[tuple[int, int] | None] | None,
    ) -> bool:
        for vk, sc, ext in suspended_keys:
            if stop_event.is_set():
                return False
            self._input.key_down(vk, sc, ext)
            if (vk, sc, ext) not in active_keys:
                active_keys.append((vk, sc, ext))
        pos = last_mouse_pos[0] if last_mouse_pos else None
        for btn in suspended_buttons:
            if stop_event.is_set():
                return False
            if pos is not None:
                lx, ly = pos
                if self._on_app_mouse_move is not None:
                    self._on_app_mouse_move(lx, ly)
                self._input.mouse_down(btn, lx, ly)
            else:
                self._input.mouse_down(btn)
            active_mouse_buttons.add(btn)
        return True

    def _wait_for_focus(
        self,
        run_id: int,
        stop_event: threading.Event,
        target: TargetWindowConfig,
        active_keys: list[tuple[int, int, bool]],
        active_mouse_buttons: set[str],
        last_mouse_pos: list[tuple[int, int] | None] | None = None,
    ) -> tuple[bool, float]:
        """Trata pausa do usuário (paused_user) e perda de foco (paused_focus) com Safety Release."""
        total_paused = 0.0
        suspended_keys: list[tuple[int, int, bool]] = []
        suspended_buttons: list[str] = []

        def _capture_suspended() -> None:
            for k in active_keys:
                if k not in suspended_keys:
                    suspended_keys.append(k)
            for b in active_mouse_buttons:
                if b not in suspended_buttons:
                    suspended_buttons.append(b)

        while not stop_event.is_set():
            if self._user_pause_event.is_set():
                pause_started = self._clock()
                _capture_suspended()
                self._safety_release(active_keys, active_mouse_buttons)
                self._emit_state(run_id, "paused_user")
                while self._user_pause_event.is_set() and not stop_event.is_set():
                    if not self._wait_fn(self._clock() + 0.050, stop_event):
                        return False, total_paused + (self._clock() - pause_started)
                if stop_event.is_set():
                    return False, total_paused + (self._clock() - pause_started)
                total_paused += self._clock() - pause_started
                if target.is_window_targeted and not self._focus_checker(target):
                    continue
                self._emit_state(run_id, "running")
                ok = self._restore_suspended_inputs(
                    stop_event,
                    suspended_keys,
                    suspended_buttons,
                    active_keys,
                    active_mouse_buttons,
                    last_mouse_pos,
                )
                return ok, total_paused

            if not target.is_window_targeted or self._focus_checker(target):
                return True, total_paused

            pause_started = self._clock()
            _capture_suspended()
            self._safety_release(active_keys, active_mouse_buttons)
            self._emit_state(run_id, "paused_focus")

            while not stop_event.is_set():
                if self._user_pause_event.is_set():
                    total_paused += self._clock() - pause_started
                    break
                if self._focus_checker(target):
                    if target.resume_delay_ms > 0:
                        resume_target = self._clock() + (target.resume_delay_ms / 1000.0)
                        if not self._wait_fn(resume_target, stop_event):
                            return False, total_paused + (self._clock() - pause_started)
                        if not self._focus_checker(target):
                            continue
                    if self._user_pause_event.is_set():
                        total_paused += self._clock() - pause_started
                        break
                    total_paused += self._clock() - pause_started
                    self._emit_state(run_id, "running")
                    ok = self._restore_suspended_inputs(
                        stop_event,
                        suspended_keys,
                        suspended_buttons,
                        active_keys,
                        active_mouse_buttons,
                        last_mouse_pos,
                    )
                    return ok, total_paused
                if not self._wait_fn(self._clock() + 0.050, stop_event):
                    return False, total_paused + (self._clock() - pause_started)

        return False, total_paused

    def _wait_until_with_focus(
        self,
        run_id: int,
        stop_event: threading.Event,
        target_time: float,
        target_window: TargetWindowConfig,
        active_keys: list[tuple[int, int, bool]],
        active_mouse_buttons: set[str],
        last_mouse_pos: list[tuple[int, int] | None] | None = None,
    ) -> tuple[bool, float]:
        """Aguarda `target_time` com resposta imediata a stop()/pause() e foco em 50 ms."""
        if not target_window.is_window_targeted:
            total_paused = 0.0
            if self._custom_wait_fn:
                ok, paused_s = self._wait_for_focus(
                    run_id,
                    stop_event,
                    target_window,
                    active_keys,
                    active_mouse_buttons,
                    last_mouse_pos,
                )
                total_paused += paused_s
                if not ok:
                    return False, total_paused
                res = self._wait_fn(target_time + total_paused, stop_event)
                if not res or stop_event.is_set():
                    return False, total_paused
                if self._user_pause_event.is_set():
                    ok, paused_s = self._wait_for_focus(
                        run_id,
                        stop_event,
                        target_window,
                        active_keys,
                        active_mouse_buttons,
                        last_mouse_pos,
                    )
                    total_paused += paused_s
                    if not ok:
                        return False, total_paused
                return True, total_paused

            while not stop_event.is_set():
                ok, paused_s = self._wait_for_focus(
                    run_id,
                    stop_event,
                    target_window,
                    active_keys,
                    active_mouse_buttons,
                    last_mouse_pos,
                )
                total_paused += paused_s
                if not ok:
                    return False, total_paused
                adjusted = target_time + total_paused
                if self._clock() >= adjusted:
                    return True, total_paused
                if not self._wait_fn(adjusted, self._wait_interrupt_event):
                    if stop_event.is_set():
                        return False, total_paused
                    if self._user_pause_event.is_set():
                        continue
                    return False, total_paused
                return True, total_paused
            return False, total_paused

        total_paused = 0.0
        while not stop_event.is_set():
            ok, paused_s = self._wait_for_focus(
                run_id,
                stop_event,
                target_window,
                active_keys,
                active_mouse_buttons,
                last_mouse_pos,
            )
            total_paused += paused_s
            if not ok:
                return False, total_paused

            adjusted_target = target_time + total_paused
            now = self._clock()
            if now >= adjusted_target:
                return True, total_paused

            step_target = min(adjusted_target, now + 0.050)
            wait_ev = stop_event if self._custom_wait_fn else self._wait_interrupt_event
            if not self._wait_fn(step_target, wait_ev):
                if stop_event.is_set():
                    return False, total_paused
                if self._user_pause_event.is_set():
                    continue
                return False, total_paused

        return False, total_paused

    def _run_worker(
        self,
        run_id: int,
        stop_event: threading.Event,
        schedule: list[ScheduledInput],
        total_cycles: int,
        speed: float,
        cycle_delay_ms: int,
        target_window: TargetWindowConfig,
        document_snapshot: MacroDocument | None = None,
    ) -> None:
        active_keys: list[tuple[int, int, bool]] = []
        active_mouse_buttons: set[str] = set()
        last_mouse_pos: list[tuple[int, int] | None] = [None]
        hum = document_snapshot.humanization if document_snapshot is not None else None
        use_hum = bool(hum is not None and hum.is_active)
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
                cycle = 0
                while not stop_event.is_set():
                    if total_cycles > 0 and cycle >= total_cycles:
                        break

                    ok, _ = self._wait_for_focus(
                        run_id,
                        stop_event,
                        target_window,
                        active_keys,
                        active_mouse_buttons,
                        last_mouse_pos,
                    )
                    if not ok:
                        return

                    cycle += 1
                    with self._lock:
                        self._current_cycle = cycle
                    cycle_start = self._clock()

                    if use_hum and document_snapshot is not None and hum is not None:
                        cycle_schedule = build_schedule(document_snapshot, rng=self._rng)
                        if hum.speed_variance_pct > 0.0:
                            frac = hum.speed_variance_pct / 100.0
                            eff_speed = _sanitize_speed(
                                speed * (1.0 + self._rng.uniform(-frac, frac))
                            )
                        else:
                            eff_speed = speed
                    else:
                        cycle_schedule = schedule
                        eff_speed = speed

                    for item in cycle_schedule:
                        desired_time = cycle_start + ((item.time_ms / 1000.0) / eff_speed)
                        ok, paused_s = self._wait_until_with_focus(
                            run_id,
                            stop_event,
                            desired_time,
                            target_window,
                            active_keys,
                            active_mouse_buttons,
                            last_mouse_pos,
                        )
                        cycle_start += paused_s
                        if not ok or stop_event.is_set():
                            return

                        # Revalida foco imediatamente antes de injetar o evento
                        ok, paused_s = self._wait_for_focus(
                            run_id,
                            stop_event,
                            target_window,
                            active_keys,
                            active_mouse_buttons,
                            last_mouse_pos,
                        )
                        cycle_start += paused_s
                        if not ok or stop_event.is_set():
                            return

                        self._dispatch(
                            item, active_keys, active_mouse_buttons, last_mouse_pos
                        )

                    self._safety_release(active_keys, active_mouse_buttons)
                    last_mouse_pos[0] = None

                    has_more = total_cycles == 0 or cycle < total_cycles
                    if has_more:
                        eff_delay_ms = cycle_delay_ms
                        if use_hum and hum is not None and hum.cycle_delay_jitter_ms > 0:
                            dj = hum.cycle_delay_jitter_ms
                            eff_delay_ms = max(0, cycle_delay_ms + self._rng.randint(-dj, dj))
                        now = self._clock()
                        min_next_start = cycle_start + (MIN_PLAYBACK_CYCLE_MS / 1000.0)
                        delay_target = (
                            now + (eff_delay_ms / 1000.0)
                            if eff_delay_ms > 0
                            else now
                        )
                        wait_target = max(delay_target, min_next_start)
                        if wait_target > now:
                            ok, _ = self._wait_until_with_focus(
                                run_id,
                                stop_event,
                                wait_target,
                                target_window,
                                active_keys,
                                active_mouse_buttons,
                                last_mouse_pos,
                            )
                            if not ok:
                                return
        finally:
            self._safety_release(active_keys, active_mouse_buttons)
            self._emit_state(run_id, "idle")

    def _dispatch(
        self,
        item: ScheduledInput,
        active_keys: list[tuple[int, int, bool]],
        active_mouse_buttons: set[str],
        last_mouse_pos: list[tuple[int, int] | None] | None = None,
    ) -> None:
        if item.kind == "key_down":
            key_sig = (item.vk_code, item.scan_code, item.extended)
            self._input.key_down(item.vk_code, item.scan_code, item.extended)
            if key_sig not in active_keys:
                active_keys.append(key_sig)
        elif item.kind == "key_up":
            key_sig = (item.vk_code, item.scan_code, item.extended)
            self._input.key_up(item.vk_code, item.scan_code, item.extended)
            if key_sig in active_keys:
                active_keys.remove(key_sig)
        elif item.kind == "mouse_move":
            if item.x is not None and item.y is not None:
                if self._on_app_mouse_move is not None:
                    self._on_app_mouse_move(item.x, item.y)
                if last_mouse_pos is not None:
                    last_mouse_pos[0] = (item.x, item.y)
            self._input.mouse_move(item.x, item.y)
        elif item.kind == "mouse_down" and item.button:
            if item.x is not None and item.y is not None:
                if self._on_app_mouse_move is not None:
                    self._on_app_mouse_move(item.x, item.y)
                if last_mouse_pos is not None:
                    last_mouse_pos[0] = (item.x, item.y)
            self._input.mouse_down(item.button, item.x, item.y)
            active_mouse_buttons.add(item.button)
        elif item.kind == "mouse_up" and item.button:
            if item.x is not None and item.y is not None:
                if self._on_app_mouse_move is not None:
                    self._on_app_mouse_move(item.x, item.y)
                if last_mouse_pos is not None:
                    last_mouse_pos[0] = (item.x, item.y)
            self._input.mouse_up(item.button, item.x, item.y)
            active_mouse_buttons.discard(item.button)
        elif item.kind == "mouse_wheel":
            if item.x is not None and item.y is not None:
                if self._on_app_mouse_move is not None:
                    self._on_app_mouse_move(item.x, item.y)
                if last_mouse_pos is not None:
                    last_mouse_pos[0] = (item.x, item.y)
            self._input.mouse_wheel(item.wheel_delta, item.x, item.y)
