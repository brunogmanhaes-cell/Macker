"""Smoke tests headless (offscreen) da interface PySide6 v2.2 (geometria 680x480, macros/, PiP)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QItemSelectionModel, QPoint, QRect, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QAbstractItemView, QApplication, QWidget

from macker.core.library import (
    LibraryMacroEntry,
    clear_default_macros_dir_cache,
    save_macro_to_library,
)
from macker.core.recorder import LiveKeyHold, LiveRecordingSnapshot
from macker.models import (
    VALID_THEMES,
    AutoClickerConfig,
    AutoClickerPreset,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
)
from macker.ui.autoclicker_tab import CLAMPED_INTERVAL_TOOLTIP
from macker.ui.key_edit_dialog import KeyEditDialog
from macker.ui.main_window import MainWindow
from macker.ui.stable_combo import StableComboBox
from macker.ui.theme import is_dark_theme, load_app_icon


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyle("Fusion")
    base_name = app.style().objectName().lower()
    if not base_name:
        from PySide6.QtWidgets import QStyleFactory

        fusion = QStyleFactory.create("Fusion")
        if fusion is not None:
            app.setStyle(fusion)
            base_name = fusion.objectName().lower()
    app.setProperty("macker_base_style", base_name)
    return app


def _rect_in(widget: QWidget, ancestor: QWidget) -> QRect:
    top_left = widget.mapTo(ancestor, QPoint(0, 0))
    return QRect(top_left, widget.size())


def test_main_window_v2_1_adaptive_layout_pip_incremental_live_and_presets(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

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


def test_v2_2_minimum_resolution_geometry_no_overlap(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[S5] Garante em 680x480 zero sobreposição e nenhum controle achatado abaixo do sizeHint."""
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    win = MainWindow(enable_hooks=False)
    try:
        mt = win._macro_tab
        assert not hasattr(mt, "_save_lib_btn")
        assert mt._library_combo.itemText(0) == "Macros salvas..."

        win.show()
        win.resize(680, 480)
        for _ in range(4):
            qt_app.processEvents()

        # Nenhum controle crítico pode ficar menor que o sizeHint vertical
        checked_widgets = (
            mt._record_btn,
            mt._play_btn,
            mt._library_combo,
            mt._duplicate_macro_btn,
            mt._rename_macro_btn,
            mt._delete_macro_btn,
            mt._open_folder_btn,
            mt._new_btn,
            mt._open_btn,
            mt._save_btn,
            mt._toggle_cards_btn,
            mt._cb_keyboard,
            mt._cb_mouse_buttons,
            mt._cb_mouse_move,
            mt._throttle_spin,
            mt._name_edit,
            mt._speed_spin,
            mt._repeat_spin,
            mt._infinity_btn,
            mt._cycle_delay_spin,
            mt._add_key_btn,
            mt._edit_key_btn,
            mt._remove_all_key_btn,
            mt._delete_btn,
            mt._search_edit,
            mt._cb_keyboard_only,
        )
        for widget in checked_widgets:
            assert widget.height() >= widget.sizeHint().height(), (
                f"Widget achatado em 680x480: {widget} "
                f"({widget.height()} < {widget.sizeHint().height()})"
            )

        assert mt._table.height() >= 180
        scroll_body = mt._scroll.widget()
        assert scroll_body is not None
        assert scroll_body.width() <= mt._scroll.viewport().width()

        # Toolbar da timeline não pode sobrepor a tabela
        tl_parent = mt._toolbar_host.parentWidget()
        assert tl_parent is not None
        tb_rect = _rect_in(mt._toolbar_host, tl_parent)
        tbl_rect = _rect_in(mt._table, tl_parent)
        assert not tb_rect.intersects(tbl_rect)
        assert tb_rect.bottom() < tbl_rect.top()

        # Cabeçalho principal não pode sobrepor a pilha de páginas
        central = win.centralWidget()
        assert central is not None
        hdr_rect = _rect_in(win._header_host, central)
        stk_rect = _rect_in(win._stack, central)
        assert not hdr_rect.intersects(stk_rect)
        assert hdr_rect.bottom() < stk_rect.top()

        # Troca dinâmica de texto (contagem regressiva) mantém barra sem invadir cards
        mt.set_runtime_state(
            recording=False,
            playback_state="idle",
            countdown_kind="record",
            countdown_left=3,
        )
        for _ in range(3):
            qt_app.processEvents()
        body = mt._scroll.widget()
        assert body is not None
        top_rect = _rect_in(mt._top_bar_host, body)
        cards_rect = _rect_in(mt._cards_container, body)
        assert not top_rect.intersects(cards_rect)
        assert top_rect.bottom() < cards_rect.top()

        # [S1] Recolher cards esconde Capturar + Reprodução e atualiza config
        mt.set_cards_collapsed(True, emit=True)
        qt_app.processEvents()
        assert mt._cards_container.isHidden() is True
        assert win._config.macro_cards_collapsed is True

        mt.set_cards_collapsed(False, emit=True)
        qt_app.processEvents()
        assert mt._cards_container.isHidden() is False
        assert win._config.macro_cards_collapsed is False

        win._editor.mark_saved()
    finally:
        win.shutdown()
        win.close()


def test_v2_2_macros_folder_migration_save_by_name_and_reopen(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Valida migração automática de macros legadas, Salvar pelo Nome de Reprodução e reabertura [S4]."""
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    legacy_dir.mkdir()

    # Macro legada simulando %APPDATA%\Macker\macros\JogarComidaClubex.macker.json
    legacy_doc = MacroDocument(
        name="JogarComidaClubex",
        keyboard_actions=[
            KeyboardAction(
                id="kb-leg", vk_code=0x45, scan_code=18, key_name="E", start_ms=0, duration_ms=120
            )
        ],
    )
    save_macro_to_library(legacy_doc, directory=legacy_dir)

    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    win1 = MainWindow(enable_hooks=False)
    try:
        # 1. Migração automática no boot + leitura no combo e no PiP
        assert (lib_dir / "JogarComidaClubex.macker.json").exists()
        combo_items = [
            win1._macro_tab._library_combo.itemText(i)
            for i in range(win1._macro_tab._library_combo.count())
        ]
        assert "JogarComidaClubex" in combo_items

        # 2. Carrega da pasta, altera o Nome em REPRODUÇÃO e clica Salvar
        win1._on_load_from_library(str(lib_dir / "JogarComidaClubex.macker.json"))
        assert win1._editor.document.name == "JogarComidaClubex"

        win1._macro_tab._name_edit.setText("Farm Clubex v2")
        win1._on_save_macro()

        expected_saved = lib_dir / "Farm Clubex v2.macker.json"
        assert expected_saved.exists()
        assert win1._current_macro_path == expected_saved
        assert win1._config.last_macro_path == str(expected_saved)

        # Recolhe cards para testar persistência junto com last_macro_path
        win1._macro_tab.set_cards_collapsed(True, emit=True)
    finally:
        win1.shutdown()
        win1.close()

    # 3. Nova sessão reabre automaticamente "Farm Clubex v2" [S4] e estado recolhido [S1]
    win2 = MainWindow(enable_hooks=False)
    try:
        assert win2._editor.document.name == "Farm Clubex v2"
        assert win2._current_macro_path == lib_dir / "Farm Clubex v2.macker.json"
        assert win2._macro_tab.is_cards_collapsed() is True
        assert win2._macro_tab._rename_macro_btn.isEnabled() is True
        assert win2._macro_tab._delete_macro_btn.isEnabled() is True
    finally:
        win2.shutdown()
        win2.close()


def test_v2_3_stable_combo_deferred_refresh_pip_no_duplicates_and_duplicate_button(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    lib_dir.mkdir()
    save_macro_to_library(MacroDocument(name="Alpha"), directory=lib_dir)
    save_macro_to_library(MacroDocument(name="Beta"), directory=lib_dir)

    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    win = MainWindow(enable_hooks=False)
    try:
        mt = win._macro_tab
        combo = mt._library_combo
        assert isinstance(combo, StableComboBox)
        assert combo.view().hasAutoScroll() is False
        assert (
            combo.view().verticalScrollMode()
            == QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        assert qt_app.isEffectEnabled(Qt.UIEffect.UI_AnimateCombo) is False

        # Wheel com popup fechado não deve trocar a seleção
        combo.setCurrentIndex(1)
        wheel_ev = QWheelEvent(
            QPoint(10, 10),
            QPoint(10, 10),
            QPoint(0, -120),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(combo, wheel_ev)
        assert combo.currentIndex() == 1

        # Refresh enquanto popup está aberto deve ser adiado até fechar
        combo.showPopup()
        assert combo.is_popup_open() is True
        extra_path = save_macro_to_library(MacroDocument(name="Gamma"), directory=lib_dir)
        new_entries = [
            LibraryMacroEntry(name="Alpha", path=lib_dir / "Alpha.macker.json"),
            LibraryMacroEntry(name="Beta", path=lib_dir / "Beta.macker.json"),
            LibraryMacroEntry(name="Gamma", path=extra_path),
        ]
        mt.set_library_entries(new_entries, current_path=str(lib_dir / "Alpha.macker.json"))
        assert combo.count() == 3  # Ainda não recarregou com popup aberto

        combo.hidePopup()
        for _ in range(3):
            qt_app.processEvents()
        assert combo.count() == 4
        assert [combo.itemText(i) for i in range(combo.count())] == [
            "Macros salvas...",
            "Alpha",
            "Beta",
            "Gamma",
        ]

        # PiP não deve duplicar a macro atual na lista quando salva em macros/
        win._on_load_from_library(str(lib_dir / "Beta.macker.json"))
        pip_combo = win._pip._macro_lib_combo
        pip_items = [pip_combo.itemText(i) for i in range(pip_combo.count())]
        assert pip_items == ["Alpha", "Beta", "Gamma"]
        assert pip_combo.currentText() == "Beta"

        # PiP com macro nova não salva mostra entrada temporária sem duplicatas
        win._on_new_macro()
        pip_items_new = [pip_combo.itemText(i) for i in range(pip_combo.count())]
        assert pip_items_new == ["Nova Macro", "Alpha", "Beta", "Gamma"]

        # Botão duplicar cria cópia em 1 clique sem alterar a macro original
        win._on_load_from_library(str(lib_dir / "Alpha.macker.json"))
        assert mt._duplicate_macro_btn.isEnabled() is True
        mt._duplicate_macro_btn.click()
        qt_app.processEvents()

        copy_file = lib_dir / "Alpha (Cópia).macker.json"
        assert copy_file.exists()
        assert (lib_dir / "Alpha.macker.json").exists()
        assert win._current_macro_path == lib_dir / "Alpha.macker.json"
    finally:
        win.shutdown()
        win.close()


def test_v2_3_autoclicker_10ms_hover_tooltip_and_multi_themes(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    win = MainWindow(enable_hooks=False)
    try:
        ct = win._clicker_tab
        ct._ms_spin.setValue(5)
        qt_app.processEvents()
        assert ct._ms_spin.value() == 5
        assert ct._effective_label.text() == "10 ms (mínimo)  •  ~100.0/s"
        assert ct._effective_label.property("clamped") == "true"
        assert ct._ms_spin.property("clamped") == "true"
        assert ct._ms_spin.toolTip() == CLAMPED_INTERVAL_TOOLTIP
        assert ct._effective_label.toolTip() == CLAMPED_INTERVAL_TOOLTIP
        assert win._pip._clicker_summary.property("clamped") == "true"
        assert win._pip._clicker_summary.toolTip() == CLAMPED_INTERVAL_TOOLTIP

        ct._ms_spin.setValue(0)
        qt_app.processEvents()
        assert ct._ms_spin.value() == 0
        assert ct._effective_label.text() == "10 ms (mínimo)  •  ~100.0/s"

        ct._ms_spin.setValue(25)
        qt_app.processEvents()
        assert ct._effective_label.text() == "25 ms  •  ~40.0/s"
        assert ct._effective_label.property("clamped") == "false"
        assert ct._ms_spin.property("clamped") == "false"
        assert ct._ms_spin.toolTip() != CLAMPED_INTERVAL_TOOLTIP
        assert win._pip._clicker_summary.property("clamped") == "false"
        assert win._pip._clicker_summary.toolTip() == ""

        # Valida seleção de todos os 8 temas no SettingsTab, MainWindow, HUD e KeyEditDialog
        theme_combo = win._settings_tab._theme_combo
        assert theme_combo.count() == len(VALID_THEMES)
        for idx in range(theme_combo.count()):
            theme_combo.setCurrentIndex(idx)
            qt_app.processEvents()
            expected = str(theme_combo.itemData(idx))
            assert win._theme == expected
            assert win._hud._theme == expected
            assert is_dark_theme(win._theme) is (expected != "light")

        dlg = KeyEditDialog(win, theme=win._theme)
        dlg.close()
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()


def test_ui_smoke_fusion_and_watcher_no_probe_loop(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert qt_app.property("macker_base_style") == "fusion"

    cfg_file = tmp_path / "config.json"
    legacy_dir = tmp_path / "legacy_macros"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    clear_default_macros_dir_cache()

    win = MainWindow(enable_hooks=False)
    try:
        dir_changes: list[str] = []
        win._macros_watcher.directoryChanged.connect(dir_changes.append)

        win._refresh_macro_library()
        qt_app.processEvents()
        from PySide6.QtTest import QTest

        QTest.qWait(150)
        qt_app.processEvents()

        assert dir_changes == []
        macros_dir = tmp_path / "macros"
        assert macros_dir.is_dir()
        assert list(macros_dir.glob(".macker_write_probe*")) == []
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_v3_3_e2e_i18n_library_profiles_and_command_palette(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from macker.core.i18n import set_language
    from macker.core.storage import save_config
    from macker.models import AppConfig, AppProfile

    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    clear_default_macros_dir_cache()
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    macro_p = save_macro_to_library(
        MacroDocument(name="RaidCombo", tags=["boss"]),
        directory=lib_dir,
        category="RPG",
        extension=".macker",
    )
    save_config(
        AppConfig(
            profiles=[
                AppProfile.create_default(),
                AppProfile(id="rpg", name="RPG Mode", macro_category="RPG", theme="nord"),
            ]
        ),
        cfg_file,
    )

    set_language("pt_BR")
    win = MainWindow(enable_hooks=False)
    try:
        win.show()
        # 1. Favorito + tags salvos fora de macros/
        win._on_toggle_favorite_macro(str(macro_p), True)
        assert (tmp_path / "library_meta.json").is_file()
        assert not (lib_dir / "library_meta.json").exists()

        # 2. Execução via CommandRegistry (Perfil + Tema + Idioma)
        cmds = {c.id: c for c in win._command_registry.collect()}
        cmds["profile:rpg"].action()
        assert win._config.active_profile_id == "rpg"
        assert win._theme == "nord"
        cmds["lang:en_US"].action()
        assert win._config.language == "en_US"
        assert win._macro_tab._record_btn.text() == "Record"

        # 3. Geometria 680x480 em en_US e pt_BR
        for lang in ("en_US", "pt_BR"):
            win._on_language_changed(lang)
            win.resize(680, 480)
            qt_app.processEvents()
            hdr_rect = _rect_in(win._header_host, win)
            stk_rect = _rect_in(win._stack, win)
            assert hdr_rect.bottom() < stk_rect.top()
            mt = win._macro_tab
            assert mt._table.height() >= 180
            scroll_body = mt._scroll.widget()
            assert scroll_body is not None
            assert scroll_body.width() <= mt._scroll.viewport().width()

        assert win._macro_tab._record_btn.text() == "Gravar"
    finally:
        set_language("pt_BR")
        win._force_quit = True
        win.shutdown()
        win.close()
        qt_app.processEvents()
        clear_default_macros_dir_cache()
