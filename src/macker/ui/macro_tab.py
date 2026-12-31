"""Aba Macro Recorder v2.2: layout mínimo blindado em QScrollArea, FlowContainer, pasta macros/ e Live Feed."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QItemSelectionModel,
    QObject,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QKeySequence,
    QResizeEvent,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from macker.core.backup_manager import list_backups
from macker.core.editor import (
    EventNotFoundError,
    LockedMacroError,
    MacroEditorService,
    ReadOnlyEventError,
    TimelineItem,
)
from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.i18n import tr
from macker.core.library import LibraryMacroEntry, is_supported_macro_file
from macker.core.mouse_simplify import preview_simplify_mouse_movement
from macker.core.player import PlaybackState
from macker.core.playlist_player import detect_macro_cycles, resolve_call_macro_path
from macker.core.recorder import LiveRecordingSnapshot
from macker.core.share_codec import (
    ShareCodecError,
    decode_macro_share_code,
    encode_macro_share_code,
)
from macker.core.storage import load_macro, load_playlist, save_macro, save_playlist
from macker.core.usage_stats import RecentMacroEntry, UsageCounters
from macker.models import (
    MAX_COORD,
    MAX_EVENT_TIME_MS,
    MAX_TEXT_ACTION_CHARS,
    MIN_COORD,
    CallMacroAction,
    CaptureFilters,
    CoordMode,
    HotkeyConfig,
    HumanizationConfig,
    MacroDocument,
    MacroPlaylist,
    PixelCondition,
    PixelWaitAction,
    PlaylistStep,
    SubLoopBlock,
    TextAction,
    TimelineMarker,
    WaitAction,
    hex_to_rgb,
    rgb_to_hex,
)
from macker.models.events import MAX_CALL_REPEAT
from macker.native.win32_pixel import PixelBackend, Win32PixelReader
from macker.native.win32_types import get_key_name, is_extended_vk, vk_to_scan_code
from macker.ui.action_inspector_panel import ActionInspectorPanel
from macker.ui.backup_restore_dialog import BackupRestoreDialog
from macker.ui.flow_layout import FlowContainer
from macker.ui.key_edit_dialog import KeyEditDialog
from macker.ui.mouse_path_preview import MousePathPreview
from macker.ui.pack_dialog import PackDialog
from macker.ui.stable_combo import StableComboBox
from macker.ui.templates_dialog import TemplatesDialog
from macker.ui.theme import ThemeName, get_tokens, make_icon
from macker.ui.timeline_canvas import TimelineCanvasWidget
from macker.ui.timeline_model import TimelineBarDelegate, TimelineTableModel


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _format_duration_ms(ms: int) -> str:
    total_s = max(0, int(ms)) // 1000
    if total_s < 60:
        return f"{total_s}s"
    mins, secs = divmod(total_s, 60)
    if mins < 60:
        return f"{mins}m {secs:02d}s"
    hrs, mins = divmod(mins, 60)
    return f"{hrs}h {mins:02d}m"


class HumanizationDialog(QDialog):
    """Diálogo modal opt-in para configurar humanização user-mode da macro."""

    def __init__(
        self,
        config: HumanizationConfig,
        *,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("macro.humanize_title"))
        self.setModal(True)
        self.setMinimumWidth(360)
        t = get_tokens(theme)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hint = QLabel(tr("macro.humanize_hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        layout.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(8)

        self._speed_var_spin = QDoubleSpinBox()
        self._speed_var_spin.setRange(0.0, 30.0)
        self._speed_var_spin.setDecimals(1)
        self._speed_var_spin.setSuffix(" %")
        self._speed_var_spin.setValue(config.speed_variance_pct)

        self._key_jitter_spin = QSpinBox()
        self._key_jitter_spin.setRange(0, 100)
        self._key_jitter_spin.setPrefix("± ")
        self._key_jitter_spin.setSuffix(" ms")
        self._key_jitter_spin.setValue(config.key_duration_jitter_ms)

        self._delay_jitter_spin = QSpinBox()
        self._delay_jitter_spin.setRange(0, 5000)
        self._delay_jitter_spin.setSingleStep(50)
        self._delay_jitter_spin.setPrefix("± ")
        self._delay_jitter_spin.setSuffix(" ms")
        self._delay_jitter_spin.setValue(config.cycle_delay_jitter_ms)

        self._cb_smooth = QCheckBox(tr("macro.humanize_smooth"))
        self._cb_smooth.setChecked(config.smooth_mouse_curves)

        self._curve_steps_spin = QSpinBox()
        self._curve_steps_spin.setRange(2, 30)
        self._curve_steps_spin.setValue(config.curve_steps)
        self._curve_steps_spin.setEnabled(config.smooth_mouse_curves)
        self._cb_smooth.toggled.connect(self._curve_steps_spin.setEnabled)

        self._pos_jitter_spin = QSpinBox()
        self._pos_jitter_spin.setRange(0, 50)
        self._pos_jitter_spin.setPrefix("± ")
        self._pos_jitter_spin.setSuffix(" px")
        self._pos_jitter_spin.setValue(config.mouse_position_jitter_px)

        self._pause_min_spin = QSpinBox()
        self._pause_min_spin.setRange(0, 5000)
        self._pause_min_spin.setSingleStep(10)
        self._pause_min_spin.setSuffix(" ms")
        self._pause_min_spin.setValue(config.action_pause_min_ms)

        self._pause_max_spin = QSpinBox()
        self._pause_max_spin.setRange(0, 5000)
        self._pause_max_spin.setSingleStep(10)
        self._pause_max_spin.setSuffix(" ms")
        self._pause_max_spin.setValue(
            max(config.action_pause_min_ms, config.action_pause_max_ms)
        )
        self._pause_min_spin.valueChanged.connect(self._on_pause_min_changed)
        self._pause_max_spin.valueChanged.connect(self._on_pause_max_changed)

        form.addRow(tr("macro.humanize_speed"), self._speed_var_spin)
        form.addRow(tr("macro.humanize_key_jitter"), self._key_jitter_spin)
        form.addRow(tr("macro.humanize_delay_jitter"), self._delay_jitter_spin)
        form.addRow("", self._cb_smooth)
        form.addRow(tr("macro.humanize_steps"), self._curve_steps_spin)
        form.addRow(tr("hum.pos_jitter"), self._pos_jitter_spin)
        form.addRow(tr("hum.pause_min"), self._pause_min_spin)
        form.addRow(tr("hum.pause_max"), self._pause_max_spin)
        layout.addLayout(form)

        reset_btn = QPushButton(tr("macro.humanize_reset"))
        reset_btn.setObjectName("ghostBtn")
        reset_btn.clicked.connect(self._reset_defaults)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        bottom = QHBoxLayout()
        bottom.addWidget(reset_btn)
        bottom.addStretch(1)
        bottom.addWidget(buttons)
        layout.addLayout(bottom)

    def _on_pause_min_changed(self, value: int) -> None:
        if self._pause_max_spin.value() < value:
            self._pause_max_spin.blockSignals(True)
            self._pause_max_spin.setValue(value)
            self._pause_max_spin.blockSignals(False)

    def _on_pause_max_changed(self, value: int) -> None:
        if self._pause_min_spin.value() > value:
            self._pause_min_spin.blockSignals(True)
            self._pause_min_spin.setValue(value)
            self._pause_min_spin.blockSignals(False)

    def _reset_defaults(self) -> None:
        self._speed_var_spin.setValue(0.0)
        self._key_jitter_spin.setValue(0)
        self._delay_jitter_spin.setValue(0)
        self._cb_smooth.setChecked(False)
        self._curve_steps_spin.setValue(12)
        self._pause_min_spin.blockSignals(True)
        self._pause_max_spin.blockSignals(True)
        self._pos_jitter_spin.setValue(0)
        self._pause_min_spin.setValue(0)
        self._pause_max_spin.setValue(0)
        self._pause_min_spin.blockSignals(False)
        self._pause_max_spin.blockSignals(False)

    def get_config(self) -> HumanizationConfig:
        return HumanizationConfig(
            speed_variance_pct=float(self._speed_var_spin.value()),
            key_duration_jitter_ms=int(self._key_jitter_spin.value()),
            cycle_delay_jitter_ms=int(self._delay_jitter_spin.value()),
            smooth_mouse_curves=self._cb_smooth.isChecked(),
            curve_steps=int(self._curve_steps_spin.value()),
            mouse_position_jitter_px=int(self._pos_jitter_spin.value()),
            action_pause_min_ms=int(self._pause_min_spin.value()),
            action_pause_max_ms=int(self._pause_max_spin.value()),
        )


class SimplifyMouseDialog(QDialog):
    """Diálogo de compactação Ramer-Douglas-Peucker com prévia em tempo real."""

    def __init__(
        self,
        mouse_events: list,
        *,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._mouse_events = mouse_events
        self.setWindowTitle(tr("macro.simplify_title"))
        self.setModal(True)
        self.setMinimumWidth(460)
        t = get_tokens(theme)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hint = QLabel(tr("macro.simplify_hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        layout.addWidget(hint)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)
        ctrl_lbl = QLabel(tr("macro.simplify_tolerance"))
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(10, 100)  # 1.0 .. 10.0 px (x10)
        self._slider.setSingleStep(5)
        self._slider.setValue(20)
        self._spin = QDoubleSpinBox()
        self._spin.setRange(1.0, 10.0)
        self._spin.setSingleStep(0.5)
        self._spin.setDecimals(1)
        self._spin.setSuffix(" px")
        self._spin.setValue(2.0)
        ctrl_row.addWidget(ctrl_lbl)
        ctrl_row.addWidget(self._slider, 1)
        ctrl_row.addWidget(self._spin)
        layout.addLayout(ctrl_row)

        self._path_preview = MousePathPreview(theme=theme, parent=self)
        layout.addWidget(self._path_preview)

        self._preview_lbl = QLabel("")
        self._preview_lbl.setStyleSheet(f"color: {t['text']}; font-size: 12px; font-weight: 600;")
        layout.addWidget(self._preview_lbl)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._slider.valueChanged.connect(self._on_slider_changed)
        self._spin.valueChanged.connect(self._on_spin_changed)
        self._update_preview()

    def _on_slider_changed(self, value: int) -> None:
        self._spin.blockSignals(True)
        self._spin.setValue(value / 10.0)
        self._spin.blockSignals(False)
        self._update_preview()

    def _on_spin_changed(self, value: float) -> None:
        self._slider.blockSignals(True)
        self._slider.setValue(int(round(value * 10.0)))
        self._slider.blockSignals(False)
        self._update_preview()

    def _update_preview(self) -> None:
        eps = float(self._spin.value())
        simplified, before, after = preview_simplify_mouse_movement(self._mouse_events, eps)
        self._path_preview.set_paths(self._mouse_events, simplified)
        pct = ((before - after) / before * 100.0) if before > 0 else 0.0
        self._preview_lbl.setText(
            tr("macro.simplify_preview", before=before, after=after, pct=f"{pct:.0f}")
        )

    def epsilon_px(self) -> float:
        return float(self._spin.value())


class PixelWaitDialog(QDialog):
    """Diálogo para inserir uma ação condicional Esperar por Pixel (2.1)."""

    def __init__(
        self,
        *,
        pixel_reader: PixelBackend | None = None,
        default_coord_mode: CoordMode = "absolute",
        default_timestamp_ms: int = 0,
        on_request_pixel_pick: (
            Callable[
                [Callable[[int, int, int, int, int], None], Callable[[], None]],
                None,
            ]
            | None
        ) = None,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._pixel_reader: PixelBackend = pixel_reader or Win32PixelReader()
        self._on_request_pixel_pick = on_request_pixel_pick
        self.setWindowTitle(tr("pixel.dialog_title"))
        self.setModal(True)
        self.setMinimumWidth(400)
        t = get_tokens(theme)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hint = QLabel(tr("pixel.dialog_hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        layout.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(8)

        pos_row = QHBoxLayout()
        pos_row.setSpacing(6)
        self._x_spin = QSpinBox()
        self._x_spin.setRange(MIN_COORD, MAX_COORD)
        self._x_spin.setPrefix("X ")
        self._y_spin = QSpinBox()
        self._y_spin.setRange(MIN_COORD, MAX_COORD)
        self._y_spin.setPrefix("Y ")
        pos_row.addWidget(self._x_spin)
        pos_row.addWidget(self._y_spin)
        form.addRow(tr("pixel.position_label"), pos_row)

        color_row = QHBoxLayout()
        color_row.setSpacing(6)
        self._color_edit = QLineEdit("#FFFFFF")
        self._color_edit.setPlaceholderText("#RRGGBB")
        self._color_edit.setMaxLength(7)
        self._color_swatch = QLabel()
        self._color_swatch.setFixedSize(22, 22)
        self._eyedropper_btn = QPushButton(tr("pixel.eyedropper_btn"))
        self._eyedropper_btn.setObjectName("ghostBtn")
        self._eyedropper_btn.setToolTip(tr("pixel.eyedropper_tooltip"))
        self._eyedropper_btn.clicked.connect(self._on_eyedropper)
        color_row.addWidget(self._color_edit, 1)
        color_row.addWidget(self._color_swatch)
        color_row.addWidget(self._eyedropper_btn)
        form.addRow(tr("pixel.color_label"), color_row)

        self._tolerance_spin = QSpinBox()
        self._tolerance_spin.setRange(0, 255)
        self._tolerance_spin.setValue(0)
        form.addRow(tr("pixel.tolerance_label"), self._tolerance_spin)

        self._match_combo = StableComboBox()
        self._match_combo.addItem(tr("pixel.match_equal"), "equal")
        self._match_combo.addItem(tr("pixel.match_not_equal"), "not_equal")
        form.addRow(tr("pixel.match_mode_label"), self._match_combo)

        self._coord_mode_combo = StableComboBox()
        self._coord_mode_combo.addItem(tr("coord.absolute"), "absolute")
        self._coord_mode_combo.addItem(tr("coord.window_relative"), "window_relative")
        cm_idx = self._coord_mode_combo.findData(default_coord_mode)
        self._coord_mode_combo.setCurrentIndex(cm_idx if cm_idx >= 0 else 0)
        form.addRow(tr("coord.mode_label"), self._coord_mode_combo)

        rel_row = QHBoxLayout()
        rel_row.setSpacing(6)
        self._rel_x_spin = QSpinBox()
        self._rel_x_spin.setRange(MIN_COORD, MAX_COORD)
        self._rel_x_spin.setPrefix("relX ")
        self._rel_y_spin = QSpinBox()
        self._rel_y_spin.setRange(MIN_COORD, MAX_COORD)
        self._rel_y_spin.setPrefix("relY ")
        rel_row.addWidget(self._rel_x_spin)
        rel_row.addWidget(self._rel_y_spin)
        form.addRow(tr("pixel.rel_position_label"), rel_row)

        self._timeout_spin = QSpinBox()
        self._timeout_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._timeout_spin.setSingleStep(250)
        self._timeout_spin.setSuffix(" ms")
        self._timeout_spin.setValue(5000)
        form.addRow(tr("pixel.timeout_label"), self._timeout_spin)

        self._poll_spin = QSpinBox()
        self._poll_spin.setRange(10, 5000)
        self._poll_spin.setSingleStep(10)
        self._poll_spin.setSuffix(" ms")
        self._poll_spin.setValue(50)
        form.addRow(tr("pixel.poll_interval_label"), self._poll_spin)

        self._on_timeout_combo = StableComboBox()
        self._on_timeout_combo.addItem(tr("pixel.on_timeout_stop"), "stop")
        self._on_timeout_combo.addItem(tr("pixel.on_timeout_continue"), "continue")
        self._on_timeout_combo.addItem(tr("pixel.on_timeout_skip"), "skip")
        form.addRow(tr("pixel.on_timeout_label"), self._on_timeout_combo)

        self._timestamp_spin = QSpinBox()
        self._timestamp_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._timestamp_spin.setSingleStep(50)
        self._timestamp_spin.setSuffix(" ms")
        self._timestamp_spin.setValue(max(0, min(MAX_EVENT_TIME_MS, int(default_timestamp_ms))))
        form.addRow(tr("pixel.timestamp_label"), self._timestamp_spin)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._color_edit.textChanged.connect(self._update_swatch)
        self._coord_mode_combo.currentIndexChanged.connect(self._update_rel_enabled)
        self._update_swatch()
        self._update_rel_enabled()

    def _update_rel_enabled(self) -> None:
        is_rel = self._coord_mode_combo.currentData() == "window_relative"
        self._rel_x_spin.setEnabled(is_rel)
        self._rel_y_spin.setEnabled(is_rel)

    def _update_swatch(self) -> None:
        raw = self._color_edit.text().strip()
        try:
            r, g, b = hex_to_rgb(raw)
            norm = rgb_to_hex(r, g, b)
            self._color_swatch.setStyleSheet(
                f"background-color: {norm}; border: 1px solid #888888; border-radius: 4px;"
            )
        except ValueError:
            self._color_swatch.setStyleSheet(
                "background-color: transparent; border: 1px dashed #888888; border-radius: 4px;"
            )

    def apply_picked_pixel(self, x: int, y: int, r: int, g: int, b: int) -> None:
        self._x_spin.setValue(int(x))
        self._y_spin.setValue(int(y))
        self._color_edit.blockSignals(True)
        self._color_edit.setText(rgb_to_hex(int(r), int(g), int(b)))
        self._color_edit.blockSignals(False)
        self._update_swatch()

    def _on_eyedropper(self) -> None:
        if self._on_request_pixel_pick is not None:

            def _restore() -> None:
                self.show()
                self.raise_()
                self.activateWindow()

            def _on_picked(x: int, y: int, r: int, g: int, b: int) -> None:
                self.apply_picked_pixel(x, y, r, g, b)
                _restore()

            self.hide()
            try:
                self._on_request_pixel_pick(_on_picked, _restore)
            except Exception:
                _restore()
            return
        try:
            rgb = self._pixel_reader.get_pixel_rgb(
                int(self._x_spin.value()), int(self._y_spin.value())
            )
        except Exception:
            return
        if rgb is None:
            return
        r, g, b = rgb
        self._color_edit.blockSignals(True)
        self._color_edit.setText(rgb_to_hex(r, g, b))
        self._color_edit.blockSignals(False)
        self._update_swatch()

    def _on_accept(self) -> None:
        try:
            hex_to_rgb(self._color_edit.text().strip())
        except ValueError:
            QMessageBox.warning(
                self,
                tr("pixel.dialog_title"),
                tr("pixel.invalid_color"),
            )
            return
        self.accept()

    def get_action(self) -> PixelWaitAction:
        r, g, b = hex_to_rgb(self._color_edit.text().strip())
        coord_mode: CoordMode = (
            "window_relative"
            if self._coord_mode_combo.currentData() == "window_relative"
            else "absolute"
        )
        rel_x = int(self._rel_x_spin.value()) if coord_mode == "window_relative" else None
        rel_y = int(self._rel_y_spin.value()) if coord_mode == "window_relative" else None
        match_mode = (
            "not_equal" if self._match_combo.currentData() == "not_equal" else "equal"
        )
        on_timeout_raw = str(self._on_timeout_combo.currentData() or "stop")
        on_timeout = (
            on_timeout_raw if on_timeout_raw in ("stop", "continue", "skip") else "stop"
        )
        cond = PixelCondition(
            x=int(self._x_spin.value()),
            y=int(self._y_spin.value()),
            color_hex=rgb_to_hex(r, g, b),
            tolerance=int(self._tolerance_spin.value()),
            match_mode=match_mode,  # type: ignore[arg-type]
            coord_mode=coord_mode,
            rel_x=rel_x,
            rel_y=rel_y,
        )
        return PixelWaitAction(
            condition=cond,
            timestamp_ms=int(self._timestamp_spin.value()),
            timeout_ms=int(self._timeout_spin.value()),
            poll_interval_ms=int(self._poll_spin.value()),
            on_timeout=on_timeout,  # type: ignore[arg-type]
        )


class TextActionDialog(QDialog):
    """Diálogo para inserir uma ação de digitação direta Unicode (2.4)."""

    def __init__(
        self,
        *,
        default_timestamp_ms: int = 0,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("text_action.dialog_title"))
        self.setModal(True)
        self.setMinimumWidth(400)
        t = get_tokens(theme)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hint = QLabel(tr("text_action.dialog_hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        layout.addWidget(hint)

        self._text_edit = QPlainTextEdit()
        self._text_edit.setPlaceholderText(tr("text_action.placeholder"))
        self._text_edit.setMinimumHeight(96)
        layout.addWidget(self._text_edit)

        self._char_count_lbl = QLabel(
            tr("text_action.char_count", count=0, max=MAX_TEXT_ACTION_CHARS)
        )
        self._char_count_lbl.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        layout.addWidget(self._char_count_lbl)

        form = QFormLayout()
        form.setSpacing(8)

        self._timestamp_spin = QSpinBox()
        self._timestamp_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._timestamp_spin.setSingleStep(50)
        self._timestamp_spin.setSuffix(" ms")
        self._timestamp_spin.setValue(max(0, min(MAX_EVENT_TIME_MS, int(default_timestamp_ms))))
        form.addRow(tr("text_action.timestamp_label"), self._timestamp_spin)

        self._char_delay_spin = QSpinBox()
        self._char_delay_spin.setRange(0, 5000)
        self._char_delay_spin.setSuffix(" ms")
        self._char_delay_spin.setValue(15)
        form.addRow(tr("text_action.char_delay_label"), self._char_delay_spin)

        self._char_jitter_spin = QSpinBox()
        self._char_jitter_spin.setRange(0, 1000)
        self._char_jitter_spin.setPrefix("± ")
        self._char_jitter_spin.setSuffix(" ms")
        self._char_jitter_spin.setValue(0)
        form.addRow(tr("text_action.char_jitter_label"), self._char_jitter_spin)

        self._press_enter_cb = QCheckBox(tr("text_action.press_enter"))
        form.addRow("", self._press_enter_cb)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._text_edit.textChanged.connect(self._on_text_changed)

    def _on_text_changed(self) -> None:
        count = len(self._text_edit.toPlainText())
        self._char_count_lbl.setText(
            tr("text_action.char_count", count=count, max=MAX_TEXT_ACTION_CHARS)
        )

    def _on_accept(self) -> None:
        text = self._text_edit.toPlainText()
        if not text:
            QMessageBox.warning(
                self,
                tr("text_action.dialog_title"),
                tr("text_action.empty_warning"),
            )
            return
        if len(text) > MAX_TEXT_ACTION_CHARS:
            QMessageBox.warning(
                self,
                tr("text_action.dialog_title"),
                tr("text_action.too_long_warning", max=MAX_TEXT_ACTION_CHARS),
            )
            return
        self.accept()

    def get_action(self) -> TextAction:
        return TextAction(
            text=self._text_edit.toPlainText(),
            timestamp_ms=int(self._timestamp_spin.value()),
            char_delay_ms=int(self._char_delay_spin.value()),
            char_jitter_ms=int(self._char_jitter_spin.value()),
            press_enter_after=self._press_enter_cb.isChecked(),
        )


class CallMacroDialog(QDialog):
    """Diálogo para encadear uma chamada a outra macro com detecção de ciclo (2.3)."""

    def __init__(
        self,
        *,
        macros_dir: Path | None = None,
        current_macro_path: Path | None = None,
        default_timestamp_ms: int = 0,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._macros_dir = macros_dir
        self._current_macro_path = current_macro_path
        self._resolved_path = ""
        self.setWindowTitle(tr("playlist.call_dialog_title"))
        self.setModal(True)
        self.setMinimumWidth(420)
        t = get_tokens(theme)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hint = QLabel(tr("playlist.call_dialog_hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        layout.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(8)

        path_row = QHBoxLayout()
        path_row.setSpacing(6)
        self._path_edit = QLineEdit()
        self._path_edit.setPlaceholderText(tr("playlist.call_path_placeholder"))
        self._browse_btn = QPushButton(tr("playlist.browse_btn"))
        self._browse_btn.setObjectName("ghostBtn")
        self._browse_btn.clicked.connect(self._on_browse)
        path_row.addWidget(self._path_edit, 1)
        path_row.addWidget(self._browse_btn)
        form.addRow(tr("playlist.call_path_label"), path_row)

        self._timestamp_spin = QSpinBox()
        self._timestamp_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._timestamp_spin.setSingleStep(50)
        self._timestamp_spin.setSuffix(" ms")
        self._timestamp_spin.setValue(max(0, min(MAX_EVENT_TIME_MS, int(default_timestamp_ms))))
        form.addRow(tr("playlist.call_timestamp_label"), self._timestamp_spin)

        self._repeat_spin = QSpinBox()
        self._repeat_spin.setRange(1, MAX_CALL_REPEAT)
        self._repeat_spin.setValue(1)
        form.addRow(tr("playlist.call_repeat_label"), self._repeat_spin)

        self._speed_spin = QDoubleSpinBox()
        self._speed_spin.setRange(0.1, 10.0)
        self._speed_spin.setSingleStep(0.25)
        self._speed_spin.setDecimals(2)
        self._speed_spin.setSuffix("x")
        self._speed_spin.setValue(1.0)
        form.addRow(tr("playlist.call_speed_label"), self._speed_spin)
        layout.addLayout(form)

        self._cycle_warning_lbl = QLabel("")
        self._cycle_warning_lbl.setWordWrap(True)
        self._cycle_warning_lbl.setStyleSheet(
            f"color: {t['danger']}; font-size: 11px; font-weight: 600;"
        )
        self._cycle_warning_lbl.setVisible(False)
        layout.addWidget(self._cycle_warning_lbl)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_browse(self) -> None:
        start_dir = str(self._macros_dir) if self._macros_dir is not None else ""
        selected, _ = QFileDialog.getOpenFileName(
            self,
            tr("playlist.call_dialog_title"),
            start_dir,
            "Macros (*.macker *.macker.json *.json)",
        )
        if selected:
            self._path_edit.setText(selected)
            self._cycle_warning_lbl.setVisible(False)

    def _has_cycle_with_current(self, target_path: Path) -> str | None:
        base_dir = (
            self._current_macro_path.parent
            if self._current_macro_path is not None
            else self._macros_dir
        )
        cycles = detect_macro_cycles(
            target_path,
            load_macro,
            macros_dir=self._macros_dir,
        )
        if cycles:
            return " -> ".join(Path(p).name for p in cycles[0])
        if self._current_macro_path is not None:
            cur_resolved = self._current_macro_path.resolve()
            if target_path.resolve() == cur_resolved:
                return f"{cur_resolved.name} -> {cur_resolved.name}"
            # Verifica se o alvo alcança a macro atual
            seen: set[Path] = set()
            stack: list[tuple[Path, list[str]]] = [
                (target_path.resolve(), [cur_resolved.name, target_path.name])
            ]
            while stack:
                node, trail = stack.pop()
                if node in seen:
                    continue
                seen.add(node)
                try:
                    doc = load_macro(node)
                except Exception:
                    continue
                for cm in doc.call_macro_actions:
                    try:
                        nxt = resolve_call_macro_path(
                            cm.macro_path,
                            base_dir=node.parent if base_dir is not None else None,
                            macros_dir=self._macros_dir,
                        )
                    except ValueError:
                        continue
                    if nxt.resolve() == cur_resolved:
                        return " -> ".join([*trail, cur_resolved.name])
                    stack.append((nxt.resolve(), [*trail, nxt.name]))
        return None

    def _on_accept(self) -> None:
        raw = self._path_edit.text().strip()
        base_dir = (
            self._current_macro_path.parent
            if self._current_macro_path is not None
            else self._macros_dir
        )
        try:
            resolved = resolve_call_macro_path(
                raw,
                base_dir=base_dir,
                macros_dir=self._macros_dir,
            )
        except ValueError as exc:
            self._cycle_warning_lbl.setText(str(exc))
            self._cycle_warning_lbl.setVisible(True)
            QMessageBox.warning(self, tr("playlist.call_dialog_title"), str(exc))
            return

        cycle_desc = self._has_cycle_with_current(resolved)
        if cycle_desc:
            msg = tr("playlist.cycle_warning", cycle=cycle_desc)
            self._cycle_warning_lbl.setText(msg)
            self._cycle_warning_lbl.setVisible(True)
            QMessageBox.warning(self, tr("playlist.call_dialog_title"), msg)
            return

        self._resolved_path = str(resolved)
        self.accept()

    def get_action(self) -> CallMacroAction:
        return CallMacroAction(
            macro_path=self._resolved_path or self._path_edit.text().strip(),
            timestamp_ms=int(self._timestamp_spin.value()),
            repeat=int(self._repeat_spin.value()),
            speed=float(self._speed_spin.value()),
        )


class MacroPlaylistDialog(QDialog):
    """Editor e disparador de fila sequencial de macros (.mackerlist.json) (2.3)."""

    play_requested = Signal(object)

    def __init__(
        self,
        playlist: MacroPlaylist | None = None,
        *,
        macros_dir: Path | None = None,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._macros_dir = macros_dir
        self._theme: ThemeName = theme
        initial = (
            MacroPlaylist.from_dict(playlist.to_dict())
            if playlist is not None
            else MacroPlaylist(name=tr("playlist.default_name"))
        )
        self._steps: list[PlaylistStep] = list(initial.steps)

        self.setWindowTitle(tr("playlist.dialog_title"))
        self.setModal(True)
        self.setMinimumSize(560, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        name_lbl = QLabel(tr("playlist.name_label"))
        self._name_edit = QLineEdit(initial.name)
        top_row.addWidget(name_lbl)
        top_row.addWidget(self._name_edit, 1)
        layout.addLayout(top_row)

        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(
            [
                tr("playlist.col_enabled"),
                tr("playlist.col_macro"),
                tr("playlist.col_repeat"),
                tr("playlist.col_speed"),
                tr("playlist.col_delay"),
            ]
        )
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self._table.currentCellChanged.connect(self._on_selected_row_changed)
        layout.addWidget(self._table, 1)

        step_btns = QHBoxLayout()
        step_btns.setSpacing(6)
        self._add_step_btn = QPushButton(tr("playlist.add_step"))
        self._add_step_btn.setObjectName("ghostBtn")
        self._add_step_btn.clicked.connect(self._on_add_step)
        self._remove_step_btn = QPushButton(tr("playlist.remove_step"))
        self._remove_step_btn.setObjectName("ghostBtn")
        self._remove_step_btn.clicked.connect(self._on_remove_step)
        self._up_step_btn = QPushButton(tr("playlist.move_up"))
        self._up_step_btn.setObjectName("ghostBtn")
        self._up_step_btn.clicked.connect(lambda: self._move_step(-1))
        self._down_step_btn = QPushButton(tr("playlist.move_down"))
        self._down_step_btn.setObjectName("ghostBtn")
        self._down_step_btn.clicked.connect(lambda: self._move_step(1))
        self._toggle_step_btn = QPushButton(tr("playlist.toggle_step"))
        self._toggle_step_btn.setObjectName("ghostBtn")
        self._toggle_step_btn.clicked.connect(self._on_toggle_step)
        for btn in (
            self._add_step_btn,
            self._remove_step_btn,
            self._up_step_btn,
            self._down_step_btn,
            self._toggle_step_btn,
        ):
            step_btns.addWidget(btn)
        step_btns.addStretch(1)
        layout.addLayout(step_btns)

        edit_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        self._step_enabled_cb = QCheckBox(tr("playlist.step_enabled"))
        self._step_repeat_spin = QSpinBox()
        self._step_repeat_spin.setRange(1, MAX_CALL_REPEAT)
        self._step_speed_spin = QDoubleSpinBox()
        self._step_speed_spin.setRange(0.1, 10.0)
        self._step_speed_spin.setSingleStep(0.25)
        self._step_speed_spin.setDecimals(2)
        self._step_speed_spin.setSuffix("x")
        self._step_delay_spin = QSpinBox()
        self._step_delay_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._step_delay_spin.setSingleStep(50)
        self._step_delay_spin.setSuffix(" ms")
        edit_host.addWidget(self._step_enabled_cb)
        edit_host.addWidget(
            _inline_pair(QLabel(tr("playlist.col_repeat")), self._step_repeat_spin)
        )
        edit_host.addWidget(
            _inline_pair(QLabel(tr("playlist.col_speed")), self._step_speed_spin)
        )
        edit_host.addWidget(
            _inline_pair(QLabel(tr("playlist.col_delay")), self._step_delay_spin)
        )
        layout.addWidget(edit_host)

        self._step_enabled_cb.toggled.connect(self._on_step_editor_changed)
        self._step_repeat_spin.valueChanged.connect(self._on_step_editor_changed)
        self._step_speed_spin.valueChanged.connect(self._on_step_editor_changed)
        self._step_delay_spin.valueChanged.connect(self._on_step_editor_changed)

        opts_row = QHBoxLayout()
        opts_row.setSpacing(12)
        self._loop_cb = QCheckBox(tr("playlist.loop"))
        self._loop_cb.setChecked(initial.loop)
        self._stop_on_error_cb = QCheckBox(tr("playlist.stop_on_error"))
        self._stop_on_error_cb.setChecked(initial.stop_on_error)
        opts_row.addWidget(self._loop_cb)
        opts_row.addWidget(self._stop_on_error_cb)
        opts_row.addStretch(1)
        layout.addLayout(opts_row)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self._open_btn = QPushButton(tr("playlist.load_btn"))
        self._open_btn.setObjectName("ghostBtn")
        self._open_btn.clicked.connect(self._on_load_playlist)
        self._save_btn = QPushButton(tr("playlist.save_btn"))
        self._save_btn.setObjectName("ghostBtn")
        self._save_btn.clicked.connect(self._on_save_playlist)
        self._play_btn = QPushButton(tr("playlist.play_btn"))
        self._play_btn.setObjectName("playBtn")
        self._play_btn.clicked.connect(self._on_play_playlist)
        self._close_btn = QPushButton(tr("playlist.close_btn"))
        self._close_btn.setObjectName("ghostBtn")
        self._close_btn.clicked.connect(self.reject)
        bottom.addWidget(self._open_btn)
        bottom.addWidget(self._save_btn)
        bottom.addStretch(1)
        bottom.addWidget(self._play_btn)
        bottom.addWidget(self._close_btn)
        layout.addLayout(bottom)

        self._rebuild_table(select_row=0 if self._steps else -1)

    def _rebuild_table(self, *, select_row: int = -1) -> None:
        self._table.blockSignals(True)
        self._table.setRowCount(len(self._steps))
        for row, step in enumerate(self._steps):
            en_item = QTableWidgetItem("✓" if step.enabled else "—")
            en_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            name_item = QTableWidgetItem(Path(step.macro_path).name)
            name_item.setToolTip(step.macro_path)
            rep_item = QTableWidgetItem(f"{step.repeat}×")
            rep_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            spd_item = QTableWidgetItem(f"{step.speed:.2f}x")
            spd_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            del_item = QTableWidgetItem(f"{step.delay_after_ms} ms")
            del_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._table.setItem(row, 0, en_item)
            self._table.setItem(row, 1, name_item)
            self._table.setItem(row, 2, rep_item)
            self._table.setItem(row, 3, spd_item)
            self._table.setItem(row, 4, del_item)
        if 0 <= select_row < len(self._steps):
            self._table.selectRow(select_row)
            self._table.setCurrentCell(select_row, 1)
        elif self._steps:
            self._table.selectRow(0)
            self._table.setCurrentCell(0, 1)
        self._table.blockSignals(False)
        self._sync_step_editor()

    def _sync_step_editor(self) -> None:
        row = self._table.currentRow()
        has_sel = 0 <= row < len(self._steps)
        widgets = (
            self._step_enabled_cb,
            self._step_repeat_spin,
            self._step_speed_spin,
            self._step_delay_spin,
        )
        for w in widgets:
            w.blockSignals(True)
            w.setEnabled(has_sel)
        if has_sel:
            step = self._steps[row]
            self._step_enabled_cb.setChecked(step.enabled)
            self._step_repeat_spin.setValue(step.repeat)
            self._step_speed_spin.setValue(step.speed)
            self._step_delay_spin.setValue(step.delay_after_ms)
        for w in widgets:
            w.blockSignals(False)
        self._remove_step_btn.setEnabled(has_sel)
        self._toggle_step_btn.setEnabled(has_sel)
        self._up_step_btn.setEnabled(has_sel and row > 0)
        self._down_step_btn.setEnabled(has_sel and row < len(self._steps) - 1)
        self._play_btn.setEnabled(any(s.enabled for s in self._steps))

    def _on_selected_row_changed(self, *_args) -> None:
        self._sync_step_editor()

    def _on_step_editor_changed(self) -> None:
        row = self._table.currentRow()
        if not (0 <= row < len(self._steps)):
            return
        step = self._steps[row]
        step.enabled = self._step_enabled_cb.isChecked()
        step.repeat = int(self._step_repeat_spin.value())
        step.speed = float(self._step_speed_spin.value())
        step.delay_after_ms = int(self._step_delay_spin.value())
        self._rebuild_table(select_row=row)

    def _on_add_step(self) -> None:
        start_dir = str(self._macros_dir) if self._macros_dir is not None else ""
        selected, _ = QFileDialog.getOpenFileName(
            self,
            tr("playlist.add_step"),
            start_dir,
            "Macros (*.macker *.macker.json *.json)",
        )
        if not selected:
            return
        try:
            resolved = resolve_call_macro_path(selected, macros_dir=self._macros_dir)
        except ValueError as exc:
            QMessageBox.warning(self, tr("playlist.dialog_title"), str(exc))
            return
        self._steps.append(PlaylistStep(macro_path=str(resolved)))
        self._rebuild_table(select_row=len(self._steps) - 1)

    def _on_remove_step(self) -> None:
        row = self._table.currentRow()
        if not (0 <= row < len(self._steps)):
            return
        self._steps.pop(row)
        self._rebuild_table(select_row=min(row, len(self._steps) - 1))

    def _move_step(self, delta: int) -> None:
        row = self._table.currentRow()
        target = row + delta
        if not (0 <= row < len(self._steps) and 0 <= target < len(self._steps)):
            return
        self._steps[row], self._steps[target] = self._steps[target], self._steps[row]
        self._rebuild_table(select_row=target)

    def _on_toggle_step(self) -> None:
        row = self._table.currentRow()
        if not (0 <= row < len(self._steps)):
            return
        self._steps[row].enabled = not self._steps[row].enabled
        self._rebuild_table(select_row=row)

    def get_playlist(self) -> MacroPlaylist:
        return MacroPlaylist(
            name=self._name_edit.text().strip() or tr("playlist.default_name"),
            steps=[PlaylistStep.from_dict(s.to_dict()) for s in self._steps],
            loop=self._loop_cb.isChecked(),
            stop_on_error=self._stop_on_error_cb.isChecked(),
        )

    def _on_save_playlist(self) -> None:
        start_dir = str(self._macros_dir) if self._macros_dir is not None else ""
        selected, _ = QFileDialog.getSaveFileName(
            self,
            tr("playlist.save_btn"),
            start_dir,
            "Playlists (*.mackerlist.json);;JSON (*.json)",
        )
        if not selected:
            return
        target = Path(selected)
        if not target.name.lower().endswith((".mackerlist.json", ".json")):
            target = target.with_name(f"{target.name}.mackerlist.json")
        try:
            save_playlist(self.get_playlist(), target)
        except Exception as exc:
            QMessageBox.warning(self, tr("playlist.dialog_title"), str(exc))

    def _on_load_playlist(self) -> None:
        start_dir = str(self._macros_dir) if self._macros_dir is not None else ""
        selected, _ = QFileDialog.getOpenFileName(
            self,
            tr("playlist.load_btn"),
            start_dir,
            "Playlists (*.mackerlist.json *.json)",
        )
        if not selected:
            return
        try:
            loaded = load_playlist(selected)
        except Exception as exc:
            QMessageBox.warning(self, tr("playlist.dialog_title"), str(exc))
            return
        self._name_edit.setText(loaded.name)
        self._loop_cb.setChecked(loaded.loop)
        self._stop_on_error_cb.setChecked(loaded.stop_on_error)
        self._steps = list(loaded.steps)
        self._rebuild_table(select_row=0 if self._steps else -1)

    def _on_play_playlist(self) -> None:
        pl = self.get_playlist()
        if not any(s.enabled for s in pl.steps):
            return
        self.play_requested.emit(pl)
        self.accept()


_CHORD_KEY_VKS: dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "lctrl": 0xA2,
    "rctrl": 0xA3,
    "shift": 0x10,
    "lshift": 0xA0,
    "rshift": 0xA1,
    "alt": 0x12,
    "lalt": 0xA4,
    "ralt": 0xA5,
    "win": 0x5B,
    "lwin": 0x5B,
    "rwin": 0x5C,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "bksp": 0x08,
    "del": 0x2E,
    "delete": 0x2E,
    "ins": 0x2D,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pgup": 0x21,
    "pageup": 0x21,
    "pgdn": 0x22,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "capslock": 0x14,
}


def _parse_chord_spec(raw: str) -> list[tuple[int, int, bool, str]]:
    """Converte expressão tipo 'Ctrl+Shift+S' em tuplas (vk, scan, extended, name)."""
    tokens = [tok.strip() for tok in raw.split("+") if tok.strip()]
    if not tokens:
        raise ValueError("empty")
    result: list[tuple[int, int, bool, str]] = []
    for tok in tokens:
        low = tok.lower()
        vk: int | None = None
        if low in _CHORD_KEY_VKS:
            vk = _CHORD_KEY_VKS[low]
        elif len(low) == 1 and "a" <= low <= "z":
            vk = ord(low.upper())
        elif len(low) == 1 and "0" <= low <= "9":
            vk = ord(low)
        elif low.startswith("f") and low[1:].isdigit():
            fnum = int(low[1:])
            if 1 <= fnum <= 24:
                vk = 0x70 + (fnum - 1)
        if vk is None:
            raise ValueError(f"unknown key: {tok}")
        scan = vk_to_scan_code(vk)
        ext = is_extended_vk(vk)
        name = get_key_name(vk, extended=ext) or tok.upper()
        result.append((vk, scan, ext, name))
    return result


class WaitActionDialog(QDialog):
    """Diálogo compacto para criar ou editar uma ação de espera (WaitAction)."""

    def __init__(
        self,
        action: WaitAction | None = None,
        *,
        default_start_ms: int = 0,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._action_id = action.id if action is not None else None
        self.setWindowTitle(tr("macro.wait_dialog_title"))
        self.setModal(True)
        self.setMinimumWidth(340)
        _ = theme

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)
        self._start_spin = QSpinBox()
        self._start_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._start_spin.setSuffix(" ms")
        self._start_spin.setValue(
            action.start_ms if action is not None else max(0, int(default_start_ms))
        )
        self._duration_spin = QSpinBox()
        self._duration_spin.setRange(1, MAX_EVENT_TIME_MS)
        self._duration_spin.setSingleStep(50)
        self._duration_spin.setSuffix(" ms")
        self._duration_spin.setValue(action.duration_ms if action is not None else 500)
        self._jitter_spin = QSpinBox()
        self._jitter_spin.setRange(0, 60_000)
        self._jitter_spin.setSuffix(" ms")
        self._jitter_spin.setValue(action.jitter_ms if action is not None else 0)
        self._label_edit = QLineEdit(action.label if action is not None else "")
        self._label_edit.setPlaceholderText(tr("macro.wait_label_placeholder"))

        form.addRow(tr("inspector.start_ms"), self._start_spin)
        form.addRow(tr("inspector.duration_ms"), self._duration_spin)
        form.addRow(tr("inspector.jitter_ms"), self._jitter_spin)
        form.addRow(tr("inspector.label"), self._label_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_action(self) -> WaitAction:
        kwargs: dict[str, object] = {
            "start_ms": int(self._start_spin.value()),
            "duration_ms": int(self._duration_spin.value()),
            "jitter_ms": int(self._jitter_spin.value()),
            "label": self._label_edit.text().strip(),
        }
        if self._action_id is not None:
            kwargs["id"] = self._action_id
        return WaitAction(**kwargs)  # type: ignore[arg-type]


class SubLoopDialog(QDialog):
    """Diálogo compacto para adicionar um bloco Sub-Loop [início..fim]."""

    def __init__(
        self,
        *,
        default_start_ms: int = 0,
        default_end_ms: int = 1000,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("macro.sub_loop_dialog_title"))
        self.setModal(True)
        self.setMinimumWidth(340)
        t = get_tokens(theme)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)
        self._start_spin = QSpinBox()
        self._start_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._start_spin.setSuffix(" ms")
        self._start_spin.setValue(max(0, int(default_start_ms)))
        self._end_spin = QSpinBox()
        self._end_spin.setRange(1, MAX_EVENT_TIME_MS)
        self._end_spin.setSuffix(" ms")
        self._end_spin.setValue(max(int(default_start_ms) + 100, int(default_end_ms)))
        self._repeats_spin = QSpinBox()
        self._repeats_spin.setRange(1, 1000)
        self._repeats_spin.setValue(2)
        self._label_edit = QLineEdit()
        self._label_edit.setPlaceholderText(tr("macro.sub_loop_label_placeholder"))

        form.addRow(tr("inspector.start_ms"), self._start_spin)
        form.addRow(tr("inspector.end_ms"), self._end_spin)
        form.addRow(tr("inspector.repeats"), self._repeats_spin)
        form.addRow(tr("inspector.label"), self._label_edit)
        layout.addLayout(form)

        self._err_lbl = QLabel(tr("inspector.err_sub_loop_range"))
        self._err_lbl.setStyleSheet(f"color: {t['danger']}; font-size: 11px;")
        self._err_lbl.setVisible(False)
        layout.addWidget(self._err_lbl)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_accept(self) -> None:
        if self._end_spin.value() <= self._start_spin.value():
            self._err_lbl.setVisible(True)
            return
        self.accept()

    def get_block(self) -> SubLoopBlock:
        return SubLoopBlock(
            start_ms=int(self._start_spin.value()),
            end_ms=int(self._end_spin.value()),
            repeats=int(self._repeats_spin.value()),
            label=self._label_edit.text().strip(),
        )


class ChordOrTextDialog(QDialog):
    """Conversor rápido de acorde (Ctrl+Shift+S) ou texto em ações de teclado."""

    def __init__(
        self,
        *,
        default_start_ms: int = 0,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("macro.chord_text_title"))
        self.setModal(True)
        self.setMinimumWidth(400)
        t = get_tokens(theme)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        self._tabs = QTabWidget()

        # Aba Acorde
        chord_page = QWidget()
        c_lay = QVBoxLayout(chord_page)
        c_lay.setSpacing(8)
        c_hint = QLabel(tr("macro.chord_hint"))
        c_hint.setWordWrap(True)
        c_hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        c_lay.addWidget(c_hint)
        c_form = QFormLayout()
        self._chord_edit = QLineEdit()
        self._chord_edit.setPlaceholderText(tr("macro.chord_placeholder"))
        self._chord_start_spin = QSpinBox()
        self._chord_start_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._chord_start_spin.setSuffix(" ms")
        self._chord_start_spin.setValue(max(0, int(default_start_ms)))
        self._chord_dur_spin = QSpinBox()
        self._chord_dur_spin.setRange(10, MAX_EVENT_TIME_MS)
        self._chord_dur_spin.setSuffix(" ms")
        self._chord_dur_spin.setValue(80)
        c_form.addRow(tr("macro.chord_label"), self._chord_edit)
        c_form.addRow(tr("inspector.start_ms"), self._chord_start_spin)
        c_form.addRow(tr("inspector.duration_ms"), self._chord_dur_spin)
        c_lay.addLayout(c_form)
        self._tabs.addTab(chord_page, tr("macro.chord_tab"))

        # Aba Texto
        text_page = QWidget()
        tx_lay = QVBoxLayout(text_page)
        tx_lay.setSpacing(8)
        tx_hint = QLabel(tr("macro.text_conv_hint"))
        tx_hint.setWordWrap(True)
        tx_hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        tx_lay.addWidget(tx_hint)
        tx_form = QFormLayout()
        self._text_edit = QLineEdit()
        self._text_edit.setPlaceholderText(tr("macro.text_conv_placeholder"))
        self._text_start_spin = QSpinBox()
        self._text_start_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._text_start_spin.setSuffix(" ms")
        self._text_start_spin.setValue(max(0, int(default_start_ms)))
        self._text_dur_spin = QSpinBox()
        self._text_dur_spin.setRange(10, 5000)
        self._text_dur_spin.setSuffix(" ms")
        self._text_dur_spin.setValue(40)
        self._text_gap_spin = QSpinBox()
        self._text_gap_spin.setRange(0, 5000)
        self._text_gap_spin.setSuffix(" ms")
        self._text_gap_spin.setValue(25)
        tx_form.addRow(tr("macro.text_conv_label"), self._text_edit)
        tx_form.addRow(tr("inspector.start_ms"), self._text_start_spin)
        tx_form.addRow(tr("inspector.duration_ms"), self._text_dur_spin)
        tx_form.addRow(tr("macro.gap_ms"), self._text_gap_spin)
        tx_lay.addLayout(tx_form)
        self._tabs.addTab(text_page, tr("macro.text_tab"))

        layout.addWidget(self._tabs)

        self._err_lbl = QLabel("")
        self._err_lbl.setWordWrap(True)
        self._err_lbl.setStyleSheet(f"color: {t['danger']}; font-size: 11px;")
        self._err_lbl.setVisible(False)
        layout.addWidget(self._err_lbl)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._parsed_chord: list[tuple[int, int, bool, str]] = []

    def _on_accept(self) -> None:
        self._err_lbl.setVisible(False)
        if self._tabs.currentIndex() == 0:
            try:
                self._parsed_chord = _parse_chord_spec(self._chord_edit.text())
            except ValueError:
                self._err_lbl.setText(tr("macro.chord_invalid"))
                self._err_lbl.setVisible(True)
                return
        else:
            if not self._text_edit.text():
                self._err_lbl.setText(tr("macro.text_conv_empty"))
                self._err_lbl.setVisible(True)
                return
        self.accept()

    def mode(self) -> str:
        return "chord" if self._tabs.currentIndex() == 0 else "text"

    def chord_payload(self) -> tuple[list[tuple[int, int, bool, str]], int, int]:
        return (
            list(self._parsed_chord),
            int(self._chord_start_spin.value()),
            int(self._chord_dur_spin.value()),
        )

    def text_payload(self) -> tuple[str, int, int, int]:
        return (
            self._text_edit.text(),
            int(self._text_start_spin.value()),
            int(self._text_dur_spin.value()),
            int(self._text_gap_spin.value()),
        )


class ShareImportDialog(QDialog):
    """Diálogo para colar e validar um código de compartilhamento MACKER1:."""

    def __init__(
        self,
        *,
        initial_code: str = "",
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("macro.share_import_title"))
        self.setModal(True)
        self.setMinimumWidth(440)
        t = get_tokens(theme)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hint = QLabel(tr("macro.share_import_hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        layout.addWidget(hint)

        self._edit = QPlainTextEdit()
        self._edit.setMinimumHeight(110)
        self._edit.setPlainText(initial_code)
        layout.addWidget(self._edit)

        self._err_lbl = QLabel("")
        self._err_lbl.setWordWrap(True)
        self._err_lbl.setStyleSheet(f"color: {t['danger']}; font-size: 11px;")
        self._err_lbl.setVisible(False)
        layout.addWidget(self._err_lbl)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._decoded: MacroDocument | None = None

    def _on_accept(self) -> None:
        raw = self._edit.toPlainText().strip()
        try:
            self._decoded = decode_macro_share_code(raw)
        except ShareCodecError as exc:
            self._err_lbl.setText(tr("macro.share_import_error", error=str(exc)))
            self._err_lbl.setVisible(True)
            return
        self.accept()

    def decoded_document(self) -> MacroDocument | None:
        return self._decoded


def _inline_pair(*widgets: QWidget, spacing: int = 6) -> QWidget:
    """Agrupa rótulo + controle para quebrarem juntos no FlowLayout."""
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for w in widgets:
        lay.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
    box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return box


class MacroTab(QWidget):
    """Interface responsiva da aba Macro com Live Feed incremental e edição só de teclado."""

    record_requested = Signal()
    append_record_requested = Signal()
    play_requested = Signal()
    dry_run_requested = Signal()
    session_panel_toggled = Signal(bool)
    recent_macro_clicked = Signal(str)
    reset_stats_requested = Signal()
    macro_points_changed = Signal(object)
    new_macro_requested = Signal()
    open_macro_requested = Signal()
    save_macro_requested = Signal()
    library_macro_selected = Signal(str)
    duplicate_macro_requested = Signal(str)
    rename_macro_requested = Signal(str)
    delete_macro_requested = Signal(str)
    open_macros_folder_requested = Signal()
    library_filter_changed = Signal()
    favorite_macro_toggled = Signal(str, bool)
    edit_macro_tags_requested = Signal(str)
    move_macro_category_requested = Signal(str)
    create_category_requested = Signal()
    cards_collapsed_changed = Signal(bool)
    timeline_view_mode_changed = Signal(str)
    timeline_snap_changed = Signal(int)
    coord_mode_changed = Signal(str)
    playlist_play_requested = Signal(object)
    play_from_requested = Signal(int)
    inspector_visibility_changed = Signal(bool)
    filters_changed = Signal()
    document_changed = Signal()
    status_hint = Signal(str)

    _STACK_CARDS_BREAKPOINT = 760

    def __init__(
        self,
        editor: MacroEditorService,
        *,
        hotkey_manager: GlobalHotkeyManager | None = None,
        use_hook_capture: bool = False,
        on_key_capture_state_changed: Callable[[bool], None] | None = None,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._editor = editor
        self._hotkey_manager = hotkey_manager
        self._use_hook_capture = use_hook_capture
        self._on_key_capture_state_changed = on_key_capture_state_changed
        self._theme: ThemeName = theme

        self._hotkeys = HotkeyConfig()
        self._recording = False
        self._countdown_kind: str | None = None
        self._countdown_left = 0
        self._playback_state: PlaybackState = "idle"
        self._external_busy = False
        self._is_busy = False
        self._cards_stacked: bool | None = None
        self._cards_collapsed = False
        self._compact_buttons = False
        self._pending_library_update: tuple[list[LibraryMacroEntry], str | None] | None = None
        self._library_entry_map: dict[str, LibraryMacroEntry] = {}
        self._coord_mode: CoordMode = "absolute"
        self._macros_dir: Path | None = None
        self._current_macro_path: Path | None = None
        self._config_path: Path | None = None
        self._library_meta_path: Path | None = None
        self._last_playlist: MacroPlaylist | None = None
        self._inspector_visible = False
        self._range_selection: tuple[int, int] | None = None
        self._selected_marker_id: str | None = None
        self._selected_sub_loop_id: str | None = None
        self._dry_run_active = False
        self._session_panel_collapsed = True
        self._recent_macros: list[RecentMacroEntry] = []
        self._recent_macro_buttons: list[QPushButton] = []
        self._session_counters = UsageCounters()
        self._total_counters = UsageCounters()
        self._last_emitted_macro_points: list[tuple[int, int, str]] = []
        self._pixel_picker_handler: (
            Callable[
                [Callable[[int, int, int, int, int], None], Callable[[], None]],
                None,
            ]
            | None
        ) = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self._scroll)

        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 4, 4)
        root.setSpacing(10)
        self._scroll.setWidget(body)

        # --- 1. Barra superior adaptativa (FlowContainer: altura real por largura) ---
        self._top_bar_host = FlowContainer(margin=0, h_spacing=8, v_spacing=6)

        self._record_btn = QPushButton("Gravar")
        self._record_btn.setObjectName("recordBtn")
        self._record_btn.setProperty("state", "idle")
        self._record_btn.setIconSize(QSize(14, 14))
        self._record_btn.setMinimumHeight(30)
        self._record_btn.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )
        self._record_btn.clicked.connect(self.record_requested.emit)

        self._append_record_btn = QPushButton("Continuar (+)")
        self._append_record_btn.setObjectName("ghostBtn")
        self._append_record_btn.setMinimumHeight(30)
        self._append_record_btn.setToolTip(
            "Continuar gravando (+) ao final da macro atual (gap de 100 ms)"
        )
        self._append_record_btn.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )
        self._append_record_btn.clicked.connect(self.append_record_requested.emit)

        self._play_btn = QPushButton("Reproduzir")
        self._play_btn.setObjectName("playBtn")
        self._play_btn.setProperty("state", "idle")
        self._play_btn.setIconSize(QSize(14, 14))
        self._play_btn.setMinimumHeight(30)
        self._play_btn.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )
        self._play_btn.clicked.connect(self.play_requested.emit)

        self._dry_run_btn = QPushButton(tr("dry_run.btn"))
        self._dry_run_btn.setObjectName("ghostBtn")
        self._dry_run_btn.setIconSize(QSize(14, 14))
        self._dry_run_btn.setMinimumHeight(30)
        self._dry_run_btn.setToolTip(tr("dry_run.tooltip"))
        self._dry_run_btn.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )
        self._dry_run_btn.clicked.connect(self.dry_run_requested.emit)

        # Seletor da pasta macros/ + gestão rápida [S2]/[S3]/[S5]
        self._library_combo = StableComboBox()
        self._library_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._library_combo.setMinimumContentsLength(10)
        self._library_combo.setMinimumWidth(145)
        self._library_combo.setMaximumWidth(210)
        self._library_combo.setMinimumHeight(28)
        self._library_combo.setToolTip("Macros salvas na pasta macros/ do Macker")
        self._library_combo.addItem("Macros salvas...", "")
        self._library_combo.activated.connect(self._on_library_combo_activated)
        self._library_combo.popup_hidden.connect(self._schedule_pending_library_flush)

        self._duplicate_macro_btn = QPushButton()
        self._duplicate_macro_btn.setObjectName("iconToolBtn")
        self._duplicate_macro_btn.setIconSize(QSize(14, 14))
        self._duplicate_macro_btn.setFixedSize(30, 30)
        self._duplicate_macro_btn.setToolTip("Duplicar macro selecionada na pasta macros/")
        self._duplicate_macro_btn.setEnabled(False)
        self._duplicate_macro_btn.clicked.connect(self._on_duplicate_macro_clicked)

        self._rename_macro_btn = QPushButton()
        self._rename_macro_btn.setObjectName("iconToolBtn")
        self._rename_macro_btn.setIconSize(QSize(14, 14))
        self._rename_macro_btn.setFixedSize(30, 30)
        self._rename_macro_btn.setToolTip("Renomear macro selecionada na pasta macros/")
        self._rename_macro_btn.setEnabled(False)
        self._rename_macro_btn.clicked.connect(self._on_rename_macro_clicked)

        self._delete_macro_btn = QPushButton()
        self._delete_macro_btn.setObjectName("iconToolBtn")
        self._delete_macro_btn.setIconSize(QSize(14, 14))
        self._delete_macro_btn.setFixedSize(30, 30)
        self._delete_macro_btn.setToolTip("Excluir macro selecionada da pasta macros/")
        self._delete_macro_btn.setEnabled(False)
        self._delete_macro_btn.clicked.connect(self._on_delete_macro_clicked)

        self._open_folder_btn = QPushButton()
        self._open_folder_btn.setObjectName("iconToolBtn")
        self._open_folder_btn.setIconSize(QSize(14, 14))
        self._open_folder_btn.setFixedSize(30, 30)
        self._open_folder_btn.setToolTip("Abrir pasta macros/ no Explorer")
        self._open_folder_btn.clicked.connect(self.open_macros_folder_requested.emit)

        library_group = _inline_pair(
            self._library_combo,
            self._duplicate_macro_btn,
            self._rename_macro_btn,
            self._delete_macro_btn,
            self._open_folder_btn,
            spacing=4,
        )

        self._new_btn = QPushButton("Nova")
        self._new_btn.setObjectName("ghostBtn")
        self._new_btn.setIconSize(QSize(15, 15))
        self._new_btn.setMinimumHeight(28)
        self._new_btn.clicked.connect(self.new_macro_requested.emit)

        self._open_btn = QPushButton("Abrir")
        self._open_btn.setObjectName("ghostBtn")
        self._open_btn.setIconSize(QSize(15, 15))
        self._open_btn.setMinimumHeight(28)
        self._open_btn.setToolTip("Abrir ou importar macro da pasta macros/")
        self._open_btn.clicked.connect(self.open_macro_requested.emit)

        self._save_btn = QPushButton("Salvar")
        self._save_btn.setObjectName("ghostBtn")
        self._save_btn.setIconSize(QSize(15, 15))
        self._save_btn.setMinimumHeight(28)
        self._save_btn.setToolTip(
            "Salvar direto na pasta macros/ usando o nome do card Reprodução"
        )
        self._save_btn.clicked.connect(self.save_macro_requested.emit)

        self._toggle_cards_btn = QPushButton("Ocultar cards")
        self._toggle_cards_btn.setObjectName("ghostBtn")
        self._toggle_cards_btn.setCheckable(True)
        self._toggle_cards_btn.setIconSize(QSize(14, 14))
        self._toggle_cards_btn.setMinimumHeight(28)
        self._toggle_cards_btn.setToolTip(
            "Recolher / expandir cards Capturar e Reprodução para ampliar a timeline"
        )
        self._toggle_cards_btn.toggled.connect(self._on_cards_toggle_clicked)

        for w in (
            self._record_btn,
            self._append_record_btn,
            self._play_btn,
            self._dry_run_btn,
            library_group,
            self._new_btn,
            self._open_btn,
            self._save_btn,
            self._toggle_cards_btn,
        ):
            self._top_bar_host.addWidget(w)

        root.addWidget(self._top_bar_host)

        # --- 1b. Faixa compacta de organização da biblioteca (3.2) ---
        self._lib_filter_host = FlowContainer(margin=0, h_spacing=6, v_spacing=4)

        self._category_filter_combo = StableComboBox()
        self._category_filter_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._category_filter_combo.setMinimumContentsLength(10)
        self._category_filter_combo.setMinimumWidth(115)
        self._category_filter_combo.setMaximumWidth(175)
        self._category_filter_combo.setMinimumHeight(26)
        self._category_filter_combo.setToolTip(tr("library.cat_tooltip"))
        self._category_filter_combo.addItem(tr("library.cat_all"), "__all__")
        self._category_filter_combo.addItem(tr("library.cat_root"), "")
        self._category_filter_combo.currentIndexChanged.connect(
            self.library_filter_changed.emit
        )

        self._favorites_only_btn = QPushButton("★")
        self._favorites_only_btn.setObjectName("iconToolBtn")
        self._favorites_only_btn.setCheckable(True)
        self._favorites_only_btn.setFixedSize(28, 26)
        self._favorites_only_btn.setToolTip(tr("library.fav_only_tooltip"))
        self._favorites_only_btn.toggled.connect(self.library_filter_changed.emit)

        self._library_search_edit = QLineEdit()
        self._library_search_edit.setPlaceholderText(tr("library.search_placeholder"))
        self._library_search_edit.setClearButtonEnabled(True)
        self._library_search_edit.setMinimumWidth(110)
        self._library_search_edit.setMaximumWidth(165)
        self._library_search_edit.setMinimumHeight(26)
        self._library_search_edit.setToolTip(tr("library.search_tooltip"))
        self._library_search_edit.textChanged.connect(self.library_filter_changed.emit)

        self._favorite_current_btn = QPushButton("☆")
        self._favorite_current_btn.setObjectName("iconToolBtn")
        self._favorite_current_btn.setCheckable(True)
        self._favorite_current_btn.setFixedSize(28, 26)
        self._favorite_current_btn.setToolTip(tr("library.fav_toggle_tooltip"))
        self._favorite_current_btn.setEnabled(False)
        self._favorite_current_btn.clicked.connect(self._on_favorite_current_clicked)

        self._organize_macro_btn = QPushButton(tr("library.organize_btn"))
        self._organize_macro_btn.setObjectName("ghostBtn")
        self._organize_macro_btn.setMinimumHeight(26)
        self._organize_macro_btn.setToolTip(tr("library.organize_tooltip"))
        self._organize_menu = QMenu(self)
        self._act_edit_tags = self._organize_menu.addAction(
            tr("library.action_edit_tags"), self._on_edit_tags_clicked
        )
        self._act_move_cat = self._organize_menu.addAction(
            tr("library.action_move_category"), self._on_move_category_clicked
        )
        self._organize_menu.addSeparator()
        self._act_new_cat = self._organize_menu.addAction(
            tr("library.action_new_category"), self.create_category_requested.emit
        )
        self._organize_macro_btn.setMenu(self._organize_menu)

        for w in (
            self._category_filter_combo,
            self._favorites_only_btn,
            self._library_search_edit,
            self._favorite_current_btn,
            self._organize_macro_btn,
        ):
            self._lib_filter_host.addWidget(w)

        root.addWidget(self._lib_filter_host)

        # --- 2. Cards adaptativos (2 colunas >= 760 px, empilhados < 760 px, recolhíveis [S1]) ---
        self._cards_container = QWidget()
        self._cards_grid = QGridLayout(self._cards_container)
        self._cards_grid.setContentsMargins(0, 0, 0, 0)
        self._cards_grid.setHorizontalSpacing(10)
        self._cards_grid.setVerticalSpacing(8)

        self._capture_card = QFrame()
        self._capture_card.setObjectName("card")
        cap_layout = QVBoxLayout(self._capture_card)
        cap_layout.setContentsMargins(12, 10, 12, 10)
        cap_layout.setSpacing(8)

        self._cap_title = QLabel(tr("macro.card_capture"))
        self._cap_title.setObjectName("sectionTitle")
        cap_layout.addWidget(self._cap_title)

        self._checks_host = FlowContainer(margin=0, h_spacing=12, v_spacing=6)

        self._cb_keyboard = QCheckBox(tr("macro.filter_keyboard"))
        self._cb_keyboard.setChecked(True)
        self._cb_keyboard.setMinimumHeight(22)
        self._cb_keyboard.setToolTip(tr("macro.filter_keyboard_tooltip"))

        self._cb_mouse_buttons = QCheckBox(tr("macro.filter_mouse_clicks"))
        self._cb_mouse_buttons.setChecked(True)
        self._cb_mouse_buttons.setMinimumHeight(22)
        self._cb_mouse_buttons.setToolTip(tr("macro.filter_mouse_clicks_tooltip"))

        self._cb_mouse_move = QCheckBox(tr("macro.filter_mouse_move"))
        self._cb_mouse_move.setChecked(True)
        self._cb_mouse_move.setMinimumHeight(22)
        self._cb_mouse_move.setToolTip(tr("macro.filter_mouse_move_tooltip"))

        for cb in (self._cb_keyboard, self._cb_mouse_buttons, self._cb_mouse_move):
            cb.stateChanged.connect(self._on_filter_ui_changed)
            self._checks_host.addWidget(cb)
        cap_layout.addWidget(self._checks_host)

        self._throttle_lbl = QLabel(tr("macro.filter_throttle_label"))
        self._throttle_lbl.setObjectName("mutedLabel")
        self._throttle_spin = QSpinBox()
        self._throttle_spin.setRange(0, 500)
        self._throttle_spin.setValue(10)
        self._throttle_spin.setSuffix(" ms")
        self._throttle_spin.setMinimumHeight(28)
        self._throttle_spin.setToolTip(tr("macro.filter_throttle_tooltip"))
        self._throttle_spin.valueChanged.connect(self._on_filter_ui_changed)
        cap_layout.addWidget(_inline_pair(self._throttle_lbl, self._throttle_spin))

        self._playback_card = QFrame()
        self._playback_card.setObjectName("card")
        play_layout = QVBoxLayout(self._playback_card)
        play_layout.setContentsMargins(12, 10, 12, 10)
        play_layout.setSpacing(8)

        self._play_title = QLabel(tr("macro.card_playback"))
        self._play_title.setObjectName("sectionTitle")
        play_layout.addWidget(self._play_title)

        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        self._name_lbl = QLabel(tr("macro.name_label"))
        self._name_lbl.setObjectName("mutedLabel")
        self._name_edit = QLineEdit(tr("macro.new_macro_name"))
        self._name_edit.setMinimumHeight(28)
        self._name_edit.installEventFilter(self)
        self._name_edit.textChanged.connect(self._on_macro_meta_changed)
        name_row.addWidget(self._name_lbl)
        name_row.addWidget(self._name_edit, 1)
        play_layout.addLayout(name_row)

        self._params_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)

        self._spd_lbl = QLabel(tr("macro.speed_label"))
        self._spd_lbl.setObjectName("mutedLabel")
        self._speed_spin = QDoubleSpinBox()
        self._speed_spin.setRange(0.1, 10.0)
        self._speed_spin.setSingleStep(0.25)
        self._speed_spin.setDecimals(2)
        self._speed_spin.setValue(1.0)
        self._speed_spin.setSuffix("x")
        self._speed_spin.setMinimumWidth(72)
        self._speed_spin.setMinimumHeight(28)
        self._speed_spin.valueChanged.connect(self._on_macro_meta_changed)

        self._rep_lbl = QLabel(tr("macro.repeat_label"))
        self._rep_lbl.setObjectName("mutedLabel")
        self._repeat_spin = QSpinBox()
        self._repeat_spin.setRange(1, 100_000)
        self._repeat_spin.setValue(1)
        self._repeat_spin.setMinimumWidth(68)
        self._repeat_spin.setMinimumHeight(28)
        self._repeat_spin.valueChanged.connect(self._on_macro_meta_changed)

        self._infinity_btn = QPushButton()
        self._infinity_btn.setObjectName("infinityBtn")
        self._infinity_btn.setCheckable(True)
        self._infinity_btn.setIconSize(QSize(16, 16))
        self._infinity_btn.setMinimumHeight(28)
        self._infinity_btn.setToolTip(tr("macro.infinity_tooltip"))
        self._infinity_btn.toggled.connect(self._on_infinity_toggled)

        self._delay_lbl = QLabel(tr("macro.delay_label"))
        self._delay_lbl.setObjectName("mutedLabel")
        self._cycle_delay_spin = QSpinBox()
        self._cycle_delay_spin.setRange(0, 600_000)
        self._cycle_delay_spin.setSingleStep(50)
        self._cycle_delay_spin.setSuffix(" ms")
        self._cycle_delay_spin.setMinimumWidth(82)
        self._cycle_delay_spin.setMinimumHeight(28)
        self._cycle_delay_spin.setToolTip(tr("macro.delay_tooltip"))
        self._cycle_delay_spin.valueChanged.connect(self._on_macro_meta_changed)

        self._activation_lbl = QLabel(tr("macro.activation_label"))
        self._activation_lbl.setObjectName("mutedLabel")
        self._activation_combo = StableComboBox()
        self._activation_combo.addItem(tr("macro.activation_toggle"), "toggle")
        self._activation_combo.addItem(tr("macro.activation_hold"), "hold")
        self._activation_combo.setMinimumHeight(28)
        self._activation_combo.setToolTip(tr("macro.activation_tooltip"))
        self._activation_combo.currentIndexChanged.connect(self._on_macro_meta_changed)

        self._params_host.addWidget(_inline_pair(self._spd_lbl, self._speed_spin))
        self._params_host.addWidget(
            _inline_pair(self._rep_lbl, self._repeat_spin, self._infinity_btn)
        )
        self._params_host.addWidget(_inline_pair(self._delay_lbl, self._cycle_delay_spin))
        self._params_host.addWidget(
            _inline_pair(self._activation_lbl, self._activation_combo)
        )
        self._humanize_btn = QPushButton("Humanização...")
        self._humanize_btn.setObjectName("ghostBtn")
        self._humanize_btn.setMinimumHeight(28)
        self._humanize_btn.clicked.connect(self._on_open_humanization_dialog)
        self._humanize_lbl = QLabel("Desligada")
        self._humanize_lbl.setObjectName("mutedLabel")
        self._params_host.addWidget(
            _inline_pair(self._humanize_btn, self._humanize_lbl)
        )
        play_layout.addWidget(self._params_host)

        self._apply_cards_layout(stacked=False)
        root.addWidget(self._cards_container)

        # Banner sutil exibido somente quando a macro está bloqueada (somente leitura)
        self._lock_banner = QFrame()
        self._lock_banner.setObjectName("card")
        lb_lay = QHBoxLayout(self._lock_banner)
        lb_lay.setContentsMargins(12, 6, 12, 6)
        lb_lay.setSpacing(8)
        self._lock_banner_label = QLabel(tr("macro.lock_banner"))
        self._lock_banner_label.setObjectName("mutedLabel")
        self._lock_banner_btn = QPushButton(tr("macro.unlock_btn"))
        self._lock_banner_btn.setObjectName("ghostBtn")
        self._lock_banner_btn.setMinimumHeight(24)
        self._lock_banner_btn.clicked.connect(self.toggle_lock)
        lb_lay.addWidget(self._lock_banner_label, 1)
        lb_lay.addWidget(self._lock_banner_btn)
        self._lock_banner.setVisible(False)
        root.addWidget(self._lock_banner)

        # --- 3. Card da Timeline Virtualizada (FlowContainer na toolbar + edição em lote [F3]) ---
        timeline_card = QFrame()
        timeline_card.setObjectName("card")
        tl_layout = QVBoxLayout(timeline_card)
        tl_layout.setContentsMargins(12, 10, 12, 10)
        tl_layout.setSpacing(8)

        self._toolbar_host = FlowContainer(margin=0, h_spacing=6, v_spacing=6)

        self._add_key_btn = QPushButton(tr("macro.add_key"))
        self._add_key_btn.setObjectName("iconToolBtn")
        self._add_key_btn.setToolTip(tr("macro.add_key_tooltip"))
        self._add_key_btn.clicked.connect(self._on_add_key)

        self._add_action_btn = QPushButton(tr("macro.add_action"))
        self._add_action_btn.setObjectName("iconToolBtn")
        self._add_action_btn.setToolTip(tr("macro.add_action_tooltip"))
        self._add_action_menu = QMenu(self)
        self._act_add_pixel_wait = self._add_action_menu.addAction(
            tr("pixel.menu_add"), self._on_add_pixel_wait
        )
        self._act_add_text_action = self._add_action_menu.addAction(
            tr("text_action.menu_add"), self._on_add_text_action
        )
        self._act_add_call_macro = self._add_action_menu.addAction(
            tr("playlist.menu_call_macro"), self._on_add_call_macro
        )
        self._add_action_menu.addSeparator()
        self._act_add_wait = self._add_action_menu.addAction(
            tr("macro.menu_add_wait"), self.add_wait_dialog
        )
        self._act_add_sub_loop = self._add_action_menu.addAction(
            tr("macro.menu_add_sub_loop"), self.add_sub_loop_dialog
        )
        self._act_add_marker = self._add_action_menu.addAction(
            tr("macro.menu_add_marker"),
            self._on_add_marker_at_playhead,
        )
        self._add_action_menu.addSeparator()
        self._act_chord_text = self._add_action_menu.addAction(
            tr("macro.menu_chord_text"), self.open_chord_text_dialog
        )
        self._act_staircase = self._add_action_menu.addAction(
            tr("macro.menu_staircase"), self._on_staircase_dialog
        )
        self._act_stretch = self._add_action_menu.addAction(
            tr("macro.menu_stretch"), self._on_stretch_dialog
        )
        self._add_action_btn.setMenu(self._add_action_menu)

        self._playlist_btn = QPushButton(tr("playlist.open_btn"))
        self._playlist_btn.setObjectName("iconToolBtn")
        self._playlist_btn.setToolTip(tr("playlist.open_tooltip"))
        self._playlist_btn.clicked.connect(self.open_playlist_dialog)

        self._coord_mode_btn = QPushButton(tr("coord.badge_absolute"))
        self._coord_mode_btn.setObjectName("iconToolBtn")
        self._coord_mode_btn.setCheckable(True)
        self._coord_mode_btn.setChecked(False)
        self._coord_mode_btn.setToolTip(tr("coord.toggle_tooltip"))
        self._coord_mode_btn.clicked.connect(self._on_coord_mode_toggled)

        self._edit_key_btn = QPushButton(tr("macro.edit_key"))
        self._edit_key_btn.setObjectName("iconToolBtn")
        self._edit_key_btn.setToolTip(tr("macro.edit_key_tooltip"))
        self._edit_key_btn.clicked.connect(self._on_edit_selected)

        self._up_btn = QPushButton()
        self._up_btn.setObjectName("iconToolBtn")
        self._up_btn.setToolTip(tr("macro.up_tooltip"))
        self._up_btn.clicked.connect(self._on_move_up)

        self._down_btn = QPushButton()
        self._down_btn.setObjectName("iconToolBtn")
        self._down_btn.setToolTip(tr("macro.down_tooltip"))
        self._down_btn.clicked.connect(self._on_move_down)

        self._undo_btn = QPushButton()
        self._undo_btn.setObjectName("iconToolBtn")
        self._undo_btn.setToolTip(tr("macro.undo_tooltip"))
        self._undo_btn.clicked.connect(self._on_undo)

        self._redo_btn = QPushButton()
        self._redo_btn.setObjectName("iconToolBtn")
        self._redo_btn.setToolTip(tr("macro.redo_tooltip"))
        self._redo_btn.clicked.connect(self._on_redo)

        self._trim_btn = QPushButton(tr("macro.trim"))
        self._trim_btn.setObjectName("iconToolBtn")
        self._trim_btn.setToolTip(tr("macro.trim_tooltip"))
        self._trim_btn.clicked.connect(self._on_trim_silence)

        self._simplify_mouse_btn = QPushButton(tr("macro.simplify"))
        self._simplify_mouse_btn.setObjectName("iconToolBtn")
        self._simplify_mouse_btn.setToolTip(tr("macro.simplify_tooltip"))
        self._simplify_mouse_btn.clicked.connect(self._on_simplify_mouse)

        self._shift_btn = QPushButton(tr("macro.shift"))
        self._shift_btn.setObjectName("iconToolBtn")
        self._shift_btn.setToolTip(tr("macro.shift_tooltip"))
        self._shift_btn.clicked.connect(self._on_shift_selected)

        self._remove_all_key_btn = QPushButton(tr("macro.remove_all_key"))
        self._remove_all_key_btn.setObjectName("iconToolBtn")
        self._remove_all_key_btn.setToolTip(tr("macro.remove_all_key_tooltip"))
        self._remove_all_key_btn.clicked.connect(self._on_delete_all_of_selected_key)

        self._delete_btn = QPushButton(tr("macro.delete"))
        self._delete_btn.setObjectName("iconToolBtn")
        self._delete_btn.setToolTip(tr("macro.delete_tooltip"))
        self._delete_btn.clicked.connect(self._on_delete_selected)

        self._lock_btn = QPushButton(tr("macro.lock_btn"))
        self._lock_btn.setObjectName("iconToolBtn")
        self._lock_btn.setCheckable(True)
        self._lock_btn.setToolTip(tr("macro.lock_tooltip"))
        self._lock_btn.clicked.connect(self.toggle_lock)

        self._inspector_btn = QPushButton(tr("macro.inspector_btn"))
        self._inspector_btn.setObjectName("iconToolBtn")
        self._inspector_btn.setCheckable(True)
        self._inspector_btn.setToolTip(tr("macro.inspector_tooltip"))
        self._inspector_btn.toggled.connect(self._on_inspector_toggle_clicked)

        self._more_tools_btn = QPushButton(tr("macro.more_tools_btn"))
        self._more_tools_btn.setObjectName("iconToolBtn")
        self._more_tools_btn.setToolTip(tr("macro.more_tools_tooltip"))
        self._more_tools_menu = QMenu(self)
        self._act_share_copy = self._more_tools_menu.addAction(
            tr("macro.menu_share_copy"), self.copy_share_code
        )
        self._act_share_import = self._more_tools_menu.addAction(
            tr("macro.menu_share_import"), self.import_share_code
        )
        self._more_tools_menu.addSeparator()
        self._act_templates = self._more_tools_menu.addAction(
            tr("macro.menu_templates"), self.open_templates_dialog
        )
        self._act_pack = self._more_tools_menu.addAction(
            tr("macro.menu_pack"), self.open_pack_dialog
        )
        self._act_backups = self._more_tools_menu.addAction(
            tr("macro.menu_backups"), self.open_backup_dialog
        )
        self._more_tools_menu.addSeparator()
        self._act_range_cut = self._more_tools_menu.addAction(
            tr("macro.menu_range_cut"), self._on_cut_range
        )
        self._act_range_dup = self._more_tools_menu.addAction(
            tr("macro.menu_range_duplicate"), self._on_duplicate_range
        )
        self._act_range_export = self._more_tools_menu.addAction(
            tr("macro.menu_range_export"), self._on_export_range
        )
        self._act_range_cut.setEnabled(False)
        self._act_range_dup.setEnabled(False)
        self._act_range_export.setEnabled(False)
        self._more_tools_btn.setMenu(self._more_tools_menu)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Filtrar tecla...")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setFixedWidth(132)
        self._search_edit.setMinimumHeight(28)
        self._search_edit.installEventFilter(self)
        self._search_edit.textChanged.connect(self._on_search_changed)

        self._cb_keyboard_only = QCheckBox("Só teclado")
        self._cb_keyboard_only.setMinimumHeight(22)
        self._cb_keyboard_only.stateChanged.connect(self._on_keyboard_only_toggled)

        # Toggle compacto Tabela | Timeline (v3.4.0 - 3.1)
        view_box = QWidget()
        vb_lay = QHBoxLayout(view_box)
        vb_lay.setContentsMargins(0, 0, 0, 0)
        vb_lay.setSpacing(2)
        self._view_table_btn = QPushButton(tr("timeline_canvas.view_table"))
        self._view_table_btn.setObjectName("pipSwitchBtn")
        self._view_table_btn.setCheckable(True)
        self._view_table_btn.setChecked(True)
        self._view_table_btn.setProperty("active", "true")
        self._view_table_btn.setMinimumHeight(26)
        self._view_table_btn.setToolTip(tr("timeline_canvas.view_toggle_tooltip"))
        self._view_table_btn.clicked.connect(
            lambda: self.set_timeline_view_mode("table", emit=True)
        )
        self._view_timeline_btn = QPushButton(tr("timeline_canvas.view_timeline"))
        self._view_timeline_btn.setObjectName("pipSwitchBtn")
        self._view_timeline_btn.setCheckable(True)
        self._view_timeline_btn.setChecked(False)
        self._view_timeline_btn.setProperty("active", "false")
        self._view_timeline_btn.setMinimumHeight(26)
        self._view_timeline_btn.setToolTip(tr("timeline_canvas.view_toggle_tooltip"))
        self._view_timeline_btn.clicked.connect(
            lambda: self.set_timeline_view_mode("timeline", emit=True)
        )
        vb_lay.addWidget(self._view_table_btn)
        vb_lay.addWidget(self._view_timeline_btn)

        for btn in (
            self._add_key_btn,
            self._add_action_btn,
            self._playlist_btn,
            self._coord_mode_btn,
            self._edit_key_btn,
            self._up_btn,
            self._down_btn,
            self._undo_btn,
            self._redo_btn,
            self._trim_btn,
            self._simplify_mouse_btn,
            self._shift_btn,
            self._remove_all_key_btn,
            self._delete_btn,
            self._lock_btn,
            self._inspector_btn,
            self._more_tools_btn,
        ):
            btn.setIconSize(QSize(14, 14))
            btn.setMinimumHeight(28)
            self._toolbar_host.addWidget(btn)

        self._toolbar_host.addWidget(self._search_edit)
        self._toolbar_host.addWidget(self._cb_keyboard_only)
        self._toolbar_host.addWidget(view_box)
        tl_layout.addWidget(self._toolbar_host)

        self._model = TimelineTableModel(theme=theme, parent=self)
        self._bar_delegate = TimelineBarDelegate(theme=theme, parent=self)

        self._table = QTableView()
        self._table.setModel(self._model)
        self._table.setItemDelegateForColumn(5, self._bar_delegate)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(28)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.setMinimumHeight(180)

        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(2, 190)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)

        self._table.selectionModel().selectionChanged.connect(
            self._on_table_selection_changed
        )
        self._table.doubleClicked.connect(self._on_row_double_clicked)

        # Página 1: Timeline Visual (Piano Roll / Gantt em QPainter puro)
        self._timeline_page = QWidget()
        tp_lay = QVBoxLayout(self._timeline_page)
        tp_lay.setContentsMargins(0, 0, 0, 0)
        tp_lay.setSpacing(6)

        tp_bar = QHBoxLayout()
        tp_bar.setContentsMargins(0, 0, 0, 0)
        tp_bar.setSpacing(6)
        self._tl_zoom_out_btn = QPushButton("-")
        self._tl_zoom_out_btn.setObjectName("iconToolBtn")
        self._tl_zoom_out_btn.setFixedWidth(28)
        self._tl_zoom_out_btn.setToolTip(tr("timeline_canvas.zoom_out_tooltip"))
        self._tl_zoom_in_btn = QPushButton("+")
        self._tl_zoom_in_btn.setObjectName("iconToolBtn")
        self._tl_zoom_in_btn.setFixedWidth(28)
        self._tl_zoom_in_btn.setToolTip(tr("timeline_canvas.zoom_in_tooltip"))
        self._tl_zoom_fit_btn = QPushButton(tr("timeline_canvas.zoom_fit"))
        self._tl_zoom_fit_btn.setObjectName("ghostBtn")
        self._tl_snap_cb = QCheckBox(tr("timeline_canvas.snap_label"))
        self._tl_snap_cb.setChecked(True)
        self._tl_snap_cb.setToolTip(tr("timeline_canvas.snap_tooltip"))
        self._tl_play_from_btn = QPushButton(tr("macro.play_from_btn"))
        self._tl_play_from_btn.setObjectName("ghostBtn")
        self._tl_play_from_btn.setToolTip(tr("macro.play_from_tooltip"))
        self._tl_play_from_btn.clicked.connect(self._on_play_from_button_clicked)
        tp_bar.addWidget(self._tl_zoom_out_btn)
        tp_bar.addWidget(self._tl_zoom_in_btn)
        tp_bar.addWidget(self._tl_zoom_fit_btn)
        tp_bar.addWidget(self._tl_snap_cb)
        tp_bar.addWidget(self._tl_play_from_btn)
        tp_bar.addStretch(1)
        tp_lay.addLayout(tp_bar)

        self._timeline_canvas = TimelineCanvasWidget(theme=theme, parent=self._timeline_page)
        self._timeline_canvas.setMinimumHeight(180)
        self._tl_zoom_out_btn.clicked.connect(self._timeline_canvas.zoom_out)
        self._tl_zoom_in_btn.clicked.connect(self._timeline_canvas.zoom_in)
        self._tl_zoom_fit_btn.clicked.connect(self._timeline_canvas.zoom_to_fit)
        self._tl_snap_cb.toggled.connect(self._on_timeline_snap_toggled)
        self._timeline_canvas.selection_changed.connect(
            self._on_canvas_selection_changed
        )
        self._timeline_canvas.timing_committed.connect(
            self._on_canvas_timing_committed
        )
        self._timeline_canvas.multi_shift_committed.connect(
            self._on_canvas_multi_shift_committed
        )
        self._timeline_canvas.action_activated.connect(
            self._on_canvas_action_activated
        )
        self._timeline_canvas.read_only_hint.connect(self.status_hint.emit)
        self._timeline_canvas.delete_requested.connect(self._on_delete_selected)
        self._timeline_canvas.play_from_requested.connect(
            self._on_canvas_play_from_requested
        )
        self._timeline_canvas.range_changed.connect(self._on_canvas_range_changed)
        self._timeline_canvas.marker_selected.connect(self._on_canvas_marker_selected)
        self._timeline_canvas.sub_loop_selected.connect(
            self._on_canvas_sub_loop_selected
        )
        self._timeline_canvas.marker_add_requested.connect(self.add_marker_at)
        tp_lay.addWidget(self._timeline_canvas, 1)

        self._timeline_stack = QStackedWidget()
        self._timeline_stack.addWidget(self._table)
        self._timeline_stack.addWidget(self._timeline_page)
        self._syncing_selection = False

        self._tl_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._tl_splitter.setChildrenCollapsible(False)
        self._tl_splitter.addWidget(self._timeline_stack)
        self._inspector_panel = ActionInspectorPanel(
            theme=theme, parent=self._tl_splitter
        )
        self._inspector_panel.setVisible(False)
        self._inspector_panel.notes_changed.connect(self._on_inspector_notes_changed)
        self._inspector_panel.keyboard_updated.connect(
            self._on_inspector_keyboard_updated
        )
        self._inspector_panel.wait_updated.connect(self._on_inspector_wait_updated)
        self._inspector_panel.sub_loop_updated.connect(
            self._on_inspector_sub_loop_updated
        )
        self._inspector_panel.sub_loop_deleted.connect(
            self._on_inspector_sub_loop_deleted
        )
        self._inspector_panel.marker_updated.connect(self._on_inspector_marker_updated)
        self._inspector_panel.marker_deleted.connect(self._on_inspector_marker_deleted)
        self._inspector_panel.staircase_requested.connect(self._on_staircase_selected)
        self._inspector_panel.stretch_requested.connect(self._on_stretch_selected)
        self._inspector_panel.shift_requested.connect(self._on_shift_selected_delta)
        self._tl_splitter.addWidget(self._inspector_panel)
        self._tl_splitter.setStretchFactor(0, 1)
        self._tl_splitter.setStretchFactor(1, 0)
        tl_layout.addWidget(self._tl_splitter, 1)

        self._summary_label = QLabel("Teclado: 0  •  Mouse: 0  •  Duração: 0 ms")
        self._summary_label.setObjectName("mutedLabel")
        self._summary_label.setWordWrap(True)
        tl_layout.addWidget(self._summary_label)

        root.addWidget(timeline_card, 1)

        # --- Painel colapsável "Recentes & Sessão" (5.8) ---
        self._session_panel = QFrame()
        self._session_panel.setObjectName("card")
        sp_layout = QVBoxLayout(self._session_panel)
        sp_layout.setContentsMargins(10, 8, 10, 8)
        sp_layout.setSpacing(6)

        sp_header = QHBoxLayout()
        sp_header.setContentsMargins(0, 0, 0, 0)
        sp_header.setSpacing(6)

        self._session_toggle_btn = QPushButton()
        self._session_toggle_btn.setObjectName("ghostBtn")
        self._session_toggle_btn.setCheckable(True)
        self._session_toggle_btn.setChecked(not self._session_panel_collapsed)
        self._session_toggle_btn.clicked.connect(self.toggle_session_panel)

        self._stats_reset_btn = QPushButton(tr("stats.reset_btn"))
        self._stats_reset_btn.setObjectName("ghostBtn")
        self._stats_reset_btn.setVisible(not self._session_panel_collapsed)
        self._stats_reset_btn.clicked.connect(self.reset_stats_requested.emit)

        sp_header.addWidget(self._session_toggle_btn)
        sp_header.addStretch(1)
        sp_header.addWidget(self._stats_reset_btn)
        sp_layout.addLayout(sp_header)

        self._session_body = QWidget()
        sb_layout = QVBoxLayout(self._session_body)
        sb_layout.setContentsMargins(0, 2, 0, 0)
        sb_layout.setSpacing(6)

        self._recent_macros_host = FlowContainer(margin=0, h_spacing=6, v_spacing=4)
        sb_layout.addWidget(self._recent_macros_host)

        self._stats_metrics_lbl = QLabel()
        self._stats_metrics_lbl.setObjectName("mutedLabel")
        self._stats_metrics_lbl.setWordWrap(True)
        sb_layout.addWidget(self._stats_metrics_lbl)

        self._session_body.setVisible(not self._session_panel_collapsed)
        sp_layout.addWidget(self._session_body)
        root.addWidget(self._session_panel)

        # Atalhos locais do editor (escopo restrito à MacroTab / tabela)
        self._undo_shortcut = QShortcut(QKeySequence.StandardKey.Undo, self)
        self._undo_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._undo_shortcut.activated.connect(self._on_undo_shortcut)

        self._redo_shortcut = QShortcut(QKeySequence.StandardKey.Redo, self)
        self._redo_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._redo_shortcut.activated.connect(self._on_redo_shortcut)

        self._delete_shortcut = QShortcut(QKeySequence("Delete"), self._table)
        self._delete_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._delete_shortcut.activated.connect(self._on_delete_shortcut)

        self._chord_shortcut = QShortcut(QKeySequence("Ctrl+Shift+S"), self)
        self._chord_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._chord_shortcut.activated.connect(self._on_chord_shortcut)

        self.apply_theme(theme)
        self._refresh_action_buttons()
        self._update_edit_buttons()
        self._refresh_session_panel_header()
        self._rebuild_recent_macro_buttons()
        self._refresh_usage_stats_labels()
        self._update_dry_run_enabled()

    # --- Layout Responsivo ---

    def _apply_cards_layout(self, *, stacked: bool) -> None:
        if self._cards_stacked == stacked:
            return
        self._cards_stacked = stacked
        self._cards_grid.removeWidget(self._capture_card)
        self._cards_grid.removeWidget(self._playback_card)
        if stacked:
            self._cards_grid.addWidget(self._capture_card, 0, 0)
            self._cards_grid.addWidget(self._playback_card, 1, 0)
            self._cards_grid.setColumnStretch(0, 1)
            self._cards_grid.setColumnStretch(1, 0)
        else:
            self._cards_grid.addWidget(self._capture_card, 0, 0)
            self._cards_grid.addWidget(self._playback_card, 0, 1)
            self._cards_grid.setColumnStretch(0, 5)
            self._cards_grid.setColumnStretch(1, 6)

    def _sync_flow_containers(self) -> None:
        for host in (
            self._top_bar_host,
            self._lib_filter_host,
            self._checks_host,
            self._params_host,
            self._toolbar_host,
        ):
            host.sync_height()
        if not self._session_panel_collapsed:
            self._recent_macros_host.sync_height()

    def set_cards_collapsed(self, collapsed: bool, *, emit: bool = False) -> None:
        state = bool(collapsed)
        self._cards_collapsed = state
        self._cards_container.setVisible(not state)
        self._toggle_cards_btn.blockSignals(True)
        self._toggle_cards_btn.setChecked(state)
        self._toggle_cards_btn.blockSignals(False)
        self._update_cards_toggle_visuals()
        self._sync_flow_containers()
        if emit:
            self.cards_collapsed_changed.emit(state)

    def is_cards_collapsed(self) -> bool:
        return self._cards_collapsed

    def _on_cards_toggle_clicked(self, checked: bool) -> None:
        self.set_cards_collapsed(checked, emit=True)

    def _update_cards_toggle_visuals(self) -> None:
        t = get_tokens(self._theme)
        fg = t["text"]
        if self._cards_collapsed:
            self._toggle_cards_btn.setText(tr("macro.cards_show"))
            self._toggle_cards_btn.setIcon(make_icon("chevron_down", fg, 14))
        else:
            self._toggle_cards_btn.setText(tr("macro.cards_hide"))
            self._toggle_cards_btn.setIcon(make_icon("chevron_up", fg, 14))

    def get_macro_name(self) -> str:
        return self._name_edit.text().strip() or tr("macro.new_macro_name")

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        vw = self._scroll.viewport().width()
        w = vw if vw > 0 else event.size().width()
        self._apply_cards_layout(stacked=(w < self._STACK_CARDS_BREAKPOINT))
        compact_btns = w < 620
        if compact_btns != self._compact_buttons:
            self._compact_buttons = compact_btns
            self._refresh_action_buttons()
        self._sync_flow_containers()

    # --- Tema & Ícones ---

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        t = get_tokens(theme)
        fg = t["text"]
        self._model.set_theme(theme)
        self._bar_delegate.set_theme(theme)
        self._timeline_canvas.set_theme(theme)
        self._inspector_panel.apply_theme(theme)

        self._duplicate_macro_btn.setIcon(make_icon("copy", fg, 14))
        self._rename_macro_btn.setIcon(make_icon("edit", fg, 14))
        self._delete_macro_btn.setIcon(make_icon("trash", fg, 14))
        self._open_folder_btn.setIcon(make_icon("folder_open", fg, 14))
        self._new_btn.setIcon(make_icon("file_new", fg, 15))
        self._open_btn.setIcon(make_icon("folder", fg, 15))
        self._save_btn.setIcon(make_icon("save", fg, 15))
        self._add_key_btn.setIcon(make_icon("plus", fg, 14))
        self._add_action_btn.setIcon(make_icon("plus", fg, 14))
        self._playlist_btn.setIcon(make_icon("library", fg, 14))
        self._coord_mode_btn.setIcon(make_icon("target", fg, 14))
        self._edit_key_btn.setIcon(make_icon("edit", fg, 14))
        self._up_btn.setIcon(make_icon("up", fg, 14))
        self._down_btn.setIcon(make_icon("down", fg, 14))
        self._undo_btn.setIcon(make_icon("undo", fg, 14))
        self._redo_btn.setIcon(make_icon("redo", fg, 14))
        self._trim_btn.setIcon(make_icon("trim", fg, 14))
        self._shift_btn.setIcon(make_icon("shift_time", fg, 14))
        self._remove_all_key_btn.setIcon(make_icon("clear", fg, 14))
        self._delete_btn.setIcon(make_icon("trash", fg, 14))
        self._inspector_btn.setIcon(make_icon("sidebar", fg, 14))
        self._more_tools_btn.setIcon(make_icon("command", fg, 14))
        self._update_lock_visuals()
        self._update_cards_toggle_visuals()
        self._update_infinity_icon()
        self._refresh_action_buttons()
        self._refresh_dry_run_button()

    def _update_infinity_icon(self) -> None:
        t = get_tokens(self._theme)
        color = t["accent_fg"] if self._infinity_btn.isChecked() else t["text_muted"]
        self._infinity_btn.setIcon(make_icon("infinity", color, 16))

    # --- Pasta macros/ & Gestão Rápida [S2]/[S3] ---

    def _current_library_path(self) -> str:
        return str(self._library_combo.currentData() or "")

    def _update_library_action_buttons(self) -> None:
        has_sel = bool(self._current_library_path())
        self._duplicate_macro_btn.setEnabled((not self._is_busy) and has_sel)
        self._rename_macro_btn.setEnabled((not self._is_busy) and has_sel)
        self._delete_macro_btn.setEnabled((not self._is_busy) and has_sel)

    @staticmethod
    def _norm_path(path: str | None) -> str:
        if not path:
            return ""
        try:
            return str(Path(path).resolve()).lower()
        except OSError:
            return str(path).lower()

    def _schedule_pending_library_flush(self) -> None:
        if self._pending_library_update is not None:
            QTimer.singleShot(0, self._flush_pending_library_update)

    def _flush_pending_library_update(self) -> None:
        if self._pending_library_update is None or self._library_combo.is_popup_open():
            return
        entries, current_path = self._pending_library_update
        self._pending_library_update = None
        self.set_library_entries(entries, current_path=current_path)

    def set_library_entries(
        self, entries: list[LibraryMacroEntry], *, current_path: str | None = None
    ) -> None:
        if self._library_combo.is_popup_open():
            self._pending_library_update = (list(entries), current_path)
            return
        self._pending_library_update = None

        self._library_entry_map = {str(e.path): e for e in entries}
        desired: list[tuple[str, str]] = [(tr("library.placeholder"), "")]
        selected_idx = 0
        norm_current = self._norm_path(current_path)
        for entry in entries:
            pstr = str(entry.path)
            if entry.favorite or entry.category:
                fav_prefix = "★ " if entry.favorite else ""
                cat_prefix = f"[{entry.category}] " if entry.category else ""
                label = f"{fav_prefix}{cat_prefix}{entry.name}"
            else:
                label = entry.name
            desired.append((label, pstr))
            if norm_current and self._norm_path(pstr) == norm_current:
                selected_idx = len(desired) - 1

        current_items = [
            (self._library_combo.itemText(i), str(self._library_combo.itemData(i) or ""))
            for i in range(self._library_combo.count())
        ]
        if current_items != desired or self._library_combo.currentIndex() != selected_idx:
            self._library_combo.blockSignals(True)
            if current_items != desired:
                self._library_combo.clear()
                for idx, (label, data) in enumerate(desired):
                    self._library_combo.addItem(label, data)
                    if data and data in self._library_entry_map:
                        ent = self._library_entry_map[data]
                        if ent.tags:
                            self._library_combo.setItemData(
                                idx,
                                f"Tags: {', '.join(ent.tags)}",
                                Qt.ItemDataRole.ToolTipRole,
                            )
            self._library_combo.setCurrentIndex(selected_idx)
            self._library_combo.blockSignals(False)
        self._update_library_action_buttons()
        self._sync_favorite_button_state()

    def get_library_filters(self) -> tuple[str | None, bool, str]:
        """Retorna (category | None, favorites_only, query)."""
        cat_data = self._category_filter_combo.currentData()
        category: str | None = None if cat_data in (None, "__all__") else str(cat_data)
        return (
            category,
            self._favorites_only_btn.isChecked(),
            self._library_search_edit.text().strip(),
        )

    def set_library_categories(
        self, categories: list[str], *, select_category: str | None = None
    ) -> None:
        cur = (
            select_category
            if select_category is not None
            else self._category_filter_combo.currentData()
        )
        desired: list[tuple[str, str]] = [
            (tr("library.cat_all"), "__all__"),
            (tr("library.cat_root"), ""),
            *((c, c) for c in categories),
        ]
        existing = [
            (
                self._category_filter_combo.itemText(i),
                str(self._category_filter_combo.itemData(i)),
            )
            for i in range(self._category_filter_combo.count())
        ]
        if existing != desired:
            self._category_filter_combo.blockSignals(True)
            self._category_filter_combo.clear()
            for label, val in desired:
                self._category_filter_combo.addItem(label, val)
            idx = self._category_filter_combo.findData(
                "__all__" if cur is None else cur
            )
            self._category_filter_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self._category_filter_combo.blockSignals(False)
        elif select_category is not None:
            idx = self._category_filter_combo.findData(
                "__all__" if select_category == "__all__" else select_category
            )
            self._category_filter_combo.blockSignals(True)
            self._category_filter_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self._category_filter_combo.blockSignals(False)

    def set_selected_library_category(self, category: str | None) -> None:
        target = "__all__" if not category else category
        idx = self._category_filter_combo.findData(target)
        self._category_filter_combo.blockSignals(True)
        self._category_filter_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._category_filter_combo.blockSignals(False)

    def _sync_favorite_button_state(self) -> None:
        path_str = self._current_library_path()
        ent = self._library_entry_map.get(path_str) if path_str else None
        is_fav = bool(ent.favorite) if ent is not None else False
        has_sel = bool(path_str) and not self._is_busy
        self._favorite_current_btn.setEnabled(has_sel)
        self._favorite_current_btn.blockSignals(True)
        self._favorite_current_btn.setChecked(is_fav)
        self._favorite_current_btn.setText("★" if is_fav else "☆")
        self._favorite_current_btn.blockSignals(False)
        self._act_edit_tags.setEnabled(has_sel)
        self._act_move_cat.setEnabled(has_sel)

    def _on_favorite_current_clicked(self, checked: bool) -> None:
        path_str = self._current_library_path()
        if path_str and not self._is_busy:
            self._favorite_current_btn.setText("★" if checked else "☆")
            self.favorite_macro_toggled.emit(path_str, bool(checked))

    def _on_edit_tags_clicked(self) -> None:
        path_str = self._current_library_path()
        if path_str and not self._is_busy:
            self.edit_macro_tags_requested.emit(path_str)

    def _on_move_category_clicked(self) -> None:
        path_str = self._current_library_path()
        if path_str and not self._is_busy:
            self.move_macro_category_requested.emit(path_str)

    def _on_library_combo_activated(self, index: int) -> None:
        path_str = str(self._library_combo.itemData(index) or "")
        self._update_library_action_buttons()
        if path_str:
            self.library_macro_selected.emit(path_str)

    def _on_duplicate_macro_clicked(self) -> None:
        path_str = self._current_library_path()
        if path_str and not self._is_busy:
            self.duplicate_macro_requested.emit(path_str)

    def _on_rename_macro_clicked(self) -> None:
        path_str = self._current_library_path()
        if path_str and not self._is_busy:
            self.rename_macro_requested.emit(path_str)

    def _on_delete_macro_clicked(self) -> None:
        path_str = self._current_library_path()
        if path_str and not self._is_busy:
            self.delete_macro_requested.emit(path_str)

    # --- Sincronização com MainWindow ---

    def set_hotkey_labels(self, hotkeys: HotkeyConfig) -> None:
        self._hotkeys = HotkeyConfig.from_dict(hotkeys.to_dict())
        self._refresh_action_buttons()

    def _format_btn_text(self, base: str, binding) -> tuple[str, str]:
        if binding is None:
            return base, base
        hk = binding.format_label()
        if self._compact_buttons:
            return base, f"{base} ({hk})"
        return f"{base} ({hk})", f"{base} ({hk})"

    def _refresh_action_buttons(self) -> None:
        t = get_tokens(self._theme)

        # Botão unificado Gravar / Parar
        if self._countdown_kind == "record":
            self._record_btn.setProperty("state", "countdown")
            self._record_btn.setText(
                tr("macro.cancel_countdown", seconds=self._countdown_left)
            )
            self._record_btn.setToolTip(
                tr("macro.cancel_countdown", seconds=self._countdown_left)
            )
            self._record_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        elif self._recording:
            self._record_btn.setProperty("state", "recording")
            txt, tip = self._format_btn_text(
                tr("macro.stop"), self._hotkeys.record_toggle
            )
            self._record_btn.setText(txt)
            self._record_btn.setToolTip(tip)
            self._record_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        else:
            self._record_btn.setProperty("state", "idle")
            txt, tip = self._format_btn_text(
                tr("macro.record"), self._hotkeys.record_toggle
            )
            self._record_btn.setText(txt)
            self._record_btn.setToolTip(tip)
            self._record_btn.setIcon(make_icon("record", t["danger"], 14))
        _repolish(self._record_btn)

        # Botão unificado Reproduzir / Parar
        if self._countdown_kind == "play":
            self._play_btn.setProperty("state", "playing")
            self._play_btn.setText(
                tr("macro.cancel_countdown", seconds=self._countdown_left)
            )
            self._play_btn.setToolTip(
                tr("macro.cancel_countdown", seconds=self._countdown_left)
            )
            self._play_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        elif self._playback_state == "running":
            self._play_btn.setProperty("state", "playing")
            txt, tip = self._format_btn_text(
                tr("macro.stop"), self._hotkeys.play_toggle
            )
            self._play_btn.setText(txt)
            self._play_btn.setToolTip(tip)
            self._play_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        elif self._playback_state == "paused_focus":
            self._play_btn.setProperty("state", "paused_focus")
            self._play_btn.setText(tr("clicker.stop_focus"))
            self._play_btn.setToolTip(tr("hud.paused_focus"))
            self._play_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        elif self._playback_state == "paused_user":
            self._play_btn.setProperty("state", "paused_user")
            self._play_btn.setText(tr("macro.resume"))
            self._play_btn.setToolTip(tr("status.user_paused"))
            self._play_btn.setIcon(make_icon("play", "#FFFFFF", 14))
        else:
            self._play_btn.setProperty("state", "idle")
            txt, tip = self._format_btn_text(
                tr("macro.play"), self._hotkeys.play_toggle
            )
            self._play_btn.setText(txt)
            self._play_btn.setToolTip(tip)
            self._play_btn.setIcon(make_icon("play", t["accent_fg"], 14))
        _repolish(self._play_btn)
        self._refresh_dry_run_button()
        self._top_bar_host.sync_height()

    def _refresh_dry_run_button(self) -> None:
        t = get_tokens(self._theme)
        if self._dry_run_active:
            self._dry_run_btn.setText(tr("dry_run.btn_stop"))
            self._dry_run_btn.setIcon(make_icon("stop", t["warning"], 14))
        else:
            self._dry_run_btn.setText(tr("dry_run.btn"))
            self._dry_run_btn.setIcon(make_icon("command", t["text"], 14))
        self._dry_run_btn.setToolTip(tr("dry_run.tooltip"))

    def _update_dry_run_enabled(self) -> None:
        can_start = (
            (not self._recording)
            and (self._playback_state == "idle")
            and (self._countdown_kind is None)
            and (not self._external_busy)
            and (not self._editor.document.is_empty)
        )
        self._dry_run_btn.setEnabled(self._dry_run_active or can_start)

    def set_dry_run_active(self, active: bool) -> None:
        self._dry_run_active = bool(active)
        self._refresh_dry_run_button()
        self._update_dry_run_enabled()

    # --- Painel colapsável "Recentes & Sessão" (5.8) ---

    @property
    def session_panel_collapsed(self) -> bool:
        return self._session_panel_collapsed

    def set_session_panel_collapsed(self, collapsed: bool) -> None:
        state = bool(collapsed)
        self._session_panel_collapsed = state
        self._session_body.setVisible(not state)
        self._stats_reset_btn.setVisible(not state)
        self._session_toggle_btn.blockSignals(True)
        self._session_toggle_btn.setChecked(not state)
        self._session_toggle_btn.blockSignals(False)
        self._refresh_session_panel_header()
        if not state:
            self._recent_macros_host.sync_height()

    def toggle_session_panel(self) -> None:
        new_state = not self._session_panel_collapsed
        self.set_session_panel_collapsed(new_state)
        self.session_panel_toggled.emit(new_state)

    def update_usage_stats(
        self,
        recent: Sequence[RecentMacroEntry],
        session: UsageCounters,
        totals: UsageCounters,
    ) -> None:
        self._recent_macros = list(recent)[:5]
        self._session_counters = session.copy()
        self._total_counters = totals.copy()
        self._rebuild_recent_macro_buttons()
        self._refresh_usage_stats_labels()
        if not self._session_panel_collapsed:
            self._recent_macros_host.sync_height()

    def _refresh_session_panel_header(self) -> None:
        chevron = "▸" if self._session_panel_collapsed else "▾"
        self._session_toggle_btn.setText(f"{chevron}  {tr('stats.panel_title')}")

    def _rebuild_recent_macro_buttons(self) -> None:
        layout = self._recent_macros_host.flow_layout
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._recent_macro_buttons.clear()

        if not self._recent_macros:
            empty_lbl = QLabel(tr("stats.recents_empty"))
            empty_lbl.setObjectName("mutedLabel")
            self._recent_macros_host.addWidget(empty_lbl)
            return

        for entry in self._recent_macros[:5]:
            btn = QPushButton(entry.name)
            btn.setObjectName("ghostBtn")
            btn.setToolTip(entry.path)
            btn.setEnabled(not self._is_busy)
            macro_path = entry.path
            btn.clicked.connect(
                lambda _checked=False, p=macro_path: self.recent_macro_clicked.emit(p)
            )
            self._recent_macro_buttons.append(btn)
            self._recent_macros_host.addWidget(btn)

    def _refresh_usage_stats_labels(self) -> None:
        s = self._session_counters
        tot = self._total_counters
        metrics = [
            tr("stats.clicks_fmt", count=s.clicks_sent),
            tr("stats.keys_fmt", count=s.key_presses),
            tr("stats.cycles_fmt", count=s.cycles_completed),
            tr("stats.time_fmt", time=_format_duration_ms(s.automation_ms)),
            tr("stats.cps_fmt", cps=f"{s.avg_cps:.1f}"),
            tr("stats.pauses_fmt", count=s.focus_pauses),
            tr("stats.dry_runs_fmt", count=s.dry_runs_completed),
        ]
        self._stats_metrics_lbl.setText("  •  ".join(metrics))
        self._stats_metrics_lbl.setToolTip(
            tr(
                "stats.totals_tooltip",
                clicks=tot.clicks_sent,
                keys=tot.key_presses,
                cycles=tot.cycles_completed,
                time=_format_duration_ms(tot.automation_ms),
                pauses=tot.focus_pauses,
                dry_runs=tot.dry_runs_completed,
                cps=f"{tot.avg_cps:.1f}",
            )
        )

    # --- Pontos de clique da macro para Overlay (4.2) ---

    def extract_click_points(
        self, max_markers: int = 120
    ) -> list[tuple[int, int, str]]:
        limit = max(0, int(max_markers))
        if limit == 0:
            return []
        points: list[tuple[int, int, str]] = []
        for ev in self._editor.document.mouse_events:
            if str(ev.event_type) not in ("down", "click"):
                continue
            if getattr(ev, "coord_mode", "absolute") != "absolute":
                continue
            points.append((int(ev.x), int(ev.y), str(ev.button or "left")))
            if len(points) >= limit:
                break
        return points

    def _emit_macro_points(self) -> None:
        points = self.extract_click_points()
        if points != self._last_emitted_macro_points:
            self._last_emitted_macro_points = points
            self.macro_points_changed.emit(list(points))

    def set_pixel_picker_handler(
        self,
        handler: (
            Callable[
                [Callable[[int, int, int, int, int], None], Callable[[], None]],
                None,
            ]
            | None
        ),
    ) -> None:
        self._pixel_picker_handler = handler

    def retranslate_ui(self) -> None:
        self._append_record_btn.setText(tr("macro.append_record"))
        self._append_record_btn.setToolTip(tr("macro.append_record_tooltip"))
        self._new_btn.setText(tr("macro.new_btn"))
        self._open_btn.setText(tr("macro.open_btn"))
        self._open_btn.setToolTip(tr("macro.open_tooltip"))
        self._save_btn.setText(tr("macro.save_btn"))
        self._save_btn.setToolTip(tr("macro.save_tooltip"))
        self._toggle_cards_btn.setText(
            tr("macro.cards_show") if self._cards_collapsed else tr("macro.cards_hide")
        )
        self._toggle_cards_btn.setToolTip(tr("macro.cards_toggle_tooltip"))
        self._cap_title.setText(tr("macro.card_capture"))
        self._play_title.setText(tr("macro.card_playback"))
        self._name_lbl.setText(tr("macro.name_label"))
        self._spd_lbl.setText(tr("macro.speed_label"))
        self._rep_lbl.setText(tr("macro.repeat_label"))
        self._infinity_btn.setToolTip(tr("macro.infinity_tooltip"))
        self._delay_lbl.setText(tr("macro.delay_label"))
        self._cycle_delay_spin.setToolTip(tr("macro.delay_tooltip"))
        self._activation_lbl.setText(tr("macro.activation_label"))
        self._activation_combo.setToolTip(tr("macro.activation_tooltip"))
        cur_act = self._activation_combo.currentData()
        self._activation_combo.blockSignals(True)
        self._activation_combo.setItemText(0, tr("macro.activation_toggle"))
        self._activation_combo.setItemText(1, tr("macro.activation_hold"))
        act_idx = self._activation_combo.findData(cur_act)
        self._activation_combo.setCurrentIndex(act_idx if act_idx >= 0 else 0)
        self._activation_combo.blockSignals(False)
        self._cb_keyboard.setText(tr("macro.filter_keyboard"))
        self._cb_keyboard.setToolTip(tr("macro.filter_keyboard_tooltip"))
        self._cb_mouse_buttons.setText(tr("macro.filter_mouse_clicks"))
        self._cb_mouse_buttons.setToolTip(tr("macro.filter_mouse_clicks_tooltip"))
        self._cb_mouse_move.setText(tr("macro.filter_mouse_move"))
        self._cb_mouse_move.setToolTip(tr("macro.filter_mouse_move_tooltip"))
        self._throttle_lbl.setText(tr("macro.filter_throttle_label"))
        self._throttle_spin.setToolTip(tr("macro.filter_throttle_tooltip"))
        self._add_key_btn.setText(tr("macro.add_key"))
        self._add_key_btn.setToolTip(tr("macro.add_key_tooltip"))
        self._add_action_btn.setText(tr("macro.add_action"))
        self._add_action_btn.setToolTip(tr("macro.add_action_tooltip"))
        self._act_add_pixel_wait.setText(tr("pixel.menu_add"))
        self._act_add_text_action.setText(tr("text_action.menu_add"))
        self._act_add_call_macro.setText(tr("playlist.menu_call_macro"))
        self._act_add_wait.setText(tr("macro.menu_add_wait"))
        self._act_add_sub_loop.setText(tr("macro.menu_add_sub_loop"))
        self._act_add_marker.setText(tr("macro.menu_add_marker"))
        self._act_chord_text.setText(tr("macro.menu_chord_text"))
        self._act_staircase.setText(tr("macro.menu_staircase"))
        self._act_stretch.setText(tr("macro.menu_stretch"))
        self._playlist_btn.setText(tr("playlist.open_btn"))
        self._playlist_btn.setToolTip(tr("playlist.open_tooltip"))
        self._refresh_coord_mode_badge()
        self._edit_key_btn.setText(tr("macro.edit_key"))
        self._edit_key_btn.setToolTip(tr("macro.edit_key_tooltip"))
        self._up_btn.setToolTip(tr("macro.up_tooltip"))
        self._down_btn.setToolTip(tr("macro.down_tooltip"))
        self._undo_btn.setToolTip(tr("macro.undo_tooltip"))
        self._redo_btn.setToolTip(tr("macro.redo_tooltip"))
        self._trim_btn.setText(tr("macro.trim"))
        self._trim_btn.setToolTip(tr("macro.trim_tooltip"))
        self._simplify_mouse_btn.setText(tr("macro.simplify"))
        self._simplify_mouse_btn.setToolTip(tr("macro.simplify_tooltip"))
        self._shift_btn.setText(tr("macro.shift"))
        self._shift_btn.setToolTip(tr("macro.shift_tooltip"))
        self._remove_all_key_btn.setText(tr("macro.remove_all_key"))
        self._remove_all_key_btn.setToolTip(tr("macro.remove_all_key_tooltip"))
        self._delete_btn.setText(tr("macro.delete"))
        self._delete_btn.setToolTip(tr("macro.delete_tooltip"))
        self._inspector_btn.setText(tr("macro.inspector_btn"))
        self._inspector_btn.setToolTip(tr("macro.inspector_tooltip"))
        self._more_tools_btn.setText(tr("macro.more_tools_btn"))
        self._more_tools_btn.setToolTip(tr("macro.more_tools_tooltip"))
        self._act_share_copy.setText(tr("macro.menu_share_copy"))
        self._act_share_import.setText(tr("macro.menu_share_import"))
        self._act_templates.setText(tr("macro.menu_templates"))
        self._act_pack.setText(tr("macro.menu_pack"))
        self._act_backups.setText(tr("macro.menu_backups"))
        self._act_range_cut.setText(tr("macro.menu_range_cut"))
        self._act_range_dup.setText(tr("macro.menu_range_duplicate"))
        self._act_range_export.setText(tr("macro.menu_range_export"))
        self._lock_banner_label.setText(tr("macro.lock_banner"))
        self._lock_banner_btn.setText(tr("macro.unlock_btn"))
        self._lock_btn.setToolTip(tr("macro.lock_tooltip"))
        self._update_lock_visuals()
        self._search_edit.setPlaceholderText(tr("macro.search_placeholder"))
        self._cb_keyboard_only.setText(tr("macro.keyboard_only"))
        self._humanize_btn.setText(tr("macro.humanize_btn"))
        self._library_combo.blockSignals(True)
        if self._library_combo.count() > 0:
            self._library_combo.setItemText(0, tr("library.placeholder"))
        self._library_combo.blockSignals(False)
        self._library_combo.setToolTip(tr("library.combo_tooltip"))
        self._duplicate_macro_btn.setToolTip(tr("library.duplicate_tooltip"))
        self._rename_macro_btn.setToolTip(tr("library.rename_tooltip"))
        self._delete_macro_btn.setToolTip(tr("library.delete_tooltip"))
        self._open_folder_btn.setToolTip(tr("library.open_folder_tooltip"))
        self._category_filter_combo.blockSignals(True)
        if self._category_filter_combo.count() >= 2:
            self._category_filter_combo.setItemText(0, tr("library.cat_all"))
            self._category_filter_combo.setItemText(1, tr("library.cat_root"))
        self._category_filter_combo.blockSignals(False)
        self._category_filter_combo.setToolTip(tr("library.cat_tooltip"))
        self._favorites_only_btn.setToolTip(tr("library.fav_only_tooltip"))
        self._library_search_edit.setPlaceholderText(tr("library.search_placeholder"))
        self._library_search_edit.setToolTip(tr("library.search_tooltip"))
        self._favorite_current_btn.setToolTip(tr("library.fav_toggle_tooltip"))
        self._organize_macro_btn.setText(tr("library.organize_btn"))
        self._organize_macro_btn.setToolTip(tr("library.organize_tooltip"))
        self._act_edit_tags.setText(tr("library.action_edit_tags"))
        self._act_move_cat.setText(tr("library.action_move_category"))
        self._act_new_cat.setText(tr("library.action_new_category"))
        self._refresh_humanization_label()
        self._model.retranslate_ui()
        self._view_table_btn.setText(tr("timeline_canvas.view_table"))
        self._view_timeline_btn.setText(tr("timeline_canvas.view_timeline"))
        self._view_table_btn.setToolTip(tr("timeline_canvas.view_toggle_tooltip"))
        self._view_timeline_btn.setToolTip(tr("timeline_canvas.view_toggle_tooltip"))
        self._tl_zoom_out_btn.setToolTip(tr("timeline_canvas.zoom_out_tooltip"))
        self._tl_zoom_in_btn.setToolTip(tr("timeline_canvas.zoom_in_tooltip"))
        self._tl_zoom_fit_btn.setText(tr("timeline_canvas.zoom_fit"))
        self._tl_snap_cb.setText(tr("timeline_canvas.snap_label"))
        self._tl_snap_cb.setToolTip(tr("timeline_canvas.snap_tooltip"))
        self._tl_play_from_btn.setText(tr("macro.play_from_btn"))
        self._tl_play_from_btn.setToolTip(tr("macro.play_from_tooltip"))
        self._inspector_panel.retranslate_ui()
        self._refresh_action_buttons()
        self._stats_reset_btn.setText(tr("stats.reset_btn"))
        self._refresh_session_panel_header()
        if not self._recent_macros:
            self._rebuild_recent_macro_buttons()
        self._refresh_usage_stats_labels()
        if not self._recording:
            self.refresh_timeline()
        self._sync_flow_containers()

    def get_capture_filters(self) -> CaptureFilters:
        return CaptureFilters(
            record_keyboard=self._cb_keyboard.isChecked(),
            record_mouse_buttons=self._cb_mouse_buttons.isChecked(),
            record_mouse_movement=self._cb_mouse_move.isChecked(),
            mouse_move_throttle_ms=int(self._throttle_spin.value()),
        )

    def set_capture_filters(self, filters: CaptureFilters) -> None:
        widgets = (
            self._cb_keyboard,
            self._cb_mouse_buttons,
            self._cb_mouse_move,
            self._throttle_spin,
        )
        for w in widgets:
            w.blockSignals(True)
        self._cb_keyboard.setChecked(filters.record_keyboard)
        self._cb_mouse_buttons.setChecked(filters.record_mouse_buttons)
        self._cb_mouse_move.setChecked(filters.record_mouse_movement)
        thr_val = max(0, int(filters.mouse_move_throttle_ms))
        if thr_val > self._throttle_spin.maximum():
            self._throttle_spin.setMaximum(min(2_147_483_647, thr_val))
        self._throttle_spin.setValue(
            max(self._throttle_spin.minimum(), min(self._throttle_spin.maximum(), thr_val))
        )
        self._throttle_spin.setEnabled(filters.record_mouse_movement)
        for w in widgets:
            w.blockSignals(False)

    def set_keyboard_only_filter(self, keyboard_only: bool) -> None:
        self._cb_keyboard_only.blockSignals(True)
        self._cb_keyboard_only.setChecked(bool(keyboard_only))
        self._cb_keyboard_only.blockSignals(False)
        self.refresh_timeline()

    def is_keyboard_only_filter(self) -> bool:
        return self._cb_keyboard_only.isChecked()

    def set_infinite_repeat(self, enabled: bool) -> None:
        self._infinity_btn.setChecked(bool(enabled))

    def sync_metadata_from_document(self, *, sync_filters: bool = False) -> None:
        """Ressincroniza controles de metadados da MacroTab com self._editor.document."""
        document = self._editor.document
        if sync_filters:
            self.set_capture_filters(document.capture_filters)
        widgets = (
            self._name_edit,
            self._speed_spin,
            self._repeat_spin,
            self._infinity_btn,
            self._cycle_delay_spin,
            self._activation_combo,
        )
        for w in widgets:
            w.blockSignals(True)

        self._name_edit.setText(document.name)
        self._speed_spin.setValue(document.playback_speed)
        rep_val = max(1, int(document.playback_repeat))
        if rep_val > self._repeat_spin.maximum():
            self._repeat_spin.setMaximum(min(2_147_483_647, rep_val))
        self._repeat_spin.setValue(
            max(self._repeat_spin.minimum(), min(self._repeat_spin.maximum(), rep_val))
        )
        self._infinity_btn.setChecked(document.infinite_repeat)
        self._repeat_spin.setEnabled(not self._is_busy and not document.infinite_repeat)

        delay_val = max(0, int(document.cycle_delay_ms))
        if delay_val > self._cycle_delay_spin.maximum():
            self._cycle_delay_spin.setMaximum(min(2_147_483_647, delay_val))
        self._cycle_delay_spin.setValue(
            max(
                self._cycle_delay_spin.minimum(),
                min(self._cycle_delay_spin.maximum(), delay_val),
            )
        )
        act_idx = self._activation_combo.findData(document.playback_activation_mode)
        self._activation_combo.setCurrentIndex(act_idx if act_idx >= 0 else 0)

        for w in widgets:
            w.blockSignals(False)

        self._update_infinity_icon()
        self._refresh_humanization_label()

    def load_document_into_ui(
        self,
        document: MacroDocument,
        *,
        dirty: bool = False,
        undoable: bool = False,
    ) -> None:
        if undoable:
            self._editor.replace_document_undoable(document, dirty=dirty)
        else:
            self._editor.set_document(document, dirty=dirty)

        self._search_edit.blockSignals(True)
        self._search_edit.clear()
        self._search_edit.blockSignals(False)

        self._selected_marker_id = None
        self._selected_sub_loop_id = None
        self.sync_metadata_from_document()
        self._sync_lock_state()
        self.refresh_timeline()

    def set_runtime_state(
        self,
        *,
        recording: bool,
        playback_state: PlaybackState,
        countdown_kind: str | None = None,
        countdown_left: int = 0,
        external_busy: bool | None = None,
    ) -> None:
        self._recording = recording
        self._playback_state = playback_state
        self._countdown_kind = countdown_kind
        self._countdown_left = countdown_left
        if external_busy is not None:
            self._external_busy = bool(external_busy)

        playing_active = playback_state != "idle"
        counting = countdown_kind is not None
        busy = recording or playing_active or counting or self._external_busy
        self._is_busy = busy
        locked = bool(self._editor.document.locked)
        can_edit = (not busy) and (not locked)

        self._record_btn.setEnabled(
            (not playing_active)
            and (not self._external_busy)
            and (not locked)
            and (countdown_kind in (None, "record"))
        )
        self._append_record_btn.setEnabled(
            can_edit and (not self._editor.document.is_empty)
        )
        self._play_btn.setEnabled(
            (not recording)
            and (not self._external_busy)
            and (countdown_kind in (None, "play"))
            and (playing_active or counting or not self._editor.document.is_empty)
        )
        self._tl_play_from_btn.setEnabled(
            (not recording)
            and (not self._external_busy)
            and (countdown_kind is None)
            and (not self._editor.document.is_empty)
        )

        # Sempre disponíveis quando não busy (mesmo com macro locked=True)
        for widget in (
            self._library_combo,
            self._category_filter_combo,
            self._favorites_only_btn,
            self._library_search_edit,
            self._organize_macro_btn,
            self._new_btn,
            self._open_btn,
            self._save_btn,
            self._playlist_btn,
            self._search_edit,
            self._lock_btn,
            self._inspector_btn,
            self._more_tools_btn,
        ):
            widget.setEnabled(not busy)

        # Bloqueados quando busy OU locked=True
        for edit_widget in (
            self._cb_keyboard,
            self._cb_mouse_buttons,
            self._cb_mouse_move,
            self._throttle_spin,
            self._name_edit,
            self._speed_spin,
            self._repeat_spin,
            self._infinity_btn,
            self._cycle_delay_spin,
            self._activation_combo,
            self._humanize_btn,
            self._add_key_btn,
            self._add_action_btn,
            self._coord_mode_btn,
            self._trim_btn,
        ):
            edit_widget.setEnabled(can_edit)

        self._act_add_pixel_wait.setEnabled(can_edit)
        self._act_add_text_action.setEnabled(can_edit)
        self._act_add_call_macro.setEnabled(can_edit)
        self._act_add_wait.setEnabled(can_edit)
        self._act_add_sub_loop.setEnabled(can_edit)
        self._act_add_marker.setEnabled(can_edit)
        self._act_chord_text.setEnabled(can_edit)
        self._act_staircase.setEnabled(can_edit)
        self._act_stretch.setEnabled(can_edit)
        self._act_share_copy.setEnabled(not busy)
        self._act_share_import.setEnabled(can_edit)
        self._act_templates.setEnabled(can_edit)
        self._act_pack.setEnabled(not busy)
        self._act_backups.setEnabled(not busy)
        self._sync_range_menu_enabled()

        self._update_library_action_buttons()
        self._sync_favorite_button_state()
        for btn in self._recent_macro_buttons:
            btn.setEnabled(not busy)
        self._stats_reset_btn.setEnabled(not busy)
        self._throttle_spin.setEnabled(can_edit and self._cb_mouse_move.isChecked())
        self._repeat_spin.setEnabled(can_edit and not self._infinity_btn.isChecked())
        self._sync_lock_state()
        self._refresh_action_buttons()
        self._update_dry_run_enabled()
        self._update_edit_buttons()
        self._timeline_canvas.set_busy(busy)
        self._sync_flow_containers()

    def set_timeline_view_mode(self, mode: str, *, emit: bool = False) -> None:
        is_tl = mode == "timeline"
        self._timeline_stack.setCurrentIndex(1 if is_tl else 0)
        self._view_table_btn.setChecked(not is_tl)
        self._view_timeline_btn.setChecked(is_tl)
        self._view_table_btn.setProperty("active", "false" if is_tl else "true")
        self._view_timeline_btn.setProperty("active", "true" if is_tl else "false")
        _repolish(self._view_table_btn)
        _repolish(self._view_timeline_btn)
        if emit:
            self.timeline_view_mode_changed.emit("timeline" if is_tl else "table")

    def get_timeline_view_mode(self) -> str:
        return "timeline" if self._timeline_stack.currentIndex() == 1 else "table"

    def set_timeline_snap_ms(self, snap_ms: int) -> None:
        val = max(0, int(snap_ms))
        self._tl_snap_cb.blockSignals(True)
        self._tl_snap_cb.setChecked(val > 0)
        self._tl_snap_cb.blockSignals(False)
        self._timeline_canvas.set_snap_ms(val)

    def _on_timeline_snap_toggled(self, checked: bool) -> None:
        snap = 10 if checked else 0
        self._timeline_canvas.set_snap_ms(snap)
        self.timeline_snap_changed.emit(snap)

    def _on_table_selection_changed(self) -> None:
        if not self._syncing_selection:
            self._syncing_selection = True
            try:
                self._selected_marker_id = None
                self._selected_sub_loop_id = None
                ids = [item.item_id for item in self._selected_items()]
                self._timeline_canvas.set_selected_ids(ids, emit=False)
            finally:
                self._syncing_selection = False
        self._update_edit_buttons()
        self._sync_inspector_from_selection()

    def _on_canvas_selection_changed(self, item_ids: list) -> None:
        if not self._syncing_selection:
            self._syncing_selection = True
            try:
                self._selected_marker_id = None
                self._selected_sub_loop_id = None
                sel = self._table.selectionModel()
                if sel is not None:
                    sel.clearSelection()
                    for raw_id in item_ids:
                        row = self._model.find_row_by_id(str(raw_id))
                        if row is not None:
                            idx = self._model.index(row, 0)
                            sel.select(
                                idx,
                                QItemSelectionModel.SelectionFlag.Select
                                | QItemSelectionModel.SelectionFlag.Rows,
                            )
            finally:
                self._syncing_selection = False
        self._update_edit_buttons()
        self._sync_inspector_from_selection()

    def _on_canvas_timing_committed(
        self, action_id: str, start_ms: int, duration_ms: int
    ) -> None:
        if self._is_busy:
            return
        wait_ids = {w.id for w in self._editor.document.wait_actions}
        try:
            if action_id in wait_ids:
                self._editor.update_wait_action(
                    action_id, start_ms=start_ms, duration_ms=duration_ms
                )
            else:
                self._editor.update_timing(
                    action_id, start_ms=start_ms, duration_ms=duration_ms
                )
        except (LockedMacroError, ReadOnlyEventError, EventNotFoundError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline(select_item_id=action_id)
        self.document_changed.emit()

    def _on_canvas_multi_shift_committed(
        self, action_ids: list[str], delta_ms: int
    ) -> None:
        if self._is_busy or not action_ids or int(delta_ms) == 0:
            return
        kb_id_set = {a.id for a in self._editor.document.keyboard_actions}
        wait_id_set = {w.id for w in self._editor.document.wait_actions}
        kb_ids = [aid for aid in action_ids if aid in kb_id_set]
        wait_ids = [aid for aid in action_ids if aid in wait_id_set]
        editable_ids = [*kb_ids, *wait_ids]
        if not editable_ids:
            return
        try:
            if kb_ids:
                self._editor.shift_actions_timing(kb_ids, int(delta_ms))
            if wait_ids:
                self._editor.shift_wait_actions_timing(wait_ids, int(delta_ms))
        except (LockedMacroError, ReadOnlyEventError, EventNotFoundError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline()
        self._timeline_canvas.set_selected_ids(editable_ids, emit=False)
        self.document_changed.emit()

    def _on_canvas_action_activated(self, action_id: str) -> None:
        if self._is_busy:
            return
        row = self._model.find_row_by_id(action_id)
        if row is not None:
            self._on_row_double_clicked(self._model.index(row, 0))

    def update_live_snapshot(
        self, snapshot: LiveRecordingSnapshot, *, appending: bool = False
    ) -> None:
        """Alimenta a timeline incrementalmente durante a gravação com auto-scroll."""
        self._model.set_live_snapshot(
            snapshot, keyboard_only=self._cb_keyboard_only.isChecked()
        )
        if self._timeline_stack.currentIndex() == 1:
            self._timeline_canvas.set_live_snapshot(
                snapshot, keyboard_only=self._cb_keyboard_only.isChecked()
            )
        if self._model.rowCount() > 0:
            self._table.scrollToBottom()

        kb_total = len(snapshot.keyboard_actions) + len(snapshot.active_keys)
        key = "macro.summary_live_append" if appending else "macro.summary_live"
        self._summary_label.setText(
            tr(
                key,
                kb=kb_total,
                ms=len(snapshot.mouse_events),
                elapsed=snapshot.elapsed_ms,
            )
        )

    def refresh_timeline(self, select_item_id: str | None = None) -> None:
        items = self._editor.get_timeline(
            keyboard_only=self._cb_keyboard_only.isChecked(),
            search_query=self._search_edit.text(),
        )
        doc = self._editor.document
        total_ms = max(1, doc.total_duration_ms)
        self._model.set_items(items, total_duration_ms=total_ms)
        self._timeline_canvas.set_items(items, total_duration_ms=total_ms)
        self._timeline_canvas.set_markers(doc.markers)
        self._timeline_canvas.set_sub_loops(doc.sub_loops)
        self._timeline_canvas.set_locked(doc.locked)
        self._sync_lock_state()

        filter_suffix = (
            tr("macro.summary_showing", count=len(items))
            if self._search_edit.text().strip()
            else ""
        )
        extra_count = (
            len(doc.text_actions)
            + len(doc.pixel_wait_actions)
            + len(doc.call_macro_actions)
        )
        if extra_count > 0:
            extra_suffix = tr("macro.summary_extras", count=extra_count)
            filter_suffix = f"{extra_suffix}{filter_suffix}"
        self._summary_label.setText(
            tr(
                "macro.summary_idle",
                kb=len(doc.keyboard_actions),
                ms=len(doc.mouse_events),
                duration=doc.total_duration_ms,
                suffix=filter_suffix,
            )
        )
        self._play_btn.setEnabled(
            (not self._recording)
            and (not self._external_busy)
            and (self._countdown_kind in (None, "play"))
            and (self._playback_state != "idle" or not doc.is_empty)
        )
        self._tl_play_from_btn.setEnabled(
            (not self._recording)
            and (not self._external_busy)
            and (self._countdown_kind is None)
            and (not doc.is_empty)
        )
        self._append_record_btn.setEnabled(
            (not self._is_busy) and (not doc.locked) and (not doc.is_empty)
        )

        if select_item_id is not None:
            row = self._model.find_row_by_id(select_item_id)
            if row is not None:
                idx = self._model.index(row, 0)
                self._table.selectionModel().select(
                    idx,
                    QItemSelectionModel.SelectionFlag.ClearAndSelect
                    | QItemSelectionModel.SelectionFlag.Rows,
                )
                self._table.setCurrentIndex(idx)
                self._table.scrollTo(idx)
            self._timeline_canvas.set_selected_ids([select_item_id], emit=False)

        self._update_edit_buttons()
        self._sync_inspector_from_selection()
        self._update_dry_run_enabled()
        self._emit_macro_points()

    # --- Seleção & Botões do Editor ---

    def _selected_items(self) -> list[TimelineItem]:
        sel = self._table.selectionModel()
        if sel is None:
            return []
        rows = sorted({idx.row() for idx in sel.selectedRows()})
        result: list[TimelineItem] = []
        for r in rows:
            item = self._model.item_at(r)
            if item is not None:
                result.append(item)
        return result

    def _update_edit_buttons(self) -> None:
        selected = self._selected_items()
        editable_selected = [item for item in selected if item.editable]
        kb_selected = [
            item for item in editable_selected if item.category == "keyboard"
        ]
        wait_selected = [
            item for item in editable_selected if item.category == "wait"
        ]
        all_editable = bool(editable_selected) and len(editable_selected) == len(selected)
        single_kb = (
            kb_selected[0]
            if len(selected) == 1 and len(kb_selected) == 1
            else None
        )
        single_wait = (
            wait_selected[0]
            if len(selected) == 1 and len(wait_selected) == 1
            else None
        )
        can_edit = (not self._is_busy) and (not self._editor.document.locked)

        self._edit_key_btn.setEnabled(
            can_edit and (single_kb is not None or single_wait is not None)
        )
        self._delete_btn.setEnabled(can_edit and all_editable)
        self._shift_btn.setEnabled(can_edit and all_editable)
        self._remove_all_key_btn.setEnabled(can_edit and (single_kb is not None))
        self._undo_btn.setEnabled(can_edit and self._editor.can_undo)
        self._redo_btn.setEnabled(can_edit and self._editor.can_redo)
        self._trim_btn.setEnabled(
            can_edit and (not self._editor.document.is_empty)
        )
        move_count = sum(
            1 for ev in self._editor.document.mouse_events if ev.event_type == "move"
        )
        self._simplify_mouse_btn.setEnabled(can_edit and move_count >= 3)

        search_active = bool(self._search_edit.text().strip())
        if can_edit and (not search_active) and single_kb is not None:
            kb_ids = [a.id for a in self._editor.document.keyboard_actions]
            idx = kb_ids.index(single_kb.item_id) if single_kb.item_id in kb_ids else -1
            self._up_btn.setEnabled(idx > 0)
            self._down_btn.setEnabled(0 <= idx < len(kb_ids) - 1)
        else:
            self._up_btn.setEnabled(False)
            self._down_btn.setEnabled(False)
        self._sync_range_menu_enabled()

    # --- Handlers internos ---

    def _on_filter_ui_changed(self) -> None:
        self._throttle_spin.setEnabled(
            (not self._is_busy) and self._cb_mouse_move.isChecked()
        )
        self.filters_changed.emit()

    def _on_keyboard_only_toggled(self) -> None:
        if not self._recording:
            self.refresh_timeline()
        self.filters_changed.emit()

    def _on_search_changed(self) -> None:
        if not self._recording:
            self.refresh_timeline()

    def _on_infinity_toggled(self, checked: bool) -> None:
        self._repeat_spin.setEnabled(not self._is_busy and not checked)
        self._update_infinity_icon()
        self._on_macro_meta_changed()

    def _on_macro_meta_changed(self) -> None:
        doc = self._editor.document
        if doc.locked:
            return
        doc.name = self._name_edit.text().strip() or "Nova Macro"
        doc.playback_speed = float(self._speed_spin.value())
        doc.playback_repeat = int(self._repeat_spin.value())
        doc.infinite_repeat = self._infinity_btn.isChecked()
        doc.cycle_delay_ms = int(self._cycle_delay_spin.value())
        doc.playback_activation_mode = (
            "hold" if self._activation_combo.currentData() == "hold" else "toggle"
        )
        self._editor.mark_dirty()
        self.document_changed.emit()

    def _on_row_double_clicked(self, index) -> None:
        if self._is_busy or not index.isValid():
            return
        item = self._model.item_at(index.row())
        if item is None:
            return
        if not item.editable:
            self.status_hint.emit(tr("macro.mouse_read_only_hint"))
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        self._on_edit_selected()

    def _on_add_key(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        dlg = KeyEditDialog(
            self,
            action=None,
            hotkey_manager=self._hotkey_manager,
            use_hook_capture=self._use_hook_capture,
            theme=self._theme,
            on_capture_state_changed=self._on_key_capture_state_changed,
        )
        if dlg.exec() == KeyEditDialog.DialogCode.Accepted:
            vals = dlg.get_values()
            try:
                action = self._editor.add_keyboard_action(
                    vk_code=int(vals["vk_code"]),
                    scan_code=int(vals["scan_code"]),
                    extended=bool(vals["extended"]),
                    key_name=str(vals["key_name"]),
                    start_ms=int(vals["start_ms"]),
                    duration_ms=int(vals["duration_ms"]),
                )
            except (LockedMacroError, ValueError) as exc:
                self.status_hint.emit(str(exc))
                return
            self.refresh_timeline(select_item_id=action.id)
            self.document_changed.emit()

    def set_macros_dir(self, macros_dir: Path | None) -> None:
        self._macros_dir = Path(macros_dir) if macros_dir is not None else None

    def set_pack_paths(
        self,
        *,
        macros_dir: Path | None = None,
        config_path: Path | None = None,
        library_meta_path: Path | None = None,
    ) -> None:
        if macros_dir is not None:
            self._macros_dir = Path(macros_dir)
        self._config_path = Path(config_path) if config_path is not None else None
        self._library_meta_path = (
            Path(library_meta_path) if library_meta_path is not None else None
        )

    def set_current_macro_path(self, path: Path | None) -> None:
        self._current_macro_path = Path(path) if path is not None else None

    def get_coord_mode(self) -> CoordMode:
        return self._coord_mode

    def set_coord_mode(self, mode: CoordMode, *, emit: bool = False) -> None:
        resolved: CoordMode = (
            "window_relative" if mode == "window_relative" else "absolute"
        )
        self._coord_mode = resolved
        self._coord_mode_btn.blockSignals(True)
        self._coord_mode_btn.setChecked(resolved == "window_relative")
        self._coord_mode_btn.blockSignals(False)
        self._refresh_coord_mode_badge()
        self._sync_flow_containers()
        if emit:
            self.coord_mode_changed.emit(resolved)

    def _refresh_coord_mode_badge(self) -> None:
        is_rel = self._coord_mode == "window_relative"
        self._coord_mode_btn.setText(
            tr("coord.badge_relative") if is_rel else tr("coord.badge_absolute")
        )
        self._coord_mode_btn.setToolTip(tr("coord.toggle_tooltip"))

    def _on_coord_mode_toggled(self, checked: bool) -> None:
        if self._is_busy:
            self._coord_mode_btn.blockSignals(True)
            self._coord_mode_btn.setChecked(self._coord_mode == "window_relative")
            self._coord_mode_btn.blockSignals(False)
            return
        self.set_coord_mode("window_relative" if checked else "absolute", emit=True)

    def _on_add_pixel_wait(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        dlg = PixelWaitDialog(
            default_coord_mode=self._coord_mode,
            default_timestamp_ms=self._editor.document.total_duration_ms,
            on_request_pixel_pick=self._pixel_picker_handler,
            theme=self._theme,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                action = self._editor.add_pixel_wait_action(dlg.get_action())
            except (LockedMacroError, ValueError) as exc:
                self.status_hint.emit(str(exc))
                return
            self.refresh_timeline()
            self.document_changed.emit()
            self.status_hint.emit(
                tr("pixel.added_hint", color=action.condition.color_hex)
            )

    def _on_add_text_action(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        dlg = TextActionDialog(
            default_timestamp_ms=self._editor.document.total_duration_ms,
            theme=self._theme,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                action = self._editor.add_text_action(dlg.get_action())
            except (LockedMacroError, ValueError) as exc:
                self.status_hint.emit(str(exc))
                return
            self.refresh_timeline()
            self.document_changed.emit()
            self.status_hint.emit(
                tr("text_action.added_hint", count=len(action.text))
            )

    def _on_add_call_macro(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        dlg = CallMacroDialog(
            macros_dir=self._macros_dir,
            current_macro_path=self._current_macro_path,
            default_timestamp_ms=self._editor.document.total_duration_ms,
            theme=self._theme,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                action = self._editor.add_call_macro_action(dlg.get_action())
            except (LockedMacroError, ValueError) as exc:
                self.status_hint.emit(str(exc))
                return
            self.refresh_timeline()
            self.document_changed.emit()
            self.status_hint.emit(
                tr("playlist.call_added_hint", name=Path(action.macro_path).name)
            )

    def open_playlist_dialog(self) -> None:
        if self._is_busy:
            return
        dlg = MacroPlaylistDialog(
            self._last_playlist,
            macros_dir=self._macros_dir,
            theme=self._theme,
            parent=self,
        )
        dlg.play_requested.connect(self.playlist_play_requested.emit)
        dlg.exec()
        self._last_playlist = dlg.get_playlist()

    def _on_edit_selected(self) -> None:
        selected = self._selected_items()
        if self._is_busy or len(selected) != 1:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        item = selected[0]
        if item.category == "wait" and item.wait_action is not None:
            wdlg = WaitActionDialog(
                item.wait_action,
                theme=self._theme,
                parent=self,
            )
            if wdlg.exec() == QDialog.DialogCode.Accepted:
                updated = wdlg.get_action()
                try:
                    self._editor.update_wait_action(
                        item.item_id,
                        start_ms=updated.start_ms,
                        duration_ms=updated.duration_ms,
                        jitter_ms=updated.jitter_ms,
                        label=updated.label,
                    )
                except (LockedMacroError, EventNotFoundError, ValueError) as exc:
                    self.status_hint.emit(str(exc))
                    return
                self.refresh_timeline(select_item_id=item.item_id)
                self.document_changed.emit()
            return
        if not item.editable or item.keyboard_action is None:
            return
        dlg = KeyEditDialog(
            self,
            action=item.keyboard_action,
            hotkey_manager=self._hotkey_manager,
            use_hook_capture=self._use_hook_capture,
            theme=self._theme,
            on_capture_state_changed=self._on_key_capture_state_changed,
        )
        if dlg.exec() == KeyEditDialog.DialogCode.Accepted:
            vals = dlg.get_values()
            try:
                self._editor.update_keyboard_action(
                    item.item_id,
                    vk_code=int(vals["vk_code"]),
                    scan_code=int(vals["scan_code"]),
                    extended=bool(vals["extended"]),
                    key_name=str(vals["key_name"]),
                    start_ms=int(vals["start_ms"]),
                    duration_ms=int(vals["duration_ms"]),
                )
            except (LockedMacroError, ReadOnlyEventError, EventNotFoundError, ValueError) as exc:
                self.status_hint.emit(str(exc))
                return
            self.refresh_timeline(select_item_id=item.item_id)
            self.document_changed.emit()

    def _on_move_up(self) -> None:
        selected = self._selected_items()
        if self._is_busy or len(selected) != 1 or selected[0].category != "keyboard":
            return
        try:
            moved = self._editor.move_action_up(selected[0].item_id)
        except (LockedMacroError, ReadOnlyEventError, EventNotFoundError) as exc:
            self.status_hint.emit(str(exc))
            return
        if moved:
            self.refresh_timeline(select_item_id=selected[0].item_id)
            self.document_changed.emit()

    def _on_move_down(self) -> None:
        selected = self._selected_items()
        if self._is_busy or len(selected) != 1 or selected[0].category != "keyboard":
            return
        try:
            moved = self._editor.move_action_down(selected[0].item_id)
        except (LockedMacroError, ReadOnlyEventError, EventNotFoundError) as exc:
            self.status_hint.emit(str(exc))
            return
        if moved:
            self.refresh_timeline(select_item_id=selected[0].item_id)
            self.document_changed.emit()

    def _on_delete_shortcut(self) -> None:
        if self.isVisible():
            self._on_delete_selected()

    def _on_delete_selected(self) -> None:
        selected = self._selected_items()
        if self._is_busy or not selected:
            return
        if any(not item.editable for item in selected):
            self.status_hint.emit(tr("macro.mouse_read_only_hint"))
            return
        kb_ids = [item.item_id for item in selected if item.category == "keyboard"]
        wait_ids = [item.item_id for item in selected if item.category == "wait"]
        try:
            if kb_ids:
                self._editor.delete_actions(kb_ids)
            for wid in wait_ids:
                self._editor.delete_wait_action(wid)
        except (LockedMacroError, ReadOnlyEventError, EventNotFoundError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline()
        self.document_changed.emit()

    def _on_delete_all_of_selected_key(self) -> None:
        selected = self._selected_items()
        if (
            self._is_busy
            or len(selected) != 1
            or selected[0].category != "keyboard"
            or selected[0].keyboard_action is None
        ):
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        action = selected[0].keyboard_action
        ans = QMessageBox.question(
            self,
            "Remover todas as ocorrências",
            f"Remover todas as ações da tecla '{action.key_name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            removed = self._editor.delete_actions_by_vk(
                action.vk_code, extended=action.extended
            )
        except LockedMacroError as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(
            f"Removidas {len(removed)} ocorrências de '{action.key_name}'."
        )

    def _on_shift_selected(self) -> None:
        selected = self._selected_items()
        if self._is_busy or not selected:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        if any(not item.editable for item in selected):
            self.status_hint.emit(tr("macro.mouse_read_only_hint"))
            return
        delta, ok = QInputDialog.getInt(
            self,
            "Deslocar tempo",
            "Deslocamento em ms (positivo atrasa, negativo adianta):",
            100,
            -600_000,
            600_000,
            10,
        )
        if not ok or delta == 0:
            return
        self._on_shift_selected_delta(delta)

    def _on_shift_selected_delta(self, delta: int) -> None:
        selected = self._selected_items()
        if self._is_busy or not selected or delta == 0:
            return
        kb_ids = [item.item_id for item in selected if item.category == "keyboard"]
        wait_ids = [item.item_id for item in selected if item.category == "wait"]
        if not kb_ids and not wait_ids:
            return
        try:
            count = 0
            if kb_ids:
                count += self._editor.shift_actions_timing(kb_ids, int(delta))
            if wait_ids:
                count += self._editor.shift_wait_actions_timing(wait_ids, int(delta))
        except (LockedMacroError, ReadOnlyEventError, EventNotFoundError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(f"{count} itens deslocados em {int(delta):+d} ms.")

    def _on_undo_shortcut(self) -> None:
        if self.isVisible():
            self._on_undo()

    def _on_redo_shortcut(self) -> None:
        if self.isVisible():
            self._on_redo()

    def _on_undo(self) -> None:
        if self._is_busy or self._editor.document.locked:
            return
        try:
            if self._editor.undo():
                self.sync_metadata_from_document()
                self._sync_lock_state()
                self.refresh_timeline()
                self.document_changed.emit()
        except LockedMacroError as exc:
            self.status_hint.emit(str(exc))

    def _on_redo(self) -> None:
        if self._is_busy or self._editor.document.locked:
            return
        try:
            if self._editor.redo():
                self.sync_metadata_from_document()
                self._sync_lock_state()
                self.refresh_timeline()
                self.document_changed.emit()
        except LockedMacroError as exc:
            self.status_hint.emit(str(exc))

    def _on_trim_silence(self) -> None:
        if self._is_busy:
            return
        try:
            trimmed = self._editor.trim_leading_silence()
        except LockedMacroError as exc:
            self.status_hint.emit(str(exc))
            return
        if trimmed > 0:
            self.refresh_timeline()
            self.document_changed.emit()
            self.status_hint.emit(f"Espera inicial aparada ({trimmed} ms).")
        else:
            self.status_hint.emit("Macro já inicia em 0 ms.")

    def _on_simplify_mouse(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        dlg = SimplifyMouseDialog(
            self._editor.document.mouse_events,
            theme=self._theme,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                before, after = self._editor.simplify_mouse_movement(dlg.epsilon_px())
            except LockedMacroError as exc:
                self.status_hint.emit(str(exc))
                return
            if after < before:
                self.refresh_timeline()
                self.document_changed.emit()
                self.status_hint.emit(f"Movimentos otimizados: {before} → {after}.")
            else:
                self.status_hint.emit("Nenhum ponto redundante encontrado.")

    def _refresh_humanization_label(self) -> None:
        hum = self._editor.document.humanization
        self._humanize_lbl.setText(
            hum.summary_label() if hum.is_active else tr("macro.humanize_off")
        )

    def _on_open_humanization_dialog(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        dlg = HumanizationDialog(
            self._editor.document.humanization,
            theme=self._theme,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._editor.document.humanization = dlg.get_config()
            self._editor.mark_dirty()
            self._refresh_humanization_label()
            self.document_changed.emit()

    # --- V3.7: Inspector, Playhead, Range, Lock, Waits, Sub-Loops, Markers, Share, Templates, Pack, Backups ---

    def set_playhead_ms(self, ms: int | None) -> None:
        self._timeline_canvas.set_playhead_ms(ms)

    def _on_play_from_button_clicked(self) -> None:
        if self._is_busy or self._editor.document.is_empty:
            return
        self.play_from_requested.emit(int(self._timeline_canvas.playhead_ms() or 0))

    def _on_canvas_play_from_requested(self, ms: int) -> None:
        if self._is_busy or self._editor.document.is_empty:
            return
        self.play_from_requested.emit(max(0, int(ms)))

    def _on_canvas_range_changed(self, value: object) -> None:
        if isinstance(value, tuple) and len(value) == 2:
            a, b = int(value[0]), int(value[1])
            self._range_selection = (min(a, b), max(a, b)) if a != b else None
        else:
            self._range_selection = None
        self._sync_range_menu_enabled()

    def _sync_range_menu_enabled(self) -> None:
        has_range = self._range_selection is not None
        locked = bool(self._editor.document.locked)
        self._act_range_cut.setEnabled(has_range and not self._is_busy and not locked)
        self._act_range_dup.setEnabled(has_range and not self._is_busy and not locked)
        self._act_range_export.setEnabled(has_range and not self._is_busy)

    def _on_cut_range(self) -> None:
        if self._is_busy or self._range_selection is None:
            return
        a, b = self._range_selection
        try:
            count = self._editor.cut_range(a, b, close_gap=True)
        except (LockedMacroError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self._timeline_canvas.clear_range_selection()
        self._range_selection = None
        self._sync_range_menu_enabled()
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.range_cut_hint", count=count))

    def _on_duplicate_range(self) -> None:
        if self._is_busy or self._range_selection is None:
            return
        a, b = self._range_selection
        try:
            count = self._editor.duplicate_range(a, b)
        except (LockedMacroError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.range_dup_hint", count=count))

    def _on_export_range(self) -> None:
        if self._is_busy or self._range_selection is None:
            return
        a, b = self._range_selection
        try:
            extracted = self._editor.extract_range_document(
                a, b, name=f"{self._editor.document.name} [{a}-{b}ms]"
            )
        except ValueError as exc:
            self.status_hint.emit(str(exc))
            return
        start_dir = str(self._macros_dir) if self._macros_dir is not None else ""
        selected, _ = QFileDialog.getSaveFileName(
            self,
            tr("macro.range_export_title"),
            start_dir,
            "Macros (*.macker.json *.json)",
        )
        if not selected:
            return
        target = Path(selected)
        if not target.name.lower().endswith((".macker.json", ".macker", ".json")):
            target = target.with_name(f"{target.name}.macker.json")
        try:
            save_macro(extracted, target)
        except Exception as exc:
            self.status_hint.emit(str(exc))
            return
        self.status_hint.emit(tr("macro.range_export_ok", name=target.name))

    def set_inspector_visible(self, visible: bool, *, emit: bool = False) -> None:
        state = bool(visible)
        self._inspector_visible = state
        self._inspector_panel.setVisible(state)
        self._inspector_btn.blockSignals(True)
        self._inspector_btn.setChecked(state)
        self._inspector_btn.blockSignals(False)
        if state:
            self._sync_inspector_from_selection()
        if emit:
            self.inspector_visibility_changed.emit(state)

    def is_inspector_visible(self) -> bool:
        return self._inspector_visible

    def open_inspector_toggle(self) -> None:
        self.set_inspector_visible(not self._inspector_visible, emit=True)

    def _on_inspector_toggle_clicked(self, checked: bool) -> None:
        self.set_inspector_visible(checked, emit=True)

    def _sync_inspector_from_selection(self) -> None:
        doc = self._editor.document
        self._inspector_panel.set_read_only(self._is_busy or doc.locked)
        if self._selected_marker_id is not None:
            for mk in doc.markers:
                if mk.id == self._selected_marker_id:
                    self._inspector_panel.show_marker(mk)
                    return
            self._selected_marker_id = None
        if self._selected_sub_loop_id is not None:
            for sl in doc.sub_loops:
                if sl.id == self._selected_sub_loop_id:
                    self._inspector_panel.show_sub_loop(sl)
                    return
            self._selected_sub_loop_id = None
        selected = self._selected_items()
        if len(selected) == 0:
            self._inspector_panel.show_notes(doc.notes)
        elif len(selected) > 1:
            self._inspector_panel.show_multi(len(selected))
        else:
            item = selected[0]
            if item.category == "keyboard" and item.keyboard_action is not None:
                self._inspector_panel.show_keyboard(item.keyboard_action)
            elif item.category == "wait" and item.wait_action is not None:
                self._inspector_panel.show_wait(item.wait_action)
            elif item.category == "mouse" and item.mouse_event is not None:
                self._inspector_panel.show_mouse(item.mouse_event)
            else:
                self._inspector_panel.show_notes(doc.notes)

    def _on_canvas_marker_selected(self, marker_id: str) -> None:
        self._selected_marker_id = marker_id
        self._selected_sub_loop_id = None
        self._sync_inspector_from_selection()

    def _on_canvas_sub_loop_selected(self, block_id: str) -> None:
        self._selected_sub_loop_id = block_id
        self._selected_marker_id = None
        self._sync_inspector_from_selection()

    def _on_inspector_notes_changed(self, notes: str) -> None:
        if self._is_busy:
            return
        try:
            self._editor.set_notes(notes)
        except (LockedMacroError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.notes_updated"))

    def _on_inspector_keyboard_updated(
        self, action_id: str, start_ms: int, duration_ms: int
    ) -> None:
        if self._is_busy:
            return
        try:
            self._editor.update_timing(
                action_id, start_ms=start_ms, duration_ms=duration_ms
            )
        except (LockedMacroError, ReadOnlyEventError, EventNotFoundError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline(select_item_id=action_id)
        self.document_changed.emit()

    def _on_inspector_wait_updated(
        self,
        action_id: str,
        start_ms: int,
        duration_ms: int,
        jitter_ms: int,
        label: str,
    ) -> None:
        if self._is_busy:
            return
        try:
            self._editor.update_wait_action(
                action_id,
                start_ms=start_ms,
                duration_ms=duration_ms,
                jitter_ms=jitter_ms,
                label=label,
            )
        except (LockedMacroError, EventNotFoundError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline(select_item_id=action_id)
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.wait_updated"))

    def _on_inspector_sub_loop_updated(
        self,
        block_id: str,
        start_ms: int,
        end_ms: int,
        repeats: int,
        label: str,
    ) -> None:
        if self._is_busy:
            return
        try:
            self._editor.update_sub_loop(
                block_id,
                start_ms=start_ms,
                end_ms=end_ms,
                repeats=repeats,
                label=label,
            )
        except (LockedMacroError, EventNotFoundError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self._selected_sub_loop_id = block_id
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.sub_loop_updated"))

    def _on_inspector_sub_loop_deleted(self, block_id: str) -> None:
        if self._is_busy:
            return
        try:
            deleted = self._editor.delete_sub_loop(block_id)
        except LockedMacroError as exc:
            self.status_hint.emit(str(exc))
            return
        if deleted:
            self._selected_sub_loop_id = None
            self.refresh_timeline()
            self.document_changed.emit()
            self.status_hint.emit(tr("macro.sub_loop_deleted"))

    def _on_inspector_marker_updated(
        self, marker_id: str, time_ms: int, label: str, color: str
    ) -> None:
        if self._is_busy:
            return
        try:
            self._editor.update_marker(
                marker_id, time_ms=time_ms, label=label, color=color
            )
        except (LockedMacroError, EventNotFoundError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self._selected_marker_id = marker_id
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.marker_updated"))

    def _on_inspector_marker_deleted(self, marker_id: str) -> None:
        if self._is_busy:
            return
        try:
            deleted = self._editor.delete_marker(marker_id)
        except LockedMacroError as exc:
            self.status_hint.emit(str(exc))
            return
        if deleted:
            self._selected_marker_id = None
            self.refresh_timeline()
            self.document_changed.emit()
            self.status_hint.emit(tr("macro.marker_deleted"))

    def _on_staircase_dialog(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        selected = [i for i in self._selected_items() if i.category == "keyboard"]
        if not selected:
            self.status_hint.emit(tr("macro.batch_need_selection"))
            return
        step, ok = QInputDialog.getInt(
            self,
            tr("macro.staircase_title"),
            tr("macro.staircase_prompt"),
            50,
            0,
            60_000,
            10,
        )
        if not ok:
            return
        self._on_staircase_selected(step)

    def _on_staircase_selected(self, step_ms: int) -> None:
        if self._is_busy:
            return
        kb_ids = [i.item_id for i in self._selected_items() if i.category == "keyboard"]
        if not kb_ids:
            self.status_hint.emit(tr("macro.batch_need_selection"))
            return
        try:
            count = self._editor.staircase_actions(kb_ids, step_ms=int(step_ms))
        except (LockedMacroError, ReadOnlyEventError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(
            tr("macro.staircase_hint", count=count, step=int(step_ms))
        )

    def _on_stretch_dialog(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        selected = [i for i in self._selected_items() if i.category == "keyboard"]
        if not selected:
            self.status_hint.emit(tr("macro.batch_need_selection"))
            return
        factor, ok = QInputDialog.getDouble(
            self,
            tr("macro.stretch_title"),
            tr("macro.stretch_prompt"),
            1.5,
            0.1,
            10.0,
            2,
        )
        if not ok:
            return
        self._on_stretch_selected(factor)

    def _on_stretch_selected(self, factor: float) -> None:
        if self._is_busy:
            return
        kb_ids = [i.item_id for i in self._selected_items() if i.category == "keyboard"]
        if not kb_ids:
            self.status_hint.emit(tr("macro.batch_need_selection"))
            return
        try:
            count = self._editor.stretch_actions(kb_ids, factor=float(factor))
        except (LockedMacroError, ReadOnlyEventError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(
            tr("macro.stretch_hint", count=count, factor=f"{float(factor):.2f}")
        )

    def _on_chord_shortcut(self) -> None:
        if self.isVisible() and not self._is_busy:
            self.open_chord_text_dialog()

    def open_chord_text_dialog(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        default_ms = self._timeline_canvas.playhead_ms() or self._editor.document.total_duration_ms
        dlg = ChordOrTextDialog(
            default_start_ms=default_ms,
            theme=self._theme,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            if dlg.mode() == "chord":
                keys, start_ms, dur_ms = dlg.chord_payload()
                created = self._editor.insert_chord(
                    keys, start_ms=start_ms, duration_ms=dur_ms
                )
                msg = tr("macro.chord_inserted", count=len(created))
            else:
                text, start_ms, dur_ms, gap_ms = dlg.text_payload()
                created = self._editor.insert_text_actions(
                    text,
                    start_ms=start_ms,
                    key_duration_ms=dur_ms,
                    gap_ms=gap_ms,
                )
                msg = tr("macro.text_conv_inserted", count=len(created))
        except (LockedMacroError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(msg)

    def add_wait_dialog(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        default_ms = self._timeline_canvas.playhead_ms() or self._editor.document.total_duration_ms
        dlg = WaitActionDialog(
            default_start_ms=default_ms,
            theme=self._theme,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            action = self._editor.add_wait_action(dlg.get_action())
        except (LockedMacroError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline(select_item_id=action.id)
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.wait_added", duration=action.duration_ms))

    def add_sub_loop_dialog(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        if self._range_selection is not None:
            start_ms, end_ms = self._range_selection
        else:
            start_ms = 0
            end_ms = max(1000, self._editor.document.total_duration_ms)
        dlg = SubLoopDialog(
            default_start_ms=start_ms,
            default_end_ms=end_ms,
            theme=self._theme,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            block = self._editor.add_sub_loop(dlg.get_block())
        except (LockedMacroError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self._selected_sub_loop_id = block.id
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.sub_loop_added", repeats=block.repeats))

    def _on_add_marker_at_playhead(self) -> None:
        self.add_marker_at(self._timeline_canvas.playhead_ms() or 0)

    def add_marker_at(self, ms: int) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        label, ok = QInputDialog.getText(
            self,
            tr("macro.marker_dialog_title"),
            tr("macro.marker_dialog_prompt"),
            text=tr("macro.marker_default_label"),
        )
        if not ok:
            return
        clean = label.strip()
        if not clean:
            return
        try:
            mk = self._editor.add_marker(
                TimelineMarker(time_ms=max(0, int(ms)), label=clean)
            )
        except (LockedMacroError, ValueError) as exc:
            self.status_hint.emit(str(exc))
            return
        self._selected_marker_id = mk.id
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.marker_added", label=mk.label, ms=mk.time_ms))

    def copy_share_code(self) -> None:
        if self._is_busy:
            return
        try:
            code = encode_macro_share_code(self._editor.document)
        except ShareCodecError as exc:
            self.status_hint.emit(str(exc))
            return
        app = QApplication.instance()
        if app is not None and isinstance(app, QApplication):
            app.clipboard().setText(code)
        self.status_hint.emit(tr("macro.share_copied"))

    def import_share_code(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        prefill = ""
        app = QApplication.instance()
        if app is not None and isinstance(app, QApplication):
            clip = app.clipboard().text().strip()
            if clip.startswith("MACKER1:"):
                prefill = clip
        dlg = ShareImportDialog(
            initial_code=prefill,
            theme=self._theme,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        doc = dlg.decoded_document()
        if doc is None:
            return
        try:
            self.load_document_into_ui(doc, dirty=True, undoable=True)
        except LockedMacroError as exc:
            self.status_hint.emit(str(exc))
            return
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.share_import_ok"))

    def open_templates_dialog(self) -> None:
        if self._is_busy:
            return
        if self._editor.document.locked:
            self.status_hint.emit(tr("macro.locked_hint"))
            return
        dlg = TemplatesDialog(parent=self, theme=self._theme)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        doc = dlg.selected_document()
        if doc is None:
            return
        try:
            self.load_document_into_ui(doc, dirty=True, undoable=True)
        except LockedMacroError as exc:
            self.status_hint.emit(str(exc))
            return
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.template_loaded", name=doc.name))

    def open_backup_dialog(self) -> None:
        if self._is_busy:
            return
        if self._current_macro_path is None:
            self.status_hint.emit(tr("macro.backup_need_saved"))
            return
        entries = list_backups(self._current_macro_path)
        if not entries:
            self.status_hint.emit(tr("macro.backup_none"))
            return
        dlg = BackupRestoreDialog(
            parent=self,
            entries=entries,
            source_path=self._current_macro_path,
            theme=self._theme,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        doc = dlg.restored_document()
        if doc is None:
            return
        try:
            self.load_document_into_ui(doc, dirty=True, undoable=True)
        except LockedMacroError as exc:
            self.status_hint.emit(str(exc))
            return
        self.document_changed.emit()
        self.status_hint.emit(tr("macro.backup_restored"))

    def open_pack_dialog(self) -> None:
        if self._is_busy:
            return
        dlg = PackDialog(
            parent=self,
            macros_dir=self._macros_dir,
            config_path=self._config_path,
            library_meta_path=self._library_meta_path,
            theme=self._theme,
        )
        dlg.exec()

    def toggle_lock(self) -> None:
        if self._is_busy:
            return
        new_locked = not bool(self._editor.document.locked)
        self._editor.set_locked(new_locked)
        self._sync_lock_state()
        self.set_runtime_state(
            recording=self._recording,
            playback_state=self._playback_state,
            countdown_kind=self._countdown_kind,
            countdown_left=self._countdown_left,
            external_busy=self._external_busy,
        )
        self.document_changed.emit()
        self.status_hint.emit(
            tr("macro.lock_on_hint") if new_locked else tr("macro.lock_off_hint")
        )

    def _update_lock_visuals(self) -> None:
        locked = bool(self._editor.document.locked)
        self._lock_btn.blockSignals(True)
        self._lock_btn.setChecked(locked)
        self._lock_btn.setText(
            tr("macro.unlock_btn") if locked else tr("macro.lock_btn")
        )
        self._lock_btn.blockSignals(False)
        self._lock_banner.setVisible(locked)

    def _sync_lock_state(self) -> None:
        locked = bool(self._editor.document.locked)
        self._timeline_canvas.set_locked(locked)
        self._inspector_panel.set_read_only(self._is_busy or locked)
        self._update_lock_visuals()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Encaminha drag & drop de arquivos de macro para a MainWindow."""
        etype = event.type()
        if etype in (
            QEvent.Type.DragEnter,
            QEvent.Type.DragMove,
            QEvent.Type.DragLeave,
            QEvent.Type.Drop,
        ) and watched in (
            getattr(self, "_name_edit", None),
            getattr(self, "_search_edit", None),
        ):
            if etype == QEvent.Type.DragLeave:
                win = self.window()
                if win is not None and win is not self:
                    QCoreApplication.sendEvent(win, event)
            elif isinstance(
                event, (QDragEnterEvent, QDragMoveEvent, QDropEvent)
            ):
                mime = event.mimeData()
                if mime is not None and mime.hasUrls():
                    urls = mime.urls()
                    if len(urls) == 1 and urls[0].isLocalFile():
                        candidate = Path(urls[0].toLocalFile())
                        if is_supported_macro_file(candidate):
                            win = self.window()
                            if win is not None and win is not self:
                                QCoreApplication.sendEvent(win, event)
                            return True
        return super().eventFilter(watched, event)
