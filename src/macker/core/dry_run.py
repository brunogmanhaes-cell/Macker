"""Backend de simulacao passiva (Dry-Run) para testes e pre-visualizacao segura."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

DryRunEventKind = Literal[
    "key_down",
    "key_up",
    "mouse_move",
    "mouse_down",
    "mouse_up",
    "mouse_click",
    "mouse_wheel",
]

_DEFAULT_METRICS: tuple[int, int, int, int] = (0, 0, 1920, 1080)


@dataclass(frozen=True, slots=True)
class DryRunEvent:
    """Registro imutavel de um evento virtual emitido pelo DryRunInputBackend."""

    timestamp_s: float
    kind: DryRunEventKind
    x: int
    y: int
    button: str | None = None
    vk_code: int = 0
    scan_code: int = 0
    extended: bool = False
    wheel_delta: int = 0
    text_char: str = ""


class DryRunInputBackend:
    """Implementa o protocolo InputBackend em memoria, sem efeitos colaterais no SO."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_events: int = 512,
        metrics_provider: Callable[[], tuple[int, int, int, int]] | None = None,
        initial_pos: tuple[int, int] = (0, 0),
    ) -> None:
        self._clock = clock
        self._metrics_provider = metrics_provider
        self._lock = threading.Lock()
        self._events: deque[DryRunEvent] = deque(maxlen=max(1, int(max_events)))
        self._cursor_x = int(initial_pos[0])
        self._cursor_y = int(initial_pos[1])
        self._held_keys: set[tuple[int, int, bool]] = set()
        self._held_buttons: set[str] = set()
        self._emitted_count = 0

    @property
    def cursor_x(self) -> int:
        with self._lock:
            return self._cursor_x

    @property
    def cursor_y(self) -> int:
        with self._lock:
            return self._cursor_y

    @property
    def cursor_pos(self) -> tuple[int, int]:
        with self._lock:
            return (self._cursor_x, self._cursor_y)

    @property
    def held_keys(self) -> frozenset[tuple[int, int, bool]]:
        with self._lock:
            return frozenset(self._held_keys)

    @property
    def held_buttons(self) -> frozenset[str]:
        with self._lock:
            return frozenset(self._held_buttons)

    @property
    def emitted_count(self) -> int:
        with self._lock:
            return self._emitted_count

    def _append_locked(self, event: DryRunEvent) -> None:
        self._events.append(event)
        self._emitted_count += 1

    def _update_cursor_locked(self, x: int | None, y: int | None) -> tuple[int, int]:
        if x is not None and y is not None:
            self._cursor_x = int(x)
            self._cursor_y = int(y)
        return (self._cursor_x, self._cursor_y)

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        vk = int(vk_code)
        sc = int(scan_code)
        ext = bool(extended)
        with self._lock:
            self._held_keys.add((vk, sc, ext))
            self._append_locked(
                DryRunEvent(
                    timestamp_s=float(self._clock()),
                    kind="key_down",
                    x=self._cursor_x,
                    y=self._cursor_y,
                    vk_code=vk,
                    scan_code=sc,
                    extended=ext,
                )
            )

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        vk = int(vk_code)
        sc = int(scan_code)
        ext = bool(extended)
        with self._lock:
            self._held_keys.discard((vk, sc, ext))
            self._append_locked(
                DryRunEvent(
                    timestamp_s=float(self._clock()),
                    kind="key_up",
                    x=self._cursor_x,
                    y=self._cursor_y,
                    vk_code=vk,
                    scan_code=sc,
                    extended=ext,
                )
            )

    def type_unicode_char(self, ch: str) -> None:
        """Emite par virtual key_down/key_up com text_char sem alterar held_keys."""
        text = str(ch)
        if not text:
            return
        with self._lock:
            ts = float(self._clock())
            x = self._cursor_x
            y = self._cursor_y
            self._append_locked(
                DryRunEvent(
                    timestamp_s=ts,
                    kind="key_down",
                    x=x,
                    y=y,
                    text_char=text,
                )
            )
            self._append_locked(
                DryRunEvent(
                    timestamp_s=ts,
                    kind="key_up",
                    x=x,
                    y=y,
                    text_char=text,
                )
            )

    def mouse_move(self, x: int, y: int) -> None:
        with self._lock:
            self._cursor_x = int(x)
            self._cursor_y = int(y)
            self._append_locked(
                DryRunEvent(
                    timestamp_s=float(self._clock()),
                    kind="mouse_move",
                    x=self._cursor_x,
                    y=self._cursor_y,
                )
            )

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        btn = str(button).strip().lower()
        with self._lock:
            cx, cy = self._update_cursor_locked(x, y)
            self._held_buttons.add(btn)
            self._append_locked(
                DryRunEvent(
                    timestamp_s=float(self._clock()),
                    kind="mouse_down",
                    x=cx,
                    y=cy,
                    button=btn,
                )
            )

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        btn = str(button).strip().lower()
        with self._lock:
            cx, cy = self._update_cursor_locked(x, y)
            self._held_buttons.discard(btn)
            self._append_locked(
                DryRunEvent(
                    timestamp_s=float(self._clock()),
                    kind="mouse_up",
                    x=cx,
                    y=cy,
                    button=btn,
                )
            )

    def mouse_click(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        btn = str(button).strip().lower()
        with self._lock:
            cx, cy = self._update_cursor_locked(x, y)
            self._append_locked(
                DryRunEvent(
                    timestamp_s=float(self._clock()),
                    kind="mouse_click",
                    x=cx,
                    y=cy,
                    button=btn,
                )
            )

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None:
        wheel = int(delta)
        with self._lock:
            cx, cy = self._update_cursor_locked(x, y)
            self._append_locked(
                DryRunEvent(
                    timestamp_s=float(self._clock()),
                    kind="mouse_wheel",
                    x=cx,
                    y=cy,
                    wheel_delta=wheel,
                )
            )

    def refresh_virtual_desktop_metrics(self) -> tuple[int, int, int, int]:
        if self._metrics_provider is not None:
            left, top, width, height = self._metrics_provider()
            return (int(left), int(top), int(width), int(height))
        return _DEFAULT_METRICS

    def drain_events(self) -> list[DryRunEvent]:
        """Retorna e limpa os eventos atualmente armazenados no buffer."""
        with self._lock:
            drained = list(self._events)
            self._events.clear()
            return drained

    def reset(self, initial_pos: tuple[int, int] = (0, 0)) -> None:
        """Reinicia historico, teclas/botoes pressionados e posicao virtual do cursor."""
        with self._lock:
            self._events.clear()
            self._held_keys.clear()
            self._held_buttons.clear()
            self._cursor_x = int(initial_pos[0])
            self._cursor_y = int(initial_pos[1])
            self._emitted_count = 0
