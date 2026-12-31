"""Moldura fina click-through indicando o status da janela alvo."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Literal

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QGuiApplication,
    QPainter,
    QShowEvent,
)
from PySide6.QtWidgets import QWidget

from macker.native.win32_window import (
    apply_click_through_window_styles,
    get_window_rect,
)
from macker.ui.theme import ThemeName, get_tokens, normalize_theme

TargetBorderState = Literal["hidden", "running", "paused"]

POLL_INTERVAL_MS = 120
_VALID_STATES: tuple[TargetBorderState, ...] = ("hidden", "running", "paused")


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


def _phys_rect_to_logical(left: int, top: int, right: int, bottom: int) -> QRect:
    center = QPoint((left + right) // 2, (top + bottom) // 2)
    screen = QGuiApplication.screenAt(center) or QGuiApplication.primaryScreen()
    dpr = _safe_screen_dpr(screen)
    if dpr != 1.0:
        lx = int(round(left / dpr))
        ly = int(round(top / dpr))
        lw = max(1, int(round((right - left) / dpr)))
        lh = max(1, int(round((bottom - top) / dpr)))
        return QRect(lx, ly, lw, lh)
    return QRect(left, top, max(1, right - left), max(1, bottom - top))


class TargetBorderOverlay(QWidget):
    """Desenha 4 bordas finas ao redor de um HWND com centro 100% transparente."""

    def __init__(
        self,
        theme: ThemeName = "dark",
        *,
        rect_provider: Callable[
            [int], tuple[int, int, int, int] | None
        ] = get_window_rect,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._rect_provider = rect_provider
        self._hwnd = 0
        self._state: TargetBorderState = "hidden"
        self._thickness_px = 3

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

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(POLL_INTERVAL_MS)
        self._poll_timer.timeout.connect(self.sync_geometry)

    @property
    def target_hwnd(self) -> int:
        return self._hwnd

    @property
    def border_state(self) -> TargetBorderState:
        return self._state

    @property
    def thickness_px(self) -> int:
        return self._thickness_px

    @property
    def is_polling(self) -> bool:
        return self._poll_timer.isActive()

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = normalize_theme(theme)
        if self.isVisible():
            self.update()

    def set_thickness(self, px: int) -> None:
        if isinstance(px, bool):
            return
        try:
            value = int(px)
        except (TypeError, ValueError):
            return
        clamped = max(1, min(10, value))
        if clamped != self._thickness_px:
            self._thickness_px = clamped
            if self.isVisible():
                self.update()

    def set_target_state(self, hwnd: int, state: TargetBorderState) -> None:
        if isinstance(hwnd, bool):
            safe_hwnd = 0
        else:
            try:
                safe_hwnd = max(0, int(hwnd))
            except (TypeError, ValueError):
                safe_hwnd = 0

        safe_state: TargetBorderState = (
            state if state in _VALID_STATES else "hidden"
        )
        self._hwnd = safe_hwnd
        self._state = safe_state

        if self._state == "hidden" or self._hwnd <= 0:
            self._poll_timer.stop()
            if self.isVisible():
                self.hide()
            return

        self.sync_geometry()
        if not self._poll_timer.isActive():
            self._poll_timer.start()
        self.update()

    def sync_geometry(self) -> bool:
        if self._state == "hidden" or self._hwnd <= 0:
            if self.isVisible():
                self.hide()
            return False

        try:
            rect = self._rect_provider(self._hwnd)
        except (OSError, TypeError, ValueError):
            rect = None

        if rect is None:
            if self.isVisible():
                self.hide()
            return False

        left, top, right, bottom = (int(v) for v in rect)
        if right <= left or bottom <= top:
            if self.isVisible():
                self.hide()
            return False

        target = _phys_rect_to_logical(left, top, right, bottom)
        if self.geometry() != target:
            self.setGeometry(target)
        if not self.isVisible():
            self.show()
        return True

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

    def closeEvent(self, event: QCloseEvent) -> None:
        self._poll_timer.stop()
        super().closeEvent(event)

    def paintEvent(self, _event) -> None:
        if self._state == "hidden":
            return

        tokens = get_tokens(self._theme)
        color_key = "success" if self._state == "running" else "warning"
        color = QColor(tokens[color_key])

        w = self.width()
        h = self.height()
        t = min(self._thickness_px, w, h)
        if t <= 0 or w <= 0 or h <= 0:
            return

        painter = QPainter(self)
        # Pinta apenas as 4 faixas externas para manter o miolo 100% transparente.
        painter.fillRect(0, 0, w, t, color)
        if h > t:
            painter.fillRect(0, h - t, w, t, color)
        inner_h = h - (2 * t)
        if inner_h > 0:
            painter.fillRect(0, t, t, inner_h, color)
            if w > t:
                painter.fillRect(w - t, t, t, inner_h, color)
        painter.end()
