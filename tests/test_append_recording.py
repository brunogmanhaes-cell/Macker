"""Testes da Fase 5 (v3.2.0): Gravação Incremental (Append, 1.11) e geometria 680x480."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from macker.core.editor import MacroEditorService
from macker.core.library import clear_default_macros_dir_cache
from macker.core.recorder import LiveRecordingSnapshot
from macker.models import AutoClickerConfig, KeyboardAction, MacroDocument, MouseEvent
from macker.ui.main_window import MainWindow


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


def test_append_into_empty_macro_starts_at_zero_without_artificial_gap() -> None:
    ed = MacroEditorService(MacroDocument(name="Vazia"))
    extra = MacroDocument(
        name="Extra",
        keyboard_actions=[
            KeyboardAction(id="k1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=50)
        ],
    )
    ed.append_document(extra, gap_ms=100)
    assert ed.document.keyboard_actions[0].start_ms == 0

    with pytest.raises(ValueError):
        ed.append_document(extra, gap_ms=-1)
    with pytest.raises(ValueError):
        ed.append_document(extra, gap_ms=True)  # type: ignore[arg-type]


def test_append_into_nonempty_macro_applies_100ms_gap_preserves_order_and_deduplicates_ids() -> None:
    base = MacroDocument(
        name="Base",
        keyboard_actions=[
            KeyboardAction(id="dup-id", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=200)
        ],
        mouse_events=[
            MouseEvent(id="dup-ms", event_type="move", timestamp_ms=50, x=10, y=10)
        ],
    )
    extra = MacroDocument(
        name="Extra",
        keyboard_actions=[
            KeyboardAction(id="dup-id", vk_code=0x41, scan_code=30, key_name="A", start_ms=0, duration_ms=80)
        ],
        mouse_events=[
            MouseEvent(id="dup-ms", event_type="down", timestamp_ms=20, x=20, y=20, button="left")
        ],
    )
    ed = MacroEditorService(base)
    ed.append_document(extra, gap_ms=100)
    assert len(ed.document.keyboard_actions) == 2
    assert len(ed.document.mouse_events) == 2
    assert ed.document.keyboard_actions[1].start_ms == 300  # 200 + 100
    assert ed.document.mouse_events[1].timestamp_ms == 320  # 200 + 100 + 20
    assert ed.document.keyboard_actions[0].id != ed.document.keyboard_actions[1].id
    assert ed.document.mouse_events[0].id != ed.document.mouse_events[1].id


def test_append_undo_redo_single_step_and_dirty_flag() -> None:
    base = MacroDocument(
        name="Base",
        keyboard_actions=[
            KeyboardAction(id="k1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100)
        ],
    )
    extra = MacroDocument(
        name="Extra",
        keyboard_actions=[
            KeyboardAction(id="k2", vk_code=0x41, scan_code=30, key_name="A", start_ms=0, duration_ms=50)
        ],
    )
    ed = MacroEditorService(base)
    ed.mark_saved()
    assert ed.is_dirty is False

    # No-op em documento vazio não suja nem empilha undo
    ed.append_document(MacroDocument())
    assert ed.is_dirty is False
    assert ed.can_undo is False

    ed.append_document(extra, gap_ms=100)
    assert ed.is_dirty is True
    assert len(ed.document.keyboard_actions) == 2
    assert ed.undo() is True
    assert len(ed.document.keyboard_actions) == 1
    assert ed.is_dirty is False
    assert ed.redo() is True
    assert len(ed.document.keyboard_actions) == 2


def test_main_window_append_cancelled_countdown_or_empty_recording_preserves_macro_and_timeline(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        base = MacroDocument(
            name="Preservada",
            keyboard_actions=[
                KeyboardAction(id="k1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100)
            ],
        )
        win._macro_tab.load_document_into_ui(base, dirty=False)
        assert win._macro_tab._append_record_btn.isEnabled() is True

        # Countdown cancelado limpa modo append e mantém timeline
        win._config.countdown_s = 3
        win._toggle_recording(append=True)
        assert win._recording_append_mode is True
        win._cancel_countdown()
        assert win._recording_append_mode is False
        assert win._macro_tab._model.rowCount() == 1

        # Gravação vazia após Live Feed restaura timeline da macro anterior!
        win._config.countdown_s = 0
        win._toggle_recording(append=True)
        win._macro_tab.update_live_snapshot(
            LiveRecordingSnapshot(elapsed_ms=50, keyboard_actions=[], active_keys=[], mouse_events=[]),
            appending=True,
        )
        assert win._macro_tab._model.rowCount() == 0
        win._stop_recording()
        assert win._recording_append_mode is False
        assert win._macro_tab._model.rowCount() == 1
        assert win._editor.document.name == "Preservada"
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_main_window_append_stopped_by_hotkey_or_emergency_stop_still_appends(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        base = MacroDocument(
            name="Base",
            keyboard_actions=[
                KeyboardAction(id="k1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100)
            ],
        )
        win._macro_tab.load_document_into_ui(base, dirty=False)
        extra = MacroDocument(
            name="Trecho2",
            keyboard_actions=[
                KeyboardAction(id="k2", vk_code=0x20, scan_code=57, key_name="Space", start_ms=0, duration_ms=80)
            ],
        )
        win._toggle_recording(append=True)
        monkeypatch.setattr(win._recorder, "stop", lambda: extra)
        win._emergency_stop_all()
        assert win._recording_append_mode is False
        assert len(win._editor.document.keyboard_actions) == 2
        assert win._editor.document.keyboard_actions[1].start_ms == 200
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_v32_full_ui_680x480_no_overlap_macro_clicker_and_pip(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        win.resize(680, 480)
        win.show()
        qt_app.processEvents()

        # Aba Macro em 680x480
        win._switch_page(0)
        qt_app.processEvents()
        mt = win._macro_tab
        assert mt._table.height() >= 180
        assert mt._scroll.widget().width() <= mt._scroll.viewport().width()

        # Aba Auto Clicker em Mouse e Teclado
        win._switch_page(1)
        win._clicker_tab.set_config(AutoClickerConfig(target_kind="mouse", button="x1", activation_mode="hold"))
        qt_app.processEvents()
        win._clicker_tab.set_config(AutoClickerConfig(target_kind="keyboard", key_vk_code=0x41, key_name="A", activation_mode="hold"))
        qt_app.processEvents()

        # PiP compacto <= 372 px
        win._sync_pip_view()
        win._pip.show()
        qt_app.processEvents()
        assert win._pip.width() <= 372
        assert "(Hold)" in win._pip._clicker_summary.text()
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()
