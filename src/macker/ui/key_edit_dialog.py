"""Diálogo modal enxuto para editar ou adicionar ação de teclado com captura Win32."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.i18n import tr
from macker.models import KeyboardAction
from macker.native.win32_hooks import RawKeyboardEvent
from macker.native.win32_types import get_key_name, is_extended_vk, vk_to_scan_code
from macker.native.win32_window import apply_titlebar_theme
from macker.ui.theme import ThemeName, is_dark_theme


class KeyEditDialog(QDialog):
    """Captura tecla real (incluindo L/R Shift/Ctrl/Alt via hook Win32) e edita tempos."""

    _raw_key_captured = Signal(int, int, bool)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        action: KeyboardAction | None = None,
        hotkey_manager: GlobalHotkeyManager | None = None,
        use_hook_capture: bool = False,
        theme: ThemeName = "dark",
        on_capture_state_changed: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._hotkey_manager = hotkey_manager
        self._use_hook_capture = bool(use_hook_capture and hotkey_manager is not None)
        self._on_capture_state_changed = on_capture_state_changed
        self._capturing = False
        self._capture_session_id: int | None = None
        self._hotkeys_paused_for_dialog = False

        if action is not None:
            self.setWindowTitle(tr("key_edit.title_edit"))
            self._vk_code = action.vk_code
            self._scan_code = action.scan_code
            self._extended = action.extended
            self._key_name = action.key_name
            initial_start = action.start_ms
            initial_duration = action.duration_ms
        else:
            self.setWindowTitle(tr("key_edit.title_add"))
            self._vk_code = 0x20  # Space
            self._scan_code = vk_to_scan_code(0x20)
            self._extended = False
            self._key_name = get_key_name(0x20, self._scan_code, False)
            initial_start = 0
            initial_duration = 50

        self.setModal(True)
        self.setMinimumWidth(360)
        self._raw_key_captured.connect(self._apply_captured_key)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(14)

        form = QFormLayout()
        form.setSpacing(10)

        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self._key_badge = QLabel(self._format_key_badge())
        self._key_badge.setObjectName("keyBadge")
        self._key_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._key_badge.setMinimumWidth(140)

        self._capture_btn = QPushButton(tr("keypresser.capture_btn"))
        self._capture_btn.setCheckable(True)
        self._capture_btn.clicked.connect(self._toggle_capture)

        key_row.addWidget(self._key_badge, 1)
        key_row.addWidget(self._capture_btn)
        form.addRow(f"{tr('keypresser.key_label')}:", key_row)

        max_start = min(2_147_483_647, max(86_400_000, int(initial_start)))
        self._start_spin = QSpinBox()
        self._start_spin.setRange(0, max_start)
        self._start_spin.setSingleStep(10)
        self._start_spin.setSuffix(" ms")
        self._start_spin.setValue(
            max(self._start_spin.minimum(), min(self._start_spin.maximum(), int(initial_start)))
        )
        form.addRow(tr("key_edit.start_label"), self._start_spin)

        max_duration = min(2_147_483_647, max(86_400_000, int(initial_duration)))
        self._duration_spin = QSpinBox()
        self._duration_spin.setRange(1, max_duration)
        self._duration_spin.setSingleStep(10)
        self._duration_spin.setSuffix(" ms")
        self._duration_spin.setValue(
            max(
                self._duration_spin.minimum(),
                min(self._duration_spin.maximum(), int(initial_duration)),
            )
        )
        form.addRow(tr("clicker.duration_label"), self._duration_spin)

        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("common.save"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("common.cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        apply_titlebar_theme(int(self.winId()), dark=is_dark_theme(theme))
        self._set_dialog_hotkeys_paused(True)

    def _set_dialog_hotkeys_paused(self, paused: bool) -> None:
        if self._hotkeys_paused_for_dialog == paused:
            return
        self._hotkeys_paused_for_dialog = paused
        if paused:
            if self._hotkey_manager is not None:
                self._hotkey_manager.pause()
            if self._on_capture_state_changed is not None:
                self._on_capture_state_changed(True)
        else:
            if self._hotkey_manager is not None:
                self._hotkey_manager.resume()
            if self._on_capture_state_changed is not None:
                self._on_capture_state_changed(False)

    def _format_key_badge(self) -> str:
        return f"{self._key_name}"

    def _set_capturing(self, active: bool) -> None:
        if self._capturing == active:
            return
        self._capturing = active
        self._capture_btn.setChecked(active)

        if active:
            self._capture_btn.setText(tr("keypresser.capturing_btn"))
            self._key_badge.setText(tr("key_edit.waiting"))
            if self._use_hook_capture and self._hotkey_manager is not None:
                self._capture_session_id = self._hotkey_manager.start_single_key_capture(
                    self._on_hook_key
                )
            else:
                self.grabKeyboard()
        else:
            if self._use_hook_capture and self._hotkey_manager is not None:
                self._hotkey_manager.cancel_capture(self._capture_session_id)
                self._capture_session_id = None
                if self._hotkeys_paused_for_dialog:
                    self._hotkey_manager.pause()
            else:
                self.releaseKeyboard()
            self._capture_btn.setText(tr("keypresser.capture_btn"))
            self._key_badge.setText(self._format_key_badge())

    def _on_hook_key(self, event: RawKeyboardEvent) -> None:
        self._raw_key_captured.emit(event.vk_code, event.scan_code, event.extended)

    def _apply_captured_key(self, vk: int, scan_code: int, extended: bool) -> None:
        sc = scan_code or vk_to_scan_code(vk)
        self._vk_code = vk
        self._scan_code = sc
        self._extended = extended
        self._key_name = get_key_name(vk, sc, extended)
        self._capturing = False
        self._capture_session_id = None
        if self._hotkeys_paused_for_dialog and self._hotkey_manager is not None:
            self._hotkey_manager.pause()
        self._capture_btn.setChecked(False)
        self._capture_btn.setText(tr("keypresser.capture_btn"))
        self._key_badge.setText(self._format_key_badge())

    def _toggle_capture(self, checked: bool) -> None:
        self._set_capturing(checked)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._capturing:
            super().keyPressEvent(event)
            return

        if self._use_hook_capture:
            # Deixa o hook Win32 capturar o VK exato (L/R Shift/Ctrl/Alt) sem fechar o diálogo
            event.accept()
            return

        if event.isAutoRepeat():
            event.accept()
            return

        vk = int(event.nativeVirtualKey())
        raw_sc = int(event.nativeScanCode())
        if vk <= 0:
            event.accept()
            return

        extended = (raw_sc > 0xFF) or is_extended_vk(vk)
        scan_code = (raw_sc & 0xFF) or vk_to_scan_code(vk)
        self._apply_captured_key(vk, scan_code, extended)
        self.releaseKeyboard()
        event.accept()

    def done(self, result: int) -> None:
        if self._capturing:
            self._set_capturing(False)
        self._set_dialog_hotkeys_paused(False)
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._capturing:
            self._set_capturing(False)
        self._set_dialog_hotkeys_paused(False)
        super().closeEvent(event)

    def get_values(self) -> dict[str, int | str | bool]:
        return {
            "vk_code": self._vk_code,
            "scan_code": self._scan_code,
            "extended": self._extended,
            "key_name": self._key_name,
            "start_ms": int(self._start_spin.value()),
            "duration_ms": int(self._duration_spin.value()),
        }
