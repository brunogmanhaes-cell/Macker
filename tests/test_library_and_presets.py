"""Testes da pasta macros/, migração legada, Presets de Auto Clicker e Config v2.2."""

from __future__ import annotations

from pathlib import Path

import pytest

from macker.core.library import (
    clear_default_macros_dir_cache,
    delete_library_macro,
    duplicate_library_macro,
    get_default_macros_dir,
    list_library_macros,
    load_macro_from_library,
    migrate_legacy_macros,
    rename_library_macro,
    sanitize_macro_filename,
    save_macro_to_library,
)
from macker.core.storage import load_config, save_config
from macker.models import (
    VALID_THEMES,
    AppConfig,
    AutoClickerConfig,
    AutoClickerPreset,
    KeyboardAction,
    MacroDocument,
)
from macker.ui.theme import THEMES, build_stylesheet, get_tokens, is_dark_theme


def test_macro_library_save_list_load_rename_and_delete(tmp_path: Path) -> None:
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

    # Renomeação atualiza nome do arquivo e nome interno sem permitir colisão
    with pytest.raises(FileExistsError):
        rename_library_macro(p1, "Coleta Rapida")

    renamed_path = rename_library_macro(p1, "Farm VIP")
    assert renamed_path.name == "Farm VIP.macker.json"
    assert not p1.exists()
    assert load_macro_from_library(renamed_path).name == "Farm VIP"

    assert delete_library_macro(p2) is True
    assert [e.name for e in list_library_macros(directory=tmp_path)] == ["Farm VIP"]


def test_default_macros_dir_and_legacy_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    clear_default_macros_dir_cache()
    try:
        # Isolado em tmp_path para nunca escrever em E:\Macro\macros durante testes (AUD-72)
        default_dir = get_default_macros_dir()
        assert default_dir == tmp_path / "macros"

        legacy_dir = tmp_path / "legacy_appdata_macros"
        target_dir = tmp_path / "app_macros"
        legacy_dir.mkdir()
        target_dir.mkdir()

        legacy_doc = MacroDocument(name="JogarComidaClubex")
        save_macro_to_library(legacy_doc, directory=legacy_dir)
        (legacy_dir / "config.json").write_text("{}", encoding="utf-8")

        # Já existe uma macro com mesmo nome na pasta destino -> não deve sobrescrever
        existing = target_dir / "JaExiste.macker.json"
        existing.write_text('{"marker": "destino"}', encoding="utf-8")
        (legacy_dir / "JaExiste.macker.json").write_text('{"marker": "legado"}', encoding="utf-8")

        migrated = migrate_legacy_macros(target_dir=target_dir, legacy_dir=legacy_dir)
        assert [p.name for p in migrated] == ["JogarComidaClubex.macker.json"]
        assert (target_dir / "JogarComidaClubex.macker.json").exists()
        assert not (target_dir / "config.json").exists()
        assert existing.read_text(encoding="utf-8") == '{"marker": "destino"}'
    finally:
        clear_default_macros_dir_cache()


def test_config_v2_2_presets_pip_and_flags_roundtrip(tmp_path: Path) -> None:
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
        last_macro_path=str(tmp_path / "macros" / "Farm.macker.json"),
        macro_cards_collapsed=True,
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
    assert loaded.last_macro_path == str(tmp_path / "macros" / "Farm.macker.json")
    assert loaded.macro_cards_collapsed is True
    assert [(p.name, p.config.button, p.config.click_type) for p in loaded.autoclicker_presets] == [
        ("Farm 50ms", "left", "single"),
        ("Segurar Direito", "right", "hold"),
    ]


def test_duplicate_library_macro_creates_incremental_copies_without_overwriting(
    tmp_path: Path,
) -> None:
    doc = MacroDocument(
        name="TreinarNoClubex",
        keyboard_actions=[
            KeyboardAction(
                id="kb-1", vk_code=0x45, scan_code=18, key_name="E", start_ms=0, duration_ms=100
            )
        ],
    )
    original_path = save_macro_to_library(doc, directory=tmp_path)

    copy1_path = duplicate_library_macro(original_path)
    copy2_path = duplicate_library_macro(original_path)

    assert copy1_path.name == "TreinarNoClubex (Cópia).macker.json"
    assert copy2_path.name == "TreinarNoClubex (Cópia 2).macker.json"
    assert original_path.exists()
    assert load_macro_from_library(original_path).name == "TreinarNoClubex"
    assert load_macro_from_library(copy1_path).name == "TreinarNoClubex (Cópia)"
    assert load_macro_from_library(copy2_path).name == "TreinarNoClubex (Cópia 2)"
    assert len(load_macro_from_library(copy1_path).keyboard_actions) == 1

    with pytest.raises(FileNotFoundError):
        duplicate_library_macro(tmp_path / "inexistente.macker.json")


def test_all_eight_themes_roundtrip_and_invalid_fallback(tmp_path: Path) -> None:
    assert len(VALID_THEMES) == 8
    assert set(THEMES.keys()) == set(VALID_THEMES)

    base_keys = set(get_tokens("dark").keys())
    assert "accent_fg" in base_keys
    for theme_id in VALID_THEMES:
        spec = THEMES[theme_id]
        assert set(spec.tokens.keys()) == base_keys
        assert is_dark_theme(theme_id) is (theme_id != "light")

        cfg_path = tmp_path / f"cfg_{theme_id}.json"
        save_config(AppConfig(theme=theme_id), cfg_path)
        assert load_config(cfg_path).theme == theme_id
        qss = build_stylesheet(theme_id)
        assert spec.tokens["accent"] in qss

    fallback = AppConfig.from_dict({"theme": "tema_desconhecido"})
    assert fallback.theme == "dark"
