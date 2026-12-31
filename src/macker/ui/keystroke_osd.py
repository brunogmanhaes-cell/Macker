"""Overlay efemero (somente RAM) de teclas e cliques recentes (Keystroke OSD)."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QHideEvent,
    QPainter,
    QPen,
    QShowEvent,
)
from PySide6.QtWidgets import QWidget

from macker.native.win32_window import apply_click_through_window_styles
from macker.ui.theme import ThemeName, get_tokens, is_dark_theme, normalize_theme

GROUP_WINDOW_S = 0.45
FADE_TICK_MS = 40
FADE_TAIL_RATIO = 0.35

_VALID_ANCHORS: tuple[str, ...] = (
    "bottom_left",
    "bottom_right",
    "top_left",
    "top_right",
    "custom",
)

_MOUSE_LABELS: dict[str, str] = {
    "left": "LMB",
    "right": "RMB",
    "middle": "MMB",
    "x1": "X1",
    "x2": "X2",
}

_PILL_PAD_X = 12
_PILL_PAD_Y = 7
_PILL_GAP = 6
_OUTER_MARGIN = 16


def _clamp_int(value: int, low: int, high: int, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


def _optional_int(value: int | None) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _screen_available_rect(screen: object) -> QRect:
    avail_fn = getattr(screen, "availableGeometry", None)
    if callable(avail_fn):
        rect = avail_fn()
        if isinstance(rect, QRect) and not rect.isNull():
            return rect
    geo_fn = getattr(screen, "geometry", None)
    if callable(geo_fn):
        rect = geo_fn()
        if isinstance(rect, QRect) and not rect.isNull():
            return rect
    return QRect(0, 0, 1920, 1080)


def _virtual_desktop_rect() -> QRect:
    screens = QGuiApplication.screens()
    virtual = QRect()
    for screen in screens:
        geo_fn = getattr(screen, "geometry", None)
        if callable(geo_fn):
            rect = geo_fn()
            if isinstance(rect, QRect) and not rect.isNull():
                virtual = virtual.united(rect)
    if virtual.isNull():
        primary = QGuiApplication.primaryScreen()
        if primary is not None:
            return _screen_available_rect(primary)
        return QRect(0, 0, 1920, 1080)
    return virtual


@dataclass
class _OsdEntry:
    """Entrada puramente em RAM exibida temporariamente no OSD."""

    text: str
    count: int
    last_ts: float
    is_mouse: bool

    def formatted(self) -> str:
        if self.count > 1:
            return f"{self.text} ×{self.count}"
        return self.text


class KeystrokeOsdOverlay(QWidget):
    """Overlay always-on-top, sem foco e click-through para teclas e cliques."""

    def __init__(
        self,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._clock = clock

        self._anchor = "bottom_left"
        self._custom_x: int | None = None
        self._custom_y: int | None = None
        self._opacity = 88
        self._fade_ms = 1500
        self._max_items = 5
        self._show_mouse = True

        self._entries: list[_OsdEntry] = []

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

        self._font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(FADE_TICK_MS)
        self._fade_timer.timeout.connect(self._on_fade_tick)

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = normalize_theme(theme)
        if self.isVisible():
            self.update()

    def configure(
        self,
        *,
        anchor: str = "bottom_left",
        custom_x: int | None = None,
        custom_y: int | None = None,
        opacity: int = 88,
        fade_ms: int = 1500,
        max_items: int = 5,
        show_mouse: bool = True,
    ) -> None:
        norm_anchor = str(anchor).strip().lower()
        self._anchor = (
            norm_anchor if norm_anchor in _VALID_ANCHORS else "bottom_left"
        )
        self._custom_x = _optional_int(custom_x)
        self._custom_y = _optional_int(custom_y)
        self._opacity = _clamp_int(opacity, 40, 100, self._opacity)
        self._fade_ms = _clamp_int(fade_ms, 300, 10_000, self._fade_ms)
        self._max_items = _clamp_int(max_items, 1, 12, self._max_items)
        self._show_mouse = bool(show_mouse)

        if not self._show_mouse and self._entries:
            self._entries = [e for e in self._entries if not e.is_mouse]
        if len(self._entries) > self._max_items:
            self._entries = self._entries[-self._max_items :]

        self._prune_expired(float(self._clock()))
        if not self._entries:
            self._fade_timer.stop()
            if self.isVisible():
                self.hide()
            return

        self._resize_and_reposition()
        self.update()

    def push_key(
        self,
        label: str,
        *,
        is_modifier: bool = False,
        modifiers: Sequence[str] = (),
    ) -> None:
        clean_label = str(label).strip()
        if not clean_label:
            return

        unique_mods: list[str] = []
        seen_lower: set[str] = set()
        label_lower = clean_label.lower()
        for mod in modifiers:
            clean_mod = str(mod).strip()
            if not clean_mod:
                continue
            mod_lower = clean_mod.lower()
            if mod_lower in seen_lower or mod_lower == label_lower:
                continue
            seen_lower.add(mod_lower)
            unique_mods.append(clean_mod)

        combined = "+".join([*unique_mods, clean_label])
        now = float(self._clock())
        self._prune_expired(now)

        if (
            is_modifier
            and not unique_mods
            and self._entries
            and not self._entries[-1].is_mouse
            and self._entries[-1].text == combined
            and (now - self._entries[-1].last_ts) <= GROUP_WINDOW_S
        ):
            self._entries[-1].last_ts = now
            self._ensure_visible_and_running()
            return

        self._append_entry(combined, now=now, is_mouse=False)

    def push_mouse(self, button: str, *, wheel_delta: int = 0) -> None:
        if not self._show_mouse:
            return

        if not isinstance(wheel_delta, bool) and int(wheel_delta) != 0:
            label = "Wheel ↑" if int(wheel_delta) > 0 else "Wheel ↓"
        else:
            mapped = _MOUSE_LABELS.get(str(button).strip().lower())
            if mapped is None:
                return
            label = mapped

        now = float(self._clock())
        self._prune_expired(now)
        self._append_entry(label, now=now, is_mouse=True)

    def clear(self) -> None:
        self._entries.clear()
        self._fade_timer.stop()
        if self.isVisible():
            self.hide()

    def items_snapshot(self) -> list[str]:
        now = float(self._clock())
        self._prune_expired(now)
        return [entry.formatted() for entry in self._entries]

    def _append_entry(self, text: str, *, now: float, is_mouse: bool) -> None:
        if (
            self._entries
            and self._entries[-1].text == text
            and self._entries[-1].is_mouse == is_mouse
            and (now - self._entries[-1].last_ts) <= GROUP_WINDOW_S
        ):
            self._entries[-1].count += 1
            self._entries[-1].last_ts = now
        else:
            self._entries.append(
                _OsdEntry(text=text, count=1, last_ts=now, is_mouse=is_mouse)
            )
            if len(self._entries) > self._max_items:
                self._entries = self._entries[-self._max_items :]

        self._ensure_visible_and_running()

    def _prune_expired(self, now: float) -> bool:
        fade_s = self._fade_ms / 1000.0
        before = len(self._entries)
        self._entries = [
            entry for entry in self._entries if (now - entry.last_ts) < fade_s
        ]
        return len(self._entries) != before

    def _ensure_visible_and_running(self) -> None:
        self._resize_and_reposition()
        if not self.isVisible():
            self.show()
        if not self._fade_timer.isActive():
            self._fade_timer.start()
        self.update()

    def _on_fade_tick(self) -> None:
        now = float(self._clock())
        removed = self._prune_expired(now)
        if not self._entries:
            self._fade_timer.stop()
            if self.isVisible():
                self.hide()
            return
        if removed:
            self._resize_and_reposition()
        self.update()

    def _pill_rects(self) -> tuple[list[QRect], int, int]:
        fm = QFontMetrics(self._font)
        rects: list[QRect] = []
        x = _PILL_GAP
        height = fm.height() + (_PILL_PAD_Y * 2)
        for entry in self._entries:
            text = entry.formatted()
            width = max(34, fm.horizontalAdvance(text) + (_PILL_PAD_X * 2))
            rects.append(QRect(x, _PILL_GAP, width, height))
            x += width + _PILL_GAP
        total_w = max(1, x)
        total_h = max(1, height + (_PILL_GAP * 2))
        return rects, total_w, total_h

    def _resize_and_reposition(self) -> None:
        _rects, total_w, total_h = self._pill_rects()
        self.resize(total_w, total_h)
        self._reposition()

    def _reposition(self) -> None:
        primary = QGuiApplication.primaryScreen()
        avail = (
            _screen_available_rect(primary)
            if primary is not None
            else QRect(0, 0, 1920, 1080)
        )
        virtual = _virtual_desktop_rect()
        bounds = virtual.united(avail)

        w = self.width()
        h = self.height()

        if (
            self._anchor == "custom"
            and self._custom_x is not None
            and self._custom_y is not None
        ):
            tx = self._custom_x
            ty = self._custom_y
        elif self._anchor == "bottom_right":
            tx = avail.right() - w - _OUTER_MARGIN + 1
            ty = avail.bottom() - h - _OUTER_MARGIN + 1
        elif self._anchor == "top_left":
            tx = avail.left() + _OUTER_MARGIN
            ty = avail.top() + _OUTER_MARGIN
        elif self._anchor == "top_right":
            tx = avail.right() - w - _OUTER_MARGIN + 1
            ty = avail.top() + _OUTER_MARGIN
        else:
            tx = avail.left() + _OUTER_MARGIN
            ty = avail.bottom() - h - _OUTER_MARGIN + 1

        max_x = max(bounds.left(), bounds.right() - w + 1)
        max_y = max(bounds.top(), bounds.bottom() - h + 1)
        clamped_x = max(bounds.left(), min(tx, max_x))
        clamped_y = max(bounds.top(), min(ty, max_y))
        self.move(clamped_x, clamped_y)

    def _entry_alpha_factor(self, entry: _OsdEntry, now: float) -> float:
        fade_s = self._fade_ms / 1000.0
        age = max(0.0, now - entry.last_ts)
        if age >= fade_s:
            return 0.0
        fade_start = fade_s * (1.0 - FADE_TAIL_RATIO)
        if age <= fade_start:
            life_factor = 1.0
        else:
            tail = max(0.001, fade_s - fade_start)
            life_factor = max(0.0, 1.0 - ((age - fade_start) / tail))
        return life_factor * (self._opacity / 100.0)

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
        self._reposition()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._fade_timer.stop()
        super().closeEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        if not self._entries:
            self._fade_timer.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        if not self._entries:
            return

        now = float(self._clock())
        rects, _total_w, _total_h = self._pill_rects()
        tokens = get_tokens(self._theme)
        dark = is_dark_theme(self._theme)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setFont(self._font)

        base_bg = QColor(tokens["bg_surface"])
        base_mouse_bg = QColor(tokens["accent_soft"])
        base_fg = QColor(tokens["text"])
        base_border = QColor(
            "#FFFFFF" if dark else "#000000"
        )
        base_mouse_border = QColor(tokens["accent"])

        for entry, rect in zip(self._entries, rects, strict=False):
            alpha_factor = self._entry_alpha_factor(entry, now)
            if alpha_factor <= 0.01:
                continue

            bg = QColor(base_mouse_bg if entry.is_mouse else base_bg)
            bg.setAlpha(int(round(235 * alpha_factor)))

            border = QColor(
                base_mouse_border if entry.is_mouse else base_border
            )
            border_alpha = 180 if entry.is_mouse else (48 if dark else 40)
            border.setAlpha(int(round(border_alpha * alpha_factor)))

            fg = QColor(base_fg)
            fg.setAlpha(int(round(255 * alpha_factor)))

            painter.setBrush(bg)
            painter.setPen(QPen(border, 1.0))
            painter.drawRoundedRect(QRectF(rect), 8.0, 8.0)

            painter.setPen(fg)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, entry.formatted())

        painter.end()
