"""Testes da Fase 5 (v3.3.0 - 3.5): Paleta de Comandos (Ctrl+K) e CommandRegistry."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.i18n import set_language
from macker.core.library import clear_default_macros_dir_cache, save_macro_to_library
from macker.core.library_meta import LibraryMetadata, save_library_meta
from macker.core.storage import save_config
from macker.models import (
    AppConfig,
    AppProfile,
    AutoClickerConfig,
    AutoClickerPreset,
    HotkeyBinding,
    HotkeyConfig,
    MacroDocument,
)
from macker.native.win32_hooks import RawKeyboardEvent
from macker.ui.command_palette import (
    CommandItem,
    CommandPaletteDialog,
    CommandRegistry,
)
from macker.ui.main_window import MainWindow


class _FakeHookManager:
    def __init__(self) -> None:
        self.key_listeners: list = []

    def add_keyboard_listener(self, cb) -> None:
        self.key_listeners.append(cb)

    def remove_keyboard_listener(self, cb) -> None:
        if cb in self.key_listeners:
            self.key_listeners.remove(cb)

    def set_key_capture_callback(self, cb) -> None:
        pass


def _rect_in(widget: QWidget, ancestor: QWidget) -> QRect:
    return QRect(widget.mapTo(ancestor, QPoint(0, 0)), widget.size())


def test_command_registry_search_ranking_accents_fuzzy_and_providers() -> None:
    reg = CommandRegistry()
    noop = lambda: None  # noqa: E731
    items = [
        CommandItem(id="1", title="Abrir Pasta de Macros", category="Ação", action=noop),
        CommandItem(
            id="2",
            title="Boss Rotation",
            category="Macro",
            keywords=("rpg", "raid"),
            priority=20,
            badge="★",
            action=noop,
        ),
        CommandItem(
            id="3",
            title="Boss Trash",
            category="Macro",
            keywords=("rpg",),
            priority=5,
            action=noop,
        ),
        CommandItem(id="4", title="Tema Nord", category="Tema", action=noop),
        CommandItem(
            id="5", title="Disabled Action", enabled=False, priority=100, action=noop
        ),
    ]

    # Exact & accent-insensitive
    assert reg.search("acao", items)[0].id == "1"
    # Favorite/priority boost
    assert reg.search("boss", items)[0].id == "2"
    # Keyword/tag match
    assert reg.search("raid", items)[0].id == "2"
    # Fuzzy match
    assert any(it.id == "4" for it in reg.search("tmnrd", items))
    # Empty query keeps enabled before disabled
    all_res = reg.search("", items)
    assert all_res[-1].id == "5"
    # No match
    assert reg.search("zzznomatch", items) == []

    # Extensible provider register/unregister (e.g. v3.4.0)
    reg.register_provider(
        "custom_v34",
        lambda: [CommandItem(id="v34.1", title="Custom Theme Studio", action=noop)],
    )
    assert any(it.id == "v34.1" for it in reg.collect())
    reg.unregister_provider("custom_v34")
    assert all(it.id != "v34.1" for it in reg.collect())


def test_command_palette_keyboard_navigation_and_disabled_item() -> None:
    app = QApplication.instance() or QApplication([])
    ran: list[str] = []
    reg = CommandRegistry()
    reg.register_provider(
        "test",
        lambda: [
            CommandItem(id="a", title="Alpha", priority=10, action=lambda: ran.append("a")),
            CommandItem(
                id="b",
                title="Beta Disabled",
                enabled=False,
                priority=9,
                action=lambda: ran.append("b"),
            ),
            CommandItem(id="c", title="Gamma", priority=8, action=lambda: ran.append("c")),
        ],
    )

    # Down pula item desabilitado (enabled são ordenados antes dos desabilitados) e Enter executa Gamma
    dlg = CommandPaletteDialog(reg, theme="dark")
    assert dlg.windowType() != Qt.WindowType.Popup
    dlg.show()
    app.processEvents()
    QTest.keyClick(dlg._search_edit, Qt.Key.Key_Down)
    assert dlg._list.currentRow() == 1
    QTest.keyClick(dlg._search_edit, Qt.Key.Key_Return)
    assert dlg.result() == QDialog.DialogCode.Accepted
    assert dlg.selected_command is not None
    dlg.selected_command.action()
    assert ran == ["c"]

    # Esc fecha sem executar
    dlg2 = CommandPaletteDialog(reg, theme="light")
    dlg2.show()
    app.processEvents()
    QTest.keyClick(dlg2._search_edit, Qt.Key.Key_Escape)
    assert dlg2.result() == QDialog.DialogCode.Rejected
    assert dlg2.selected_command is None


def test_hotkey_manager_pause_keep_emergency_stop() -> None:
    fake = _FakeHookManager()
    calls: list[str] = []
    mgr = GlobalHotkeyManager(
        fake,  # type: ignore[arg-type]
        HotkeyConfig(
            play_toggle=HotkeyBinding(vk_code=0x70),
            emergency_stop=HotkeyBinding(vk_code=0x7B),
        ),
        key_state_fn=None,
    )
    mgr.set_callbacks(
        on_play_toggle=lambda: calls.append("play"),
        on_emergency_stop=lambda: calls.append("stop"),
        is_operation_active=lambda: True,
    )

    # Pausa normal bloqueia ambos
    mgr.pause(keep_emergency_stop=False)
    fake.key_listeners[0](RawKeyboardEvent(True, 0x70, 0, False, 0.0))
    fake.key_listeners[0](RawKeyboardEvent(True, 0x7B, 0, False, 0.0))
    assert calls == []

    # Pausa mantendo emergency_stop permite kill-switch mas bloqueia play
    mgr.pause(keep_emergency_stop=True)
    fake.key_listeners[0](RawKeyboardEvent(True, 0x70, 0, False, 0.0))
    assert calls == []
    fake.key_listeners[0](RawKeyboardEvent(True, 0x7B, 0, False, 0.0))
    assert calls == ["stop"]

    # Resume volta a permitir play
    mgr.resume()
    fake.key_listeners[0](RawKeyboardEvent(True, 0x70, 0, False, 0.0))
    assert calls == ["stop", "play"]


def test_command_palette_safety_guards_execution_and_680x480(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance() or QApplication([])
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    clear_default_macros_dir_cache()
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

    macro_p = save_macro_to_library(
        MacroDocument(name="FarmBoss"), directory=lib_dir, category="RPG", extension=".macker"
    )
    meta = LibraryMetadata()
    meta.set_favorite("RPG/FarmBoss.macker", True)
    meta.set_tags("RPG/FarmBoss.macker", ["raid"])
    save_library_meta(meta, tmp_path / "library_meta.json")

    cfg = AppConfig(
        theme="dark",
        autoclicker_presets=[
            AutoClickerPreset(name="Rapid", config=AutoClickerConfig(milliseconds=15))
        ],
        profiles=[AppProfile.create_default(), AppProfile(id="work", name="Work")],
    )
    save_config(cfg, cfg_file)

    set_language("pt_BR")
    win = MainWindow(enable_hooks=False)
    try:
        win.show()
        win.resize(1040, 700)
        app.processEvents()

        # Guardas negativos
        win._palette_open = True
        assert win._can_open_command_palette() is False
        win._palette_open = False

        win._on_capture_pause_hotkeys(True)
        assert win._palette_shortcut.isEnabled() is False
        assert win._can_open_command_palette() is False
        win._on_capture_pause_hotkeys(False)
        assert win._palette_shortcut.isEnabled() is True

        with monkeypatch.context() as m:
            m.setattr(QApplication, "activeModalWidget", lambda: win)
            assert win._can_open_command_palette() is False

        with monkeypatch.context() as m:
            m.setattr(type(win._recorder), "is_recording", property(lambda _s: True))
            assert win._can_open_command_palette() is False

        with monkeypatch.context() as m:
            m.setattr(win._picker_overlay, "isVisible", lambda: True)
            assert win._can_open_command_palette() is False

        win._pip_active = True
        assert win._can_open_command_palette() is False
        win._pip_active = False

        with monkeypatch.context() as m:
            m.setattr(QApplication, "focusWidget", lambda: win._macro_tab._name_edit)
            assert win._can_open_command_palette(from_shortcut=True) is False
            assert win._can_open_command_palette(from_shortcut=False) is True

        # Execução real dos comandos coletados
        cmds = {c.id: c for c in win._command_registry.collect()}
        cmds["macro.open:RPG/FarmBoss.macker"].action()
        assert win._current_macro_path == macro_p
        cmds["preset:Rapid"].action()
        assert win._clicker_tab.get_config().milliseconds == 15
        cmds["profile:work"].action()
        assert win._config.active_profile_id == "work"
        cmds["theme:nord"].action()
        assert win._theme == "nord"
        cmds["lang:en_US"].action()
        assert win._config.language == "en_US"
        cmds["lang:pt_BR"].action()
        assert win._config.language == "pt_BR"

        opened_urls: list = []
        monkeypatch.setattr(
            "macker.ui.main_window.QDesktopServices.openUrl",
            lambda url: opened_urls.append(url) or True,
        )
        cmds["action.open_folder"].action()
        assert len(opened_urls) == 1

        cmds["action.stop_all"].action()

        # Geometria 680x480 do header com _profile_combo + _palette_btn em pt_BR e en_US
        for lang in ("pt_BR", "en_US"):
            win._on_language_changed(lang)
            win.resize(680, 480)
            app.processEvents()
            hdr_rect = _rect_in(win._header_host, win)
            stk_rect = _rect_in(win._stack, win)
            assert hdr_rect.bottom() < stk_rect.top()
    finally:
        set_language("pt_BR")
        win.close()
        app.processEvents()
        clear_default_macros_dir_cache()
