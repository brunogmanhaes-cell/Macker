"""Testes da Fase 4 (v3.1.0): Drag & Drop de macros (.macker / .macker.json / .json) na MainWindow."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from macker.core.library import clear_default_macros_dir_cache, save_macro_to_library
from macker.models import KeyboardAction, MacroDocument
from macker.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MainWindow:
    cfg_file = tmp_path / "config.json"
    legacy_dir = tmp_path / "legacy"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    clear_default_macros_dir_cache()
    return MainWindow(enable_hooks=False)


def _mime_for_paths(*paths: Path | str) -> QMimeData:
    mime = QMimeData()
    urls = [
        QUrl(p) if isinstance(p, str) else QUrl.fromLocalFile(str(p))
        for p in paths
    ]
    mime.setUrls(urls)
    return mime


def _drag_enter(mime: QMimeData) -> QDragEnterEvent:
    return QDragEnterEvent(
        QPointF(20, 20).toPoint(),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def _drop(mime: QMimeData) -> QDropEvent:
    return QDropEvent(
        QPointF(20, 20),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def test_drag_enter_accepts_supported_extensions_case_insensitive(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        assert win.acceptDrops() is True
        for name in ("a.macker", "B.MACKER", "c.macker.json", "D.MACKER.JSON", "e.json"):
            f = tmp_path / name
            f.write_text("{invalid json ignored during drag}", encoding="utf-8")
            mime = _mime_for_paths(f)
            ev = _drag_enter(mime)
            win.dragEnterEvent(ev)
            assert ev.isAccepted() is True, f"Deveria aceitar {name}"
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_drag_enter_rejects_invalid_files_config_json_dirs_remote_urls_and_multiple_files(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        txt = tmp_path / "notes.txt"
        txt.write_text("hi", encoding="utf-8")
        cfg = tmp_path / "config.json"
        cfg.write_text("{}", encoding="utf-8")
        hidden = tmp_path / ".secret.macker"
        hidden.write_text("{}", encoding="utf-8")
        sub = tmp_path / "folder.macker"
        sub.mkdir()
        m1 = tmp_path / "one.macker"
        m2 = tmp_path / "two.macker"
        m1.write_text("{}", encoding="utf-8")
        m2.write_text("{}", encoding="utf-8")

        for mime in (
            _mime_for_paths(txt),
            _mime_for_paths(cfg),
            _mime_for_paths(hidden),
            _mime_for_paths(sub),
            _mime_for_paths("https://example.com/a.macker"),
            _mime_for_paths(m1, m2),
        ):
            ev = _drag_enter(mime)
            win.dragEnterEvent(ev)
            assert ev.isAccepted() is False
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_drag_and_drop_blocked_when_operation_is_active(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        f = tmp_path / "macro.macker"
        f.write_text('{"keyboard_actions": []}', encoding="utf-8")
        monkeypatch.setattr(win, "_is_any_operation_active", lambda: True)

        mime = _mime_for_paths(f)
        de = _drag_enter(mime)
        win.dragEnterEvent(de)
        assert de.isAccepted() is False

        dp = _drop(mime)
        win.dropEvent(dp)
        assert dp.isAccepted() is False
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_drop_respects_dirty_confirmation_and_handles_corrupt_json_without_losing_current_doc(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        doc_a = MacroDocument(
            name="Atual",
            keyboard_actions=[
                KeyboardAction(id="k1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100)
            ],
        )
        win._macro_tab.load_document_into_ui(doc_a, dirty=True)

        good = save_macro_to_library(
            MacroDocument(name="Nova", keyboard_actions=[]),
            directory=tmp_path,
            extension=".macker",
        )
        corrupt = tmp_path / "broken.macker"
        corrupt.write_text("{bad json", encoding="utf-8")

        # Dirty + No mantém documento atual
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.No)
        mime_good = _mime_for_paths(good)
        ev = _drop(mime_good)
        win.dropEvent(ev)
        qt_app.processEvents()
        assert ev.isAccepted() is True
        assert win._editor.document.name == "Atual"

        # Corrompido + Yes avisa e mantém documento atual
        warnings: list[str] = []
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
        monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: warnings.append("warn"))
        mime_bad = _mime_for_paths(corrupt)
        ev_bad = _drop(mime_bad)
        win.dropEvent(ev_bad)
        qt_app.processEvents()
        assert warnings == ["warn"]
        assert win._editor.document.name == "Atual"
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_drop_from_non_macro_tab_switches_to_macro_tab_and_updates_library_and_config(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        win._switch_page(1)  # Aba Auto Clicker
        assert win._stack.currentIndex() == 1

        dropped = save_macro_to_library(
            MacroDocument(
                name="SoltaNaAba",
                keyboard_actions=[
                    KeyboardAction(id="k1", vk_code=0x41, scan_code=30, key_name="A", start_ms=0, duration_ms=50)
                ],
            ),
            directory=tmp_path / "macros",
            extension=".macker",
        )
        mime = _mime_for_paths(dropped)
        ev = _drop(mime)
        win.dropEvent(ev)
        qt_app.processEvents()
        assert win._stack.currentIndex() == 0
        assert win._editor.document.name == "SoltaNaAba"
        assert win._config.last_macro_path == str(dropped)
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_drop_defers_open_via_single_shot_avoiding_explorer_ole_freeze(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        dropped = save_macro_to_library(
            MacroDocument(name="Deferred"),
            directory=tmp_path,
            extension=".macker",
        )
        calls: list[Path] = []
        monkeypatch.setattr(win, "open_macro_from_external_path", lambda p: (calls.append(p), True)[1])

        mime = _mime_for_paths(dropped)
        ev = _drop(mime)
        win.dropEvent(ev)
        # Não executou de forma síncrona dentro de dropEvent!
        assert calls == []
        qt_app.processEvents()
        assert calls == [dropped]
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()
