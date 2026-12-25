"""Testes de regressão da Fase 3 (v3.4.2): Theme Editor, Auto Clicker, Timeline Gantt e Picker."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, QRect, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QFileDialog

from macker.core.editor import MacroEditorService
from macker.core.i18n import set_language, tr
from macker.models import (
    AutoClickerConfig,
    CustomThemeSpec,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
)
from macker.native.win32_hooks import RawKeyboardEvent
from macker.ui.autoclicker_tab import AutoClickerTab
from macker.ui.macro_tab import MacroTab
from macker.ui.position_picker_overlay import PositionPickerOverlay
from macker.ui.theme import THEMES
from macker.ui.theme_editor_dialog import ThemeEditorDialog
from macker.ui.timeline_canvas import TimelineCanvasWidget


@pytest.fixture(autouse=True)
def _reset_lang() -> None:
    set_language("pt_BR")


def test_theme_editor_formats_delete_and_export_status_reverts_preview_and_commits_initial_draft_safely(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    # 1) Abrir sem temas e clicar Aplicar commita o rascunho inicial (1 tema)
    dlg_init = ThemeEditorDialog([], active_theme_id="dark")
    dlg_init._on_apply_clicked()
    assert len(dlg_init.result_themes) == 1

    # 2) Excluir último tema formata nome real, chama preview com "dark", e Aplicar mantém result_themes == []
    custom = CustomThemeSpec(
        id="custom:neon-test",
        name="Neon Test",
        is_dark=True,
        tokens=dict(THEMES["dark"].tokens),
    )
    previews: list[CustomThemeSpec | None] = []

    def _preview(spec: CustomThemeSpec | None) -> None:
        previews.append(spec)

    dlg_del = ThemeEditorDialog([custom], active_theme_id=custom.id, preview_callback=_preview)
    out_file = tmp_path / "neon.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_kw: (str(out_file), ""))
    dlg_del._on_export_clicked()
    exp_text = dlg_del._status_label.text()
    assert "neon.json" in exp_text
    assert "{path}" not in exp_text and "{filename}" not in exp_text

    previews.clear()
    dlg_del._on_delete_clicked()
    del_text = dlg_del._status_label.text()
    assert "Neon Test" in del_text
    assert "{name}" not in del_text
    assert previews and previews[-1] is not None
    assert previews[-1].tokens["bg_app"] == THEMES["dark"].tokens["bg_app"]

    dlg_del._on_apply_clicked()
    assert dlg_del.result_themes == []
    assert dlg_del.deleted_ids == [custom.id]
    assert dlg_del.selected_theme_id == "dark"

    # 3) Com 1 tema salvo e active_theme_id="dark", o combo permite selecionar o 1º tema salvo
    dlg_one = ThemeEditorDialog([custom], active_theme_id="dark")
    idx = dlg_one._saved_combo.findData(custom.id)
    assert idx >= 0
    assert dlg_one._saved_combo.currentIndex() != idx
    dlg_one._saved_combo.setCurrentIndex(idx)
    app.processEvents()
    assert dlg_one._editing_id == custom.id


def test_autoclicker_tab_preserves_full_multimonitor_coords_hours_jitter_and_abnt2_extended_keys() -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    tab = AutoClickerTab()
    cfg = AutoClickerConfig(
        position_mode="fixed",
        fixed_x=-25000,
        fixed_y=30000,
        hours=500,
        minutes=10,
        seconds=5,
        milliseconds=20,
        jitter_ms=45000,
    )
    tab.set_config(cfg)
    rt = tab.get_config()
    assert (rt.fixed_x, rt.fixed_y) == (-25000, 30000)
    assert rt.hours == 500
    assert rt.jitter_ms == 45000

    # Hook capture usa get_key_name
    tab._capturing_key = True
    tab._on_hook_key_captured(RawKeyboardEvent(True, 0x27, 0x4D, True, 1.0))
    assert tab._key_vk_code == 0x27
    assert tab._key_extended is True
    assert tab._key_name != ""

    # Fallback Qt preserva extended=True para Enter do Keypad
    tab._capturing_key = True
    tab._use_hook_capture = False
    ev = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_Enter,
        Qt.KeyboardModifier.KeypadModifier,
        0x011C,  # scan code estendido > 0xFF
        0x0D,    # VK_RETURN
        0,
    )
    tab.keyPressEvent(ev)
    assert tab._key_extended is True
    assert tab._key_scan_code == 0x1C


def test_timeline_canvas_multi_drag_emits_multi_shift_commits_one_undo_and_mouse_tooltip_has_ms() -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    # Tooltip contém "{ms} ms" em ambos idiomas
    set_language("pt_BR")
    assert "250 ms" in tr("timeline_canvas.mouse_tooltip", desc="Left Down", ms=250)
    set_language("en_US")
    assert "250 ms" in tr("timeline_canvas.mouse_tooltip", desc="Left Down", ms=250)
    set_language("pt_BR")

    doc = MacroDocument(
        name="MultiDrag",
        keyboard_actions=[
            KeyboardAction(id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=100, duration_ms=100),
            KeyboardAction(id="kb-2", vk_code=0x41, scan_code=30, key_name="A", start_ms=250, duration_ms=100),
        ],
        mouse_events=[
            MouseEvent(id="ms-1", event_type="move", timestamp_ms=150, x=10, y=10),
        ],
    )
    editor = MacroEditorService(doc)
    tab = MacroTab(editor)
    tab.resize(900, 500)
    tab.show()
    tab.set_timeline_view_mode("timeline")
    tab.refresh_timeline()
    app.processEvents()

    canvas: TimelineCanvasWidget = tab._timeline_canvas
    canvas.set_px_per_ms(1.0)
    e1 = canvas._entry_by_id["kb-1"]
    e2 = canvas._entry_by_id["kb-2"]
    r1 = canvas._entry_rect(e1)
    r2 = canvas._entry_rect(e2)

    # Seleciona ambas com Ctrl+Click (inclui mouse id para confirmar filtro)
    canvas.set_selected_ids(["kb-1", "kb-2", "ms-1"], emit=False)

    # Ctrl+Click desselecionando NÃO arma drag
    p2 = r2.center()
    press_desel = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        p2,
        p2,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ControlModifier,
    )
    canvas.mousePressEvent(press_desel)
    assert canvas._drag_item_id is None
    assert "kb-2" not in canvas._selected_ids

    # Reseleciona e arrasta kb-1 por +100 px (+100 ms)
    canvas.set_selected_ids(["kb-1", "kb-2", "ms-1"], emit=False)
    p1 = r1.center()
    press = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        p1,
        p1,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(p1.x() + 100.0, p1.y()),
        QPointF(p1.x() + 100.0, p1.y()),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        QPointF(p1.x() + 100.0, p1.y()),
        QPointF(p1.x() + 100.0, p1.y()),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.mousePressEvent(press)
    canvas.mouseMoveEvent(move)
    canvas.mouseReleaseEvent(release)

    assert editor.get_keyboard_action("kb-1").start_ms == 200
    assert editor.get_keyboard_action("kb-2").start_ms == 350
    assert editor.document.mouse_events[0].timestamp_ms == 150
    assert editor.can_undo is True
    assert editor.undo() is True
    assert editor.get_keyboard_action("kb-1").start_ms == 100
    assert editor.get_keyboard_action("kb-2").start_ms == 250


def test_position_picker_creates_interactive_mirrors_for_multiple_screens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    s1 = SimpleNamespace(geometry=lambda: QRect(0, 0, 1920, 1080))
    s2 = SimpleNamespace(geometry=lambda: QRect(1920, 0, 1920, 1080))
    monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda: [s1, s2]))
    monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda: s1))

    overlay = PositionPickerOverlay()
    picked: list[tuple[int, int]] = []
    cancelled: list[bool] = []
    overlay.position_picked.connect(lambda x, y: picked.append((x, y)))
    overlay.cancelled.connect(lambda: cancelled.append(True))

    overlay.open_fullscreen()
    try:
        assert len(overlay._mirror_overlays) == 1
        mirror = overlay._mirror_overlays[0]
        assert mirror.geometry() == QRect(1920, 0, 1920, 1080)
        # Clique direito no espelho cancela de forma idempotente
        rc = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(50, 50),
            QPointF(1970, 50),
            Qt.MouseButton.RightButton,
            Qt.MouseButton.RightButton,
            Qt.KeyboardModifier.NoModifier,
        )
        mirror.mousePressEvent(rc)
        assert cancelled == [True]
        assert picked == []
    finally:
        overlay._finish_close()
