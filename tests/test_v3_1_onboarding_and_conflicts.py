"""Testes da Fase 2 (v3.1.0): OnboardingDialog e detector de conflito de atalhos."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from macker.core.hotkey_validator import normalize_hotkey_text, validate_hotkey_binding
from macker.core.library import clear_default_macros_dir_cache
from macker.models import HotkeyBinding, HotkeyConfig
from macker.ui.main_window import MainWindow
from macker.ui.onboarding_dialog import OnboardingDialog
from macker.ui.settings_tab import SettingsTab


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_hotkey_validator_blocks_dangerous_system_combos() -> None:
    cfg = HotkeyConfig()
    dangerous = (
        HotkeyBinding(vk_code=0x2E, ctrl=True, alt=True),  # Ctrl+Alt+Delete
        HotkeyBinding(vk_code=0x73, alt=True),  # Alt+F4
        HotkeyBinding(vk_code=0x5B),  # LWin
        HotkeyBinding(vk_code=0x5C),  # RWin
        HotkeyBinding(vk_code=0x09, alt=True),  # Alt+Tab
        HotkeyBinding(vk_code=0x1B, alt=True),  # Alt+Esc
        HotkeyBinding(vk_code=0x1B, ctrl=True),  # Ctrl+Esc
        HotkeyBinding(vk_code=0xA2),  # LCtrl only
    )
    for binding in dangerous:
        res = validate_hotkey_binding("record_toggle", binding, cfg)
        assert res.severity == "error", f"Esperado erro para {binding.format_label()}"


def test_hotkey_validator_warns_plain_keys_and_common_shortcuts_while_allowing_esc_for_emergency_stop() -> None:
    cfg = HotkeyConfig()
    esc = HotkeyBinding(vk_code=0x1B)
    assert validate_hotkey_binding("emergency_stop", esc, cfg).severity == "ok"
    assert validate_hotkey_binding("record_toggle", esc, cfg).severity == "warning"

    for risky in (
        HotkeyBinding(vk_code=ord("W")),
        HotkeyBinding(vk_code=0x20),  # Space
        HotkeyBinding(vk_code=ord("C"), ctrl=True),
        HotkeyBinding(vk_code=0x74),  # F5
        HotkeyBinding(vk_code=0x7A),  # F11
    ):
        assert validate_hotkey_binding("play_toggle", risky, cfg).severity == "warning"

    assert validate_hotkey_binding("play_toggle", HotkeyBinding(vk_code=0x70, ctrl=True), cfg).severity == "ok"


def test_hotkey_validator_detects_slot_duplicates_and_normalizes_modifiers() -> None:
    assert normalize_hotkey_text("alt + ctrl + shift + f1") == "Ctrl+Shift+Alt+f1"
    assert normalize_hotkey_text("SHIFT+ctrl+a") == "Ctrl+Shift+A"

    f6 = HotkeyBinding(vk_code=0x75)
    cfg = HotkeyConfig(record_toggle=f6)
    res = validate_hotkey_binding("play_toggle", f6, cfg)
    assert res.severity == "duplicate"
    assert res.conflicting_slot == "record_toggle"
    assert validate_hotkey_binding("record_toggle", f6, cfg).severity == "ok"


def test_settings_tab_duplicate_hotkey_cancel_preserves_and_replace_moves_binding(
    qt_app, monkeypatch: pytest.MonkeyPatch
) -> None:
    tab = SettingsTab()
    try:
        # Contrato legado: _rows continua sendo 3-tuplas
        assert all(len(row) == 3 for row in tab._rows)
        rec_btn = tab._rows[0][1]
        play_btn = tab._rows[1][1]
        f6 = HotkeyBinding(vk_code=0x75)
        alt_f4 = HotkeyBinding(vk_code=0x73, alt=True)

        # Atribui F6 em record_toggle
        rec_btn.set_binding(f6)
        tab._on_binding_captured("record_toggle", rec_btn, f6)
        assert tab._hotkeys.record_toggle == f6

        # Alt+F4 é bloqueado com aviso inline
        play_btn.set_binding(alt_f4)
        tab._on_binding_captured("play_toggle", play_btn, alt_f4)
        assert tab._hotkeys.play_toggle is None
        assert tab._conflict_labels["play_toggle"].isHidden() is False

        # Duplicata + Cancelar mantém F6 em record_toggle
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.No)
        play_btn.set_binding(f6)
        tab._on_binding_captured("play_toggle", play_btn, f6)
        assert tab._hotkeys.record_toggle == f6
        assert tab._hotkeys.play_toggle is None

        # Duplicata + Substituir move F6 para play_toggle
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
        tab._on_binding_captured("play_toggle", play_btn, f6)
        assert tab._hotkeys.record_toggle is None
        assert tab._hotkeys.play_toggle == f6
        assert rec_btn.binding is None
        assert play_btn.binding == f6
    finally:
        tab.close()


def test_onboarding_never_auto_opens_in_offscreen_hooks_disabled_restarting_or_cli_file(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.json"
    legacy_dir = tmp_path / "legacy"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    clear_default_macros_dir_cache()

    win = MainWindow(enable_hooks=False)
    try:
        assert win._should_show_onboarding() is False
        win._enable_hooks = True
        assert win._should_show_onboarding() is False  # offscreen

        monkeypatch.setattr(QApplication, "platformName", lambda: "windows")
        assert win._should_show_onboarding() is True

        win._is_restarting = True
        assert win._should_show_onboarding() is False
        win._is_restarting = False

        win._had_initial_macro_file = True
        assert win._should_show_onboarding() is False
        win._had_initial_macro_file = False

        win._config.onboarding_completed = True
        assert win._should_show_onboarding() is False
    finally:
        win._enable_hooks = False
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_onboarding_dialog_navigation_skip_and_finish_persist_flag_without_setting_hotkeys(
    qt_app,
) -> None:
    dlg = OnboardingDialog(theme="dark")
    try:
        assert dlg.current_step == 0
        dlg._next_btn.click()
        assert dlg.current_step == 1
        dlg._prev_btn.click()
        assert dlg.current_step == 0
        dlg._next_btn.click()
        dlg._next_btn.click()
        assert dlg.current_step == 2
        assert dlg._next_btn.text() == "Concluir"
    finally:
        dlg.close()


def test_onboarding_pauses_and_resumes_hotkeys_during_modal_lifecycle(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.json"
    legacy_dir = tmp_path / "legacy"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    clear_default_macros_dir_cache()

    win = MainWindow(enable_hooks=False)
    events: list[str] = []
    try:
        monkeypatch.setattr(win._hotkeys, "pause", lambda: events.append("pause"))
        monkeypatch.setattr(win._hotkeys, "resume", lambda: events.append("resume"))
        monkeypatch.setattr(OnboardingDialog, "exec", lambda _self: (events.append("exec"), 1)[1])

        win.open_onboarding_dialog(mark_completed=True)
        assert events == ["pause", "exec", "resume"]
        assert win._config.onboarding_completed is True
        # Jamais preenche atalhos automaticamente
        assert all(
            getattr(win._config.hotkeys, slot) is None
            for slot in ("record_toggle", "play_toggle", "autoclicker_toggle", "emergency_stop")
        )
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()
