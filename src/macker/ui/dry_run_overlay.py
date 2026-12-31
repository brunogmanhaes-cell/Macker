"""Overlay visual click-through para simulacao passiva (Dry-Run)."""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QHideEvent,
    QPainter,
    QPen,
    QPolygonF,
    QShowEvent,
)
from PySide6.QtWidgets import QWidget

from macker.core.dry_run import DryRunEvent
from macker.models.key_names import format_static_key_name
from macker.native.win32_window import apply_click_through_window_styles
from macker.ui.theme import ThemeName, get_tokens, normalize_theme

RIPPLE_DURATION_S = 0.45
BADGE_DURATION_S = 0.65
MAX_TRAIL_POINTS = 25
ANIM_INTERVAL_MS = 33


@dataclass
class _Ripple:
    x: int
    y: int
    button: str
    created_ts: float


@dataclass
class _TransientBadge:
    text: str
    x: int
    y: int
    created_ts: float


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


def _ripple_color(tokens: dict[str, str], button: str) -> QColor:
    btn = button.strip().lower()
    if btn == "right":
        return QColor(tokens["warning"])
    if btn == "middle":
        return QColor(tokens["success"])
    if btn in ("x1", "x2"):
        return QColor(tokens["text_muted"])
    return QColor(tokens["accent"])


def _paint_dry_run(
    widget: QWidget,
    *,
    theme: ThemeName,
    now: float,
    active: bool,
    has_cursor: bool,
    cursor_pos: tuple[int, int],
    show_trail: bool,
    trail: Sequence[tuple[int, int]],
    show_ripples: bool,
    ripples: Sequence[_Ripple],
    badge: _TransientBadge | None,
) -> None:
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    tokens = get_tokens(theme)

    accent = QColor(tokens["accent"])
    surface = QColor(tokens["bg_surface"])
    surface.setAlpha(232)
    fg = QColor(tokens["text"])

    if show_trail and len(trail) >= 2:
        pts = [_phys_to_local(widget, px, py) for px, py in trail]
        total_segments = len(pts) - 1
        for i in range(total_segments):
            ratio = (i + 1) / total_segments
            seg_color = QColor(accent)
            seg_color.setAlpha(int(round(20 + (185 * ratio))))
            pen = QPen(seg_color, 1.5 + (1.2 * ratio))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(
                pts[i][0],
                pts[i][1],
                pts[i + 1][0],
                pts[i + 1][1],
            )

    if show_ripples and ripples:
        for ripple in ripples:
            age = max(0.0, now - ripple.created_ts)
            if age >= RIPPLE_DURATION_S:
                continue
            progress = age / RIPPLE_DURATION_S
            radius = 6.0 + (28.0 * progress)
            alpha = int(round(220 * (1.0 - progress)))
            color = _ripple_color(tokens, ripple.button)
            color.setAlpha(alpha)
            fill = QColor(color)
            fill.setAlpha(int(round(45 * (1.0 - progress))))

            lx, ly = _phys_to_local(widget, ripple.x, ripple.y)
            painter.setBrush(fill)
            painter.setPen(QPen(color, 2.2))
            painter.drawEllipse(QPointF(lx, ly), radius, radius)

    if badge is not None:
        age = max(0.0, now - badge.created_ts)
        if age < BADGE_DURATION_S:
            factor = 1.0 - max(0.0, (age - (BADGE_DURATION_S * 0.55)) / (BADGE_DURATION_S * 0.45))
            font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
            painter.setFont(font)
            fm = QFontMetrics(font)
            tw = fm.horizontalAdvance(badge.text) + 16
            th = fm.height() + 8
            lx, ly = _phys_to_local(widget, badge.x, badge.y)
            bx = max(6, min(lx + 16, max(6, widget.width() - tw - 6)))
            by = max(6, min(ly - th - 10, max(6, widget.height() - th - 6)))
            rect = QRectF(bx, by, tw, th)

            bg = QColor(surface)
            bg.setAlpha(int(round(230 * factor)))
            bdr = QColor(accent)
            bdr.setAlpha(int(round(210 * factor)))
            text_c = QColor(fg)
            text_c.setAlpha(int(round(255 * factor)))

            painter.setBrush(bg)
            painter.setPen(QPen(bdr, 1.2))
            painter.drawRoundedRect(rect, 6.0, 6.0)
            painter.setPen(text_c)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, badge.text)

    if active or has_cursor:
        cx, cy = _phys_to_local(widget, cursor_pos[0], cursor_pos[1])
        arrow = QPolygonF(
            [
                QPointF(cx, cy),
                QPointF(cx, cy + 18),
                QPointF(cx + 5, cy + 13),
                QPointF(cx + 12, cy + 13),
            ]
        )
        ghost_fill = QColor(accent)
        ghost_fill.setAlpha(215)
        ghost_edge = QColor("#FFFFFF")
        ghost_edge.setAlpha(235)
        painter.setBrush(ghost_fill)
        painter.setPen(QPen(ghost_edge, 1.3))
        painter.drawPolygon(arrow)

        tag_font = QFont("Segoe UI", 7, QFont.Weight.Bold)
        painter.setFont(tag_font)
        fm = QFontMetrics(tag_font)
        tag = "DRY-RUN"
        tw = fm.horizontalAdvance(tag) + 10
        th = fm.height() + 4
        tx = max(4, min(cx + 14, max(4, widget.width() - tw - 4)))
        ty = max(4, min(cy + 14, max(4, widget.height() - th - 4)))
        tag_rect = QRectF(tx, ty, tw, th)
        painter.setBrush(surface)
        painter.setPen(QPen(accent, 1.0))
        painter.drawRoundedRect(tag_rect, 4.0, 4.0)
        painter.setPen(fg)
        painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, tag)

    painter.end()


class _DryRunMirrorOverlay(QWidget):
    """Espelho click-through do Dry-Run para monitores secundarios."""

    def __init__(self, coordinator: DryRunOverlay) -> None:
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
        coord = self._coordinator
        _paint_dry_run(
            self,
            theme=coord._theme,
            now=float(coord._clock()),
            active=coord._active,
            has_cursor=coord._has_cursor,
            cursor_pos=(coord._cursor_x, coord._cursor_y),
            show_trail=coord._show_trail,
            trail=coord._trail,
            show_ripples=coord._show_ripples,
            ripples=coord._ripples,
            badge=coord._badge,
        )


class DryRunOverlay(QWidget):
    """Overlay always-on-top que renderiza cursor fantasma, trilha, ripples e teclas."""

    def __init__(
        self,
        theme: ThemeName = "dark",
        *,
        clock: Callable[[], float] = time.monotonic,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._clock = clock
        self._show_trail = True
        self._show_ripples = True
        self._active = False

        self._cursor_x = 0
        self._cursor_y = 0
        self._has_cursor = False
        self._trail: deque[tuple[int, int]] = deque(maxlen=MAX_TRAIL_POINTS)
        self._ripples: list[_Ripple] = []
        self._badge: _TransientBadge | None = None
        self._mirror_overlays: list[_DryRunMirrorOverlay] = []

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

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(ANIM_INTERVAL_MS)
        self._anim_timer.timeout.connect(self._on_anim_tick)

    @property
    def trail_points(self) -> list[tuple[int, int]]:
        return list(self._trail)

    @property
    def active_ripples(self) -> int:
        self._prune_expired(float(self._clock()))
        return len(self._ripples)

    @property
    def is_animating(self) -> bool:
        return self._anim_timer.isActive()

    @property
    def cursor_pos(self) -> tuple[int, int]:
        return (self._cursor_x, self._cursor_y)

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = normalize_theme(theme)
        self._repaint_all()

    def configure(
        self,
        *,
        show_trail: bool = True,
        show_ripples: bool = True,
    ) -> None:
        self._show_trail = bool(show_trail)
        self._show_ripples = bool(show_ripples)
        if not self._show_trail:
            self._trail.clear()
        if not self._show_ripples:
            self._ripples.clear()
        self._repaint_all()

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        now = float(self._clock())
        self._prune_expired(now)
        if self._active:
            self._ensure_geometry_and_show()
            if not self._anim_timer.isActive():
                self._anim_timer.start()
            self._repaint_all()
            return

        if not self._has_pending_effects():
            self._anim_timer.stop()
            self._clear_mirrors()
            if self.isVisible():
                self.hide()
        else:
            if not self._anim_timer.isActive():
                self._anim_timer.start()
            self._repaint_all()

    def ingest_events(self, events: Sequence[DryRunEvent]) -> None:
        if not events:
            return

        now = float(self._clock())
        for ev in events:
            ex = int(ev.x)
            ey = int(ev.y)
            self._cursor_x = ex
            self._cursor_y = ey
            self._has_cursor = True

            if ev.kind == "mouse_move":
                if self._show_trail and (
                    not self._trail or self._trail[-1] != (ex, ey)
                ):
                    self._trail.append((ex, ey))
            elif ev.kind in ("mouse_down", "mouse_click"):
                if self._show_trail and (
                    not self._trail or self._trail[-1] != (ex, ey)
                ):
                    self._trail.append((ex, ey))
                if self._show_ripples:
                    self._ripples.append(
                        _Ripple(
                            x=ex,
                            y=ey,
                            button=(ev.button or "left"),
                            created_ts=now,
                        )
                    )
            elif ev.kind == "mouse_wheel":
                if ev.wheel_delta != 0:
                    wheel_text = "Wheel ↑" if ev.wheel_delta > 0 else "Wheel ↓"
                    self._badge = _TransientBadge(
                        text=wheel_text,
                        x=ex,
                        y=ey,
                        created_ts=now,
                    )
            elif ev.kind == "key_down":
                if ev.text_char:
                    key_text = ev.text_char
                elif ev.vk_code > 0:
                    key_text = format_static_key_name(
                        ev.vk_code,
                        extended=ev.extended,
                    )
                else:
                    key_text = ""
                if key_text:
                    self._badge = _TransientBadge(
                        text=key_text,
                        x=ex,
                        y=ey,
                        created_ts=now,
                    )

        self._prune_expired(now)
        if self._active or self._has_pending_effects():
            self._ensure_geometry_and_show()
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        self._repaint_all()

    def clear(self) -> None:
        self._anim_timer.stop()
        self._trail.clear()
        self._ripples.clear()
        self._badge = None
        self._has_cursor = False
        self._clear_mirrors()
        if self.isVisible():
            self.hide()

    def _has_pending_effects(self) -> bool:
        return bool(self._ripples) or self._badge is not None

    def _prune_expired(self, now: float) -> None:
        if self._ripples:
            self._ripples = [
                r for r in self._ripples if (now - r.created_ts) < RIPPLE_DURATION_S
            ]
        if (
            self._badge is not None
            and (now - self._badge.created_ts) >= BADGE_DURATION_S
        ):
            self._badge = None

    def _on_anim_tick(self) -> None:
        now = float(self._clock())
        self._prune_expired(now)
        if not self._active and not self._has_pending_effects():
            self._anim_timer.stop()
            self._clear_mirrors()
            if self.isVisible():
                self.hide()
            return
        self._repaint_all()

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

    def _ensure_geometry_and_show(self) -> None:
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
            mirror = _DryRunMirrorOverlay(self)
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
        self._anim_timer.stop()
        self._clear_mirrors()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._anim_timer.stop()
        self._clear_mirrors()
        super().closeEvent(event)

    def paintEvent(self, _event) -> None:
        _paint_dry_run(
            self,
            theme=self._theme,
            now=float(self._clock()),
            active=self._active,
            has_cursor=self._has_cursor,
            cursor_pos=(self._cursor_x, self._cursor_y),
            show_trail=self._show_trail,
            trail=self._trail,
            show_ripples=self._show_ripples,
            ripples=self._ripples,
            badge=self._badge,
        )
