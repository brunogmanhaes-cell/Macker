"""Testes para templates offline (6.6) e gerenciador de backups versionados (6.7)."""

from __future__ import annotations

from pathlib import Path

import pytest

from macker.core import backup_manager
from macker.core.backup_manager import (
    MAX_BACKUPS_PER_FILE,
    create_backup,
    get_backups_dir,
    list_backups,
    restore_backup,
)
from macker.core.i18n import EN_US, PT_BR
from macker.core.share_codec import decode_macro_share_code, encode_macro_share_code
from macker.core.storage import load_macro, save_macro
from macker.core.templates import build_template_document, list_templates
from macker.models import KeyboardAction, MacroDocument


def _make_doc(name: str, duration_ms: int = 50) -> MacroDocument:
    return MacroDocument(
        name=name,
        keyboard_actions=[
            KeyboardAction(
                vk_code=0x41,
                scan_code=0x1E,
                key_name="A",
                start_ms=0,
                duration_ms=duration_ms,
            )
        ],
    )


def test_all_templates_roundtrip_dict_and_share_code() -> None:
    specs = list_templates()
    assert len(specs) >= 1

    seen_ids: set[str] = set()
    for spec in specs:
        assert spec.id not in seen_ids
        seen_ids.add(spec.id)
        assert spec.title_key in PT_BR and spec.title_key in EN_US
        assert spec.description_key in PT_BR and spec.description_key in EN_US

        doc = build_template_document(spec.id)
        assert isinstance(doc, MacroDocument)
        assert not doc.is_empty

        # Round-trip via to_dict / from_dict
        rebuilt_dict = MacroDocument.from_dict(doc.to_dict())
        assert rebuilt_dict == doc

        # Round-trip via MACKER1 share codec
        encoded = encode_macro_share_code(doc)
        assert encoded.startswith("MACKER1:")
        rebuilt_share = decode_macro_share_code(encoded)
        assert rebuilt_share == doc

        # Cada chamada retorna uma instância independente
        doc_other = build_template_document(spec.id)
        assert doc_other is not doc
        assert doc_other.to_dict()["name"] == doc.to_dict()["name"]


def test_unknown_template_raises_key_error() -> None:
    with pytest.raises(KeyError):
        build_template_document("does_not_exist_v37")


def test_backup_rotation_keeps_newest_10_outside_macros_without_collisions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_data = tmp_path / "userdata"
    macros_dir = user_data / "macros"
    macros_dir.mkdir(parents=True)
    monkeypatch.setattr("macker.core.backup_manager.get_user_data_dir", lambda: user_data)

    backups_root = get_backups_dir()
    assert backups_root == user_data / "backups"
    assert not backups_root.resolve().is_relative_to(macros_dir.resolve())

    macro_path = macros_dir / "rapid.macker.json"
    assert create_backup(macro_path) is None

    created_paths: list[Path] = []
    total_versions = 15
    for idx in range(total_versions):
        save_macro(_make_doc(f"v{idx}", duration_ms=10 + idx), macro_path, create_backup=False)
        bp = create_backup(macro_path, max_copies=MAX_BACKUPS_PER_FILE)
        assert bp is not None
        assert bp.is_file()
        assert bp.resolve().is_relative_to(backups_root.resolve())
        assert not bp.resolve().is_relative_to(macros_dir.resolve())
        created_paths.append(bp)

    # Nenhuma colisão mesmo em chamadas consecutivas rápidas.
    assert len(set(created_paths)) == total_versions

    # Retenção exata das 10 cópias mais recentes (v5..v14).
    entries = list_backups(macro_path)
    assert len(entries) == 10
    assert MAX_BACKUPS_PER_FILE == 10

    names_in_order = [restore_backup(entry.path).name for entry in entries]
    expected_newest_first = [f"v{idx}" for idx in range(total_versions - 1, total_versions - 11, -1)]
    assert names_in_order == expected_newest_first
    assert all(entry.source_name == "rapid.macker.json" for entry in entries)
    assert all(entry.event_count == 1 for entry in entries)
    assert all(entry.size_bytes > 0 for entry in entries)

    # Pasta macros/ permanece limpa apenas com o arquivo original.
    assert list(macros_dir.rglob("*")) == [macro_path]


def test_restore_backup_rejects_path_traversal_outside_backups(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backups_root = tmp_path / "backups"
    backups_root.mkdir()
    outside = tmp_path / "outside.macker.json"
    save_macro(_make_doc("Outside Secret"), outside, create_backup=False)

    monkeypatch.setattr(backup_manager, "get_backups_dir", lambda: backups_root)

    traversal = backups_root / ".." / "outside.macker.json"
    with pytest.raises(ValueError):
        restore_backup(traversal)

    with pytest.raises(ValueError):
        restore_backup(outside, backups_dir=backups_root)

    with pytest.raises(ValueError):
        restore_backup(backups_root, backups_dir=backups_root)


def test_save_macro_create_backup_automatically_on_overwrite(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backups_root = tmp_path / "backups"
    macros_dir = tmp_path / "macros"
    macros_dir.mkdir(parents=True)
    monkeypatch.setattr(backup_manager, "get_backups_dir", lambda: backups_root)

    macro_path = macros_dir / "hero.macker.json"

    # Primeiro salvamento não gera backup (arquivo ainda não existia).
    save_macro(_make_doc("Original"), macro_path, create_backup=True)
    assert list_backups(macro_path, backups_dir=backups_root) == []

    # Sobrescrita com create_backup=True salva cópia da versão anterior ("Original").
    save_macro(_make_doc("Updated"), macro_path, create_backup=True)
    entries = list_backups(macro_path, backups_dir=backups_root)
    assert len(entries) == 1
    assert restore_backup(entries[0].path, backups_dir=backups_root).name == "Original"
    assert load_macro(macro_path).name == "Updated"

    # Sobrescrita com create_backup=False não adiciona novo backup.
    save_macro(_make_doc("NoBackup"), macro_path, create_backup=False)
    entries_after = list_backups(macro_path, backups_dir=backups_root)
    assert len(entries_after) == 1
    assert restore_backup(entries_after[0].path, backups_dir=backups_root).name == "Original"
    assert load_macro(macro_path).name == "NoBackup"


def test_backup_folders_isolated_for_same_filename_in_different_dirs(tmp_path: Path) -> None:
    backups_root = tmp_path / "backups"
    file_a = tmp_path / "macros" / "cat_a" / "farm.macker.json"
    file_b = tmp_path / "macros" / "cat_b" / "farm.macker.json"
    save_macro(_make_doc("Cat A"), file_a, create_backup=False)
    save_macro(_make_doc("Cat B"), file_b, create_backup=False)

    bp_a = create_backup(file_a, backups_dir=backups_root)
    bp_b = create_backup(file_b, backups_dir=backups_root)
    assert bp_a is not None and bp_b is not None
    assert bp_a.parent != bp_b.parent

    entries_a = list_backups(file_a, backups_dir=backups_root)
    entries_b = list_backups(file_b, backups_dir=backups_root)
    assert len(entries_a) == 1
    assert len(entries_b) == 1
    assert restore_backup(entries_a[0].path, backups_dir=backups_root).name == "Cat A"
    assert restore_backup(entries_b[0].path, backups_dir=backups_root).name == "Cat B"
