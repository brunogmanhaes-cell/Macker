"""QComboBox estabilizado contra auto-scroll indesejado, wheel acidental e animações."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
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
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMaxVisibleItems(12)

        view = QListView(self)
        view.setAutoScroll(False)
        view.setAutoScrollMargin(0)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setUniformItemSizes(True)
        self.setView(view)

        if QApplication.instance() is not None:
            QApplication.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo, False)

    def is_popup_open(self) -> bool:
        view = self.view()
        return bool(self._popup_open or (view is not None and view.isVisible()))

    def showPopup(self) -> None:
        self._popup_open = True
        super().showPopup()

    def hidePopup(self) -> None:
        super().hidePopup()
        was_open = self._popup_open
        self._popup_open = False
        if was_open:
            self.popup_hidden.emit()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if not self.is_popup_open():
            event.ignore()
            return
        super().wheelEvent(event)
