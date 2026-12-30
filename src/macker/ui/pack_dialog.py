"""Diálogo de exportação e restauração segura de pacotes .mackerpack.zip."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from macker.core.i18n import tr
from macker.core.pack_exporter import (
    PACK_EXTENSION,
    PackManifest,
    PackSecurityError,
    RestoreResult,
    export_pack,
    inspect_pack,
    restore_pack,
)
from macker.native.win32_window import apply_titlebar_theme
from macker.ui.theme import ThemeName, get_tokens, is_dark_theme, normalize_theme


def _discover_macro_files(macros_dir: Path | None) -> list[Path]:
    if macros_dir is None or not macros_dir.is_dir():
        return []
    found: list[Path] = []
    for entry in sorted(macros_dir.rglob("*")):
        if not entry.is_file():
            continue
        lower = entry.name.lower()
        if lower.endswith(".macker.json") or lower.endswith(".macker"):
            found.append(entry)
    return found


def _format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    return f"{size_bytes / 1024.0:.1f} KB"


class PackDialog(QDialog):
    """Exporta e restaura pacotes .mackerpack.zip com validação SHA-256 e anti-zip-slip."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        macros_dir: Path | None = None,
        config_path: Path | None = None,
        library_meta_path: Path | None = None,
        theme: ThemeName = "dark",
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = normalize_theme(theme)
        self._macros_dir: Path | None = None if macros_dir is None else Path(macros_dir)
        self._config_path: Path | None = None if config_path is None else Path(config_path)
        self._library_meta_path: Path | None = (
            None if library_meta_path is None else Path(library_meta_path)
        )
        self._current_manifest: PackManifest | None = None
        self._last_error: str = ""

        self.setModal(True)
        self.setMinimumSize(620, 440)
        self._build_ui()
        self.set_theme(self._theme)
        self.retranslate_ui()
        self._populate_export_macros()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)

        self._tabs = QTabWidget()
        self._export_tab = self._build_export_tab()
        self._restore_tab = self._build_restore_tab()
        self._tabs.addTab(self._export_tab, "")
        self._tabs.addTab(self._restore_tab, "")
        root.addWidget(self._tabs, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self._close_btn = QPushButton()
        self._close_btn.clicked.connect(self.reject)
        footer.addWidget(self._close_btn)
        root.addLayout(footer)

    def _build_export_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(6)
        self._exp_macros_label = QLabel()
        header.addWidget(self._exp_macros_label, 1)
        self._exp_select_all_btn = QPushButton()
        self._exp_select_all_btn.clicked.connect(
            lambda: self._set_all_export_checked(True)
        )
        self._exp_select_none_btn = QPushButton()
        self._exp_select_none_btn.clicked.connect(
            lambda: self._set_all_export_checked(False)
        )
        header.addWidget(self._exp_select_all_btn)
        header.addWidget(self._exp_select_none_btn)
        layout.addLayout(header)

        self._exp_macros_list = QListWidget()
        layout.addWidget(self._exp_macros_list, 1)

        opts = QHBoxLayout()
        opts.setSpacing(12)
        self._exp_config_cb = QCheckBox()
        config_ok = self._config_path is not None and self._config_path.is_file()
        self._exp_config_cb.setEnabled(config_ok)
        self._exp_config_cb.setChecked(config_ok)

        self._exp_meta_cb = QCheckBox()
        meta_ok = (
            self._library_meta_path is not None and self._library_meta_path.is_file()
        )
        self._exp_meta_cb.setEnabled(meta_ok)
        self._exp_meta_cb.setChecked(meta_ok)

        opts.addWidget(self._exp_config_cb)
        opts.addWidget(self._exp_meta_cb)
        opts.addStretch(1)
        layout.addLayout(opts)

        dest_row = QHBoxLayout()
        dest_row.setSpacing(6)
        self._exp_dest_label = QLabel()
        self._exp_dest_edit = QLineEdit()
        self._exp_browse_btn = QPushButton()
        self._exp_browse_btn.clicked.connect(self._browse_export_target)
        dest_row.addWidget(self._exp_dest_label)
        dest_row.addWidget(self._exp_dest_edit, 1)
        dest_row.addWidget(self._exp_browse_btn)
        layout.addLayout(dest_row)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self._exp_status_label = QLabel()
        self._exp_status_label.setWordWrap(True)
        self._exp_btn = QPushButton()
        self._exp_btn.clicked.connect(self.export_current)
        action_row.addWidget(self._exp_status_label, 1)
        action_row.addWidget(self._exp_btn)
        layout.addLayout(action_row)

        return tab

    def _build_restore_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        src_row = QHBoxLayout()
        src_row.setSpacing(6)
        self._res_src_label = QLabel()
        self._res_src_edit = QLineEdit()
        self._res_browse_btn = QPushButton()
        self._res_browse_btn.clicked.connect(self._browse_restore_source)
        self._res_inspect_btn = QPushButton()
        self._res_inspect_btn.clicked.connect(self._inspect_from_input)
        src_row.addWidget(self._res_src_label)
        src_row.addWidget(self._res_src_edit, 1)
        src_row.addWidget(self._res_browse_btn)
        src_row.addWidget(self._res_inspect_btn)
        layout.addLayout(src_row)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        self._res_manifest_label = QLabel()
        self._res_manifest_label.setWordWrap(True)
        self._res_select_all_btn = QPushButton()
        self._res_select_all_btn.clicked.connect(
            lambda: self._set_all_restore_checked(True)
        )
        self._res_select_none_btn = QPushButton()
        self._res_select_none_btn.clicked.connect(
            lambda: self._set_all_restore_checked(False)
        )
        meta_row.addWidget(self._res_manifest_label, 1)
        meta_row.addWidget(self._res_select_all_btn)
        meta_row.addWidget(self._res_select_none_btn)
        layout.addLayout(meta_row)

        self._res_table = QTableWidget(0, 4)
        self._res_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._res_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._res_table.verticalHeader().setVisible(False)
        header = self._res_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self._res_table, 1)

        self._res_overwrite_cb = QCheckBox()
        self._res_overwrite_cb.setChecked(False)
        layout.addWidget(self._res_overwrite_cb)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self._res_status_label = QLabel()
        self._res_status_label.setWordWrap(True)
        self._res_btn = QPushButton()
        self._res_btn.setEnabled(False)
        self._res_btn.clicked.connect(self.restore_current)
        action_row.addWidget(self._res_status_label, 1)
        action_row.addWidget(self._res_btn)
        layout.addLayout(action_row)

        return tab

    # ------------------------------------------------------------------
    # Populate & selection helpers
    # ------------------------------------------------------------------

    def _populate_export_macros(self) -> None:
        self._exp_macros_list.clear()
        macros_root = self._macros_dir.resolve() if self._macros_dir is not None else None
        for path in _discover_macro_files(self._macros_dir):
            resolved = path.resolve()
            if macros_root is not None and resolved.is_relative_to(macros_root):
                label = resolved.relative_to(macros_root).as_posix()
            else:
                label = path.name
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self._exp_macros_list.addItem(item)

    def _set_all_export_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for row in range(self._exp_macros_list.count()):
            item = self._exp_macros_list.item(row)
            if item is not None:
                item.setCheckState(state)

    def _set_all_restore_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for row in range(self._res_table.rowCount()):
            item = self._res_table.item(row, 0)
            if item is not None:
                item.setCheckState(state)

    def _browse_export_target(self) -> None:
        filter_str = f"Macker Pack (*{PACK_EXTENSION});;Zip (*.zip)"
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            tr("pack.export_browse_title"),
            self._exp_dest_edit.text().strip() or f"backup{PACK_EXTENSION}",
            filter_str,
        )
        if not chosen:
            return
        if not chosen.lower().endswith(".zip"):
            chosen = f"{chosen}{PACK_EXTENSION}"
        self._exp_dest_edit.setText(chosen)

    def _browse_restore_source(self) -> None:
        filter_str = f"Macker Pack (*{PACK_EXTENSION});;Zip (*.zip)"
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            tr("pack.restore_browse_title"),
            self._res_src_edit.text().strip(),
            filter_str,
        )
        if not chosen:
            return
        self._res_src_edit.setText(chosen)
        self.inspect_path(Path(chosen))

    def _inspect_from_input(self) -> None:
        raw = self._res_src_edit.text().strip()
        if not raw:
            self._set_restore_status(tr("pack.err_missing_source"), is_error=True)
            return
        self.inspect_path(Path(raw))

    def _set_export_status(self, message: str, *, is_error: bool) -> None:
        t = get_tokens(self._theme)
        color = t["danger"] if is_error else t["success"]
        self._exp_status_label.setStyleSheet(f"color: {color}; font-size: 11px;")
        self._exp_status_label.setText(message)
        self._last_error = message if is_error else ""

    def _set_restore_status(self, message: str, *, is_error: bool) -> None:
        t = get_tokens(self._theme)
        color = t["danger"] if is_error else t["success"]
        self._res_status_label.setStyleSheet(f"color: {color}; font-size: 11px;")
        self._res_status_label.setText(message)
        self._last_error = message if is_error else ""

    # ------------------------------------------------------------------
    # Public non-blocking testable helpers
    # ------------------------------------------------------------------

    @property
    def last_error(self) -> str:
        return self._last_error

    def export_current(self) -> PackManifest | None:
        target_raw = self._exp_dest_edit.text().strip()
        if not target_raw:
            self._set_export_status(tr("pack.err_missing_target"), is_error=True)
            return None

        macro_files: list[Path] = []
        for row in range(self._exp_macros_list.count()):
            item = self._exp_macros_list.item(row)
            if item is not None and item.checkState() == Qt.CheckState.Checked:
                macro_files.append(Path(str(item.data(Qt.ItemDataRole.UserRole))))

        config_path = (
            self._config_path
            if self._exp_config_cb.isEnabled() and self._exp_config_cb.isChecked()
            else None
        )
        meta_path = (
            self._library_meta_path
            if self._exp_meta_cb.isEnabled() and self._exp_meta_cb.isChecked()
            else None
        )

        target_path = Path(target_raw)
        try:
            manifest = export_pack(
                target_path,
                macro_files=macro_files,
                macros_root=self._macros_dir,
                config_path=config_path,
                library_meta_path=meta_path,
            )
        except (OSError, ValueError, PackSecurityError) as exc:
            self._set_export_status(tr("pack.export_error", error=str(exc)), is_error=True)
            return None

        self._set_export_status(
            tr("pack.export_ok", count=len(manifest.entries), path=target_path.name),
            is_error=False,
        )
        return manifest

    def inspect_path(self, zip_path: Path) -> PackManifest | None:
        path = Path(zip_path)
        self._res_src_edit.setText(str(path))
        self._res_table.setRowCount(0)
        self._current_manifest = None
        self._res_btn.setEnabled(False)

        try:
            manifest = inspect_pack(path)
        except PackSecurityError as exc:
            self._res_manifest_label.setText("")
            self._set_restore_status(
                tr("pack.security_error", error=str(exc)), is_error=True
            )
            return None
        except (OSError, ValueError) as exc:
            self._res_manifest_label.setText("")
            self._set_restore_status(
                tr("pack.inspect_error", error=str(exc)), is_error=True
            )
            return None

        self._current_manifest = manifest
        self._res_manifest_label.setText(
            tr(
                "pack.manifest_summary",
                version=manifest.app_version,
                created=manifest.created_at,
                count=len(manifest.entries),
            )
        )
        self._res_table.setRowCount(len(manifest.entries))
        for row, entry in enumerate(manifest.entries):
            name_item = QTableWidgetItem(entry.arcname)
            name_item.setFlags(name_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            name_item.setCheckState(Qt.CheckState.Checked)
            name_item.setData(Qt.ItemDataRole.UserRole, entry.arcname)

            kind_item = QTableWidgetItem(entry.kind)
            size_item = QTableWidgetItem(_format_size(entry.size_bytes))
            size_item.setTextAlignment(
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            )
            sha_item = QTableWidgetItem(f"{entry.sha256[:12]}…")
            sha_item.setToolTip(entry.sha256)

            self._res_table.setItem(row, 0, name_item)
            self._res_table.setItem(row, 1, kind_item)
            self._res_table.setItem(row, 2, size_item)
            self._res_table.setItem(row, 3, sha_item)

        self._res_btn.setEnabled(bool(manifest.entries))
        self._set_restore_status(
            tr("pack.inspect_ok", count=len(manifest.entries)), is_error=False
        )
        return manifest

    def restore_current(self) -> RestoreResult | None:
        src_raw = self._res_src_edit.text().strip()
        if not src_raw:
            self._set_restore_status(tr("pack.err_missing_source"), is_error=True)
            return None
        if self._macros_dir is None:
            self._set_restore_status(tr("pack.err_missing_macros_dir"), is_error=True)
            return None
        if self._current_manifest is None:
            if self.inspect_path(Path(src_raw)) is None:
                return None

        selected: set[str] = set()
        for row in range(self._res_table.rowCount()):
            item = self._res_table.item(row, 0)
            if item is not None and item.checkState() == Qt.CheckState.Checked:
                selected.add(str(item.data(Qt.ItemDataRole.UserRole)))

        if not selected:
            self._set_restore_status(tr("pack.err_nothing_selected"), is_error=True)
            return None

        try:
            result = restore_pack(
                Path(src_raw),
                macros_dir=self._macros_dir,
                config_path=self._config_path,
                library_meta_path=self._library_meta_path,
                selected_arcnames=selected,
                overwrite=self._res_overwrite_cb.isChecked(),
            )
        except PackSecurityError as exc:
            self._set_restore_status(
                tr("pack.security_error", error=str(exc)), is_error=True
            )
            return None
        except (OSError, ValueError) as exc:
            self._set_restore_status(
                tr("pack.restore_error", error=str(exc)), is_error=True
            )
            return None

        self._set_restore_status(
            tr(
                "pack.restore_ok",
                restored=len(result.restored_files),
                skipped=len(result.skipped_files),
            ),
            is_error=False,
        )
        return result

    def set_theme(self, theme: str) -> None:
        self._theme = normalize_theme(theme)
        t = get_tokens(self._theme)
        self._exp_macros_label.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        self._res_manifest_label.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        apply_titlebar_theme(int(self.winId()), dark=is_dark_theme(self._theme))

    def apply_theme(self, theme: str) -> None:
        self.set_theme(theme)

    def retranslate_ui(self) -> None:
        self.setWindowTitle(tr("pack.title"))
        self._tabs.setTabText(0, tr("pack.tab_export"))
        self._tabs.setTabText(1, tr("pack.tab_restore"))
        self._close_btn.setText(tr("common.close"))

        self._exp_macros_label.setText(tr("pack.export_macros_label"))
        self._exp_select_all_btn.setText(tr("pack.select_all"))
        self._exp_select_none_btn.setText(tr("pack.select_none"))
        self._exp_config_cb.setText(tr("pack.include_config"))
        self._exp_meta_cb.setText(tr("pack.include_library_meta"))
        self._exp_dest_label.setText(tr("pack.target_label"))
        self._exp_dest_edit.setPlaceholderText(tr("pack.target_placeholder"))
        self._exp_browse_btn.setText(tr("pack.browse"))
        self._exp_btn.setText(tr("pack.export_btn"))

        self._res_src_label.setText(tr("pack.source_label"))
        self._res_src_edit.setPlaceholderText(tr("pack.source_placeholder"))
        self._res_browse_btn.setText(tr("pack.browse"))
        self._res_inspect_btn.setText(tr("pack.inspect_btn"))
        self._res_select_all_btn.setText(tr("pack.select_all"))
        self._res_select_none_btn.setText(tr("pack.select_none"))
        self._res_table.setHorizontalHeaderLabels(
            [
                tr("pack.col_name"),
                tr("pack.col_kind"),
                tr("pack.col_size"),
                tr("pack.col_sha256"),
            ]
        )
        self._res_overwrite_cb.setText(tr("pack.overwrite_existing"))
        self._res_btn.setText(tr("pack.restore_btn"))
