"""Paleta de Comandos modal (Ctrl+K) e CommandRegistry extensível (v3.3.0 - 3.5)."""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from macker.core.i18n import tr
from macker.ui.theme import ThemeName, get_tokens, make_icon


def _fold_text(value: str) -> str:
    """Normaliza string para busca case-insensitive e tolerante a acentos."""
    decomposed = unicodedata.normalize("NFKD", value or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.casefold().strip()


def _fuzzy_score(query: str, text: str) -> int:
    """Retorna score > 0 se query for subsequência ordenada de text."""
    qi = 0
    qlen = len(query)
    if qlen == 0:
        return 0
    streak = 0
    score = 0
    for ch in text:
        if ch == query[qi]:
            streak += 1
            score += 2 + streak
            qi += 1
            if qi >= qlen:
                return score
        else:
            streak = 0
    return 0


@dataclass(frozen=True, slots=True)
class CommandItem:
    """Item executável da Paleta de Comandos (Ctrl+K)."""

    id: str
    title: str
    action: Callable[[], None]
    subtitle: str = ""
    category: str = ""
    keywords: tuple[str, ...] = ()
    icon_name: str = "command"
    shortcut_hint: str = ""
    badge: str = ""
    enabled: bool = True
    priority: int = 0


CommandProvider = Callable[[], Sequence[CommandItem]]


class CommandRegistry:
    """Registro extensível de provedores de comandos para a Paleta Ctrl+K."""

    def __init__(self) -> None:
        self._providers: dict[str, CommandProvider] = {}

    def register_provider(self, provider_id: str, provider: CommandProvider) -> None:
        self._providers[str(provider_id)] = provider

    def unregister_provider(self, provider_id: str) -> None:
        self._providers.pop(str(provider_id), None)

    def collect(self) -> list[CommandItem]:
        collected: list[CommandItem] = []
        for provider in self._providers.values():
            collected.extend(provider())
        return collected

    def search(
        self, query: str, items: Sequence[CommandItem] | None = None
    ) -> list[CommandItem]:
        pool = list(items) if items is not None else self.collect()
        q = _fold_text(query)
        if not q:
            return sorted(
                pool,
                key=lambda it: (
                    not it.enabled,
                    -int(it.priority),
                    _fold_text(it.title),
                    _fold_text(it.id),
                ),
            )

        scored: list[tuple[tuple[int, int, int, str], CommandItem]] = []
        for item in pool:
            title_f = _fold_text(item.title)
            sub_f = _fold_text(item.subtitle)
            cat_f = _fold_text(item.category)
            kw_f = " ".join(_fold_text(k) for k in item.keywords)
            meta_f = " ".join(part for part in (cat_f, sub_f, kw_f) if part)

            base_score = 0
            if title_f == q:
                base_score = 1000
            elif title_f.startswith(q):
                base_score = 800 - min(len(title_f) - len(q), 80)
            elif q in title_f:
                pos = title_f.index(q)
                base_score = 620 - min(pos * 2, 100)
            elif q in meta_f:
                pos = meta_f.index(q)
                base_score = 420 - min(pos, 100)
            else:
                fz = _fuzzy_score(q, title_f)
                if fz <= 0 and meta_f:
                    fz = _fuzzy_score(q, meta_f) // 2
                if fz > 0:
                    base_score = 150 + min(fz, 120)

            if base_score <= 0:
                continue

            total = base_score + int(item.priority) * 5
            scored.append(
                (
                    (
                        0 if item.enabled else 1,
                        -total,
                        -int(item.priority),
                        title_f,
                    ),
                    item,
                )
            )

        scored.sort(key=lambda pair: pair[0])
        return [item for _key, item in scored]


class CommandPaletteDialog(QDialog):
    """Paleta de Comandos modal (nunca Qt.WindowType.Popup — compatível com offscreen)."""

    def __init__(
        self,
        registry: CommandRegistry,
        *,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._registry = registry
        self._theme: ThemeName = theme
        self._all_items: list[CommandItem] = self._registry.collect()
        self._filtered: list[CommandItem] = []
        self._selected_command: CommandItem | None = None

        self.setModal(True)
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
        )
        self.setWindowTitle(tr("palette.title"))
        self.setMinimumWidth(460)
        self.resize(560, 390)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._frame = QFrame()
        self._frame.setObjectName("commandPaletteFrame")
        lay = QVBoxLayout(self._frame)
        lay.setContentsMargins(12, 12, 12, 10)
        lay.setSpacing(8)
        outer.addWidget(self._frame)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self._search_icon = QLabel()
        self._search_edit = QLineEdit()
        self._search_edit.setObjectName("paletteSearchInput")
        self._search_edit.setPlaceholderText(tr("palette.placeholder"))
        self._search_edit.textChanged.connect(self._refresh_list)
        self._search_edit.installEventFilter(self)
        search_row.addWidget(self._search_icon)
        search_row.addWidget(self._search_edit, 1)
        lay.addLayout(search_row)

        self._list = QListWidget()
        self._list.setObjectName("paletteList")
        self._list.setIconSize(QSize(16, 16))
        self._list.setUniformItemSizes(False)
        self._list.itemClicked.connect(self._on_item_activated)
        self._list.itemDoubleClicked.connect(self._on_item_activated)
        lay.addWidget(self._list, 1)

        self._empty_label = QLabel(tr("palette.empty"))
        self._empty_label.setObjectName("paletteEmptyLabel")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setVisible(False)
        lay.addWidget(self._empty_label)

        self._footer_hint = QLabel(tr("palette.footer"))
        self._footer_hint.setObjectName("paletteFooterHint")
        self._footer_hint.setAlignment(Qt.AlignmentFlag.AlignRight)
        lay.addWidget(self._footer_hint)

        self._apply_icons()
        self._refresh_list("")
        self._center_on_parent()
        self._search_edit.setFocus(Qt.FocusReason.PopupFocusReason)

    @property
    def selected_command(self) -> CommandItem | None:
        return self._selected_command

    def _apply_icons(self) -> None:
        t = get_tokens(self._theme)
        self._search_icon.setPixmap(
            make_icon("search", t["text_muted"], 16).pixmap(16, 16)
        )

    def _center_on_parent(self) -> None:
        parent = self.parentWidget()
        if parent is not None and parent.isVisible():
            geo = parent.geometry()
            x = geo.center().x() - self.width() // 2
            y = geo.top() + max(40, int(geo.height() * 0.14))
            self.move(x, y)
            return
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            x = geo.center().x() - self.width() // 2
            y = geo.top() + max(40, int(geo.height() * 0.18))
            self.move(x, y)

    def _format_row_text(self, item: CommandItem) -> str:
        parts: list[str] = []
        if item.badge:
            parts.append(item.badge)
        parts.append(item.title)
        line = " ".join(parts)
        meta: list[str] = []
        if item.category:
            meta.append(item.category)
        if item.subtitle:
            meta.append(item.subtitle)
        if item.shortcut_hint:
            meta.append(item.shortcut_hint)
        if meta:
            return f"{line}\n{'  •  '.join(meta)}"
        return line

    def _refresh_list(self, query: str) -> None:
        t = get_tokens(self._theme)
        self._filtered = self._registry.search(query, self._all_items)
        self._list.clear()
        first_enabled = -1
        for idx, item in enumerate(self._filtered):
            lw_item = QListWidgetItem(self._format_row_text(item))
            color = t["text"] if item.enabled else t["text_disabled"]
            lw_item.setIcon(make_icon(item.icon_name, color, 16))
            lw_item.setData(Qt.ItemDataRole.UserRole, idx)
            if not item.enabled:
                lw_item.setFlags(lw_item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            elif first_enabled < 0:
                first_enabled = idx
            self._list.addItem(lw_item)

        has_items = len(self._filtered) > 0
        self._list.setVisible(has_items)
        self._empty_label.setVisible(not has_items)
        if first_enabled >= 0:
            self._list.setCurrentRow(first_enabled)

    def _move_selection(self, step: int) -> None:
        count = self._list.count()
        if count <= 0:
            return
        cur = self._list.currentRow()
        if cur < 0:
            cur = -1 if step > 0 else count
        for _ in range(count):
            cur = (cur + step) % count
            lw_item = self._list.item(cur)
            if lw_item is not None and (lw_item.flags() & Qt.ItemFlag.ItemIsEnabled):
                self._list.setCurrentRow(cur)
                self._list.scrollToItem(lw_item)
                return

    def _confirm_current(self) -> None:
        row = self._list.currentRow()
        if row < 0 or row >= len(self._filtered):
            return
        cmd = self._filtered[row]
        if not cmd.enabled:
            return
        self._selected_command = cmd
        self.accept()

    def _on_item_activated(self, lw_item: QListWidgetItem) -> None:
        idx = lw_item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(idx, int) or idx < 0 or idx >= len(self._filtered):
            return
        cmd = self._filtered[idx]
        if not cmd.enabled:
            return
        self._selected_command = cmd
        self.accept()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self._search_edit and event.type() == QEvent.Type.KeyPress:
            key_ev = event
            if isinstance(key_ev, QKeyEvent):
                if key_ev.key() == Qt.Key.Key_Down:
                    self._move_selection(1)
                    return True
                if key_ev.key() == Qt.Key.Key_Up:
                    self._move_selection(-1)
                    return True
                if key_ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self._confirm_current()
                    return True
                if key_ev.key() == Qt.Key.Key_Escape:
                    self.reject()
                    return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._confirm_current()
            return
        if event.key() == Qt.Key.Key_Down:
            self._move_selection(1)
            return
        if event.key() == Qt.Key.Key_Up:
            self._move_selection(-1)
            return
        super().keyPressEvent(event)
