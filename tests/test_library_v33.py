"""Testes da Fase 2 (v3.3.0): Biblioteca profissional (subpastas, library_meta.json, tags)."""

from __future__ import annotations

from pathlib import Path

import pytest

from macker.core.library import (
    create_library_category,
    delete_library_macro,
    duplicate_library_macro,
    is_supported_macro_file,
    list_library_categories,
    list_library_macros,
    move_library_macro,
    rename_library_macro,
    save_macro_to_library,
)
from macker.core.library_meta import (
    LibraryMetadata,
    load_library_meta,
    normalize_relative_macro_key,
    save_library_meta,
)
from macker.core.storage import load_macro, save_macro
from macker.models import MacroDocument


def test_library_subfolders_scoped_disambiguation_and_ignored_files(tmp_path: Path) -> None:
    macros_dir = tmp_path / "macros"
    root_foo = save_macro_to_library(
        MacroDocument(name="Foo"), directory=macros_dir, extension=".macker"
    )
    rpg_foo = save_macro_to_library(
        MacroDocument(name="Foo"),
        directory=macros_dir,
        category="RPG",
        extension=".macker.json",
    )
    save_macro_to_library(
        MacroDocument(name="Boss"),
        directory=macros_dir,
        category="RPG/Raids",
        extension=".macker",
    )
    # Arquivos ignorados
    (macros_dir / ".hidden").mkdir()
    (macros_dir / ".hidden" / "Secret.macker").write_text("{}", encoding="utf-8")
    (macros_dir / "config.json").write_text("{}", encoding="utf-8")
    (macros_dir / "library_meta.json").write_text("{}", encoding="utf-8")
    assert is_supported_macro_file(macros_dir / "library_meta.json") is False

    cats = list_library_categories(macros_dir)
    assert cats == ["RPG", "RPG/Raids"]

    entries = list_library_macros(macros_dir)
    by_rel = {e.relative_path: e for e in entries}
    assert set(by_rel.keys()) == {
        "Foo.macker",
        "RPG/Foo.macker.json",
        "RPG/Raids/Boss.macker",
    }
    # Desambiguação escopada por pasta: RPG/Foo NÃO vira "Foo (macker.json)"
    assert by_rel["Foo.macker"].name == "Foo"
    assert by_rel["RPG/Foo.macker.json"].name == "Foo"
    assert by_rel["RPG/Foo.macker.json"].category == "RPG"
    assert root_foo.exists() and rpg_foo.exists()


def test_library_meta_atomic_posix_case_insensitive_corrupt_and_prune(tmp_path: Path) -> None:
    meta_path = tmp_path / "library_meta.json"
    assert normalize_relative_macro_key(r"RPG\Boss.macker") == "RPG/Boss.macker"
    with pytest.raises(ValueError):
        normalize_relative_macro_key("../escape.macker")
    with pytest.raises(ValueError):
        normalize_relative_macro_key("/abs/path.macker")

    meta = LibraryMetadata()
    meta.set_favorite("RPG/Boss.macker", True)
    meta.set_tags("rpg/boss.macker", ["Boss", "raid", "BOSS", "  "])
    save_library_meta(meta, meta_path)
    assert meta_path.is_file()
    assert not list(tmp_path.glob("*.tmp"))

    loaded = load_library_meta(meta_path)
    entry = loaded.get_entry("RPG/Boss.macker")
    assert entry.favorite is True
    assert entry.tags == ("Boss", "raid")

    loaded.set_favorite("orphan.macker", True)
    assert loaded.prune_orphans(["RPG/Boss.macker"]) == 1
    assert loaded.all_keys() == ["rpg/boss.macker"]

    # JSON corrompido -> fallback vazio read-only
    corrupt = tmp_path / "corrupt_meta.json"
    corrupt.write_text("{broken", encoding="utf-8")
    assert load_library_meta(corrupt).all_keys() == []


def test_macro_document_tags_roundtrip_and_legacy_load(tmp_path: Path) -> None:
    doc = MacroDocument(name="Tagged", tags=["farm", "FARM", " pve "])
    assert doc.tags == ["farm", "pve"]
    p = save_macro(doc, tmp_path / "Tagged.macker")
    assert load_macro(p).tags == ["farm", "pve"]

    legacy = MacroDocument.from_dict({"name": "Old", "keyboard_actions": []})
    assert legacy.tags == []
    assert "tags" not in legacy.to_dict()


def test_category_move_rename_duplicate_delete_sync_meta(tmp_path: Path) -> None:
    macros_dir = tmp_path / "macros"
    meta_path = tmp_path / "library_meta.json"
    cat_dir = create_library_category("FPS", directory=macros_dir)
    assert cat_dir.is_dir()

    p = save_macro_to_library(MacroDocument(name="Aim"), directory=macros_dir, extension=".macker")
    meta = LibraryMetadata()
    meta.set_favorite("Aim.macker", True)
    meta.set_tags("Aim.macker", ["fps", "drill"])
    save_library_meta(meta, meta_path)

    moved = move_library_macro(p, "FPS", directory=macros_dir, meta_path=meta_path)
    assert moved == macros_dir / "FPS" / "Aim.macker"
    assert load_library_meta(meta_path).get_entry("FPS/Aim.macker").favorite is True

    renamed = rename_library_macro(
        moved, "AimPro", meta_path=meta_path, base_dir=macros_dir
    )
    assert renamed == macros_dir / "FPS" / "AimPro.macker"
    assert load_library_meta(meta_path).get_entry("FPS/AimPro.macker").tags == ("fps", "drill")

    dup = duplicate_library_macro(renamed, meta_path=meta_path, base_dir=macros_dir)
    assert dup.parent == macros_dir / "FPS"
    assert load_library_meta(meta_path).get_entry("FPS/AimPro (Cópia).macker").tags == (
        "fps",
        "drill",
    )
    assert load_library_meta(meta_path).get_entry("FPS/AimPro (Cópia).macker").favorite is False

    assert delete_library_macro(renamed, meta_path=meta_path, base_dir=macros_dir) is True
    assert load_library_meta(meta_path).get_entry("FPS/AimPro.macker").is_empty is True


def test_library_combined_filters_and_favorites_first(tmp_path: Path) -> None:
    macros_dir = tmp_path / "macros"
    meta = LibraryMetadata()
    save_macro_to_library(MacroDocument(name="Alpha"), directory=macros_dir, category="RPG")
    save_macro_to_library(MacroDocument(name="Zeta"), directory=macros_dir, category="RPG")
    save_macro_to_library(MacroDocument(name="RootOne"), directory=macros_dir)
    meta.set_favorite("RPG/Zeta.macker.json", True)
    meta.set_tags("RPG/Zeta.macker.json", ["boss"])
    meta.set_tags("RPG/Alpha.macker.json", ["farm"])

    all_fav_first = list_library_macros(macros_dir, meta=meta, favorites_first=True)
    assert all_fav_first[0].name == "Zeta"
    assert [e.name for e in list_library_macros(macros_dir, meta=meta, category="")] == ["RootOne"]
    assert [e.name for e in list_library_macros(macros_dir, meta=meta, favorites_only=True)] == ["Zeta"]
    assert [e.name for e in list_library_macros(macros_dir, meta=meta, tag="BOSS")] == ["Zeta"]
    assert [e.name for e in list_library_macros(macros_dir, meta=meta, query="farm")] == ["Alpha"]


def test_library_ui_watcher_subfolders_dirty_save_rename_and_680x480(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

    from macker.core.i18n import set_language
    from macker.core.library import clear_default_macros_dir_cache
    from macker.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    clear_default_macros_dir_cache()
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    set_language("pt_BR")
    win = MainWindow(enable_hooks=False)
    try:
        # Subpasta criada dinamicamente após inicialização
        rpg_dir = lib_dir / "RPG"
        rpg_dir.mkdir(parents=True, exist_ok=True)
        rpg_macro = save_macro_to_library(
            MacroDocument(name="RaidBoss"), directory=lib_dir, category="RPG", extension=".macker"
        )
        win._on_macros_watcher_debounced()
        assert any(str(rpg_dir) == d for d in win._macros_watcher.directories())
        assert any(e.relative_path == "RPG/RaidBoss.macker" for e in win._library_entries)

        # Favoritar + editar tags -> library_meta.json fora de macros/
        win._on_toggle_favorite_macro(str(rpg_macro), True)
        assert (tmp_path / "library_meta.json").is_file()
        assert not (lib_dir / "library_meta.json").exists()

        # Drena notificações prévias do QFileSystemWatcher (mkdir/save) antes de medir loop
        from PySide6.QtTest import QTest

        QTest.qWait(80)
        app.processEvents()

        # Watcher não dispara loop em _refresh_macro_library()
        dir_changes: list[str] = []
        win._macros_watcher.directoryChanged.connect(dir_changes.append)
        win._refresh_macro_library()
        QTest.qWait(50)
        app.processEvents()
        assert dir_changes == []

        # Abrir macro de subpasta, marcar dirty, salvar -> preserva subpasta RPG
        win._on_load_from_library(str(rpg_macro))
        win._macro_tab._name_edit.setText("RaidBoss")
        win._editor.mark_dirty()
        win._on_save_macro()
        assert win._current_macro_path == rpg_macro
        assert rpg_macro.exists()

        # Renomear macro dirty dentro da subpasta -> mantém subpasta e migra metadata
        monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_kw: ("RaidBossV2", True))
        win._editor.mark_dirty()
        win._on_rename_library_macro(str(rpg_macro))
        renamed = rpg_dir / "RaidBossV2.macker"
        assert renamed.exists()
        assert not rpg_macro.exists()
        assert win._current_macro_path == renamed
        meta_after_rename = load_library_meta(tmp_path / "library_meta.json")
        assert meta_after_rename.get_entry("RPG/RaidBossV2.macker").favorite is True

        # Excluir macro -> limpa metadados
        monkeypatch.setattr(
            QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.Yes
        )
        win._on_delete_library_macro(str(renamed))
        assert not renamed.exists()
        assert load_library_meta(tmp_path / "library_meta.json").get_entry(
            "RPG/RaidBossV2.macker"
        ).is_empty is True

        # Remoção de subpasta não causa PermissionError ao ressincronizar watcher
        win._macros_watcher.removePath(str(rpg_dir))
        rpg_dir.rmdir()
        win._sync_macros_watcher_paths()
        assert str(rpg_dir) not in win._macros_watcher.directories()

        # Watcher adiado durante operação ativa
        monkeypatch.setattr(win, "_is_any_operation_active", lambda: True)
        win._pending_library_watcher_refresh = False
        win._on_macros_watcher_debounced()
        assert win._pending_library_watcher_refresh is True
        monkeypatch.setattr(win, "_is_any_operation_active", lambda: False)
        win._sync_busy_states()
        assert win._pending_library_watcher_refresh is False

        # Geometria compacta 680x480 em pt_BR e en_US
        win.show()
        for lang in ("pt_BR", "en_US"):
            win._on_language_changed(lang)
            win.resize(680, 480)
            app.processEvents()
            mt = win._macro_tab
            assert mt._table.height() >= 180
            scroll_body = mt._scroll.widget()
            assert scroll_body is not None
            assert scroll_body.width() <= mt._scroll.viewport().width()
    finally:
        set_language("pt_BR")
        win.close()
        app.processEvents()
        clear_default_macros_dir_cache()
