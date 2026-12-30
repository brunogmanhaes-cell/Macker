"""Motor de reprodução cronológica com Foco Seguro, run_id assíncrono e Safety Release."""

from __future__ import annotations

import contextlib
import logging
import math
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from macker.core.pixel_trigger import wait_for_pixel
from macker.core.playlist_player import MAX_CALL_DEPTH, resolve_call_macro_path
from macker.core.storage import load_macro
from macker.models import (
    MAX_COORD,
    MIN_COORD,
    CallMacroAction,
    CoordMode,
    HumanizationConfig,
    MacroDocument,
    PixelWaitAction,
    SubLoopBlock,
    TargetWindowConfig,
    TextAction,
)
from macker.native.high_res_timer import HighResolutionTimer, wait_until
from macker.native.win32_input import InputBackend
from macker.native.win32_pixel import PixelBackend
from macker.native.win32_window import (
    get_foreground_window_info,
    matches_target_window,
)

logger = logging.getLogger(__name__)

ScheduledKind = Literal[
    "key_down",
    "key_up",
    "mouse_move",
    "mouse_down",
    "mouse_up",
    "mouse_wheel",
    "text_action",
    "pixel_wait",
    "call_macro",
    "wait",
]
PlaybackState = Literal["idle", "running", "paused_focus", "paused_user"]
WaitFn = Callable[[float, threading.Event | None], bool]
MIN_PLAYBACK_CYCLE_MS = 10
MAX_SCHEDULED_EVENTS = 500_000
PROGRESS_THROTTLE_S = 0.030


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
    coord_mode: CoordMode = "absolute"
    rel_x: int | None = None
    rel_y: int | None = None
    text_action: TextAction | None = None
    pixel_wait: PixelWaitAction | None = None
    call_macro: CallMacroAction | None = None
    wait_duration_ms: int = 0
    wait_jitter_ms: int = 0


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


def _expand_sub_loops(
    items: list[ScheduledInput],
    sub_loops: list[SubLoopBlock],
) -> list[ScheduledInput]:
    """Valida sub-loops não-sobrepostos e expande repetições locais respeitando MAX_SCHEDULED_EVENTS."""
    if not sub_loops:
        if len(items) > MAX_SCHEDULED_EVENTS:
            raise ValueError(
                f"Agenda excede o limite máximo de {MAX_SCHEDULED_EVENTS} eventos."
            )
        return items

    sorted_loops = sorted(sub_loops, key=lambda sl: (sl.start_ms, sl.end_ms))
    prev_end = -1
    for sl in sorted_loops:
        if sl.end_ms <= sl.start_ms:
            raise ValueError(
                f"Sub-loop malformado: end_ms ({sl.end_ms}) <= start_ms ({sl.start_ms})."
            )
        if sl.start_ms < prev_end:
            raise ValueError(
                f"Sub-loops sobrepostos não são suportados: "
                f"[{sl.start_ms}, {sl.end_ms}) sobrepõe término {prev_end}."
            )
        prev_end = sl.end_ms

    items.sort(key=lambda entry: (entry.time_ms, entry.priority, entry.order))

    expanded: list[ScheduledInput] = []
    seq = 0
    cumulative_shift = 0
    idx = 0
    n = len(items)

    def _append_shifted(ev: ScheduledInput, time_offset: int) -> None:
        nonlocal seq
        if len(expanded) >= MAX_SCHEDULED_EVENTS:
            raise ValueError(
                f"Agenda excede o limite máximo de {MAX_SCHEDULED_EVENTS} eventos "
                f"ao expandir sub-loops."
            )
        expanded.append(replace(ev, time_ms=ev.time_ms + time_offset, order=seq))
        seq += 1

    for sl in sorted_loops:
        while idx < n and items[idx].time_ms < sl.start_ms:
            _append_shifted(items[idx], cumulative_shift)
            idx += 1

        loop_items: list[ScheduledInput] = []
        while idx < n and items[idx].time_ms < sl.end_ms:
            loop_items.append(items[idx])
            idx += 1

        duration = sl.end_ms - sl.start_ms
        if sl.repeats > 1 and loop_items:
            projected = len(expanded) + len(loop_items) * sl.repeats
            if projected > MAX_SCHEDULED_EVENTS:
                raise ValueError(
                    f"Agenda excede o limite máximo de {MAX_SCHEDULED_EVENTS} eventos "
                    f"ao expandir sub-loop ({projected} eventos projetados)."
                )
        for k in range(sl.repeats):
            offset = cumulative_shift + k * duration
            for ev in loop_items:
                _append_shifted(ev, offset)

        cumulative_shift += (sl.repeats - 1) * duration

    while idx < n:
        _append_shifted(items[idx], cumulative_shift)
        idx += 1

    expanded.sort(key=lambda entry: (entry.time_ms, entry.priority, entry.order))
    return expanded


def _slice_schedule_from_offset(
    schedule: list[ScheduledInput],
    start_offset_ms: int,
) -> list[ScheduledInput]:
    """Recorta a agenda a partir de start_offset_ms suprimindo key_up/mouse_up órfãos."""
    if start_offset_ms <= 0:
        return schedule
    seen_key_downs: dict[tuple[int, int, bool], int] = {}
    seen_mouse_downs: dict[str, int] = {}
    sliced: list[ScheduledInput] = []
    for item in schedule:
        if item.time_ms < start_offset_ms:
            continue
        if item.kind == "key_down":
            key_sig = (item.vk_code, item.scan_code, item.extended)
            seen_key_downs[key_sig] = seen_key_downs.get(key_sig, 0) + 1
            sliced.append(item)
        elif item.kind == "key_up":
            key_sig = (item.vk_code, item.scan_code, item.extended)
            count = seen_key_downs.get(key_sig, 0)
            if count <= 0:
                continue
            if count == 1:
                del seen_key_downs[key_sig]
            else:
                seen_key_downs[key_sig] = count - 1
            sliced.append(item)
        elif item.kind == "mouse_down" and item.button:
            seen_mouse_downs[item.button] = seen_mouse_downs.get(item.button, 0) + 1
            sliced.append(item)
        elif item.kind == "mouse_up" and item.button:
            count = seen_mouse_downs.get(item.button, 0)
            if count <= 0:
                continue
            if count == 1:
                del seen_mouse_downs[item.button]
            else:
                seen_mouse_downs[item.button] = count - 1
            sliced.append(item)
        else:
            sliced.append(item)
    return sliced


def _validate_start_offset_ms(start_offset_ms: int) -> int:
    if isinstance(start_offset_ms, bool) or not isinstance(start_offset_ms, int):
        raise ValueError(f"start_offset_ms inválido: {start_offset_ms!r}")
    if start_offset_ms < 0:
        raise ValueError(f"start_offset_ms deve ser >= 0: {start_offset_ms}")
    return start_offset_ms


def build_schedule(
    document: MacroDocument,
    *,
    rng: random.Random | None = None,
) -> list[ScheduledInput]:
    """Achata KeyboardAction (fundindo sobreposições da mesma tecla física), MouseEvent e WaitAction em ordem cronológica, expandindo sub-loops locais."""
    items: list[ScheduledInput] = []
    seq = 0
    hum = document.humanization
    use_hum = hum.is_active
    has_wait_jitter = any(w.jitter_ms > 0 for w in document.wait_actions)
    r = (
        rng
        if rng is not None
        else (random.Random() if (use_hum or has_wait_jitter) else None)
    )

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
                coord_mode=ev.coord_mode,
                rel_x=ev.rel_x,
                rel_y=ev.rel_y,
            )
        )
        seq += 1
        prev_mouse = (ev.timestamp_ms, ev.x, ev.y)

    for tx in sorted(document.text_actions, key=lambda item: item.timestamp_ms):
        items.append(
            ScheduledInput(
                time_ms=tx.timestamp_ms,
                priority=1,
                order=seq,
                kind="text_action",
                text_action=tx,
            )
        )
        seq += 1

    for pw in sorted(document.pixel_wait_actions, key=lambda item: item.timestamp_ms):
        items.append(
            ScheduledInput(
                time_ms=pw.timestamp_ms,
                priority=1,
                order=seq,
                kind="pixel_wait",
                pixel_wait=pw,
            )
        )
        seq += 1

    for cm in sorted(document.call_macro_actions, key=lambda item: item.timestamp_ms):
        items.append(
            ScheduledInput(
                time_ms=cm.timestamp_ms,
                priority=1,
                order=seq,
                kind="call_macro",
                call_macro=cm,
            )
        )
        seq += 1

    for w in sorted(document.wait_actions, key=lambda item: item.start_ms):
        eff_duration = w.duration_ms
        if w.jitter_ms > 0 and r is not None:
            eff_duration = max(1, w.duration_ms + r.randint(-w.jitter_ms, w.jitter_ms))
        items.append(
            ScheduledInput(
                time_ms=w.start_ms,
                priority=1,
                order=seq,
                kind="wait",
                wait_duration_ms=eff_duration,
                wait_jitter_ms=w.jitter_ms,
            )
        )
        seq += 1

    items.sort(key=lambda entry: (entry.time_ms, entry.priority, entry.order))
    return _expand_sub_loops(items, document.sub_loops)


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
        on_progress_ms: Callable[[int | None], None] | None = None,
        rng: random.Random | None = None,
        pixel_reader: PixelBackend | None = None,
        client_origin_fn: Callable[[int], tuple[int, int] | None] | None = None,
        macro_loader: Callable[[Path], MacroDocument] | None = None,
        macros_dir: Path | None = None,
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
        self._on_progress_ms = on_progress_ms
        self._rng = rng or random.Random()
        self._pixel_reader = pixel_reader
        self._client_origin_fn = client_origin_fn
        self._macro_loader = macro_loader or load_macro
        self._macros_dir = macros_dir

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._user_pause_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._run_id = 0
        self._state: PlaybackState = "idle"
        self._current_cycle = 0
        self._total_cycles = 0
        self._last_progress_emit_clock: float | None = None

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

    def _emit_progress_ms(
        self,
        run_id: int,
        progress_ms: int | None,
        *,
        force: bool = False,
    ) -> None:
        callback = self._on_progress_ms
        if callback is None:
            return
        with self._lock:
            if run_id != self._run_id:
                return
            if progress_ms is None:
                self._last_progress_emit_clock = None
            else:
                now = self._clock()
                last = self._last_progress_emit_clock
                if (
                    not force
                    and last is not None
                    and 0.0 <= (now - last) < PROGRESS_THROTTLE_S
                ):
                    return
                self._last_progress_emit_clock = now
        callback(progress_ms)

    def play(
        self,
        document: MacroDocument,
        *,
        repeat: int | None = None,
        speed: float | None = None,
        cycle_delay_ms: int | None = None,
        target_window: TargetWindowConfig | None = None,
        start_offset_ms: int = 0,
    ) -> bool:
        """Inicia a reprodução da macro em thread dedicada sem bloquear a UI."""
        offset_ms = _validate_start_offset_ms(start_offset_ms)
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
        has_wait_jitter = any(w.jitter_ms > 0 for w in doc_copy.wait_actions)
        is_dynamic = doc_copy.humanization.is_active or has_wait_jitter
        if is_dynamic:
            schedule: list[ScheduledInput] = []
        else:
            schedule = _slice_schedule_from_offset(build_schedule(doc_copy), offset_ms)
            if not schedule:
                return False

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
            self._last_progress_emit_clock = None
            self._state = "running"

        if self._on_state_changed is not None:
            self._on_state_changed("running")

        self._thread = threading.Thread(
            target=self._run_worker,
            args=(
                run_id,
                stop_event,
                schedule,
                cycles,
                rate,
                delay_ms,
                target,
                doc_copy,
                offset_ms,
            ),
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
        start_offset_ms: int = 0,
    ) -> None:
        """Executa a reprodução de forma síncrona (ideal para testes unitários)."""
        offset_ms = _validate_start_offset_ms(start_offset_ms)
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
        has_wait_jitter = any(w.jitter_ms > 0 for w in doc_copy.wait_actions)
        is_dynamic = doc_copy.humanization.is_active or has_wait_jitter
        if is_dynamic:
            schedule: list[ScheduledInput] = []
        else:
            schedule = _slice_schedule_from_offset(build_schedule(doc_copy), offset_ms)
            if not schedule:
                return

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
            self._last_progress_emit_clock = None
            self._state = "running"

        if self._on_state_changed is not None:
            self._on_state_changed("running")

        self._run_worker(
            run_id,
            stop_event,
            schedule,
            cycles,
            rate,
            delay_ms,
            target,
            doc_copy,
            offset_ms,
        )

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

    def _resolve_mouse_coords(
        self,
        item: ScheduledInput,
        target_window: TargetWindowConfig,
        hum: HumanizationConfig | None,
    ) -> tuple[int, int]:
        fx = item.x
        fy = item.y
        if (
            item.coord_mode == "window_relative"
            and item.rel_x is not None
            and item.rel_y is not None
            and target_window.hwnd > 0
            and self._client_origin_fn is not None
        ):
            origin = self._client_origin_fn(target_window.hwnd)
            if origin is not None:
                fx = int(origin[0]) + int(item.rel_x)
                fy = int(origin[1]) + int(item.rel_y)

        if hum is not None and hum.mouse_position_jitter_px > 0:
            jitter = hum.mouse_position_jitter_px
            sigma = jitter / 3.0
            dx = int(round(max(-jitter, min(jitter, self._rng.gauss(0.0, sigma)))))
            dy = int(round(max(-jitter, min(jitter, self._rng.gauss(0.0, sigma)))))
            fx = max(MIN_COORD, min(MAX_COORD, fx + dx))
            fy = max(MIN_COORD, min(MAX_COORD, fy + dy))

        return fx, fy

    def _execute_text_action(
        self,
        tx: TextAction,
        run_id: int,
        stop_event: threading.Event,
        target_window: TargetWindowConfig,
        active_keys: list[tuple[int, int, bool]],
        active_mouse_buttons: set[str],
        last_mouse_pos: list[tuple[int, int] | None],
    ) -> bool:
        type_fn = getattr(self._input, "type_unicode_char", None)
        text = tx.text
        for idx, ch in enumerate(text):
            ok, _ = self._wait_for_focus(
                run_id,
                stop_event,
                target_window,
                active_keys,
                active_mouse_buttons,
                last_mouse_pos,
            )
            if not ok or stop_event.is_set():
                return False
            if callable(type_fn):
                type_fn(ch)
            if idx + 1 < len(text):
                delay_ms = tx.char_delay_ms
                if tx.char_jitter_ms > 0:
                    j = tx.char_jitter_ms
                    delay_ms = max(0, delay_ms + self._rng.randint(-j, j))
                if delay_ms > 0:
                    ok, _ = self._wait_until_with_focus(
                        run_id,
                        stop_event,
                        self._clock() + (delay_ms / 1000.0),
                        target_window,
                        active_keys,
                        active_mouse_buttons,
                        last_mouse_pos,
                    )
                    if not ok or stop_event.is_set():
                        return False

        if tx.press_enter_after:
            ok, _ = self._wait_for_focus(
                run_id,
                stop_event,
                target_window,
                active_keys,
                active_mouse_buttons,
                last_mouse_pos,
            )
            if not ok or stop_event.is_set():
                return False
            enter_sig = (0x0D, 0x1C, False)
            self._input.key_down(*enter_sig)
            if enter_sig not in active_keys:
                active_keys.append(enter_sig)
            self._input.key_up(*enter_sig)
            if enter_sig in active_keys:
                active_keys.remove(enter_sig)
        return True

    def _execute_schedule_cycles(
        self,
        run_id: int,
        stop_event: threading.Event,
        schedule: list[ScheduledInput],
        total_cycles: int,
        speed: float,
        cycle_delay_ms: int,
        target_window: TargetWindowConfig,
        document_snapshot: MacroDocument | None,
        active_keys: list[tuple[int, int, bool]],
        active_mouse_buttons: set[str],
        last_mouse_pos: list[tuple[int, int] | None],
        *,
        is_root: bool,
        base_dir: Path | None,
        call_stack: set[Path],
        start_offset_ms: int = 0,
    ) -> bool:
        hum = document_snapshot.humanization if document_snapshot is not None else None
        use_hum = bool(hum is not None and hum.is_active)
        has_wait_jitter = bool(
            document_snapshot is not None
            and any(w.jitter_ms > 0 for w in document_snapshot.wait_actions)
        )
        effective_offset_ms = start_offset_ms if is_root else 0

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
                return False

            cycle += 1
            if is_root:
                with self._lock:
                    self._current_cycle = cycle
                self._emit_progress_ms(run_id, effective_offset_ms, force=True)
            cycle_start = self._clock()

            if (use_hum or has_wait_jitter) and document_snapshot is not None:
                cycle_schedule = _slice_schedule_from_offset(
                    build_schedule(document_snapshot, rng=self._rng),
                    effective_offset_ms,
                )
                if use_hum and hum is not None and hum.speed_variance_pct > 0.0:
                    frac = hum.speed_variance_pct / 100.0
                    eff_speed = _sanitize_speed(
                        speed * (1.0 + self._rng.uniform(-frac, frac))
                    )
                else:
                    eff_speed = speed
            else:
                cycle_schedule = schedule
                eff_speed = speed

            skip_next_action = False
            for idx, item in enumerate(cycle_schedule):
                if skip_next_action:
                    skip_next_action = False
                    continue

                rel_ms = max(0, item.time_ms - effective_offset_ms)
                desired_time = cycle_start + ((rel_ms / 1000.0) / eff_speed)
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
                    return False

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
                    return False

                if is_root:
                    self._emit_progress_ms(run_id, item.time_ms)

                if item.kind == "wait":
                    dur_ms = max(0, item.wait_duration_ms)
                    if dur_ms > 0:
                        wait_duration_s = (dur_ms / 1000.0) / eff_speed
                        wait_start = self._clock()
                        ok, paused_s = self._wait_until_with_focus(
                            run_id,
                            stop_event,
                            wait_start + wait_duration_s,
                            target_window,
                            active_keys,
                            active_mouse_buttons,
                            last_mouse_pos,
                        )
                        elapsed = max(0.0, self._clock() - wait_start)
                        if self._custom_wait_fn and elapsed == 0.0:
                            cycle_start += max(paused_s, wait_duration_s)
                        else:
                            cycle_start += max(paused_s, elapsed)
                        if not ok or stop_event.is_set():
                            return False
                        if is_root:
                            self._emit_progress_ms(run_id, item.time_ms + dur_ms)
                elif item.kind == "text_action" and item.text_action is not None:
                    action_start = self._clock()
                    ok = self._execute_text_action(
                        item.text_action,
                        run_id,
                        stop_event,
                        target_window,
                        active_keys,
                        active_mouse_buttons,
                        last_mouse_pos,
                    )
                    cycle_start += max(0.0, self._clock() - action_start)
                    if not ok or stop_event.is_set():
                        return False
                elif item.kind == "pixel_wait" and item.pixel_wait is not None:
                    pw = item.pixel_wait
                    wait_start = self._clock()
                    if self._pixel_reader is None:
                        result = "error"
                    else:
                        result = wait_for_pixel(
                            pw.condition,
                            timeout_ms=pw.timeout_ms,
                            poll_interval_ms=pw.poll_interval_ms,
                            pixel_reader=self._pixel_reader,
                            target_window=target_window,
                            client_origin_fn=self._client_origin_fn,
                            stop_event=stop_event,
                            clock=self._clock,
                            wait_fn=self._wait_fn,
                        )
                    cycle_start += max(0.0, self._clock() - wait_start)
                    if result == "stopped" or stop_event.is_set():
                        return False
                    if result in ("timeout", "error"):
                        if pw.on_timeout == "stop":
                            return False
                        if pw.on_timeout == "skip":
                            skip_next_action = True
                elif item.kind == "call_macro" and item.call_macro is not None:
                    cm = item.call_macro
                    call_start = self._clock()
                    ok = self._execute_call_macro(
                        cm,
                        run_id,
                        stop_event,
                        eff_speed,
                        target_window,
                        active_keys,
                        active_mouse_buttons,
                        last_mouse_pos,
                        base_dir=base_dir,
                        call_stack=call_stack,
                    )
                    cycle_start += max(0.0, self._clock() - call_start)
                    if not ok or stop_event.is_set():
                        return False
                else:
                    self._dispatch(
                        item,
                        active_keys,
                        active_mouse_buttons,
                        last_mouse_pos,
                        target_window=target_window,
                        hum=hum if use_hum else None,
                    )

                if (
                    idx + 1 < len(cycle_schedule)
                    and use_hum
                    and hum is not None
                    and hum.action_pause_max_ms > 0
                ):
                    pause_ms = self._rng.randint(
                        hum.action_pause_min_ms, hum.action_pause_max_ms
                    )
                    if pause_ms > 0:
                        pause_start = self._clock()
                        ok, _ = self._wait_until_with_focus(
                            run_id,
                            stop_event,
                            pause_start + (pause_ms / 1000.0),
                            target_window,
                            active_keys,
                            active_mouse_buttons,
                            last_mouse_pos,
                        )
                        elapsed = self._clock() - pause_start
                        cycle_start += elapsed if elapsed > 0.0 else (pause_ms / 1000.0)
                        if not ok or stop_event.is_set():
                            return False

            if is_root:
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
                        return False
        return True

    def _execute_call_macro(
        self,
        action: CallMacroAction,
        run_id: int,
        stop_event: threading.Event,
        parent_speed: float,
        target_window: TargetWindowConfig,
        active_keys: list[tuple[int, int, bool]],
        active_mouse_buttons: set[str],
        last_mouse_pos: list[tuple[int, int] | None],
        *,
        base_dir: Path | None,
        call_stack: set[Path],
    ) -> bool:
        if len(call_stack) >= MAX_CALL_DEPTH:
            logger.warning(
                "Profundidade máxima (%d) atingida ao chamar '%s'; chamada ignorada.",
                MAX_CALL_DEPTH,
                action.macro_path,
            )
            return True
        try:
            resolved = resolve_call_macro_path(
                action.macro_path,
                base_dir=base_dir,
                macros_dir=self._macros_dir,
            )
        except ValueError as exc:
            logger.warning("Caminho inválido em call_macro '%s': %s", action.macro_path, exc)
            return True

        if resolved in call_stack:
            logger.warning(
                "Ciclo detectado em call_macro para '%s'; chamada ignorada.",
                resolved,
            )
            return True

        try:
            sub_doc = self._macro_loader(resolved)
        except Exception as exc:
            logger.warning("Falha ao carregar call_macro '%s': %s", resolved, exc)
            return True

        if sub_doc.is_empty:
            return True

        sub_has_wait_jitter = any(w.jitter_ms > 0 for w in sub_doc.wait_actions)
        sub_schedule = (
            build_schedule(sub_doc)
            if not sub_doc.humanization.is_active and not sub_has_wait_jitter
            else []
        )
        sub_speed = _sanitize_speed(parent_speed * action.speed)
        call_stack.add(resolved)
        try:
            return self._execute_schedule_cycles(
                run_id,
                stop_event,
                sub_schedule,
                action.repeat,
                sub_speed,
                sub_doc.cycle_delay_ms,
                target_window,
                sub_doc,
                active_keys,
                active_mouse_buttons,
                last_mouse_pos,
                is_root=False,
                base_dir=resolved.parent,
                call_stack=call_stack,
            )
        finally:
            call_stack.discard(resolved)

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
        start_offset_ms: int = 0,
    ) -> None:
        active_keys: list[tuple[int, int, bool]] = []
        active_mouse_buttons: set[str] = set()
        last_mouse_pos: list[tuple[int, int] | None] = [None]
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
                self._execute_schedule_cycles(
                    run_id,
                    stop_event,
                    schedule,
                    total_cycles,
                    speed,
                    cycle_delay_ms,
                    target_window,
                    document_snapshot,
                    active_keys,
                    active_mouse_buttons,
                    last_mouse_pos,
                    is_root=True,
                    base_dir=None,
                    call_stack=set(),
                    start_offset_ms=start_offset_ms,
                )
        finally:
            self._safety_release(active_keys, active_mouse_buttons)
            self._emit_progress_ms(run_id, None, force=True)
            self._emit_state(run_id, "idle")

    def _dispatch(
        self,
        item: ScheduledInput,
        active_keys: list[tuple[int, int, bool]],
        active_mouse_buttons: set[str],
        last_mouse_pos: list[tuple[int, int] | None] | None = None,
        *,
        target_window: TargetWindowConfig | None = None,
        hum: HumanizationConfig | None = None,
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
            fx, fy = self._resolve_mouse_coords(
                item, target_window or TargetWindowConfig(), hum
            )
            if self._on_app_mouse_move is not None:
                self._on_app_mouse_move(fx, fy)
            if last_mouse_pos is not None:
                last_mouse_pos[0] = (fx, fy)
            self._input.mouse_move(fx, fy)
        elif item.kind == "mouse_down" and item.button:
            fx, fy = self._resolve_mouse_coords(
                item, target_window or TargetWindowConfig(), hum
            )
            if self._on_app_mouse_move is not None:
                self._on_app_mouse_move(fx, fy)
            if last_mouse_pos is not None:
                last_mouse_pos[0] = (fx, fy)
            self._input.mouse_down(item.button, fx, fy)
            active_mouse_buttons.add(item.button)
        elif item.kind == "mouse_up" and item.button:
            fx, fy = self._resolve_mouse_coords(
                item, target_window or TargetWindowConfig(), hum
            )
            if self._on_app_mouse_move is not None:
                self._on_app_mouse_move(fx, fy)
            if last_mouse_pos is not None:
                last_mouse_pos[0] = (fx, fy)
            self._input.mouse_up(item.button, fx, fy)
            active_mouse_buttons.discard(item.button)
        elif item.kind == "mouse_wheel":
            fx, fy = self._resolve_mouse_coords(
                item, target_window or TargetWindowConfig(), hum
            )
            if self._on_app_mouse_move is not None:
                self._on_app_mouse_move(fx, fy)
            if last_mouse_pos is not None:
                last_mouse_pos[0] = (fx, fy)
            self._input.mouse_wheel(item.wheel_delta, fx, fy)
