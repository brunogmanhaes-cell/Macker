"""Testes de integração v3.4.0: CustomThemeSpec + TimelineCanvasWidget + Ctrl+K + SettingsTab."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from macker.core.i18n import set_language
from macker.core.library import clear_default_macros_dir_cache
from macker.core.storage import load_config, save_config
from macker.models import (
    VALID_THEMES,
    AppConfig,
    CustomThemeSpec,
    KeyboardAction,
    MacroDocument,
)
from macker.ui.main_window import MainWindow
from macker.ui.theme import THEMES, clear_custom_themes, list_themes, register_custom_themes


def _make_neon_theme() -> CustomThemeSpec:
    tokens = dict(THEMES["dark"].tokens)
    tokens["accent"] = "#00C896"
    tokens["accent_fg"] = "#111113"
    return CustomThemeSpec(
        id="custom:neon_test",
        name="Neon Test",
        is_dark=True,
        tokens=tokens,
    )


def test_app_config_custom_themes_roundtrip_and_missing_fallback(tmp_path: Path) -> None:
    neon = _make_neon_theme()
    cfg = AppConfig(theme="custom:neon_test", custom_themes=[neon])
    assert cfg.theme == "custom:neon_test"
    out = tmp_path / "config.json"
    save_config(cfg, out)
    loaded = load_config(out)
    assert len(loaded.custom_themes) == 1
    assert loaded.theme == "custom:neon_test"

    # ID de tema ausente cai para "dark"
    broken = AppConfig.from_dict({"theme": "custom:deleted_one", "custom_themes": []})
    assert broken.theme == "dark"


def test_main_window_custom_theme_ctrl_k_and_delete_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance() or QApplication([])
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    clear_default_macros_dir_cache()
    clear_custom_themes()
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    win = MainWindow(enable_hooks=False)
    try:
        # Sem temas customizados -> combo permanece com exatamente 8 temas built-in
        assert win._settings_tab._theme_combo.count() == len(VALID_THEMES) == 8

        # Registra tema customizado -> aparece em list_themes e na Paleta Ctrl+K
        neon = _make_neon_theme()
        win._config.custom_themes = [neon]
        register_custom_themes(win._config.custom_themes)
        win._settings_tab.reload_themes(neon.id)
        win._apply_theme(neon.id)  # type: ignore[arg-type]
        assert win._theme == neon.id
        assert any(t.id == neon.id for t in list_themes(include_custom=True))
        cmds = {c.id: c for c in win._command_registry.collect()}
        assert f"theme:{neon.id}" in cmds

        # Remoção do tema ativo -> fallback limpo para "dark"
        win._config.custom_themes = []
        register_custom_themes([])
        win._config.theme = "dark"
        win._settings_tab.reload_themes("dark")
        win._apply_theme("dark")
        assert win._theme == "dark"
        assert win._hud._theme == "dark"
        assert win._settings_tab._theme_combo.count() == 8
    finally:
        clear_custom_themes()
        set_language("pt_BR")
        win._force_quit = True
        win.shutdown()
        win.close()
        app.processEvents()
        clear_default_macros_dir_cache()


def test_macro_tab_defaults_to_table_and_timeline_commit_single_undo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance() or QApplication([])
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    clear_default_macros_dir_cache()
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    win = MainWindow(enable_hooks=False)
    try:
        mt = win._macro_tab
        assert mt.get_timeline_view_mode() == "table"
        assert mt._timeline_stack.currentIndex() == 0

        doc = MacroDocument(
            name="GanttTest",
            keyboard_actions=[
                KeyboardAction(id="kb1", vk_code=0x57, scan_code=0x11, extended=False, key_name="W", start_ms=100, duration_ms=500),
            ],
        )
        mt.load_document_into_ui(doc, dirty=False)
        mt.set_timeline_view_mode("timeline", emit=False)
        assert mt._timeline_stack.currentIndex() == 1

        # Commit vindo do TimelineCanvasWidget gera exatamente 1 snapshot de Undo
        assert not win._editor.can_undo
        mt._on_canvas_timing_committed("kb1", 250, 600)
        assert win._editor.document.keyboard_actions[0].start_ms == 250
        assert win._editor.document.keyboard_actions[0].duration_ms == 600
        assert win._editor.can_undo
        assert win._editor.undo() is True
        assert win._editor.document.keyboard_actions[0].start_ms == 100
        assert win._editor.document.keyboard_actions[0].duration_ms == 500
        assert not win._editor.can_undo
    finally:
        set_language("pt_BR")
        win._force_quit = True
        win.shutdown()
        win.close()
        app.processEvents()
        clear_default_macros_dir_cache()
