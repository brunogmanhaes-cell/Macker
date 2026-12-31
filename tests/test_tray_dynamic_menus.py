"""Testes dos submenus dinâmicos da bandeja do sistema (v3.8.0 - 5.7)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication, QMenu

from macker.core.i18n import tr
from macker.core.storage import save_macro
from macker.models import AppProfile, AutoClickerPreset, KeyboardAction, MacroDocument
from macker.ui.main_window import MainWindow


@pytest.fixture
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> MainWindow:
    monkeypatch.setenv("MACKER_PORTABLE", "0")
    monkeypatch.setattr(
        QStandardPaths,
        "writableLocation",
        lambda _loc: str(tmp_path / "appdata"),
    )
    monkeypatch.setattr(
        "macker.core.app_paths.get_user_data_dir", lambda: tmp_path / "appdata"
    )
    monkeypatch.setattr(
        "macker.core.storage.get_default_config_path",
        lambda: tmp_path / "appdata" / "config.json",
    )
    monkeypatch.setattr(
        "macker.core.storage.get_default_library_meta_path",
        lambda: tmp_path / "appdata" / "library_meta.json",
    )
    win = MainWindow(enable_hooks=False, headless=True)
    return win


def _find_submenu(menu: QMenu, title: str) -> QMenu:
    for action in menu.actions():
        sub = action.menu()
        if sub is not None and action.text() == title:
            return sub
    raise AssertionError(f"Submenu não encontrado: {title!r}")


def test_tray_dynamic_menu_empty_and_populated_favorites(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        menu = QMenu()
        win._populate_tray_menu(menu)

        fav_menu = _find_submenu(menu, tr("tray.favorites"))
        assert len(fav_menu.actions()) == 1
        assert fav_menu.actions()[0].text() == tr("tray.favorites_empty")
        assert fav_menu.actions()[0].isEnabled() is False

        # Save a macro inside macros_dir and mark favorite
        assert win._macros_dir is not None
        doc = MacroDocument(
            name="FavTest",
            keyboard_actions=[
                KeyboardAction(
                    vk_code=0x41, scan_code=0x1E, key_name="A", start_ms=0, duration_ms=10
                )
            ],
        )
        fav_path = win._macros_dir / "FavTest.macker.json"
        save_macro(doc, fav_path, create_backup=False)
        win._library_meta.set_favorite("FavTest.macker.json", True)

        win._populate_tray_menu(menu)
        fav_menu = _find_submenu(menu, tr("tray.favorites"))
        assert [a.text() for a in fav_menu.actions()] == ["FavTest"]

        loaded_paths: list[str] = []
        monkeypatch.setattr(win, "_on_load_from_library", lambda p: loaded_paths.append(p))
        fav_menu.actions()[0].trigger()
        assert loaded_paths == [str(fav_path)]
    finally:
        win.shutdown(destroy_aux=True)


def test_tray_dynamic_menu_profiles_and_presets_respect_busy(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = _make_window(tmp_path, monkeypatch)
    try:
        second = AppProfile(id="rpg", name="RPG Mode")
        win._config.profiles.append(second)
        preset = AutoClickerPreset(name="FastBurst")
        win._config.autoclicker_presets.append(preset)

        menu = QMenu()
        win._populate_tray_menu(menu)

        prof_menu = _find_submenu(menu, tr("tray.profiles"))
        prof_actions = {a.text(): a for a in prof_menu.actions()}
        assert prof_actions[win._config.profiles[0].name].isCheckable()
        assert prof_actions[win._config.profiles[0].name].isChecked()
        assert not prof_actions["RPG Mode"].isChecked()
        assert prof_actions["RPG Mode"].isEnabled()

        preset_menu = _find_submenu(menu, tr("tray.presets"))
        assert [a.text() for a in preset_menu.actions()] == ["FastBurst"]
        assert preset_menu.actions()[0].isEnabled()

        applied_presets: list[str] = []
        monkeypatch.setattr(
            win, "_apply_clicker_preset_from_tray", lambda n: applied_presets.append(n)
        )
        preset_menu.actions()[0].trigger()
        assert applied_presets == ["FastBurst"]

        # When an operation is active, profiles & presets must be disabled
        monkeypatch.setattr(win, "_is_any_operation_active", lambda: True)
        win._populate_tray_menu(menu)
        prof_menu_busy = _find_submenu(menu, tr("tray.profiles"))
        assert all(not a.isEnabled() for a in prof_menu_busy.actions())
        preset_menu_busy = _find_submenu(menu, tr("tray.presets"))
        assert all(not a.isEnabled() for a in preset_menu_busy.actions())
    finally:
        win.shutdown(destroy_aux=True)
