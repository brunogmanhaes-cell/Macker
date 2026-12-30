"""Smoke tests headless (offscreen) da UI v3.5: 4 abas, PiP 3 modos, Key Holder, AC, Settings, i18n."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from macker.core.i18n import EN_US, PT_BR, set_language
from macker.core.key_holder import SlotRuntimeState
from macker.models import (
    AppConfig,
    AutoClickerConfig,
    AutoClickerPreset,
    DynamicHotkeyBinding,
    HotkeyBinding,
    HotkeyConfig,
    KeyHolderConfig,
    KeyHolderSlot,
)
from macker.ui.autoclicker_tab import AutoClickerTab
from macker.ui.keyholder_tab import KeyHolderTab
from macker.ui.main_window import MainWindow
from macker.ui.mini_pip_window import MiniPipWindow
from macker.ui.settings_tab import SettingsTab

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyle("Fusion")
    base_name = app.style().objectName().lower()
    if not base_name:
        from PySide6.QtWidgets import QStyleFactory

        fusion = QStyleFactory.create("Fusion")
        if fusion is not None:
            app.setStyle(fusion)
            base_name = fusion.objectName().lower()
    app.setProperty("macker_base_style", base_name)
    return app


def _patch_isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_file = tmp_path / "config.json"
    lib_dir = tmp_path / "macros"
    legacy_dir = tmp_path / "legacy_macros"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_default_macros_dir", lambda: lib_dir)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)


def test_i18n_exact_pt_br_en_us_parity() -> None:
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


@pytest.mark.parametrize("lang", ["pt_BR", "en_US"])
@pytest.mark.parametrize("size", [(680, 480), (1120, 720)])
def test_main_window_4_tabs_navigation_palette_and_clean_shutdown(
    qt_app,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lang: str,
    size: tuple[int, int],
) -> None:
    _patch_isolated_paths(tmp_path, monkeypatch)
    set_language(lang)

    win = MainWindow(enable_hooks=False)
    try:
        win._on_language_changed(lang)
        win.show()
        win.resize(size[0], size[1])
        qt_app.processEvents()

        # Exact 4-tab structure
        assert len(win.PAGE_TITLES) == 4
        assert win._stack.count() == 4

        # SettingsTab._rows preserved as exact 4-item 3-tuple all starting None
        assert len(win._settings_tab._rows) == 4
        for row in win._settings_tab._rows:
            assert len(row) == 3
            assert row[1].binding is None

        # Navigate all 4 pages with sane non-squashed geometry
        for page_idx in (0, 1, 2, 3):
            win._switch_page(page_idx)
            qt_app.processEvents()
            assert win._stack.currentIndex() == page_idx
            assert win._page_heading.text() == win.PAGE_TITLES[page_idx]
            cur_widget = win._stack.currentWidget()
            assert cur_widget is not None
            assert cur_widget.width() >= 200
            assert cur_widget.height() >= 150

        # Command palette contains all mandatory v3.5 command IDs
        cmd_ids = {item.id for item in win._command_registry.collect()}
        expected_ids = {
            "nav.keyholder",
            "action.keyholder_toggle_all",
            "action.panic_flush",
            "action.reinstall_hooks",
            "action.export_diagnostics",
        }
        assert expected_ids.issubset(cmd_ids)
    finally:
        win.shutdown(destroy_aux=True)
        qt_app.processEvents()


@pytest.mark.parametrize("lang", ["pt_BR", "en_US"])
def test_mini_pip_window_3_modes_and_width_invariants(qt_app, lang: str) -> None:
    set_language(lang)
    pip = MiniPipWindow(theme="dark")
    try:
        pip.retranslate_ui()
        pip.set_clicker_presets(
            [AutoClickerPreset(name="FastRaid", config=AutoClickerConfig(milliseconds=50))],
            active_name="FastRaid",
        )
        switched: list[str] = []
        pip.mode_switched.connect(switched.append)

        pip.show()
        for mode in ("macro", "autoclicker", "keyholder"):
            pip._switch_mode(mode, emit=True)
            qt_app.processEvents()
            assert pip.mode == mode
            assert pip.width() <= 372
            if mode == "autoclicker":
                assert pip._preset_combo.width() >= 90

        assert switched == ["macro", "autoclicker", "keyholder"]
        pip.update_keyholder_view(active_count=2, total_slots=3, state="running")
        assert pip._keyholder_badge.text() == "2/3"
    finally:
        pip._allow_close = True
        pip.close()
        qt_app.processEvents()


def test_keyholder_tab_crud_busy_gating_and_config_roundtrip(qt_app) -> None:
    set_language("en_US")
    tab = KeyHolderTab(theme="dark")
    emitted: list[KeyHolderConfig] = []
    tab.config_changed.connect(emitted.append)

    tab.show()
    qt_app.processEvents()
    assert len(tab.get_config().slots) == 0

    # Add slot
    tab._on_add_slot_clicked()
    cfg1 = tab.get_config()
    assert len(cfg1.slots) == 1
    first_id = cfg1.slots[0].id
    assert len(emitted) == 1

    # Duplicate slot
    tab._on_slot_duplicate_clicked(first_id)
    cfg2 = tab.get_config()
    assert len(cfg2.slots) == 2
    assert cfg2.slots[0].id != cfg2.slots[1].id

    # Update snapshot & overall state
    tab.set_snapshot(
        {
            first_id: SlotRuntimeState(
                slot_id=first_id,
                active=True,
                held_down=True,
                paused_by_key=False,
                paused_by_focus=False,
                last_repress_t=0.0,
                repress_count=3,
            )
        }
    )
    tab.set_overall_state("running")
    assert "1/2" in tab._active_count_badge.text()

    # Busy gating disables mutating controls
    tab.set_operations_busy(True)
    assert tab._add_slot_btn.isEnabled() is False
    assert tab._start_all_btn.isEnabled() is False
    assert tab._stop_all_btn.isEnabled() is False
    assert tab._cards[first_id]._remove_btn.isEnabled() is False
    tab.set_operations_busy(False)
    assert tab._add_slot_btn.isEnabled() is True

    # Remove slot
    tab._on_slot_remove_clicked(cfg2.slots[1].id)
    assert len(tab.get_config().slots) == 1

    # set_config / get_config roundtrip
    desired = KeyHolderConfig(
        slots=[
            KeyHolderSlot(
                id="s_round",
                label="Hold W",
                enabled=True,
                target_kind="keyboard",
                vk_code=0x57,
                key_name="W",
                activation_mode="hold",
                auto_repress_ms=250,
                press_to_release_vks=[0x20],
                respect_target_window=False,
            )
        ],
        global_pause_vks=[0x13],
    )
    tab.set_config(desired)
    got = tab.get_config()
    assert got.to_dict() == desired.to_dict()
    tab.retranslate_ui()
    tab.close()


def test_autoclicker_tab_burst_sequencer_cursor_lock_and_preset_reset(qt_app) -> None:
    set_language("en_US")
    tab = AutoClickerTab(theme="dark")
    tab.show()
    qt_app.processEvents()

    # Save/set preset with burst + cursor lock
    preset_cfg = AutoClickerConfig(
        target_kind="mouse",
        milliseconds=80,
        burst_enabled=True,
        burst_count=6,
        burst_pause_ms=300,
        cursor_lock_enabled=True,
    )
    tab.set_presets(
        [AutoClickerPreset(name="BurstPreset", config=preset_cfg)],
        select_name="BurstPreset",
    )
    assert tab.apply_preset_by_name("BurstPreset") is True
    assert tab._preset_combo.currentIndex() == 1
    assert tab._burst_enabled_cb.isChecked() is True
    assert tab._burst_count_spin.value() == 6
    assert tab._burst_pause_spin.value() == 300
    assert tab._cursor_lock_cb.isChecked() is True
    assert tab._cursor_lock_cb.isVisible() is True

    # Editing cursor lock resets preset back to Custom (index 0)
    tab._cursor_lock_cb.setChecked(False)
    assert tab._preset_combo.currentIndex() == 0
    assert tab._del_preset_btn.isEnabled() is False

    # Re-apply preset, editing burst resets preset back to Custom
    assert tab.apply_preset_by_name("BurstPreset") is True
    assert tab._preset_combo.currentIndex() == 1
    tab._burst_count_spin.setValue(9)
    assert tab._preset_combo.currentIndex() == 0

    # Switch to keyboard mode: cursor lock hidden, sequencer visible
    kb_idx = tab._target_combo.findData("keyboard")
    tab._target_combo.setCurrentIndex(kb_idx)
    qt_app.processEvents()
    assert tab._cursor_lock_cb.isVisible() is False
    assert tab._seq_card.isVisible() is True

    # Cyclic Key Sequencer: add, move up, move down, remove, clear
    for vk, name in ((0x41, "A"), (0x42, "B"), (0x43, "C")):
        tab._capture_mode = "sequence"
        tab._capturing_key = True
        tab._apply_captured_key(vk, 0, False, name)
    assert [s.key_name for s in tab.get_config().key_sequence] == ["A", "B", "C"]

    # Row 2 ("C") selected -> move up -> ["A", "C", "B"]
    tab._seq_list.setCurrentRow(2)
    tab._move_seq_step(-1)
    assert [s.key_name for s in tab.get_config().key_sequence] == ["A", "C", "B"]

    # Move down -> ["A", "B", "C"]
    tab._move_seq_step(1)
    assert [s.key_name for s in tab.get_config().key_sequence] == ["A", "B", "C"]

    # Remove middle item ("B") -> ["A", "C"]
    tab._seq_list.setCurrentRow(1)
    tab._on_seq_remove_clicked()
    assert [s.key_name for s in tab.get_config().key_sequence] == ["A", "C"]

    # Clear all -> []
    tab._on_seq_clear_clicked()
    assert tab.get_config().key_sequence == []
    tab.close()


def test_settings_tab_dynamic_hotkeys_target_lost_and_diagnostics(qt_app) -> None:
    set_language("en_US")
    tab = SettingsTab(theme="dark")
    tab.show()
    qt_app.processEvents()

    # Preserve exact 4-item 3-tuple _rows all starting None
    assert len(tab._rows) == 4
    for fname, btn, clear_btn in tab._rows:
        assert isinstance(fname, str)
        assert btn.binding is None
        assert clear_btn is not None

    # Dynamic hotkeys targets + add/set/get/remove
    tab.set_dynamic_hotkey_targets(
        macros=["ComboA"],
        presets=["FastClick"],
        slots=[("slot_1", "Hold W")],
    )
    d1 = DynamicHotkeyBinding(
        id="dhk_1",
        target_kind="macro",
        target_ref="ComboA",
        binding=HotkeyBinding(vk_code=0x75),
        enabled=True,
    )
    tab.load_from_config(
        AppConfig(
            hotkeys=HotkeyConfig(record_toggle=HotkeyBinding(vk_code=0x75)),
            dynamic_hotkeys=[d1],
        )
    )
    assert len(tab._dynamic_hk_rows) == 1
    assert tab.get_dynamic_hotkeys()[0].target_ref == "ComboA"
    qt_app.processEvents()
    # Duplicate against record_toggle shows inline conflict label
    assert tab._dynamic_hk_rows[0].conflict_lbl.isHidden() is False
    assert tab._dynamic_hk_rows[0].conflict_lbl.text() != ""

    tab._on_add_dynamic_hotkey()
    assert len(tab._dynamic_hk_rows) == 2
    tab._remove_dynamic_row(tab._dynamic_hk_rows[-1])
    assert len(tab._dynamic_hk_rows) == 1

    # Target-lost controls
    tl_events: list[tuple[str, int]] = []
    tab.target_lost_settings_changed.connect(
        lambda act, timeout: tl_events.append((act, timeout))
    )
    tab.set_target_lost_config("pause", 12)
    assert tab._target_lost_timeout_spin.isEnabled() is True
    assert tab._target_lost_timeout_spin.value() == 12

    stop_idx = tab._target_lost_action_combo.findData("stop")
    tab._target_lost_action_combo.setCurrentIndex(stop_idx)
    assert tab._target_lost_timeout_spin.isEnabled() is False
    assert tl_events[-1] == ("stop", 12)

    # Diagnostics status labels & signals
    tab.set_diagnostics_status(hook_text="OK (active)", uipi_text="0 blocked")
    assert tab._diag_hook_val_lbl.text() == "OK (active)"
    assert tab._diag_uipi_val_lbl.text() == "0 blocked"

    diag_signals: list[str] = []
    tab.reinstall_hooks_requested.connect(lambda: diag_signals.append("reinstall"))
    tab.panic_flush_requested.connect(lambda: diag_signals.append("panic"))
    tab.export_diagnostics_requested.connect(lambda: diag_signals.append("export"))

    tab._reinstall_hooks_btn.click()
    tab._panic_flush_btn.click()
    tab._export_diag_btn.click()
    assert diag_signals == ["reinstall", "panic", "export"]

    tab.retranslate_ui()
    tab.close()
