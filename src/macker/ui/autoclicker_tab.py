"""Aba Auto Clicker v2.1: layout adaptativo em QScrollArea, FlowLayout e Presets [F4]."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QHideEvent, QKeyEvent, QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from macker.core.autoclicker import ClickerState
from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.i18n import PT_BR, tr
from macker.models import (
    MIN_AUTOCLICKER_INTERVAL_MS,
    AutoClickerConfig,
    AutoClickerPreset,
    HotkeyConfig,
    format_static_key_name,
)
from macker.native.win32_hooks import RawKeyboardEvent
from macker.native.win32_types import get_key_name, is_extended_vk, vk_to_scan_code
from macker.ui.flow_layout import FlowContainer
from macker.ui.stable_combo import StableComboBox
from macker.ui.theme import ThemeName, get_tokens, make_icon

CLAMPED_INTERVAL_TOOLTIP = PT_BR["clicker.tooltip.clamped_interval"]
NORMAL_MS_TOOLTIP = PT_BR["clicker.normal_ms_tooltip"]
NORMAL_EFFECTIVE_TOOLTIP = PT_BR["clicker.normal_effective_tooltip"]
BUTTON_ITEMS: tuple[tuple[str, str], ...] = (
    ("clicker.button_left", "left"),
    ("clicker.button_middle", "middle"),
    ("clicker.button_right", "right"),
    ("clicker.button_x1", "x1"),
    ("clicker.button_x2", "x2"),
)


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _inline_pair(*widgets: QWidget, spacing: int = 6) -> QWidget:
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for w in widgets:
        lay.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
    box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return box


class AutoClickerTab(QWidget):
    """Interface responsiva do Auto Clicker / Auto Key Presser com botão único e Presets."""

    toggle_requested = Signal()
    pick_location_requested = Signal()
    config_changed = Signal()
    presets_changed = Signal()
    _hook_key_captured = Signal(object)

    _COMPACT_BREAKPOINT = 680

    def __init__(
        self,
        theme: ThemeName = "dark",
        *,
        hotkey_manager: GlobalHotkeyManager | None = None,
        use_hook_capture: bool = False,
        on_key_capture_state_changed: Callable[[bool], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = theme
        self._hotkey_manager = hotkey_manager
        self._use_hook_capture = bool(use_hook_capture and hotkey_manager is not None)
        self._on_key_capture_state_changed = on_key_capture_state_changed
        self._capturing_key = False
        self._capture_session_id: int | None = None
        self._key_vk_code = 0x20
        self._key_scan_code = 0
        self._key_extended = False
        self._key_name = "Space"
        self._saved_click_hold_ms = 10
        self._saved_key_hold_ms = 10
        self._last_click_count = 0
        self._state: ClickerState = "idle"
        self._other_busy = False
        self._hotkeys = HotkeyConfig()
        self._presets: list[AutoClickerPreset] = []
        self._pending_presets: tuple[list[AutoClickerPreset], str] | None = None
        self._compact_grid: bool | None = None
        self._hook_key_captured.connect(self._on_hook_key_captured)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 4, 4)
        root.setSpacing(10)
        scroll.setWidget(body)

        # --- 0. Barra de Presets [F4] ---
        preset_host = FlowContainer(margin=0, h_spacing=8, v_spacing=6)

        self._preset_lbl = QLabel(tr("clicker.preset_label"))
        self._preset_lbl.setObjectName("mutedLabel")
        self._preset_combo = StableComboBox()
        self._preset_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._preset_combo.setMinimumContentsLength(12)
        self._preset_combo.setMinimumWidth(160)
        self._preset_combo.setMaximumWidth(240)
        self._preset_combo.addItem(tr("common.custom"), "")
        self._preset_combo.activated.connect(self._on_preset_selected)
        self._preset_combo.popup_hidden.connect(self._schedule_pending_presets_flush)

        self._save_preset_btn = QPushButton(tr("clicker.save_preset"))
        self._save_preset_btn.setObjectName("ghostBtn")
        self._save_preset_btn.setIconSize(QSize(14, 14))
        self._save_preset_btn.clicked.connect(self._on_save_preset)

        self._del_preset_btn = QPushButton(tr("clicker.delete_preset"))
        self._del_preset_btn.setObjectName("ghostBtn")
        self._del_preset_btn.setIconSize(QSize(14, 14))
        self._del_preset_btn.setEnabled(False)
        self._del_preset_btn.clicked.connect(self._on_delete_preset)

        preset_host.addWidget(_inline_pair(self._preset_lbl, self._preset_combo))
        preset_host.addWidget(self._save_preset_btn)
        preset_host.addWidget(self._del_preset_btn)
        root.addWidget(preset_host)

        # --- 1. Card de Intervalo (responsivo 4 -> 2 colunas + FlowLayout) ---
        interval_card = QFrame()
        interval_card.setObjectName("card")
        int_layout = QVBoxLayout(interval_card)
        int_layout.setContentsMargins(14, 12, 14, 12)
        int_layout.setSpacing(10)

        self._int_title = QLabel(tr("clicker.card_interval"))
        self._int_title.setObjectName("sectionTitle")
        int_layout.addWidget(self._int_title)

        self._hours_spin = QSpinBox()
        self._hours_spin.setRange(0, 999)
        self._hours_spin.setSuffix(" h")

        self._minutes_spin = QSpinBox()
        self._minutes_spin.setRange(0, 59)
        self._minutes_spin.setSuffix(" min")

        self._seconds_spin = QSpinBox()
        self._seconds_spin.setRange(0, 59)
        self._seconds_spin.setSuffix(" s")

        self._ms_spin = QSpinBox()
        self._ms_spin.setRange(0, 999)
        self._ms_spin.setValue(100)
        self._ms_spin.setSuffix(" ms")
        self._ms_spin.setToolTip(tr("clicker.normal_ms_tooltip"))

        self._ms_label: QLabel | None = None
        self._time_label_refs: list[tuple[str, QLabel]] = []
        self._time_cells: list[QWidget] = []
        for lbl_key, spin in (
            ("clicker.hours", self._hours_spin),
            ("clicker.minutes", self._minutes_spin),
            ("clicker.seconds", self._seconds_spin),
            ("clicker.milliseconds", self._ms_spin),
        ):
            cell = QWidget()
            cl = QVBoxLayout(cell)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.setSpacing(4)
            lbl = QLabel(tr(lbl_key))
            lbl.setObjectName("mutedLabel")
            if spin is self._ms_spin:
                self._ms_label = lbl
            self._time_label_refs.append((lbl_key, lbl))
            cl.addWidget(lbl)
            cl.addWidget(spin)
            self._time_cells.append(cell)

        self._time_grid = QGridLayout()
        self._time_grid.setHorizontalSpacing(10)
        self._time_grid.setVerticalSpacing(8)
        int_layout.addLayout(self._time_grid)

        extras_host = FlowContainer(margin=0, h_spacing=12, v_spacing=6)
        self._extras_host = extras_host

        self._jitter_spin = QSpinBox()
        self._jitter_spin.setRange(0, 60_000)
        self._jitter_spin.setValue(0)
        self._jitter_spin.setPrefix("± ")
        self._jitter_spin.setSuffix(" ms")
        self._jitter_spin.setToolTip(tr("clicker.jitter_tooltip"))

        self._hold_ms_spin = QSpinBox()
        self._hold_ms_spin.setRange(0, 1000)
        self._hold_ms_spin.setValue(10)
        self._hold_ms_spin.setSuffix(" ms")
        self._hold_ms_spin.setToolTip(tr("clicker.duration_mouse_tooltip"))

        self._jitter_lbl = QLabel(tr("clicker.jitter_label"))
        self._jitter_lbl.setObjectName("mutedLabel")
        self._duration_lbl = QLabel(tr("clicker.duration_label"))
        self._duration_lbl.setObjectName("mutedLabel")
        self._effective_label = QLabel(
            tr("clicker.effective_normal", interval=100, cps=10.0)
        )
        self._effective_label.setObjectName("mutedLabel")

        extras_host.addWidget(_inline_pair(self._jitter_lbl, self._jitter_spin))
        extras_host.addWidget(_inline_pair(self._duration_lbl, self._hold_ms_spin))
        extras_host.addWidget(self._effective_label)
        int_layout.addWidget(extras_host)
        root.addWidget(interval_card)

        # --- 2. Cards Clique + Repetição (2 -> 1 coluna responsivo) ---
        self._mid_grid = QGridLayout()
        self._mid_grid.setHorizontalSpacing(10)
        self._mid_grid.setVerticalSpacing(8)

        self._click_card = QFrame()
        self._click_card.setObjectName("card")
        click_layout = QVBoxLayout(self._click_card)
        click_layout.setContentsMargins(14, 12, 14, 12)
        click_layout.setSpacing(10)

        self._click_title = QLabel(tr("clicker.card_click"))
        self._click_title.setObjectName("sectionTitle")
        click_layout.addWidget(self._click_title)

        click_grid = QGridLayout()
        click_grid.setHorizontalSpacing(10)
        click_grid.setVerticalSpacing(8)

        self._target_combo = StableComboBox()
        self._target_combo.addItem(tr("clicker.target_mouse"), "mouse")
        self._target_combo.addItem(tr("clicker.target_keyboard"), "keyboard")

        self._button_combo = StableComboBox()
        for btn_key, btn_value in BUTTON_ITEMS:
            self._button_combo.addItem(tr(btn_key), btn_value)

        self._key_row_widget = QWidget()
        key_lay = QHBoxLayout(self._key_row_widget)
        key_lay.setContentsMargins(0, 0, 0, 0)
        key_lay.setSpacing(6)
        self._key_badge = QLabel(self._key_name)
        self._key_badge.setObjectName("counterBadge")
        self._key_badge.setMinimumWidth(72)
        self._key_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._capture_key_btn = QPushButton(tr("keypresser.capture_btn"))
        self._capture_key_btn.setObjectName("ghostBtn")
        self._capture_key_btn.setCheckable(True)
        self._capture_key_btn.clicked.connect(self._on_capture_key_toggled)
        key_lay.addWidget(self._key_badge, 1)
        key_lay.addWidget(self._capture_key_btn)

        self._type_combo = StableComboBox()
        self._type_combo.addItem(tr("clicker.type_single"), "single")
        self._type_combo.addItem(tr("clicker.type_double"), "double")
        self._type_combo.addItem(tr("clicker.type_hold"), "hold")

        self._target_lbl = QLabel(tr("clicker.target_label"))
        self._target_lbl.setObjectName("mutedLabel")
        self._button_label = QLabel(tr("clicker.button_label"))
        self._button_label.setObjectName("mutedLabel")
        self._key_label = QLabel(tr("keypresser.key_label"))
        self._key_label.setObjectName("mutedLabel")
        self._type_lbl = QLabel(tr("clicker.type_label"))
        self._type_lbl.setObjectName("mutedLabel")
        click_grid.addWidget(self._target_lbl, 0, 0)
        click_grid.addWidget(self._target_combo, 0, 1)
        click_grid.addWidget(self._button_label, 1, 0)
        click_grid.addWidget(self._button_combo, 1, 1)
        click_grid.addWidget(self._key_label, 2, 0)
        click_grid.addWidget(self._key_row_widget, 2, 1)
        click_grid.addWidget(self._type_lbl, 3, 0)
        click_grid.addWidget(self._type_combo, 3, 1)
        click_layout.addLayout(click_grid)

        self._repeat_card = QFrame()
        self._repeat_card.setObjectName("card")
        rep_layout = QVBoxLayout(self._repeat_card)
        rep_layout.setContentsMargins(14, 12, 14, 12)
        rep_layout.setSpacing(10)

        self._rep_title = QLabel(tr("clicker.card_repeat"))
        self._rep_title.setObjectName("sectionTitle")
        rep_layout.addWidget(self._rep_title)

        self._repeat_group = QButtonGroup(self)
        self._rb_infinite = QRadioButton(tr("clicker.repeat_infinite"))
        self._rb_infinite.setChecked(True)
        self._repeat_group.addButton(self._rb_infinite)
        rep_layout.addWidget(self._rb_infinite)

        count_host = FlowContainer(margin=0, h_spacing=8, v_spacing=6)
        self._rb_count = QRadioButton(tr("clicker.repeat_count"))
        self._repeat_group.addButton(self._rb_count)
        self._repeat_count_spin = QSpinBox()
        self._repeat_count_spin.setRange(1, 10_000_000)
        self._repeat_count_spin.setValue(100)
        self._repeat_count_spin.setEnabled(False)
        count_host.addWidget(self._rb_count)
        count_host.addWidget(self._repeat_count_spin)
        rep_layout.addWidget(count_host)

        act_host = FlowContainer(margin=0, h_spacing=8, v_spacing=6)
        self._activation_host = act_host
        self._activation_lbl = QLabel(tr("clicker.activation_label"))
        self._activation_lbl.setObjectName("mutedLabel")
        self._activation_combo = StableComboBox()
        self._activation_combo.addItem(tr("clicker.activation_toggle"), "toggle")
        self._activation_combo.addItem(tr("clicker.activation_hold"), "hold")
        act_host.addWidget(_inline_pair(self._activation_lbl, self._activation_combo))
        rep_layout.addWidget(act_host)

        self._hold_warning_lbl = QLabel("")
        self._hold_warning_lbl.setWordWrap(True)
        self._hold_warning_lbl.setStyleSheet("font-size: 11px; font-weight: 600;")
        self._hold_warning_lbl.setVisible(False)
        rep_layout.addWidget(self._hold_warning_lbl)

        root.addLayout(self._mid_grid)

        # --- 3. Card Posição (FlowContainer na linha Fixa) ---
        self._pos_card = QFrame()
        pos_card = self._pos_card
        pos_card.setObjectName("card")
        pos_layout = QVBoxLayout(pos_card)
        pos_layout.setContentsMargins(14, 12, 14, 12)
        pos_layout.setSpacing(10)

        self._pos_title = QLabel(tr("clicker.card_position"))
        self._pos_title.setObjectName("sectionTitle")
        pos_layout.addWidget(self._pos_title)

        self._pos_group = QButtonGroup(self)
        self._rb_current_pos = QRadioButton(tr("clicker.pos_current"))
        self._rb_current_pos.setChecked(True)
        self._pos_group.addButton(self._rb_current_pos)
        pos_layout.addWidget(self._rb_current_pos)

        fixed_host = FlowContainer(margin=0, h_spacing=8, v_spacing=6)
        self._fixed_host = fixed_host
        self._rb_fixed_pos = QRadioButton(tr("clicker.pos_fixed"))
        self._pos_group.addButton(self._rb_fixed_pos)

        self._x_spin = QSpinBox()
        self._x_spin.setRange(-32_768, 32_767)
        self._x_spin.setPrefix("X ")
        self._x_spin.setEnabled(False)

        self._y_spin = QSpinBox()
        self._y_spin.setRange(-32_768, 32_767)
        self._y_spin.setPrefix("Y ")
        self._y_spin.setEnabled(False)

        self._pos_jitter_spin = QSpinBox()
        self._pos_jitter_spin.setRange(0, 100)
        self._pos_jitter_spin.setPrefix("± ")
        self._pos_jitter_spin.setSuffix(" px")
        self._pos_jitter_spin.setToolTip(tr("clicker.pos_jitter_tooltip"))
        self._pos_jitter_spin.setEnabled(False)

        self._pick_btn = QPushButton(tr("clicker.pick_btn"))
        self._pick_btn.setIconSize(QSize(15, 15))
        self._pick_btn.setToolTip(tr("clicker.pick_tooltip"))
        self._pick_btn.clicked.connect(self.pick_location_requested.emit)

        for w in (
            self._rb_fixed_pos,
            self._x_spin,
            self._y_spin,
            self._pos_jitter_spin,
            self._pick_btn,
        ):
            fixed_host.addWidget(w)
        pos_layout.addWidget(fixed_host)
        root.addWidget(pos_card)

        # --- 4. Barra de Execução (botão único Iniciar / Parar) ---
        action_row = QHBoxLayout()
        action_row.setSpacing(10)

        self._toggle_btn = QPushButton(tr("clicker.start"))
        self._toggle_btn.setObjectName("clickerToggleBtn")
        self._toggle_btn.setProperty("state", "idle")
        self._toggle_btn.setIconSize(QSize(15, 15))
        self._toggle_btn.setMinimumHeight(40)
        self._toggle_btn.clicked.connect(self.toggle_requested.emit)

        self._clicks_label = QLabel(tr("clicker.count_clicks", count=0))
        self._clicks_label.setObjectName("counterBadge")

        action_row.addWidget(self._toggle_btn, 1)
        action_row.addWidget(self._clicks_label)
        root.addLayout(action_row)
        root.addStretch(1)

        # Conexões
        for spin in (
            self._hours_spin,
            self._minutes_spin,
            self._seconds_spin,
            self._ms_spin,
            self._jitter_spin,
            self._hold_ms_spin,
            self._repeat_count_spin,
            self._x_spin,
            self._y_spin,
            self._pos_jitter_spin,
        ):
            spin.valueChanged.connect(self._on_any_value_changed)

        self._target_combo.currentIndexChanged.connect(self._on_target_kind_changed)
        self._button_combo.currentIndexChanged.connect(self._on_any_value_changed)
        self._type_combo.currentIndexChanged.connect(self._on_any_value_changed)
        self._activation_combo.currentIndexChanged.connect(self._on_any_value_changed)
        self._rb_infinite.toggled.connect(self._on_any_value_changed)
        self._rb_count.toggled.connect(self._on_any_value_changed)
        self._rb_current_pos.toggled.connect(self._on_any_value_changed)
        self._rb_fixed_pos.toggled.connect(self._on_any_value_changed)

        self._apply_responsive_grids(compact=False)
        self.apply_theme(theme)
        self._update_dynamic_controls()

    # --- Responsividade ---

    def _apply_responsive_grids(self, *, compact: bool) -> None:
        if self._compact_grid == compact:
            return
        self._compact_grid = compact

        for cell in self._time_cells:
            self._time_grid.removeWidget(cell)
        if compact:
            for idx, cell in enumerate(self._time_cells):
                self._time_grid.addWidget(cell, idx // 2, idx % 2)
        else:
            for idx, cell in enumerate(self._time_cells):
                self._time_grid.addWidget(cell, 0, idx)

        self._mid_grid.removeWidget(self._click_card)
        self._mid_grid.removeWidget(self._repeat_card)
        if compact:
            self._mid_grid.addWidget(self._click_card, 0, 0)
            self._mid_grid.addWidget(self._repeat_card, 1, 0)
            self._mid_grid.setColumnStretch(0, 1)
            self._mid_grid.setColumnStretch(1, 0)
        else:
            self._mid_grid.addWidget(self._click_card, 0, 0)
            self._mid_grid.addWidget(self._repeat_card, 0, 1)
            self._mid_grid.setColumnStretch(0, 1)
            self._mid_grid.setColumnStretch(1, 1)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._apply_responsive_grids(
            compact=(event.size().width() < self._COMPACT_BREAKPOINT)
        )

    # --- Presets [F4] ---

    def get_presets(self) -> list[AutoClickerPreset]:
        return [AutoClickerPreset.from_dict(p.to_dict()) for p in self._presets]

    def _schedule_pending_presets_flush(self) -> None:
        if self._pending_presets is not None:
            QTimer.singleShot(0, self._flush_pending_presets)

    def _flush_pending_presets(self) -> None:
        if self._pending_presets is None or self._preset_combo.is_popup_open():
            return
        presets, select_name = self._pending_presets
        self._pending_presets = None
        self.set_presets(presets, select_name=select_name)

    def set_presets(
        self, presets: list[AutoClickerPreset], *, select_name: str = ""
    ) -> None:
        if self._preset_combo.is_popup_open():
            self._pending_presets = (list(presets), select_name)
            return
        self._pending_presets = None
        self._presets = [AutoClickerPreset.from_dict(p.to_dict()) for p in presets]
        self._preset_combo.blockSignals(True)
        self._preset_combo.clear()
        self._preset_combo.addItem(tr("common.custom"), "")
        sel_idx = 0
        for p in self._presets:
            self._preset_combo.addItem(p.name, p.name)
            if select_name and p.name.lower() == select_name.lower():
                sel_idx = self._preset_combo.count() - 1
        self._preset_combo.setCurrentIndex(sel_idx)
        self._preset_combo.blockSignals(False)
        self._del_preset_btn.setEnabled(
            (self._state == "idle" and not self._other_busy) and sel_idx > 0
        )

    def apply_preset_by_name(self, name: str) -> bool:
        target_name = name.strip().lower()
        for idx, preset in enumerate(self._presets):
            if preset.name.strip().lower() == target_name:
                self.set_config(preset.config)
                self._preset_combo.blockSignals(True)
                self._preset_combo.setCurrentIndex(idx + 1)
                self._preset_combo.blockSignals(False)
                self._del_preset_btn.setEnabled(
                    self._state == "idle" and not self._other_busy
                )
                self.config_changed.emit()
                return True
        return False

    def _on_preset_selected(self, index: int) -> None:
        name = str(self._preset_combo.itemData(index) or "")
        self._del_preset_btn.setEnabled(
            (self._state == "idle" and not self._other_busy) and bool(name)
        )
        if name:
            self.apply_preset_by_name(name)

    def _on_save_preset(self) -> None:
        if self._state != "idle" or self._other_busy:
            return
        name, ok = QInputDialog.getText(
            self,
            "Salvar Preset",
            "Nome do preset:",
            text=self.get_config().summary_label(),
        )
        name = name.strip()
        if not ok or not name:
            return

        existing = next(
            (p for p in self._presets if p.name.lower() == name.lower()), None
        )
        if existing is not None:
            ans = QMessageBox.question(
                self,
                "Sobrescrever preset",
                f"Já existe um preset chamado '{existing.name}'. Deseja sobrescrever?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        cfg = self.get_config()
        if existing is not None:
            existing.name = name
            existing.config = cfg
        else:
            self._presets.append(AutoClickerPreset(name=name, config=cfg))

        self.set_presets(self._presets, select_name=name)
        self.presets_changed.emit()

    def _on_delete_preset(self) -> None:
        if self._state != "idle" or self._other_busy:
            return
        name = str(self._preset_combo.currentData() or "")
        if not name:
            return
        target = name.strip().lower()
        self._presets = [p for p in self._presets if p.name.strip().lower() != target]
        self.set_presets(self._presets)
        self.presets_changed.emit()

    # --- Tema & Estado ---

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        t = get_tokens(theme)
        self._pick_btn.setIcon(make_icon("crosshair", t["text"], 15))
        self._save_preset_btn.setIcon(make_icon("save", t["text"], 14))
        self._del_preset_btn.setIcon(make_icon("trash", t["text"], 14))
        self._refresh_toggle_button()
        self._update_dynamic_controls()

    def set_hotkey_labels(self, hotkeys: HotkeyConfig) -> None:
        self._hotkeys = HotkeyConfig.from_dict(hotkeys.to_dict())
        self._refresh_toggle_button()

    def retranslate_ui(self) -> None:
        is_kb = self._target_combo.currentData() == "keyboard"
        self._preset_lbl.setText(tr("clicker.preset_label"))
        self._int_title.setText(tr("clicker.card_interval"))
        for lbl_key, lbl in self._time_label_refs:
            lbl.setText(tr(lbl_key))
        self._jitter_lbl.setText(tr("clicker.jitter_label"))
        self._jitter_spin.setToolTip(tr("clicker.jitter_tooltip"))
        self._duration_lbl.setText(tr("clicker.duration_label"))
        self._rep_title.setText(tr("clicker.card_repeat"))
        self._pos_title.setText(tr("clicker.card_position"))
        self._pos_jitter_spin.setToolTip(tr("clicker.pos_jitter_tooltip"))
        self._target_lbl.setText(tr("clicker.target_label"))
        self._type_lbl.setText(tr("clicker.type_label"))
        self._activation_lbl.setText(tr("clicker.activation_label"))
        self._save_preset_btn.setText(tr("clicker.save_preset"))
        self._del_preset_btn.setText(tr("clicker.delete_preset"))
        self._rb_infinite.setText(tr("clicker.repeat_infinite"))
        self._rb_count.setText(tr("clicker.repeat_count"))
        self._rb_current_pos.setText(tr("clicker.pos_current"))
        self._rb_fixed_pos.setText(tr("clicker.pos_fixed"))
        self._pick_btn.setText(tr("clicker.pick_btn"))
        self._pick_btn.setToolTip(tr("clicker.pick_tooltip"))
        self._capture_key_btn.setText(
            tr("keypresser.capturing_btn")
            if self._capturing_key
            else tr("keypresser.capture_btn")
        )
        self._click_title.setText(
            tr("clicker.card_key") if is_kb else tr("clicker.card_click")
        )
        self._button_label.setText(tr("clicker.button_label"))
        self._key_label.setText(tr("keypresser.key_label"))
        self._preset_combo.blockSignals(True)
        self._preset_combo.setItemText(0, tr("common.custom"))
        self._preset_combo.blockSignals(False)

        cur_tgt = self._target_combo.currentData()
        self._target_combo.blockSignals(True)
        self._target_combo.setItemText(0, tr("clicker.target_mouse"))
        self._target_combo.setItemText(1, tr("clicker.target_keyboard"))
        idx = self._target_combo.findData(cur_tgt)
        self._target_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._target_combo.blockSignals(False)

        self._button_combo.blockSignals(True)
        for i, (btn_key, _btn_val) in enumerate(BUTTON_ITEMS):
            self._button_combo.setItemText(i, tr(btn_key))
        self._button_combo.blockSignals(False)

        self._type_combo.blockSignals(True)
        for i, key in enumerate(
            ("clicker.type_single", "clicker.type_double", "clicker.type_hold")
        ):
            self._type_combo.setItemText(i, tr(key))
        self._type_combo.blockSignals(False)

        self._activation_combo.blockSignals(True)
        self._activation_combo.setItemText(0, tr("clicker.activation_toggle"))
        self._activation_combo.setItemText(1, tr("clicker.activation_hold"))
        self._activation_combo.blockSignals(False)

        self.set_click_count(self._last_click_count)
        self._refresh_toggle_button()
        self._update_dynamic_controls()

    def _refresh_toggle_button(self) -> None:
        t = get_tokens(self._theme)
        binding = self._hotkeys.autoclicker_toggle
        suffix = f" ({binding.format_label()})" if binding is not None else ""

        if self._state == "running":
            self._toggle_btn.setProperty("state", "running")
            self._toggle_btn.setText(f"{tr('clicker.stop')}{suffix}")
            self._toggle_btn.setIcon(make_icon("stop", "#FFFFFF", 15))
        elif self._state == "paused_focus":
            self._toggle_btn.setProperty("state", "paused_focus")
            self._toggle_btn.setText(tr("clicker.stop_focus"))
            self._toggle_btn.setIcon(make_icon("stop", "#FFFFFF", 15))
        elif self._state == "paused_user":
            self._toggle_btn.setProperty("state", "paused_user")
            self._toggle_btn.setText(tr("clicker.resume"))
            self._toggle_btn.setIcon(make_icon("play", "#FFFFFF", 15))
        else:
            self._toggle_btn.setProperty("state", "idle")
            self._toggle_btn.setText(f"{tr('clicker.start')}{suffix}")
            self._toggle_btn.setIcon(make_icon("play", t["accent_fg"], 15))
        _repolish(self._toggle_btn)

    def _on_target_kind_changed(self) -> None:
        is_kb = self._target_combo.currentData() == "keyboard"
        cur_hold = int(self._hold_ms_spin.value())
        if is_kb:
            self._saved_click_hold_ms = cur_hold
            restore_hold = self._saved_key_hold_ms
        else:
            self._saved_key_hold_ms = cur_hold
            restore_hold = self._saved_click_hold_ms
            self.cancel_key_capture()
        self._hold_ms_spin.blockSignals(True)
        self._hold_ms_spin.setValue(restore_hold)
        self._hold_ms_spin.blockSignals(False)
        self.set_click_count(self._last_click_count)
        self._on_any_value_changed()

    def _on_capture_key_toggled(self, checked: bool) -> None:
        if not checked:
            self.cancel_key_capture()
            return
        if self._state != "idle" or self._other_busy:
            self._capture_key_btn.setChecked(False)
            return
        self._capturing_key = True
        self._capture_key_btn.setText(tr("keypresser.capturing_btn"))
        if self._on_key_capture_state_changed is not None:
            self._on_key_capture_state_changed(True)
        if self._use_hook_capture and self._hotkey_manager is not None:
            self._capture_session_id = self._hotkey_manager.start_single_key_capture(
                lambda ev: self._hook_key_captured.emit(ev)
            )
        else:
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setFocus()
            self.grabKeyboard()

    def _on_hook_key_captured(self, ev_obj: object) -> None:
        if not self._capturing_key or not isinstance(ev_obj, RawKeyboardEvent):
            return
        name = get_key_name(ev_obj.vk_code, ev_obj.scan_code, ev_obj.extended)
        self._apply_captured_key(
            ev_obj.vk_code,
            ev_obj.scan_code,
            ev_obj.extended,
            name or format_static_key_name(ev_obj.vk_code, extended=ev_obj.extended),
        )

    def _apply_captured_key(
        self, vk_code: int, scan_code: int, extended: bool, key_name: str
    ) -> None:
        self._key_vk_code = int(vk_code)
        self._key_scan_code = int(scan_code)
        self._key_extended = bool(extended)
        self._key_name = key_name or format_static_key_name(vk_code, extended=extended)
        self._key_badge.setText(self._key_name)
        self.cancel_key_capture()
        self._on_any_value_changed()

    def cancel_key_capture(self) -> None:
        if not self._capturing_key and not self._capture_key_btn.isChecked():
            return
        self._capturing_key = False
        if self._capture_session_id is not None and self._hotkey_manager is not None:
            sid = self._capture_session_id
            self._capture_session_id = None
            self._hotkey_manager.cancel_capture(sid)
        else:
            self.releaseKeyboard()
        self._capture_key_btn.blockSignals(True)
        self._capture_key_btn.setChecked(False)
        self._capture_key_btn.setText(tr("keypresser.capture_btn"))
        self._capture_key_btn.blockSignals(False)
        if self._on_key_capture_state_changed is not None:
            self._on_key_capture_state_changed(False)

    def hideEvent(self, event: QHideEvent) -> None:
        self.cancel_key_capture()
        super().hideEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._capturing_key and not self._use_hook_capture:
            if event.key() == Qt.Key.Key_Escape:
                self.cancel_key_capture()
                event.accept()
                return
            vk = int(event.nativeVirtualKey() or 0)
            raw_sc = int(event.nativeScanCode() or 0)
            if vk == 0:
                qt_k = event.key()
                if Qt.Key.Key_A <= qt_k <= Qt.Key.Key_Z:
                    vk = int(qt_k)
                elif Qt.Key.Key_0 <= qt_k <= Qt.Key.Key_9:
                    vk = int(qt_k)
                elif qt_k == Qt.Key.Key_Space:
                    vk = 0x20
            if vk > 0 or raw_sc > 0:
                extended = (
                    (raw_sc > 0xFF)
                    or (vk > 0 and is_extended_vk(vk))
                    or (
                        vk == 0x0D
                        and bool(event.modifiers() & Qt.KeyboardModifier.KeypadModifier)
                    )
                )
                sc = (raw_sc & 0xFF) or (vk_to_scan_code(vk) if vk > 0 else 0)
                name = get_key_name(vk, sc, extended) if vk > 0 else f"SC_{sc}"
                self._apply_captured_key(vk, sc, extended, name)
                event.accept()
                return
        super().keyPressEvent(event)

    def get_config(self) -> AutoClickerConfig:
        is_kb = self._target_combo.currentData() == "keyboard"
        hold_val = int(self._hold_ms_spin.value())
        return AutoClickerConfig(
            button=self._button_combo.currentData(),
            click_type=self._type_combo.currentData(),
            hours=int(self._hours_spin.value()),
            minutes=int(self._minutes_spin.value()),
            seconds=int(self._seconds_spin.value()),
            milliseconds=int(self._ms_spin.value()),
            jitter_ms=int(self._jitter_spin.value()),
            click_hold_ms=self._saved_click_hold_ms if is_kb else hold_val,
            repeat_mode="count" if self._rb_count.isChecked() else "infinite",
            repeat_count=int(self._repeat_count_spin.value()),
            position_mode="fixed" if self._rb_fixed_pos.isChecked() else "current",
            fixed_x=int(self._x_spin.value()),
            fixed_y=int(self._y_spin.value()),
            position_jitter_px=int(self._pos_jitter_spin.value()),
            target_kind="keyboard" if is_kb else "mouse",
            key_vk_code=self._key_vk_code,
            key_scan_code=self._key_scan_code,
            key_extended=self._key_extended,
            key_name=self._key_name,
            key_hold_ms=hold_val if is_kb else self._saved_key_hold_ms,
            activation_mode="hold" if self._activation_combo.currentData() == "hold" else "toggle",
        )

    def set_config(self, config: AutoClickerConfig) -> None:
        self.cancel_key_capture()
        widgets = (
            self._hours_spin,
            self._minutes_spin,
            self._seconds_spin,
            self._ms_spin,
            self._jitter_spin,
            self._hold_ms_spin,
            self._target_combo,
            self._button_combo,
            self._type_combo,
            self._activation_combo,
            self._rb_infinite,
            self._rb_count,
            self._repeat_count_spin,
            self._rb_current_pos,
            self._rb_fixed_pos,
            self._x_spin,
            self._y_spin,
            self._pos_jitter_spin,
        )
        for w in widgets:
            w.blockSignals(True)

        self._saved_click_hold_ms = config.click_hold_ms
        self._saved_key_hold_ms = config.key_hold_ms
        self._key_vk_code = config.key_vk_code
        self._key_scan_code = config.key_scan_code
        self._key_extended = config.key_extended
        self._key_name = config.key_name
        self._key_badge.setText(self._key_name)

        self._hours_spin.setValue(config.hours)
        self._minutes_spin.setValue(config.minutes)
        self._seconds_spin.setValue(config.seconds)
        self._ms_spin.setValue(config.milliseconds)
        self._jitter_spin.setValue(config.jitter_ms)
        self._hold_ms_spin.setValue(
            config.key_hold_ms if config.target_kind == "keyboard" else config.click_hold_ms
        )

        tgt_idx = self._target_combo.findData(config.target_kind)
        if tgt_idx >= 0:
            self._target_combo.setCurrentIndex(tgt_idx)

        btn_idx = self._button_combo.findData(config.button)
        if btn_idx >= 0:
            self._button_combo.setCurrentIndex(btn_idx)

        type_idx = self._type_combo.findData(config.click_type)
        if type_idx >= 0:
            self._type_combo.setCurrentIndex(type_idx)

        act_idx = self._activation_combo.findData(config.activation_mode)
        if act_idx >= 0:
            self._activation_combo.setCurrentIndex(act_idx)

        self._rb_count.setChecked(config.repeat_mode == "count")
        self._rb_infinite.setChecked(config.repeat_mode != "count")
        self._repeat_count_spin.setValue(config.repeat_count)

        self._rb_fixed_pos.setChecked(config.position_mode == "fixed")
        self._rb_current_pos.setChecked(config.position_mode != "fixed")
        self._x_spin.setValue(config.fixed_x)
        self._y_spin.setValue(config.fixed_y)
        self._pos_jitter_spin.setValue(config.position_jitter_px)

        for w in widgets:
            w.blockSignals(False)
        self.set_click_count(self._last_click_count)
        self._update_dynamic_controls()

    def set_picked_position(self, x: int, y: int) -> None:
        self._rb_fixed_pos.setChecked(True)
        self._x_spin.setValue(int(x))
        self._y_spin.setValue(int(y))
        self._update_dynamic_controls()

    def set_runtime_state(
        self, state: ClickerState, *, other_busy: bool = False
    ) -> None:
        self._state = state
        self._other_busy = bool(other_busy)
        clicker_active = state != "idle"
        active = clicker_active or self._other_busy
        if active:
            self.cancel_key_capture()
        self._pick_btn.setEnabled(not active)
        self._capture_key_btn.setEnabled(not active)
        self._preset_combo.setEnabled(not active)
        self._save_preset_btn.setEnabled(not active)
        self._del_preset_btn.setEnabled(
            (not active) and bool(self._preset_combo.currentData())
        )
        self._toggle_btn.setEnabled(clicker_active or not self._other_busy)

        for w in (
            self._hours_spin,
            self._minutes_spin,
            self._seconds_spin,
            self._ms_spin,
            self._jitter_spin,
            self._hold_ms_spin,
            self._target_combo,
            self._button_combo,
            self._type_combo,
            self._activation_combo,
            self._rb_infinite,
            self._rb_count,
            self._repeat_count_spin,
            self._rb_current_pos,
            self._rb_fixed_pos,
            self._x_spin,
            self._y_spin,
            self._pos_jitter_spin,
        ):
            w.setEnabled(not active)

        if not active:
            self._update_dynamic_controls()
        self._refresh_toggle_button()

    def set_click_count(self, count: int) -> None:
        self._last_click_count = int(count)
        key = (
            "clicker.count_keys"
            if self._target_combo.currentData() == "keyboard"
            else "clicker.count_clicks"
        )
        self._clicks_label.setText(tr(key, count=self._last_click_count))

    def _on_any_value_changed(self) -> None:
        if self._preset_combo.currentIndex() > 0:
            cur_name = str(self._preset_combo.currentData() or "").strip().lower()
            cur_preset = next(
                (p for p in self._presets if p.name.strip().lower() == cur_name),
                None,
            )
            if cur_preset is None or self.get_config() != cur_preset.config:
                self._preset_combo.blockSignals(True)
                self._preset_combo.setCurrentIndex(0)
                self._preset_combo.blockSignals(False)
                self._del_preset_btn.setEnabled(False)
        self._update_dynamic_controls()
        self.config_changed.emit()

    def _update_dynamic_controls(self) -> None:
        is_kb = self._target_combo.currentData() == "keyboard"
        self._click_title.setText(
            tr("clicker.card_key") if is_kb else tr("clicker.card_click")
        )
        self._button_label.setVisible(not is_kb)
        self._button_combo.setVisible(not is_kb)
        self._key_label.setVisible(is_kb)
        self._key_row_widget.setVisible(is_kb)
        self._pos_card.setVisible(not is_kb)

        if self._state == "idle" and not self._other_busy:
            is_hold = self._type_combo.currentData() == "hold"
            self._repeat_count_spin.setEnabled(
                self._rb_count.isChecked() and not is_hold
            )
            self._rb_count.setEnabled(not is_hold)
            self._rb_infinite.setEnabled(not is_hold)
            self._hold_ms_spin.setEnabled(not is_hold)
            fixed = self._rb_fixed_pos.isChecked() and not is_kb
            self._x_spin.setEnabled(fixed)
            self._y_spin.setEnabled(fixed)
            self._pos_jitter_spin.setEnabled(fixed)

        if int(self._hold_ms_spin.value()) == 0:
            self._hold_ms_spin.setToolTip(
                tr("keypresser.hold_zero_tooltip")
                if is_kb
                else tr("clicker.duration_mouse_zero_tooltip")
            )
        else:
            self._hold_ms_spin.setToolTip(
                tr("keypresser.hold_tooltip")
                if is_kb
                else tr("clicker.duration_mouse_tooltip")
            )

        self._extras_host.sync_height()
        self._fixed_host.sync_height()
        self._activation_host.sync_height()
        self._refresh_hold_warning()

        normal_ms_tip = tr("clicker.normal_ms_tooltip")
        normal_eff_tip = tr("clicker.normal_effective_tooltip")
        clamped_tip = tr("clicker.tooltip.clamped_interval")
        cfg = self.get_config()
        if cfg.click_type == "hold":
            self._effective_label.setText(tr("clicker.effective_hold"))
            self._effective_label.setProperty("clamped", "false")
            self._ms_spin.setProperty("clamped", "false")
            self._ms_spin.setToolTip(normal_ms_tip)
            if self._ms_label is not None:
                self._ms_label.setToolTip(normal_ms_tip)
            self._effective_label.setToolTip(normal_eff_tip)
        else:
            interval = cfg.base_interval_ms
            cps = 1000.0 / interval
            if cfg.is_interval_clamped:
                self._effective_label.setText(
                    tr("clicker.effective_clamped", interval=interval, cps=cps)
                )
                self._effective_label.setProperty("clamped", "true")
                self._ms_spin.setProperty("clamped", "true")
                self._ms_spin.setToolTip(clamped_tip)
                if self._ms_label is not None:
                    self._ms_label.setToolTip(clamped_tip)
                self._effective_label.setToolTip(clamped_tip)
            else:
                self._effective_label.setText(
                    tr("clicker.effective_normal", interval=interval, cps=cps)
                )
                self._effective_label.setProperty("clamped", "false")
                self._ms_spin.setProperty("clamped", "false")
                self._ms_spin.setToolTip(normal_ms_tip)
                if self._ms_label is not None:
                    self._ms_label.setToolTip(normal_ms_tip)
                if (
                    cfg.jitter_ms > 0
                    and (cfg.base_interval_ms - cfg.jitter_ms)
                    < MIN_AUTOCLICKER_INTERVAL_MS
                ):
                    self._effective_label.setToolTip(
                        tr(
                            "clicker.jitter_clamp_tooltip",
                            jitter=cfg.jitter_ms,
                            min_ms=MIN_AUTOCLICKER_INTERVAL_MS,
                        )
                    )
                else:
                    self._effective_label.setToolTip(normal_eff_tip)

        _repolish(self._effective_label)
        _repolish(self._ms_spin)

    def _refresh_hold_warning(self) -> None:
        is_hold_mode = self._activation_combo.currentData() == "hold"
        if not is_hold_mode:
            self._hold_warning_lbl.setVisible(False)
            return
        t = get_tokens(self._theme)
        trigger = self._hotkeys.autoclicker_toggle
        msg = ""
        if trigger is None:
            msg = tr("clicker.hold_no_hotkey")
        else:
            is_kb = self._target_combo.currentData() == "keyboard"
            if is_kb and trigger.vk_code == self._key_vk_code:
                msg = tr("clicker.hold_conflict")
            elif not is_kb and trigger.mouse_button_name == self._button_combo.currentData():
                msg = tr("clicker.hold_conflict")
        if msg:
            self._hold_warning_lbl.setStyleSheet(
                f"color: {t['warning']}; font-size: 11px; font-weight: 600;"
            )
            self._hold_warning_lbl.setText(msg)
            self._hold_warning_lbl.setVisible(True)
        else:
            self._hold_warning_lbl.setVisible(False)
