"""Testes da Fase 1 (v3.3.0): Multi-idioma PT-BR / EN-US (3.8) e retranslate_ui() ao vivo."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from macker.core.app_paths import get_runtime_summary
from macker.core.i18n import (
    EN_US,
    PT_BR,
    get_language,
    normalize_language,
    set_language,
    tr,
)
from macker.core.library import clear_default_macros_dir_cache
from macker.core.storage import load_config, save_config
from macker.models import AppConfig, AutoClickerConfig
from macker.ui.autoclicker_tab import CLAMPED_INTERVAL_TOOLTIP
from macker.ui.main_window import MainWindow

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)(?::[^}]*)?\}")


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(autouse=True)
def _restore_pt_br():
    set_language("pt_BR")
    yield
    set_language("pt_BR")


def test_i18n_catalogs_have_100pct_key_and_placeholder_parity() -> None:
    assert set(PT_BR.keys()) == set(EN_US.keys())
    for key in PT_BR:
        assert PT_BR[key].strip() != "", f"PT_BR vazio para {key}"
        assert EN_US[key].strip() != "", f"EN_US vazio para {key}"
        pt_ph = set(_PLACEHOLDER_RE.findall(PT_BR[key]))
        en_ph = set(_PLACEHOLDER_RE.findall(EN_US[key]))
        assert pt_ph == en_ph, f"Placeholders divergentes em '{key}': {pt_ph} != {en_ph}"


def test_i18n_fallback_normalization_and_config_roundtrip(tmp_path: Path) -> None:
    assert normalize_language("en") == "en_US"
    assert normalize_language("en-US") == "en_US"
    assert normalize_language("pt-br") == "pt_BR"
    assert normalize_language("fr_FR") == "pt_BR"
    assert normalize_language(None) == "pt_BR"

    assert tr("missing.key.xyz") == "missing.key.xyz"
    assert "{" in tr("hud.countdown")  # formatação segura sem crash

    cfg_path = tmp_path / "config.json"
    save_config(AppConfig(language="en_US"), cfg_path)
    loaded = load_config(cfg_path)
    assert loaded.language == "en_US"


def test_i18n_pt_br_exact_legacy_contracts() -> None:
    set_language("pt_BR")
    assert tr("macro.record") == "Gravar"
    assert tr("macro.play") == "Reproduzir"
    assert tr("clicker.start") == "Iniciar"
    assert tr("library.placeholder") == "Macros salvas..."
    assert tr("macro.new_macro_name") == "Nova Macro"
    assert tr("clicker.tooltip.clamped_interval") == CLAMPED_INTERVAL_TOOLTIP
    assert "(mín.)" in AutoClickerConfig(milliseconds=0).summary_label()
    summary = get_runtime_summary()
    assert summary["mode_label"] in ("Instalado", "Portátil", "Desenvolvimento")


def test_main_window_live_retranslate_pt_en_pt_and_680x480_geometry(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.json"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: tmp_path / "legacy")
    clear_default_macros_dir_cache()

    win = MainWindow(enable_hooks=False)
    try:
        win.resize(680, 480)
        win.show()
        qt_app.processEvents()

        assert get_language() == "pt_BR"
        assert win._macro_tab._record_btn.text() == "Gravar"
        assert win._macro_tab._play_btn.text() == "Reproduzir"
        assert win._clicker_tab._toggle_btn.text() == "Iniciar"

        # Troca ao vivo para English (US)
        win._on_language_changed("en_US")
        qt_app.processEvents()
        assert get_language() == "en_US"
        assert win.PAGE_TITLES == ("Macro", "Auto Clicker", "Key Holder", "Settings")
        assert win._macro_tab._record_btn.text() == "Record"
        assert win._macro_tab._play_btn.text() == "Play"
        assert win._clicker_tab._toggle_btn.text() == "Start"
        assert win._macro_tab._model.headerData(1, Qt.Orientation.Horizontal) == "Type"
        assert win._pip._rec_btn.text() == "Record"
        assert win._settings_tab._guide_btn.text() == "Quick guide"

        # Geometria 680x480 em EN-US sem overflow
        mt = win._macro_tab
        assert mt._table.height() >= 180
        assert mt._scroll.widget().width() <= mt._scroll.viewport().width()

        # Volta para PT-BR
        win._on_language_changed("pt_BR")
        qt_app.processEvents()
        assert win._macro_tab._record_btn.text() == "Gravar"
        assert win._macro_tab._model.headerData(1, Qt.Orientation.Horizontal) == "Tipo"
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()
