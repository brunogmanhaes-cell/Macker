"""Compactação iterativa Ramer-Douglas-Peucker (RDP) para movimentos de mouse (zero deps externas)."""

from __future__ import annotations

import math
from collections.abc import Sequence

from macker.models import MouseEvent


def _validate_epsilon(epsilon_px: float) -> float:
    if isinstance(epsilon_px, bool):
        raise ValueError(f"epsilon_px inválido: {epsilon_px!r}")
    val = float(epsilon_px)
    if not math.isfinite(val) or val < 0.0:
        raise ValueError(f"epsilon_px deve ser finito e >= 0: {epsilon_px!r}")
    return val


def _point_segment_distance(
    px: int, py: int, x1: int, y1: int, x2: int, y2: int
) -> float:
    """Distância perpendicular de P ao segmento AB com fallback Euclidiano se A == B."""
    dx = x2 - x1
    dy = y2 - y1
    if dx == 0 and dy == 0:
        return math.hypot(px - x1, py - y1)
    seg_len_sq = dx * dx + dy * dy
    t = ((px - x1) * dx + (py - y1) * dy) / seg_len_sq
    if t <= 0.0:
        return math.hypot(px - x1, py - y1)
    if t >= 1.0:
        return math.hypot(px - x2, py - y2)
    proj_x = x1 + t * dx
    proj_y = y1 + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def rdp_simplify_indices(
    points: Sequence[tuple[int, int]],
    epsilon_px: float,
) -> list[int]:
    """Implementação iterativa do algoritmo RDP retornando índices mantidos ordenados."""
    eps = _validate_epsilon(epsilon_px)
    n = len(points)
    if n <= 2:
        return list(range(n))

    keep = bytearray(n)
    keep[0] = 1
    keep[n - 1] = 1
    stack: list[tuple[int, int]] = [(0, n - 1)]

    while stack:
        start_idx, end_idx = stack.pop()
        if end_idx - start_idx <= 1:
            continue
        x1, y1 = points[start_idx]
        x2, y2 = points[end_idx]
        dx = x2 - x1
        dy = y2 - y1

        max_dist = -1.0
        split_idx = -1

        if dx == 0 and dy == 0:
            for i in range(start_idx + 1, end_idx):
                px, py = points[i]
                dist = math.hypot(px - x1, py - y1)
                if dist > max_dist:
                    max_dist = dist
                    split_idx = i
        else:
            seg_len_sq = float(dx * dx + dy * dy)
            for i in range(start_idx + 1, end_idx):
                px, py = points[i]
                t = ((px - x1) * dx + (py - y1) * dy) / seg_len_sq
                if t <= 0.0:
                    dist = math.hypot(px - x1, py - y1)
                elif t >= 1.0:
                    dist = math.hypot(px - x2, py - y2)
                else:
                    dist = math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))
                if dist > max_dist:
                    max_dist = dist
                    split_idx = i

        if max_dist > eps and split_idx != -1:
            keep[split_idx] = 1
            stack.append((start_idx, split_idx))
            stack.append((split_idx, end_idx))

    return [i for i in range(n) if keep[i]]


def preview_simplify_mouse_movement(
    mouse_events: Sequence[MouseEvent],
    epsilon_px: float = 2.0,
) -> tuple[list[MouseEvent], int, int]:
    """Simplifica trechos contíguos de `move` preservando 100% de down/up/wheel e pontas."""
    eps = _validate_epsilon(epsilon_px)
    simplified: list[MouseEvent] = []
    before_moves = 0
    after_moves = 0
    run: list[MouseEvent] = []

    def _flush_run() -> None:
        nonlocal before_moves, after_moves
        if not run:
            return
        before_moves += len(run)
        if len(run) <= 2:
            for ev in run:
                simplified.append(MouseEvent.from_dict(ev.to_dict()))
            after_moves += len(run)
        else:
            kept_indices = rdp_simplify_indices([(e.x, e.y) for e in run], eps)
            for idx in kept_indices:
                simplified.append(MouseEvent.from_dict(run[idx].to_dict()))
            after_moves += len(kept_indices)
        run.clear()

    for ev in mouse_events:
        if ev.event_type == "move":
            run.append(ev)
        else:
            _flush_run()
            simplified.append(MouseEvent.from_dict(ev.to_dict()))
    _flush_run()

    return simplified, before_moves, after_moves
