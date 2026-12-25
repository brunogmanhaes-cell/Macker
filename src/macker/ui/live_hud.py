"""Mini-HUD flutuante discreto (always-on-top, sem foco, click-through)."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QCursor, QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from macker.ui.theme import ThemeName, get_tokens, is_dark_theme, normalize_theme


def _rgba(hex_color: str, alpha: int) -> str:
    c = QColor(hex_color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


class LiveHudOverlay(QWidget):
    """Pequeno indicador no canto da tela quando o Macker está ativo em segundo plano."""

    def __init__(
        self, theme: ThemeName = "dark", parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._last_text = "Macker"
        self._last_state = "idle"

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._pill = QLabel("Macker")
        self._pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._pill)
        self.apply_theme(self._theme)

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = normalize_theme(theme)
        self._render_pill(self._last_text, self._last_state)

    def _apply_pill_style(self, bg: str, fg: str) -> None:
        border = (
            "rgba(255,255,255,0.16)"
            if is_dark_theme(self._theme)
            else "rgba(0,0,0,0.14)"
        )
        self._pill.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {border};"
            f"border-radius: 8px; padding: 6px 12px; font-family: 'Segoe UI';"
            f"font-size: 12px; font-weight: 700;"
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
        self.adjustSize()

    def show_status(
        self, text: str, state: str, *, anchor_point: QPoint | None = None
    ) -> None:
        self._last_text = text
        self._last_state = state
        self._render_pill(text, state)

        ref_point = anchor_point if anchor_point is not None else QCursor.pos()
        screen = QGuiApplication.screenAt(ref_point) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(geo.right() - self.width() - 16, geo.top() + 16)

        if not self.isVisible():
            self.show()
