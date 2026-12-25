"""Testes de regressão da Fase 1 (v3.4.2): Biblioteca 2.0, limite JSON, categorias e IPC UI."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

import macker.core.library as lib_mod
import macker.core.storage as storage_mod
from macker.core.i18n import set_language
from macker.core.library import (
    clear_default_macros_dir_cache,
    duplicate_library_macro,
    list_library_macros,
    migrate_legacy_macros,
    save_macro_to_library,
)
from macker.core.library_meta import LibraryMetadata, load_library_meta, save_library_meta
from macker.core.storage import load_macro
from macker.models import MacroDocument
from macker.ui.main_window import MainWindow


@pytest.fixture(autouse=True)
def _reset_lang() -> None:
    set_language("pt_BR")


def test_load_macro_rejects_oversized_file_and_legacy_migration_copies_nested_subfolders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    max_bytes = getattr(storage_mod, "MAX_MACRO_FILE_BYTES", 16 * 1024 * 1024)
    big_file = tmp_path / "huge.macker.json"
    big_file.write_text('{"keyboard_actions": []}', encoding="utf-8")

    orig_stat = Path.stat

    def _fake_stat(self: Path, *args, **kwargs):
        if self == big_file:
            return SimpleNamespace(st_size=max_bytes + 1, st_mtime_ns=1)
        return orig_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", _fake_stat)
    with pytest.raises(ValueError, match="16"):
        load_macro(big_file)
    assert lib_mod._is_valid_legacy_json_macro(big_file) is False
    monkeypatch.undo()

    legacy = tmp_path / "legacy"
    dest = tmp_path / "dest"
    (legacy / "RPG" / "Boss").mkdir(parents=True)
    (legacy / "FPS").mkdir(parents=True)
    (legacy / ".hidden").mkdir(parents=True)

    f1 = legacy / "RPG" / "Boss" / "Farm.macker"
    f1.write_text(json.dumps({"name": "Farm", "keyboard_actions": [], "mouse_events": []}), encoding="utf-8")
    f2 = legacy / "FPS" / "Aim.macker.json"
    f2.write_text(json.dumps({"name": "Aim", "keyboard_actions": [], "mouse_events": []}), encoding="utf-8")
    f3 = legacy / "RPG" / "Valid.json"
    f3.write_text(json.dumps({"name": "Valid", "keyboard_actions": [], "mouse_events": []}), encoding="utf-8")
    (legacy / ".hidden" / "Skip.macker").write_text(
        json.dumps({"name": "Skip", "keyboard_actions": [], "mouse_events": []}), encoding="utf-8"
    )
    # Arquivo existente no destino não deve ser sobrescrito
    (dest / "RPG" / "Boss").mkdir(parents=True)
    existing = dest / "RPG" / "Boss" / "Farm.macker"
    existing.write_text('{"name": "Keep", "keyboard_actions": []}', encoding="utf-8")

    migrated = migrate_legacy_macros(target_dir=dest, legacy_dir=legacy)
    assert (dest / "FPS" / "Aim.macker.json").is_file()
    assert (dest / "RPG" / "Valid.json").is_file()
    assert not (dest / ".hidden" / "Skip.macker").exists()
    assert json.loads(existing.read_text(encoding="utf-8"))["name"] == "Keep"
    assert len(migrated) == 2


def test_library_reads_document_tags_with_cache_translates_copy_suffix_in_en_us_and_prunes_safely(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    macros_dir = tmp_path / "macros"
    macros_dir.mkdir()
    doc = MacroDocument(name="Alpha", tags=["boss", "farm"])
    macro_path = save_macro_to_library(doc, directory=macros_dir, extension=".macker.json")

    read_calls = [0]
    orig_read_text = Path.read_text

    def _counting_read(self: Path, *args, **kwargs) -> str:
        if self == macro_path:
            read_calls[0] += 1
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _counting_read)
    entries1 = list_library_macros(macros_dir, meta=LibraryMetadata())
    assert len(entries1) == 1
    assert entries1[0].tags == ("boss", "farm")
    first_reads = read_calls[0]
    entries2 = list_library_macros(macros_dir, meta=LibraryMetadata())
    assert entries2[0].tags == ("boss", "farm")
    assert read_calls[0] == first_reads
    monkeypatch.undo()

    # Sufixo de cópia em PT-BR e EN-US sem espaço duplo
    set_language("pt_BR")
    c_pt = duplicate_library_macro(macro_path, directory=macros_dir)
    assert c_pt.name == "Alpha (Cópia).macker.json"
    set_language("en_US")
    c_en1 = duplicate_library_macro(macro_path, directory=macros_dir)
    c_en2 = duplicate_library_macro(macro_path, directory=macros_dir)
    assert c_en1.name == "Alpha (Copy).macker.json"
    assert c_en2.name == "Alpha (Copy 2).macker.json"
    set_language("pt_BR")

    # Prune seguro em MainWindow._refresh_macro_library() + sync de tags no documento aberto
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    cfg_file = tmp_path / "config.json"
    meta_file = tmp_path / "library_meta.json"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.storage.get_default_library_meta_path", lambda: meta_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: tmp_path / "legacy")
    clear_default_macros_dir_cache()

    meta = LibraryMetadata()
    meta.set_favorite("Ghost/Deleted.macker", True)
    meta.set_favorite(macro_path.name, True)
    save_library_meta(meta, meta_file)

    win = MainWindow(enable_hooks=False)
    try:
        # 1) Com filtro ativo NÃO pode podar chaves órfãs
        win._macro_tab._library_search_edit.setText("nonexistent_filter")
        meta2 = LibraryMetadata()
        meta2.set_favorite("Ghost/Deleted.macker", True)
        save_library_meta(meta2, meta_file)
        win._refresh_macro_library()
        assert "Ghost/Deleted.macker" in load_library_meta(meta_file).all_keys()

        # 2) Varredura completa não-filtrada com >= 1 arquivo poda órfãs
        win._macro_tab._library_search_edit.clear()
        win._refresh_macro_library()
        assert "Ghost/Deleted.macker" not in load_library_meta(meta_file).all_keys()

        # 3) Editar tags da macro aberta atualiza win._editor.document.tags
        win._on_load_from_library(str(macro_path))
        monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_kw: ("raid, solo", True))
        win._on_edit_macro_tags(str(macro_path))
        assert win._editor.document.tags == ["raid", "solo"]
    finally:
        win._force_quit = True
        win.shutdown()
        clear_default_macros_dir_cache()


def test_save_new_macro_under_active_category_keeps_it_visible_and_strips_macker_json_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    display_fn = getattr(lib_mod, "display_name_from_path", None)
    assert callable(display_fn)
    assert display_fn(Path("RPG/Boss.macker.json")) == "Boss"

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    cfg_file = tmp_path / "config.json"
    meta_file = tmp_path / "library_meta.json"
    macros_dir = tmp_path / "macros"
    (macros_dir / "RPG").mkdir(parents=True)
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.storage.get_default_library_meta_path", lambda: meta_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: tmp_path / "legacy")
    clear_default_macros_dir_cache()

    win = MainWindow(enable_hooks=False)
    try:
        win._macro_tab.set_selected_library_category("RPG")
        win._refresh_macro_library()
        win._current_macro_path = None
        win._macro_tab._name_edit.setText("Boss")
        win._on_save_macro()
        assert win._current_macro_path is not None
        assert win._current_macro_path.parent.name == "RPG"
        assert any(e.name == "Boss" for e in win._library_entries)

        win._on_toggle_favorite_macro(str(win._current_macro_path), True)
        msg = win.statusBar().currentMessage()
        assert "Boss" in msg and "Boss.macker" not in msg
    finally:
        win._force_quit = True
        win.shutdown()
        clear_default_macros_dir_cache()


def test_ipc_and_tray_preserve_maximized_window_and_external_open_blocks_unc_and_unsupported_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    cfg_file = tmp_path / "config.json"
    meta_file = tmp_path / "library_meta.json"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.storage.get_default_library_meta_path", lambda: meta_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: tmp_path / "legacy")
    clear_default_macros_dir_cache()

    win = MainWindow(enable_hooks=False)
    try:
        win.showMaximized()
        app.processEvents()
        normal_calls: list[str] = []
        monkeypatch.setattr(win, "showNormal", lambda: normal_calls.append("normal"))

        win._on_ipc_command("activate", "")
        win._restore_from_tray()
        assert normal_calls == []
        assert bool(win.windowState() & Qt.WindowState.WindowMaximized)

        # UNC, extensões não suportadas e diretórios bloqueados antes de load_macro
        loaded: list[Path] = []
        orig_load = storage_mod.load_macro
        monkeypatch.setattr(
            "macker.ui.main_window.load_macro",
            lambda p: (loaded.append(Path(p)), orig_load(p))[1],
        )
        cfg_file.write_text("{}", encoding="utf-8")
        txt = tmp_path / "notes.txt"
        txt.write_text("hi", encoding="utf-8")
        folder = tmp_path / "folder.macker"
        folder.mkdir()

        for bad in (
            Path(r"\\server\share\a.macker"),
            Path("//server/share/a.macker"),
            Path(r"\\?\UNC\server\share\a.macker"),
            cfg_file,
            txt,
            folder,
        ):
            assert win.open_macro_from_external_path(bad) is False
        assert loaded == []

        # Arquivo válido corrompido ainda dispara 1 aviso
        corrupt = tmp_path / "broken.macker"
        corrupt.write_text("{bad", encoding="utf-8")
        warnings: list[str] = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *_a, **_kw: warnings.append("warn"))
        assert win.open_macro_from_external_path(corrupt) is False
        assert warnings == ["warn"]
    finally:
        win._force_quit = True
        win.shutdown()
        clear_default_macros_dir_cache()
