"""Testes da Fase 4 (v3.3.0 - 3.4): Perfis por Jogo / Aplicativo."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.i18n import set_language
from macker.core.library import clear_default_macros_dir_cache, save_macro_to_library
from macker.core.storage import load_config, save_config
from macker.models import (
    DEFAULT_PROFILE_ID,
    AppConfig,
    AppProfile,
    AutoClickerConfig,
    AutoClickerPreset,
    HotkeyBinding,
    HotkeyConfig,
    MacroDocument,
    TargetWindowConfig,
)
from macker.native.win32_hooks import RawKeyboardEvent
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


def test_legacy_config_migration_preserves_root_fields(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    legacy = {
        "config_version": 2,
        "theme": "nord",
        "language": "en_US",
        "countdown_s": 3,
        "beep_feedback": True,
        "target_window": {
            "mode": "window",
            "hwnd": 999999,
            "process_name": "notepad.exe",
            "window_title": "Untitled",
            "resume_delay_ms": 250,
        },
        "hotkeys": {"play_toggle": {"vk_code": 0x70, "ctrl": False, "shift": False, "alt": False}},
    }
    cfg_path.write_text(json.dumps(legacy), encoding="utf-8")

    cfg = load_config(cfg_path)
    assert cfg.theme == "nord"
    assert cfg.language == "en_US"
    assert cfg.countdown_s == 3
    assert cfg.beep_feedback is True
    assert cfg.target_window.process_name == "notepad.exe"
    assert cfg.target_window.hwnd == 0
    assert cfg.hotkeys.play_toggle is not None and cfg.hotkeys.play_toggle.vk_code == 0x70
    assert cfg.active_profile_id == DEFAULT_PROFILE_ID
    assert cfg.get_profile(DEFAULT_PROFILE_ID) is not None


def test_default_profile_invariant_no_hwnd_and_corrupt_entries(tmp_path: Path) -> None:
    raw = {
        "profiles": [
            "bad-item",
            {"name": "Missing id"},
            {
                "id": "rpg",
                "name": "RPG",
                "target_window": {
                    "mode": "window",
                    "hwnd": 123456,
                    "process_name": "game.exe",
                    "window_title": "Epic RPG",
                },
                "theme": "invalid_theme_xyz",
                "macro_category": r"RPG\Raids",
            },
            {"id": "RPG", "name": "Duplicate"},
        ],
        "active_profile_id": "nonexistent",
    }
    cfg = AppConfig.from_dict(raw)
    assert cfg.active_profile_id == DEFAULT_PROFILE_ID
    assert cfg.get_profile(DEFAULT_PROFILE_ID) is not None
    rpg = cfg.get_profile("rpg")
    assert rpg is not None
    assert rpg.name == "RPG"
    assert rpg.target_window.hwnd == 0
    assert rpg.theme is None
    assert rpg.macro_category == "RPG/Raids"
    assert len(cfg.profiles) == 2  # default + rpg

    # Serialização nunca persiste hwnd
    out_path = tmp_path / "out.json"
    rpg.target_window.hwnd = 777777
    save_config(cfg, out_path)
    saved = json.loads(out_path.read_text(encoding="utf-8"))
    for p in saved["profiles"]:
        assert p["target_window"]["hwnd"] == 0


def test_hotkey_manager_clears_pressed_vks_on_set_config() -> None:
    fake = _FakeHookManager()
    mgr = GlobalHotkeyManager(fake, HotkeyConfig(), key_state_fn=None)  # type: ignore[arg-type]
    # Simula tecla presa antes de trocar de perfil
    fake.key_listeners[0](RawKeyboardEvent(True, 0x71, 0, False, 0.0))
    assert 0x71 in mgr.get_pressed_vks()
    mgr.set_config(HotkeyConfig(play_toggle=HotkeyBinding(vk_code=0x71)))
    assert mgr.get_pressed_vks() == set()


def test_apply_profile_full_crud_dirty_guard_and_pip_sync(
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

    macro_rpg = save_macro_to_library(
        MacroDocument(name="ComboRPG"), directory=lib_dir, category="RPG", extension=".macker"
    )
    cfg = AppConfig(
        theme="dark",
        hotkeys=HotkeyConfig(
            play_toggle=HotkeyBinding(vk_code=0x70),
            emergency_stop=HotkeyBinding(vk_code=0x7B),
        ),
        autoclicker_presets=[
            AutoClickerPreset(name="FastRPG", config=AutoClickerConfig(milliseconds=25))
        ],
        profiles=[
            AppProfile.create_default(),
            AppProfile(
                id="rpg",
                name="Meu RPG",
                target_window=TargetWindowConfig(
                    mode="window",
                    process_name="rpg.exe",
                    window_title="RPG Window",
                ),
                macro_category="RPG",
                default_macro_path=str(macro_rpg),
                autoclicker_preset="FastRPG",
                theme="amethyst",
                hotkeys_override=HotkeyConfig(
                    play_toggle=HotkeyBinding(vk_code=0x72),
                    # emergency_stop omitido -> deve herdar F12 global!
                ),
            ),
        ],
    )
    save_config(cfg, cfg_file)

    set_language("pt_BR")
    win = MainWindow(enable_hooks=False)
    try:
        # Perfil padrão não pode ser excluído nem renomeado via UI/slot
        win._on_delete_profile(DEFAULT_PROFILE_ID)
        assert win._config.get_profile(DEFAULT_PROFILE_ID) is not None
        assert win._settings_tab._profile_del_btn.isEnabled() is False

        # Cancela troca se houver alteração não salva e usuário recusar
        win._editor.mark_dirty()
        monkeypatch.setattr(win, "_confirm_discard_unsaved", lambda: False)
        assert win.apply_profile("rpg", interactive=True) is False
        assert win._config.active_profile_id == DEFAULT_PROFILE_ID

        # Aceita troca -> atualiza alvo, categoria, macro, preset, tema (sem sobrescrever base), hotkeys e PiP
        monkeypatch.setattr(win, "_confirm_discard_unsaved", lambda: True)
        assert win.apply_profile("rpg", interactive=True) is True
        assert win._config.active_profile_id == "rpg"
        assert win._config.target_window.process_name == "rpg.exe"
        assert win._config.target_window.hwnd == 0
        cat, _fav, _q = win._macro_tab.get_library_filters()
        assert cat == "RPG"
        assert win._current_macro_path == macro_rpg
        assert win._clicker_tab.get_config().milliseconds == 25
        assert win._theme == "amethyst"
        assert win._config.theme == "dark"  # tema global base preservado
        assert win._hotkeys.config.play_toggle is not None
        assert win._hotkeys.config.play_toggle.vk_code == 0x72
        assert win._hotkeys.config.emergency_stop is not None
        assert win._hotkeys.config.emergency_stop.vk_code == 0x7B  # herdado
        assert win._pip._profile_combo.currentData() == "rpg"

        # CRUD: duplicar, renomear e excluir perfil ativo (volta para default)
        win._on_duplicate_profile("rpg")
        assert len(win._config.profiles) == 3
        monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_kw: ("RPG Renomeado", True))
        win._on_rename_profile("rpg")
        assert win._config.get_profile("rpg").name == "RPG Renomeado"  # type: ignore[union-attr]
        monkeypatch.setattr(
            QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.Yes
        )
        win._on_delete_profile("rpg")
        assert win._config.get_profile("rpg") is None
        assert win._config.active_profile_id == DEFAULT_PROFILE_ID
    finally:
        set_language("pt_BR")
        win.close()
        app.processEvents()
        clear_default_macros_dir_cache()


def test_apply_profile_blocked_in_all_5_busy_states(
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

    cfg = AppConfig(profiles=[AppProfile.create_default(), AppProfile(id="fps", name="FPS")])
    save_config(cfg, cfg_file)

    win = MainWindow(enable_hooks=False)
    try:
        # 1. recorder
        monkeypatch.setattr(type(win._recorder), "is_recording", property(lambda _s: True))
        assert win.apply_profile("fps") is False
        monkeypatch.undo()

        # Reaplica patches de caminho
        monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
        monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
        monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)

        # 2. player
        with monkeypatch.context() as m:
            m.setattr(type(win._player), "is_playing", property(lambda _s: True))
            assert win.apply_profile("fps") is False

        # 3. autoclicker
        with monkeypatch.context() as m:
            m.setattr(type(win._autoclicker), "is_running", property(lambda _s: True))
            assert win.apply_profile("fps") is False

        # 4. countdown
        win._countdown_kind = "record"
        assert win.apply_profile("fps") is False
        win._countdown_kind = None

        # 5. picker overlay
        with monkeypatch.context() as m:
            m.setattr(win._picker_overlay, "isVisible", lambda: True)
            assert win.apply_profile("fps") is False
    finally:
        win.close()
        app.processEvents()
        clear_default_macros_dir_cache()


def test_apply_profile_rollback_on_exception(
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

    cfg = AppConfig(
        theme="dark",
        profiles=[
            AppProfile.create_default(),
            AppProfile(
                id="boom",
                name="Boom",
                target_window=TargetWindowConfig(mode="window", process_name="boom.exe"),
                theme="rose",
            ),
        ],
    )
    save_config(cfg, cfg_file)

    win = MainWindow(enable_hooks=False)
    try:
        def _fail(_theme: str) -> None:
            raise RuntimeError("injected theme failure")

        monkeypatch.setattr(win, "_apply_profile_theme", _fail)
        assert win.apply_profile("boom", interactive=False) is False
        assert win._config.active_profile_id == DEFAULT_PROFILE_ID
        assert win._config.target_window.mode == "any"
        assert win._theme == "dark"
    finally:
        win.close()
        app.processEvents()
        clear_default_macros_dir_cache()
