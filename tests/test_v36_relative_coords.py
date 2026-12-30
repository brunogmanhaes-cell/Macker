"""Testes v3.6.0 (Feature 2.2): coordenadas relativas à janela em modelos, core e editor."""

from __future__ import annotations

import threading

import pytest

from macker.core.autoclicker import AutoClickerService
from macker.core.editor import MacroEditorService
from macker.core.player import MacroPlayerService
from macker.models import (
    AutoClickerConfig,
    MacroDocument,
    MouseEvent,
    TargetWindowConfig,
)
from macker.native.win32_window import client_rel_to_screen, screen_to_client_rel


class _RecordingInputBackend:
    def __init__(self) -> None:
        self.events: list[tuple[str, tuple[object, ...]]] = []

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.events.append(("key_down", (vk_code, scan_code, extended)))

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.events.append(("key_up", (vk_code, scan_code, extended)))

    def mouse_move(self, x: int, y: int) -> None:
        self.events.append(("mouse_move", (x, y)))

    def mouse_down(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.events.append(("mouse_down", (button, x, y)))

    def mouse_up(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.events.append(("mouse_up", (button, x, y)))

    def mouse_click(
        self, button: str, x: int | None = None, y: int | None = None
    ) -> None:
        self.events.append(("mouse_click", (button, x, y)))

    def mouse_wheel(
        self, delta: int, x: int | None = None, y: int | None = None
    ) -> None:
        self.events.append(("mouse_wheel", (delta, x, y)))

    def refresh_virtual_desktop_metrics(self) -> tuple[int, int, int, int]:
        return (0, 0, 1920, 1080)


def _instant_wait(_target: float, ev: threading.Event | None) -> bool:
    return ev is None or not ev.is_set()


def test_mouse_event_coord_mode_roundtrip_default_omission_and_immutable_editable() -> None:
    # Default absoluto omite coord_mode/rel_x/rel_y no JSON
    ev_abs = MouseEvent(event_type="down", timestamp_ms=10, x=120, y=240, button="left")
    data_abs = ev_abs.to_dict()
    assert "coord_mode" not in data_abs
    assert "rel_x" not in data_abs
    assert "rel_y" not in data_abs
    assert ev_abs.editable is False

    # Mesmo passando editable=True no construtor ou JSON, permanece False
    ev_forced = MouseEvent(
        event_type="down",
        timestamp_ms=20,
        x=120,
        y=240,
        button="left",
        editable=True,
        coord_mode="window_relative",
        rel_x=15,
        rel_y=35,
    )
    assert ev_forced.editable is False
    data_rel = ev_forced.to_dict()
    assert data_rel["coord_mode"] == "window_relative"
    assert data_rel["rel_x"] == 15
    assert data_rel["rel_y"] == 35
    assert data_rel["editable"] is False

    data_rel["editable"] = True
    restored = MouseEvent.from_dict(data_rel)
    assert restored.editable is False
    assert restored.coord_mode == "window_relative"
    assert restored.rel_x == 15
    assert restored.rel_y == 35

    # Validações de erro
    with pytest.raises(ValueError):
        MouseEvent(
            event_type="move",
            timestamp_ms=0,
            x=0,
            y=0,
            coord_mode="invalid",  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError):
        MouseEvent(
            event_type="move",
            timestamp_ms=0,
            x=0,
            y=0,
            coord_mode="window_relative",
            rel_x=99_999,
            rel_y=0,
        )
    with pytest.raises(ValueError):
        MouseEvent(
            event_type="move",
            timestamp_ms=0,
            x=0,
            y=0,
            coord_mode="window_relative",
            rel_x=0,
            rel_y=True,  # type: ignore[arg-type]
        )


def test_screen_to_client_rel_and_client_rel_to_screen_with_injectable_origin() -> None:
    def origin_fn(hwnd: int) -> tuple[int, int, int, int] | None:
        if hwnd == 42:
            return (300, 150, 800, 600)
        return None

    assert screen_to_client_rel(350, 200, 42, origin_fn=origin_fn) == (50, 50)
    assert client_rel_to_screen(50, 50, 42, origin_fn=origin_fn) == (350, 200)
    assert screen_to_client_rel(350, 200, 999, origin_fn=origin_fn) is None
    assert client_rel_to_screen(50, 50, 999, origin_fn=origin_fn) is None
    assert screen_to_client_rel(10, 20, 0, origin_fn=origin_fn) is None
    assert client_rel_to_screen(10, 20, 0, origin_fn=origin_fn) is None


def test_player_resolves_window_relative_coords_and_falls_back_to_absolute() -> None:
    doc = MacroDocument(
        mouse_events=[
            MouseEvent(
                event_type="down",
                timestamp_ms=0,
                x=500,
                y=600,
                button="left",
                coord_mode="window_relative",
                rel_x=20,
                rel_y=30,
            ),
            MouseEvent(
                event_type="up",
                timestamp_ms=10,
                x=500,
                y=600,
                button="left",
                coord_mode="window_relative",
                rel_x=20,
                rel_y=30,
            ),
        ]
    )

    # Origem válida -> (1000+20, 200+30)
    backend_rel = _RecordingInputBackend()
    player_rel = MacroPlayerService(
        backend_rel,
        wait_fn=_instant_wait,
        focus_checker=lambda _t: True,
        use_high_res_timer=False,
        client_origin_fn=lambda hwnd: (1000, 200) if hwnd == 123 else None,
    )
    target = TargetWindowConfig(mode="window", hwnd=123, process_name="game.exe")
    player_rel.play_blocking(doc, repeat=1, target_window=target)
    assert ("mouse_down", ("left", 1020, 230)) in backend_rel.events
    assert ("mouse_up", ("left", 1020, 230)) in backend_rel.events

    # Fallback quando hwnd == 0
    backend_no_hwnd = _RecordingInputBackend()
    player_no_hwnd = MacroPlayerService(
        backend_no_hwnd,
        wait_fn=_instant_wait,
        focus_checker=lambda _t: True,
        use_high_res_timer=False,
        client_origin_fn=lambda _hwnd: (1000, 200),
    )
    player_no_hwnd.play_blocking(
        doc,
        repeat=1,
        target_window=TargetWindowConfig(mode="window", hwnd=0, process_name="game.exe"),
    )
    assert ("mouse_down", ("left", 500, 600)) in backend_no_hwnd.events
    assert ("mouse_up", ("left", 500, 600)) in backend_no_hwnd.events

    # Fallback quando origin_fn retorna None
    backend_none = _RecordingInputBackend()
    player_none = MacroPlayerService(
        backend_none,
        wait_fn=_instant_wait,
        focus_checker=lambda _t: True,
        use_high_res_timer=False,
        client_origin_fn=lambda _hwnd: None,
    )
    player_none.play_blocking(doc, repeat=1, target_window=target)
    assert ("mouse_down", ("left", 500, 600)) in backend_none.events
    assert ("mouse_up", ("left", 500, 600)) in backend_none.events


def test_autoclicker_resolves_window_relative_coords_and_falls_back() -> None:
    cfg = AutoClickerConfig(
        button="left",
        click_type="single",
        milliseconds=20,
        click_hold_ms=0,
        repeat_mode="count",
        repeat_count=1,
        position_mode="fixed",
        fixed_x=777,
        fixed_y=888,
        coord_mode="window_relative",
        rel_x=40,
        rel_y=60,
    )
    target = TargetWindowConfig(mode="window", hwnd=321, process_name="game.exe")

    # Round-trip preserva coord_mode/rel_x/rel_y
    restored = AutoClickerConfig.from_dict(cfg.to_dict())
    assert restored.coord_mode == "window_relative"
    assert restored.rel_x == 40
    assert restored.rel_y == 60

    # Com origem válida
    b_rel = _RecordingInputBackend()
    svc_rel = AutoClickerService(
        b_rel,
        wait_fn=_instant_wait,
        focus_checker=lambda _t: True,
        use_high_res_timer=False,
        client_origin_fn=lambda hwnd: (100, 200) if hwnd == 321 else None,
    )
    assert svc_rel.run_blocking(cfg, target_window=target) == 1
    assert b_rel.events == [("mouse_click", ("left", 140, 260))]

    # Fallback quando hwnd == 0
    b_no_hwnd = _RecordingInputBackend()
    svc_no_hwnd = AutoClickerService(
        b_no_hwnd,
        wait_fn=_instant_wait,
        focus_checker=lambda _t: True,
        use_high_res_timer=False,
        client_origin_fn=lambda _hwnd: (100, 200),
    )
    assert (
        svc_no_hwnd.run_blocking(
            cfg,
            target_window=TargetWindowConfig(mode="window", hwnd=0, process_name="game.exe"),
        )
        == 1
    )
    assert b_no_hwnd.events == [("mouse_click", ("left", 777, 888))]

    # Fallback quando origin_fn retorna None
    b_none = _RecordingInputBackend()
    svc_none = AutoClickerService(
        b_none,
        wait_fn=_instant_wait,
        focus_checker=lambda _t: True,
        use_high_res_timer=False,
        client_origin_fn=lambda _hwnd: None,
    )
    assert svc_none.run_blocking(cfg, target_window=target) == 1
    assert b_none.events == [("mouse_click", ("left", 777, 888))]


def test_editor_snapshot_undo_redo_and_append_preserve_relative_coords() -> None:
    doc = MacroDocument(
        mouse_events=[
            MouseEvent(
                id="ms-1",
                event_type="down",
                timestamp_ms=100,
                x=410,
                y=520,
                button="left",
                coord_mode="window_relative",
                rel_x=10,
                rel_y=20,
            )
        ]
    )
    editor = MacroEditorService(doc)

    extra = MacroDocument(
        mouse_events=[
            MouseEvent(
                id="ms-1",  # força geração de novo ID sem perder coords relativas
                event_type="up",
                timestamp_ms=50,
                x=430,
                y=540,
                button="left",
                coord_mode="window_relative",
                rel_x=30,
                rel_y=40,
            )
        ]
    )
    editor.append_document(extra, gap_ms=25)
    assert len(editor.document.mouse_events) == 2
    appended = editor.document.mouse_events[1]
    assert appended.id != "ms-1"
    assert appended.editable is False
    assert appended.coord_mode == "window_relative"
    assert appended.rel_x == 30
    assert appended.rel_y == 40
    assert appended.timestamp_ms == 175

    assert editor.undo() is True
    assert len(editor.document.mouse_events) == 1
    assert editor.document.mouse_events[0].coord_mode == "window_relative"
    assert editor.document.mouse_events[0].rel_x == 10
    assert editor.document.mouse_events[0].rel_y == 20

    assert editor.redo() is True
    assert len(editor.document.mouse_events) == 2
    assert editor.document.mouse_events[1].rel_x == 30
    assert editor.document.mouse_events[1].rel_y == 40

    # replace_document_undoable preserva coords relativas no snapshot de undo/redo
    replacement = MacroDocument(
        mouse_events=[
            MouseEvent(
                id="ms-rep",
                event_type="move",
                timestamp_ms=0,
                x=900,
                y=800,
                coord_mode="window_relative",
                rel_x=90,
                rel_y=80,
            )
        ]
    )
    editor.replace_document_undoable(replacement)
    assert editor.document.mouse_events[0].rel_x == 90
    assert editor.undo() is True
    assert len(editor.document.mouse_events) == 2
    assert editor.document.mouse_events[1].rel_y == 40
    assert editor.redo() is True
    assert editor.document.mouse_events[0].coord_mode == "window_relative"
    assert editor.document.mouse_events[0].rel_x == 90
    assert editor.document.mouse_events[0].rel_y == 80
