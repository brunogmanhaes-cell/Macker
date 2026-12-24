"""Overlay fullscreen transparente com mira para capturar coordenada sem clicar na janela de baixo."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QHideEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import QWidget

from macker.native.win32_types import get_cursor_pos


class PositionPickerOverlay(QWidget):
    """Cobre todo o Virtual Desktop com mira e absorve o clique esquerdo com segurança."""

    position_picked = Signal(int, int)
    cancelled = Signal()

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
        self._mirror_overlays: list[QWidget] = []

    def _clear_mirrors(self) -> None:
        for mirror in self._mirror_overlays:
            mirror.hide()
            mirror.deleteLater()
        self._mirror_overlays.clear()

    def open_fullscreen(self) -> None:
        self._clear_mirrors()
        self._active_pick = True
        self._resolved = False

        screens = QGuiApplication.screens()
        virtual_rect = QRect()
        for screen in screens:
            virtual_rect = virtual_rect.united(screen.geometry())
        if virtual_rect.isNull():
            virtual_rect = QRect(0, 0, 1920, 1080)

        self.setGeometry(virtual_rect)
        self._phys_x, self._phys_y = get_cursor_pos()
        self._local_pos = self.mapFromGlobal(QCursor.pos())
        self.show()
        self.raise_()
        self.activateWindow()
        self.grabKeyboard()

        # Em multi-monitor com DPIs distintos, cobre monitores adicionais sem vazar cliques
        if len(screens) > 1:
            primary = QGuiApplication.primaryScreen()
            for screen in screens:
                if screen is primary:
                    continue
                if not virtual_rect.contains(screen.geometry()):
                    mirror = QWidget()
                    mirror.setWindowFlags(
                        Qt.WindowType.FramelessWindowHint
                        | Qt.WindowType.WindowStaysOnTopHint
                        | Qt.WindowType.Tool
                    )
                    mirror.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
                    mirror.setGeometry(screen.geometry())
                    mirror.show()
                    mirror.raise_()
                    self._mirror_overlays.append(mirror)

    def _finish_close(self) -> None:
        self._resolved = True
        self._active_pick = False
        self._clear_mirrors()
        self.releaseKeyboard()
        if self.isVisible():
            self.hide()

    def _emit_cancelled_if_unresolved(self) -> None:
        if self._active_pick and not self._resolved:
            self._resolved = True
            self._active_pick = False
            self._clear_mirrors()
            self.releaseKeyboard()
            self.cancelled.emit()

    def hideEvent(self, event: QHideEvent) -> None:
        self._emit_cancelled_if_unresolved()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._emit_cancelled_if_unresolved()
        super().closeEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self._local_pos = event.position().toPoint()
        self._phys_x, self._phys_y = get_cursor_pos()
        self.update()
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            x, y = get_cursor_pos()
            self._finish_close()
            self.position_picked.emit(x, y)
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._finish_close()
            self.cancelled.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._finish_close()
            self.cancelled.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Véu escuro bem suave para dar contraste à mira sem atrapalhar a visão
        p.fillRect(self.rect(), QColor(0, 0, 0, 48))

        x = self._local_pos.x()
        y = self._local_pos.y()

        # Linhas da mira
        p.setPen(QPen(QColor(244, 244, 245, 170), 1))
        p.drawLine(x, 0, x, self.height())
        p.drawLine(0, y, self.width(), y)

        p.setPen(QPen(QColor(59, 130, 246, 230), 2))
        p.drawEllipse(QPoint(x, y), 10, 10)

        # Etiqueta compacta com coordenadas físicas reais
        label = f"X: {self._phys_x}   Y: {self._phys_y}   •   Clique para fixar  |  Esc cancela"
        font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        p.setFont(font)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(label) + 20
        th = fm.height() + 12

        bx = x + 16
        by = y + 16
        if bx + tw > self.width() - 12:
            bx = x - tw - 16
        if by + th > self.height() - 12:
            by = y - th - 16

        box = QRect(max(8, bx), max(8, by), tw, th)
        p.setPen(QPen(QColor(63, 63, 73), 1))
        p.setBrush(QColor(20, 20, 22, 230))
        p.drawRoundedRect(box, 6, 6)

        p.setPen(QColor(244, 244, 245))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
        p.end()
