"""Aba Configurações v2.1: scroll responsivo, PiP opacidade/auto-fade/foco, som e atalhos."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QHideEvent, QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from macker.core.app_paths import get_runtime_summary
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


class SettingsTab(QWidget):
    """Configurações responsivas: Aparência, Modo PiP, Atalhos Compostos e Sistema."""

    hotkeys_changed = Signal(HotkeyConfig)
    theme_changed = Signal(str)
    options_changed = Signal()
    restart_admin_requested = Signal()
    open_macros_folder_requested = Signal()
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
        slots = (
            ("record_toggle", "Gravar / Parar"),
            ("play_toggle", "Reproduzir / Parar"),
            ("autoclicker_toggle", "Auto Clicker"),
            ("emergency_stop", "Parada de Emergência"),
        )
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

            row_box = QHBoxLayout()
            row_box.setSpacing(6)
            row_box.addWidget(btn, 1)
            row_box.addWidget(clear_btn)
            form.addRow(label, row_box)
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
        env_host.addWidget(mode_title)
        env_host.addWidget(self._runtime_mode_lbl)
        env_host.addWidget(macros_title)
        env_host.addWidget(self._macros_dir_lbl)
        env_host.addWidget(self._open_macros_btn)
        sys_layout.addWidget(env_host)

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
        }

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

    def _on_binding_captured(
        self,
        field_name: str,
        button: _HotkeyCaptureButton,
        binding: HotkeyBinding,
    ) -> None:
        new_sig = binding.signature()
        for other_name, _btn, _ in self._rows:
            if other_name == field_name:
                continue
            other_binding = getattr(self._hotkeys, other_name)
            if other_binding is not None and other_binding.signature() == new_sig:
                button.set_binding(getattr(self._hotkeys, field_name))
                self.status_hint.emit(
                    f"Atalho {binding.format_label()} já está em uso."
                )
                return

        setattr(self._hotkeys, field_name, binding)
        self.hotkeys_changed.emit(HotkeyConfig.from_dict(self._hotkeys.to_dict()))
        self.status_hint.emit(f"Atalho definido: {binding.format_label()}")

    def _clear_single(
        self, field_name: str, button: _HotkeyCaptureButton
    ) -> None:
        setattr(self._hotkeys, field_name, None)
        button.set_binding(None)
        self.hotkeys_changed.emit(HotkeyConfig.from_dict(self._hotkeys.to_dict()))
        self.status_hint.emit("Atalho removido.")

    def _clear_all_hotkeys(self) -> None:
        self._hotkeys = HotkeyConfig()
        for _fname, btn, _ in self._rows:
            btn.set_binding(None)
        self.hotkeys_changed.emit(HotkeyConfig())
        self.status_hint.emit("Todos os atalhos foram limpos.")
