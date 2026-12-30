"""Diálogo para inspecionar e restaurar cópias versionadas de backup."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from macker.core.backup_manager import BackupEntry, list_backups, restore_backup
from macker.core.i18n import tr
from macker.models.events import MacroDocument
from macker.native.win32_window import apply_titlebar_theme
from macker.ui.theme import ThemeName, get_tokens, is_dark_theme, normalize_theme


def _format_timestamp(iso_str: str, fallback: str) -> str:
    cleaned = iso_str.strip()
    if len(cleaned) >= 19 and "T" in cleaned:
        date_part, rest = cleaned.split("T", 1)
        time_part = rest[:8]
        return f"{date_part} {time_part} UTC"
    return cleaned or fallback


class BackupRestoreDialog(QDialog):
    """Lista backups ordenados do mais recente ao mais antigo para restauração segura."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        entries: Sequence[BackupEntry] | None = None,
        source_path: Path | None = None,
        backups_dir: Path | None = None,
        theme: ThemeName = "dark",
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._backups_dir: Path | None = None if backups_dir is None else Path(backups_dir)
        self._source_path: Path | None = None if source_path is None else Path(source_path)

        if entries is None:
            if self._source_path is not None:
                loaded: Sequence[BackupEntry] = list_backups(
                    self._source_path, backups_dir=self._backups_dir
                )
            else:
                loaded = ()
        else:
            loaded = entries

        self._entries: list[BackupEntry] = sorted(
            loaded, key=lambda e: e.created_iso, reverse=True
        )
        self._chosen_entry: BackupEntry | None = None
        self._restored_doc: MacroDocument | None = None

        self.setModal(True)
        self.setMinimumSize(520, 340)
        self._build_ui()
        self.set_theme(self._theme)
        self.retranslate_ui()
        self._populate_table()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(10)

        self._subtitle = QLabel()
        self._subtitle.setWordWrap(True)
        root.addWidget(self._subtitle)

        self._table = QTableWidget(0, 3)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._table.itemSelectionChanged.connect(self._update_buttons)
        self._table.cellDoubleClicked.connect(lambda _r, _c: self._on_restore_clicked())
        root.addWidget(self._table, 1)

        self._empty_label = QLabel()
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setVisible(False)
        root.addWidget(self._empty_label)

        self._error_label = QLabel()
        self._error_label.setWordWrap(True)
        self._error_label.setVisible(False)
        root.addWidget(self._error_label)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        self._cancel_btn = QPushButton()
        self._cancel_btn.clicked.connect(self._on_cancel)
        self._restore_btn = QPushButton()
        self._restore_btn.setDefault(True)
        self._restore_btn.clicked.connect(self._on_restore_clicked)
        btns.addWidget(self._cancel_btn)
        btns.addWidget(self._restore_btn)
        root.addLayout(btns)

    def _populate_table(self) -> None:
        self._table.setRowCount(len(self._entries))
        for row, entry in enumerate(self._entries):
            ts_item = QTableWidgetItem(_format_timestamp(entry.created_iso, entry.path.name))
            ts_item.setToolTip(str(entry.path))
            size_kb = entry.size_bytes / 1024.0
            size_item = QTableWidgetItem(f"{size_kb:.1f} KB")
            size_item.setTextAlignment(
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            )
            events_item = QTableWidgetItem(str(entry.event_count))
            events_item.setTextAlignment(
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            )
            self._table.setItem(row, 0, ts_item)
            self._table.setItem(row, 1, size_item)
            self._table.setItem(row, 2, events_item)

        has_entries = bool(self._entries)
        self._table.setVisible(has_entries)
        self._empty_label.setVisible(not has_entries)
        if has_entries:
            self._table.selectRow(0)
        self._update_buttons()

    def _update_buttons(self) -> None:
        self._restore_btn.setEnabled(self._current_entry() is not None)

    def _current_entry(self) -> BackupEntry | None:
        row = self._table.currentRow()
        if 0 <= row < len(self._entries):
            return self._entries[row]
        return None

    def restore_selected(self) -> MacroDocument | None:
        """Carrega o backup selecionado sem bloquear com QMessageBox; retorna MacroDocument ou None."""
        entry = self._current_entry()
        if entry is None:
            return None
        try:
            doc = restore_backup(entry.path, backups_dir=self._backups_dir)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self._error_label.setText(tr("backup.restore_error", error=str(exc)))
            self._error_label.setVisible(True)
            return None
        self._error_label.setVisible(False)
        self._chosen_entry = entry
        self._restored_doc = doc
        return doc

    def _on_restore_clicked(self) -> None:
        if self.restore_selected() is not None:
            self.accept()

    def _on_cancel(self) -> None:
        self._chosen_entry = None
        self._restored_doc = None
        self.reject()

    def selected_entry(self) -> BackupEntry | None:
        """Retorna a entrada escolhida (ou atualmente selecionada no diálogo)."""
        if self._chosen_entry is not None:
            return self._chosen_entry
        return self._current_entry()

    def restored_document(self) -> MacroDocument | None:
        """Retorna o MacroDocument restaurado ou None."""
        return self._restored_doc

    def set_theme(self, theme: str) -> None:
        self._theme = normalize_theme(theme)
        t = get_tokens(self._theme)
        self._subtitle.setStyleSheet(f"color: {t['text_muted']}; font-size: 12px;")
        self._empty_label.setStyleSheet(f"color: {t['text_muted']}; padding: 24px;")
        self._error_label.setStyleSheet(f"color: {t['danger']}; font-size: 11px;")
        apply_titlebar_theme(int(self.winId()), dark=is_dark_theme(self._theme))

    def apply_theme(self, theme: str) -> None:
        self.set_theme(theme)

    def retranslate_ui(self) -> None:
        self.setWindowTitle(tr("backup.title"))
        self._subtitle.setText(tr("backup.subtitle"))
        self._table.setHorizontalHeaderLabels(
            [
                tr("backup.col_timestamp"),
                tr("backup.col_size"),
                tr("backup.col_events"),
            ]
        )
        self._empty_label.setText(tr("backup.empty"))
        self._restore_btn.setText(tr("backup.restore_btn"))
        self._cancel_btn.setText(tr("common.cancel"))
