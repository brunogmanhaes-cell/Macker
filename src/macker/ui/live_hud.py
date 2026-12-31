"""Mini-HUD flutuante modular (always-on-top, sem foco, click-through ou arrastável)."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QMouseEvent, QShowEvent
from PySide6.QtWidgets import QFrame, QLabel, QProgressBar, QVBoxLayout, QWidget

from macker.core.i18n import tr
from macker.native.win32_window import apply_click_through_window_styles
from macker.ui.theme import ThemeName, get_tokens, is_dark_theme, normalize_theme

_LOCKED_FLAGS = (
    Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.Tool
    | Qt.WindowType.WindowDoesNotAcceptFocus
    | Qt.WindowType.WindowTransparentForInput
)

_UNLOCKED_FLAGS = (
    Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.Tool
)


def _rgba(hex_color: str, alpha: int) -> str:
    c = QColor(hex_color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


def _format_eta(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _safe_available_geometry(screen: object) -> QRect:
    avail_fn = getattr(screen, "availableGeometry", None)
    if callable(avail_fn):
        try:
            rect = avail_fn()
            if isinstance(rect, QRect) and not rect.isNull():
                return rect
        except Exception:
            pass
    geom_fn = getattr(screen, "geometry", None)
    if callable(geom_fn):
        try:
            rect = geom_fn()
            if isinstance(rect, QRect) and not rect.isNull():
                return rect
        except Exception:
            pass
    return QRect(0, 0, 1920, 1080)


class LiveHudOverlay(QWidget):
    """Indicador flutuante com status, progresso, ETA, CPS e reposicionamento seguro."""

    position_changed = Signal(int, int)

    def __init__(
        self, theme: ThemeName = "dark", parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._last_text = "Macker"
        self._last_state = "idle"
        self._unlocked = False
        self._saved_pos: tuple[int, int] | None = None
        self._dragging = False
        self._drag_offset = QPoint(0, 0)

        self._show_progress = True
        self._show_eta = True
        self._show_cps = True

        self._progress_pct: float | None = None
        self._eta_s: float | None = None
        self._cps: float | None = None
        self._cycle_text: str | None = None

        self.setWindowFlags(_LOCKED_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._container = QFrame(self)
        self._container.setObjectName("hudContainer")
        inner = QVBoxLayout(self._container)
        inner.setContentsMargins(12, 6, 12, 6)
        inner.setSpacing(4)

        self._pill = QLabel("Macker", self._container)
        self._pill.setObjectName("hudPill")
        self._pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inner.addWidget(self._pill)

        self._progress_bar = QProgressBar(self._container)
        self._progress_bar.setObjectName("hudProgress")
        self._progress_bar.setRange(0, 1000)
        self._progress_bar.setValue(0)
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setFixedHeight(4)
        self._progress_bar.hide()
        inner.addWidget(self._progress_bar)

        self._telemetry_lbl = QLabel("", self._container)
        self._telemetry_lbl.setObjectName("hudTelemetry")
        self._telemetry_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._telemetry_lbl.hide()
        inner.addWidget(self._telemetry_lbl)

        self._hint_lbl = QLabel(tr("hud.unlocked_hint"), self._container)
        self._hint_lbl.setObjectName("hudUnlockedHint")
        self._hint_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint_lbl.hide()
        inner.addWidget(self._hint_lbl)

        outer.addWidget(self._container)
        self.apply_theme(self._theme)

    @property
    def is_unlocked(self) -> bool:
        return self._unlocked

    @property
    def saved_position(self) -> tuple[int, int] | None:
        return self._saved_pos

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = normalize_theme(theme)
        self._render_pill(self._last_text, self._last_state)

    def _apply_pill_style(self, bg: str, fg: str) -> None:
        dark = is_dark_theme(self._theme)
        if self._unlocked:
            tokens = get_tokens(self._theme)
            border = f"1px dashed {tokens['accent']}"
        else:
            border_color = "rgba(255,255,255,0.16)" if dark else "rgba(0,0,0,0.14)"
            border = f"1px solid {border_color}"

        track_bg = "rgba(255,255,255,0.20)" if dark else "rgba(0,0,0,0.14)"
        chunk_bg = fg

        self._container.setStyleSheet(
            f"#hudContainer {{"
            f" background-color: {bg}; border: {border}; border-radius: 8px;"
            f"}}"
            f"#hudPill {{"
            f" background: transparent; border: none; color: {fg};"
            f" font-family: 'Segoe UI'; font-size: 12px; font-weight: 700;"
            f"}}"
            f"#hudProgress {{"
            f" background-color: {track_bg}; border: none; border-radius: 2px;"
            f"}}"
            f"#hudProgress::chunk {{"
            f" background-color: {chunk_bg}; border-radius: 2px;"
            f"}}"
            f"#hudTelemetry {{"
            f" background: transparent; border: none; color: {fg};"
            f" font-family: 'Consolas', 'Segoe UI'; font-size: 10px; font-weight: 600;"
            f"}}"
            f"#hudUnlockedHint {{"
            f" background: transparent; border: none; color: {fg};"
            f" font-family: 'Segoe UI'; font-size: 9px;"
            f"}}"
        )

    def _render_pill(self, text: str, state: str) -> None:
        t = get_tokens(self._theme)
        colors = {
            "recording": (_rgba(t["danger"], 230), "#FFFFFF"),
            "playing": (_rgba(t["success"], 230), "#FFFFFF"),
            "running": (_rgba(t["accent"], 230), t["accent_fg"]),
            "paused_focus": (_rgba(t["warning"], 235), "#FFFFFF"),
            "paused_user": (_rgba(t["warning"], 235), "#FFFFFF"),
            "countdown": (_rgba(t["accent"], 230), t["accent_fg"]),
        }
        bg, fg = colors.get(state, (_rgba(t["bg_surface"], 232), t["text"]))
        self._apply_pill_style(bg, fg)
        self._pill.setText(text)
        self._refresh_telemetry_widgets()

    def _refresh_telemetry_widgets(self) -> None:
        show_bar = self._show_progress and self._progress_pct is not None
        if show_bar and self._progress_pct is not None:
            clamped_pct = max(0.0, min(100.0, float(self._progress_pct)))
            self._progress_bar.setValue(int(round(clamped_pct * 10.0)))
        self._progress_bar.setVisible(show_bar)

        parts: list[str] = []
        if self._show_eta and self._eta_s is not None:
            parts.append(f"ETA {_format_eta(self._eta_s)}")
        if self._show_cps and self._cps is not None:
            parts.append(f"{max(0.0, float(self._cps)):.1f} CPS")
        if self._cycle_text:
            stripped = self._cycle_text.strip()
            if stripped:
                parts.append(stripped)

        if parts:
            self._telemetry_lbl.setText(" • ".join(parts))
            self._telemetry_lbl.setVisible(True)
        else:
            self._telemetry_lbl.setText("")
            self._telemetry_lbl.setVisible(False)

        self._hint_lbl.setText(tr("hud.unlocked_hint"))
        self._hint_lbl.setVisible(self._unlocked)
        self.adjustSize()

    def set_modules(
        self,
        *,
        show_progress: bool = True,
        show_eta: bool = True,
        show_cps: bool = True,
    ) -> None:
        self._show_progress = bool(show_progress)
        self._show_eta = bool(show_eta)
        self._show_cps = bool(show_cps)
        self._refresh_telemetry_widgets()
        if self.isVisible():
            self.move(self._clamp_to_virtual_geometry(self.pos()))

    def update_telemetry(
        self,
        *,
        progress_pct: float | None = None,
        eta_s: float | None = None,
        cps: float | None = None,
        cycle_text: str | None = None,
    ) -> None:
        self._progress_pct = progress_pct
        self._eta_s = eta_s
        self._cps = cps
        self._cycle_text = cycle_text
        self._refresh_telemetry_widgets()
        if self.isVisible():
            self.move(self._clamp_to_virtual_geometry(self.pos()))

    def clear_telemetry(self) -> None:
        self._progress_pct = None
        self._eta_s = None
        self._cps = None
        self._cycle_text = None
        self._refresh_telemetry_widgets()

    def _virtual_geometry(self) -> QRect:
        vrect = QRect()
        for screen in QGuiApplication.screens():
            geom_fn = getattr(screen, "geometry", None)
            if callable(geom_fn):
                try:
                    vrect = vrect.united(geom_fn())
                except Exception:
                    continue
        if vrect.isNull():
            return QRect(0, 0, 1920, 1080)
        return vrect

    def _clamp_to_virtual_geometry(self, pos: QPoint) -> QPoint:
        vrect = self._virtual_geometry()
        max_x = max(vrect.left(), vrect.right() - self.width() + 1)
        max_y = max(vrect.top(), vrect.bottom() - self.height() + 1)
        cx = max(vrect.left(), min(pos.x(), max_x))
        cy = max(vrect.top(), min(pos.y(), max_y))
        return QPoint(cx, cy)

    def _is_saved_pos_visible(self, sx: int, sy: int) -> bool:
        hud_rect = QRect(sx, sy, max(1, self.width()), max(1, self.height()))
        for screen in QGuiApplication.screens():
            geom_fn = getattr(screen, "geometry", None)
            if callable(geom_fn):
                try:
                    if hud_rect.intersects(geom_fn()):
                        return True
                except Exception:
                    continue
        return False

    def _reposition(self, *, anchor_point: QPoint | None = None) -> None:
        if self._saved_pos is not None:
            sx, sy = self._saved_pos
            if self._is_saved_pos_visible(sx, sy):
                self.move(self._clamp_to_virtual_geometry(QPoint(sx, sy)))
                return

        ref_point = anchor_point if anchor_point is not None else QCursor.pos()
        screen = QGuiApplication.screenAt(ref_point) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = _safe_available_geometry(screen)
            self.move(geo.right() - self.width() - 16, geo.top() + 16)

    def set_saved_position(self, x: int | None, y: int | None) -> None:
        if (
            isinstance(x, int)
            and not isinstance(x, bool)
            and isinstance(y, int)
            and not isinstance(y, bool)
        ):
            self._saved_pos = (int(x), int(y))
        else:
            self._saved_pos = None
        if self.isVisible():
            self._reposition()

    def set_unlocked(self, unlocked: bool) -> None:
        target = bool(unlocked)
        if target == self._unlocked:
            self._render_pill(self._last_text, self._last_state)
            return

        self._unlocked = target
        self._dragging = False
        was_visible = self.isVisible()

        if target:
            self.setWindowFlags(_UNLOCKED_FLAGS)
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        else:
            self.setWindowFlags(_LOCKED_FLAGS)
            self.unsetCursor()

        self._render_pill(self._last_text, self._last_state)
        if was_visible:
            self.show()
            self.raise_()
            apply_click_through_window_styles(
                int(self.winId()), tool_window=True, enabled=not self._unlocked
            )

    def show_status(
        self, text: str, state: str, *, anchor_point: QPoint | None = None
    ) -> None:
        self._last_text = text
        self._last_state = state
        self._render_pill(text, state)
        self._reposition(anchor_point=anchor_point)
        if not self.isVisible():
            self.show()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        apply_click_through_window_styles(
            int(self.winId()), tool_window=True, enabled=not self._unlocked
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._unlocked and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_offset = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (
            self._unlocked
            and self._dragging
            and bool(event.buttons() & Qt.MouseButton.LeftButton)
        ):
            target = event.globalPosition().toPoint() - self._drag_offset
            self.move(self._clamp_to_virtual_geometry(target))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if (
            self._unlocked
            and self._dragging
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self._dragging = False
            clamped = self._clamp_to_virtual_geometry(self.pos())
            self.move(clamped)
            self._saved_pos = (clamped.x(), clamped.y())
            self.position_changed.emit(clamped.x(), clamped.y())
            event.accept()
            return
        super().mouseReleaseEvent(event)
