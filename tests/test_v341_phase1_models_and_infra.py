"""Testes de regressão da Fase 1 (v3.4.1): .gitignore, conftest, import circular e modelos."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget

from macker.core.editor import MacroEditorService
from macker.core.storage import load_macro
from macker.models import (
    AppConfig,
    AppProfile,
    AutoClickerConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    TargetWindowConfig,
    slugify_custom_theme_id,
)

ROOT = Path(__file__).resolve().parents[1]


def test_gitignore_covers_audit_reports_and_macker_files() -> None:
    lines = {
        line.strip()
        for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for entry in ("AUDITORIA*.md", "auditoria*.md", "*.macker", "/library_meta.json"):
        assert entry in lines, f"Entrada ausente em .gitignore: {entry}"


def test_conftest_creates_stray_top_level_widget_part1() -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    stray = QWidget()
    stray.setObjectName("stray_v341_widget")
    stray.show()
    assert any(w.objectName() == "stray_v341_widget" for w in app.topLevelWidgets())


def test_conftest_cleans_orphan_top_level_widgets_between_tests() -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert len(app.topLevelWidgets()) == 0


def test_clean_subprocess_imports_models_and_win32_window_without_circular_error() -> None:
    code = (
        "import sys, macker.models, macker.native.win32_window; "
        "assert 'macker.core.player' not in sys.modules; "
        "tw = macker.models.TargetWindowConfig(); "
        "ac = macker.models.AutoClickerConfig(milliseconds=5); "
        "assert tw.display_label() == 'Qualquer janela'; "
        "assert tw.display_label(language='en_US') == 'Any window'; "
        "assert 'mín.' in ac.summary_label(); "
        "assert 'min.' in ac.summary_label(language='en_US'); "
        "import macker.core.i18n as i18n; "
        "i18n.set_language('en_US'); "
        "assert tw.display_label() == 'Any window'; "
        "i18n.set_language('pt_BR'); "
        "assert tw.display_label() == 'Qualquer janela'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"


def test_events_reject_int32_overflow_values_and_editor_append_stays_atomic(
    tmp_path: Path,
) -> None:
    from macker.models import events as ev_mod

    max_time = getattr(ev_mod, "MAX_EVENT_TIME_MS", 86_400_000)

    # Limites superiores em KeyboardAction
    with pytest.raises(ValueError):
        KeyboardAction(
            vk_code=0x41, scan_code=30, key_name="A", start_ms=10**25, duration_ms=50
        )
    with pytest.raises(ValueError):
        KeyboardAction(
            vk_code=0x41, scan_code=30, key_name="A", start_ms=0, duration_ms=10**25
        )

    # Limites superiores em MouseEvent
    with pytest.raises(ValueError):
        MouseEvent(event_type="move", timestamp_ms=10**25, x=0, y=0)
    with pytest.raises(ValueError):
        MouseEvent(event_type="move", timestamp_ms=0, x=10**9, y=0)
    with pytest.raises(ValueError):
        MouseEvent(event_type="move", timestamp_ms=0, x=0, y=-(10**9))
    with pytest.raises(ValueError):
        MouseEvent(event_type="wheel", timestamp_ms=0, x=0, y=0, wheel_delta=10**25)

    # Limites superiores em MacroDocument e load_macro (nunca OverflowError)
    with pytest.raises(ValueError):
        MacroDocument(playback_repeat=10**25)
    with pytest.raises(ValueError):
        MacroDocument(cycle_delay_ms=10**25)

    bad_file = tmp_path / "overflow.macker.json"
    bad_file.write_text(
        json.dumps(
            {
                "version": "2.0",
                "name": "Bad",
                "playback_repeat": 10**25,
                "keyboard_actions": [],
                "mouse_events": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_macro(bad_file)

    # Retrocompatibilidade preservada
    doc_zero = MacroDocument(playback_repeat=0, infinite_repeat=False)
    assert doc_zero.playback_repeat == 1
    assert doc_zero.infinite_repeat is False
    doc_v1 = MacroDocument.from_dict(
        {"playback_repeat": 0, "keyboard_actions": [], "mouse_events": []}
    )
    assert doc_v1.infinite_repeat is True
    assert doc_v1.playback_repeat == 1

    # Atomicidade de append_document quando offset excede MAX_EVENT_TIME_MS
    base_doc = MacroDocument(
        name="Base",
        keyboard_actions=[
            KeyboardAction(
                id="kb-1",
                vk_code=0x57,
                scan_code=17,
                key_name="W",
                start_ms=max_time - 50,
                duration_ms=50,
            )
        ],
    )
    extra_doc = MacroDocument(
        name="Extra",
        keyboard_actions=[
            KeyboardAction(
                id="kb-2",
                vk_code=0x20,
                scan_code=57,
                key_name="Space",
                start_ms=100,
                duration_ms=50,
            )
        ],
    )
    editor = MacroEditorService(base_doc)
    assert editor.can_undo is False
    with pytest.raises(ValueError):
        editor.append_document(extra_doc, gap_ms=100)
    assert len(editor.document.keyboard_actions) == 1
    assert editor.can_undo is False

    # duplicate_action e shift_actions_timing fazem clamp seguro em MAX_EVENT_TIME_MS
    dup = editor.duplicate_action("kb-1", offset_ms=5000)
    assert 0 <= dup.start_ms <= max_time
    editor.shift_actions_timing(["kb-1"], 10_000)
    shifted = editor.get_keyboard_action("kb-1")
    assert shifted.start_ms == max_time

    # sanity check imports used directly in subprocess too
    assert TargetWindowConfig().display_label()
    assert AutoClickerConfig().summary_label()


def test_app_config_clears_orphan_profile_custom_theme_normalizes_pip_pair_and_hashes_unicode_slug() -> None:
    cfg = AppConfig(
        custom_themes=[],
        profiles=[
            AppProfile.create_default(),
            AppProfile(id="p1", name="P1", theme="custom:deleted-theme"),
        ],
    )
    prof = cfg.get_profile("p1")
    assert prof is not None
    assert prof.theme is None

    for payload in (
        {"pip_x": 200, "pip_y": None},
        {"pip_x": None, "pip_y": 200},
        {"pip_x": "bad", "pip_y": 200},
        {"pip_x": "bad", "pip_y": "bad"},
        {"pip_x": True, "pip_y": 200},
    ):
        loaded = AppConfig.from_dict(payload)
        assert (loaded.pip_x, loaded.pip_y) == (None, None)

    direct = AppConfig(pip_x=100, pip_y=None)
    assert (direct.pip_x, direct.pip_y) == (None, None)

    jp = slugify_custom_theme_id("日本語")
    emoji = slugify_custom_theme_id("🔥")
    assert jp != emoji
    assert jp.startswith("custom:tema-") and len(jp) == len("custom:tema-") + 6
    assert emoji.startswith("custom:tema-") and len(emoji) == len("custom:tema-") + 6
    assert slugify_custom_theme_id("") == "custom:tema"
    assert slugify_custom_theme_id("   ") == "custom:tema"
    assert slugify_custom_theme_id("Cyber Neon", {"custom:cyber-neon"}) == "custom:cyber-neon-2"
