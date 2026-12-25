"""Aba Configurações v2.1: scroll responsivo, PiP opacidade/auto-fade/foco, som e atalhos."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QHideEvent, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from macker import __version__
from macker.core.app_paths import get_runtime_summary
from macker.core.hotkey_validator import SLOT_LABELS, validate_hotkey_binding
from macker.core.hotkeys import GlobalHotkeyManager
from macker.models import AppConfig, HotkeyBinding, HotkeyConfig
from macker.native.win32_types import is_modifier_vk, is_running_as_admin
from macker.ui.flow_layout import FlowContainer
from macker.ui.stable_combo import StableComboBox
from macker.ui.theme import ThemeName, get_tokens, list_themes, make_icon, normalize_theme


class _HotkeyCaptureButton(QPushButton):
    """Captura combinações de atalho (ex.: Ctrl+F1, Shift+Esc) via hook Win32."""

    binding_captured = Signal(object)  # HotkeyBinding
    capture_toggled = Signal(bool)
    _hook_binding_ready = Signal(object)

    def __init__(
        self,
        binding: HotkeyBinding | None = None,
        *,
        hotkey_manager: GlobalHotkeyManager | None = None,
        use_hook_capture: bool = False,
        on_before_start_capture: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._binding = binding
        self._hotkey_manager = hotkey_manager
        self._use_hook_capture = bool(use_hook_capture and hotkey_manager is not None)
        self._on_before_start_capture = on_before_start_capture
        self._capturing = False
        self._capture_session_id: int | None = None

        self.setObjectName("hotkeyBtn")
        self.setCheckable(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(160)
        self.setMaximumWidth(280)
        self.clicked.connect(self._on_clicked)
        self._hook_binding_ready.connect(self._apply_captured_binding)
        self._refresh_label()

    @property
    def binding(self) -> HotkeyBinding | None:
        return self._binding

    def set_binding(self, binding: HotkeyBinding | None) -> None:
        self._binding = binding
        if self._capturing:
            self._set_capturing(False)
        self._refresh_label()

    def _refresh_label(self) -> None:
        if self._binding is None:
            self.setText("Não definido")
        else:
            self.setText(self._binding.format_label())

    def _set_capturing(self, active: bool) -> None:
        if self._capturing == active:
            return
        if active and self._on_before_start_capture is not None:
            self._on_before_start_capture()

        self._capturing = active
        self.setChecked(active)

        if active:
            self.setText("Pressione combinação...")
            if self._use_hook_capture and self._hotkey_manager is not None:
                self._capture_session_id = self._hotkey_manager.start_binding_capture(
                    lambda b: self._hook_binding_ready.emit(b)
                )
            else:
                self.grabKeyboard()
        else:
            if self._use_hook_capture and self._hotkey_manager is not None:
                self._hotkey_manager.cancel_capture(self._capture_session_id)
                self._capture_session_id = None
            else:
                self.releaseKeyboard()
            self._refresh_label()

        self.capture_toggled.emit(active)

    def _apply_captured_binding(self, binding: HotkeyBinding) -> None:
        self._capturing = False
        self._capture_session_id = None
        self.setChecked(False)
        self._binding = binding
        self._refresh_label()
        self.capture_toggled.emit(False)
        self.binding_captured.emit(binding)

    def _on_clicked(self, checked: bool) -> None:
        self._set_capturing(checked)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._capturing:
            super().keyPressEvent(event)
            return
        if self._use_hook_capture:
            event.accept()
            return
        if event.isAutoRepeat():
            event.accept()
            return

        vk = int(event.nativeVirtualKey())
        if vk <= 0 or is_modifier_vk(vk):
            event.accept()
            return

        mods = event.modifiers()
        binding = HotkeyBinding(
            vk_code=vk,
            ctrl=bool(mods & Qt.KeyboardModifier.ControlModifier),
            shift=bool(mods & Qt.KeyboardModifier.ShiftModifier),
            alt=bool(mods & Qt.KeyboardModifier.AltModifier),
        )
        self.releaseKeyboard()
        self._apply_captured_binding(binding)
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._capturing and not self._use_hook_capture:
            btn = event.button()
            if btn == Qt.MouseButton.BackButton:
                vk = 0x05
            elif btn == Qt.MouseButton.ForwardButton:
                vk = 0x06
            else:
                super().mousePressEvent(event)
                return
            mods = event.modifiers()
            binding = HotkeyBinding(
                vk_code=vk,
                ctrl=bool(mods & Qt.KeyboardModifier.ControlModifier),
                shift=bool(mods & Qt.KeyboardModifier.ShiftModifier),
                alt=bool(mods & Qt.KeyboardModifier.AltModifier),
            )
            self.releaseKeyboard()
            self._apply_captured_binding(binding)
            event.accept()
            return
        super().mousePressEvent(event)


class SettingsTab(QWidget):
    """Configurações responsivas: Aparência, Modo PiP, Atalhos Compostos e Sistema."""

    hotkeys_changed = Signal(HotkeyConfig)
    theme_changed = Signal(str)
    options_changed = Signal()
    restart_admin_requested = Signal()
    open_macros_folder_requested = Signal()
    open_onboarding_requested = Signal()
    check_updates_requested = Signal()
    status_hint = Signal(str)

    def __init__(
        self,
        *,
        hotkey_manager: GlobalHotkeyManager | None = None,
        use_hook_capture: bool = False,
        on_capture_state_changed: Callable[[bool], None] | None = None,
        theme: ThemeName = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = theme
        self._hotkeys = HotkeyConfig()
        self._on_capture_state_changed = on_capture_state_changed
        self._busy = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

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

        # --- 1. Card Aparência & Modo PiP ---
        look_card = QFrame()
        look_card.setObjectName("card")
        look_layout = QVBoxLayout(look_card)
        look_layout.setContentsMargins(14, 12, 14, 12)
        look_layout.setSpacing(10)

        look_title = QLabel("APARÊNCIA E MODO PiP")
        look_title.setObjectName("sectionTitle")
        look_layout.addWidget(look_title)

        theme_host = FlowContainer(margin=0, h_spacing=12, v_spacing=8)

        theme_box = QWidget()
        tb_lay = QHBoxLayout(theme_box)
        tb_lay.setContentsMargins(0, 0, 0, 0)
        tb_lay.setSpacing(8)
        tlbl = QLabel("Tema")
        tlbl.setObjectName("mutedLabel")
        self._theme_combo = StableComboBox()
        for spec in list_themes():
            self._theme_combo.addItem(spec.label, spec.id)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_selected)
        tb_lay.addWidget(tlbl)
        tb_lay.addWidget(self._theme_combo)
        theme_host.addWidget(theme_box)

        # Opacidade PiP [V1]
        op_box = QWidget()
        op_lay = QHBoxLayout(op_box)
        op_lay.setContentsMargins(0, 0, 0, 0)
        op_lay.setSpacing(8)
        olbl = QLabel("Opacidade PiP")
        olbl.setObjectName("mutedLabel")
        self._pip_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._pip_opacity_slider.setRange(55, 100)
        self._pip_opacity_slider.setValue(85)
        self._pip_opacity_slider.setFixedWidth(120)
        self._pip_opacity_slider.valueChanged.connect(self._on_opacity_changed)
        self._pip_opacity_lbl = QLabel("85%")
        self._pip_opacity_lbl.setObjectName("mutedLabel")
        self._pip_opacity_lbl.setFixedWidth(36)
        op_lay.addWidget(olbl)
        op_lay.addWidget(self._pip_opacity_slider)
        op_lay.addWidget(self._pip_opacity_lbl)
        theme_host.addWidget(op_box)
        look_layout.addWidget(theme_host)

        flags_host = FlowContainer(margin=0, h_spacing=16, v_spacing=8)

        self._cb_pip_fade = QCheckBox("Auto-fade no PiP")
        self._cb_pip_fade.setChecked(True)
        self._cb_pip_fade.setToolTip("Fica translúcido quando o mouse não está sobre o PiP.")

        self._cb_pip_focus = QCheckBox("Focar alvo ao iniciar no PiP")
        self._cb_pip_focus.setChecked(True)
        self._cb_pip_focus.setToolTip(
            "Traz a janela alvo (Foco Seguro) para frente ao clicar Reproduzir/Iniciar no PiP."
        )

        self._cb_beep = QCheckBox("Beep sonoro")
        self._cb_beep.setToolTip("Som curto opcional ao iniciar/parar gravação ou reprodução.")

        self._cb_hud = QCheckBox("HUD passivo")
        self._cb_hud.setToolTip("Indicador click-through no canto quando a janela principal está aberta/minimizada.")

        self._cb_tray = QCheckBox("Minimizar para bandeja")
        self._cb_tray.setToolTip("Mantém o Macker na bandeja ao fechar a janela.")

        for cb in (
            self._cb_pip_fade,
            self._cb_pip_focus,
            self._cb_beep,
            self._cb_hud,
            self._cb_tray,
        ):
            cb.toggled.connect(self.options_changed.emit)
            flags_host.addWidget(cb)
        look_layout.addWidget(flags_host)
        root.addWidget(look_card)

        # --- 2. Card Atalhos Globais ---
        hk_card = QFrame()
        hk_card.setObjectName("card")
        hk_layout = QVBoxLayout(hk_card)
        hk_layout.setContentsMargins(14, 12, 14, 12)
        hk_layout.setSpacing(10)

        hk_header = QHBoxLayout()
        hk_title = QLabel("ATALHOS GLOBAIS")
        hk_title.setObjectName("sectionTitle")
        self._clear_all_btn = QPushButton("Limpar todos")
        self._clear_all_btn.setObjectName("ghostBtn")
        self._clear_all_btn.clicked.connect(self._clear_all_hotkeys)
        hk_header.addWidget(hk_title)
        hk_header.addStretch(1)
        hk_header.addWidget(self._clear_all_btn)
        hk_layout.addLayout(hk_header)

        form = QFormLayout()
        form.setSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self._rows: list[tuple[str, _HotkeyCaptureButton, QPushButton]] = []
        self._conflict_labels: dict[str, QLabel] = {}
        slots = tuple(SLOT_LABELS.items())
        for field_name, label in slots:
            btn = _HotkeyCaptureButton(
                None,
                hotkey_manager=hotkey_manager,
                use_hook_capture=use_hook_capture,
                on_before_start_capture=self.cancel_active_captures,
            )
            btn.setToolTip("Clique e pressione uma tecla ou combinação (ex.: Ctrl+F1).")
            btn.binding_captured.connect(
                lambda b, fname=field_name, bt=btn: self._on_binding_captured(
                    fname, bt, b
                )
            )
            btn.capture_toggled.connect(
                lambda active, current_btn=btn: self._on_btn_capture_toggled(
                    current_btn, active
                )
            )

            clear_btn = QPushButton()
            clear_btn.setObjectName("iconToolBtn")
            clear_btn.setIconSize(QSize(13, 13))
            clear_btn.setFixedWidth(30)
            clear_btn.setToolTip("Limpar atalho")
            clear_btn.clicked.connect(
                lambda _=False, fname=field_name, bt=btn: self._clear_single(fname, bt)
            )

            cell_lay = QVBoxLayout()
            cell_lay.setContentsMargins(0, 0, 0, 0)
            cell_lay.setSpacing(2)
            row_box = QHBoxLayout()
            row_box.setSpacing(6)
            row_box.addWidget(btn, 1)
            row_box.addWidget(clear_btn)
            cell_lay.addLayout(row_box)

            conflict_lbl = QLabel("")
            conflict_lbl.setWordWrap(True)
            conflict_lbl.setStyleSheet("font-size: 11px;")
            conflict_lbl.setVisible(False)
            cell_lay.addWidget(conflict_lbl)
            self._conflict_labels[field_name] = conflict_lbl

            form.addRow(label, cell_lay)
            self._rows.append((field_name, btn, clear_btn))

        hk_layout.addLayout(form)
        root.addWidget(hk_card)

        # --- 3. Card Sistema ---
        sys_card = QFrame()
        sys_card.setObjectName("card")
        sys_layout = QVBoxLayout(sys_card)
        sys_layout.setContentsMargins(14, 12, 14, 12)
        sys_layout.setSpacing(10)

        sys_title = QLabel("SISTEMA")
        sys_title.setObjectName("sectionTitle")
        sys_layout.addWidget(sys_title)

        rec_host = FlowContainer(margin=0, h_spacing=14, v_spacing=8)

        cnt_box = QWidget()
        cnt_lay = QHBoxLayout(cnt_box)
        cnt_lay.setContentsMargins(0, 0, 0, 0)
        cnt_lay.setSpacing(8)
        clbl = QLabel("Contagem")
        clbl.setObjectName("mutedLabel")
        self._countdown_combo = StableComboBox()
        self._countdown_combo.addItem("Desligada", 0)
        self._countdown_combo.addItem("3 s", 3)
        self._countdown_combo.addItem("5 s", 5)
        self._countdown_combo.currentIndexChanged.connect(self.options_changed.emit)
        cnt_lay.addWidget(clbl)
        cnt_lay.addWidget(self._countdown_combo)

        self._cb_ignore_self = QCheckBox("Ignorar cliques no Macker ao gravar")
        self._cb_ignore_self.setChecked(True)
        self._cb_ignore_self.toggled.connect(self.options_changed.emit)

        rec_host.addWidget(cnt_box)
        rec_host.addWidget(self._cb_ignore_self)
        sys_layout.addWidget(rec_host)

        guard_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        self._cb_stop_on_user_input = QCheckBox(
            "Interromper ao mexer o mouse ou teclado"
        )
        self._cb_stop_on_user_input.setToolTip(
            "Para ou pausa automaticamente com Safety Release ao detectar movimento físico ou tecla durante reprodução/Auto Clicker."
        )
        self._user_input_action_combo = StableComboBox()
        self._user_input_action_combo.addItem("Parar", "stop")
        self._user_input_action_combo.addItem("Pausar", "pause")
        self._user_move_threshold_spin = QSpinBox()
        self._user_move_threshold_spin.setRange(10, 500)
        self._user_move_threshold_spin.setValue(40)
        self._user_move_threshold_spin.setSuffix(" px")
        self._user_move_threshold_spin.setToolTip(
            "Distância mínima (em pixels) para considerar movimento físico real do mouse."
        )
        self._user_input_action_combo.setEnabled(False)
        self._user_move_threshold_spin.setEnabled(False)
        self._cb_stop_on_user_input.toggled.connect(self._on_user_guard_toggled)
        self._user_input_action_combo.currentIndexChanged.connect(
            self.options_changed.emit
        )
        self._user_move_threshold_spin.valueChanged.connect(self.options_changed.emit)
        guard_host.addWidget(self._cb_stop_on_user_input)
        guard_host.addWidget(self._user_input_action_combo)
        guard_host.addWidget(self._user_move_threshold_spin)
        sys_layout.addWidget(guard_host)

        uac_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        is_admin = is_running_as_admin()
        uac_lbl = QLabel("Privilégio:")
        uac_lbl.setObjectName("mutedLabel")
        uac_val = QLabel("Administrador" if is_admin else "Usuário padrão")
        uac_val.setToolTip(
            "Necessário modo Administrador apenas para enviar inputs a janelas elevadas."
        )
        uac_host.addWidget(uac_lbl)
        uac_host.addWidget(uac_val)
        if not is_admin:
            admin_btn = QPushButton("Reiniciar como Admin")
            admin_btn.clicked.connect(self.restart_admin_requested.emit)
            uac_host.addWidget(admin_btn)
        sys_layout.addWidget(uac_host)

        env_info = get_runtime_summary()
        env_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        mode_title = QLabel("Modo:")
        mode_title.setObjectName("mutedLabel")
        self._runtime_mode_lbl = QLabel(env_info["mode_label"])
        macros_title = QLabel("Macros:")
        macros_title.setObjectName("mutedLabel")
        self._macros_dir_lbl = QLabel(env_info["macros_dir"])
        self._macros_dir_lbl.setObjectName("mutedLabel")
        self._macros_dir_lbl.setToolTip(
            f"Pasta de macros: {env_info['macros_dir']}\nDados/config: {env_info['config_dir']}"
        )
        self._open_macros_btn = QPushButton("Abrir pasta")
        self._open_macros_btn.setObjectName("ghostBtn")
        self._open_macros_btn.clicked.connect(self.open_macros_folder_requested.emit)
        self._guide_btn = QPushButton("Guia rápido")
        self._guide_btn.setObjectName("ghostBtn")
        self._guide_btn.clicked.connect(self.open_onboarding_requested.emit)
        env_host.addWidget(mode_title)
        env_host.addWidget(self._runtime_mode_lbl)
        env_host.addWidget(macros_title)
        env_host.addWidget(self._macros_dir_lbl)
        env_host.addWidget(self._open_macros_btn)
        env_host.addWidget(self._guide_btn)
        sys_layout.addWidget(env_host)

        upd_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        self._cb_check_updates = QCheckBox("Verificar atualizações ao iniciar")
        self._cb_check_updates.setChecked(True)
        self._cb_check_updates.toggled.connect(self.options_changed.emit)
        self._check_updates_btn = QPushButton("Verificar atualizações")
        self._check_updates_btn.setObjectName("ghostBtn")
        self._check_updates_btn.clicked.connect(self.check_updates_requested.emit)
        self._update_status_lbl = QLabel(f"Versão {__version__}")
        self._update_status_lbl.setObjectName("mutedLabel")
        upd_host.addWidget(self._cb_check_updates)
        upd_host.addWidget(self._check_updates_btn)
        upd_host.addWidget(self._update_status_lbl)
        sys_layout.addWidget(upd_host)

        root.addWidget(sys_card)
        root.addStretch(1)

        self.apply_theme(theme)

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        t = get_tokens(theme)
        for _fname, _btn, clear_btn in self._rows:
            clear_btn.setIcon(make_icon("clear", t["text_muted"], 13))

    def load_from_config(self, config: AppConfig) -> None:
        self._hotkeys = HotkeyConfig.from_dict(config.hotkeys.to_dict())
        for fname, btn, _ in self._rows:
            btn.set_binding(getattr(self._hotkeys, fname))
        self._refresh_all_conflict_labels()

        widgets = (
            self._theme_combo,
            self._pip_opacity_slider,
            self._cb_pip_fade,
            self._cb_pip_focus,
            self._cb_beep,
            self._cb_hud,
            self._cb_tray,
            self._countdown_combo,
            self._cb_ignore_self,
            self._cb_stop_on_user_input,
            self._user_input_action_combo,
            self._user_move_threshold_spin,
            self._cb_check_updates,
        )
        for w in widgets:
            w.blockSignals(True)

        t_idx = self._theme_combo.findData(config.theme)
        if t_idx >= 0:
            self._theme_combo.setCurrentIndex(t_idx)
        self._pip_opacity_slider.setValue(config.pip_opacity)
        self._pip_opacity_lbl.setText(f"{config.pip_opacity}%")
        self._cb_pip_fade.setChecked(config.pip_auto_fade)
        self._cb_pip_focus.setChecked(config.pip_focus_target_on_start)
        self._cb_beep.setChecked(config.beep_feedback)
        self._cb_hud.setChecked(config.show_hud)
        self._cb_tray.setChecked(config.minimize_to_tray)

        c_idx = self._countdown_combo.findData(config.countdown_s)
        self._countdown_combo.setCurrentIndex(c_idx if c_idx >= 0 else 0)
        self._cb_ignore_self.setChecked(config.ignore_macker_window_on_record)
        self._cb_stop_on_user_input.setChecked(config.stop_on_user_input)
        ua_idx = self._user_input_action_combo.findData(config.user_input_action)
        self._user_input_action_combo.setCurrentIndex(ua_idx if ua_idx >= 0 else 0)
        self._user_move_threshold_spin.setValue(config.user_move_threshold_px)
        self._user_input_action_combo.setEnabled(config.stop_on_user_input)
        self._user_move_threshold_spin.setEnabled(config.stop_on_user_input)
        self._cb_check_updates.setChecked(config.check_updates_on_startup)

        for w in widgets:
            w.blockSignals(False)

    def get_options(self) -> dict[str, object]:
        return {
            "theme": normalize_theme(self._theme_combo.currentData()),
            "pip_opacity": int(self._pip_opacity_slider.value()),
            "pip_auto_fade": self._cb_pip_fade.isChecked(),
            "pip_focus_target_on_start": self._cb_pip_focus.isChecked(),
            "beep_feedback": self._cb_beep.isChecked(),
            "show_hud": self._cb_hud.isChecked(),
            "minimize_to_tray": self._cb_tray.isChecked(),
            "countdown_s": int(self._countdown_combo.currentData() or 0),
            "ignore_macker_window_on_record": self._cb_ignore_self.isChecked(),
            "stop_on_user_input": self._cb_stop_on_user_input.isChecked(),
            "user_input_action": str(
                self._user_input_action_combo.currentData() or "stop"
            ),
            "user_move_threshold_px": int(self._user_move_threshold_spin.value()),
            "check_updates_on_startup": self._cb_check_updates.isChecked(),
        }

    def set_update_status(self, text: str, *, busy: bool = False) -> None:
        self._update_status_lbl.setText(text)
        self._check_updates_btn.setEnabled(not busy)

    def _on_user_guard_toggled(self, checked: bool) -> None:
        self._user_input_action_combo.setEnabled(bool(checked))
        self._user_move_threshold_spin.setEnabled(bool(checked))
        self.options_changed.emit()

    def _on_opacity_changed(self, value: int) -> None:
        self._pip_opacity_lbl.setText(f"{value}%")
        self.options_changed.emit()

    def _on_theme_selected(self) -> None:
        theme = normalize_theme(str(self._theme_combo.currentData() or "dark"))
        self.theme_changed.emit(theme)
        self.options_changed.emit()

    def cancel_active_captures(self) -> None:
        for _fname, btn, _ in self._rows:
            if btn._capturing or btn.isChecked():
                btn._set_capturing(False)

    def set_operations_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        if self._busy:
            self.cancel_active_captures()
        self._clear_all_btn.setEnabled(not self._busy)
        for _fname, btn, clear_btn in self._rows:
            btn.setEnabled(not self._busy)
            clear_btn.setEnabled(not self._busy)

    def hideEvent(self, event: QHideEvent) -> None:
        self.cancel_active_captures()
        super().hideEvent(event)

    def _on_btn_capture_toggled(
        self, source_btn: _HotkeyCaptureButton, active: bool
    ) -> None:
        if active:
            for _fname, btn, _ in self._rows:
                if btn is not source_btn and btn.isChecked():
                    btn._set_capturing(False)
            if self._on_capture_state_changed is not None:
                self._on_capture_state_changed(True)
        else:
            still_capturing = any(btn._capturing for _fname, btn, _ in self._rows)
            if not still_capturing and self._on_capture_state_changed is not None:
                self._on_capture_state_changed(False)

    def _set_conflict_label(
        self, field_name: str, severity: str, message: str
    ) -> None:
        lbl = self._conflict_labels.get(field_name)
        if lbl is None:
            return
        if not message or severity == "ok":
            lbl.setText("")
            lbl.setVisible(False)
            return
        t = get_tokens(self._theme)
        color = t["danger"] if severity in ("error", "duplicate") else t["warning"]
        lbl.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: 600;")
        lbl.setText(message)
        lbl.setVisible(True)

    def _refresh_all_conflict_labels(self) -> None:
        for fname, _btn, _clear in self._rows:
            binding = getattr(self._hotkeys, fname)
            result = validate_hotkey_binding(fname, binding, self._hotkeys)
            self._set_conflict_label(fname, result.severity, result.message)

    def _on_binding_captured(
        self,
        field_name: str,
        button: _HotkeyCaptureButton,
        binding: HotkeyBinding,
    ) -> None:
        result = validate_hotkey_binding(field_name, binding, self._hotkeys)
        if result.severity == "error":
            button.set_binding(getattr(self._hotkeys, field_name))
            self._set_conflict_label(field_name, "error", result.message)
            self.status_hint.emit(result.message)
            return

        if result.severity == "duplicate" and result.conflicting_slot is not None:
            other_name = result.conflicting_slot
            other_label = SLOT_LABELS.get(other_name, other_name)
            ans = QMessageBox.question(
                self,
                "Atalho já em uso",
                f"O atalho {binding.format_label()} já está definido em '{other_label}'.\n\n"
                "Deseja substituir e mover o atalho para este slot?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                button.set_binding(getattr(self._hotkeys, field_name))
                self._refresh_all_conflict_labels()
                self.status_hint.emit(
                    f"Atalho {binding.format_label()} mantido em '{other_label}'."
                )
                return

            setattr(self._hotkeys, other_name, None)
            for row_name, row_btn, _ in self._rows:
                if row_name == other_name:
                    row_btn.set_binding(None)
                    break

        setattr(self._hotkeys, field_name, binding)
        button.set_binding(binding)
        self._refresh_all_conflict_labels()
        self.hotkeys_changed.emit(HotkeyConfig.from_dict(self._hotkeys.to_dict()))
        if result.severity == "warning":
            self.status_hint.emit(
                f"Atalho definido com aviso: {binding.format_label()} — {result.message}"
            )
        else:
            self.status_hint.emit(f"Atalho definido: {binding.format_label()}")

    def _clear_single(
        self, field_name: str, button: _HotkeyCaptureButton
    ) -> None:
        setattr(self._hotkeys, field_name, None)
        button.set_binding(None)
        self._refresh_all_conflict_labels()
        self.hotkeys_changed.emit(HotkeyConfig.from_dict(self._hotkeys.to_dict()))
        self.status_hint.emit("Atalho removido.")

    def _clear_all_hotkeys(self) -> None:
        self._hotkeys = HotkeyConfig()
        for _fname, btn, _ in self._rows:
            btn.set_binding(None)
        self._refresh_all_conflict_labels()
        self.hotkeys_changed.emit(HotkeyConfig())
        self.status_hint.emit("Todos os atalhos foram limpos.")
