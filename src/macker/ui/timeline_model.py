"""Modelo virtualizado (QAbstractTableModel) e barra visual de simultaneidade para a timeline."""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from macker.core.editor import TimelineItem
from macker.core.i18n import tr
from macker.core.recorder import LiveRecordingSnapshot
from macker.ui.theme import ThemeName, get_tokens, normalize_theme

ROLE_TIMELINE_ITEM = Qt.ItemDataRole.UserRole + 1
ROLE_TOTAL_DURATION = Qt.ItemDataRole.UserRole + 2


def _tr_fallback(translated: str, key: str, default: str, **kwargs: object) -> str:
    """Usa fallback local apenas enquanto a chave ainda não constar no catálogo i18n."""
    template = default if translated == key else translated
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except (KeyError, ValueError, IndexError):
        return template


class TimelineTableModel(QAbstractTableModel):
    """Modelo virtualizado de alta performance com suporte a Live Feed durante gravação."""

    HEADERS = ("#", "Tipo", "Evento", "Início", "Duração", "Timeline")

    def __init__(self, theme: ThemeName = "dark", parent=None) -> None:
        super().__init__(parent)
        self._items: list[TimelineItem] = []
        self._total_duration_ms: int = 1
        self._theme: ThemeName = normalize_theme(theme)
        self._reset_count = 0
        self._incremental_updates = 0

    def set_theme(self, theme: ThemeName) -> None:
        self._theme = normalize_theme(theme)
        if self._items:
            top_left = self.index(0, 0)
            bottom_right = self.index(len(self._items) - 1, len(self.HEADERS) - 1)
            self.dataChanged.emit(top_left, bottom_right)

    def set_items(
        self, items: list[TimelineItem], total_duration_ms: int | None = None
    ) -> None:
        self.beginResetModel()
        self._items = list(items)
        if total_duration_ms is not None and total_duration_ms > 0:
            self._total_duration_ms = total_duration_ms
        else:
            max_end = 1
            for item in self._items:
                end = item.start_ms + (item.duration_ms or 0)
                if end > max_end:
                    max_end = end
            self._total_duration_ms = max_end
        self._reset_count += 1
        self.endResetModel()

    def set_live_snapshot(
        self,
        snapshot: LiveRecordingSnapshot,
        *,
        keyboard_only: bool = False,
    ) -> None:
        """Atualiza o Live Feed incrementalmente (beginInsertRows + dataChanged) sem resets desnecessários."""
        entries: list[tuple[int, int, int, TimelineItem]] = []
        order = 0

        for action in snapshot.keyboard_actions:
            entries.append(
                (
                    action.start_ms,
                    0,
                    order,
                    TimelineItem(
                        item_id=action.id,
                        category="keyboard",
                        label=action.key_name,
                        start_ms=action.start_ms,
                        duration_ms=action.duration_ms,
                        editable=True,
                        is_live=False,
                        keyboard_action=action,
                    ),
                )
            )
            order += 1

        for hold in snapshot.active_keys:
            entries.append(
                (
                    hold.start_ms,
                    0,
                    order,
                    TimelineItem(
                        item_id=hold.id,
                        category="keyboard",
                        label=f"{hold.key_name}  ({tr('timeline.holding')})",
                        start_ms=hold.start_ms,
                        duration_ms=hold.current_duration_ms,
                        editable=False,
                        is_live=True,
                    ),
                )
            )
            order += 1

        if not keyboard_only:
            for ev in snapshot.mouse_events:
                entries.append(
                    (
                        ev.timestamp_ms,
                        1,
                        order,
                        TimelineItem(
                            item_id=ev.id,
                            category="mouse",
                            label=ev.describe(),
                            start_ms=ev.timestamp_ms,
                            duration_ms=None,
                            editable=False,
                            is_live=False,
                            mouse_event=ev,
                        ),
                    )
                )
                order += 1

        entries.sort(key=lambda e: (e[0], e[1], e[2]))
        new_items = [e[3] for e in entries]
        new_total = max(1, snapshot.elapsed_ms)

        old_len = len(self._items)
        new_len = len(new_items)

        can_update_incrementally = (
            old_len > 0
            and new_len >= old_len
            and all(
                self._items[i].item_id == new_items[i].item_id
                for i in range(old_len)
            )
        )
        if not can_update_incrementally:
            self.set_items(new_items, total_duration_ms=new_total)
            return

        duration_changed = new_total != self._total_duration_ms
        self._total_duration_ms = new_total

        # Atualiza linhas já existentes que mudaram (ex.: duração de tecla segurada)
        for i in range(old_len):
            if self._items[i] != new_items[i]:
                self._items[i] = new_items[i]
                self.dataChanged.emit(
                    self.index(i, 2),
                    self.index(i, len(self.HEADERS) - 1),
                )

        # Anexa apenas as linhas novas sem destruir a seleção nem o scroll
        if new_len > old_len:
            self.beginInsertRows(QModelIndex(), old_len, new_len - 1)
            self._items.extend(new_items[old_len:])
            self.endInsertRows()

        if duration_changed and self._items:
            self.dataChanged.emit(
                self.index(0, 5),
                self.index(len(self._items) - 1, 5),
            )

        self._incremental_updates += 1

    def item_at(self, row: int) -> TimelineItem | None:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def find_row_by_id(self, item_id: str) -> int | None:
        for idx, item in enumerate(self._items):
            if item.item_id == item_id:
                return idx
        return None

    def rowCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def columnCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        if parent.isValid():
            return 0
        return len(self.HEADERS)

    def retranslate_ui(self) -> None:
        """Atualiza cabeçalhos e coluna Tipo sem resetar seleção ou scroll."""
        self.headerDataChanged.emit(
            Qt.Orientation.Horizontal, 0, len(self.HEADERS) - 1
        )
        if self._items:
            self.dataChanged.emit(
                self.index(0, 1),
                self.index(len(self._items) - 1, 1),
                [Qt.ItemDataRole.DisplayRole],
            )

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):
        if (
            orientation == Qt.Orientation.Horizontal
            and role == Qt.ItemDataRole.DisplayRole
            and 0 <= section < len(self.HEADERS)
        ):
            keys = (
                "timeline.col_index",
                "timeline.col_type",
                "timeline.col_event",
                "timeline.col_start",
                "timeline.col_duration",
                "timeline.col_bar",
            )
            return tr(keys[section])
        return None

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None

        item = self._items[index.row()]
        col = index.column()

        if role == ROLE_TIMELINE_ITEM:
            return item
        if role == ROLE_TOTAL_DURATION:
            return self._total_duration_ms

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return str(index.row() + 1)
            if col == 1:
                if item.category == "keyboard":
                    return tr("timeline.type_kb")
                if item.category == "wait":
                    return _tr_fallback(
                        tr("timeline.type_wait"),
                        "timeline.type_wait",
                        "Pausa",
                    )
                return tr("timeline.type_ms")
            if col == 2:
                return item.label
            if col == 3:
                return f"{item.start_ms} ms"
            if col == 4:
                if item.duration_ms is None:
                    return "—"
                return f"{item.duration_ms} ms"
            if col == 5:
                return ""

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (0, 1):
                return int(Qt.AlignmentFlag.AlignCenter)
            if col in (3, 4):
                return int(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        if role == Qt.ItemDataRole.ForegroundRole:
            t = get_tokens(self._theme)
            if item.is_live:
                return QColor(t["bar_live"])
            if item.category == "wait":
                return QColor(t["warning"])
            if item.category == "mouse":
                return QColor(t["text_muted"])
            return QColor(t["text"])

        if role == Qt.ItemDataRole.FontRole and item.is_live:
            f = QFont("Segoe UI", 9)
            f.setBold(True)
            return f

        if role == Qt.ItemDataRole.ToolTipRole:
            if item.category == "mouse":
                return tr("timeline.tooltip_mouse_ro")
            if item.is_live:
                return tr("timeline.tooltip_live")
            if item.category == "wait":
                end_ms = item.start_ms + (item.duration_ms or 0)
                return _tr_fallback(
                    tr("timeline.tooltip_wait", start=item.start_ms, end=end_ms),
                    "timeline.tooltip_wait",
                    "Duplo clique para editar pausa ({start} ms .. {end} ms)",
                    start=item.start_ms,
                    end=end_ms,
                )
            return tr(
                "timeline.tooltip_edit",
                start=item.start_ms,
                end=item.start_ms + (item.duration_ms or 0),
            )

        return None


class TimelineBarDelegate(QStyledItemDelegate):
    """Desenha mini barra proporcional [start_ms .. end_ms] para evidenciar teclas simultâneas."""

    def __init__(self, theme: ThemeName = "dark", parent=None) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)

    def set_theme(self, theme: ThemeName) -> None:
        self._theme = normalize_theme(theme)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        # Pinta seleção/fundo padrão da célula
        self.initStyleOption(option, index)
        style = option.widget.style() if option.widget else None
        if style is not None:
            style.drawPrimitive(
                QStyle.PrimitiveElement.PE_PanelItemViewItem,
                option,
                painter,
                option.widget,
            )

        item = index.data(ROLE_TIMELINE_ITEM)
        total_ms = int(index.data(ROLE_TOTAL_DURATION) or 1)
        if not isinstance(item, TimelineItem):
            return

        t = get_tokens(self._theme)
        rect = option.rect.adjusted(8, 7, -8, -7)
        if rect.width() <= 6 or rect.height() <= 2:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Trilha de fundo sutil
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t["border"]))
        track_h = max(4.0, min(8.0, float(rect.height())))
        track_y = rect.center().y() - (track_h / 2.0)
        painter.drawRoundedRect(
            QRectF(rect.left(), track_y, rect.width(), track_h), 3.0, 3.0
        )

        span = float(max(1, total_ms))
        start_ratio = max(0.0, min(1.0, item.start_ms / span))
        x = rect.left() + start_ratio * rect.width()

        if item.category == "keyboard":
            dur = float(item.duration_ms or 1)
            width_px = max(5.0, (dur / span) * rect.width())
            if x + width_px > rect.right():
                width_px = max(4.0, rect.right() - x)
            color = QColor(t["bar_live"] if item.is_live else t["bar_kb"])
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(x, track_y, width_px, track_h), 3.0, 3.0)
        elif item.category == "wait":
            dur = float(item.duration_ms or 1)
            width_px = max(6.0, (dur / span) * rect.width())
            if x + width_px > rect.right():
                width_px = max(4.0, rect.right() - x)
            warn_color = QColor(t["warning"])
            fill_color = QColor(warn_color)
            fill_color.setAlpha(64)
            painter.setPen(QPen(warn_color, 1.2, Qt.PenStyle.DashLine))
            painter.setBrush(fill_color)
            painter.drawRoundedRect(QRectF(x, track_y, width_px, track_h), 3.0, 3.0)
        else:
            # Evento pontual de mouse (marcador sutil somente leitura)
            painter.setBrush(QColor(t["bar_mouse"]))
            dot_w = 5.0
            cx = min(float(rect.right()) - dot_w, x)
            painter.drawRoundedRect(QRectF(cx, track_y, dot_w, track_h), 2.5, 2.5)

        painter.restore()
