"""Overlay persistente e click-through de pontos fixos e raio de jitter."""

from __future__ import annotations

import math
from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QHideEvent,
    QPainter,
    QPainterPath,
    QPen,
    QShowEvent,
)
from PySide6.QtWidgets import QWidget

from macker.native.win32_window import apply_click_through_window_styles
from macker.ui.theme import ThemeName, get_tokens, normalize_theme


def _safe_screen_dpr(screen: object | None) -> float:
    if screen is None:
        return 1.0
    dpr_fn = getattr(screen, "devicePixelRatio", None)
    if not callable(dpr_fn):
        return 1.0
    try:
        dpr = float(dpr_fn())
    except Exception:
        return 1.0
    if not math.isfinite(dpr) or dpr <= 0.0:
        return 1.0
    return dpr


def _phys_to_local(widget: QWidget, phys_x: int, phys_y: int) -> tuple[int, int]:
    """Converte coordenadas fisicas Win32 para coordenadas locais logicas do widget."""
    screen_fn = getattr(widget, "screen", None)
    screen = screen_fn() if callable(screen_fn) else None
    if screen is None:
        screen = QGuiApplication.primaryScreen()

    geo_fn = getattr(screen, "geometry", None) if screen is not None else None
    geo = geo_fn() if callable(geo_fn) else widget.geometry()
    if not isinstance(geo, QRect) or geo.isNull():
        geo = widget.geometry()

    dpr = _safe_screen_dpr(screen)
    dx = int(phys_x) - geo.x()
    dy = int(phys_y) - geo.y()
    if dpr != 1.0:
        return (int(round(dx / dpr)), int(round(dy / dpr)))
    return (dx, dy)


def _truncate_label(text: str, max_len: int = 24) -> str:
    clean = " ".join(str(text).split())
    if len(clean) <= max_len:
        return clean
    return f"{clean[: max_len - 1]}…"


def _draw_pill_label(
    painter: QPainter,
    text: str,
    anchor_x: int,
    anchor_y: int,
    bounds_w: int,
    bounds_h: int,
    bg_color: QColor,
    border_color: QColor,
    fg_color: QColor,
) -> None:
    fm = QFontMetrics(painter.font())
    pad_x = 7
    pad_y = 3
    tw = fm.horizontalAdvance(text) + (pad_x * 2)
    th = fm.height() + (pad_y * 2)

    bx = anchor_x + 12
    by = anchor_y - th - 8
    if bx + tw > bounds_w - 6:
        bx = anchor_x - tw - 12
    if by < 6:
        by = anchor_y + 12
    bx = max(4, min(bx, max(4, bounds_w - tw - 4)))
    by = max(4, min(by, max(4, bounds_h - th - 4)))

    rect = QRectF(bx, by, tw, th)
    painter.setBrush(bg_color)
    painter.setPen(QPen(border_color, 1.0))
    painter.drawRoundedRect(rect, 5.0, 5.0)
    painter.setPen(fg_color)
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


def _paint_click_points(
    widget: QWidget,
    *,
    theme: ThemeName,
    show_autoclicker: bool,
    autoclicker_point: tuple[int, int, int] | None,
    show_macro: bool,
    macro_points: Sequence[tuple[int, int, str]],
) -> None:
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    tokens = get_tokens(theme)

    accent = QColor(tokens["accent"])
    surface = QColor(tokens["bg_surface"])
    surface.setAlpha(232)
    border = QColor(tokens["border_strong"])
    fg = QColor(tokens["text"])

    w = widget.width()
    h = widget.height()

    if show_macro and macro_points:
        local_points = [
            (*_phys_to_local(widget, px, py), note)
            for px, py, note in macro_points
        ]

        if len(local_points) >= 2:
            path = QPainterPath()
            path.moveTo(QPointF(local_points[0][0], local_points[0][1]))
            for lx, ly, _note in local_points[1:]:
                path.lineTo(QPointF(lx, ly))
            line_color = QColor(tokens["accent"])
            line_color.setAlpha(145)
            line_pen = QPen(line_color, 1.5, Qt.PenStyle.DashLine)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(line_pen)
            painter.drawPath(path)

        marker_font = QFont("Segoe UI", 8, QFont.Weight.Bold)
        label_font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
        marker_r = 10.0

        for idx, (lx, ly, note) in enumerate(local_points, start=1):
            center = QPointF(lx, ly)
            fill = QColor(tokens["accent_soft"])
            fill.setAlpha(235)
            ring = QColor(tokens["accent"])
            ring.setAlpha(230)

            painter.setBrush(fill)
            painter.setPen(QPen(ring, 1.5))
            painter.drawEllipse(center, marker_r, marker_r)

            painter.setFont(marker_font)
            painter.setPen(fg)
            num_rect = QRectF(
                lx - marker_r,
                ly - marker_r,
                marker_r * 2.0,
                marker_r * 2.0,
            )
            painter.drawText(num_rect, Qt.AlignmentFlag.AlignCenter, str(idx))

            short_note = _truncate_label(note)
            if short_note:
                painter.setFont(label_font)
                _draw_pill_label(
                    painter,
                    short_note,
                    lx,
                    ly,
                    w,
                    h,
                    surface,
                    border,
                    fg,
                )

    if show_autoclicker and autoclicker_point is not None:
        ax, ay, jitter_px = autoclicker_point
        lx, ly = _phys_to_local(widget, ax, ay)
        dpr = _safe_screen_dpr(widget.screen())

        if jitter_px > 0:
            radius = max(1.0, float(jitter_px) / dpr)
            fill = QColor(accent)
            fill.setAlpha(42)
            outline = QColor(accent)
            outline.setAlpha(210)
            painter.setBrush(fill)
            painter.setPen(QPen(outline, 1.5, Qt.PenStyle.DashLine))
            painter.drawEllipse(QPointF(lx, ly), radius, radius)

        cross_r = 12
        cross_pen = QPen(accent, 1.8)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(cross_pen)
        painter.drawLine(lx - cross_r, ly, lx + cross_r, ly)
        painter.drawLine(lx, ly - cross_r, lx, ly + cross_r)

        painter.setBrush(accent)
        painter.setPen(QPen(surface, 1.0))
        painter.drawEllipse(QPointF(lx, ly), 3.2, 3.2)

        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        coord_text = f"({ax}, {ay})"
        _draw_pill_label(
            painter,
            coord_text,
            lx,
            ly,
            w,
            h,
            surface,
            accent,
            fg,
        )

    painter.end()


class _ClickPointsMirrorOverlay(QWidget):
    """Espelho click-through para monitores secundarios."""

    def __init__(self, coordinator: ClickPointsOverlay) -> None:
        super().__init__(None)
        self._coordinator = coordinator
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        try:
            apply_click_through_window_styles(
                int(self.winId()),
                tool_window=True,
                enabled=True,
            )
        except Exception:
            pass

    def paintEvent(self, _event) -> None:
        _paint_click_points(
            self,
            theme=self._coordinator._theme,
            show_autoclicker=self._coordinator._show_autoclicker,
            autoclicker_point=self._coordinator._autoclicker_point,
            show_macro=self._coordinator._show_macro,
            macro_points=self._coordinator._macro_points,
        )


class ClickPointsOverlay(QWidget):
    """Exibe pontos fixos do Auto Clicker (com jitter) e da macro ativa."""

    def __init__(
        self,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._overlay_enabled = False
        self._show_autoclicker = True
        self._show_macro = True
        self._autoclicker_point: tuple[int, int, int] | None = None
        self._macro_points: list[tuple[int, int, str]] = []
        self._mirror_overlays: list[_ClickPointsMirrorOverlay] = []

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

    @property
    def autoclicker_point(self) -> tuple[int, int, int] | None:
        return self._autoclicker_point

    @property
    def macro_points(self) -> list[tuple[int, int, str]]:
        return list(self._macro_points)

    @property
    def overlay_enabled(self) -> bool:
        return self._overlay_enabled

    @property
    def show_autoclicker(self) -> bool:
        return self._show_autoclicker

    @property
    def show_macro(self) -> bool:
        return self._show_macro

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = normalize_theme(theme)
        self._repaint_all()

    def set_autoclicker_point(
        self,
        enabled: bool,
        x: int,
        y: int,
        jitter_px: int = 0,
    ) -> None:
        if enabled:
            safe_jitter = 0 if isinstance(jitter_px, bool) else max(0, int(jitter_px))
            self._autoclicker_point = (int(x), int(y), safe_jitter)
        else:
            self._autoclicker_point = None
        self._sync_visibility()

    def set_macro_points(
        self,
        points: Sequence[tuple[int, int, str]],
        *,
        max_markers: int = 120,
    ) -> None:
        if isinstance(max_markers, bool):
            cap = 120
        else:
            cap = max(10, min(500, int(max_markers)))
        sanitized: list[tuple[int, int, str]] = []
        for item in points[:cap]:
            px, py, note = item
            sanitized.append((int(px), int(py), str(note)))
        self._macro_points = sanitized
        self._sync_visibility()

    def set_visible_layers(
        self,
        show_autoclicker: bool,
        show_macro: bool,
    ) -> None:
        self._show_autoclicker = bool(show_autoclicker)
        self._show_macro = bool(show_macro)
        self._sync_visibility()

    def set_overlay_enabled(self, enabled: bool) -> None:
        self._overlay_enabled = bool(enabled)
        self._sync_visibility()

    def clear(self) -> None:
        self._autoclicker_point = None
        self._macro_points.clear()
        self._clear_mirrors()
        if self.isVisible():
            self.hide()

    def _has_visible_content(self) -> bool:
        has_ac = self._show_autoclicker and self._autoclicker_point is not None
        has_macro = self._show_macro and bool(self._macro_points)
        return self._overlay_enabled and (has_ac or has_macro)

    def _clear_mirrors(self) -> None:
        for mirror in self._mirror_overlays:
            mirror.hide()
            mirror.deleteLater()
        self._mirror_overlays.clear()

    def _repaint_all(self) -> None:
        if self.isVisible():
            self.update()
        for mirror in self._mirror_overlays:
            if mirror.isVisible():
                mirror.update()

    def _sync_visibility(self) -> None:
        if not self._has_visible_content():
            self._clear_mirrors()
            if self.isVisible():
                self.hide()
            return

        screens = QGuiApplication.screens()
        virtual_rect = QRect()
        for screen in screens:
            geo_fn = getattr(screen, "geometry", None)
            if callable(geo_fn):
                geo = geo_fn()
                if isinstance(geo, QRect) and not geo.isNull():
                    virtual_rect = virtual_rect.united(geo)
        if virtual_rect.isNull():
            virtual_rect = QRect(0, 0, 1920, 1080)

        if self.geometry() != virtual_rect:
            self.setGeometry(virtual_rect)
        if not self.isVisible():
            self.show()
        self._sync_mirrors(screens)
        self._repaint_all()

    def _sync_mirrors(self, screens: Sequence[object]) -> None:
        if len(screens) <= 1:
            if self._mirror_overlays:
                self._clear_mirrors()
            return

        primary = QGuiApplication.primaryScreen()
        secondary_screens = [s for s in screens if s is not primary]
        if len(self._mirror_overlays) == len(secondary_screens):
            for mirror, screen in zip(
                self._mirror_overlays,
                secondary_screens,
                strict=False,
            ):
                geo_fn = getattr(screen, "geometry", None)
                if callable(geo_fn):
                    geo = geo_fn()
                    if isinstance(geo, QRect) and mirror.geometry() != geo:
                        mirror.setGeometry(geo)
                if not mirror.isVisible():
                    mirror.show()
            return

        self._clear_mirrors()
        for screen in secondary_screens:
            mirror = _ClickPointsMirrorOverlay(self)
            geo_fn = getattr(screen, "geometry", None)
            if callable(geo_fn):
                geo = geo_fn()
                if isinstance(geo, QRect) and not geo.isNull():
                    mirror.setGeometry(geo)
            wh = mirror.windowHandle()
            if wh is not None and hasattr(screen, "handle"):
                try:
                    wh.setScreen(screen)  # type: ignore[arg-type]
                except Exception:
                    pass
            mirror.show()
            self._mirror_overlays.append(mirror)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        try:
            apply_click_through_window_styles(
                int(self.winId()),
                tool_window=True,
                enabled=True,
            )
        except Exception:
            pass

    def hideEvent(self, event: QHideEvent) -> None:
        self._clear_mirrors()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._clear_mirrors()
        super().closeEvent(event)

    def paintEvent(self, _event) -> None:
        if not self._has_visible_content():
            return
        _paint_click_points(
            self,
            theme=self._theme,
            show_autoclicker=self._show_autoclicker,
            autoclicker_point=self._autoclicker_point,
            show_macro=self._show_macro,
            macro_points=self._macro_points,
        )
