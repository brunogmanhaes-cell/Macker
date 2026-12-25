"""Diálogo modal de atualização verificada via SHA-256 (stdlib pura no core)."""

from __future__ import annotations

import os
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from macker.core.updater import (
    ReleaseAsset,
    UpdateCheckResult,
    UpdateService,
    validate_https_url,
)
from macker.ui.theme import ThemeName, get_tokens


class _DownloadBridge(QObject):
    progress = Signal(int, int)
    succeeded = Signal(str)
    failed = Signal(str)


class UpdateDialog(QDialog):
    """Apresenta nova versão disponível e baixa/verifica SHA-256 antes de instalar."""

    def __init__(
        self,
        result: UpdateCheckResult,
        update_service: UpdateService,
        *,
        on_install_verified: Callable[[Path], None] | None = None,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._result = result
        self._service = update_service
        self._on_install_verified = on_install_verified
        self._theme: ThemeName = theme
        self._cancel_event = threading.Event()
        self._downloading = False
        self._verified_path: Path | None = None
        self._bridge = _DownloadBridge(self)
        self._bridge.progress.connect(self._on_progress)
        self._bridge.succeeded.connect(self._on_download_ok)
        self._bridge.failed.connect(self._on_download_failed)

        self.setWindowTitle("Atualização disponível — Macker")
        self.setModal(True)
        self.setMinimumWidth(460)
        self.resize(520, 380)

        t = get_tokens(theme)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        title = QLabel(
            f"Nova versão disponível: v{result.current_version} → v{result.latest_version}"
        )
        title.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {t['text']};")
        layout.addWidget(title)

        mode_hint = {
            "installed": "Modo Instalado: o instalador será baixado e verificado por SHA-256 antes da instalação.",
            "portable": "Modo Portátil: baixe o ZIP verificado (ou abra a Release) e extraia preservando macros/ e data/.",
            "dev": "Modo Desenvolvimento: abra a página da Release no GitHub para ver os detalhes.",
        }[result.runtime_mode]
        subtitle = QLabel(mode_hint)
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet(f"color: {t['text_muted']}; font-size: 12px;")
        layout.addWidget(subtitle)

        notes_lbl = QLabel("Notas da versão:")
        notes_lbl.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px; font-weight: 600;")
        layout.addWidget(notes_lbl)

        self._notes_edit = QPlainTextEdit()
        self._notes_edit.setReadOnly(True)
        self._notes_edit.setPlainText(
            result.release_notes or "Consulte a página da Release para ver as novidades."
        )
        layout.addWidget(self._notes_edit, 1)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setVisible(False)
        layout.addWidget(self._progress_bar)

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet(f"color: {t['text_muted']}; font-size: 12px;")
        self._status_lbl.setVisible(False)
        layout.addWidget(self._status_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self._open_release_btn = QPushButton("Abrir página da Release")
        self._open_release_btn.setObjectName("ghostBtn")
        self._open_release_btn.setEnabled(bool(result.release_url))
        self._open_release_btn.clicked.connect(self._open_release_page)
        btn_row.addWidget(self._open_release_btn)

        btn_row.addStretch(1)

        self._download_btn = QPushButton("")
        self._download_btn.setVisible(False)
        self._download_btn.clicked.connect(self._on_download_clicked)
        btn_row.addWidget(self._download_btn)

        self._install_btn = QPushButton("Instalar agora")
        self._install_btn.setVisible(False)
        self._install_btn.clicked.connect(self._on_install_clicked)
        btn_row.addWidget(self._install_btn)

        self._open_folder_btn = QPushButton("Abrir pasta")
        self._open_folder_btn.setVisible(False)
        self._open_folder_btn.clicked.connect(self._on_open_folder_clicked)
        btn_row.addWidget(self._open_folder_btn)

        self._close_btn = QPushButton("Fechar")
        self._close_btn.setObjectName("ghostBtn")
        self._close_btn.clicked.connect(self._on_close_clicked)
        btn_row.addWidget(self._close_btn)

        layout.addLayout(btn_row)
        self._configure_mode_buttons()

    def _active_assets(self) -> tuple[ReleaseAsset | None, ReleaseAsset | None]:
        if self._result.runtime_mode == "installed":
            return (self._result.installer_asset, self._result.installer_sha256_asset)
        if self._result.runtime_mode == "portable":
            return (self._result.portable_asset, self._result.portable_sha256_asset)
        return (None, None)

    def _configure_mode_buttons(self) -> None:
        asset, sha_asset = self._active_assets()
        if self._result.runtime_mode == "installed":
            self._download_btn.setText("Baixar e verificar instalador")
            self._download_btn.setVisible(True)
            can_dl = asset is not None and sha_asset is not None
            self._download_btn.setEnabled(can_dl)
            if not can_dl:
                self._status_lbl.setText(
                    "Instalador ou arquivo .sha256 não encontrado nesta release. Use 'Abrir página da Release'."
                )
                self._status_lbl.setVisible(True)
        elif self._result.runtime_mode == "portable":
            self._download_btn.setText("Baixar ZIP Portátil (verificado)")
            self._download_btn.setVisible(True)
            can_dl = asset is not None and sha_asset is not None
            self._download_btn.setEnabled(can_dl)
            if not can_dl:
                self._status_lbl.setText(
                    "ZIP portátil ou arquivo .sha256 não encontrado nesta release. Use 'Abrir página da Release'."
                )
                self._status_lbl.setVisible(True)

    def _open_release_page(self) -> None:
        if not self._result.release_url:
            return
        try:
            safe_url = validate_https_url(self._result.release_url)
        except ValueError:
            return
        QDesktopServices.openUrl(QUrl(safe_url))

    def _on_download_clicked(self) -> None:
        if self._downloading:
            return
        asset, sha_asset = self._active_assets()
        if asset is None or sha_asset is None:
            return
        self._cancel_event.clear()
        self._downloading = True
        self._download_btn.setEnabled(False)
        self._close_btn.setText("Cancelar")
        self._progress_bar.setRange(0, 0)
        self._progress_bar.setVisible(True)
        self._status_lbl.setStyleSheet(
            f"color: {get_tokens(self._theme)['text_muted']}; font-size: 12px;"
        )
        self._status_lbl.setText(f"Baixando e verificando {asset.name}...")
        self._status_lbl.setVisible(True)

        dest_dir = (
            Path(tempfile.gettempdir()) / "MackerUpdates"
            if self._result.runtime_mode == "installed"
            else Path.home() / "Downloads"
        )

        def _worker() -> None:
            try:
                saved_path = self._service.download_and_verify_asset(
                    asset,
                    sha_asset,
                    dest_dir,
                    on_progress=lambda cur, tot: self._bridge.progress.emit(cur, tot),
                    cancel_event=self._cancel_event,
                )
            except Exception as exc:
                self._bridge.failed.emit(str(exc))
                return
            self._bridge.succeeded.emit(str(saved_path))

        threading.Thread(target=_worker, name="macker-update-dl", daemon=True).start()

    def _on_progress(self, current: int, total: int) -> None:
        if total > 0:
            pct = max(0, min(100, int((current / total) * 100)))
            self._progress_bar.setRange(0, 100)
            self._progress_bar.setValue(pct)
            mb_cur = current / (1024 * 1024)
            mb_tot = total / (1024 * 1024)
            self._status_lbl.setText(f"Baixando... {mb_cur:.1f} / {mb_tot:.1f} MB ({pct}%)")
        else:
            mb_cur = current / (1024 * 1024)
            self._status_lbl.setText(f"Baixando... {mb_cur:.1f} MB")

    def _on_download_ok(self, path_str: str) -> None:
        self._downloading = False
        self._verified_path = Path(path_str)
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(100)
        self._close_btn.setText("Fechar")
        t = get_tokens(self._theme)
        self._status_lbl.setStyleSheet(
            f"color: {t['success']}; font-size: 12px; font-weight: 600;"
        )
        if self._result.runtime_mode == "installed":
            self._status_lbl.setText(
                f"SHA-256 OK: {self._verified_path.name} pronto para instalação."
            )
            self._download_btn.setVisible(False)
            self._install_btn.setVisible(True)
        else:
            self._status_lbl.setText(
                f"SHA-256 OK: salvo em {self._verified_path}. Extraia preservando macros/ e data/."
            )
            self._download_btn.setVisible(False)
            self._open_folder_btn.setVisible(True)

    def _on_download_failed(self, err_msg: str) -> None:
        self._downloading = False
        self._verified_path = None
        self._progress_bar.setVisible(False)
        self._close_btn.setText("Fechar")
        self._download_btn.setEnabled(True)
        t = get_tokens(self._theme)
        self._status_lbl.setStyleSheet(
            f"color: {t['danger']}; font-size: 12px; font-weight: 600;"
        )
        self._status_lbl.setText(err_msg)
        self._status_lbl.setVisible(True)

    def _on_install_clicked(self) -> None:
        if self._verified_path is None or not self._verified_path.is_file():
            return
        target = self._verified_path
        self.accept()
        if self._on_install_verified is not None:
            self._on_install_verified(target)

    def _on_open_folder_clicked(self) -> None:
        if self._verified_path is None:
            return
        folder = self._verified_path.parent
        if folder.exists():
            if os.name == "nt":
                os.startfile(str(folder))  # type: ignore[attr-defined]
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _on_close_clicked(self) -> None:
        if self._downloading:
            self._cancel_event.set()
            return
        self.reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._cancel_event.set()
        event.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and self._downloading:
            self._cancel_event.set()
            return
        super().keyPressEvent(event)
