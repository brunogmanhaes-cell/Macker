"""Testes de regressão da Fase 4 (Auditoria v2.3.1): interface gráfica, widgets, overlays e MainWindow."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QInputDialog,
    QMessageBox,
)

from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.library import clear_default_macros_dir_cache, save_macro_to_library
from macker.core.recorder import MacroRecorderService
from macker.core.storage import load_macro
from macker.models import (
    AutoClickerConfig,
    AutoClickerPreset,
    CaptureFilters,
    HotkeyBinding,
    HotkeyConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    TargetWindowConfig,
)
from macker.native.win32_hooks import RawKeyboardEvent
from macker.native.win32_window import WindowInfo
from macker.ui.autoclicker_tab import CLAMPED_INTERVAL_TOOLTIP
from macker.ui.flow_layout import FlowContainer
from macker.ui.key_edit_dialog import KeyEditDialog
from macker.ui.live_hud import LiveHudOverlay
from macker.ui.main_window import MainWindow
from macker.ui.settings_tab import SettingsTab
from macker.ui.stable_combo import StableComboBox
from macker.ui.theme import _QSS_ICON_CACHE, _ensure_qss_indicator_icons
from macker.ui.timeline_model import TimelineTableModel


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_isolated_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[MainWindow, Path, Path]:
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    clear_default_macros_dir_cache()
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    win = MainWindow(enable_hooks=False)
    return win, cfg_file, lib_dir


class _FakeHookMgr:
    def __init__(self) -> None:
        self.listeners: list = []
        self.capture_cb = None

    def add_keyboard_listener(self, cb) -> None:
        self.listeners.append(cb)

    def remove_keyboard_listener(self, cb) -> None:
        if cb in self.listeners:
            self.listeners.remove(cb)

    def set_key_capture_callback(self, cb) -> None:
        self.capture_cb = cb

    def emit(self, ev: RawKeyboardEvent) -> None:
        if self.capture_cb is not None:
            self.capture_cb(ev)
            if ev.is_down:
                return
        for cb in list(self.listeners):
            cb(ev)


def test_stable_combo_resets_popup_open_on_external_hide_and_empty_combo(qt_app) -> None:
    empty_combo = StableComboBox()
    empty_combo.showPopup()
    assert empty_combo.is_popup_open() is False

    combo = StableComboBox()
    combo.addItem("Item A", "a")
    combo.addItem("Item B", "b")
    hidden_count = 0

    def _on_hidden() -> None:
        nonlocal hidden_count
        hidden_count += 1

    combo.popup_hidden.connect(_on_hidden)
    combo.showPopup()
    assert combo.is_popup_open() is True

    # Simula fechamento externo do popup (Alt+Tab / clique fora) ocultando o container popup sem hidePopup()
    popup = combo.view().window()
    if popup is not combo and popup is not None:
        popup.hide()
    else:
        combo.view().hide()
    qt_app.processEvents()
    assert combo.is_popup_open() is False
    assert hidden_count == 1

    # Chamar hidePopup() depois não deve emitir popup_hidden duplicado
    combo.hidePopup()
    assert hidden_count == 1


def test_settings_tab_switching_capture_button_keeps_second_active_and_cancels_on_hide(
    qt_app,
) -> None:
    hooks = _FakeHookMgr()
    hk = GlobalHotkeyManager(hooks, HotkeyConfig())  # type: ignore[arg-type]
    pause_states: list[bool] = []
    tab = SettingsTab(
        hotkey_manager=hk,  # type: ignore[arg-type]
        use_hook_capture=True,
        on_capture_state_changed=pause_states.append,
    )
    try:
        btn0 = tab._rows[0][1]
        btn1 = tab._rows[1][1]

        btn0.click()
        qt_app.processEvents()
        assert btn0.isChecked() is True
        assert hooks.capture_cb is not None

        # Clicar no 2o botão cancela o 1o ANTES e mantém hooks.capture_cb ativo para o 2o!
        btn1.click()
        qt_app.processEvents()
        assert btn0.isChecked() is False
        assert btn1.isChecked() is True
        assert hooks.capture_cb is not None

        hooks.emit(RawKeyboardEvent(True, 0x71, 60, False, 1.0))  # F2
        qt_app.processEvents()
        assert btn1.binding is not None
        assert btn1.binding.vk_code == 0x71

        # Ocultar SettingsTab (quando visível) cancela qualquer captura ativa
        tab.show()
        qt_app.processEvents()
        btn0.click()
        qt_app.processEvents()
        assert btn0.isChecked() is True
        tab.hide()
        qt_app.processEvents()
        assert btn0.isChecked() is False
        assert hooks.capture_cb is None
    finally:
        hk.close()
        tab.close()


def test_main_window_busy_locks_settings_and_macro_tabs_and_guards_file_ops(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, lib_dir = _make_isolated_window(tmp_path, monkeypatch)
    try:
        alpha = save_macro_to_library(MacroDocument(name="Alpha"), directory=lib_dir)
        beta = save_macro_to_library(MacroDocument(name="Beta"), directory=lib_dir)
        win._on_load_from_library(str(alpha))
        assert win._current_macro_path == alpha

        # Simula AutoClicker rodando
        monkeypatch.setattr(
            type(win._autoclicker),
            "is_running",
            property(lambda _s: True),
        )
        win._on_autoclicker_state_changed("running")
        qt_app.processEvents()

        # SettingsTab atalhos travados enquanto outra operação roda (AUD2-03)
        assert win._settings_tab._clear_all_btn.isEnabled() is False
        assert all(not btn.isEnabled() for _, btn, _ in win._settings_tab._rows)
        assert all(not cbtn.isEnabled() for _, _, cbtn in win._settings_tab._rows)

        # MacroTab controles de arquivo e gravação/execução travados
        assert win._macro_tab._record_btn.isEnabled() is False
        assert win._macro_tab._play_btn.isEnabled() is False
        assert win._macro_tab._new_btn.isEnabled() is False
        assert win._macro_tab._open_btn.isEnabled() is False
        assert win._macro_tab._save_btn.isEnabled() is False
        assert win._macro_tab._library_combo.isEnabled() is False

        # _on_new_macro / _on_load_from_library bloqueados e combo revertido
        win._macro_tab._library_combo.setCurrentIndex(2)
        win._on_load_from_library(str(beta))
        assert win._current_macro_path == alpha
        assert win._macro_tab._library_combo.currentData() == str(alpha)
        win._on_new_macro()
        assert win._current_macro_path == alpha

        # AUD-56: EventNotFoundError no editor não propaga na UI
        hints: list[str] = []
        win._macro_tab.status_hint.connect(hints.append)
        doc_kb = MacroDocument(
            name="KB",
            keyboard_actions=[
                KeyboardAction(id="kb-x", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=50)
            ],
        )
        win._macro_tab.load_document_into_ui(doc_kb, dirty=False)
        idx = win._macro_tab._model.index(0, 0)
        win._macro_tab._table.setCurrentIndex(idx)
        win._macro_tab._table.selectionModel().select(idx, win._macro_tab._table.selectionModel().SelectionFlag.ClearAndSelect | win._macro_tab._table.selectionModel().SelectionFlag.Rows)

        # Libera busy para testar KeyEditDialog + EventNotFoundError
        monkeypatch.setattr(
            type(win._autoclicker),
            "is_running",
            property(lambda _s: False),
        )
        win._on_autoclicker_state_changed("idle")
        win._editor.document.keyboard_actions.clear()
        monkeypatch.setattr(
            KeyEditDialog,
            "exec",
            lambda _self: KeyEditDialog.DialogCode.Accepted,
        )
        win._macro_tab._on_edit_selected()
        assert any("não encontrada" in h.lower() or "nao encontrada" in h.lower() for h in hints)

        # AUD-56: KeyEditDialog pausa hotkeys durante todo o ciclo de vida
        pause_events: list[bool] = []
        dlg = KeyEditDialog(win, on_capture_state_changed=pause_events.append)
        assert pause_events == [True]
        dlg.done(0)
        assert pause_events == [True, False]
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()


def test_macro_tab_shortcuts_do_not_fire_from_other_tabs_and_search_clears_on_load(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, _lib = _make_isolated_window(tmp_path, monkeypatch)
    try:
        mt = win._macro_tab
        doc1 = MacroDocument(
            name="ShortTest",
            keyboard_actions=[
                KeyboardAction(id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100),
                KeyboardAction(id="kb-2", vk_code=0x20, scan_code=57, key_name="Space", start_ms=200, duration_ms=50),
            ],
        )
        mt.load_document_into_ui(doc1, dirty=False)

        # AUD-47: filtro de busca ativo desabilita mover para cima/baixo
        mt._search_edit.setText("Space")
        qt_app.processEvents()
        idx = mt._model.index(0, 0)
        mt._table.selectionModel().select(
            idx,
            mt._table.selectionModel().SelectionFlag.ClearAndSelect
            | mt._table.selectionModel().SelectionFlag.Rows,
        )
        assert mt._up_btn.isEnabled() is False
        assert mt._down_btn.isEnabled() is False

        # AUD2-04: atalhos Delete / Undo não disparam quando MacroTab está oculta em outra aba
        win._switch_page(1)
        qt_app.processEvents()
        mt._delete_shortcut.activated.emit()
        mt._undo_shortcut.activated.emit()
        assert len(win._editor.document.keyboard_actions) == 2

        # AUD2-11: load_document_into_ui limpa a caixa de pesquisa
        doc2 = MacroDocument(
            name="Doc2",
            keyboard_actions=[
                KeyboardAction(id="kb-9", vk_code=0x41, scan_code=30, key_name="A", start_ms=0, duration_ms=50),
            ],
        )
        mt.load_document_into_ui(doc2, dirty=False)
        assert mt._search_edit.text() == ""
        assert mt._model.rowCount() == 1
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()


def test_countdown_recovers_ui_when_player_play_returns_false(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, _lib = _make_isolated_window(tmp_path, monkeypatch)
    try:
        doc = MacroDocument(
            name="NonEmpty",
            keyboard_actions=[
                KeyboardAction(id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100),
            ],
        )
        win._macro_tab.load_document_into_ui(doc, dirty=False)
        win._config.countdown_s = 1
        win._config.show_hud = True

        monkeypatch.setattr(win._player, "play", lambda *a, **kw: False)
        win._start_countdown("play")
        assert win._countdown_kind == "play"
        assert win._hud.isVisible() is True

        win._on_countdown_tick()
        qt_app.processEvents()
        assert win._countdown_kind is None
        assert win._current_pill_state == "idle"
        assert win._current_pill_text == "PRONTO"
        assert win._hud.isVisible() is False
        assert win._macro_tab._is_busy is False

        monkeypatch.setattr(win._autoclicker, "start", lambda *a, **kw: False)
        win._toggle_autoclicker()
        assert win._current_pill_state == "idle"
        assert win._current_pill_text == "PRONTO"
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()


def test_close_event_stops_active_services_before_prompt_and_survives_config_oserror(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, _lib = _make_isolated_window(tmp_path, monkeypatch)
    stopped_before_prompt: list[bool] = []

    monkeypatch.setattr(win._recorder, "handle_keyboard_event", lambda *a: None)
    win._recorder.start(CaptureFilters())
    assert win._recorder.is_recording is True
    win._editor.mark_dirty()

    def _fake_question(*args, **kwargs):
        stopped_before_prompt.append(not win._recorder.is_recording)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", _fake_question)
    monkeypatch.setattr(
        "macker.ui.main_window.save_config",
        lambda *_a, **_kw: (_ for _ in ()).throw(PermissionError("disk locked")),
    )

    ev = QCloseEvent()
    win.closeEvent(ev)
    assert stopped_before_prompt == [True]
    assert ev.isAccepted() is True


def test_key_edit_dialog_and_macro_tab_preserve_values_above_1h(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, _lib = _make_isolated_window(tmp_path, monkeypatch)
    try:
        long_action = KeyboardAction(
            id="kb-long",
            vk_code=0x57,
            scan_code=17,
            key_name="W",
            start_ms=4_000_000,
            duration_ms=5_000_000,
        )
        dlg = KeyEditDialog(win, action=long_action)
        vals = dlg.get_values()
        assert vals["start_ms"] == 4_000_000
        assert vals["duration_ms"] == 5_000_000
        dlg.close()

        long_doc = MacroDocument(
            name="LongMacro",
            playback_repeat=250_000,
            cycle_delay_ms=1_000_000,
            capture_filters=CaptureFilters(mouse_move_throttle_ms=750),
            keyboard_actions=[long_action],
        )
        win._macro_tab.set_capture_filters(long_doc.capture_filters)
        win._macro_tab.load_document_into_ui(long_doc, dirty=False)
        assert win._macro_tab._repeat_spin.value() == 250_000
        assert win._macro_tab._cycle_delay_spin.value() == 1_000_000
        assert win._macro_tab._throttle_spin.value() == 750
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()


def test_recording_undoable_empty_recording_preserves_doc_and_save_confirms_overwrite(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, lib_dir = _make_isolated_window(tmp_path, monkeypatch)
    try:
        # Carrega macro dirty com W
        doc_orig = MacroDocument(
            name="Beta",
            keyboard_actions=[
                KeyboardAction(id="kb-w", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100),
            ],
        )
        beta_path = save_macro_to_library(doc_orig, directory=lib_dir)
        win._on_load_from_library(str(beta_path))
        win._editor.mark_dirty()

        # Gravação vazia NÃO destrói W nem limpa dirty (AUD-57)
        rec_flag = [True]
        monkeypatch.setattr(
            type(win._recorder),
            "is_recording",
            property(lambda _s: rec_flag[0]),
        )

        def _fake_stop_empty() -> MacroDocument:
            rec_flag[0] = False
            return MacroDocument(name="Beta")

        monkeypatch.setattr(win._recorder, "stop", _fake_stop_empty)
        win._stop_recording()
        assert [a.key_name for a in win._editor.document.keyboard_actions] == ["W"]
        assert win._editor.is_dirty is True

        # Gravação não-vazia empilha no undo permitindo Ctrl+Z (AUD-57)
        rec_flag[0] = True

        def _fake_stop_space() -> MacroDocument:
            rec_flag[0] = False
            return MacroDocument(
                name="Beta",
                keyboard_actions=[
                    KeyboardAction(id="kb-s", vk_code=0x20, scan_code=57, key_name="Space", start_ms=0, duration_ms=50)
                ],
            )

        monkeypatch.setattr(win._recorder, "stop", _fake_stop_space)
        win._stop_recording()
        assert [a.key_name for a in win._editor.document.keyboard_actions] == ["Space"]
        assert win._editor.can_undo is True
        win._macro_tab._on_undo()
        assert [a.key_name for a in win._editor.document.keyboard_actions] == ["W"]

        # AUD-58: Salvar por cima de outro arquivo existente exige confirmação
        alpha_doc = MacroDocument(
            name="Alpha",
            keyboard_actions=[
                KeyboardAction(id="kb-a", vk_code=0x41, scan_code=30, key_name="A", start_ms=0, duration_ms=40)
            ],
        )
        alpha_path = save_macro_to_library(alpha_doc, directory=lib_dir)
        win._macro_tab._name_edit.setText("Alpha")
        prompts: list[str] = []

        def _deny_overwrite(*args, **kwargs):
            prompts.append(str(args[2] if len(args) > 2 else ""))
            return QMessageBox.StandardButton.No

        monkeypatch.setattr(QMessageBox, "question", _deny_overwrite)
        win._on_save_macro()
        assert len(prompts) == 1
        assert load_macro(alpha_path).keyboard_actions[0].key_name == "A"

        # Salvar arquivo externo mantém caminho externo se o nome não mudar
        ext_path = tmp_path / "external_custom.macker.json"
        save_macro_to_library(alpha_doc, name="ExternalCustom", directory=tmp_path)
        (tmp_path / "ExternalCustom.macker.json").replace(ext_path)
        win._current_macro_path = ext_path
        win._macro_tab._name_edit.setText("Alpha")
        win._on_save_macro()
        assert win._current_macro_path == ext_path
        assert load_macro(ext_path).keyboard_actions[0].key_name == "W"
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()


def test_refresh_target_windows_keeps_exact_hwnd_and_syncs_config(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, _lib = _make_isolated_window(tmp_path, monkeypatch)
    try:
        windows_run1 = [
            WindowInfo(hwnd=101, title="GitHub", process_name="chrome.exe", pid=10),
            WindowInfo(hwnd=102, title="YouTube", process_name="chrome.exe", pid=10),
        ]
        monkeypatch.setattr(
            "macker.ui.main_window.list_visible_windows", lambda **_kw: windows_run1
        )
        win._config.target_window = TargetWindowConfig(
            mode="window", hwnd=101, process_name="chrome.exe", window_title="GitHub", resume_delay_ms=350
        )
        win._refresh_target_windows(preserve_saved=True)
        assert win._target_combo.currentData().hwnd == 101
        assert win._config.target_window.hwnd == 101

        # Reinício da janela alvo: hwnd=101 não existe mais, escolhe por (process_name, title)
        windows_run2 = [
            WindowInfo(hwnd=202, title="GitHub - Pull Requests", process_name="chrome.exe", pid=20),
            WindowInfo(hwnd=203, title="YouTube", process_name="chrome.exe", pid=20),
        ]
        monkeypatch.setattr(
            "macker.ui.main_window.list_visible_windows", lambda **_kw: windows_run2
        )
        win._refresh_target_windows(preserve_saved=True)
        assert win._target_combo.currentData().hwnd == 202
        assert win._config.target_window.hwnd == 202
        assert win._config.target_window.resume_delay_ms == 350
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()


def test_restart_as_admin_confirms_dirty_and_releases_hooks_first(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    clear_default_macros_dir_cache()
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    win = MainWindow(
        enable_hooks=False,
        on_release_single_instance=lambda: order.append("release_mutex"),
    )
    try:
        win._editor.mark_dirty()
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.No)
        monkeypatch.setattr(
            "macker.ui.main_window.restart_as_admin",
            lambda **_kw: (order.append("restart_as_admin"), True)[-1],
        )
        win._on_restart_as_admin()
        assert order == []

        orig_shutdown = win.shutdown
        monkeypatch.setattr(win, "shutdown", lambda: (order.append("shutdown"), orig_shutdown())[1])
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
        monkeypatch.setattr(QApplication, "quit", lambda: order.append("quit"))
        win._on_restart_as_admin()
        assert order == ["shutdown", "release_mutex", "restart_as_admin", "quit"]

        # AUD-60: _on_theme_changed agenda save_config
        win._on_theme_changed("light")
        assert win._save_timer.isActive() is True
    finally:
        win.close()


def test_delete_all_of_selected_key_distinguishes_enter_and_numenter(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, _lib = _make_isolated_window(tmp_path, monkeypatch)
    try:
        mt = win._macro_tab
        doc = MacroDocument(
            name="EnterSplit",
            keyboard_actions=[
                KeyboardAction(id="kb-ent", vk_code=0x0D, scan_code=0x1C, extended=False, key_name="Enter", start_ms=0, duration_ms=50),
                KeyboardAction(id="kb-num", vk_code=0x0D, scan_code=0x1C, extended=True, key_name="NumEnter", start_ms=100, duration_ms=50),
            ],
        )
        mt.load_document_into_ui(doc, dirty=False)
        idx = mt._model.index(1, 0)
        mt._table.selectionModel().select(
            idx,
            mt._table.selectionModel().SelectionFlag.ClearAndSelect
            | mt._table.selectionModel().SelectionFlag.Rows,
        )
        mt._table.setCurrentIndex(idx)

        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
        mt._on_delete_all_of_selected_key()
        assert [a.id for a in win._editor.document.keyboard_actions] == ["kb-ent"]
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()


def test_autoclicker_tab_resets_preset_on_manual_edit_and_confirms_case_insensitive_overwrite(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, _lib = _make_isolated_window(tmp_path, monkeypatch)
    try:
        ct = win._clicker_tab
        ct.set_presets(
            [
                AutoClickerPreset(
                    name="Turbo",
                    config=AutoClickerConfig(milliseconds=50, jitter_ms=0),
                )
            ]
        )
        assert ct.apply_preset_by_name("TURBO") is True
        assert ct._preset_combo.currentIndex() == 1
        assert ct._del_preset_btn.isEnabled() is True

        # Edição manual divergiu do preset -> volta para "Personalizado"
        ct._ms_spin.setValue(80)
        qt_app.processEvents()
        assert ct._preset_combo.currentIndex() == 0
        assert ct._del_preset_btn.isEnabled() is False

        # Salvar "turbo" com colisão case-insensitive pede confirmação
        asked: list[str] = []
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("turbo", True))

        def _deny(*args, **kwargs):
            asked.append(str(args[2] if len(args) > 2 else ""))
            return QMessageBox.StandardButton.No

        monkeypatch.setattr(QMessageBox, "question", _deny)
        ct._on_save_preset()
        assert len(asked) == 1
        assert ct.get_presets()[0].config.milliseconds == 50

        # AUD-27 UI tooltip em click_hold_ms=0
        ct._hold_ms_spin.setValue(0)
        qt_app.processEvents()
        assert "10 ms" in ct._hold_ms_spin.toolTip()
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()


def test_pip_close_event_restores_main_window_and_clamps_edge_position(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, _lib = _make_isolated_window(tmp_path, monkeypatch)
    try:
        win.enter_pip_mode("macro")
        assert win._pip_active is True

        ev = QCloseEvent()
        win._pip.closeEvent(ev)
        qt_app.processEvents()
        assert ev.isAccepted() is False
        assert win._pip_active is False
        assert win.isVisible() is True

        primary = QApplication.primaryScreen()
        assert primary is not None
        geo = primary.availableGeometry()
        win._pip.move_to_safe_position(geo.left() - 25, geo.top() + 50)
        assert win._pip.x() == geo.left()
        assert win._pip.y() == geo.top() + 50
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()


def test_timeline_live_feed_stays_incremental_when_held_key_releases(qt_app) -> None:
    now = 1.0
    rec = MacroRecorderService(clock=lambda: now)
    model = TimelineTableModel()
    rec.start(CaptureFilters(record_keyboard=True, record_mouse_buttons=False, record_mouse_movement=False))

    rec.handle_keyboard_event(RawKeyboardEvent(True, 0x57, 17, False, 1.000))
    now = 1.150
    model.set_live_snapshot(rec.get_live_snapshot())
    resets = model._reset_count
    assert resets == 1

    now = 1.300
    model.set_live_snapshot(rec.get_live_snapshot())
    assert model._reset_count == resets

    # Solta W -> mesmo item_id migrando de LiveKeyHold para KeyboardAction sem reset!
    rec.handle_keyboard_event(RawKeyboardEvent(False, 0x57, 17, False, 1.400))
    now = 1.450
    model.set_live_snapshot(rec.get_live_snapshot())
    assert model._reset_count == resets
    assert model._incremental_updates >= 2
    assert model.rowCount() == 1
    assert model.item_at(0).editable is True  # type: ignore[union-attr]
    rec.stop()


def test_position_picker_alt_f4_emits_cancelled_and_resumes_hotkeys(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, _lib = _make_isolated_window(tmp_path, monkeypatch)
    try:
        win._start_pick_location()
        assert win._hotkeys._paused is True
        assert win._picker_overlay.isVisible() is True

        win._picker_overlay.close()
        qt_app.processEvents()
        assert win._hotkeys._paused is False
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()


def test_live_hud_uses_target_screen_flow_container_skips_invisible_and_theme_icon_cache_atomic(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # AUD-68
    from PySide6.QtGui import QGuiApplication

    hud = LiveHudOverlay()
    screen_queries: list[QPoint] = []
    primary = QApplication.primaryScreen()
    orig_screen_at = QGuiApplication.screenAt

    def _spy_screen_at(pt: QPoint):
        screen_queries.append(pt)
        return primary or orig_screen_at(pt)

    monkeypatch.setattr(QGuiApplication, "screenAt", staticmethod(_spy_screen_at))
    hud.show_status("REC", "recording", anchor_point=QPoint(120, 80))
    assert QPoint(120, 80) in screen_queries
    hud.close()

    # AUD-69
    fc = FlowContainer()
    fc.resize(300, 100)
    assert fc.isVisible() is False
    fc.sync_height()
    assert fc.flow_layout.sizeHint() == fc.flow_layout.minimumSize()

    # AUD-71
    _QSS_ICON_CACHE.clear()
    cfg_path = tmp_path / "cfg" / "config.json"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_path)
    icons1 = _ensure_qss_indicator_icons("dark")
    assert icons1
    check_path = Path(icons1["check"])
    assert check_path.parent == cfg_path.parent / "cache" / "qss_icons"
    assert list(check_path.parent.glob("*.tmp")) == []
    mtime1 = check_path.stat().st_mtime_ns

    _QSS_ICON_CACHE.clear()
    icons2 = _ensure_qss_indicator_icons("dark")
    assert Path(icons2["check"]).stat().st_mtime_ns == mtime1


def test_capture_filters_saved_in_macro_and_not_clobbered_on_boot(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    clear_default_macros_dir_cache()
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    win1 = MainWindow(enable_hooks=False)
    try:
        win1._macro_tab._cb_mouse_move.setChecked(False)
        win1._macro_tab._name_edit.setText("NoMove")
        win1._on_save_macro()
        saved_path = lib_dir / "NoMove.macker.json"
        assert load_macro(saved_path).capture_filters.record_mouse_movement is False

        # Usuário reativa movimento globalmente depois sem re-salvar a macro
        win1._macro_tab._cb_mouse_move.setChecked(True)
        win1._flush_config_to_disk()
    finally:
        win1._force_quit = True
        win1.shutdown()
        win1.close()

    # Reboot: _reopen_last_macro NÃO pode sobrescrever capture_filters globais da UI (AUD2-12)
    win2 = MainWindow(enable_hooks=False)
    try:
        assert win2._current_macro_path == lib_dir / "NoMove.macker.json"
        assert win2._macro_tab._cb_mouse_move.isChecked() is True
    finally:
        win2._force_quit = True
        win2.shutdown()
        win2.close()


def test_corrupt_library_macro_reverts_combo_and_dirty_rename_preserves_memory_edits(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win, _cfg, lib_dir = _make_isolated_window(tmp_path, monkeypatch)
    try:
        orig_path = save_macro_to_library(MacroDocument(name="Orig"), directory=lib_dir)
        corrupt_path = lib_dir / "Broken.macker.json"
        corrupt_path.write_text("{corrupt json", encoding="utf-8")

        win._on_load_from_library(str(orig_path))
        win._refresh_macro_library()

        # AUD2-13: falha ao abrir Broken reverte o combo para Orig
        monkeypatch.setattr(QMessageBox, "critical", lambda *a, **kw: QMessageBox.StandardButton.Ok)
        broken_idx = win._macro_tab._library_combo.findData(str(corrupt_path))
        assert broken_idx >= 0
        win._macro_tab._library_combo.setCurrentIndex(broken_idx)
        win._on_load_from_library(str(corrupt_path))
        assert win._macro_tab._library_combo.currentData() == str(orig_path)

        # AUD2-14: editar Orig em memória (dirty) e renomear para Renamed preserva edições em memória no disco
        win._editor.add_keyboard_action(
            vk_code=0x45,
            scan_code=18,
            extended=False,
            key_name="E",
            start_ms=0,
            duration_ms=80,
        )
        assert win._editor.is_dirty is True
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("Renamed", True))
        win._on_rename_library_macro(str(orig_path))

        renamed_path = lib_dir / "Renamed.macker.json"
        assert renamed_path.exists()
        assert win._current_macro_path == renamed_path
        assert win._editor.is_dirty is False
        assert [a.key_name for a in load_macro(renamed_path).keyboard_actions] == ["E"]
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
