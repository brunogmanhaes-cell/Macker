"""Testes de regressão da Fase 4 (v3.4.2): Internacionalização EN-US 100% e 0 chaves órfãs."""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from macker.core.hotkey_validator import validate_hotkey_binding
from macker.core.i18n import EN_US, PT_BR, set_language
from macker.core.library import clear_default_macros_dir_cache
from macker.core.updater import UpdateCheckResult, UpdateService
from macker.models import (
    HotkeyBinding,
    HotkeyConfig,
    HumanizationConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
)
from macker.ui.autoclicker_tab import CLAMPED_INTERVAL_TOOLTIP, AutoClickerTab
from macker.ui.key_edit_dialog import KeyEditDialog
from macker.ui.macro_tab import HumanizationDialog, SimplifyMouseDialog
from macker.ui.main_window import MainWindow
from macker.ui.onboarding_dialog import OnboardingDialog
from macker.ui.position_picker_overlay import PositionPickerOverlay
from macker.ui.timeline_model import TimelineTableModel
from macker.ui.update_dialog import UpdateDialog

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _restore_pt_br():
    set_language("pt_BR")
    yield
    set_language("pt_BR")


def test_en_us_switching_has_no_pt_br_overwrites_in_autoclicker_macro_pip_and_dialogs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    cfg_file = tmp_path / "config.json"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: tmp_path / "legacy")
    clear_default_macros_dir_cache()

    # PT-BR contratos críticos preservados
    set_language("pt_BR")
    ac_pt = AutoClickerTab()
    ac_pt._ms_spin.setValue(0)
    ac_pt._update_dynamic_controls()
    assert ac_pt._effective_label.text() == "10 ms (mínimo)  •  ~100.0/s"
    assert ac_pt._ms_spin.toolTip() == CLAMPED_INTERVAL_TOOLTIP
    assert MouseEvent(event_type="wheel", timestamp_ms=0, x=0, y=0, wheel_delta=0).describe() == "Scroll (0)"
    assert HumanizationConfig().summary_label() == "Desligada"
    assert OnboardingDialog()._STEPS[0][0].startswith("1.")

    # Agora EN-US
    set_language("en_US")
    win = MainWindow(enable_hooks=False)
    try:
        win._on_language_changed("en_US")
        app.processEvents()

        ac = win._clicker_tab
        ac._ms_spin.setValue(0)
        ac._update_dynamic_controls()
        assert ac._click_title.text() == "CLICK"
        assert "min" in ac._effective_label.text().lower()
        assert "mínimo" not in ac._effective_label.text().lower()
        ac._target_combo.setCurrentIndex(1)  # keyboard
        ac._update_dynamic_controls()
        assert ac._click_title.text() == "KEY"

        ac._type_combo.setCurrentIndex(2)  # hold
        ac._update_dynamic_controls()
        assert "Modo Segurar" not in ac._effective_label.text()

        mt = win._macro_tab
        mt.set_cards_collapsed(False)
        assert mt._toggle_cards_btn.text() != "Ocultar cards"
        mt.refresh_timeline()
        assert "Teclado: 0" not in mt._summary_label.text()

        onb = OnboardingDialog()
        assert "Guia rápido" not in onb.windowTitle()
        upd_res = UpdateCheckResult(
            status="update_available",
            current_version="3.4.1",
            latest_version="3.5.0",
            runtime_mode="dev",
            release_url="https://github.com/brunogmanhaes-cell/Macker/releases/tag/v3.5.0",
        )
        upd = UpdateDialog(upd_res, UpdateService())
        assert "Atualização disponível" not in upd.windowTitle()
        ked = KeyEditDialog()
        assert "Adicionar Tecla" not in ked.windowTitle()
        hum = HumanizationDialog(HumanizationConfig())
        assert "Humanização da Macro" not in hum.windowTitle()
        simp = SimplifyMouseDialog([])
        assert "Otimizar movimentos" not in simp.windowTitle()
        ov = PositionPickerOverlay()
        assert ov is not None

        # Domínio em EN-US
        assert MouseEvent(event_type="move", timestamp_ms=0, x=1, y=2).describe().startswith("Move ")
        assert HumanizationConfig().summary_label() == "Off"
        val_res = validate_hotkey_binding("record_toggle", HotkeyBinding(vk_code=0x5B), HotkeyConfig())
        assert "Windows" in val_res.message and "não pode" not in val_res.message

        model = TimelineTableModel()
        from macker.core.editor import TimelineItem

        model.set_items(
            [
                TimelineItem(
                    item_id="m1",
                    category="mouse",
                    label="Move",
                    start_ms=0,
                    duration_ms=None,
                    editable=False,
                    mouse_event=MouseEvent(event_type="move", timestamp_ms=0, x=0, y=0),
                )
            ]
        )
        tip = str(model.data(model.index(0, 0), Qt.ItemDataRole.ToolTipRole))
        assert "read-only" in tip.lower()
        assert "somente leitura" not in tip.lower()
        _ = KeyboardAction, MacroDocument
    finally:
        win._force_quit = True
        win.shutdown()
        clear_default_macros_dir_cache()


def test_i18n_catalog_has_zero_orphan_keys_ast_check() -> None:
    assert set(PT_BR.keys()) == set(EN_US.keys())
    src_root = ROOT / "src" / "macker"
    used_literals: set[str] = set()
    for p in src_root.rglob("*.py"):
        if p.name == "i18n.py":
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                used_literals.add(node.value)

    dynamic_prefixes = ("system.mode.", "theme_editor.token.")
    orphans = sorted(
        k
        for k in PT_BR
        if k not in used_literals
        and not any(k.startswith(pref) for pref in dynamic_prefixes)
    )
    assert orphans == [], f"{len(orphans)} chaves órfãs em i18n.py: {orphans[:20]}"


def test_680x480_geometry_no_overlap_in_en_us(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    cfg_file = tmp_path / "config.json"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: tmp_path / "legacy")
    clear_default_macros_dir_cache()

    win = MainWindow(enable_hooks=False)
    try:
        win._on_language_changed("en_US")
        win.resize(680, 480)
        win.show()
        for page in (0, 1, 2):
            win._switch_page(page)
            app.processEvents()
        win._switch_page(0)
        app.processEvents()
        assert win._macro_tab._table.height() >= 180
        assert win._macro_tab._scroll.widget().width() <= win._macro_tab._scroll.viewport().width()
    finally:
        win._force_quit = True
        win.shutdown()
        clear_default_macros_dir_cache()
