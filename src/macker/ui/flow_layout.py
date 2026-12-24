"""Layout responsivo com quebra automática de linha e alinhamento vertical por faixa."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import QLayout, QLayoutItem, QSizePolicy, QWidget


class FlowLayout(QLayout):
    """Organiza widgets horizontalmente e quebra para a próxima linha sem cortar limites."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        margin: int = 0,
        h_spacing: int = 8,
        v_spacing: int = 6,
    ) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_spacing = max(0, int(h_spacing))
        self._v_spacing = max(0, int(v_spacing))
        self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self) -> None:
        while self.count():
            self.takeAt(0)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def horizontalSpacing(self) -> int:
        return self._h_spacing

    def verticalSpacing(self) -> int:
        return self._v_spacing

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            item_min = item.minimumSize()
            item_hint = item.sizeHint()
            size = size.expandedTo(
                QSize(item_min.width(), max(item_min.height(), item_hint.height()))
            )
        margins = self.contentsMargins()
        size += QSize(
            margins.left() + margins.right(),
            margins.top() + margins.bottom(),
        )
        return size

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        x = effective.x()
        y = effective.y()
        row_items: list[tuple[QLayoutItem, QSize]] = []
        row_height = 0

        def _flush_row(cur_y: int, height: int) -> None:
            if test_only or not row_items:
                return
            cx = effective.x()
            for it, sz in row_items:
                cy = cur_y + max(0, (height - sz.height()) // 2)
                it.setGeometry(QRect(QPoint(cx, cy), sz))
                cx += sz.width() + self._h_spacing

        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue

            sz = item.sizeHint()
            if effective.width() > 0 and sz.width() > effective.width():
                sz = QSize(effective.width(), sz.height())

            next_x = x + sz.width()
            if row_items and next_x > effective.right() + 1:
                _flush_row(y, row_height)
                row_items.clear()
                x = effective.x()
                y += row_height + self._v_spacing
                row_height = 0
                next_x = x + sz.width()

            row_items.append((item, sz))
            x = next_x + self._h_spacing
            row_height = max(row_height, sz.height())

        _flush_row(y, row_height)
        return (y + row_height - rect.y()) + margins.bottom()


class FlowContainer(QWidget):
    """Container que envolve FlowLayout e sincroniza a altura real com a largura atual."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        margin: int = 0,
        h_spacing: int = 8,
        v_spacing: int = 6,
    ) -> None:
        super().__init__(parent)
        self._flow = FlowLayout(
            self, margin=margin, h_spacing=h_spacing, v_spacing=v_spacing
        )
        sp = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)

    @property
    def flow_layout(self) -> FlowLayout:
        return self._flow

    def addWidget(self, widget: QWidget) -> None:
        self._flow.addWidget(widget)
        self.sync_height()

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._flow.heightForWidth(max(1, width))

    def sizeHint(self) -> QSize:
        w = self.width()
        if w <= 1:
            w = max(200, self._flow.minimumSize().width())
        return QSize(w, self._flow.heightForWidth(w))

    def minimumSizeHint(self) -> QSize:
        min_sz = self._flow.minimumSize()
        h = self._flow.heightForWidth(self.width()) if self.width() > 1 else min_sz.height()
        return QSize(min_sz.width(), max(min_sz.height(), h))

    def sync_height(self) -> None:
        if not self.isVisible():
            return
        w = self.width()
        if w <= 1:
            return
        h = self._flow.heightForWidth(w)
        if h > 0 and (self.minimumHeight() != h or self.maximumHeight() != h):
            self.setMinimumHeight(h)
            self.setMaximumHeight(h)
            self.updateGeometry()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.sync_height()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.sync_height()

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest:
            self.sync_height()
        return handled
