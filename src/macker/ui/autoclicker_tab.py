"""Aba Auto Clicker v2.1: layout adaptativo em QScrollArea, FlowLayout e Presets [F4]."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QResizeEvent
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
from macker.models import (
    MIN_AUTOCLICKER_INTERVAL_MS,
    AutoClickerConfig,
    AutoClickerPreset,
    HotkeyConfig,
)
from macker.ui.flow_layout import FlowContainer
from macker.ui.stable_combo import StableComboBox
from macker.ui.theme import ThemeName, get_tokens, make_icon

NORMAL_MS_TOOLTIP = "Milissegundos entre cliques (mínimo efetivo: 10 ms)."
NORMAL_EFFECTIVE_TOOLTIP = "Frequência efetiva de cliques por segundo."
CLAMPED_INTERVAL_TOOLTIP = (
    f"Limitador do sistema: o intervalo mínimo real do Auto Clicker é "
    f"{MIN_AUTOCLICKER_INTERVAL_MS} ms (~100 cliques/s). Valores abaixo de "
    f"{MIN_AUTOCLICKER_INTERVAL_MS} ms (como 0 ms ou 5 ms) são corrigidos "
    f"automaticamente para {MIN_AUTOCLICKER_INTERVAL_MS} ms em execução para "
    f"evitar travamentos na CPU e no Windows."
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
    """Interface responsiva do Auto Clicker com botão único Iniciar/Parar e Presets."""

    toggle_requested = Signal()
    pick_location_requested = Signal()
    config_changed = Signal()
    presets_changed = Signal()

    _COMPACT_BREAKPOINT = 680

    def __init__(self, theme: ThemeName = "dark", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme: ThemeName = theme
        self._state: ClickerState = "idle"
        self._other_busy = False
        self._hotkeys = HotkeyConfig()
        self._presets: list[AutoClickerPreset] = []
        self._pending_presets: tuple[list[AutoClickerPreset], str] | None = None
        self._compact_grid: bool | None = None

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

        preset_lbl = QLabel("Preset:")
        preset_lbl.setObjectName("mutedLabel")
        self._preset_combo = StableComboBox()
        self._preset_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._preset_combo.setMinimumContentsLength(12)
        self._preset_combo.setMinimumWidth(160)
        self._preset_combo.setMaximumWidth(240)
        self._preset_combo.addItem("Personalizado", "")
        self._preset_combo.activated.connect(self._on_preset_selected)
        self._preset_combo.popup_hidden.connect(self._schedule_pending_presets_flush)

        self._save_preset_btn = QPushButton("Salvar preset")
        self._save_preset_btn.setObjectName("ghostBtn")
        self._save_preset_btn.setIconSize(QSize(14, 14))
        self._save_preset_btn.clicked.connect(self._on_save_preset)

        self._del_preset_btn = QPushButton("Excluir")
        self._del_preset_btn.setObjectName("ghostBtn")
        self._del_preset_btn.setIconSize(QSize(14, 14))
        self._del_preset_btn.setEnabled(False)
        self._del_preset_btn.clicked.connect(self._on_delete_preset)

        preset_host.addWidget(_inline_pair(preset_lbl, self._preset_combo))
        preset_host.addWidget(self._save_preset_btn)
        preset_host.addWidget(self._del_preset_btn)
        root.addWidget(preset_host)

        # --- 1. Card de Intervalo (responsivo 4 -> 2 colunas + FlowLayout) ---
        interval_card = QFrame()
        interval_card.setObjectName("card")
        int_layout = QVBoxLayout(interval_card)
        int_layout.setContentsMargins(14, 12, 14, 12)
        int_layout.setSpacing(10)

        int_title = QLabel("INTERVALO")
        int_title.setObjectName("sectionTitle")
        int_layout.addWidget(int_title)

        self._hours_spin = QSpinBox()
        self._hours_spin.setRange(0, 23)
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
        self._ms_spin.setToolTip(NORMAL_MS_TOOLTIP)

        self._ms_label: QLabel | None = None
        self._time_cells: list[QWidget] = []
        for lbl_text, spin in (
            ("Horas", self._hours_spin),
            ("Minutos", self._minutes_spin),
            ("Segundos", self._seconds_spin),
            ("Milissegundos", self._ms_spin),
        ):
            cell = QWidget()
            cl = QVBoxLayout(cell)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.setSpacing(4)
            lbl = QLabel(lbl_text)
            lbl.setObjectName("mutedLabel")
            if spin is self._ms_spin:
                self._ms_label = lbl
            cl.addWidget(lbl)
            cl.addWidget(spin)
            self._time_cells.append(cell)

        self._time_grid = QGridLayout()
        self._time_grid.setHorizontalSpacing(10)
        self._time_grid.setVerticalSpacing(8)
        int_layout.addLayout(self._time_grid)

        extras_host = FlowContainer(margin=0, h_spacing=12, v_spacing=6)

        self._jitter_spin = QSpinBox()
        self._jitter_spin.setRange(0, 5000)
        self._jitter_spin.setValue(0)
        self._jitter_spin.setPrefix("± ")
        self._jitter_spin.setSuffix(" ms")
        self._jitter_spin.setToolTip("Variação aleatória aplicada ao intervalo.")

        self._hold_ms_spin = QSpinBox()
        self._hold_ms_spin.setRange(0, 1000)
        self._hold_ms_spin.setValue(10)
        self._hold_ms_spin.setSuffix(" ms")
        self._hold_ms_spin.setToolTip(
            "Tempo que o botão fica pressionado em cada clique (jogos 60 Hz)."
        )

        jlbl = QLabel("Jitter:")
        jlbl.setObjectName("mutedLabel")
        hlbl = QLabel("Duração:")
        hlbl.setObjectName("mutedLabel")
        self._effective_label = QLabel("100 ms  •  ~10.0/s")
        self._effective_label.setObjectName("mutedLabel")

        extras_host.addWidget(_inline_pair(jlbl, self._jitter_spin))
        extras_host.addWidget(_inline_pair(hlbl, self._hold_ms_spin))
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

        click_title = QLabel("CLIQUE")
        click_title.setObjectName("sectionTitle")
        click_layout.addWidget(click_title)

        click_grid = QGridLayout()
        click_grid.setHorizontalSpacing(10)
        click_grid.setVerticalSpacing(8)

        self._button_combo = StableComboBox()
        self._button_combo.addItem("Esquerdo (Left)", "left")
        self._button_combo.addItem("Meio (Middle)", "middle")
        self._button_combo.addItem("Direito (Right)", "right")

        self._type_combo = StableComboBox()
        self._type_combo.addItem("Simples", "single")
        self._type_combo.addItem("Duplo", "double")
        self._type_combo.addItem("Segurar (Hold)", "hold")

        bl = QLabel("Botão")
        bl.setObjectName("mutedLabel")
        tl = QLabel("Tipo")
        tl.setObjectName("mutedLabel")
        click_grid.addWidget(bl, 0, 0)
        click_grid.addWidget(self._button_combo, 0, 1)
        click_grid.addWidget(tl, 1, 0)
        click_grid.addWidget(self._type_combo, 1, 1)
        click_layout.addLayout(click_grid)

        self._repeat_card = QFrame()
        self._repeat_card.setObjectName("card")
        rep_layout = QVBoxLayout(self._repeat_card)
        rep_layout.setContentsMargins(14, 12, 14, 12)
        rep_layout.setSpacing(10)

        rep_title = QLabel("REPETIÇÃO")
        rep_title.setObjectName("sectionTitle")
        rep_layout.addWidget(rep_title)

        self._repeat_group = QButtonGroup(self)
        self._rb_infinite = QRadioButton("Infinito")
        self._rb_infinite.setChecked(True)
        self._repeat_group.addButton(self._rb_infinite)
        rep_layout.addWidget(self._rb_infinite)

        count_host = FlowContainer(margin=0, h_spacing=8, v_spacing=6)
        self._rb_count = QRadioButton("Quantidade")
        self._repeat_group.addButton(self._rb_count)
        self._repeat_count_spin = QSpinBox()
        self._repeat_count_spin.setRange(1, 10_000_000)
        self._repeat_count_spin.setValue(100)
        self._repeat_count_spin.setEnabled(False)
        count_host.addWidget(self._rb_count)
        count_host.addWidget(self._repeat_count_spin)
        rep_layout.addWidget(count_host)

        root.addLayout(self._mid_grid)

        # --- 3. Card Posição (FlowContainer na linha Fixa) ---
        pos_card = QFrame()
        pos_card.setObjectName("card")
        pos_layout = QVBoxLayout(pos_card)
        pos_layout.setContentsMargins(14, 12, 14, 12)
        pos_layout.setSpacing(10)

        pos_title = QLabel("POSIÇÃO")
        pos_title.setObjectName("sectionTitle")
        pos_layout.addWidget(pos_title)

        self._pos_group = QButtonGroup(self)
        self._rb_current_pos = QRadioButton("Cursor atual")
        self._rb_current_pos.setChecked(True)
        self._pos_group.addButton(self._rb_current_pos)
        pos_layout.addWidget(self._rb_current_pos)

        fixed_host = FlowContainer(margin=0, h_spacing=8, v_spacing=6)
        self._rb_fixed_pos = QRadioButton("Fixa")
        self._pos_group.addButton(self._rb_fixed_pos)

        self._x_spin = QSpinBox()
        self._x_spin.setRange(-10000, 20000)
        self._x_spin.setPrefix("X ")
        self._x_spin.setEnabled(False)

        self._y_spin = QSpinBox()
        self._y_spin.setRange(-10000, 20000)
        self._y_spin.setPrefix("Y ")
        self._y_spin.setEnabled(False)

        self._pos_jitter_spin = QSpinBox()
        self._pos_jitter_spin.setRange(0, 100)
        self._pos_jitter_spin.setPrefix("± ")
        self._pos_jitter_spin.setSuffix(" px")
        self._pos_jitter_spin.setToolTip("Raio aleatório ao redor da coordenada fixa.")
        self._pos_jitter_spin.setEnabled(False)

        self._pick_btn = QPushButton("Capturar")
        self._pick_btn.setIconSize(QSize(15, 15))
        self._pick_btn.setToolTip("Abre mira na tela sem clicar na janela de baixo.")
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

        self._toggle_btn = QPushButton("Iniciar")
        self._toggle_btn.setObjectName("clickerToggleBtn")
        self._toggle_btn.setProperty("state", "idle")
        self._toggle_btn.setIconSize(QSize(15, 15))
        self._toggle_btn.setMinimumHeight(40)
        self._toggle_btn.clicked.connect(self.toggle_requested.emit)

        self._clicks_label = QLabel("Cliques: 0")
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

        self._button_combo.currentIndexChanged.connect(self._on_any_value_changed)
        self._type_combo.currentIndexChanged.connect(self._on_any_value_changed)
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
        self._preset_combo.addItem("Personalizado", "")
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

    def _refresh_toggle_button(self) -> None:
        t = get_tokens(self._theme)
        binding = self._hotkeys.autoclicker_toggle
        suffix = f" ({binding.format_label()})" if binding is not None else ""

        if self._state == "running":
            self._toggle_btn.setProperty("state", "running")
            self._toggle_btn.setText(f"Parar{suffix}")
            self._toggle_btn.setIcon(make_icon("stop", "#FFFFFF", 15))
        elif self._state == "paused_focus":
            self._toggle_btn.setProperty("state", "paused_focus")
            self._toggle_btn.setText("Parar (Foco)")
            self._toggle_btn.setIcon(make_icon("stop", "#FFFFFF", 15))
        elif self._state == "paused_user":
            self._toggle_btn.setProperty("state", "paused_user")
            self._toggle_btn.setText("Retomar")
            self._toggle_btn.setIcon(make_icon("play", "#FFFFFF", 15))
        else:
            self._toggle_btn.setProperty("state", "idle")
            self._toggle_btn.setText(f"Iniciar{suffix}")
            self._toggle_btn.setIcon(make_icon("play", t["accent_fg"], 15))
        _repolish(self._toggle_btn)

    def get_config(self) -> AutoClickerConfig:
        return AutoClickerConfig(
            button=self._button_combo.currentData(),
            click_type=self._type_combo.currentData(),
            hours=int(self._hours_spin.value()),
            minutes=int(self._minutes_spin.value()),
            seconds=int(self._seconds_spin.value()),
            milliseconds=int(self._ms_spin.value()),
            jitter_ms=int(self._jitter_spin.value()),
            click_hold_ms=int(self._hold_ms_spin.value()),
            repeat_mode="count" if self._rb_count.isChecked() else "infinite",
            repeat_count=int(self._repeat_count_spin.value()),
            position_mode="fixed" if self._rb_fixed_pos.isChecked() else "current",
            fixed_x=int(self._x_spin.value()),
            fixed_y=int(self._y_spin.value()),
            position_jitter_px=int(self._pos_jitter_spin.value()),
        )

    def set_config(self, config: AutoClickerConfig) -> None:
        widgets = (
            self._hours_spin,
            self._minutes_spin,
            self._seconds_spin,
            self._ms_spin,
            self._jitter_spin,
            self._hold_ms_spin,
            self._button_combo,
            self._type_combo,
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

        self._hours_spin.setValue(config.hours)
        self._minutes_spin.setValue(config.minutes)
        self._seconds_spin.setValue(config.seconds)
        self._ms_spin.setValue(config.milliseconds)
        self._jitter_spin.setValue(config.jitter_ms)
        self._hold_ms_spin.setValue(config.click_hold_ms)

        btn_idx = self._button_combo.findData(config.button)
        if btn_idx >= 0:
            self._button_combo.setCurrentIndex(btn_idx)

        type_idx = self._type_combo.findData(config.click_type)
        if type_idx >= 0:
            self._type_combo.setCurrentIndex(type_idx)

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
        self._pick_btn.setEnabled(not active)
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
            self._button_combo,
            self._type_combo,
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
        self._clicks_label.setText(f"Cliques: {count}")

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
        if self._state == "idle" and not self._other_busy:
            is_hold = self._type_combo.currentData() == "hold"
            self._repeat_count_spin.setEnabled(
                self._rb_count.isChecked() and not is_hold
            )
            self._rb_count.setEnabled(not is_hold)
            self._rb_infinite.setEnabled(not is_hold)
            self._hold_ms_spin.setEnabled(not is_hold)
            fixed = self._rb_fixed_pos.isChecked()
            self._x_spin.setEnabled(fixed)
            self._y_spin.setEnabled(fixed)
            self._pos_jitter_spin.setEnabled(fixed)

        if int(self._hold_ms_spin.value()) == 0:
            self._hold_ms_spin.setToolTip(
                "0 ms dispara clique em lote único [S2]. Jogos 3D/60 Hz (ex.: Roblox/Unity) recomendam >= 10 ms."
            )
        else:
            self._hold_ms_spin.setToolTip(
                "Tempo que o botão fica pressionado em cada clique (jogos 60 Hz)."
            )

        cfg = self.get_config()
        if cfg.click_type == "hold":
            self._effective_label.setText("Modo Segurar")
            self._effective_label.setProperty("clamped", "false")
            self._ms_spin.setProperty("clamped", "false")
            self._ms_spin.setToolTip(NORMAL_MS_TOOLTIP)
            if self._ms_label is not None:
                self._ms_label.setToolTip(NORMAL_MS_TOOLTIP)
            self._effective_label.setToolTip(NORMAL_EFFECTIVE_TOOLTIP)
        else:
            interval = cfg.base_interval_ms
            cps = 1000.0 / interval
            if cfg.is_interval_clamped:
                self._effective_label.setText(f"{interval} ms (mínimo)  •  ~{cps:.1f}/s")
                self._effective_label.setProperty("clamped", "true")
                self._ms_spin.setProperty("clamped", "true")
                self._ms_spin.setToolTip(CLAMPED_INTERVAL_TOOLTIP)
                if self._ms_label is not None:
                    self._ms_label.setToolTip(CLAMPED_INTERVAL_TOOLTIP)
                self._effective_label.setToolTip(CLAMPED_INTERVAL_TOOLTIP)
            else:
                self._effective_label.setText(f"{interval} ms  •  ~{cps:.1f}/s")
                self._effective_label.setProperty("clamped", "false")
                self._ms_spin.setProperty("clamped", "false")
                self._ms_spin.setToolTip(NORMAL_MS_TOOLTIP)
                if self._ms_label is not None:
                    self._ms_label.setToolTip(NORMAL_MS_TOOLTIP)
                if (
                    cfg.jitter_ms > 0
                    and (cfg.base_interval_ms - cfg.jitter_ms)
                    < MIN_AUTOCLICKER_INTERVAL_MS
                ):
                    self._effective_label.setToolTip(
                        f"Com jitter ±{cfg.jitter_ms} ms, intervalos sorteados abaixo de "
                        f"{MIN_AUTOCLICKER_INTERVAL_MS} ms são limitados para {MIN_AUTOCLICKER_INTERVAL_MS} ms."
                    )
                else:
                    self._effective_label.setToolTip(NORMAL_EFFECTIVE_TOOLTIP)

        _repolish(self._effective_label)
        _repolish(self._ms_spin)
