"""Testes v3.6.0 (Fase 5): integração de UI offscreen, IPC headless, widgets, CommandRegistry e i18n."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from macker.core.editor import MacroEditorService
from macker.core.i18n import EN_US, PT_BR, set_language
from macker.core.storage import save_config
from macker.models import (
    AntiAfkConfig,
    AppConfig,
    AppProfile,
    AutoClickerConfig,
    AutoClickerPreset,
    HumanizationConfig,
    SleepTimerConfig,
)
from macker.native.win32_startup import StartupManager
from macker.ui.autoclicker_tab import AutoClickerTab
from macker.ui.macro_tab import HumanizationDialog, MacroTab
from macker.ui.main_window import MainWindow
from macker.ui.settings_tab import SettingsTab

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


class _FakeRegistryBackend:
    """Backend em memória para impedir qualquer escrita no Registro real."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get_value(self, name: str) -> str | None:
        return self.values.get(name)

    def set_value(self, name: str, value: str) -> None:
        self.values[name] = value

    def delete_value(self, name: str) -> None:
        self.values.pop(name, None)


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyle("Fusion")
    return app


def _patch_isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    return cfg_file


def test_v36_i18n_exact_pt_br_en_us_parity() -> None:
    pt_keys = set(PT_BR.keys())
    en_keys = set(EN_US.keys())
    assert pt_keys == en_keys

    for key in pt_keys:
        pt_val = PT_BR[key]
        en_val = EN_US[key]
        assert isinstance(pt_val, str) and pt_val.strip(), f"Empty PT_BR key: {key}"
        assert isinstance(en_val, str) and en_val.strip(), f"Empty EN_US key: {key}"
        pt_ph = set(_PLACEHOLDER_RE.findall(pt_val))
        en_ph = set(_PLACEHOLDER_RE.findall(en_val))
        assert pt_ph == en_ph, f"Placeholder mismatch for {key}: {pt_ph} vs {en_ph}"


def test_main_window_headless_ipc_onboarding_registry_and_clean_shutdown(
    qt_app,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_isolated_paths(tmp_path, monkeypatch)
    set_language("pt_BR")

    cfg = AppConfig(
        profiles=[
            AppProfile(id="default", name="Padrão"),
            AppProfile(id="arena", name="Arena"),
        ],
        active_profile_id="default",
        onboarding_completed=False,
    )
    save_config(cfg)

    fake_reg = _FakeRegistryBackend()
    fake_mgr = StartupManager(backend=fake_reg)
    win = MainWindow(
        enable_hooks=False,
        start_minimized=False,
        headless=True,
        startup_manager=fake_mgr,
    )
    try:
        # Onboarding suprimido em headless e em start_minimized
        assert win._should_show_onboarding() is False
        assert win.isVisible() is False

        # status read-only não restaura janela
        status = win.handle_ipc_request({"action": "status"})
        assert status["ok"] is True
        assert status["active_profile_id"] == "default"
        assert status["player_state"] == "idle"
        assert status["clicker_state"] == "idle"
        assert status["anti_afk_running"] is False
        assert status["recorder_active"] is False
        assert win.isVisible() is False

        # stop_all
        stop_resp = win.handle_ipc_request({"action": "stop_all"})
        assert stop_resp == {"ok": True}
        assert win.isVisible() is False

        # switch_profile
        switch_resp = win.handle_ipc_request(
            {"action": "switch_profile", "profile_id": "arena"}
        )
        assert switch_resp["ok"] is True
        assert switch_resp["active_profile_id"] == "arena"
        assert win.isVisible() is False

        # clicker_control stop (seguro em offscreen sem SendInput)
        click_stop = win.handle_ipc_request(
            {"action": "clicker_control", "command": "stop"}
        )
        assert click_stop == {"ok": True, "clicker_state": "idle"}

        # play_macro rejeita UNC e arquivo ausente
        play_unc = win.handle_ipc_request(
            {"action": "play_macro", "path": r"\\server\share\farm.macker"}
        )
        assert play_unc == {"ok": False, "error": "unc_blocked"}

        missing_path = tmp_path / "does_not_exist.macker"
        play_missing = win.handle_ipc_request(
            {"action": "play_macro", "path": str(missing_path)}
        )
        assert play_missing == {"ok": False, "error": "file_not_found"}

        # CommandRegistry inclui os 4 novos comandos v3.6
        cmd_ids = {item.id for item in win._command_registry.collect()}
        assert {
            "action.anti_afk_toggle",
            "action.sleep_timer_toggle",
            "action.open_playlist",
            "action.auto_profile_toggle",
        }.issubset(cmd_ids)

        # SettingsTab._rows continua sendo exatamente 4 itens de 3-tupla com slot None
        assert len(win._settings_tab._rows) == 4
        for row in win._settings_tab._rows:
            assert len(row) == 3
            assert row[1].binding is None
    finally:
        win._force_quit = True
        win.shutdown(destroy_aux=True)


def test_main_window_should_show_onboarding_false_when_start_minimized(
    qt_app,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_isolated_paths(tmp_path, monkeypatch)
    fake_mgr = StartupManager(backend=_FakeRegistryBackend())
    win = MainWindow(
        enable_hooks=False,
        start_minimized=True,
        headless=False,
        startup_manager=fake_mgr,
    )
    try:
        assert win._should_show_onboarding() is False
    finally:
        win._force_quit = True
        win.shutdown(destroy_aux=True)


def test_macro_tab_busy_disables_v36_controls_and_humanization_reset(qt_app) -> None:
    tab = MacroTab(MacroEditorService())
    try:
        tab.set_runtime_state(recording=False, playback_state="idle")
        assert tab._add_action_btn.isEnabled() is True
        assert tab._playlist_btn.isEnabled() is True
        assert tab._coord_mode_btn.isEnabled() is True

        tab.set_runtime_state(recording=True, playback_state="idle")
        assert tab._add_action_btn.isEnabled() is False
        assert tab._playlist_btn.isEnabled() is False
        assert tab._coord_mode_btn.isEnabled() is False

        tab.set_runtime_state(recording=False, playback_state="playing")
        assert tab._add_action_btn.isEnabled() is False
        assert tab._playlist_btn.isEnabled() is False
        assert tab._coord_mode_btn.isEnabled() is False

        tab.set_runtime_state(recording=False, playback_state="idle")
        assert tab._add_action_btn.isEnabled() is True
        assert tab._playlist_btn.isEnabled() is True
        assert tab._coord_mode_btn.isEnabled() is True
    finally:
        tab.deleteLater()

    dlg = HumanizationDialog(
        HumanizationConfig(
            speed_variance_pct=10.0,
            key_duration_jitter_ms=15,
            cycle_delay_jitter_ms=200,
            smooth_mouse_curves=True,
            curve_steps=20,
            mouse_position_jitter_px=12,
            action_pause_min_ms=50,
            action_pause_max_ms=180,
        )
    )
    try:
        assert dlg._pos_jitter_spin.value() == 12
        assert dlg._pause_min_spin.value() == 50
        assert dlg._pause_max_spin.value() == 180

        dlg._reset_defaults()
        reset_cfg = dlg.get_config()
        assert reset_cfg.mouse_position_jitter_px == 0
        assert reset_cfg.action_pause_min_ms == 0
        assert reset_cfg.action_pause_max_ms == 0
        assert reset_cfg.speed_variance_pct == 0.0
        assert reset_cfg.key_duration_jitter_ms == 0
        assert reset_cfg.cycle_delay_jitter_ms == 0
        assert reset_cfg.smooth_mouse_curves is False
    finally:
        dlg.deleteLater()


def test_autoclicker_tab_relative_coords_visibility_and_preset_reset(qt_app) -> None:
    tab = AutoClickerTab()
    try:
        tab.show()
        preset_cfg = AutoClickerConfig(
            target_kind="mouse",
            position_mode="fixed",
            fixed_x=100,
            fixed_y=200,
            coord_mode="absolute",
            rel_x=10,
            rel_y=20,
        )
        tab.set_config(preset_cfg)
        tab.set_presets(
            [AutoClickerPreset(name="Farm", config=preset_cfg)],
            select_name="Farm",
        )
        qt_app.processEvents()

        # Em posição fixa + mouse, o bloco de coordenadas relativas fica visível
        assert tab._coord_host.isVisible() is True
        assert tab._coord_mode_combo.isEnabled() is True
        assert tab._rel_x_spin.isEnabled() is False
        assert tab._rel_y_spin.isEnabled() is False

        # Trocar para window_relative habilita rel_x/rel_y e desmarca o preset
        idx = tab._coord_mode_combo.findData("window_relative")
        assert idx >= 0
        tab._coord_mode_combo.setCurrentIndex(idx)
        qt_app.processEvents()

        assert tab._rel_x_spin.isEnabled() is True
        assert tab._rel_y_spin.isEnabled() is True
        assert tab._preset_combo.currentIndex() == 0

        tab._rel_x_spin.setValue(42)
        tab._rel_y_spin.setValue(84)
        updated = tab.get_config()
        assert updated.coord_mode == "window_relative"
        assert updated.rel_x == 42
        assert updated.rel_y == 84

        # Voltar para posição atual do cursor oculta o bloco relativo
        tab._rb_current_pos.setChecked(True)
        qt_app.processEvents()
        assert tab._coord_host.isVisible() is False
    finally:
        tab.deleteLater()


def test_settings_tab_rows_automation_and_startup_signals_and_setters(qt_app) -> None:
    tab = SettingsTab(use_hook_capture=False)
    try:
        # Contrato congelado: 4 itens de 3-tupla
        assert len(tab._rows) == 4
        for row in tab._rows:
            assert len(row) == 3

        auto_events: list[tuple] = []
        startup_events: list[tuple[bool, bool]] = []
        anti_afk_toggles: list[bool] = []
        sleep_toggles: list[bool] = []

        tab.automation_settings_changed.connect(
            lambda a, b, c, d: auto_events.append((a, b, c, d))
        )
        tab.startup_settings_changed.connect(
            lambda en, mn: startup_events.append((en, mn))
        )
        tab.anti_afk_toggle_requested.connect(lambda: anti_afk_toggles.append(True))
        tab.sleep_timer_toggle_requested.connect(lambda: sleep_toggles.append(True))

        tab.set_automation_config(
            True,
            750,
            AntiAfkConfig(
                enabled=True,
                mode="key_tap",
                interval_s=45,
                jitter_s=5,
                jiggle_px=3,
                key_vk_code=0x7E,
                only_when_target_focused=False,
            ),
            SleepTimerConfig(
                mode="duration",
                duration_min=30,
                stop_at_hhmm="23:45",
                idle_trigger_enabled=True,
                idle_trigger_s=120,
                action="pause_all",
            ),
        )
        # Setters não disparam sinais espúrios
        assert auto_events == []
        assert startup_events == []

        tab.set_startup_config(True, True)
        assert startup_events == []
        assert tab._cb_start_windows.isChecked() is True
        assert tab._cb_start_minimized.isChecked() is True

        tab.set_anti_afk_running(True)
        tab.set_sleep_timer_status("29:59", active=True)
        assert tab._sleep_status_lbl.text() == "29:59"

        # Editar controles emite sinais com payload esperado
        tab._profile_poll_spin.setValue(900)
        assert len(auto_events) == 1
        auto_switch, poll_ms, afk_cfg, sleep_cfg = auto_events[0]
        assert auto_switch is True
        assert poll_ms == 900
        assert afk_cfg.mode == "key_tap"
        assert afk_cfg.key_vk_code == 0x7E
        assert sleep_cfg.mode == "duration"
        assert sleep_cfg.duration_min == 30
        assert sleep_cfg.action == "pause_all"

        tab._cb_start_minimized.setChecked(False)
        assert startup_events == [(True, False)]

        tab._anti_afk_btn.click()
        tab._sleep_timer_btn.click()
        assert len(anti_afk_toggles) == 1
        assert len(sleep_toggles) == 1
    finally:
        tab.deleteLater()
