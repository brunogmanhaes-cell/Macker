"""Testes da Biblioteca Rápida de Macros [F1], Presets de Auto Clicker [F4] e Config v2.1."""

from __future__ import annotations

from pathlib import Path

from macker.core.library import (
    delete_library_macro,
    list_library_macros,
    load_macro_from_library,
    sanitize_macro_filename,
    save_macro_to_library,
)
from macker.core.storage import load_config, save_config
from macker.models import (
    AppConfig,
    AutoClickerConfig,
    AutoClickerPreset,
    KeyboardAction,
    MacroDocument,
)


def test_macro_library_save_list_load_and_delete(tmp_path: Path) -> None:
    assert sanitize_macro_filename('Farm: W/Space * "v1"') == "Farm_ W_Space _ _v1"
    assert sanitize_macro_filename("   ") == "Nova_Macro"

    doc1 = MacroDocument(
        name="Farm Roblox",
        keyboard_actions=[
            KeyboardAction(
                id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=800
            )
        ],
    )
    doc2 = MacroDocument(name="Coleta Rapida")

    p1 = save_macro_to_library(doc1, directory=tmp_path)
    p2 = save_macro_to_library(doc2, directory=tmp_path)

    entries = list_library_macros(directory=tmp_path)
    assert [e.name for e in entries] == ["Coleta Rapida", "Farm Roblox"]

    loaded = load_macro_from_library(p1)
    assert loaded.name == "Farm Roblox"
    assert len(loaded.keyboard_actions) == 1

    assert delete_library_macro(p2) is True
    assert [e.name for e in list_library_macros(directory=tmp_path)] == ["Farm Roblox"]


def test_config_v2_1_presets_pip_and_flags_roundtrip(tmp_path: Path) -> None:
    cfg = AppConfig(
        theme="dark",
        always_on_top=True,
        beep_feedback=True,
        pip_x=120,
        pip_y=80,
        pip_last_mode="autoclicker",
        pip_opacity=75,
        pip_auto_fade=False,
        pip_focus_target_on_start=True,
        autoclicker_presets=[
            AutoClickerPreset(
                name="Farm 50ms",
                config=AutoClickerConfig(button="left", milliseconds=50, click_hold_ms=12),
            ),
            AutoClickerPreset(
                name="Segurar Direito",
                config=AutoClickerConfig(button="right", click_type="hold"),
            ),
        ],
    )

    path = save_config(cfg, tmp_path / "config.json")
    loaded = load_config(path)

    assert loaded.always_on_top is True
    assert loaded.beep_feedback is True
    assert (loaded.pip_x, loaded.pip_y) == (120, 80)
    assert loaded.pip_last_mode == "autoclicker"
    assert loaded.pip_opacity == 75
    assert loaded.pip_auto_fade is False
    assert loaded.pip_focus_target_on_start is True
    assert [(p.name, p.config.button, p.config.click_type) for p in loaded.autoclicker_presets] == [
        ("Farm 50ms", "left", "single"),
        ("Segurar Direito", "right", "hold"),
    ]
