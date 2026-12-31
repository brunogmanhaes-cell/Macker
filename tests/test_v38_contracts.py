"""Testes de contratos invariantes da release v3.8.0."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication

from macker.core.i18n import EN_US, PT_BR
from macker.ui.main_window import MainWindow
from macker.ui.settings_tab import SettingsTab

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_i18n_exact_pt_en_parity() -> None:
    pt_keys = set(PT_BR.keys())
    en_keys = set(EN_US.keys())
    assert pt_keys == en_keys, (
        f"Chaves divergentes PT/EN: only_pt={pt_keys - en_keys}, only_en={en_keys - pt_keys}"
    )


def test_settings_tab_rows_contract_preserved(qapp: QApplication) -> None:
    tab = SettingsTab()
    assert len(tab._rows) == 4
    expected_fields = (
        "record_toggle",
        "play_toggle",
        "autoclicker_toggle",
        "emergency_stop",
    )
    assert tuple(row[0] for row in tab._rows) == expected_fields
    for row in tab._rows:
        assert len(row) == 3
    tab.close()


def test_inno_setup_appid_and_utf8_bom_preserved() -> None:
    raw = (ROOT / "installer" / "macker.iss").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "installer/macker.iss perdeu UTF-8 BOM"
    text = raw.decode("utf-8-sig")
    assert "{{8F4C2A9E-7B31-4E6D-A512-9C7D1E4F8301}}" in text


def test_zero_qtnetwork_imports_in_src() -> None:
    offenders: list[str] = []
    for py_file in (ROOT / "src").rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "QtNetwork" in alias.name:
                        offenders.append(f"{py_file}: {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if "QtNetwork" in mod or any(
                    alias.name == "QtNetwork" for alias in node.names
                ):
                    offenders.append(f"{py_file}: {mod}")
    assert offenders == [], f"Imports proibidos de QtNetwork: {offenders}"


def test_mainwindow_shutdown_destroy_aux_lifecycle(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MACKER_PORTABLE", "0")
    monkeypatch.setattr(
        QStandardPaths, "writableLocation", lambda _loc: str(tmp_path / "appdata")
    )
    monkeypatch.setattr(
        "macker.core.app_paths.get_user_data_dir", lambda: tmp_path / "appdata"
    )
    monkeypatch.setattr(
        "macker.core.storage.get_default_config_path",
        lambda: tmp_path / "appdata" / "config.json",
    )
    monkeypatch.setattr(
        "macker.core.storage.get_default_library_meta_path",
        lambda: tmp_path / "appdata" / "library_meta.json",
    )
    win = MainWindow(enable_hooks=False, headless=True)
    deleted: list[str] = []
    for name in (
        "_hud",
        "_pip",
        "_picker_overlay",
        "_keystroke_osd",
        "_click_points_overlay",
        "_target_border_overlay",
        "_dry_run_overlay",
    ):
        widget = getattr(win, name)
        monkeypatch.setattr(
            widget, "deleteLater", lambda n=name: deleted.append(n)
        )

    win.shutdown(destroy_aux=False)
    assert deleted == []

    win.shutdown(destroy_aux=True)
    assert set(deleted) == {
        "_hud",
        "_pip",
        "_picker_overlay",
        "_keystroke_osd",
        "_click_points_overlay",
        "_target_border_overlay",
        "_dry_run_overlay",
    }
