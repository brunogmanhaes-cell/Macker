"""QComboBox estabilizado contra auto-scroll indesejado, wheel acidental e animações."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QListView,
    QWidget,
)


class StableComboBox(QComboBox):
    """QComboBox com QListView sem auto-scroll, ScrollPerPixel e wheel protegido."""

    popup_hidden = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._popup_open = False
        self._filtered_popup: QObject | None = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMaxVisibleItems(12)

        view = QListView(self)
        view.setAutoScroll(False)
        view.setAutoScrollMargin(0)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setUniformItemSizes(True)
        view.installEventFilter(self)
        self.setView(view)

        if QApplication.instance() is not None:
            QApplication.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo, False)

    def _ensure_popup_filter(self) -> QWidget | None:
        view = self.view()
        if view is None:
            return None
        popup = view.window()
        if popup is not None and popup is not self and popup is not view:
            if self._filtered_popup is not popup:
                if self._filtered_popup is not None:
                    self._filtered_popup.removeEventFilter(self)
                popup.installEventFilter(self)
                self._filtered_popup = popup
        return popup

    def _mark_popup_closed(self) -> None:
        was_open = self._popup_open
        self._popup_open = False
        if was_open:
            self.popup_hidden.emit()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Hide, QEvent.Type.Close):
            view = self.view()
            if watched is view or (
                self._filtered_popup is not None and watched is self._filtered_popup
            ):
                self._mark_popup_closed()
        return super().eventFilter(watched, event)

    def is_popup_open(self) -> bool:
        view = self.view()
        return bool(self._popup_open or (view is not None and view.isVisible()))

    def showPopup(self) -> None:
        if self.count() == 0 or not self.isEnabled():
            return
        self._popup_open = True
        self._ensure_popup_filter()
        super().showPopup()
        popup = self._ensure_popup_filter()
        # Preserva offscreen tests (quando combo não recebeu show()), mas limpa se visível falhou ao abrir
        if (
            self.isVisible()
            and popup is not None
            and popup is not self
            and not popup.isVisible()
        ):
            view = self.view()
            if view is None or not view.isVisible():
                self._popup_open = False

    def hidePopup(self) -> None:
        super().hidePopup()
        self._mark_popup_closed()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if not self.is_popup_open():
            event.ignore()
            return
        super().wheelEvent(event)
