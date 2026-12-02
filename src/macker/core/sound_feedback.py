"""Feedback sonoro curto e opcional em thread daemon (não bloqueia UI nem hooks)."""

from __future__ import annotations

import contextlib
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


def _emit_beep(freq: int, duration_ms: int) -> None:
    with contextlib.suppress(Exception):
        import winsound

        winsound.Beep(freq, duration_ms)


def play_feedback_tone(event: SoundEvent, *, enabled: bool = True) -> None:
    """Toca um beep discreto fora da thread principal quando `enabled=True`."""
    if not enabled:
        return
    tone = _TONE_TABLE.get(event)
    if tone is None:
        return
    freq, duration_ms = tone
    threading.Thread(
        target=_emit_beep,
        args=(freq, duration_ms),
        name="MackerSoundFeedback",
        daemon=True,
    ).start()
