"""Testes v3.6.0 (Features 2.4 & 2.6): digitação Unicode e humanização espacial/pausas."""

from __future__ import annotations

import random
import threading
from pathlib import Path

import pytest

from macker.core.player import MacroPlayerService
from macker.core.storage import load_macro
from macker.models import (
    HumanizationConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    TextAction,
)
from macker.native.win32_input import Win32InputSimulator
from macker.native.win32_types import (
    INPUT,
    INPUT_KEYBOARD,
    KEYEVENTF_KEYUP,
    KEYEVENTF_UNICODE,
    MACKER_EXTRA_INFO,
)


class _RecordingUnicodeBackend:
    def __init__(self) -> None:
        self.events: list[tuple[str, tuple[object, ...]]] = []

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.events.append(("key_down", (vk_code, scan_code, extended)))

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.events.append(("key_up", (vk_code, scan_code, extended)))

    def type_unicode_char(self, char: str) -> None:
        self.events.append(("unicode", (char,)))

    def mouse_move(self, x: int, y: int) -> None:
        self.events.append(("mouse_move", (x, y)))

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.events.append(("mouse_down", (button, x, y)))

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.events.append(("mouse_up", (button, x, y)))

    def mouse_click(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.events.append(("mouse_click", (button, x, y)))

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None:
        self.events.append(("mouse_wheel", (delta, x, y)))

    def refresh_virtual_desktop_metrics(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)


def _capture_simulator(monkeypatch: pytest.MonkeyPatch) -> tuple[Win32InputSimulator, list[list[INPUT]]]:
    batches: list[list[INPUT]] = []
    sim = Win32InputSimulator()

    monkeypatch.setattr(sim, "_dispatch_send", lambda inp: batches.append([inp]))
    monkeypatch.setattr(sim, "_dispatch_send_batch", lambda inps: batches.append(list(inps)))
    return sim, batches


def _expected_utf16_units(char: str) -> list[int]:
    raw = char.encode("utf-16-le")
    return [int.from_bytes(raw[i : i + 2], "little") for i in range(0, len(raw), 2)]


def test_unicode_input_ascii_accents_emoji_and_newline(monkeypatch: pytest.MonkeyPatch) -> None:
    sim, batches = _capture_simulator(monkeypatch)

    # ASCII, acentos PT-BR e emoji UTF-16 surrogate pair
    text = "Açãé😀\n!"
    sim.type_unicode_text(text)

    expected_chars = ["A", "ç", "ã", "é", "😀", "\n", "!"]
    assert len(batches) == len(expected_chars)

    for ch, batch in zip(expected_chars, batches, strict=True):
        if ch == "\n":
            assert len(batch) == 2
            down, up = batch
            assert down.type == INPUT_KEYBOARD
            assert up.type == INPUT_KEYBOARD
            assert down.union.ki.dwExtraInfo == MACKER_EXTRA_INFO
            assert up.union.ki.dwExtraInfo == MACKER_EXTRA_INFO
            # Return VK 0x0D (pode ser enviado via scancode ou VK)
            assert (down.union.ki.wVk == 0x0D) or (down.union.ki.wScan > 0)
            assert up.union.ki.dwFlags & KEYEVENTF_KEYUP
            continue

        units = _expected_utf16_units(ch)
        if ch == "😀":
            assert len(units) == 2
        assert len(batch) == 2 * len(units)
        for i, unit in enumerate(units):
            down = batch[2 * i]
            up = batch[2 * i + 1]
            assert down.type == INPUT_KEYBOARD
            assert down.union.ki.wVk == 0
            assert down.union.ki.wScan == unit
            assert down.union.ki.dwFlags == KEYEVENTF_UNICODE
            assert down.union.ki.dwExtraInfo == MACKER_EXTRA_INFO
            assert up.type == INPUT_KEYBOARD
            assert up.union.ki.wVk == 0
            assert up.union.ki.wScan == unit
            assert up.union.ki.dwFlags == (KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
            assert up.union.ki.dwExtraInfo == MACKER_EXTRA_INFO

    # \r\n normaliza para um único Return; string vazia é no-op
    batches.clear()
    sim.type_unicode_text("")
    assert batches == []
    sim.type_unicode_text("x\r\ny")
    assert len(batches) == 3

    # use_return_for_newline=False envia '\n' como KEYEVENTF_UNICODE (0x000A)
    batches.clear()
    sim.type_unicode_char("\n", use_return_for_newline=False)
    assert len(batches) == 1
    assert batches[0][0].union.ki.dwFlags == KEYEVENTF_UNICODE
    assert batches[0][0].union.ki.wScan == ord("\n")


def test_load_macro_accepts_text_actions_only_and_rejects_unrelated_dicts(
    tmp_path: Path,
) -> None:
    text_only_path = tmp_path / "text_only.macker.json"
    text_only_path.write_text(
        '{"name": "Greeting", "text_actions": [{"text": "Olá 😀", "timestamp_ms": 100, "char_delay_ms": 10, "press_enter_after": true}]}',
        encoding="utf-8",
    )
    loaded = load_macro(text_only_path)
    assert loaded.name == "Greeting"
    assert not loaded.is_empty
    assert len(loaded.text_actions) == 1
    assert loaded.text_actions[0].text == "Olá 😀"
    assert loaded.text_actions[0].press_enter_after is True

    # Dicionário sem nenhuma seção de ações reconhecida é rejeitado
    unrelated = tmp_path / "unrelated.macker.json"
    unrelated.write_text('{"foo": "bar", "count": 42}', encoding="utf-8")
    with pytest.raises(ValueError, match="seção de ações"):
        load_macro(unrelated)

    # Player executa TextAction com press_enter_after
    backend = _RecordingUnicodeBackend()
    player = MacroPlayerService(
        backend,
        wait_fn=lambda _t, ev: ev is None or not ev.is_set(),
        focus_checker=lambda _t: True,
        use_high_res_timer=False,
    )
    player.play_blocking(
        MacroDocument(
            text_actions=[
                TextAction(
                    text="çã",
                    timestamp_ms=0,
                    char_delay_ms=0,
                    press_enter_after=True,
                )
            ]
        ),
        repeat=1,
    )
    assert backend.events[:2] == [("unicode", ("ç",)), ("unicode", ("ã",))]
    assert backend.events[2] == ("key_down", (0x0D, 0x1C, False))
    assert backend.events[3] == ("key_up", (0x0D, 0x1C, False))


def test_humanization_config_defaults_active_and_normalization() -> None:
    default_cfg = HumanizationConfig()
    assert default_cfg.is_active is False
    assert default_cfg.mouse_position_jitter_px == 0
    assert default_cfg.action_pause_min_ms == 0
    assert default_cfg.action_pause_max_ms == 0

    assert HumanizationConfig(mouse_position_jitter_px=5).is_active is True
    assert HumanizationConfig(action_pause_max_ms=10).is_active is True

    # max < min é normalizado para max >= min
    norm = HumanizationConfig(action_pause_min_ms=120, action_pause_max_ms=40)
    assert norm.action_pause_min_ms == 120
    assert norm.action_pause_max_ms == 120
    assert norm.is_active is True

    # Round-trip completo
    restored = HumanizationConfig.from_dict(norm.to_dict())
    assert restored == norm


def test_player_mouse_position_jitter_is_bounded_and_deterministic() -> None:
    jitter = 8
    doc = MacroDocument(
        humanization=HumanizationConfig(mouse_position_jitter_px=jitter),
        mouse_events=[
            MouseEvent(event_type="move", timestamp_ms=i * 5, x=500, y=400)
            for i in range(40)
        ],
    )

    def run_with_seed(seed: int) -> list[tuple[int, int]]:
        backend = _RecordingUnicodeBackend()
        player = MacroPlayerService(
            backend,
            wait_fn=lambda _t, ev: ev is None or not ev.is_set(),
            focus_checker=lambda _t: True,
            use_high_res_timer=False,
            rng=random.Random(seed),
        )
        player.play_blocking(doc, repeat=1)
        return [
            (int(args[0]), int(args[1]))  # type: ignore[arg-type]
            for kind, args in backend.events
            if kind == "mouse_move"
        ]

    run1 = run_with_seed(2026)
    run2 = run_with_seed(2026)
    assert run1 == run2
    assert len(run1) == 40
    assert any(pt != (500, 400) for pt in run1)
    for x, y in run1:
        assert abs(x - 500) <= jitter
        assert abs(y - 400) <= jitter


def test_player_action_pause_shifts_cycle_start_deterministically() -> None:
    doc = MacroDocument(
        humanization=HumanizationConfig(action_pause_min_ms=50, action_pause_max_ms=50),
        keyboard_actions=[
            KeyboardAction(
                vk_code=0x41,
                scan_code=0x1E,
                key_name="A",
                start_ms=0,
                duration_ms=20,
            )
        ],
    )
    now = [0.0]
    waits: list[float] = []

    def fake_clock() -> float:
        return now[0]

    def fake_wait(target: float, ev: threading.Event | None) -> bool:
        if ev is not None and ev.is_set():
            return False
        waits.append(round(target, 6))
        now[0] = max(now[0], target)
        return True

    backend = _RecordingUnicodeBackend()
    player = MacroPlayerService(
        backend,
        clock=fake_clock,
        wait_fn=fake_wait,
        focus_checker=lambda _t: True,
        use_high_res_timer=False,
        rng=random.Random(42),
    )
    player.play_blocking(doc, repeat=1)

    # Eventos: key_down (t=0.0), pausa entre ações (+0.050s -> target=0.050),
    # key_up com cycle_start deslocado em +0.050s -> desired=0.070s.
    assert waits == [0.0, 0.05, 0.07]
    assert now[0] == pytest.approx(0.07)
