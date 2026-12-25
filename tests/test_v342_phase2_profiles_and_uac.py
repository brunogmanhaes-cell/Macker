"""Testes de regressão da Fase 2 (v3.4.2): Perfis, recuperação UAC e ciclo de vida auxiliar."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QInputDialog

from macker.core.library import clear_default_macros_dir_cache, save_macro_to_library
from macker.core.storage import save_config
from macker.models import (
    AppConfig,
    AppProfile,
    HotkeyBinding,
    HotkeyConfig,
    MacroDocument,
    TargetWindowConfig,
)
from macker.ui.main_window import MainWindow


def _setup_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    cfg_file = tmp_path / "config.json"
    meta_file = tmp_path / "library_meta.json"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.storage.get_default_library_meta_path", lambda: meta_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: tmp_path / "legacy")
    clear_default_macros_dir_cache()
    return cfg_file, meta_file


def test_uac_cancel_recovers_update_check_in_progress_and_subfolder_watcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _setup_env(tmp_path, monkeypatch)
    rpg_dir = tmp_path / "macros" / "RPG"
    rpg_dir.mkdir(parents=True)

    win = MainWindow(enable_hooks=False)
    try:
        win._update_check_in_progress = True
        deleted: list[str] = []
        monkeypatch.setattr(win._hud, "deleteLater", lambda: deleted.append("hud"))
        monkeypatch.setattr(win._pip, "deleteLater", lambda: deleted.append("pip"))
        monkeypatch.setattr(win._picker_overlay, "deleteLater", lambda: deleted.append("picker"))
        monkeypatch.setattr("macker.ui.main_window.restart_as_admin", lambda **_kw: False)

        win._on_restart_as_admin()
        assert win._update_cancel_event.is_set() is False
        assert win._update_check_in_progress is False
        watched = {str(Path(p).resolve()) for p in win._macros_watcher.directories()}
        assert str(rpg_dir.resolve()) in watched
        assert deleted == []
    finally:
        win._force_quit = True
        win.shutdown(destroy_aux=True)
        clear_default_macros_dir_cache()


def test_boot_applies_active_non_default_profile_respects_cli_macro_and_keeps_default_target_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    cfg_file, _meta = _setup_env(tmp_path, monkeypatch)

    macros_dir = tmp_path / "macros"
    (macros_dir / "FPS").mkdir(parents=True)
    prof_macro = save_macro_to_library(
        MacroDocument(name="ProfMacro"), directory=macros_dir, category="FPS", extension=".macker"
    )
    cli_macro = save_macro_to_library(
        MacroDocument(name="CliMacro"), directory=macros_dir, extension=".macker"
    )

    cfg = AppConfig(
        theme="dark",
        active_profile_id="fps",
        hotkeys=HotkeyConfig(record_toggle=HotkeyBinding(vk_code=0x77)),  # F8
        profiles=[
            AppProfile.create_default(),
            AppProfile(
                id="fps",
                name="FPS",
                theme="nord",
                macro_category="FPS",
                default_macro_path=str(prof_macro),
                hotkeys_override=HotkeyConfig(record_toggle=HotkeyBinding(vk_code=0x78)),  # F9
            ),
        ],
    )
    save_config(cfg, cfg_file)

    # 1) Boot normal aplica perfil ativo não-default
    win = MainWindow(enable_hooks=False)
    try:
        assert win._theme == "nord"
        cat, _fav, _q = win._macro_tab.get_library_filters()
        assert cat == "FPS"
        assert win._effective_hotkeys.record_toggle is not None
        assert win._effective_hotkeys.record_toggle.vk_code == 0x78
        assert win._editor.document.name == "ProfMacro"
    finally:
        win._force_quit = True
        win.shutdown()
        clear_default_macros_dir_cache()

    # 2) Boot com initial_macro_file respeita macro da CLI
    win_cli = MainWindow(enable_hooks=False, initial_macro_file=cli_macro)
    try:
        assert win_cli._theme == "nord"
        assert win_cli._editor.document.name == "CliMacro"
    finally:
        win_cli._force_quit = True
        win_cli.shutdown()
        clear_default_macros_dir_cache()

    # 3) Boot com active_profile_id="default" preserva target_window legado da raiz
    legacy_cfg = AppConfig(
        active_profile_id="default",
        target_window=TargetWindowConfig(
            mode="window", hwnd=0, process_name="notepad.exe", window_title="Notes"
        ),
        profiles=[AppProfile.create_default()],
    )
    save_config(legacy_cfg, cfg_file)
    win_def = MainWindow(enable_hooks=False)
    try:
        assert win_def._config.target_window.mode == "window"
        assert win_def._config.target_window.process_name == "notepad.exe"
    finally:
        win_def._force_quit = True
        win_def.shutdown()
        clear_default_macros_dir_cache()


def test_profile_hotkeys_override_propagates_to_recorder_guard_hold_to_run_and_survives_global_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    cfg_file, _meta = _setup_env(tmp_path, monkeypatch)

    cfg = AppConfig(
        stop_on_user_input=True,
        hotkeys=HotkeyConfig(
            record_toggle=HotkeyBinding(vk_code=0x77),  # F8
            autoclicker_toggle=HotkeyBinding(vk_code=0x76),  # F7
            emergency_stop=HotkeyBinding(vk_code=0x1B),  # Esc
        ),
        active_profile_id="gamer",
        profiles=[
            AppProfile.create_default(),
            AppProfile(
                id="gamer",
                name="Gamer",
                hotkeys_override=HotkeyConfig(
                    record_toggle=HotkeyBinding(vk_code=0x78),  # F9
                    autoclicker_toggle=HotkeyBinding(vk_code=0x79),  # F10
                ),
            ),
        ],
    )
    save_config(cfg, cfg_file)

    win = MainWindow(enable_hooks=False)
    try:
        rec_kwargs: dict[str, object] = {}
        monkeypatch.setattr(
            win._recorder, "start", lambda *a, **kw: rec_kwargs.update(kw)
        )
        win._begin_recording_now()
        ignored = rec_kwargs["ignored_bindings"]
        assert isinstance(ignored, list)
        assert {b.vk_code for b in ignored} == {0x78, 0x1B}

        guard_kwargs: dict[str, object] = {}
        monkeypatch.setattr(
            win._user_input_guard, "arm", lambda **kw: guard_kwargs.update(kw)
        )
        win._sync_user_input_guard("running")
        armed_hk = guard_kwargs["hotkeys"]
        assert isinstance(armed_hk, HotkeyConfig)
        assert armed_hk.record_toggle is not None and armed_hk.record_toggle.vk_code == 0x78
        assert armed_hk.autoclicker_toggle is not None and armed_hk.autoclicker_toggle.vk_code == 0x79

        # Editar hotkeys globais mantém override do perfil ativo (e atualiza herança de emergency_stop)
        new_global = HotkeyConfig(
            record_toggle=HotkeyBinding(vk_code=0x75),  # F6
            emergency_stop=HotkeyBinding(vk_code=0x7B),  # F12
        )
        win._on_hotkeys_changed(new_global)
        assert win._effective_hotkeys.record_toggle is not None
        assert win._effective_hotkeys.record_toggle.vk_code == 0x78
        assert win._effective_hotkeys.emergency_stop is not None
        assert win._effective_hotkeys.emergency_stop.vk_code == 0x7B

        # _on_ui_poll_tick usa _effective_hotkeys.autoclicker_toggle (F10)
        seen_skip: list[int | None] = []
        win._config.autoclicker.activation_mode = "hold"
        win._config.autoclicker.target_kind = "keyboard"
        win._config.autoclicker.key_vk_code = 0x79
        monkeypatch.setattr(type(win._player), "is_playing", property(lambda _s: True))
        monkeypatch.setattr(type(win._autoclicker), "is_running", property(lambda _s: True))
        monkeypatch.setattr(
            win._hotkeys,
            "reconcile_hold_states",
            lambda skip_autoclicker_vk=None: seen_skip.append(skip_autoclicker_vk),
        )
        win._on_ui_poll_tick()
        assert seen_skip == [0x79]
    finally:
        win._force_quit = True
        win.shutdown()
        clear_default_macros_dir_cache()


def test_create_blank_profile_applies_clean_state_immediately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    cfg_file, _meta = _setup_env(tmp_path, monkeypatch)

    cfg = AppConfig(
        theme="dark",
        active_profile_id="styled",
        profiles=[
            AppProfile.create_default(),
            AppProfile(
                id="styled",
                name="Styled",
                theme="nord",
                hotkeys_override=HotkeyConfig(record_toggle=HotkeyBinding(vk_code=0x78)),
            ),
        ],
    )
    save_config(cfg, cfg_file)
    win = MainWindow(enable_hooks=False)
    try:
        assert win._theme == "nord"
        monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_kw: ("Cloned", True))
        win._on_create_profile(from_current=True)
        cloned = win._config.get_active_profile()
        assert cloned.name == "Cloned"
        assert cloned.hotkeys_override is not None
        assert cloned.hotkeys_override.record_toggle is not None
        assert cloned.hotkeys_override.record_toggle.vk_code == 0x78

        monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_kw: ("Clean", True))
        win._on_create_profile(from_current=False)
        assert win._config.get_active_profile().name == "Clean"
        assert win._theme == "dark"
        assert win._effective_hotkeys.record_toggle is None
    finally:
        win._force_quit = True
        win.shutdown()
        clear_default_macros_dir_cache()


def test_final_close_event_schedules_delete_later_for_aux_top_level_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _setup_env(tmp_path, monkeypatch)
    win = MainWindow(enable_hooks=False)
    try:
        deleted: list[str] = []
        monkeypatch.setattr(win._hud, "deleteLater", lambda: deleted.append("hud"))
        monkeypatch.setattr(win._pip, "deleteLater", lambda: deleted.append("pip"))
        monkeypatch.setattr(win._picker_overlay, "deleteLater", lambda: deleted.append("picker"))

        # shutdown() padrão (ex.: pré-UAC) NÃO pode destruir auxiliares
        win.shutdown()
        assert deleted == []

        # closeEvent definitivo chama shutdown(destroy_aux=True)
        win._force_quit = True
        win.close()
        assert set(deleted) == {"hud", "pip", "picker"}
        assert win._pip._allow_close is True
    finally:
        clear_default_macros_dir_cache()
