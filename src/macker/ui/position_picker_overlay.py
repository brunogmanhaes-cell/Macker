"""Overlay fullscreen transparente com mira, lupa 4x/8x, RGB/HEX e nudge 1 px."""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QHideEvent,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import QWidget

from macker.core.i18n import tr
from macker.native.win32_types import get_cursor_pos

PickerMode = Literal["position", "pixel"]
LoupeZoom = Literal[4, 8]
ColorFormat = Literal["hex", "rgb"]


def _clamp_byte(value: int) -> int:
    return max(0, min(255, int(value)))


def format_hex_color(r: int, g: int, b: int) -> str:
    """Formata um RGB (0-255) como string hexadecimal maiúscula ``#RRGGBB``."""
    return f"#{_clamp_byte(r):02X}{_clamp_byte(g):02X}{_clamp_byte(b):02X}"


def format_rgb_color(r: int, g: int, b: int) -> str:
    """Formata um RGB (0-255) como ``RGB(r, g, b)``."""
    return f"RGB({_clamp_byte(r)}, {_clamp_byte(g)}, {_clamp_byte(b)})"


def _is_offscreen() -> bool:
    env_platform = os.environ.get("QT_QPA_PLATFORM", "").lower()
    if env_platform == "offscreen":
        return True
    try:
        return (QGuiApplication.platformName() or "").lower() == "offscreen"
    except Exception:
        return False


def _set_cursor_pos_physical(x: int, y: int) -> None:
    if sys.platform != "win32" or _is_offscreen():
        return
    try:
        from ctypes import wintypes

        from macker.native.win32_types import user32

        user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        user32.SetCursorPos.restype = wintypes.BOOL
        user32.SetCursorPos(int(x), int(y))
    except (AttributeError, OSError, ValueError):
        pass


def _safe_screen_dpr(screen: object) -> float:
    dpr_attr = getattr(screen, "devicePixelRatio", None)
    if callable(dpr_attr):
        try:
            val = float(dpr_attr())
            if val > 0.0:
                return val
        except Exception:
            pass
    return 1.0


@dataclass(slots=True)
class _ScreenSnapshot:
    geom: QRect
    image: QImage
    dpr: float

    @property
    def phys_rect(self) -> QRect:
        return QRect(
            round(self.geom.x() * self.dpr),
            round(self.geom.y() * self.dpr),
            max(1, self.image.width()),
            max(1, self.image.height()),
        )

    def sample(self, phys_x: int, phys_y: int) -> tuple[int, int, int] | None:
        img_w = self.image.width()
        img_h = self.image.height()
        if img_w <= 0 or img_h <= 0:
            return None
        pr = self.phys_rect
        if pr.contains(phys_x, phys_y):
            ix = phys_x - pr.x()
            iy = phys_y - pr.y()
            c = self.image.pixelColor(ix, iy)
            return c.red(), c.green(), c.blue()
        if self.geom.contains(phys_x, phys_y) and self.geom.width() > 0 and self.geom.height() > 0:
            ix = int(round((phys_x - self.geom.x()) * (img_w / self.geom.width())))
            iy = int(round((phys_y - self.geom.y()) * (img_h / self.geom.height())))
            if 0 <= ix < img_w and 0 <= iy < img_h:
                c = self.image.pixelColor(ix, iy)
                return c.red(), c.green(), c.blue()
        return None


def _paint_picker_surface(
    widget: QWidget,
    local_pos: QPoint,
    phys_x: int,
    phys_y: int,
    *,
    loupe_enabled: bool = True,
    zoom: LoupeZoom = 4,
    color_format: ColorFormat = "hex",
    rgb: tuple[int, int, int] = (0, 0, 0),
    sample_fn: Callable[[int, int], tuple[int, int, int] | None] | None = None,
    copied_active: bool = False,
) -> None:
    p = QPainter(widget)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # Véu escuro suave evita click-through em alpha 0 no Windows e dá contraste à mira
    p.fillRect(widget.rect(), QColor(0, 0, 0, 48))

    x = local_pos.x()
    y = local_pos.y()

    p.setPen(QPen(QColor(244, 244, 245, 170), 1))
    p.drawLine(x, 0, x, widget.height())
    p.drawLine(0, y, widget.width(), y)

    p.setPen(QPen(QColor(59, 130, 246, 230), 2))
    p.drawEllipse(QPoint(x, y), 10, 10)

    r, g, b = _clamp_byte(rgb[0]), _clamp_byte(rgb[1]), _clamp_byte(rgb[2])
    color_text = (
        format_rgb_color(r, g, b)
        if color_format == "rgb"
        else format_hex_color(r, g, b)
    )
    copied_suffix = f"   •   {tr('picker.copied')}" if copied_active else ""

    if not loupe_enabled:
        label = (
            f"X: {phys_x}   Y: {phys_y}   •   {color_text}{copied_suffix}"
            f"   •   {tr('picker.hint')}"
        )
        font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        p.setFont(font)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(label) + 20
        th = fm.height() + 12

        bx = x + 16
        by = y + 16
        if bx + tw > widget.width() - 8:
            bx = x - tw - 16
        if by + th > widget.height() - 8:
            by = y - th - 16
        bx = max(8, min(bx, max(8, widget.width() - tw - 8)))
        by = max(8, min(by, max(8, widget.height() - th - 8)))

        box = QRect(bx, by, tw, th)
        p.setPen(QPen(QColor(63, 63, 73), 1))
        p.setBrush(QColor(20, 20, 22, 230))
        p.drawRoundedRect(box, 6, 6)

        p.setPen(QColor(244, 244, 245))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
        p.end()
        return

    grid_count = 13 if zoom == 8 else 17
    cell = 10 if zoom == 8 else 8
    half = grid_count // 2
    grid_px = grid_count * cell

    pad = 10
    info_font = QFont("Consolas", 9, QFont.Weight.DemiBold)
    hint_font = QFont("Segoe UI", 8)
    badge_font = QFont("Segoe UI", 8, QFont.Weight.Bold)

    p.setFont(info_font)
    fm_info = p.fontMetrics()
    coord_line = f"X: {phys_x}   Y: {phys_y}"
    color_line = f"{color_text}{copied_suffix}"
    info_line_w = max(
        fm_info.horizontalAdvance(coord_line),
        fm_info.horizontalAdvance(color_line) + 24,
    )

    p.setFont(hint_font)
    fm_hint = p.fontMetrics()
    hint1 = tr("picker.hint")
    hint2 = tr("picker.loupe_hint")
    hint_w = max(fm_hint.horizontalAdvance(hint1), fm_hint.horizontalAdvance(hint2))

    badge_text = f"{zoom}x"
    p.setFont(badge_font)
    fm_badge = p.fontMetrics()
    badge_w = fm_badge.horizontalAdvance(badge_text) + 12

    content_w = max(grid_px, info_line_w + badge_w + 8, hint_w)
    panel_w = content_w + pad * 2
    info_h = fm_info.height() * 2 + 12
    hint_h = fm_hint.height() * 2 + 6
    panel_h = pad + grid_px + 8 + info_h + 6 + hint_h + pad

    bx = x + 20
    by = y + 20
    if bx + panel_w > widget.width() - 8:
        bx = x - panel_w - 20
    if by + panel_h > widget.height() - 8:
        by = y - panel_h - 20
    bx = max(8, min(bx, max(8, widget.width() - panel_w - 8)))
    by = max(8, min(by, max(8, widget.height() - panel_h - 8)))

    panel = QRect(bx, by, panel_w, panel_h)
    p.setPen(QPen(QColor(63, 63, 73), 1))
    p.setBrush(QColor(20, 20, 22, 238))
    p.drawRoundedRect(panel, 8, 8)

    grid_x = bx + (panel_w - grid_px) // 2
    grid_y = by + pad

    dark_a = QColor(34, 34, 38)
    dark_b = QColor(46, 46, 52)

    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for row in range(grid_count):
        dy = row - half
        cy = grid_y + row * cell
        for col in range(grid_count):
            dx = col - half
            cx = grid_x + col * cell
            sampled = sample_fn(phys_x + dx, phys_y + dy) if sample_fn is not None else None
            if sampled is not None:
                px_color = QColor(
                    _clamp_byte(sampled[0]),
                    _clamp_byte(sampled[1]),
                    _clamp_byte(sampled[2]),
                )
            elif dx == 0 and dy == 0 and rgb != (0, 0, 0):
                px_color = QColor(r, g, b)
            else:
                px_color = dark_a if (row + col) % 2 == 0 else dark_b
            p.fillRect(cx, cy, cell, cell, px_color)

    # Linhas sutis da grade
    p.setPen(QPen(QColor(255, 255, 255, 22), 1))
    for i in range(1, grid_count):
        gx = grid_x + i * cell
        gy = grid_y + i * cell
        p.drawLine(gx, grid_y, gx, grid_y + grid_px)
        p.drawLine(grid_x, gy, grid_x + grid_px, gy)

    # Borda externa da lupa
    p.setPen(QPen(QColor(82, 82, 91), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(grid_x, grid_y, grid_px, grid_px)

    # Destaque do pixel central + pequena cruz
    center_cx = grid_x + half * cell
    center_cy = grid_y + half * cell
    p.setPen(QPen(QColor(59, 130, 246, 255), 2))
    p.drawRect(center_cx, center_cy, cell, cell)
    mid_x = center_cx + cell // 2
    mid_y = center_cy + cell // 2
    p.setPen(QPen(QColor(255, 255, 255, 220), 1))
    p.drawLine(mid_x - 2, mid_y, mid_x + 2, mid_y)
    p.drawLine(mid_x, mid_y - 2, mid_x, mid_y + 2)

    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    info_y = grid_y + grid_px + 8
    text_x = bx + pad

    # Badge de zoom (4x / 8x)
    badge_h = fm_badge.height() + 4
    badge_rect = QRect(bx + panel_w - pad - badge_w, info_y, badge_w, badge_h)
    p.setPen(QPen(QColor(59, 130, 246, 200), 1))
    p.setBrush(QColor(30, 58, 138, 190))
    p.drawRoundedRect(badge_rect, 4, 4)
    p.setFont(badge_font)
    p.setPen(QColor(219, 234, 254))
    p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)

    # Coordenadas
    p.setFont(info_font)
    p.setPen(QColor(244, 244, 245))
    p.drawText(
        QRect(text_x, info_y, content_w - badge_w - 6, fm_info.height() + 2),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        coord_line,
    )

    # Swatch + RGB/HEX
    color_row_y = info_y + fm_info.height() + 6
    swatch_size = 14
    swatch_y = color_row_y + max(0, (fm_info.height() - swatch_size) // 2)
    swatch_rect = QRect(text_x, swatch_y, swatch_size, swatch_size)
    p.setPen(QPen(QColor(244, 244, 245, 180), 1))
    p.setBrush(QColor(r, g, b))
    p.drawRoundedRect(swatch_rect, 3, 3)

    p.setPen(QColor(147, 197, 253) if copied_active else QColor(228, 228, 231))
    p.drawText(
        QRect(text_x + swatch_size + 7, color_row_y, content_w - swatch_size - 7, fm_info.height() + 2),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        color_line,
    )

    # Dicas compactas
    hint_y = info_y + info_h + 6
    p.setFont(hint_font)
    p.setPen(QColor(161, 161, 170))
    p.drawText(
        QRect(text_x, hint_y, content_w, fm_hint.height() + 2),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        hint1,
    )
    p.drawText(
        QRect(text_x, hint_y + fm_hint.height() + 2, content_w, fm_hint.height() + 2),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        hint2,
    )

    p.end()


class _ScreenMirrorOverlay(QWidget):
    """Espelho interativo para telas secundárias em configurações multi-monitor."""

    def __init__(self, coordinator: PositionPickerOverlay) -> None:
        super().__init__(None)
        self._coordinator = coordinator
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._local_pos = QPoint(0, 0)

    def focusNextPrevChild(self, _next: bool) -> bool:
        return False

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self._local_pos = event.position().toPoint()
        self._coordinator._sync_cursor_from_mirror()
        self.update()
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._coordinator.mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        self._coordinator.keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        coord = self._coordinator
        _paint_picker_surface(
            self,
            self._local_pos,
            coord._phys_x,
            coord._phys_y,
            loupe_enabled=coord._loupe_enabled,
            zoom=coord._loupe_zoom,
            color_format=coord._color_format,
            rgb=coord._current_rgb,
            sample_fn=coord._sample_rgb_optional,
            copied_active=coord._copied_active,
        )


class PositionPickerOverlay(QWidget):
    """Cobre todo o Virtual Desktop com mira, lupa RGB/HEX e nudge de 1 px."""

    position_picked = Signal(int, int)
    cancelled = Signal()
    color_picked = Signal(int, int, int, int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)

        self._local_pos = QPoint(0, 0)
        self._phys_x, self._phys_y = get_cursor_pos()
        self._active_pick = False
        self._resolved = False
        self._nudged = False
        self._mode: PickerMode = "position"
        self._loupe_enabled = True
        self._loupe_zoom: LoupeZoom = 4
        self._color_format: ColorFormat = "hex"
        self._pixel_sampler: Callable[[int, int], tuple[int, int, int] | None] | None = None
        self._snapshots: list[_ScreenSnapshot] = []
        self._current_rgb: tuple[int, int, int] = (0, 0, 0)
        self._copied_active = False
        self._copied_timer = QTimer(self)
        self._copied_timer.setSingleShot(True)
        self._copied_timer.timeout.connect(self._on_copied_timeout)
        self._mirror_overlays: list[_ScreenMirrorOverlay] = []

    @property
    def loupe_enabled(self) -> bool:
        return self._loupe_enabled

    @property
    def loupe_zoom(self) -> LoupeZoom:
        return self._loupe_zoom

    @property
    def color_format(self) -> ColorFormat:
        return self._color_format

    @property
    def current_rgb(self) -> tuple[int, int, int]:
        return self._current_rgb

    @property
    def current_mode(self) -> PickerMode:
        return self._mode

    @property
    def current_phys_pos(self) -> tuple[int, int]:
        return self._phys_x, self._phys_y

    def configure_loupe(
        self,
        *,
        enabled: bool = True,
        zoom: LoupeZoom = 4,
        color_format: ColorFormat = "hex",
    ) -> None:
        self._loupe_enabled = bool(enabled)
        self._loupe_zoom = 8 if zoom == 8 else 4
        self._color_format = "rgb" if color_format == "rgb" else "hex"
        self._update_all()

    def set_pixel_sampler(
        self,
        sampler: Callable[[int, int], tuple[int, int, int] | None] | None,
    ) -> None:
        self._pixel_sampler = sampler
        self._refresh_current_rgb()
        self._update_all()

    def _on_copied_timeout(self) -> None:
        self._copied_active = False
        self._update_all()

    def _update_all(self) -> None:
        self.update()
        for mirror in self._mirror_overlays:
            mirror.update()

    def _sample_rgb_optional(self, phys_x: int, phys_y: int) -> tuple[int, int, int] | None:
        if self._pixel_sampler is not None:
            try:
                res = self._pixel_sampler(phys_x, phys_y)
                if res is not None:
                    return _clamp_byte(res[0]), _clamp_byte(res[1]), _clamp_byte(res[2])
            except Exception:
                return None
        for snap in self._snapshots:
            sampled = snap.sample(phys_x, phys_y)
            if sampled is not None:
                return sampled
        return None

    def _sample_rgb(self, phys_x: int, phys_y: int) -> tuple[int, int, int]:
        sampled = self._sample_rgb_optional(phys_x, phys_y)
        return sampled if sampled is not None else (0, 0, 0)

    def _refresh_current_rgb(self) -> None:
        self._current_rgb = self._sample_rgb(self._phys_x, self._phys_y)

    def _capture_snapshots(self, screens: list) -> None:
        self._snapshots.clear()
        if _is_offscreen():
            return
        for screen in screens:
            grab_fn = getattr(screen, "grabWindow", None)
            if not callable(grab_fn):
                continue
            try:
                pixmap = grab_fn(0)
                if pixmap is None or pixmap.isNull():
                    continue
                image = pixmap.toImage()
                if image.isNull():
                    continue
                geom = screen.geometry()
                dpr = _safe_screen_dpr(screen)
                self._snapshots.append(_ScreenSnapshot(geom=geom, image=image, dpr=dpr))
            except Exception:
                continue

    def _clear_mirrors(self) -> None:
        for mirror in self._mirror_overlays:
            mirror.hide()
            mirror.deleteLater()
        self._mirror_overlays.clear()

    def _sync_cursor_from_mirror(self) -> None:
        self._nudged = False
        self._phys_x, self._phys_y = get_cursor_pos()
        self._refresh_current_rgb()
        self.update()

    def _dpr_for_phys_pos(self, phys_x: int, phys_y: int) -> float:
        for snap in self._snapshots:
            if snap.phys_rect.contains(phys_x, phys_y) or snap.geom.contains(phys_x, phys_y):
                return snap.dpr
        try:
            screens = QGuiApplication.screens()
            for screen in screens:
                geom = screen.geometry()
                dpr = _safe_screen_dpr(screen)
                scaled = QRect(
                    round(geom.x() * dpr),
                    round(geom.y() * dpr),
                    max(1, round(geom.width() * dpr)),
                    max(1, round(geom.height() * dpr)),
                )
                if scaled.contains(phys_x, phys_y) or geom.contains(phys_x, phys_y):
                    return dpr
        except Exception:
            pass
        return 1.0

    def _sync_local_positions_from_phys(self) -> None:
        dpr = self._dpr_for_phys_pos(self._phys_x, self._phys_y)
        lx = round(self._phys_x / dpr) if dpr != 1.0 else self._phys_x
        ly = round(self._phys_y / dpr) if dpr != 1.0 else self._phys_y
        geo = self.geometry()
        self._local_pos = QPoint(lx - geo.x(), ly - geo.y())
        for mirror in self._mirror_overlays:
            mgeo = mirror.geometry()
            mirror._local_pos = QPoint(lx - mgeo.x(), ly - mgeo.y())

    def _confirm_pick(self, *, use_cursor_if_not_nudged: bool) -> None:
        if use_cursor_if_not_nudged and not self._nudged:
            x, y = get_cursor_pos()
            self._phys_x, self._phys_y = x, y
        else:
            x, y = self._phys_x, self._phys_y
        r, g, b = self._sample_rgb(x, y)
        self._current_rgb = (r, g, b)
        mode = self._mode
        self._finish_close()
        if mode == "pixel":
            self.color_picked.emit(x, y, r, g, b)
        else:
            self.position_picked.emit(x, y)

    def focusNextPrevChild(self, _next: bool) -> bool:
        return False

    def open_fullscreen(self, mode: PickerMode = "position") -> None:
        self._clear_mirrors()
        self._copied_timer.stop()
        self._copied_active = False
        self._mode = "pixel" if mode == "pixel" else "position"
        self._nudged = False
        self._active_pick = True
        self._resolved = False

        screens = QGuiApplication.screens()
        virtual_rect = QRect()
        for screen in screens:
            virtual_rect = virtual_rect.united(screen.geometry())
        if virtual_rect.isNull():
            virtual_rect = QRect(0, 0, 1920, 1080)

        # Captura snapshot antes de show() para não poluir cores com o véu
        self._capture_snapshots(screens)

        self.setGeometry(virtual_rect)
        self._phys_x, self._phys_y = get_cursor_pos()
        self._local_pos = self.mapFromGlobal(QCursor.pos())
        self._refresh_current_rgb()
        self.show()
        self.raise_()
        self.activateWindow()
        self.grabKeyboard()

        if len(screens) > 1:
            primary = QGuiApplication.primaryScreen()
            for screen in screens:
                if screen is primary:
                    continue
                mirror = _ScreenMirrorOverlay(self)
                mirror.setGeometry(screen.geometry())
                wh = mirror.windowHandle()
                if wh is not None and hasattr(screen, "handle"):
                    try:
                        wh.setScreen(screen)
                    except Exception:
                        pass
                mirror.show()
                mirror.raise_()
                self._mirror_overlays.append(mirror)

    def _finish_close(self) -> None:
        self._resolved = True
        self._active_pick = False
        self._copied_timer.stop()
        self._copied_active = False
        self._clear_mirrors()
        self._snapshots.clear()
        self.releaseKeyboard()
        if self.isVisible():
            self.hide()

    def _emit_cancelled_if_unresolved(self) -> None:
        if self._active_pick and not self._resolved:
            self._resolved = True
            self._active_pick = False
            self._copied_timer.stop()
            self._copied_active = False
            self._clear_mirrors()
            self._snapshots.clear()
            self.releaseKeyboard()
            self.cancelled.emit()

    def hideEvent(self, event: QHideEvent) -> None:
        self._emit_cancelled_if_unresolved()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._emit_cancelled_if_unresolved()
        super().closeEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self._nudged = False
        self._local_pos = event.position().toPoint()
        self._phys_x, self._phys_y = get_cursor_pos()
        self._refresh_current_rgb()
        self._update_all()
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._confirm_pick(use_cursor_if_not_nudged=True)
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._finish_close()
            self.cancelled.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._finish_close()
            self.cancelled.emit()
            event.accept()
            return

        if key in (
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
        ):
            step = 10 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 1
            if key == Qt.Key.Key_Left:
                self._phys_x -= step
            elif key == Qt.Key.Key_Right:
                self._phys_x += step
            elif key == Qt.Key.Key_Up:
                self._phys_y -= step
            elif key == Qt.Key.Key_Down:
                self._phys_y += step
            self._nudged = True
            self._sync_local_positions_from_phys()
            _set_cursor_pos_physical(self._phys_x, self._phys_y)
            self._refresh_current_rgb()
            self._update_all()
            event.accept()
            return

        if key == Qt.Key.Key_Z:
            self._loupe_zoom = 8 if self._loupe_zoom == 4 else 4
            self._update_all()
            event.accept()
            return

        if key == Qt.Key.Key_Tab:
            self._color_format = "rgb" if self._color_format == "hex" else "hex"
            self._update_all()
            event.accept()
            return

        if key == Qt.Key.Key_C:
            r, g, b = self._current_rgb
            formatted = (
                format_rgb_color(r, g, b)
                if self._color_format == "rgb"
                else format_hex_color(r, g, b)
            )
            clipboard = QGuiApplication.clipboard()
            if clipboard is not None:
                clipboard.setText(formatted)
            self._copied_active = True
            self._copied_timer.start(1200)
            self._update_all()
            event.accept()
            return

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._confirm_pick(use_cursor_if_not_nudged=False)
            event.accept()
            return

        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        _paint_picker_surface(
            self,
            self._local_pos,
            self._phys_x,
            self._phys_y,
            loupe_enabled=self._loupe_enabled,
            zoom=self._loupe_zoom,
            color_format=self._color_format,
            rgb=self._current_rgb,
            sample_fn=self._sample_rgb_optional,
            copied_active=self._copied_active,
        )
