"""Smoke tests headless (offscreen) da interface PySide6 v2.1 (adaptativa, PiP, Live Feed)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QApplication

from macker.core.recorder import LiveKeyHold, LiveRecordingSnapshot
from macker.models import (
    AutoClickerConfig,
    AutoClickerPreset,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
)
from macker.ui.key_edit_dialog import KeyEditDialog
from macker.ui.main_window import MainWindow
from macker.ui.theme import load_app_icon


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_main_window_v2_1_adaptive_layout_pip_incremental_live_and_presets(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)

    assert not load_app_icon().isNull()

    win = MainWindow(enable_hooks=False)
    try:
        # 1. Padrões v2.1: tema grafite escuro e todos os atalhos em branco
        assert win._config.theme == "dark"
        assert all(btn.binding is None for _, btn, _ in win._settings_tab._rows)
        assert win._macro_tab._record_btn.text() == "Gravar"
        assert win._macro_tab._play_btn.text() == "Reproduzir"
        assert win._clicker_tab._toggle_btn.text() == "Iniciar"

        # 2. Layout adaptativo: redimensiona para modo compacto (680x480) e volta para amplo
        win.show()
        win.resize(700, 500)
        qt_app.processEvents()
        assert win._rail_compact is True
        assert win._sidebar.width() == 58
        assert win._macro_tab._cards_stacked is True

        win.resize(1120, 720)
        qt_app.processEvents()
        assert win._rail_compact is False
        assert win._sidebar.width() == 176
        assert win._macro_tab._cards_stacked is False

        # 3. Alternância de tema Claro -> Escuro sem erros + Pin sempre no topo [V2]
        win._on_theme_changed("light")
        assert win._theme == "light"
        win._on_theme_changed("dark")
        assert win._theme == "dark"
        win._pin_btn.setChecked(True)
        assert win._config.always_on_top is True

        # 4. Documento com teclado + mouse: seleção protege mouse e habilita ações de teclado
        doc = MacroDocument(
            name="SmokeV21",
            keyboard_actions=[
                KeyboardAction(
                    id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=500
                ),
                KeyboardAction(
                    id="kb-2", vk_code=0x20, scan_code=57, key_name="Space", start_ms=200, duration_ms=50
                ),
            ],
            mouse_events=[
                MouseEvent(id="ms-1", event_type="move", timestamp_ms=100, x=300, y=300),
            ],
        )
        win._macro_tab.load_document_into_ui(doc)
        assert win._macro_tab._model.rowCount() == 3

        def _select_row(r: int) -> None:
            idx = win._macro_tab._model.index(r, 0)
            win._macro_tab._table.selectionModel().select(
                idx,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
            win._macro_tab._table.setCurrentIndex(idx)

        _select_row(1)  # Mouse
        assert win._macro_tab._edit_key_btn.isEnabled() is False
        assert win._macro_tab._delete_btn.isEnabled() is False
        assert win._macro_tab._shift_btn.isEnabled() is False

        _select_row(2)  # Teclado kb-2
        assert win._macro_tab._edit_key_btn.isEnabled() is True
        assert win._macro_tab._delete_btn.isEnabled() is True
        assert win._macro_tab._shift_btn.isEnabled() is True
        assert win._macro_tab._remove_all_key_btn.isEnabled() is True

        # Toggle ∞ de repetição infinita
        win._macro_tab._infinity_btn.setChecked(True)
        assert win._macro_tab._repeat_spin.isEnabled() is False
        assert win._editor.document.infinite_repeat is True

        # 5. Live Feed incremental [O1]: 1º frame reseta, 2º frame anexa incrementalmente
        snap1 = LiveRecordingSnapshot(
            elapsed_ms=300,
            keyboard_actions=[],
            active_keys=[
                LiveKeyHold(
                    id="live-1",
                    vk_code=0x57,
                    scan_code=17,
                    extended=False,
                    key_name="W",
                    start_ms=0,
                    current_duration_ms=300,
                )
            ],
            mouse_events=[],
        )
        win._macro_tab.update_live_snapshot(snap1)
        resets_after_first = win._macro_tab._model._reset_count

        snap2 = LiveRecordingSnapshot(
            elapsed_ms=420,
            keyboard_actions=[doc.keyboard_actions[1]],
            active_keys=[
                LiveKeyHold(
                    id="live-1",
                    vk_code=0x57,
                    scan_code=17,
                    extended=False,
                    key_name="W",
                    start_ms=0,
                    current_duration_ms=420,
                )
            ],
            mouse_events=[],
        )
        win._macro_tab.update_live_snapshot(snap2)
        assert win._macro_tab._model.rowCount() == 2
        assert win._macro_tab._model._reset_count == resets_after_first
        assert win._macro_tab._model._incremental_updates >= 1

        # 6. Modo Mínimo Picture-in-Picture Contextual (Macro <-> Auto Clicker)
        win._switch_page(0)
        win.enter_pip_mode()
        assert win._pip_active is True
        assert win._pip.mode == "macro"
        assert win._pip.isVisible() is True

        win._pip._switch_mode("autoclicker", emit=True)
        assert win._pip.mode == "autoclicker"

        win.exit_pip_mode("autoclicker")
        assert win._pip_active is False
        assert win._stack.currentIndex() == 1

        # Entrar no PiP a partir da aba Auto Clicker abre direto no PiP Clicker
        win.enter_pip_mode()
        assert win._pip.mode == "autoclicker"
        win.exit_pip_mode("macro")
        assert win._stack.currentIndex() == 0

        # 7. Presets do Auto Clicker [F4]
        win._clicker_tab.set_presets(
            [
                AutoClickerPreset(
                    name="Turbo 25ms",
                    config=AutoClickerConfig(button="right", milliseconds=25),
                )
            ]
        )
        assert win._clicker_tab.apply_preset_by_name("Turbo 25ms") is True
        assert win._clicker_tab.get_config().button == "right"
        assert win._clicker_tab.get_config().milliseconds == 25

        # 8. KeyEditDialog instancia e retorna valores corretos
        dlg = KeyEditDialog(win, action=doc.keyboard_actions[0])
        vals = dlg.get_values()
        assert vals["key_name"] == "W"
        assert vals["duration_ms"] == 500
        dlg.close()

        win._editor.mark_saved()
    finally:
        win.shutdown()
        win.close()
