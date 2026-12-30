"""Motor de espera e correspondência de cor de pixel (Pixel Trigger / Wait-for-Pixel)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Literal

from macker.models import PixelCondition, PixelMatchMode, TargetWindowConfig, hex_to_rgb
from macker.native.high_res_timer import wait_until
from macker.native.win32_pixel import PixelBackend

PixelWaitResult = Literal["matched", "timeout", "stopped", "error"]
WaitFn = Callable[[float, threading.Event | None], bool]


def color_distance_rgb(
    c1: tuple[int, int, int],
    c2: tuple[int, int, int],
) -> int:
    """Calcula a distância máxima por canal (Chebyshev) entre duas cores RGB."""
    return max(abs(c1[0] - c2[0]), abs(c1[1] - c2[1]), abs(c1[2] - c2[2]))


def pixel_matches(
    actual_rgb: tuple[int, int, int],
    target_rgb: tuple[int, int, int],
    tolerance: int = 0,
    match_mode: PixelMatchMode = "equal",
) -> bool:
    """Retorna True se ``actual_rgb`` satisfizer ``target_rgb`` dentro da tolerância."""
    tol = max(0, min(255, int(tolerance)))
    within = color_distance_rgb(actual_rgb, target_rgb) <= tol
    if match_mode == "not_equal":
        return not within
    return within


def resolve_pixel_coords(
    condition: PixelCondition,
    target_window: TargetWindowConfig | None = None,
    client_origin_fn: Callable[[int], tuple[int, int] | None] | None = None,
) -> tuple[int, int]:
    """Resolve coordenadas absolutas de tela para uma condição de pixel."""
    if (
        condition.coord_mode == "window_relative"
        and condition.rel_x is not None
        and condition.rel_y is not None
        and target_window is not None
        and target_window.hwnd > 0
        and client_origin_fn is not None
    ):
        origin = client_origin_fn(target_window.hwnd)
        if origin is not None:
            return (
                int(origin[0]) + int(condition.rel_x),
                int(origin[1]) + int(condition.rel_y),
            )
    return (int(condition.x), int(condition.y))


def wait_for_pixel(
    condition: PixelCondition,
    *,
    timeout_ms: int = 5000,
    poll_interval_ms: int = 50,
    pixel_reader: PixelBackend,
    target_window: TargetWindowConfig | None = None,
    client_origin_fn: Callable[[int], tuple[int, int] | None] | None = None,
    stop_event: threading.Event | None = None,
    clock: Callable[[], float] = time.monotonic,
    wait_fn: WaitFn | None = None,
) -> PixelWaitResult:
    """Aguarda cooperativamente até que um pixel satisfaça ``condition``.

    - ``stop_event.is_set()`` retorna ``"stopped"`` imediatamente sem bloquear.
    - Se ``pixel_reader.get_pixel_rgb(x, y)`` retornar ``None``, continua tentando até o timeout.
    - Se ``pixel_reader.get_pixel_rgb(x, y)`` lançar exceção, retorna ``"error"``.
    - Se ``timeout_ms == 0``, faz 1 leitura imediata e retorna ``"matched"``/``"timeout"``/``"error"``.
    - Suporta relógios reais e fakes constantes (desconta ``chunk_s`` se ``elapsed <= 0.0``).
    """
    if stop_event is not None and stop_event.is_set():
        return "stopped"

    target_rgb = hex_to_rgb(condition.color_hex)
    remaining_s = max(0, int(timeout_ms)) / 1000.0
    poll_s = max(10, int(poll_interval_ms)) / 1000.0
    wait = wait_fn or (
        lambda target_time, ev: wait_until(
            target_time, stop_event=ev, clock=clock, spin_window_s=0.0
        )
    )

    while True:
        if stop_event is not None and stop_event.is_set():
            return "stopped"

        x, y = resolve_pixel_coords(condition, target_window, client_origin_fn)
        try:
            actual_rgb = pixel_reader.get_pixel_rgb(x, y)
        except Exception:
            return "error"

        if actual_rgb is not None and pixel_matches(
            actual_rgb,
            target_rgb,
            tolerance=condition.tolerance,
            match_mode=condition.match_mode,
        ):
            return "matched"

        if remaining_s <= 0.0:
            return "timeout"

        now = clock()
        chunk_s = min(poll_s, remaining_s)
        if not wait(now + chunk_s, stop_event):
            return "stopped"
        if stop_event is not None and stop_event.is_set():
            return "stopped"

        elapsed = clock() - now
        remaining_s -= elapsed if elapsed > 0.0 else chunk_s
