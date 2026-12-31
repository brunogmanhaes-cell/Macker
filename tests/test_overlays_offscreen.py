"""Testes headless (offscreen) dos 6 overlays da v3.8.0 (zero exec())."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from macker.core.dry_run import DryRunEvent
from macker.ui.click_points_overlay import ClickPointsOverlay
from macker.ui.dry_run_overlay import DryRunOverlay
from macker.ui.keystroke_osd import KeystrokeOsdOverlay
from macker.ui.live_hud import LiveHudOverlay
from macker.ui.macro_tab import PixelWaitDialog
from macker.ui.position_picker_overlay import PositionPickerOverlay
from macker.ui.target_border_overlay import TargetBorderOverlay


@pytest.fixture
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_keystroke_osd_grouping_limit_fade_clear_and_theme(qapp: QApplication) -> None:
    now = [10.0]
    osd = KeystrokeOsdOverlay(theme="dark", clock=lambda: now[0])
    osd.configure(
        anchor="bottom_left",
        opacity=85,
        fade_ms=1000,
        max_items=3,
        show_mouse=True,
    )
    osd.push_mouse("left")
    now[0] += 0.1
    osd.push_mouse("left")
    now[0] += 0.1
    osd.push_mouse("left")
    assert osd.items_snapshot() == ["LMB ×3"]

    osd.push_key("S", modifiers=("Ctrl", "Shift"))
    assert osd.items_snapshot() == ["LMB ×3", "Ctrl+Shift+S"]

    osd.push_key("A")
    osd.push_key("B")
    assert len(osd.items_snapshot()) == 3
    assert osd.items_snapshot()[-1] == "B"

    osd.apply_theme("nord")
    osd.repaint()

    # Disable mouse
    osd.configure(show_mouse=False)
    osd.push_mouse("right")
    assert all("RMB" not in item for item in osd.items_snapshot())

    # Expire via clock
    now[0] += 2.0
    assert osd.items_snapshot() == []

    osd.push_key("Z")
    osd.clear()
    assert osd.items_snapshot() == []
    assert not osd.isVisible()
    osd.close()


def test_click_points_overlay_layers_and_cap(qapp: QApplication) -> None:
    ov = ClickPointsOverlay(theme="dark")
    ov.set_autoclicker_point(True, 300, 400, jitter_px=15)
    many = [(i * 5, i * 3, f"pt{i}") for i in range(50)]
    ov.set_macro_points(many, max_markers=20)
    assert len(ov.macro_points) == 20
    assert ov.autoclicker_point == (300, 400, 15)

    ov.set_overlay_enabled(True)
    assert ov.isVisible()
    ov.repaint()

    ov.set_visible_layers(False, False)
    assert not ov.isVisible()

    ov.set_visible_layers(True, True)
    assert ov.isVisible()

    ov.clear()
    assert not ov.isVisible()
    ov.close()


def test_position_picker_loupe_nudge_formats_and_pixel_mode(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "macker.ui.position_picker_overlay.get_cursor_pos", lambda: (100, 200)
    )
    picker = PositionPickerOverlay()
    picker.configure_loupe(enabled=True, zoom=4, color_format="hex")
    picker.set_pixel_sampler(lambda x, y: (10, 20, 30))

    picked_pos: list[tuple[int, int]] = []
    picked_color: list[tuple[int, int, int, int, int]] = []
    cancelled: list[bool] = []
    picker.position_picked.connect(lambda x, y: picked_pos.append((x, y)))
    picker.color_picked.connect(
        lambda x, y, r, g, b: picked_color.append((x, y, r, g, b))
    )
    picker.cancelled.connect(lambda: cancelled.append(True))

    picker.open_fullscreen(mode="pixel")
    assert picker.current_mode == "pixel"
    assert picker.loupe_zoom == 4
    assert picker.color_format == "hex"
    assert picker.current_rgb == (10, 20, 30)

    # Z toggles 4x -> 8x
    picker.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, Qt.KeyboardModifier.NoModifier)
    )
    assert picker.loupe_zoom == 8

    # Tab toggles hex -> rgb
    picker.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier)
    )
    assert picker.color_format == "rgb"

    # C copies color to clipboard
    picker.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_C, Qt.KeyboardModifier.NoModifier)
    )
    cb = QGuiApplication.clipboard()
    if cb is not None:
        assert "10" in cb.text() and "20" in cb.text() and "30" in cb.text()

    # Arrow nudge 1 px and Shift+Arrow 10 px
    picker.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
    )
    picker.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    )
    assert picker.current_phys_pos == (101, 210)
    picker.repaint()

    # Enter confirms in pixel mode (emits ONLY color_picked, NOT position_picked)
    picker.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    )
    assert picked_color == [(101, 210, 10, 20, 30)]
    assert picked_pos == []
    assert cancelled == []

    # PixelWaitDialog helper integration
    dlg = PixelWaitDialog()
    dlg.apply_picked_pixel(101, 210, 10, 20, 30)
    assert dlg._x_spin.value() == 101
    assert dlg._y_spin.value() == 210
    assert dlg._color_edit.text().upper() == "#0A141E"
    dlg.close()
    picker._finish_close()
    picker.close()


def test_target_border_overlay_states_thickness_and_invalid_hwnd(
    qapp: QApplication,
) -> None:
    rect_box: list[tuple[int, int, int, int] | None] = [(50, 60, 450, 360)]
    border = TargetBorderOverlay(
        theme="dark", rect_provider=lambda hwnd: rect_box[0] if hwnd > 0 else None
    )
    border.set_thickness(99)
    assert border.thickness_px == 10
    border.set_thickness(0)
    assert border.thickness_px == 1
    border.set_thickness(4)
    assert border.thickness_px == 4

    border.set_target_state(0, "running")
    assert not border.isVisible()
    assert not border.is_polling

    border.set_target_state(1234, "running")
    assert border.isVisible()
    assert border.is_polling
    assert border.geometry() == QRect(50, 60, 400, 300)
    border.repaint()

    border.set_target_state(1234, "paused")
    assert border.border_state == "paused"
    border.repaint()

    rect_box[0] = None
    assert border.sync_geometry() is False
    assert not border.isVisible()

    border.set_target_state(1234, "hidden")
    assert not border.is_polling
    border.close()


def test_live_hud_modules_unlock_drag_multimonitor_clamp_and_fallback(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    s_left = SimpleNamespace(
        geometry=lambda: QRect(-1920, 0, 1920, 1080),
        availableGeometry=lambda: QRect(-1920, 0, 1920, 1040),
    )
    s_main = SimpleNamespace(
        geometry=lambda: QRect(0, 0, 1920, 1080),
        availableGeometry=lambda: QRect(0, 0, 1920, 1040),
    )
    monkeypatch.setattr(QGuiApplication, "screens", lambda: [s_left, s_main])
    monkeypatch.setattr(QGuiApplication, "primaryScreen", lambda: s_main)

    hud = LiveHudOverlay(theme="dark")
    hud.set_modules(show_progress=True, show_eta=True, show_cps=True)
    hud.update_telemetry(progress_pct=50.0, eta_s=12.0, cps=14.2, cycle_text="3/6")
    hud.show_status("PLAY", "playing")
    assert hud.isVisible()

    saved_positions: list[tuple[int, int]] = []
    hud.position_changed.connect(lambda x, y: saved_positions.append((x, y)))

    # Unlock, drag to negative monitor coordinate, release
    hud.set_unlocked(True)
    assert hud.is_unlocked
    press = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(10, 10),
        QPointF(hud.x() + 10, hud.y() + 10),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(10, 10),
        QPointF(-5000, 120),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        QPointF(10, 10),
        QPointF(-5000, 120),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    hud.mousePressEvent(press)
    hud.mouseMoveEvent(move)
    hud.mouseReleaseEvent(release)
    assert len(saved_positions) == 1
    assert hud.x() == -1920  # clamped to left virtual edge

    # Disconnected monitor coordinate falls back to primary screen availableGeometry
    hud.set_unlocked(False)
    assert not hud.is_unlocked
    hud.set_saved_position(9999, 9999)
    hud.show_status("PLAY", "playing", anchor_point=QPoint(100, 100))
    assert 0 <= hud.x() <= 1920
    assert 0 <= hud.y() <= 1040
    hud.close()


def test_dry_run_overlay_events_and_idle_timer_stop(qapp: QApplication) -> None:
    now = [1.0]
    ov = DryRunOverlay(theme="dark", clock=lambda: now[0])
    ov.configure(show_trail=True, show_ripples=True)
    ov.set_active(True)
    assert ov.is_animating

    ov.ingest_events(
        [
            DryRunEvent(timestamp_s=1.0, kind="mouse_move", x=100, y=100),
            DryRunEvent(timestamp_s=1.01, kind="mouse_move", x=150, y=160),
            DryRunEvent(
                timestamp_s=1.02, kind="mouse_down", x=150, y=160, button="left"
            ),
            DryRunEvent(
                timestamp_s=1.03, kind="key_down", x=150, y=160, text_char="A"
            ),
        ]
    )
    assert len(ov.trail_points) == 2
    assert ov.active_ripples == 1
    assert ov.cursor_pos == (150, 160)
    ov.repaint()

    # Stop active + expire ripples/badge
    ov.set_active(False)
    now[0] += 2.0
    ov._on_anim_tick()
    assert ov.active_ripples == 0
    assert not ov.is_animating
    assert not ov.isVisible()
    ov.close()
