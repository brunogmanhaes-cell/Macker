"""Aba Macro Recorder v2.2: layout mínimo blindado em QScrollArea, FlowContainer, pasta macros/ e Live Feed."""

from __future__ import annotations

from collections.abc import Callable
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
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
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
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from macker.core.editor import (
    EventNotFoundError,
    MacroEditorService,
    ReadOnlyEventError,
    TimelineItem,
)
from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.i18n import tr
from macker.core.library import LibraryMacroEntry, is_supported_macro_file
from macker.core.mouse_simplify import preview_simplify_mouse_movement
from macker.core.player import PlaybackState
from macker.core.recorder import LiveRecordingSnapshot
from macker.models import (
    CaptureFilters,
    HotkeyConfig,
    HumanizationConfig,
    MacroDocument,
)
from macker.ui.flow_layout import FlowContainer
from macker.ui.key_edit_dialog import KeyEditDialog
from macker.ui.stable_combo import StableComboBox
from macker.ui.theme import ThemeName, get_tokens, make_icon
from macker.ui.timeline_canvas import TimelineCanvasWidget
from macker.ui.timeline_model import TimelineBarDelegate, TimelineTableModel


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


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

        form.addRow(tr("macro.humanize_speed"), self._speed_var_spin)
        form.addRow(tr("macro.humanize_key_jitter"), self._key_jitter_spin)
        form.addRow(tr("macro.humanize_delay_jitter"), self._delay_jitter_spin)
        form.addRow("", self._cb_smooth)
        form.addRow(tr("macro.humanize_steps"), self._curve_steps_spin)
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

    def _reset_defaults(self) -> None:
        self._speed_var_spin.setValue(0.0)
        self._key_jitter_spin.setValue(0)
        self._delay_jitter_spin.setValue(0)
        self._cb_smooth.setChecked(False)
        self._curve_steps_spin.setValue(12)

    def get_config(self) -> HumanizationConfig:
        return HumanizationConfig(
            speed_variance_pct=float(self._speed_var_spin.value()),
            key_duration_jitter_ms=int(self._key_jitter_spin.value()),
            cycle_delay_jitter_ms=int(self._delay_jitter_spin.value()),
            smooth_mouse_curves=self._cb_smooth.isChecked(),
            curve_steps=int(self._curve_steps_spin.value()),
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
        self.setMinimumWidth(360)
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
        _, before, after = preview_simplify_mouse_movement(self._mouse_events, eps)
        pct = ((before - after) / before * 100.0) if before > 0 else 0.0
        self._preview_lbl.setText(
            tr("macro.simplify_preview", before=before, after=after, pct=f"{pct:.0f}")
        )

    def epsilon_px(self) -> float:
        return float(self._spin.value())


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
        tp_bar.addWidget(self._tl_zoom_out_btn)
        tp_bar.addWidget(self._tl_zoom_in_btn)
        tp_bar.addWidget(self._tl_zoom_fit_btn)
        tp_bar.addWidget(self._tl_snap_cb)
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
        tp_lay.addWidget(self._timeline_canvas, 1)

        self._timeline_stack = QStackedWidget()
        self._timeline_stack.addWidget(self._table)
        self._timeline_stack.addWidget(self._timeline_page)
        self._syncing_selection = False
        tl_layout.addWidget(self._timeline_stack, 1)

        self._summary_label = QLabel("Teclado: 0  •  Mouse: 0  •  Duração: 0 ms")
        self._summary_label.setObjectName("mutedLabel")
        self._summary_label.setWordWrap(True)
        tl_layout.addWidget(self._summary_label)

        root.addWidget(timeline_card, 1)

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

        self.apply_theme(theme)
        self._refresh_action_buttons()
        self._update_edit_buttons()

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

        self._duplicate_macro_btn.setIcon(make_icon("copy", fg, 14))
        self._rename_macro_btn.setIcon(make_icon("edit", fg, 14))
        self._delete_macro_btn.setIcon(make_icon("trash", fg, 14))
        self._open_folder_btn.setIcon(make_icon("folder_open", fg, 14))
        self._new_btn.setIcon(make_icon("file_new", fg, 15))
        self._open_btn.setIcon(make_icon("folder", fg, 15))
        self._save_btn.setIcon(make_icon("save", fg, 15))
        self._add_key_btn.setIcon(make_icon("plus", fg, 14))
        self._edit_key_btn.setIcon(make_icon("edit", fg, 14))
        self._up_btn.setIcon(make_icon("up", fg, 14))
        self._down_btn.setIcon(make_icon("down", fg, 14))
        self._undo_btn.setIcon(make_icon("undo", fg, 14))
        self._redo_btn.setIcon(make_icon("redo", fg, 14))
        self._trim_btn.setIcon(make_icon("trim", fg, 14))
        self._shift_btn.setIcon(make_icon("shift_time", fg, 14))
        self._remove_all_key_btn.setIcon(make_icon("clear", fg, 14))
        self._delete_btn.setIcon(make_icon("trash", fg, 14))
        self._update_cards_toggle_visuals()
        self._update_infinity_icon()
        self._refresh_action_buttons()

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
        self._top_bar_host.sync_height()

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
        self._refresh_action_buttons()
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

        self.sync_metadata_from_document()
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

        self._record_btn.setEnabled(
            (not playing_active)
            and (not self._external_busy)
            and (countdown_kind in (None, "record"))
        )
        self._append_record_btn.setEnabled(
            (not busy) and (not self._editor.document.is_empty)
        )
        self._play_btn.setEnabled(
            (not recording)
            and (not self._external_busy)
            and (countdown_kind in (None, "play"))
            and (playing_active or counting or not self._editor.document.is_empty)
        )

        for widget in (
            self._library_combo,
            self._category_filter_combo,
            self._favorites_only_btn,
            self._library_search_edit,
            self._organize_macro_btn,
            self._new_btn,
            self._open_btn,
            self._save_btn,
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
            self._trim_btn,
            self._search_edit,
        ):
            widget.setEnabled(not busy)

        self._update_library_action_buttons()
        self._sync_favorite_button_state()
        self._throttle_spin.setEnabled(not busy and self._cb_mouse_move.isChecked())
        self._repeat_spin.setEnabled(not busy and not self._infinity_btn.isChecked())
        self._refresh_action_buttons()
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
                ids = [item.item_id for item in self._selected_items()]
                self._timeline_canvas.set_selected_ids(ids, emit=False)
            finally:
                self._syncing_selection = False
        self._update_edit_buttons()

    def _on_canvas_selection_changed(self, item_ids: list) -> None:
        if not self._syncing_selection:
            self._syncing_selection = True
            try:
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

    def _on_canvas_timing_committed(
        self, action_id: str, start_ms: int, duration_ms: int
    ) -> None:
        if self._is_busy:
            return
        try:
            self._editor.update_timing(
                action_id, start_ms=start_ms, duration_ms=duration_ms
            )
        except (ReadOnlyEventError, EventNotFoundError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline(select_item_id=action_id)
        self.document_changed.emit()

    def _on_canvas_multi_shift_committed(
        self, action_ids: list[str], delta_ms: int
    ) -> None:
        if self._is_busy or not action_ids or int(delta_ms) == 0:
            return
        kb_ids = {a.id for a in self._editor.document.keyboard_actions}
        editable_ids = [aid for aid in action_ids if aid in kb_ids]
        if not editable_ids:
            return
        try:
            self._editor.shift_actions_timing(editable_ids, int(delta_ms))
        except (ReadOnlyEventError, EventNotFoundError, ValueError) as exc:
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

        filter_suffix = (
            tr("macro.summary_showing", count=len(items))
            if self._search_edit.text().strip()
            else ""
        )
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
        self._append_record_btn.setEnabled(
            (not self._is_busy) and (not doc.is_empty)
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
        all_kb_selected = bool(editable_selected) and len(editable_selected) == len(selected)
        single_kb = editable_selected[0] if len(selected) == 1 and all_kb_selected else None

        self._edit_key_btn.setEnabled((not self._is_busy) and (single_kb is not None))
        self._delete_btn.setEnabled((not self._is_busy) and all_kb_selected)
        self._shift_btn.setEnabled((not self._is_busy) and all_kb_selected)
        self._remove_all_key_btn.setEnabled(
            (not self._is_busy) and (single_kb is not None)
        )
        self._undo_btn.setEnabled((not self._is_busy) and self._editor.can_undo)
        self._redo_btn.setEnabled((not self._is_busy) and self._editor.can_redo)
        self._trim_btn.setEnabled(
            (not self._is_busy) and (not self._editor.document.is_empty)
        )
        move_count = sum(
            1 for ev in self._editor.document.mouse_events if ev.event_type == "move"
        )
        self._simplify_mouse_btn.setEnabled((not self._is_busy) and move_count >= 3)

        search_active = bool(self._search_edit.text().strip())
        if (not self._is_busy) and (not search_active) and single_kb is not None:
            kb_ids = [a.id for a in self._editor.document.keyboard_actions]
            idx = kb_ids.index(single_kb.item_id) if single_kb.item_id in kb_ids else -1
            self._up_btn.setEnabled(idx > 0)
            self._down_btn.setEnabled(0 <= idx < len(kb_ids) - 1)
        else:
            self._up_btn.setEnabled(False)
            self._down_btn.setEnabled(False)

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
            self.status_hint.emit("Eventos de mouse são somente leitura.")
            return
        self._on_edit_selected()

    def _on_add_key(self) -> None:
        if self._is_busy:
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
            action = self._editor.add_keyboard_action(
                vk_code=int(vals["vk_code"]),
                scan_code=int(vals["scan_code"]),
                extended=bool(vals["extended"]),
                key_name=str(vals["key_name"]),
                start_ms=int(vals["start_ms"]),
                duration_ms=int(vals["duration_ms"]),
            )
            self.refresh_timeline(select_item_id=action.id)
            self.document_changed.emit()

    def _on_edit_selected(self) -> None:
        selected = self._selected_items()
        if self._is_busy or len(selected) != 1:
            return
        item = selected[0]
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
            except (ReadOnlyEventError, EventNotFoundError, ValueError) as exc:
                self.status_hint.emit(str(exc))
                return
            self.refresh_timeline(select_item_id=item.item_id)
            self.document_changed.emit()

    def _on_move_up(self) -> None:
        selected = self._selected_items()
        if self._is_busy or len(selected) != 1 or not selected[0].editable:
            return
        try:
            moved = self._editor.move_action_up(selected[0].item_id)
        except (ReadOnlyEventError, EventNotFoundError) as exc:
            self.status_hint.emit(str(exc))
            return
        if moved:
            self.refresh_timeline(select_item_id=selected[0].item_id)
            self.document_changed.emit()

    def _on_move_down(self) -> None:
        selected = self._selected_items()
        if self._is_busy or len(selected) != 1 or not selected[0].editable:
            return
        try:
            moved = self._editor.move_action_down(selected[0].item_id)
        except (ReadOnlyEventError, EventNotFoundError) as exc:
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
            self.status_hint.emit("Eventos de mouse são somente leitura.")
            return
        try:
            self._editor.delete_actions([item.item_id for item in selected])
        except (ReadOnlyEventError, EventNotFoundError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline()
        self.document_changed.emit()

    def _on_delete_all_of_selected_key(self) -> None:
        selected = self._selected_items()
        if (
            self._is_busy
            or len(selected) != 1
            or not selected[0].editable
            or selected[0].keyboard_action is None
        ):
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
        removed = self._editor.delete_actions_by_vk(
            action.vk_code, extended=action.extended
        )
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(
            f"Removidas {len(removed)} ocorrências de '{action.key_name}'."
        )

    def _on_shift_selected(self) -> None:
        selected = self._selected_items()
        if self._is_busy or not selected:
            return
        if any(not item.editable for item in selected):
            self.status_hint.emit("Eventos de mouse são somente leitura.")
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
        try:
            count = self._editor.shift_actions_timing(
                [item.item_id for item in selected], delta
            )
        except (ReadOnlyEventError, EventNotFoundError) as exc:
            self.status_hint.emit(str(exc))
            return
        self.refresh_timeline()
        self.document_changed.emit()
        self.status_hint.emit(f"{count} teclas deslocadas em {delta:+d} ms.")

    def _on_undo_shortcut(self) -> None:
        if self.isVisible():
            self._on_undo()

    def _on_redo_shortcut(self) -> None:
        if self.isVisible():
            self._on_redo()

    def _on_undo(self) -> None:
        if not self._is_busy and self._editor.undo():
            self.sync_metadata_from_document()
            self.refresh_timeline()
            self.document_changed.emit()

    def _on_redo(self) -> None:
        if not self._is_busy and self._editor.redo():
            self.sync_metadata_from_document()
            self.refresh_timeline()
            self.document_changed.emit()

    def _on_trim_silence(self) -> None:
        if self._is_busy:
            return
        trimmed = self._editor.trim_leading_silence()
        if trimmed > 0:
            self.refresh_timeline()
            self.document_changed.emit()
            self.status_hint.emit(f"Espera inicial aparada ({trimmed} ms).")
        else:
            self.status_hint.emit("Macro já inicia em 0 ms.")

    def _on_simplify_mouse(self) -> None:
        if self._is_busy:
            return
        dlg = SimplifyMouseDialog(
            self._editor.document.mouse_events,
            theme=self._theme,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            before, after = self._editor.simplify_mouse_movement(dlg.epsilon_px())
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
