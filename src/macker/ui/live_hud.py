"""Mini-HUD flutuante discreto (always-on-top, sem foco, click-through)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget


class LiveHudOverlay(QWidget):
    """Pequeno indicador no canto da tela quando o Macker está ativo em segundo plano."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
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
        self._apply_pill_style("#242429", "#F4F4F5")

    def _apply_pill_style(self, bg: str, fg: str) -> None:
        self._pill.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid rgba(255,255,255,0.14);"
            f"border-radius: 8px; padding: 6px 12px; font-family: 'Segoe UI';"
            f"font-size: 12px; font-weight: 700;"
        )

    def show_status(self, text: str, state: str) -> None:
        colors = {
            "recording": ("rgba(220, 38, 38, 225)", "#FFFFFF"),
            "playing": ("rgba(22, 163, 74, 225)", "#FFFFFF"),
            "running": ("rgba(37, 99, 235, 225)", "#FFFFFF"),
            "paused_focus": ("rgba(217, 119, 6, 230)", "#FFFFFF"),
            "countdown": ("rgba(59, 130, 246, 225)", "#FFFFFF"),
        }
        bg, fg = colors.get(state, ("rgba(28, 28, 32, 225)", "#F4F4F5"))
        self._apply_pill_style(bg, fg)
        self._pill.setText(text)
        self.adjustSize()

        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(geo.right() - self.width() - 16, geo.top() + 16)

        if not self.isVisible():
            self.show()
