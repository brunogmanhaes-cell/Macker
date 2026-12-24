"""Testes da Fase 1 (v3.0.0): app_paths.py (modo dual/UAC), formato .macker e SettingsTab."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from macker.core.app_paths import (
    detect_runtime_mode,
    get_default_macros_dir_for_mode,
    get_runtime_summary,
    get_user_data_dir,
    is_self_contained_portable,
)
from macker.core.library import (
    MACRO_FILE_EXTENSIONS,
    clear_default_macros_dir_cache,
    duplicate_library_macro,
    get_default_macros_dir,
    is_supported_macro_file,
    list_library_macros,
    load_macro_from_library,
    migrate_legacy_macros,
    rename_library_macro,
    save_macro_to_library,
)
from macker.models import KeyboardAction, MacroDocument
from macker.ui.settings_tab import SettingsTab


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_detect_runtime_mode_installed_portable_and_dev(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roaming = tmp_path / "roaming_appdata"
    monkeypatch.setenv("APPDATA", str(roaming))

    # 1. Dev mode (not frozen)
    dev_dir = tmp_path / "repo"
    dev_dir.mkdir()
    assert detect_runtime_mode(dev_dir, is_frozen=False) == "dev"
    assert is_self_contained_portable(dev_dir, is_frozen=False) is False
    assert get_user_data_dir(dev_dir, is_frozen=False) == roaming / "Macker"
    assert (
        get_default_macros_dir_for_mode(dev_dir, is_frozen=False)
        == dev_dir / "macros"
    )

    # 2. Installed mode (frozen + installed.manifest):
    # Mesmo com pasta de instalação gravável (ex.: elevado UAC em Program Files),
    # macros/ DEVE sempre apontar para %APPDATA%\Macker\macros (zero split-brain!)
    install_dir = tmp_path / "program_files_macker"
    install_dir.mkdir()
    (install_dir / "installed.manifest").write_text('{"mode":"installed"}', encoding="utf-8")
    assert detect_runtime_mode(install_dir, is_frozen=True) == "installed"
    assert is_self_contained_portable(install_dir, is_frozen=True) is False
    assert get_user_data_dir(install_dir, is_frozen=True) == roaming / "Macker"
    assert (
        get_default_macros_dir_for_mode(install_dir, is_frozen=True)
        == roaming / "Macker" / "macros"
    )
    assert not (install_dir / "macros").exists()

    # 3. Self-contained portable mode (frozen + portable.flag)
    portable_dir = tmp_path / "usb_portable"
    portable_dir.mkdir()
    (portable_dir / "portable.flag").write_text("portable", encoding="utf-8")
    assert detect_runtime_mode(portable_dir, is_frozen=True) == "portable"
    assert is_self_contained_portable(portable_dir, is_frozen=True) is True
    assert get_user_data_dir(portable_dir, is_frozen=True) == portable_dir / "data"
    assert (
        get_default_macros_dir_for_mode(portable_dir, is_frozen=True)
        == portable_dir / "macros"
    )

    # 4. Legacy portable mode (frozen, no markers, ex.: app\Macker.exe)
    legacy_dir = tmp_path / "legacy_app"
    legacy_dir.mkdir()
    assert detect_runtime_mode(legacy_dir, is_frozen=True) == "portable"
    assert is_self_contained_portable(legacy_dir, is_frozen=True) is False
    assert get_user_data_dir(legacy_dir, is_frozen=True) == roaming / "Macker"
    assert (
        get_default_macros_dir_for_mode(legacy_dir, is_frozen=True)
        == legacy_dir / "macros"
    )

    # Garante que library.get_default_macros_dir() respeita monkeypatch em get_app_base_dir
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: install_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: roaming / "Macker" / "macros")
    monkeypatch.setattr("macker.core.app_paths.sys.frozen", True, raising=False)
    clear_default_macros_dir_cache()
    try:
        assert get_default_macros_dir() == roaming / "Macker" / "macros"
        summary = get_runtime_summary()
        assert set(summary.keys()) == {"mode", "mode_label", "macros_dir", "config_dir"}
    finally:
        clear_default_macros_dir_cache()


def test_library_supports_macker_and_macker_json_with_collision_disambiguation(
    tmp_path: Path,
) -> None:
    assert ".macker" in MACRO_FILE_EXTENSIONS
    assert ".macker.json" in MACRO_FILE_EXTENSIONS
    assert is_supported_macro_file(tmp_path / "a.macker") is True
    assert is_supported_macro_file(tmp_path / "a.macker.json") is True
    assert is_supported_macro_file(tmp_path / "a.json") is True
    assert is_supported_macro_file(tmp_path / "config.json") is False
    assert is_supported_macro_file(tmp_path / ".hidden.macker") is False
    assert is_supported_macro_file(tmp_path / "notes.txt") is False

    lib_dir = tmp_path / "macros"
    doc_native = MacroDocument(
        name="Foo",
        keyboard_actions=[
            KeyboardAction(id="k1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100)
        ],
    )
    doc_mj = MacroDocument(
        name="Foo",
        keyboard_actions=[
            KeyboardAction(id="k2", vk_code=0x41, scan_code=30, key_name="A", start_ms=0, duration_ms=100)
        ],
    )
    doc_legacy = MacroDocument(
        name="Foo",
        keyboard_actions=[
            KeyboardAction(id="k3", vk_code=0x53, scan_code=31, key_name="S", start_ms=0, duration_ms=100)
        ],
    )

    p_native = save_macro_to_library(doc_native, directory=lib_dir, extension=".macker")
    p_mj = save_macro_to_library(doc_mj, directory=lib_dir)  # default permanece .macker.json
    p_json = lib_dir / "Foo.json"
    p_json.write_text(p_mj.read_text(encoding="utf-8"), encoding="utf-8")

    assert p_native.name == "Foo.macker"
    assert p_mj.name == "Foo.macker.json"

    entries = list_library_macros(directory=lib_dir)
    assert [e.name for e in entries] == ["Foo", "Foo (json)", "Foo (macker.json)"]

    # Duplicar preserva extensão original
    dup_native = duplicate_library_macro(p_native)
    dup_mj = duplicate_library_macro(p_mj)
    assert dup_native.name == "Foo (Cópia).macker"
    assert dup_mj.name == "Foo (Cópia).macker.json"
    assert load_macro_from_library(dup_native).keyboard_actions[0].key_name == "W"

    # Renomear preserva extensão original
    renamed_native = rename_library_macro(dup_native, "Bar")
    renamed_mj = rename_library_macro(dup_mj, "Baz")
    assert renamed_native.name == "Bar.macker"
    assert renamed_mj.name == "Baz.macker.json"

    # Migração aceita .macker, .macker.json e .json válidos
    legacy_src = tmp_path / "legacy"
    target_dst = tmp_path / "target"
    legacy_src.mkdir()
    target_dst.mkdir()
    save_macro_to_library(doc_native, name="LegMacker", directory=legacy_src, extension=".macker")
    save_macro_to_library(doc_mj, name="LegMackerJson", directory=legacy_src, extension=".macker.json")
    (legacy_src / "LegJson.json").write_text(
        (legacy_src / "LegMacker.macker").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (legacy_src / "config.json").write_text("{}", encoding="utf-8")
    (legacy_src / "invalid.json").write_text('{"foo": 1}', encoding="utf-8")

    migrated = migrate_legacy_macros(target_dir=target_dst, legacy_dir=legacy_src)
    assert sorted(p.name for p in migrated) == [
        "LegJson.json",
        "LegMacker.macker",
        "LegMackerJson.macker.json",
    ]


def test_settings_tab_shows_runtime_mode_and_macros_folder_button(qt_app) -> None:
    tab = SettingsTab()
    try:
        opened: list[bool] = []
        tab.open_macros_folder_requested.connect(lambda: opened.append(True))
        assert tab._runtime_mode_lbl.text() in ("Instalado", "Portátil", "Desenvolvimento")
        assert tab._macros_dir_lbl.text() != ""
        tab._open_macros_btn.click()
        assert opened == [True]
    finally:
        tab.close()
