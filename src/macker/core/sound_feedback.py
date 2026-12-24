"""Feedback sonoro curto e opcional via worker único limitado (não bloqueia UI nem hooks)."""

from __future__ import annotations

import contextlib
import queue
import threading
from typing import Literal

SoundEvent = Literal[
    "record_start",
    "record_stop",
    "play_start",
    "play_stop",
    "pause_focus",
]

_TONE_TABLE: dict[SoundEvent, tuple[int, int]] = {
    "record_start": (880, 65),
    "record_stop": (620, 65),
    "play_start": (784, 55),
    "play_stop": (523, 55),
    "pause_focus": (440, 80),
}

_sound_queue: queue.Queue[tuple[int, int]] = queue.Queue(maxsize=2)
_worker_lock = threading.Lock()
_worker_thread: threading.Thread | None = None


def _emit_beep(freq: int, duration_ms: int) -> None:
    with contextlib.suppress(Exception):
        import winsound

        winsound.Beep(freq, duration_ms)


def _sound_worker_loop() -> None:
    while True:
        freq, duration_ms = _sound_queue.get()
        try:
            _emit_beep(freq, duration_ms)
        finally:
            _sound_queue.task_done()


def _ensure_worker_started() -> None:
    global _worker_thread
    with _worker_lock:
        if _worker_thread is not None and _worker_thread.is_alive():
            return
        _worker_thread = threading.Thread(
            target=_sound_worker_loop,
            name="MackerSoundFeedbackWorker",
            daemon=True,
        )
        _worker_thread.start()


def play_feedback_tone(event: SoundEvent, *, enabled: bool = True) -> None:
    """Enfileira um beep discreto para o worker único quando `enabled=True`."""
    if not enabled:
        return
    tone = _TONE_TABLE.get(event)
    if tone is None:
        return

    _ensure_worker_started()
    try:
        _sound_queue.put_nowait(tone)
    except queue.Full:
        with contextlib.suppress(queue.Empty):
            _sound_queue.get_nowait()
            _sound_queue.task_done()
        with contextlib.suppress(queue.Full):
            _sound_queue.put_nowait(tone)
