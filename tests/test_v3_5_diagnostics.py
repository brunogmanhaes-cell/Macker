"""Testes v3.5 para redação de privacidade e empacotamento anônimo de diagnóstico (.zip)."""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest

from macker.core.diagnostics import create_diagnostic_bundle, redact_text
from macker.models import (
    AppConfig,
    AppProfile,
    AutoClickerConfig,
    AutoClickerPreset,
    CustomThemeSpec,
    DynamicHotkeyBinding,
    HotkeyBinding,
    HotkeyConfig,
    KeyHolderConfig,
    KeyHolderSlot,
    KeySequenceStep,
    TargetWindowConfig,
)
from macker.ui.theme import get_tokens


@dataclass
class _FakeHookHealth:
    installed: bool
    note: str
    reinstall_count: int


def test_redact_text_paths_macro_files_and_tokens() -> None:
    assert redact_text("") == ""

    samples = [
        (r"Error reading C:\Users\MariaSilva\Documents\notes.txt", "MariaSilva"),
        (r"Path d:\users\JohnDoe\AppData\Roaming\Macker", "JohnDoe"),
        ("Opened c:/Users/Alice_Dev/Desktop/work.txt", "Alice_Dev"),
        ("Config at /home/bob_linux/.config/macker/app.log", "bob_linux"),
        (r"Loaded D:\Games\secret_boss.macker.json ok", "secret_boss.macker.json"),
        ("Imported my_private_macro.macker from disk", "my_private_macro.macker"),
        ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.secret.sig", "eyJhbGciOiJIUzI1NiJ9"),
        ("token=ghp_1234567890abcdef123456", "ghp_1234567890abcdef123456"),
        (
            "pat github_pat_11ABCDEF0123456789_xyz1234567890",
            "github_pat_11ABCDEF0123456789_xyz1234567890",
        ),
        ("glpat_abcdef1234567890", "glpat_abcdef1234567890"),
        ("sk_live1234567890abcdef", "sk_live1234567890abcdef"),
        ("api_key=MY_SUPER_SECRET_KEY", "MY_SUPER_SECRET_KEY"),
        ('password: "TopSecretPassword!"', "TopSecretPassword!"),
        ("secret=hidden_value_999", "hidden_value_999"),
    ]
    for raw, forbidden in samples:
        cleaned = redact_text(raw)
        assert forbidden not in cleaned, f"Expected {forbidden!r} redacted in {cleaned!r}"


def test_create_diagnostic_bundle_structure_and_strict_privacy_audit(
    tmp_path: Path,
) -> None:
    sentinels = {
        "win_user": "SENTINEL_WINUSER_8842",
        "window_title": "SENTINEL_WINTITLE_RPG_CLIENT",
        "process_name": "SENTINEL_PROC_GAME.exe",
        "last_macro_path": "SENTINEL_LAST_MACRO_FILE",
        "profile_name": "SENTINEL_PROFILE_NAME_XYZ",
        "profile_category": "SENTINEL_PROFILE_CAT_XYZ",
        "profile_macro_path": "SENTINEL_PROFILE_MACRO_PATH",
        "profile_preset": "SENTINEL_PROFILE_PRESET_REF",
        "dyn_target_ref": "SENTINEL_DYN_TARGET_REF",
        "dyn_label": "SENTINEL_DYN_LABEL_PRIVATE",
        "kh_slot_label": "SENTINEL_KH_SLOT_LABEL",
        "ac_preset_name": "SENTINEL_AC_PRESET_NAME",
        "custom_theme_name": "SENTINEL_CUSTOM_THEME_NAME",
        "custom_theme_id": "sentinel_theme_slug_99",
        "bearer": "SENTINEL_BEARER_TOKEN_ABCDEF",
        "ghp": "ghp_SENTINEL9988776655443322",
        "secret_val": "SENTINEL_KV_SECRET_VALUE",
    }

    theme_tokens = dict(get_tokens("dark"))
    custom_theme = CustomThemeSpec(
        id=f"custom:{sentinels['custom_theme_id']}",
        name=sentinels["custom_theme_name"],
        is_dark=True,
        tokens=theme_tokens,
    )

    cfg = AppConfig(
        theme=custom_theme.id,
        language="en_US",
        hotkeys=HotkeyConfig(
            record_toggle=HotkeyBinding(vk_code=0x75, ctrl=True, swallow=True),
            emergency_stop=HotkeyBinding(vk_code=0x1B),
        ),
        autoclicker=AutoClickerConfig(
            burst_enabled=True,
            burst_count=4,
            burst_pause_ms=120,
            cursor_lock_enabled=True,
            key_sequence=[
                KeySequenceStep(vk_code=0x41, key_name="A"),
                KeySequenceStep(vk_code=0x42, key_name="B"),
            ],
        ),
        autoclicker_presets=[
            AutoClickerPreset(
                name=sentinels["ac_preset_name"],
                config=AutoClickerConfig(milliseconds=50),
            )
        ],
        target_window=TargetWindowConfig(
            mode="window",
            hwnd=12345,
            process_name=sentinels["process_name"],
            window_title=sentinels["window_title"],
            on_target_lost_action="stop",
            target_lost_timeout_s=15,
        ),
        last_macro_path=rf"C:\Users\{sentinels['win_user']}\macros\{sentinels['last_macro_path']}.macker.json",
        profiles=[
            AppProfile(
                id="prof_1",
                name=sentinels["profile_name"],
                target_window=TargetWindowConfig(
                    mode="window",
                    process_name=sentinels["process_name"],
                    window_title=sentinels["window_title"],
                ),
                macro_category=sentinels["profile_category"],
                default_macro_path=rf"C:\Users\{sentinels['win_user']}\{sentinels['profile_macro_path']}.macker",
                autoclicker_preset=sentinels["profile_preset"],
                theme=custom_theme.id,
            )
        ],
        custom_themes=[custom_theme],
        key_holder=KeyHolderConfig(
            slots=[
                KeyHolderSlot(
                    id="slot_1",
                    label=sentinels["kh_slot_label"],
                    vk_code=0x57,
                    key_name="W",
                    auto_repress_ms=200,
                    press_to_release_vks=[0x20],
                )
            ],
            global_pause_vks=[0x13],
        ),
        dynamic_hotkeys=[
            DynamicHotkeyBinding(
                id="dhk_1",
                target_kind="macro",
                target_ref=sentinels["dyn_target_ref"],
                binding=HotkeyBinding(trigger_kind="wheel_up", ctrl=True, double_tap=True),
                enabled=True,
                label=sentinels["dyn_label"],
            )
        ],
    )

    log_file = tmp_path / "macker.log"
    log_file.write_text(
        "\n".join(
            [
                rf"INFO loaded C:\Users\{sentinels['win_user']}\macros\{sentinels['last_macro_path']}.macker.json",
                f"WARN Authorization: Bearer {sentinels['bearer']}",
                f"ERR token={sentinels['ghp']}",
                f"DBG secret={sentinels['secret_val']}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "nested" / "diag"
    out_zip = out_dir / "bundle.zip"
    result_path = create_diagnostic_bundle(
        out_zip,
        config=cfg,
        hook_health=_FakeHookHealth(
            installed=True,
            note=rf"ok C:\Users\{sentinels['win_user']}\x.macker",
            reinstall_count=2,
        ),
        uipi_stats={"blocked_count": 3, "bool_ignored": True},
        log_path=log_file,
        extra_runtime={
            "active_slots": ["a", "b"],
            "uptime_s": 42.5,
            "ignored_text": sentinels["window_title"],
        },
    )

    assert result_path == out_zip
    assert out_zip.is_file()
    # No leftover temporary files
    assert [p.name for p in out_dir.iterdir()] == ["bundle.zip"]

    with zipfile.ZipFile(out_zip, "r") as zf:
        assert set(zf.namelist()) == {
            "system_info.json",
            "config_sanitized.json",
            "macker_log_tail.txt",
        }
        assert len(zf.namelist()) == 3

        raw_entries = {name: zf.read(name).decode("utf-8") for name in zf.namelist()}

    # Strict privacy audit across EVERY file inside the ZIP
    for entry_name, content in raw_entries.items():
        for key, sentinel in sentinels.items():
            assert sentinel not in content, (
                f"Privacy leak: {key} ({sentinel!r}) found in {entry_name}"
            )

    sys_info = json.loads(raw_entries["system_info.json"])
    assert sys_info["hook_health"]["installed"] is True
    assert sys_info["hook_health"]["reinstall_count"] == 2
    assert sys_info["uipi_stats"] == {"blocked_count": 3}
    assert sys_info["extra_runtime"]["active_slots_count"] == 2
    assert sys_info["extra_runtime"]["uptime_s"] == pytest.approx(42.5)
    assert "ignored_text" not in sys_info["extra_runtime"]

    sanitized_cfg = json.loads(raw_entries["config_sanitized.json"])
    assert sanitized_cfg["theme"] == "custom"
    assert sanitized_cfg["language"] == "en_US"
    assert sanitized_cfg["autoclicker_preset_count"] == 1
    assert sanitized_cfg["custom_theme_count"] == 1
    assert sanitized_cfg["profile_count"] == len(cfg.profiles)
    assert sanitized_cfg["profile_count"] == 2
    assert sanitized_cfg["dynamic_hotkey_count"] == 1
    assert sanitized_cfg["has_last_macro_path"] is True
    assert sanitized_cfg["autoclicker"]["key_sequence_count"] == 2
    assert sanitized_cfg["autoclicker"]["burst_enabled"] is True
    assert sanitized_cfg["autoclicker"]["cursor_lock_enabled"] is True
    assert sanitized_cfg["key_holder"]["slot_count"] == 1
    assert sanitized_cfg["key_holder"]["global_pause_vk_count"] == 1
    assert sanitized_cfg["target_window"]["is_window_targeted"] is True
    assert sanitized_cfg["target_window"]["on_target_lost_action"] == "stop"
    assert sanitized_cfg["target_window"]["target_lost_timeout_s"] == 15


def test_create_diagnostic_bundle_log_tail_capped_at_500_lines_and_missing_log(
    tmp_path: Path,
) -> None:
    log_file = tmp_path / "big.log"
    lines = [
        rf"line-{i:04d} C:\Users\PrivatePerson\secret_{i}.macker"
        for i in range(1, 751)
    ]
    log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    out_zip = tmp_path / "capped.zip"
    create_diagnostic_bundle(out_zip, config=AppConfig(), log_path=log_file)

    with zipfile.ZipFile(out_zip, "r") as zf:
        tail_text = zf.read("macker_log_tail.txt").decode("utf-8")

    tail_lines = tail_text.splitlines()
    assert len(tail_lines) == 500
    assert "line-0250" not in tail_text
    assert "line-0251" in tail_lines[0]
    assert "line-0750" in tail_lines[-1]
    assert "PrivatePerson" not in tail_text
    assert "<REDACTED>" in tail_text
    assert "<MACRO_FILE>" in tail_text

    # Missing log file / None log_path still produce valid 3-entry ZIPs
    missing_zip = tmp_path / "missing.zip"
    create_diagnostic_bundle(
        missing_zip, config=AppConfig(), log_path=tmp_path / "does_not_exist.log"
    )
    with zipfile.ZipFile(missing_zip, "r") as zf:
        assert len(zf.namelist()) == 3
        assert "not found" in zf.read("macker_log_tail.txt").decode("utf-8")

    none_zip = tmp_path / "none.zip"
    create_diagnostic_bundle(none_zip, config=AppConfig(), log_path=None)
    with zipfile.ZipFile(none_zip, "r") as zf:
        assert len(zf.namelist()) == 3
        assert "no log file" in zf.read("macker_log_tail.txt").decode("utf-8")
