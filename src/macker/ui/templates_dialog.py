"""Diálogo da galeria offline de templates práticos de macro."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from macker.core.i18n import tr
from macker.core.templates import TemplateSpec, build_template_document, list_templates
from macker.models.events import MacroDocument
from macker.native.win32_window import apply_titlebar_theme
from macker.ui.theme import ThemeName, get_tokens, is_dark_theme, normalize_theme

_CATEGORIES: tuple[str, ...] = ("all", "mouse", "productivity", "gaming", "automation")


def _template_title(template_id: str) -> str:
    if template_id == "double_click_burst":
        return tr("template.double_click_burst.title")
    if template_id == "copy_paste_cycle":
        return tr("template.copy_paste_cycle.title")
    if template_id == "form_tab_sequence":
        return tr("template.form_tab_sequence.title")
    if template_id == "scroll_reader":
        return tr("template.scroll_reader.title")
    if template_id == "hold_and_release":
        return tr("template.hold_and_release.title")
    if template_id == "timed_wait_loop":
        return tr("template.timed_wait_loop.title")
    if template_id == "hotkey_chord_starter":
        return tr("template.hotkey_chord_starter.title")
    return template_id


def _template_desc(template_id: str) -> str:
    if template_id == "double_click_burst":
        return tr("template.double_click_burst.desc")
    if template_id == "copy_paste_cycle":
        return tr("template.copy_paste_cycle.desc")
    if template_id == "form_tab_sequence":
        return tr("template.form_tab_sequence.desc")
    if template_id == "scroll_reader":
        return tr("template.scroll_reader.desc")
    if template_id == "hold_and_release":
        return tr("template.hold_and_release.desc")
    if template_id == "timed_wait_loop":
        return tr("template.timed_wait_loop.desc")
    if template_id == "hotkey_chord_starter":
        return tr("template.hotkey_chord_starter.desc")
    return ""


def _category_label(category: str) -> str:
    if category == "all":
        return tr("templates.cat_all")
    if category == "mouse":
        return tr("templates.cat_mouse")
    if category == "productivity":
        return tr("templates.cat_productivity")
    if category == "gaming":
        return tr("templates.cat_gaming")
    if category == "automation":
        return tr("templates.cat_automation")
    return category


def _count_events(doc: MacroDocument) -> int:
    return (
        len(doc.keyboard_actions)
        + len(doc.mouse_events)
        + len(doc.wait_actions)
        + len(doc.text_actions)
        + len(doc.pixel_wait_actions)
        + len(doc.call_macro_actions)
    )


class TemplatesDialog(QDialog):
    """Lista templates offline filtráveis por categoria com preview de resumo e notas."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        theme: ThemeName = "dark",
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._templates: tuple[TemplateSpec, ...] = list_templates()
        self._selected_doc: MacroDocument | None = None

        self.setModal(True)
        self.setMinimumSize(620, 400)
        self._build_ui()
        self.set_theme(self._theme)
        self.retranslate_ui()
        self._populate_list()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self._filter_label = QLabel()
        self._category_combo = QComboBox()
        for cat in _CATEGORIES:
            self._category_combo.addItem("", cat)
        self._category_combo.currentIndexChanged.connect(self._populate_list)
        filter_row.addWidget(self._filter_label)
        filter_row.addWidget(self._category_combo)
        filter_row.addStretch(1)
        root.addLayout(filter_row)

        content = QHBoxLayout()
        content.setSpacing(12)

        self._list = QListWidget()
        self._list.setMinimumWidth(220)
        self._list.currentItemChanged.connect(self._on_current_changed)
        self._list.itemDoubleClicked.connect(lambda _item: self._use_selected())
        content.addWidget(self._list, 2)

        preview_card = QFrame()
        preview_card.setObjectName("card")
        p_layout = QVBoxLayout(preview_card)
        p_layout.setContentsMargins(12, 12, 12, 12)
        p_layout.setSpacing(8)

        self._preview_title = QLabel()
        self._preview_title.setWordWrap(True)
        p_layout.addWidget(self._preview_title)

        self._preview_category = QLabel()
        p_layout.addWidget(self._preview_category)

        self._preview_desc = QLabel()
        self._preview_desc.setWordWrap(True)
        p_layout.addWidget(self._preview_desc)

        self._preview_summary = QLabel()
        self._preview_summary.setWordWrap(True)
        p_layout.addWidget(self._preview_summary)

        self._notes_label = QLabel()
        p_layout.addWidget(self._notes_label)

        self._preview_notes = QPlainTextEdit()
        self._preview_notes.setReadOnly(True)
        p_layout.addWidget(self._preview_notes, 1)

        content.addWidget(preview_card, 3)
        root.addLayout(content, 1)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        self._cancel_btn = QPushButton()
        self._cancel_btn.clicked.connect(self._on_cancel)
        self._use_btn = QPushButton()
        self._use_btn.setDefault(True)
        self._use_btn.clicked.connect(self._use_selected)
        btns.addWidget(self._cancel_btn)
        btns.addWidget(self._use_btn)
        root.addLayout(btns)

    def _populate_list(self) -> None:
        current_id = self._current_template_id()
        category = str(self._category_combo.currentData() or "all")

        with QSignalBlocker(self._list):
            self._list.clear()
            selected_row = -1
            for spec in self._templates:
                if category != "all" and spec.category != category:
                    continue
                item = QListWidgetItem(_template_title(spec.id))
                item.setData(Qt.ItemDataRole.UserRole, spec.id)
                self._list.addItem(item)
                if spec.id == current_id:
                    selected_row = self._list.count() - 1
            if self._list.count() > 0:
                self._list.setCurrentRow(selected_row if selected_row >= 0 else 0)

        self._refresh_preview()

    def _current_template_id(self) -> str | None:
        item = self._list.currentItem()
        if item is None:
            return None
        tid = item.data(Qt.ItemDataRole.UserRole)
        return str(tid) if tid else None

    def _on_current_changed(self, _current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        tid = self._current_template_id()
        if tid is None:
            self._preview_title.setText("—")
            self._preview_category.setText("")
            self._preview_desc.setText("")
            self._preview_summary.setText("")
            self._preview_notes.setPlainText("")
            self._use_btn.setEnabled(False)
            return

        spec = next((s for s in self._templates if s.id == tid), None)
        if spec is None:
            self._use_btn.setEnabled(False)
            return

        doc = build_template_document(tid)
        self._preview_title.setText(_template_title(spec.id))
        self._preview_category.setText(_category_label(spec.category))
        self._preview_desc.setText(_template_desc(spec.id))
        self._preview_summary.setText(
            tr(
                "templates.summary_fmt",
                events=_count_events(doc),
                markers=len(doc.markers),
                sub_loops=len(doc.sub_loops),
                duration_ms=doc.total_duration_ms,
            )
        )
        self._preview_notes.setPlainText(doc.notes)
        self._use_btn.setEnabled(True)

    def _use_selected(self) -> None:
        tid = self._current_template_id()
        if tid is None:
            return
        self._selected_doc = build_template_document(tid)
        self.accept()

    def _on_cancel(self) -> None:
        self._selected_doc = None
        self.reject()

    def selected_document(self) -> MacroDocument | None:
        """Retorna o MacroDocument construído ao aceitar o diálogo, ou None."""
        return self._selected_doc

    def set_theme(self, theme: str) -> None:
        self._theme = normalize_theme(theme)
        t = get_tokens(self._theme)
        self._preview_title.setStyleSheet(
            f"color: {t['text']}; font-size: 14px; font-weight: 700;"
        )
        self._preview_category.setStyleSheet(
            f"color: {t['accent']}; font-size: 11px; font-weight: 600;"
        )
        self._preview_desc.setStyleSheet(f"color: {t['text_muted']}; font-size: 12px;")
        self._preview_summary.setStyleSheet(f"color: {t['text']}; font-size: 11px;")
        self._notes_label.setStyleSheet(
            f"color: {t['text_muted']}; font-size: 11px; font-weight: 600;"
        )
        apply_titlebar_theme(int(self.winId()), dark=is_dark_theme(self._theme))

    def apply_theme(self, theme: str) -> None:
        self.set_theme(theme)

    def retranslate_ui(self) -> None:
        self.setWindowTitle(tr("templates.title"))
        self._filter_label.setText(tr("templates.filter_category"))
        with QSignalBlocker(self._category_combo):
            for idx, cat in enumerate(_CATEGORIES):
                self._category_combo.setItemText(idx, _category_label(cat))
        self._notes_label.setText(tr("templates.notes_label"))
        self._use_btn.setText(tr("templates.use_btn"))
        self._cancel_btn.setText(tr("common.cancel"))
        self._populate_list()
