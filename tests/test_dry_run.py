"""Testes de isolamento total e zero SendInput do Modo Dry-Run (v3.8.0 - 4.6)."""

from __future__ import annotations

import ast
import threading
from pathlib import Path

import pytest

from macker.core.autoclicker import AutoClickerService
from macker.core.dry_run import DryRunInputBackend
from macker.core.player import MacroPlayerService
from macker.models import (
    AutoClickerConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    TargetWindowConfig,
    TextAction,
)
from macker.native import win32_types
from macker.native.win32_input import InputBackend


def _block_send_input(*_args, **_kwargs) -> int:
    raise AssertionError("SendInput NUNCA deve ser chamado durante Dry-Run!")


def test_dry_run_satisfies_input_backend_protocol() -> None:
    backend = DryRunInputBackend()
    assert isinstance(backend, InputBackend)
    assert backend.refresh_virtual_desktop_metrics() == (0, 0, 1920, 1080)


def test_dry_run_macro_player_zero_send_input_and_clean_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(win32_types.user32, "SendInput", _block_send_input)

    backend = DryRunInputBackend(initial_pos=(10, 20))
    doc = MacroDocument(
        name="DryRunMacro",
        keyboard_actions=[
            KeyboardAction(
                vk_code=0x57,
                scan_code=0x11,
                key_name="W",
                start_ms=0,
                duration_ms=20,
            ),
        ],
        mouse_events=[
            MouseEvent(event_type="move", x=200, y=300, timestamp_ms=5),
            MouseEvent(
                event_type="down", x=200, y=300, button="left", timestamp_ms=10
            ),
            MouseEvent(
                event_type="up", x=200, y=300, button="left", timestamp_ms=18
            ),
            MouseEvent(
                event_type="wheel",
                x=200,
                y=300,
                wheel_delta=120,
                timestamp_ms=22,
            ),
        ],
        text_actions=[
            TextAction(text="ok", char_delay_ms=0, timestamp_ms=25, press_enter_after=True)
        ],
        playback_repeat=1,
    )

    player = MacroPlayerService(
        input_backend=backend,
        wait_fn=lambda _target, stop_ev: not stop_ev.is_set(),
    )
    player.play_blocking(doc, target_window=TargetWindowConfig(mode="any"))

    events = backend.drain_events()
    assert backend.drain_events() == []
    kinds = {ev.kind for ev in events}
    assert {"key_down", "key_up", "mouse_move", "mouse_down", "mouse_up", "mouse_wheel"} <= kinds
    assert backend.cursor_pos == (200, 300)
    assert backend.held_keys == frozenset()
    assert backend.held_buttons == frozenset()
    assert any(ev.text_char == "o" for ev in events)
    assert any(ev.text_char == "k" for ev in events)


def test_dry_run_autoclicker_zero_send_input_single_double_hold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(win32_types.user32, "SendInput", _block_send_input)

    for click_type in ("single", "double"):
        backend = DryRunInputBackend()
        cfg = AutoClickerConfig(
            target_kind="mouse",
            button="left",
            click_type=click_type,
            milliseconds=10,
            click_hold_ms=5,
            repeat_mode="count",
            repeat_count=3,
            position_mode="fixed",
            fixed_x=400,
            fixed_y=500,
        )
        clicker = AutoClickerService(
            input_backend=backend,
            wait_fn=lambda _target, stop_ev: not stop_ev.is_set(),
        )
        clicker.run_blocking(cfg, target_window=TargetWindowConfig(mode="any"))
        events = backend.drain_events()
        assert len(events) > 0
        assert backend.cursor_pos == (400, 500)
        assert backend.held_buttons == frozenset()

    # Hold mode with stop()
    backend_hold = DryRunInputBackend()
    cfg_hold = AutoClickerConfig(
        target_kind="mouse",
        button="right",
        click_type="hold",
        milliseconds=10,
        position_mode="fixed",
        fixed_x=150,
        fixed_y=250,
    )
    clicker_hold = AutoClickerService(
        input_backend=backend_hold,
        wait_fn=lambda _target, stop_ev: not stop_ev.is_set(),
    )
    assert clicker_hold.start(cfg_hold, target_window=TargetWindowConfig(mode="any"))
    threading.Event().wait(0.05)
    clicker_hold.stop(wait=True)
    assert backend_hold.held_buttons == frozenset()
    assert backend_hold.held_keys == frozenset()
    assert backend_hold.emitted_count > 0


def test_dry_run_pause_resume_stop_safety_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(win32_types.user32, "SendInput", _block_send_input)

    backend = DryRunInputBackend()
    doc = MacroDocument(
        name="LongHold",
        keyboard_actions=[
            KeyboardAction(
                vk_code=0x41,
                scan_code=0x1E,
                key_name="A",
                start_ms=0,
                duration_ms=400,
            )
        ],
        playback_repeat=1,
    )
    player = MacroPlayerService(input_backend=backend)
    assert player.play(doc, target_window=TargetWindowConfig(mode="any"))
    threading.Event().wait(0.06)
    assert player.pause()
    threading.Event().wait(0.04)
    assert backend.held_keys == frozenset()
    assert player.resume()
    threading.Event().wait(0.04)
    player.stop(wait=True)
    assert backend.held_keys == frozenset()
    assert backend.held_buttons == frozenset()


def test_dry_run_module_ast_forbids_real_input_symbols() -> None:
    src_path = Path("src/macker/core/dry_run.py")
    source = src_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    forbidden = {"user32", "SendInput", "Win32InputSimulator", "ctypes", "win32_input", "win32_types"}

    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = set(alias.name.split("."))
                overlap = parts & forbidden
                if overlap:
                    hits.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if set(mod.split(".")) & forbidden:
                hits.append(mod)
            for alias in node.names:
                if alias.name in forbidden:
                    hits.append(f"{mod}.{alias.name}")
        elif isinstance(node, ast.Name) and node.id in forbidden:
            hits.append(f"name:{node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in forbidden:
            hits.append(f"attr:{node.attr}")
    assert hits == [], f"Referências proibidas em dry_run.py: {hits}"
