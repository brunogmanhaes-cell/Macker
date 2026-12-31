"""Testes de contrato e retrocompatibilidade do OverlayConfig (v3.8.0)."""

from __future__ import annotations

import json
from pathlib import Path

from macker.core.storage import load_config, save_config
from macker.models import AppConfig, OverlayConfig


def test_overlay_config_safe_defaults() -> None:
    cfg = OverlayConfig()
    assert cfg.keystroke_osd_enabled is False
    assert cfg.keystroke_osd_show_mouse is True
    assert cfg.keystroke_osd_anchor == "bottom_left"
    assert cfg.keystroke_osd_x is None
    assert cfg.keystroke_osd_y is None
    assert cfg.keystroke_osd_opacity == 88
    assert cfg.keystroke_osd_fade_ms == 1500
    assert cfg.keystroke_osd_max_items == 5

    assert cfg.click_points_overlay_enabled is False
    assert cfg.click_points_show_macro is True
    assert cfg.click_points_show_autoclicker is True
    assert cfg.click_points_max_macro_markers == 120

    assert cfg.picker_loupe_enabled is True
    assert cfg.picker_loupe_zoom == 4
    assert cfg.picker_color_format == "hex"

    assert cfg.target_border_enabled is False
    assert cfg.target_border_thickness_px == 3

    assert cfg.hud_unlocked is False
    assert cfg.hud_x is None
    assert cfg.hud_y is None
    assert cfg.hud_show_progress is True
    assert cfg.hud_show_eta is True
    assert cfg.hud_show_cps is True

    assert cfg.dry_run_show_trail is True
    assert cfg.dry_run_show_ripples is True
    assert cfg.session_panel_collapsed is True


def test_app_config_overlay_roundtrip(tmp_path: Path) -> None:
    cfg = AppConfig()
    cfg.show_hud = True
    cfg.overlays = OverlayConfig(
        keystroke_osd_enabled=True,
        keystroke_osd_show_mouse=False,
        keystroke_osd_anchor="custom",
        keystroke_osd_x=-320,
        keystroke_osd_y=140,
        keystroke_osd_opacity=72,
        keystroke_osd_fade_ms=2800,
        keystroke_osd_max_items=8,
        click_points_overlay_enabled=True,
        click_points_show_macro=False,
        click_points_show_autoclicker=True,
        click_points_max_macro_markers=250,
        picker_loupe_enabled=False,
        picker_loupe_zoom=8,
        picker_color_format="rgb",
        target_border_enabled=True,
        target_border_thickness_px=6,
        hud_unlocked=True,
        hud_x=1200,
        hud_y=-120,
        hud_show_progress=False,
        hud_show_eta=True,
        hud_show_cps=False,
        dry_run_show_trail=False,
        dry_run_show_ripples=True,
        session_panel_collapsed=False,
    )

    path = tmp_path / "config.json"
    save_config(cfg, path)
    loaded = load_config(path)

    assert loaded.show_hud is True
    assert loaded.overlays == cfg.overlays


def test_legacy_config_without_overlays_loads_safe_defaults(tmp_path: Path) -> None:
    legacy = {
        "config_version": 2,
        "theme": "nord",
        "language": "en_US",
        "show_hud": True,
        "hotkeys": {
            "record_toggle": None,
            "play_toggle": None,
            "autoclicker_toggle": None,
            "emergency_stop": None,
        },
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(legacy), encoding="utf-8")

    loaded = load_config(path)
    assert loaded.theme == "nord"
    assert loaded.language == "en_US"
    assert loaded.show_hud is True
    assert loaded.overlays.keystroke_osd_enabled is False
    assert loaded.overlays.click_points_overlay_enabled is False
    assert loaded.overlays.target_border_enabled is False
    assert loaded.overlays.hud_unlocked is False
    assert loaded.overlays.session_panel_collapsed is True
    assert loaded.overlays.picker_loupe_zoom == 4
    assert loaded.overlays.picker_color_format == "hex"


def test_overlay_config_clamping_and_invalid_values() -> None:
    cfg = OverlayConfig.from_dict(
        {
            "keystroke_osd_opacity": 5,
            "keystroke_osd_fade_ms": 999_999,
            "keystroke_osd_max_items": True,
            "keystroke_osd_anchor": "invalid_corner",
            "click_points_max_macro_markers": 1,
            "picker_loupe_zoom": 6,
            "picker_color_format": "hsl",
            "target_border_thickness_px": 99,
        }
    )
    assert cfg.keystroke_osd_opacity == 40
    assert cfg.keystroke_osd_fade_ms == 10_000
    assert cfg.keystroke_osd_max_items == 5
    assert cfg.keystroke_osd_anchor == "bottom_left"
    assert cfg.click_points_max_macro_markers == 10
    assert cfg.picker_loupe_zoom == 4
    assert cfg.picker_color_format == "hex"
    assert cfg.target_border_thickness_px == 10

    cfg_high = OverlayConfig.from_dict(
        {
            "keystroke_osd_opacity": 250,
            "keystroke_osd_fade_ms": 10,
            "keystroke_osd_max_items": 50,
            "click_points_max_macro_markers": 5000,
            "picker_loupe_zoom": True,
            "target_border_thickness_px": -4,
        }
    )
    assert cfg_high.keystroke_osd_opacity == 100
    assert cfg_high.keystroke_osd_fade_ms == 300
    assert cfg_high.keystroke_osd_max_items == 12
    assert cfg_high.click_points_max_macro_markers == 500
    assert cfg_high.picker_loupe_zoom == 4
    assert cfg_high.target_border_thickness_px == 1


def test_overlay_config_partial_coordinate_pair_normalized_to_none() -> None:
    cfg = OverlayConfig(
        keystroke_osd_x=100,
        keystroke_osd_y=None,
        hud_x=None,
        hud_y=200,
    )
    assert cfg.keystroke_osd_x is None
    assert cfg.keystroke_osd_y is None
    assert cfg.hud_x is None
    assert cfg.hud_y is None

    loaded = OverlayConfig.from_dict(
        {"keystroke_osd_x": 500, "hud_y": -50}
    )
    assert loaded.keystroke_osd_x is None
    assert loaded.keystroke_osd_y is None
    assert loaded.hud_x is None
    assert loaded.hud_y is None

    clamped = OverlayConfig.from_dict(
        {
            "keystroke_osd_x": -999_999,
            "keystroke_osd_y": 999_999,
            "hud_x": -40_000,
            "hud_y": 40_000,
        }
    )
    assert clamped.keystroke_osd_x == -32_768
    assert clamped.keystroke_osd_y == 32_767
    assert clamped.hud_x == -32_768
    assert clamped.hud_y == 32_767
