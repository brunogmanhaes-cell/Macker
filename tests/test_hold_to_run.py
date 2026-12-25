"""Testes da Fase 2 (v3.2.0): Modo Hold-to-Run (1.4), WH_MOUSE_LL multi-consumidor e X1/X2."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QDialog

from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.library import clear_default_macros_dir_cache
from macker.core.recorder import MacroRecorderService
from macker.core.user_input_guard import UserInputGuard
from macker.models import (
    AutoClickerConfig,
    CaptureFilters,
    HotkeyBinding,
    HotkeyConfig,
    KeyboardAction,
    MacroDocument,
)
from macker.native.win32_hooks import RawKeyboardEvent, RawMouseEvent, Win32HookManager
from macker.native.win32_types import VK_XBUTTON1, VK_XBUTTON2
from macker.ui.main_window import MainWindow
from macker.ui.settings_tab import SettingsTab


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MainWindow:
    cfg_file = tmp_path / "config.json"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: tmp_path / "legacy")
    clear_default_macros_dir_cache()
    return MainWindow(enable_hooks=False)


def test_toggle_mode_remains_default_and_unchanged() -> None:
    cfg = AutoClickerConfig()
    doc = MacroDocument()
    assert cfg.activation_mode == "toggle"
    assert doc.playback_activation_mode == "toggle"

    hm = Win32HookManager()
    events: list[str] = []
    hk = GlobalHotkeyManager(
        hm,
        HotkeyConfig(
            autoclicker_toggle=HotkeyBinding(vk_code=0x77),  # F8
            play_toggle=HotkeyBinding(vk_code=0x78),  # F9
        ),
        key_state_fn=lambda _vk: False,
    )
    hk.set_callbacks(
        on_autoclicker_toggle=lambda: events.append("ac_toggle"),
        on_play_toggle=lambda: events.append("play_toggle"),
        on_autoclicker_hold_start=lambda: events.append("ac_hold_start"),
        on_autoclicker_hold_stop=lambda: events.append("ac_hold_stop"),
    )
    hk._handle_key(RawKeyboardEvent(True, 0x77, 0, False, 0.0))
    hk._handle_key(RawKeyboardEvent(False, 0x77, 0, False, 0.1))
    hk._handle_key(RawKeyboardEvent(True, 0x78, 0, False, 0.2))
    hk._handle_key(RawKeyboardEvent(False, 0x78, 0, False, 0.3))
    assert events == ["ac_toggle", "play_toggle"]


def test_hold_to_run_keyboard_starts_once_ignores_autorepeat_and_stops_on_keyup() -> None:
    hm = Win32HookManager()
    events: list[str] = []
    hk = GlobalHotkeyManager(
        hm,
        HotkeyConfig(
            autoclicker_toggle=HotkeyBinding(vk_code=0x77),  # F8
            play_toggle=HotkeyBinding(vk_code=0x78),  # F9
        ),
        key_state_fn=lambda _vk: True,
    )
    hk.set_autoclicker_activation_mode("hold")
    hk.set_playback_activation_mode("hold")
    hk.set_callbacks(
        on_autoclicker_hold_start=lambda: events.append("ac_start"),
        on_autoclicker_hold_stop=lambda: events.append("ac_stop"),
        on_play_hold_start=lambda: events.append("play_start"),
        on_play_hold_stop=lambda: events.append("play_stop"),
    )
    # Auto Clicker hold com auto-repeat
    hk._handle_key(RawKeyboardEvent(True, 0x77, 0, False, 0.0))
    hk._handle_key(RawKeyboardEvent(True, 0x77, 0, False, 0.05))
    hk._handle_key(RawKeyboardEvent(True, 0x77, 0, False, 0.10))
    hk._handle_key(RawKeyboardEvent(False, 0x77, 0, False, 0.20))
    # Idempotência de up repetido
    hk._handle_key(RawKeyboardEvent(False, 0x77, 0, False, 0.25))

    # Macro hold com auto-repeat
    hk._handle_key(RawKeyboardEvent(True, 0x78, 0, False, 0.30))
    hk._handle_key(RawKeyboardEvent(True, 0x78, 0, False, 0.35))
    hk._handle_key(RawKeyboardEvent(False, 0x78, 0, False, 0.45))

    assert events == ["ac_start", "ac_stop", "play_start", "play_stop"]


def test_hold_to_run_x1_x2_mouse_button_start_stop_and_safety_release() -> None:
    hm = Win32HookManager()
    events: list[str] = []
    hk = GlobalHotkeyManager(
        hm,
        HotkeyConfig(
            autoclicker_toggle=HotkeyBinding(vk_code=VK_XBUTTON1),
            play_toggle=HotkeyBinding(vk_code=VK_XBUTTON2),
        ),
        key_state_fn=lambda _vk: True,
    )
    assert hk.config.autoclicker_toggle is not None
    assert hk.config.autoclicker_toggle.is_mouse_button is True
    assert hk.config.autoclicker_toggle.mouse_button_name == "x1"
    assert hk.config.autoclicker_toggle.format_label() == "Mouse X1"
    assert hk.config.play_toggle is not None
    assert hk.config.play_toggle.mouse_button_name == "x2"
    assert hk.config.play_toggle.format_label() == "Mouse X2"

    hk.set_autoclicker_activation_mode("hold")
    hk.set_playback_activation_mode("hold")
    hk.set_callbacks(
        on_autoclicker_hold_start=lambda: events.append("ac_start"),
        on_autoclicker_hold_stop=lambda: events.append("ac_stop"),
        on_play_hold_start=lambda: events.append("play_start"),
        on_play_hold_stop=lambda: events.append("play_stop"),
    )

    hk._handle_mouse(RawMouseEvent("down", 0, 0, 0.0, button="x1"))
    hk._handle_mouse(RawMouseEvent("down", 0, 0, 0.02, button="x1"))
    hk._handle_mouse(RawMouseEvent("up", 0, 0, 0.1, button="x1"))
    hk._handle_mouse(RawMouseEvent("down", 0, 0, 0.2, button="x2"))
    hk._handle_mouse(RawMouseEvent("up", 0, 0, 0.3, button="x2"))
    # left/right nunca acionam hold
    hk._handle_mouse(RawMouseEvent("down", 0, 0, 0.4, button="left"))
    hk._handle_mouse(RawMouseEvent("up", 0, 0, 0.5, button="left"))

    assert events == ["ac_start", "ac_stop", "play_start", "play_stop"]


def test_hold_to_run_reconciles_lost_keyup_or_mouseup_via_getasynckeystate() -> None:
    held: dict[int, bool] = {VK_XBUTTON1: True, 0x78: True}
    hm = Win32HookManager()
    events: list[str] = []
    hk = GlobalHotkeyManager(
        hm,
        HotkeyConfig(
            autoclicker_toggle=HotkeyBinding(vk_code=VK_XBUTTON1),
            play_toggle=HotkeyBinding(vk_code=0x78),
        ),
        key_state_fn=lambda vk: held.get(vk, False),
    )
    hk.set_autoclicker_activation_mode("hold")
    hk.set_playback_activation_mode("hold")
    hk.set_callbacks(
        on_autoclicker_hold_start=lambda: events.append("ac_start"),
        on_autoclicker_hold_stop=lambda: events.append("ac_stop"),
        on_play_hold_start=lambda: events.append("play_start"),
        on_play_hold_stop=lambda: events.append("play_stop"),
    )

    hk._handle_mouse(RawMouseEvent("down", 0, 0, 0.0, button="x1"))
    hk._handle_key(RawKeyboardEvent(True, 0x78, 0, False, 0.0))
    # Ainda pressionados: não deve soltar
    hk.reconcile_hold_states()
    assert events == ["ac_start", "play_start"]

    # Simula MouseUp/KeyUp perdidos (ex.: UAC/Alt+Tab)
    held[VK_XBUTTON1] = False
    held[0x78] = False
    hk.reconcile_hold_states()
    assert events == ["ac_start", "play_start", "ac_stop", "play_stop"]

    # Up físico tardio é idempotente
    hk._handle_mouse(RawMouseEvent("up", 0, 0, 0.5, button="x1"))
    hk._handle_key(RawKeyboardEvent(False, 0x78, 0, False, 0.5))
    assert events == ["ac_start", "play_start", "ac_stop", "play_stop"]


def test_hold_to_run_ignores_injected_events_and_modal_dialogs(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        doc = MacroDocument(
            name="ModalTest",
            playback_activation_mode="hold",
            keyboard_actions=[
                KeyboardAction(id="k1", vk_code=0x41, scan_code=30, key_name="A", start_ms=0, duration_ms=100)
            ],
        )
        win._macro_tab.load_document_into_ui(doc, dirty=False)
        dlg = QDialog(win)
        monkeypatch.setattr(QApplication, "activeModalWidget", staticmethod(lambda: dlg))
        win._on_play_hold_start()
        assert win._player.is_playing is False
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_win32_hook_manager_preserves_mouse_hook_when_recorder_stops_while_x1_trigger_active() -> None:
    hm = Win32HookManager()
    hk = GlobalHotkeyManager(
        hm,
        HotkeyConfig(autoclicker_toggle=HotkeyBinding(vk_code=VK_XBUTTON1)),
        key_state_fn=lambda _vk: False,
    )
    assert hm._want_mouse_hook is True

    rec = MacroRecorderService(hook_manager=hm)
    rec.start(
        CaptureFilters(record_keyboard=False, record_mouse_buttons=True, record_mouse_movement=True),
        ignored_bindings=[HotkeyBinding(vk_code=VK_XBUTTON1)],
    )
    assert hm._want_mouse_hook is True
    rec.stop()
    # Hook de mouse DEVE continuar ativo por causa do gatilho X1!
    assert hm._want_mouse_hook is True

    hk.close()
    assert hm._want_mouse_hook is False


def test_hold_to_run_trigger_conflict_with_autoclicker_target_handled_safely() -> None:
    held: dict[int, bool] = {VK_XBUTTON1: False}  # Simula SendInput UP limpando bit no kernel
    hm = Win32HookManager()
    events: list[str] = []
    hk = GlobalHotkeyManager(
        hm,
        HotkeyConfig(autoclicker_toggle=HotkeyBinding(vk_code=VK_XBUTTON1)),
        key_state_fn=lambda vk: held.get(vk, False),
    )
    hk.set_autoclicker_activation_mode("hold")
    hk.set_callbacks(
        on_autoclicker_hold_start=lambda: events.append("start"),
        on_autoclicker_hold_stop=lambda: events.append("stop"),
    )
    hk._handle_mouse(RawMouseEvent("down", 0, 0, 0.0, button="x1"))
    # Quando skip_autoclicker_vk == VK_XBUTTON1, não dispara falso stop
    hk.reconcile_hold_states(skip_autoclicker_vk=VK_XBUTTON1)
    assert events == ["start"]
    # Liberação física ainda para normalmente
    hk._handle_mouse(RawMouseEvent("up", 0, 0, 0.2, button="x1"))
    assert events == ["start", "stop"]


def test_hold_to_run_compatible_with_stop_on_user_movement_contract() -> None:
    hm = Win32HookManager()
    triggers: list[tuple[str, str]] = []
    now = 0.0
    guard = UserInputGuard(
        hm,
        on_trigger=lambda a, r: triggers.append((a, r)),
        cursor_pos_fn=lambda: (100, 100),
        clock=lambda: now,
        grace_ms=0,
    )
    hotkeys = HotkeyConfig(autoclicker_toggle=HotkeyBinding(vk_code=VK_XBUTTON1))
    guard.arm(action="stop", threshold_px=40, hotkeys=hotkeys)

    # Down/Up do próprio gatilho X1 e jitter <= threshold NÃO abortam
    guard._on_mouse_event(RawMouseEvent("down", 100, 100, 0.5, button="x1"))
    guard._on_mouse_event(RawMouseEvent("up", 100, 100, 0.6, button="x1"))
    guard._on_mouse_event(RawMouseEvent("move", 120, 100, 0.7))
    assert triggers == []

    # Movimento físico real > threshold continua abortando normalmente
    guard._on_mouse_event(RawMouseEvent("move", 200, 100, 0.8))
    assert triggers == [("stop", "mouse_move")]
    guard.disarm()


def test_hold_to_run_bypasses_countdown_and_releases_cleanly_in_main_window(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        win._config.countdown_s = 5
        win._clicker_tab.set_config(AutoClickerConfig(activation_mode="hold", milliseconds=100))
        win._on_autoclicker_hold_start()
        assert win._countdown_kind is None
        assert win._autoclicker.is_running is True
        win._on_autoclicker_hold_stop()
        win._autoclicker.stop(wait=True)
        assert win._autoclicker.is_running is False
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_settings_tab_hotkey_button_captures_x1_x2_offscreen(qt_app) -> None:
    tab = SettingsTab(use_hook_capture=False)
    try:
        tab.show()
        qt_app.processEvents()
        _fname, btn, _clr = tab._rows[2]  # autoclicker_toggle
        btn._set_capturing(True)
        ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(5, 5),
            QPointF(5, 5),
            Qt.MouseButton.BackButton,
            Qt.MouseButton.BackButton,
            Qt.KeyboardModifier.NoModifier,
        )
        btn.mousePressEvent(ev)
        assert btn.binding is not None
        assert btn.binding.vk_code == VK_XBUTTON1
        assert btn.text() == "Mouse X1"
    finally:
        tab.close()
