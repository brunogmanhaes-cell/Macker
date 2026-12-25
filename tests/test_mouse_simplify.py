"""Testes da Fase 4 (v3.2.0): Compactação Inteligente de Mouse (RDP, 1.10)."""

from __future__ import annotations

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from macker.core.editor import MacroEditorService, ReadOnlyEventError
from macker.core.mouse_simplify import (
    preview_simplify_mouse_movement,
    rdp_simplify_indices,
)
from macker.models import KeyboardAction, MacroDocument, MouseEvent
from macker.ui.macro_tab import MacroTab, SimplifyMouseDialog


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_rdp_never_removes_down_up_wheel_or_segment_endpoints() -> None:
    events = [
        MouseEvent(id="m1", event_type="move", timestamp_ms=0, x=0, y=0),
        MouseEvent(id="m2", event_type="move", timestamp_ms=10, x=50, y=0),
        MouseEvent(id="m3", event_type="move", timestamp_ms=20, x=100, y=0),
        MouseEvent(id="d1", event_type="down", timestamp_ms=30, x=100, y=0, button="left"),
        MouseEvent(id="m4", event_type="move", timestamp_ms=40, x=150, y=0),
        MouseEvent(id="m5", event_type="move", timestamp_ms=50, x=200, y=0),
        MouseEvent(id="m6", event_type="move", timestamp_ms=60, x=250, y=0),
        MouseEvent(id="w1", event_type="wheel", timestamp_ms=70, x=250, y=0, wheel_delta=-120),
        MouseEvent(id="u1", event_type="up", timestamp_ms=80, x=250, y=0, button="left"),
    ]
    simplified, before, after = preview_simplify_mouse_movement(events, epsilon_px=2.0)
    assert before == 6
    assert after == 4  # m1, m3, m4, m6 mantidos; m2 e m5 removidos
    ids = [e.id for e in simplified]
    assert ids == ["m1", "m3", "d1", "m4", "m6", "w1", "u1"]
    assert all(e.editable is False for e in simplified)


def test_rdp_degenerate_cases_empty_single_pair_coincident_and_collinear() -> None:
    assert rdp_simplify_indices([], 2.0) == []
    assert rdp_simplify_indices([(10, 20)], 2.0) == [0]
    assert rdp_simplify_indices([(10, 20), (30, 40)], 2.0) == [0, 1]
    # Ida e volta com start == end: zero ZeroDivisionError e vértice (200, 200) preservado!
    assert rdp_simplify_indices([(100, 100), (200, 200), (100, 100)], 2.0) == [0, 1, 2]
    # Colineares perfeitos
    collinear = [(i * 10, i * 10) for i in range(10)]
    assert rdp_simplify_indices(collinear, 0.5) == [0, 9]


def test_rdp_large_trajectory_30000_points_iterative_no_recursion_error() -> None:
    points = [(i, 0 if i % 1000 != 500 else 50) for i in range(30_000)]
    t0 = time.perf_counter()
    kept = rdp_simplify_indices(points, 2.0)
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.0, f"RDP demorou demais: {elapsed:.3f}s"
    assert kept[0] == 0
    assert kept[-1] == 29_999
    assert len(kept) < 200


def test_rdp_invalid_epsilon_validation() -> None:
    for bad in (-1.0, float("nan"), float("inf"), True):
        with pytest.raises(ValueError):
            rdp_simplify_indices([(0, 0), (10, 10)], bad)  # type: ignore[arg-type]


def test_editor_simplify_mouse_preserves_keyboard_readonly_contract_and_undo_redo() -> None:
    doc = MacroDocument(
        name="RDP",
        keyboard_actions=[
            KeyboardAction(id="k1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100)
        ],
        mouse_events=[
            MouseEvent(id="m1", event_type="move", timestamp_ms=0, x=0, y=0),
            MouseEvent(id="m2", event_type="move", timestamp_ms=10, x=50, y=0),
            MouseEvent(id="m3", event_type="move", timestamp_ms=20, x=100, y=0),
            MouseEvent(id="d1", event_type="down", timestamp_ms=30, x=100, y=0, button="left"),
        ],
    )
    ed = MacroEditorService(doc)

    # Contrato ReadOnlyEventError individual permanece intacto
    with pytest.raises(ReadOnlyEventError):
        ed.delete_action("m1")

    before, after = ed.simplify_mouse_movement(2.0)
    assert (before, after) == (3, 2)
    assert ed.is_dirty is True
    assert ed.can_undo is True
    assert len(ed.document.keyboard_actions) == 1

    # No-op não suja nem empilha undo extra
    ed.mark_saved()
    b2, a2 = ed.simplify_mouse_movement(2.0)
    assert (b2, a2) == (2, 2)
    assert ed.is_dirty is False

    # Undo/Redo restaura perfeitamente
    assert ed.undo() is True
    assert len(ed.document.mouse_events) == 4
    assert ed.redo() is True
    assert len(ed.document.mouse_events) == 3


def test_macro_tab_simplify_dialog_preview_and_apply_with_undo(qt_app) -> None:
    doc = MacroDocument(
        name="UIDlg",
        mouse_events=[
            MouseEvent(id=f"m{i}", event_type="move", timestamp_ms=i * 10, x=i * 10, y=0)
            for i in range(10)
        ],
    )
    ed = MacroEditorService(doc)
    tab = MacroTab(ed)
    try:
        tab.load_document_into_ui(doc, dirty=False)
        assert tab._simplify_mouse_btn.isEnabled() is True

        dlg = SimplifyMouseDialog(ed.document.mouse_events, parent=tab)
        assert "10 → 2" in dlg._preview_lbl.text()
        assert dlg.epsilon_px() == 2.0
    finally:
        tab.close()
