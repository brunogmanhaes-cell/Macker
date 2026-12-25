"""Testes de persistência atômica JSON (.macker.json e config.json) e migração v1 -> v2."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from macker.core.storage import load_config, load_macro, save_config, save_macro
from macker.models import (
    AppConfig,
    AutoClickerConfig,
    CaptureFilters,
    HotkeyBinding,
    HotkeyConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    TargetWindowConfig,
)


def test_save_and_load_macro_roundtrip_v2(tmp_path: Path) -> None:
    doc = MacroDocument(
        name="W_Segurado_Com_Pulos",
        capture_filters=CaptureFilters(
            record_keyboard=True,
            record_mouse_buttons=False,
            record_mouse_movement=True,
            mouse_move_throttle_ms=12,
        ),
        playback_repeat=3,
        infinite_repeat=True,
        playback_speed=1.5,
        cycle_delay_ms=250,
        keyboard_actions=[
            KeyboardAction(
                id="kb-001",
                vk_code=87,
                scan_code=17,
                extended=False,
                key_name="W",
                start_ms=0,
                duration_ms=1200,
            ),
        ],
        mouse_events=[
            MouseEvent(id="ms-001", event_type="move", timestamp_ms=150, x=960, y=540),
        ],
    )

    out = save_macro(doc, tmp_path / "farm.macker.json")
    loaded = load_macro(out)

    assert loaded.name == "W_Segurado_Com_Pulos"
    assert loaded.infinite_repeat is True
    assert loaded.effective_cycles == 0
    assert loaded.cycle_delay_ms == 250
    assert loaded.playback_speed == 1.5
    assert loaded.mouse_events[0].editable is False


def test_v1_macro_repeat_zero_migrates_to_infinite_repeat(tmp_path: Path) -> None:
    v1_file = tmp_path / "legacy.macker.json"
    v1_file.write_text(
        json.dumps(
            {
                "version": "1.0",
                "name": "LegacyLoop",
                "playback_repeat": 0,
                "keyboard_actions": [],
                "mouse_events": [
                    {
                        "id": "ms-1",
                        "event_type": "down",
                        "timestamp_ms": 50,
                        "x": 10,
                        "y": 20,
                        "button": "left",
                        "editable": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    loaded = load_macro(v1_file)
    assert loaded.infinite_repeat is True
    assert loaded.effective_cycles == 0
    assert loaded.mouse_events[0].editable is False

    invalid = tmp_path / "invalid.macker.json"
    invalid.write_text(json.dumps({"hello": "world"}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_macro(invalid)


def test_save_and_load_config_v2_defaults_blank_hotkeys_and_v1_migration(
    tmp_path: Path,
) -> None:
    cfg_path = tmp_path / "config.json"

    # Arquivo ausente retorna defaults v2: tema escuro grafite e todos os atalhos em branco
    default_cfg = load_config(cfg_path)
    assert default_cfg.theme == "dark"
    assert default_cfg.hotkeys.record_toggle is None
    assert default_cfg.hotkeys.play_toggle is None
    assert default_cfg.hotkeys.autoclicker_toggle is None
    assert default_cfg.hotkeys.emergency_stop is None
    assert default_cfg.target_window.mode == "any"

    custom = AppConfig(
        theme="light",
        hotkeys=HotkeyConfig(
            record_toggle=HotkeyBinding(vk_code=0x70, ctrl=True),
            play_toggle=HotkeyBinding(vk_code=0x71, shift=True),
            autoclicker_toggle=None,
            emergency_stop=HotkeyBinding(vk_code=0x1B, shift=True),
        ),
        autoclicker=AutoClickerConfig(
            button="middle",
            click_type="double",
            seconds=1,
            milliseconds=250,
            click_hold_ms=15,
            position_mode="fixed",
            fixed_x=800,
            fixed_y=600,
            position_jitter_px=4,
        ),
        target_window=TargetWindowConfig(
            mode="window",
            hwnd=999,
            process_name="RobloxPlayerBeta.exe",
            window_title="Roblox",
        ),
        show_hud=True,
        countdown_s=3,
    )
    save_config(custom, cfg_path)
    loaded = load_config(cfg_path)

    assert loaded.theme == "light"
    assert loaded.hotkeys.record_toggle == HotkeyBinding(vk_code=0x70, ctrl=True)
    assert loaded.hotkeys.autoclicker_toggle is None
    assert loaded.autoclicker.click_hold_ms == 15
    assert loaded.autoclicker.position_jitter_px == 4
    assert loaded.target_window.process_name == "RobloxPlayerBeta.exe"
    assert loaded.show_hud is True
    assert loaded.countdown_s == 3

    # Migração de config v1
    v1_cfg_path = tmp_path / "config_v1.json"
    v1_cfg_path.write_text(
        json.dumps({"hotkeys": {"record_toggle_vk": 0x77, "play_toggle_vk": 0x78}}),
        encoding="utf-8",
    )
    migrated = load_config(v1_cfg_path)
    assert migrated.hotkeys.record_toggle == HotkeyBinding(vk_code=0x77)
    assert migrated.hotkeys.play_toggle == HotkeyBinding(vk_code=0x78)
    assert migrated.hotkeys.autoclicker_toggle is None

    # Arquivo corrompido cai graciosamente para padrão v2
    cfg_path.write_text("{corrupt json", encoding="utf-8")
    recovered = load_config(cfg_path)
    assert recovered.hotkeys.record_toggle is None
    assert recovered.theme == "dark"


def test_app_config_v3_1_defaults_and_sanitization(tmp_path: Path) -> None:
    # Config v3.0.0 legado (sem os 5 novos campos) carrega com defaults seguros
    legacy_path = tmp_path / "config_v3_0.json"
    legacy_path.write_text(json.dumps({"config_version": 2, "theme": "nord"}), encoding="utf-8")
    legacy = load_config(legacy_path)
    assert legacy.check_updates_on_startup is True
    assert legacy.onboarding_completed is False
    assert legacy.stop_on_user_input is False
    assert legacy.user_input_action == "stop"
    assert legacy.user_move_threshold_px == 40

    # Roundtrip com valores válidos
    cfg_path = tmp_path / "config_v3_1.json"
    cfg = AppConfig(
        check_updates_on_startup=False,
        onboarding_completed=True,
        stop_on_user_input=True,
        user_input_action="pause",
        user_move_threshold_px=120,
    )
    save_config(cfg, cfg_path)
    loaded = load_config(cfg_path)
    assert loaded.check_updates_on_startup is False
    assert loaded.onboarding_completed is True
    assert loaded.stop_on_user_input is True
    assert loaded.user_input_action == "pause"
    assert loaded.user_move_threshold_px == 120

    # Sanitização: clamp de threshold [10..500], fallback de ação inválida e null em check_updates
    sanitized = AppConfig.from_dict(
        {
            "check_updates_on_startup": None,
            "user_input_action": "teleport",
            "user_move_threshold_px": 9999,
        }
    )
    assert sanitized.check_updates_on_startup is True
    assert sanitized.user_input_action == "stop"
    assert sanitized.user_move_threshold_px == 500
    assert AppConfig(user_move_threshold_px=1).user_move_threshold_px == 10
