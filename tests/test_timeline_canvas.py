"""Testes TDD para TimelineCanvasWidget (item 3.1 — Gantt / Piano Roll em QPainter puro)."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from macker.core.editor import TimelineItem
from macker.core.recorder import LiveKeyHold, LiveRecordingSnapshot
from macker.models import KeyboardAction, MouseEvent
from macker.ui.timeline_canvas import (
    MAX_PX_PER_MS,
    MAX_VIRTUAL_PX,
    MIN_PX_PER_MS,
    TimelineCanvasWidget,
    compute_drag_timing,
)

FORBIDDEN_QT_MODULES = (
    "PySide6.QtCharts",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtSvg",
)


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_kb_item(
    item_id: str,
    vk_code: int,
    key_name: str,
    start_ms: int,
    duration_ms: int,
    *,
    extended: bool = False,
    scan_code: int = 0x1C,
    editable: bool = True,
    is_live: bool = False,
) -> TimelineItem:
    act = KeyboardAction(
        id=item_id,
        vk_code=vk_code,
        scan_code=scan_code,
        key_name=key_name,
        start_ms=start_ms,
        duration_ms=duration_ms,
        extended=extended,
    )
    return TimelineItem(
        item_id=act.id,
        category="keyboard",
        label=act.key_name,
        start_ms=act.start_ms,
        duration_ms=act.duration_ms,
        editable=editable,
        is_live=is_live,
        keyboard_action=act,
    )


def _make_ms_item(
    item_id: str,
    event_type: str,
    timestamp_ms: int,
    x: int = 100,
    y: int = 200,
    button: str | None = None,
    wheel_delta: int = 0,
) -> TimelineItem:
    ev = MouseEvent(
        id=item_id,
        event_type=event_type,  # type: ignore[arg-type]
        timestamp_ms=timestamp_ms,
        x=x,
        y=y,
        button=button,  # type: ignore[arg-type]
        wheel_delta=wheel_delta,
    )
    return TimelineItem(
        item_id=ev.id,
        category="mouse",
        label=ev.describe(),
        start_ms=ev.timestamp_ms,
        duration_ms=None,
        editable=False,
        is_live=False,
        mouse_event=ev,
    )


def _send_mouse(
    canvas: TimelineCanvasWidget,
    event_type: QEvent.Type,
    pos: QPointF,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    buttons: Qt.MouseButton | None = None,
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
) -> None:
    if buttons is None:
        buttons = Qt.MouseButton.NoButton if event_type == QEvent.Type.MouseButtonRelease else button
    ev = QMouseEvent(
        event_type,
        pos,
        pos,
        button,
        buttons,
        modifiers,
    )
    QApplication.sendEvent(canvas.viewport(), ev)


def _send_key(canvas: TimelineCanvasWidget, key: Qt.Key) -> None:
    ev = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(canvas, ev)


def _make_canvas(qapp: QApplication, width: int = 800, height: int = 320) -> TimelineCanvasWidget:
    del qapp
    canvas = TimelineCanvasWidget(theme="dark")
    canvas.resize(width, height)
    canvas.show()
    QApplication.processEvents()
    return canvas


def test_compute_drag_timing_pure_rules() -> None:
    # Move com snap 10 ms e clamping start >= 0
    assert compute_drag_timing(100, 50, 24, "move", snap_ms=10) == (120, 50)
    assert compute_drag_timing(100, 50, 26, "move", snap_ms=10) == (130, 50)
    assert compute_drag_timing(20, 50, -90, "move", snap_ms=10) == (0, 50)
    assert compute_drag_timing(100, 50, 13, "move", snap_ms=0) == (113, 50)

    # Resize right nunca produz duration <= 0
    assert compute_drag_timing(100, 50, 27, "resize_right", snap_ms=10) == (100, 80)
    assert compute_drag_timing(100, 50, -90, "resize_right", snap_ms=10) == (100, 1)
    assert compute_drag_timing(100, 50, -47, "resize_right", snap_ms=10) == (100, 1)

    # Resize left respeita start >= 0 e orig_end - 1
    assert compute_drag_timing(100, 50, -24, "resize_left", snap_ms=10) == (80, 70)
    assert compute_drag_timing(30, 50, -100, "resize_left", snap_ms=10) == (0, 80)
    assert compute_drag_timing(100, 50, 90, "resize_left", snap_ms=10) == (149, 1)

    # Snap desligado preserva precisão de 1 ms
    assert compute_drag_timing(100, 50, 17, "resize_right", snap_ms=0) == (100, 67)
    assert compute_drag_timing(100, 50, 17, "resize_left", snap_ms=0) == (117, 33)

    with pytest.raises(ValueError):
        compute_drag_timing(0, 10, 5, "invalid_mode", snap_ms=10)


def test_timeline_canvas_drag_move_commits_single_undo_snapshot(qapp: QApplication) -> None:
    canvas = _make_canvas(qapp)
    try:
        canvas.set_px_per_ms(1.0)
        canvas.set_snap_ms(10)
        canvas.set_items([_make_kb_item("a1", 0x41, "A", 100, 80)])

        committed: list[tuple[str, int, int]] = []
        canvas.timing_committed.connect(
            lambda aid, start, dur: committed.append((aid, start, dur))
        )

        rect = canvas.bar_rect_for_action("a1")
        assert rect is not None
        center = rect.center()

        _send_mouse(canvas, QEvent.Type.MouseButtonPress, center)
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(center.x() + 15.0, center.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(center.x() + 30.0, center.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(center.x() + 47.0, center.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        # Durante o drag o item subjacente não deve ter sido mutado nem emitido
        assert committed == []
        preview_rect = canvas.bar_rect_for_action("a1")
        assert preview_rect is not None
        assert preview_rect.left() > rect.left()

        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonRelease,
            QPointF(center.x() + 47.0, center.y()),
        )
        assert committed == [("a1", 150, 80)]
    finally:
        canvas.close()


def test_timeline_canvas_click_without_drag_creates_no_undo_snapshot(
    qapp: QApplication,
) -> None:
    canvas = _make_canvas(qapp)
    try:
        canvas.set_px_per_ms(1.0)
        canvas.set_items([_make_kb_item("a1", 0x41, "A", 100, 80)])

        committed: list[tuple[str, int, int]] = []
        selected: list[list[str]] = []
        canvas.timing_committed.connect(
            lambda aid, start, dur: committed.append((aid, start, dur))
        )
        canvas.selection_changed.connect(lambda ids: selected.append(list(ids)))

        rect = canvas.bar_rect_for_action("a1")
        assert rect is not None
        center = rect.center()

        # Clique simples
        _send_mouse(canvas, QEvent.Type.MouseButtonPress, center)
        _send_mouse(canvas, QEvent.Type.MouseButtonRelease, center)
        assert committed == []
        assert canvas.selected_ids() == ["a1"]
        assert selected == [["a1"]]

        # Pequeno jitter de 1 px (abaixo do limiar)
        _send_mouse(canvas, QEvent.Type.MouseButtonPress, center)
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(center.x() + 1.0, center.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonRelease,
            QPointF(center.x() + 1.0, center.y()),
        )
        assert committed == []
    finally:
        canvas.close()


def test_timeline_canvas_resize_right_and_left_enforces_start_ge_0_and_duration_ge_1_with_snap_10ms(
    qapp: QApplication,
) -> None:
    canvas = _make_canvas(qapp)
    try:
        canvas.set_px_per_ms(1.0)
        canvas.set_snap_ms(10)
        canvas.set_items([_make_kb_item("a1", 0x42, "B", 20, 60)])

        committed: list[tuple[str, int, int]] = []
        canvas.timing_committed.connect(
            lambda aid, start, dur: committed.append((aid, start, dur))
        )

        # Resize right encolhendo além do início -> clamped duration_ms >= 1
        rect = canvas.bar_rect_for_action("a1")
        assert rect is not None
        right_edge = QPointF(rect.right() - 2.0, rect.center().y())
        _send_mouse(canvas, QEvent.Type.MouseButtonPress, right_edge)
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(right_edge.x() - 120.0, right_edge.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonRelease,
            QPointF(right_edge.x() - 120.0, right_edge.y()),
        )
        assert committed[-1] == ("a1", 20, 1)

        # Resize left puxando além de 0 -> clamped start_ms >= 0, end preservado (80)
        rect = canvas.bar_rect_for_action("a1")
        assert rect is not None
        left_edge = QPointF(rect.left() + 2.0, rect.center().y())
        _send_mouse(canvas, QEvent.Type.MouseButtonPress, left_edge)
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(left_edge.x() - 80.0, left_edge.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonRelease,
            QPointF(left_edge.x() - 80.0, left_edge.y()),
        )
        assert committed[-1] == ("a1", 0, 80)

        # Barra estreita (< 18 px) desativa alças de resize e vira move
        canvas.set_px_per_ms(0.1)
        canvas.set_items([_make_kb_item("narrow", 0x43, "C", 100, 100)])
        nrect = canvas.bar_rect_for_action("narrow")
        assert nrect is not None
        assert nrect.width() < 18.0
        n_right = QPointF(nrect.right() - 1.5, nrect.center().y())
        _send_mouse(canvas, QEvent.Type.MouseButtonPress, n_right)
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(n_right.x() + 20.0, n_right.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonRelease,
            QPointF(n_right.x() + 20.0, n_right.y()),
        )
        assert committed[-1][0] == "narrow"
        assert committed[-1][2] == 100  # duração mantida (move, não resize)
    finally:
        canvas.close()


def test_timeline_canvas_escape_and_focus_out_cancel_drag_without_mutating(
    qapp: QApplication,
) -> None:
    canvas = _make_canvas(qapp)
    try:
        canvas.set_px_per_ms(1.0)
        canvas.set_items([_make_kb_item("a1", 0x41, "A", 100, 80)])

        committed: list[tuple[str, int, int]] = []
        canvas.timing_committed.connect(
            lambda aid, start, dur: committed.append((aid, start, dur))
        )

        orig_rect = canvas.bar_rect_for_action("a1")
        assert orig_rect is not None
        center = orig_rect.center()

        # 1) Cancela com Esc
        _send_mouse(canvas, QEvent.Type.MouseButtonPress, center)
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(center.x() + 50.0, center.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        _send_key(canvas, Qt.Key.Key_Escape)
        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonRelease,
            QPointF(center.x() + 50.0, center.y()),
        )
        assert committed == []
        assert canvas.bar_rect_for_action("a1") == orig_rect

        # 2) Cancela com botão direito
        _send_mouse(canvas, QEvent.Type.MouseButtonPress, center)
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(center.x() + 50.0, center.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonPress,
            QPointF(center.x() + 50.0, center.y()),
            button=Qt.MouseButton.RightButton,
        )
        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonRelease,
            QPointF(center.x() + 50.0, center.y()),
        )
        assert committed == []
        assert canvas.bar_rect_for_action("a1") == orig_rect

        # 3) Cancela com focusOutEvent
        _send_mouse(canvas, QEvent.Type.MouseButtonPress, center)
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(center.x() + 50.0, center.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        QApplication.sendEvent(canvas, QFocusEvent(QEvent.Type.FocusOut))
        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonRelease,
            QPointF(center.x() + 50.0, center.y()),
        )
        assert committed == []
        assert canvas.bar_rect_for_action("a1") == orig_rect
    finally:
        canvas.close()


def test_timeline_canvas_mouse_events_are_strictly_read_only(qapp: QApplication) -> None:
    canvas = _make_canvas(qapp)
    try:
        canvas.set_px_per_ms(1.0)
        items = [
            _make_ms_item("m_move", "move", 50, x=10, y=10),
            _make_ms_item("m_down", "down", 50, x=10, y=10, button="left"),
            _make_ms_item("m_wheel", "wheel", 120, x=10, y=10, wheel_delta=120),
        ]
        canvas.set_items(items)
        assert canvas.has_mouse_lane() is True
        assert canvas.lane_count() == 1
        assert canvas.lane_keys() == []

        committed: list[tuple[str, int, int]] = []
        hints: list[str] = []
        canvas.timing_committed.connect(
            lambda aid, start, dur: committed.append((aid, start, dur))
        )
        canvas.read_only_hint.connect(hints.append)

        # Posição exata do evento em t=50 ms na faixa Mouse (prioriza down sobre move)
        mouse_pos = QPointF(canvas.lane_header_width + 50.0, canvas.ruler_height + 15.0)
        _send_mouse(canvas, QEvent.Type.MouseButtonPress, mouse_pos)
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(mouse_pos.x() + 40.0, mouse_pos.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonRelease,
            QPointF(mouse_pos.x() + 40.0, mouse_pos.y()),
        )
        assert committed == []
        assert len(hints) >= 1
        # Decimação/hit-test priorizou down sobre move no mesmo x
        assert canvas.selected_ids() == ["m_down"]

        _send_mouse(canvas, QEvent.Type.MouseButtonDblClick, mouse_pos)
        assert committed == []
        assert len(hints) >= 2

        # Misturado com teclado: mouse continua na última faixa
        mixed = [_make_kb_item("k1", 0x41, "A", 10, 40), *items]
        canvas.set_items(mixed)
        assert canvas.lane_count() == 2
        assert canvas.lane_keys() == [(0x41, False)]
        assert canvas.has_mouse_lane() is True
    finally:
        canvas.close()


def test_timeline_canvas_overlapping_same_key_and_distinct_lanes_enter_vs_numenter(
    qapp: QApplication,
) -> None:
    canvas = _make_canvas(qapp)
    try:
        canvas.set_px_per_ms(1.0)
        items = [
            _make_kb_item("a_1", 0x41, "A", 0, 100),
            _make_kb_item("a_2", 0x41, "A", 50, 100),  # sobrepõe a_1
            _make_kb_item("enter", 0x0D, "Enter", 20, 40, extended=False),
            _make_kb_item("numenter", 0x0D, "NumEnter", 20, 40, extended=True),
        ]
        canvas.set_items(items)

        keys = canvas.lane_keys()
        assert (0x41, False) in keys
        assert (0x0D, False) in keys
        assert (0x0D, True) in keys
        assert len(keys) == 3
        assert canvas.lane_count() == 3

        r1 = canvas.bar_rect_for_action("a_1")
        r2 = canvas.bar_rect_for_action("a_2")
        re_main = canvas.bar_rect_for_action("enter")
        re_num = canvas.bar_rect_for_action("numenter")
        assert r1 is not None and r2 is not None
        assert re_main is not None and re_num is not None

        # Sub-linhas distintas: barras sobrepostas não colidem verticalmente
        assert not r1.intersects(r2)
        # Enter e NumEnter em raias distintas
        assert abs(re_main.top() - re_num.top()) >= canvas.lane_height
    finally:
        canvas.close()


def test_timeline_canvas_empty_document_extreme_zoom_and_above_1h_no_overflow(
    qapp: QApplication,
) -> None:
    canvas = _make_canvas(qapp)
    try:
        # Documento vazio
        canvas.set_items([])
        assert canvas.lane_count() == 0
        assert canvas.has_mouse_lane() is False
        pm_empty = canvas.grab()
        assert not pm_empty.isNull()

        # Zoom extremo e valores não finitos
        canvas.set_px_per_ms(float("nan"))
        canvas.set_px_per_ms(float("inf"))
        canvas.set_px_per_ms(100.0)
        assert canvas.px_per_ms() == pytest.approx(MAX_PX_PER_MS)
        canvas.set_px_per_ms(0.0001)
        assert canvas.px_per_ms() == pytest.approx(MIN_PX_PER_MS)

        # Ctrl+Wheel centrado no cursor
        canvas.set_px_per_ms(0.2)
        canvas.set_items([_make_kb_item("long1", 0x41, "A", 0, 5_000)])
        prev_zoom = canvas.px_per_ms()
        wheel = QWheelEvent(
            QPointF(240.0, 60.0),
            QPointF(240.0, 60.0),
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ControlModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(canvas.viewport(), wheel)
        assert canvas.px_per_ms() > prev_zoom

        # Macro > 1h (4_000_000 ms) e extremo (10_000_000 ms) em zoom máximo sem overflow int32
        canvas.set_px_per_ms(MAX_PX_PER_MS)
        canvas.set_items(
            [
                _make_kb_item("start_k", 0x41, "A", 0, 50),
                _make_kb_item("end_k", 0x41, "A", 4_000_000, 100),
            ],
            total_duration_ms=4_000_000,
        )
        assert 0 <= canvas.horizontalScrollBar().maximum() <= int(MAX_VIRTUAL_PX)
        canvas.set_items(
            [_make_kb_item("huge_k", 0x41, "A", 10_000_000, 100)],
            total_duration_ms=10_000_000,
        )
        assert 0 <= canvas.horizontalScrollBar().maximum() <= int(MAX_VIRTUAL_PX)
        canvas.zoom_to_fit()
        assert MIN_PX_PER_MS <= canvas.px_per_ms() <= MAX_PX_PER_MS
        assert not canvas.grab().isNull()
    finally:
        canvas.close()


def test_timeline_canvas_10000_events_viewport_culling_and_offscreen_repaint(
    qapp: QApplication,
) -> None:
    canvas = _make_canvas(qapp, width=900, height=340)
    try:
        items: list[TimelineItem] = []
        for i in range(5_000):
            vk = 0x41 + (i % 5)
            items.append(_make_kb_item(f"k_{i}", vk, chr(vk), i * 40, 25))
        for i in range(5_000):
            ev_type = "down" if i % 50 == 0 else "move"
            btn = "left" if ev_type == "down" else None
            items.append(_make_ms_item(f"m_{i}", ev_type, i * 40, x=i % 800, y=i % 600, button=btn))

        canvas.set_px_per_ms(0.2)
        canvas.set_items(items)
        assert canvas.lane_count() == 6  # 5 teclas + 1 faixa mouse

        # Verifica culling bisect no primeiro trecho da primeira raia
        first_lane = canvas._kb_lanes[0]
        lo, hi = canvas._visible_entry_slice(first_lane, 0.0, 2_000.0)
        assert hi - lo < len(first_lane.entries)
        assert hi - lo > 0

        pm = canvas.grab()
        assert not pm.isNull()
    finally:
        canvas.close()


def test_timeline_canvas_respects_busy_lock_live_feed_filters_and_zero_forbidden_qt_modules(
    qapp: QApplication,
) -> None:
    canvas = _make_canvas(qapp)
    try:
        canvas.set_px_per_ms(1.0)
        canvas.set_items([_make_kb_item("a1", 0x41, "A", 100, 80)])

        committed: list[tuple[str, int, int]] = []
        activated: list[str] = []
        deleted: list[bool] = []
        canvas.timing_committed.connect(
            lambda aid, start, dur: committed.append((aid, start, dur))
        )
        canvas.action_activated.connect(activated.append)
        canvas.delete_requested.connect(lambda: deleted.append(True))

        rect = canvas.bar_rect_for_action("a1")
        assert rect is not None
        center = rect.center()

        # Duplo clique normal emite action_activated
        _send_mouse(canvas, QEvent.Type.MouseButtonDblClick, center)
        assert activated == ["a1"]

        # Delete visível e não busy emite delete_requested
        _send_key(canvas, Qt.Key.Key_Delete)
        assert deleted == [True]

        # Busy cancela drag em andamento e bloqueia edição/delete/duplo clique
        _send_mouse(canvas, QEvent.Type.MouseButtonPress, center)
        _send_mouse(
            canvas,
            QEvent.Type.MouseMove,
            QPointF(center.x() + 40.0, center.y()),
            buttons=Qt.MouseButton.LeftButton,
        )
        canvas.set_busy(True)
        _send_mouse(
            canvas,
            QEvent.Type.MouseButtonRelease,
            QPointF(center.x() + 40.0, center.y()),
        )
        _send_mouse(canvas, QEvent.Type.MouseButtonDblClick, center)
        _send_key(canvas, Qt.Key.Key_Delete)
        assert committed == []
        assert activated == ["a1"]
        assert deleted == [True]

        # Live feed com active_keys e filtro keyboard_only
        canvas.set_busy(False)
        snapshot = LiveRecordingSnapshot(
            elapsed_ms=500,
            keyboard_actions=[
                KeyboardAction(
                    id="kb_done",
                    vk_code=0x57,
                    scan_code=0x11,
                    key_name="W",
                    start_ms=50,
                    duration_ms=100,
                )
            ],
            active_keys=[
                LiveKeyHold(
                    id="hold_w",
                    vk_code=0x57,
                    scan_code=0x11,
                    extended=False,
                    key_name="W",
                    start_ms=200,
                    current_duration_ms=300,
                )
            ],
            mouse_events=[
                MouseEvent(
                    id="ms_1",
                    event_type="down",
                    timestamp_ms=120,
                    x=50,
                    y=50,
                    button="left",
                )
            ],
        )
        canvas.set_live_snapshot(snapshot, keyboard_only=False)
        assert canvas.has_mouse_lane() is True
        assert canvas.bar_rect_for_action("hold_w") is not None
        assert not canvas.grab().isNull()

        canvas.set_live_snapshot(snapshot, keyboard_only=True)
        assert canvas.has_mouse_lane() is False
        assert canvas.bar_rect_for_action("hold_w") is not None

        # Zero módulos Qt proibidos carregados
        loaded_forbidden = [m for m in FORBIDDEN_QT_MODULES if m in sys.modules]
        assert loaded_forbidden == []
    finally:
        canvas.close()
