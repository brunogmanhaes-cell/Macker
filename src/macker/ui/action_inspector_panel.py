"""Inspetor lateral contextual de propriedades para ações e metadados da timeline."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from macker.core.i18n import tr
from macker.models.custom_theme import validate_hex_color
from macker.models.events import (
    MAX_EVENT_TIME_MS,
    MAX_MARKER_LABEL_LENGTH,
    MAX_NOTES_LENGTH,
    MAX_SUB_LOOP_REPEATS,
    KeyboardAction,
    MouseEvent,
    SubLoopBlock,
    TimelineMarker,
    WaitAction,
)
from macker.ui.theme import ThemeName, get_tokens, normalize_theme

PAGE_NOTES = 0
PAGE_KEYBOARD = 1
PAGE_WAIT = 2
PAGE_SUB_LOOP = 3
PAGE_MARKER = 4
PAGE_MOUSE = 5
PAGE_MULTI = 6


class ActionInspectorPanel(QFrame):
    """Painel lateral retrátil exibindo/editando propriedades do item selecionado."""

    notes_changed = Signal(str)
    keyboard_updated = Signal(str, int, int)
    wait_updated = Signal(str, int, int, int, str)
    sub_loop_updated = Signal(str, int, int, int, str)
    sub_loop_deleted = Signal(str)
    marker_updated = Signal(str, int, str, str)
    marker_deleted = Signal(str)
    staircase_requested = Signal(int)
    stretch_requested = Signal(float)
    shift_requested = Signal(int)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        theme: ThemeName = "dark",
    ) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumWidth(220)
        self.setMaximumWidth(340)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        self._theme: ThemeName = normalize_theme(theme)
        self._read_only: bool = False
        self._current_keyboard_id: str = ""
        self._current_wait_id: str = ""
        self._current_sub_loop_id: str = ""
        self._current_marker_id: str = ""
        self._current_marker_color: str = "#3B82F6"
        self._current_mouse_event: MouseEvent | None = None
        self._multi_count: int = 0

        self._build_ui()
        self.set_theme(self._theme)
        self.retranslate_ui()
        self.set_read_only(False)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        self._header_title = QLabel()
        self._header_title.setObjectName("sectionLabel")
        root.addWidget(self._header_title)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_notes_page())
        self._stack.addWidget(self._build_keyboard_page())
        self._stack.addWidget(self._build_wait_page())
        self._stack.addWidget(self._build_sub_loop_page())
        self._stack.addWidget(self._build_marker_page())
        self._stack.addWidget(self._build_mouse_page())
        self._stack.addWidget(self._build_multi_page())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self._stack)
        root.addWidget(scroll, 1)

    def _build_notes_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._notes_hint = QLabel()
        self._notes_hint.setWordWrap(True)
        layout.addWidget(self._notes_hint)

        self._notes_edit = QPlainTextEdit()
        self._notes_edit.setMinimumHeight(140)
        self._notes_edit.textChanged.connect(self._on_notes_text_changed)
        layout.addWidget(self._notes_edit, 1)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        self._notes_count_label = QLabel()
        footer.addWidget(self._notes_count_label, 1)

        self._notes_apply_btn = QPushButton()
        self._notes_apply_btn.clicked.connect(self._emit_notes_changed)
        footer.addWidget(self._notes_apply_btn)
        layout.addLayout(footer)

        return page

    def _build_keyboard_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self._kb_key_badge = QLabel("—")
        self._kb_key_badge.setObjectName("keyBadge")
        self._kb_key_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._kb_key_badge)

        form = QFormLayout()
        form.setSpacing(8)

        self._kb_meta_title = QLabel()
        self._kb_meta_value = QLabel("—")
        self._kb_meta_value.setWordWrap(True)
        form.addRow(self._kb_meta_title, self._kb_meta_value)

        self._kb_start_label = QLabel()
        self._kb_start_spin = QSpinBox()
        self._kb_start_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._kb_start_spin.setSingleStep(10)
        self._kb_start_spin.setSuffix(" ms")
        form.addRow(self._kb_start_label, self._kb_start_spin)

        self._kb_duration_label = QLabel()
        self._kb_duration_spin = QSpinBox()
        self._kb_duration_spin.setRange(1, MAX_EVENT_TIME_MS)
        self._kb_duration_spin.setSingleStep(10)
        self._kb_duration_spin.setSuffix(" ms")
        form.addRow(self._kb_duration_label, self._kb_duration_spin)

        layout.addLayout(form)

        self._kb_apply_btn = QPushButton()
        self._kb_apply_btn.clicked.connect(self._emit_keyboard_updated)
        layout.addWidget(self._kb_apply_btn)
        layout.addStretch(1)
        return page

    def _build_wait_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)

        self._wait_start_label = QLabel()
        self._wait_start_spin = QSpinBox()
        self._wait_start_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._wait_start_spin.setSingleStep(10)
        self._wait_start_spin.setSuffix(" ms")
        form.addRow(self._wait_start_label, self._wait_start_spin)

        self._wait_duration_label = QLabel()
        self._wait_duration_spin = QSpinBox()
        self._wait_duration_spin.setRange(1, MAX_EVENT_TIME_MS)
        self._wait_duration_spin.setSingleStep(10)
        self._wait_duration_spin.setSuffix(" ms")
        form.addRow(self._wait_duration_label, self._wait_duration_spin)

        self._wait_jitter_label = QLabel()
        self._wait_jitter_spin = QSpinBox()
        self._wait_jitter_spin.setRange(0, 60_000)
        self._wait_jitter_spin.setSingleStep(5)
        self._wait_jitter_spin.setSuffix(" ms")
        form.addRow(self._wait_jitter_label, self._wait_jitter_spin)

        self._wait_text_label = QLabel()
        self._wait_label_edit = QLineEdit()
        self._wait_label_edit.setMaxLength(MAX_MARKER_LABEL_LENGTH)
        form.addRow(self._wait_text_label, self._wait_label_edit)

        layout.addLayout(form)

        self._wait_apply_btn = QPushButton()
        self._wait_apply_btn.clicked.connect(self._emit_wait_updated)
        layout.addWidget(self._wait_apply_btn)
        layout.addStretch(1)
        return page

    def _build_sub_loop_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)

        self._sl_start_label = QLabel()
        self._sl_start_spin = QSpinBox()
        self._sl_start_spin.setRange(0, MAX_EVENT_TIME_MS - 1)
        self._sl_start_spin.setSingleStep(10)
        self._sl_start_spin.setSuffix(" ms")
        form.addRow(self._sl_start_label, self._sl_start_spin)

        self._sl_end_label = QLabel()
        self._sl_end_spin = QSpinBox()
        self._sl_end_spin.setRange(1, MAX_EVENT_TIME_MS)
        self._sl_end_spin.setSingleStep(10)
        self._sl_end_spin.setSuffix(" ms")
        form.addRow(self._sl_end_label, self._sl_end_spin)

        self._sl_repeats_label = QLabel()
        self._sl_repeats_spin = QSpinBox()
        self._sl_repeats_spin.setRange(1, MAX_SUB_LOOP_REPEATS)
        self._sl_repeats_spin.setSuffix("x")
        form.addRow(self._sl_repeats_label, self._sl_repeats_spin)

        self._sl_text_label = QLabel()
        self._sl_label_edit = QLineEdit()
        self._sl_label_edit.setMaxLength(MAX_MARKER_LABEL_LENGTH)
        form.addRow(self._sl_text_label, self._sl_label_edit)

        layout.addLayout(form)

        self._sl_error_label = QLabel()
        self._sl_error_label.setWordWrap(True)
        self._sl_error_label.setVisible(False)
        layout.addWidget(self._sl_error_label)

        btns = QHBoxLayout()
        btns.setSpacing(6)
        self._sl_apply_btn = QPushButton()
        self._sl_apply_btn.clicked.connect(self._emit_sub_loop_updated)
        self._sl_delete_btn = QPushButton()
        self._sl_delete_btn.clicked.connect(self._emit_sub_loop_deleted)
        btns.addWidget(self._sl_apply_btn, 1)
        btns.addWidget(self._sl_delete_btn)
        layout.addLayout(btns)
        layout.addStretch(1)
        return page

    def _build_marker_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)

        self._mk_time_label = QLabel()
        self._mk_time_spin = QSpinBox()
        self._mk_time_spin.setRange(0, MAX_EVENT_TIME_MS)
        self._mk_time_spin.setSingleStep(10)
        self._mk_time_spin.setSuffix(" ms")
        form.addRow(self._mk_time_label, self._mk_time_spin)

        self._mk_text_label = QLabel()
        self._mk_label_edit = QLineEdit()
        self._mk_label_edit.setMaxLength(MAX_MARKER_LABEL_LENGTH)
        form.addRow(self._mk_text_label, self._mk_label_edit)

        self._mk_color_label = QLabel()
        color_row = QHBoxLayout()
        color_row.setSpacing(6)
        self._mk_color_edit = QLineEdit(self._current_marker_color)
        self._mk_color_edit.setMaxLength(7)
        self._mk_color_edit.editingFinished.connect(self._sync_marker_color_edit)
        self._mk_color_btn = QPushButton()
        self._mk_color_btn.setFixedWidth(34)
        self._mk_color_btn.clicked.connect(self._pick_marker_color)
        color_row.addWidget(self._mk_color_edit, 1)
        color_row.addWidget(self._mk_color_btn)
        form.addRow(self._mk_color_label, color_row)

        layout.addLayout(form)

        self._mk_error_label = QLabel()
        self._mk_error_label.setWordWrap(True)
        self._mk_error_label.setVisible(False)
        layout.addWidget(self._mk_error_label)

        btns = QHBoxLayout()
        btns.setSpacing(6)
        self._mk_apply_btn = QPushButton()
        self._mk_apply_btn.clicked.connect(self._emit_marker_updated)
        self._mk_delete_btn = QPushButton()
        self._mk_delete_btn.clicked.connect(self._emit_marker_deleted)
        btns.addWidget(self._mk_apply_btn, 1)
        btns.addWidget(self._mk_delete_btn)
        layout.addLayout(btns)
        layout.addStretch(1)
        return page

    def _build_mouse_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._mouse_ro_badge = QLabel()
        self._mouse_ro_badge.setWordWrap(True)
        self._mouse_ro_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._mouse_ro_badge)

        form = QFormLayout()
        form.setSpacing(6)

        self._ms_type_title = QLabel()
        self._ms_type_val = QLabel("—")
        form.addRow(self._ms_type_title, self._ms_type_val)

        self._ms_time_title = QLabel()
        self._ms_time_val = QLabel("—")
        form.addRow(self._ms_time_title, self._ms_time_val)

        self._ms_pos_title = QLabel()
        self._ms_pos_val = QLabel("—")
        form.addRow(self._ms_pos_title, self._ms_pos_val)

        self._ms_mode_title = QLabel()
        self._ms_mode_val = QLabel("—")
        form.addRow(self._ms_mode_title, self._ms_mode_val)

        self._ms_btn_title = QLabel()
        self._ms_btn_val = QLabel("—")
        form.addRow(self._ms_btn_title, self._ms_btn_val)

        self._ms_wheel_title = QLabel()
        self._ms_wheel_val = QLabel("—")
        form.addRow(self._ms_wheel_title, self._ms_wheel_val)

        layout.addLayout(form)
        layout.addStretch(1)
        return page

    def _build_multi_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self._multi_count_label = QLabel()
        self._multi_count_label.setWordWrap(True)
        layout.addWidget(self._multi_count_label)

        stair_row = QHBoxLayout()
        stair_row.setSpacing(6)
        self._multi_stair_spin = QSpinBox()
        self._multi_stair_spin.setRange(0, 60_000)
        self._multi_stair_spin.setSingleStep(10)
        self._multi_stair_spin.setValue(50)
        self._multi_stair_spin.setSuffix(" ms")
        self._multi_stair_btn = QPushButton()
        self._multi_stair_btn.clicked.connect(self._emit_staircase_requested)
        stair_row.addWidget(self._multi_stair_spin, 1)
        stair_row.addWidget(self._multi_stair_btn)
        layout.addLayout(stair_row)

        stretch_row = QHBoxLayout()
        stretch_row.setSpacing(6)
        self._multi_stretch_spin = QDoubleSpinBox()
        self._multi_stretch_spin.setRange(0.25, 4.0)
        self._multi_stretch_spin.setSingleStep(0.25)
        self._multi_stretch_spin.setDecimals(2)
        self._multi_stretch_spin.setValue(1.5)
        self._multi_stretch_spin.setSuffix("x")
        self._multi_stretch_btn = QPushButton()
        self._multi_stretch_btn.clicked.connect(self._emit_stretch_requested)
        stretch_row.addWidget(self._multi_stretch_spin, 1)
        stretch_row.addWidget(self._multi_stretch_btn)
        layout.addLayout(stretch_row)

        shift_row = QHBoxLayout()
        shift_row.setSpacing(6)
        self._multi_shift_spin = QSpinBox()
        self._multi_shift_spin.setRange(-MAX_EVENT_TIME_MS, MAX_EVENT_TIME_MS)
        self._multi_shift_spin.setSingleStep(50)
        self._multi_shift_spin.setValue(100)
        self._multi_shift_spin.setSuffix(" ms")
        self._multi_shift_btn = QPushButton()
        self._multi_shift_btn.clicked.connect(self._emit_shift_requested)
        shift_row.addWidget(self._multi_shift_spin, 1)
        shift_row.addWidget(self._multi_shift_btn)
        layout.addLayout(shift_row)

        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def show_notes(self, notes: str) -> None:
        safe = str(notes or "")[:MAX_NOTES_LENGTH]
        with QSignalBlocker(self._notes_edit):
            self._notes_edit.setPlainText(safe)
        self._update_notes_count()
        self._stack.setCurrentIndex(PAGE_NOTES)
        self._update_header_title()

    def show_keyboard(self, action: KeyboardAction) -> None:
        self._current_keyboard_id = action.id
        self._kb_key_badge.setText(action.key_name)
        ext_flag = tr("inspector.yes") if action.extended else tr("inspector.no")
        self._kb_meta_value.setText(
            f"VK 0x{action.vk_code:02X} ({action.vk_code}) | "
            f"SC 0x{action.scan_code:02X} | Ext: {ext_flag}"
        )
        with QSignalBlocker(self._kb_start_spin), QSignalBlocker(self._kb_duration_spin):
            self._kb_start_spin.setValue(int(action.start_ms))
            self._kb_duration_spin.setValue(int(action.duration_ms))
        self._stack.setCurrentIndex(PAGE_KEYBOARD)
        self._update_header_title()

    def show_wait(self, action: WaitAction) -> None:
        self._current_wait_id = action.id
        with (
            QSignalBlocker(self._wait_start_spin),
            QSignalBlocker(self._wait_duration_spin),
            QSignalBlocker(self._wait_jitter_spin),
            QSignalBlocker(self._wait_label_edit),
        ):
            self._wait_start_spin.setValue(int(action.start_ms))
            self._wait_duration_spin.setValue(int(action.duration_ms))
            self._wait_jitter_spin.setValue(int(action.jitter_ms))
            self._wait_label_edit.setText(action.label)
        self._stack.setCurrentIndex(PAGE_WAIT)
        self._update_header_title()

    def show_sub_loop(self, block: SubLoopBlock) -> None:
        self._current_sub_loop_id = block.id
        self._sl_error_label.setVisible(False)
        with (
            QSignalBlocker(self._sl_start_spin),
            QSignalBlocker(self._sl_end_spin),
            QSignalBlocker(self._sl_repeats_spin),
            QSignalBlocker(self._sl_label_edit),
        ):
            self._sl_start_spin.setValue(int(block.start_ms))
            self._sl_end_spin.setValue(int(block.end_ms))
            self._sl_repeats_spin.setValue(int(block.repeats))
            self._sl_label_edit.setText(block.label)
        self._stack.setCurrentIndex(PAGE_SUB_LOOP)
        self._update_header_title()

    def show_marker(self, marker: TimelineMarker) -> None:
        self._current_marker_id = marker.id
        self._current_marker_color = marker.color
        self._mk_error_label.setVisible(False)
        with (
            QSignalBlocker(self._mk_time_spin),
            QSignalBlocker(self._mk_label_edit),
            QSignalBlocker(self._mk_color_edit),
        ):
            self._mk_time_spin.setValue(int(marker.time_ms))
            self._mk_label_edit.setText(marker.label)
            self._mk_color_edit.setText(marker.color)
        self._update_marker_swatch()
        self._stack.setCurrentIndex(PAGE_MARKER)
        self._update_header_title()

    def show_mouse(self, event: MouseEvent) -> None:
        self._current_mouse_event = event
        self._refresh_mouse_labels()
        self._stack.setCurrentIndex(PAGE_MOUSE)
        self._update_header_title()

    def show_multi(self, count: int) -> None:
        self._multi_count = max(0, int(count))
        self._refresh_multi_label()
        self._stack.setCurrentIndex(PAGE_MULTI)
        self._update_header_title()

    def set_read_only(self, read_only: bool) -> None:
        self._read_only = bool(read_only)
        editable = not self._read_only

        # Mantém notas visíveis e selecionáveis para leitura/cópia.
        self._notes_edit.setReadOnly(self._read_only)
        self._notes_apply_btn.setEnabled(editable)

        for widget in (
            self._kb_start_spin,
            self._kb_duration_spin,
            self._kb_apply_btn,
            self._wait_start_spin,
            self._wait_duration_spin,
            self._wait_jitter_spin,
            self._wait_label_edit,
            self._wait_apply_btn,
            self._sl_start_spin,
            self._sl_end_spin,
            self._sl_repeats_spin,
            self._sl_label_edit,
            self._sl_apply_btn,
            self._sl_delete_btn,
            self._mk_time_spin,
            self._mk_label_edit,
            self._mk_color_edit,
            self._mk_color_btn,
            self._mk_apply_btn,
            self._mk_delete_btn,
            self._multi_stair_spin,
            self._multi_stair_btn,
            self._multi_stretch_spin,
            self._multi_stretch_btn,
            self._multi_shift_spin,
            self._multi_shift_btn,
        ):
            widget.setEnabled(editable)

    def set_theme(self, theme: str) -> None:
        self._theme = normalize_theme(theme)
        t = get_tokens(self._theme)
        self._notes_hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        self._notes_count_label.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        self._kb_meta_value.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        self._sl_error_label.setStyleSheet(f"color: {t['danger']}; font-size: 11px;")
        self._mk_error_label.setStyleSheet(f"color: {t['danger']}; font-size: 11px;")
        self._sl_delete_btn.setStyleSheet(
            f"color: {t['danger']}; border-color: {t['danger']};"
        )
        self._mk_delete_btn.setStyleSheet(
            f"color: {t['danger']}; border-color: {t['danger']};"
        )
        self._mouse_ro_badge.setStyleSheet(
            f"background-color: {t['bg_elevated']}; "
            f"border: 1px solid {t['border']}; "
            f"border-radius: 6px; "
            f"color: {t['text_muted']}; "
            f"padding: 6px 8px; "
            f"font-size: 11px;"
        )
        self._multi_count_label.setStyleSheet(f"color: {t['text']}; font-weight: 600;")
        self._update_marker_swatch()

    def apply_theme(self, theme: str) -> None:
        self.set_theme(theme)

    def retranslate_ui(self) -> None:
        self._update_header_title()

        self._notes_hint.setText(tr("inspector.notes_hint"))
        self._notes_edit.setPlaceholderText(tr("inspector.notes_placeholder"))
        self._notes_apply_btn.setText(tr("inspector.apply"))
        self._update_notes_count()

        self._kb_meta_title.setText(tr("inspector.kb_codes"))
        self._kb_start_label.setText(tr("inspector.start_ms"))
        self._kb_duration_label.setText(tr("inspector.duration_ms"))
        self._kb_apply_btn.setText(tr("inspector.apply"))

        self._wait_start_label.setText(tr("inspector.start_ms"))
        self._wait_duration_label.setText(tr("inspector.duration_ms"))
        self._wait_jitter_label.setText(tr("inspector.jitter_ms"))
        self._wait_text_label.setText(tr("inspector.label"))
        self._wait_apply_btn.setText(tr("inspector.apply"))

        self._sl_start_label.setText(tr("inspector.start_ms"))
        self._sl_end_label.setText(tr("inspector.end_ms"))
        self._sl_repeats_label.setText(tr("inspector.repeats"))
        self._sl_text_label.setText(tr("inspector.label"))
        self._sl_apply_btn.setText(tr("inspector.apply"))
        self._sl_delete_btn.setText(tr("inspector.delete"))
        self._sl_error_label.setText(tr("inspector.err_sub_loop_range"))

        self._mk_time_label.setText(tr("inspector.time_ms"))
        self._mk_text_label.setText(tr("inspector.label"))
        self._mk_color_label.setText(tr("inspector.color"))
        self._mk_color_btn.setToolTip(tr("inspector.pick_color"))
        self._mk_apply_btn.setText(tr("inspector.apply"))
        self._mk_delete_btn.setText(tr("inspector.delete"))
        self._mk_error_label.setText(tr("inspector.err_marker_label"))

        self._mouse_ro_badge.setText(tr("inspector.mouse_read_only"))
        self._ms_type_title.setText(tr("inspector.mouse_type"))
        self._ms_time_title.setText(tr("inspector.time_ms"))
        self._ms_pos_title.setText(tr("inspector.mouse_position"))
        self._ms_mode_title.setText(tr("inspector.mouse_coord_mode"))
        self._ms_btn_title.setText(tr("inspector.mouse_button"))
        self._ms_wheel_title.setText(tr("inspector.mouse_wheel"))
        self._refresh_mouse_labels()

        self._refresh_multi_label()
        self._multi_stair_btn.setText(tr("inspector.multi_staircase"))
        self._multi_stretch_btn.setText(tr("inspector.multi_stretch"))
        self._multi_shift_btn.setText(tr("inspector.multi_shift"))

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _update_header_title(self) -> None:
        idx = self._stack.currentIndex()
        if idx == PAGE_NOTES:
            self._header_title.setText(tr("inspector.title_notes"))
        elif idx == PAGE_KEYBOARD:
            self._header_title.setText(tr("inspector.title_keyboard"))
        elif idx == PAGE_WAIT:
            self._header_title.setText(tr("inspector.title_wait"))
        elif idx == PAGE_SUB_LOOP:
            self._header_title.setText(tr("inspector.title_sub_loop"))
        elif idx == PAGE_MARKER:
            self._header_title.setText(tr("inspector.title_marker"))
        elif idx == PAGE_MOUSE:
            self._header_title.setText(tr("inspector.title_mouse"))
        else:
            self._header_title.setText(tr("inspector.title_multi"))

    def _on_notes_text_changed(self) -> None:
        text = self._notes_edit.toPlainText()
        if len(text) > MAX_NOTES_LENGTH:
            cursor = self._notes_edit.textCursor()
            pos = min(cursor.position(), MAX_NOTES_LENGTH)
            with QSignalBlocker(self._notes_edit):
                self._notes_edit.setPlainText(text[:MAX_NOTES_LENGTH])
                cursor = self._notes_edit.textCursor()
                cursor.setPosition(pos)
                self._notes_edit.setTextCursor(cursor)
        self._update_notes_count()

    def _update_notes_count(self) -> None:
        length = len(self._notes_edit.toPlainText())
        self._notes_count_label.setText(f"{length}/{MAX_NOTES_LENGTH}")

    def _refresh_mouse_labels(self) -> None:
        ev = self._current_mouse_event
        if ev is None:
            for lbl in (
                self._ms_type_val,
                self._ms_time_val,
                self._ms_pos_val,
                self._ms_mode_val,
                self._ms_btn_val,
                self._ms_wheel_val,
            ):
                lbl.setText("—")
            return
        self._ms_type_val.setText(ev.event_type)
        self._ms_time_val.setText(f"{ev.timestamp_ms} ms")
        pos_text = f"({ev.x}, {ev.y})"
        if ev.rel_x is not None and ev.rel_y is not None:
            pos_text = f"{pos_text}  rel: ({ev.rel_x}, {ev.rel_y})"
        self._ms_pos_val.setText(pos_text)
        self._ms_mode_val.setText(ev.coord_mode)
        self._ms_btn_val.setText(ev.button if ev.button else "—")
        self._ms_wheel_val.setText(
            str(ev.wheel_delta) if ev.event_type == "wheel" else "—"
        )

    def _refresh_multi_label(self) -> None:
        self._multi_count_label.setText(
            tr("inspector.multi_selected", count=self._multi_count)
        )

    def _sync_marker_color_edit(self) -> None:
        raw = self._mk_color_edit.text().strip()
        try:
            normalized = validate_hex_color(raw)
        except ValueError:
            normalized = self._current_marker_color
        self._current_marker_color = normalized
        with QSignalBlocker(self._mk_color_edit):
            self._mk_color_edit.setText(normalized)
        self._update_marker_swatch()

    def _pick_marker_color(self) -> None:
        if self._read_only:
            return
        chosen = QColorDialog.getColor(QColor(self._current_marker_color), self)
        if not chosen.isValid():
            return
        self._current_marker_color = chosen.name().upper()
        with QSignalBlocker(self._mk_color_edit):
            self._mk_color_edit.setText(self._current_marker_color)
        self._update_marker_swatch()

    def _update_marker_swatch(self) -> None:
        t = get_tokens(self._theme)
        self._mk_color_btn.setStyleSheet(
            f"background-color: {self._current_marker_color}; "
            f"border: 1px solid {t['border_strong']}; "
            f"border-radius: 4px;"
        )

    def _emit_notes_changed(self) -> None:
        if self._read_only:
            return
        self.notes_changed.emit(self._notes_edit.toPlainText()[:MAX_NOTES_LENGTH])

    def _emit_keyboard_updated(self) -> None:
        if self._read_only or not self._current_keyboard_id:
            return
        self.keyboard_updated.emit(
            self._current_keyboard_id,
            int(self._kb_start_spin.value()),
            int(self._kb_duration_spin.value()),
        )

    def _emit_wait_updated(self) -> None:
        if self._read_only or not self._current_wait_id:
            return
        self.wait_updated.emit(
            self._current_wait_id,
            int(self._wait_start_spin.value()),
            int(self._wait_duration_spin.value()),
            int(self._wait_jitter_spin.value()),
            self._wait_label_edit.text().strip(),
        )

    def _emit_sub_loop_updated(self) -> None:
        if self._read_only or not self._current_sub_loop_id:
            return
        start_ms = int(self._sl_start_spin.value())
        end_ms = int(self._sl_end_spin.value())
        if end_ms <= start_ms:
            self._sl_error_label.setText(tr("inspector.err_sub_loop_range"))
            self._sl_error_label.setVisible(True)
            return
        self._sl_error_label.setVisible(False)
        self.sub_loop_updated.emit(
            self._current_sub_loop_id,
            start_ms,
            end_ms,
            int(self._sl_repeats_spin.value()),
            self._sl_label_edit.text().strip(),
        )

    def _emit_sub_loop_deleted(self) -> None:
        if self._read_only or not self._current_sub_loop_id:
            return
        self.sub_loop_deleted.emit(self._current_sub_loop_id)

    def _emit_marker_updated(self) -> None:
        if self._read_only or not self._current_marker_id:
            return
        label = self._mk_label_edit.text().strip()
        if not label:
            self._mk_error_label.setText(tr("inspector.err_marker_label"))
            self._mk_error_label.setVisible(True)
            return
        self._mk_error_label.setVisible(False)
        self._sync_marker_color_edit()
        self.marker_updated.emit(
            self._current_marker_id,
            int(self._mk_time_spin.value()),
            label,
            self._current_marker_color,
        )

    def _emit_marker_deleted(self) -> None:
        if self._read_only or not self._current_marker_id:
            return
        self.marker_deleted.emit(self._current_marker_id)

    def _emit_staircase_requested(self) -> None:
        if self._read_only:
            return
        self.staircase_requested.emit(int(self._multi_stair_spin.value()))

    def _emit_stretch_requested(self) -> None:
        if self._read_only:
            return
        self.stretch_requested.emit(float(self._multi_stretch_spin.value()))

    def _emit_shift_requested(self) -> None:
        if self._read_only:
            return
        self.shift_requested.emit(int(self._multi_shift_spin.value()))
