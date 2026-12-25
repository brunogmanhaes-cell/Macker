"""Aba Configurações v2.1: scroll responsivo, PiP opacidade/auto-fade/foco, som e atalhos."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QHideEvent, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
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
from macker.core.hotkey_validator import (
    SLOT_LABEL_KEYS,
    get_slot_label,
    validate_hotkey_binding,
)
from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.i18n import LANGUAGE_LABELS, VALID_LANGUAGES, normalize_language, tr
from macker.models import (
    DEFAULT_PROFILE_ID,
    AppConfig,
    AppProfile,
    HotkeyBinding,
    HotkeyConfig,
    TargetWindowConfig,
    ThemeMode,
)
from macker.models.config import TargetMode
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
            self.setText(tr("settings.hotkey_unset"))
        else:
            self.setText(self._binding.format_label())

    def retranslate_ui(self) -> None:
        self.setToolTip(tr("settings.hotkey_tooltip"))
        if self._capturing:
            self.setText(tr("settings.hotkey_capturing"))
        else:
            self._refresh_label()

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


class ProfileEditDialog(QDialog):
    """Diálogo modal compacto para editar um AppProfile."""

    def __init__(
        self,
        profile: AppProfile,
        *,
        categories: list[str] | None = None,
        preset_names: list[str] | None = None,
        macro_paths: list[tuple[str, str]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("profiles.dialog_title"))
        self.setModal(True)
        self.setMinimumWidth(380)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self._name_edit = QLineEdit(profile.name)
        form.addRow(tr("profiles.field_name"), self._name_edit)

        self._proc_edit = QLineEdit(profile.target_window.process_name)
        form.addRow(tr("profiles.field_target_proc"), self._proc_edit)

        self._title_edit = QLineEdit(profile.target_window.window_title)
        form.addRow(tr("profiles.field_target_title"), self._title_edit)

        self._category_combo = StableComboBox()
        self._category_combo.setEditable(True)
        self._category_combo.addItem("", "")
        for cat in categories or []:
            self._category_combo.addItem(cat, cat)
        self._category_combo.setCurrentText(profile.macro_category)
        form.addRow(tr("profiles.field_category"), self._category_combo)

        self._macro_combo = StableComboBox()
        self._macro_combo.setEditable(True)
        self._macro_combo.addItem("", "")
        for label, path_val in macro_paths or []:
            self._macro_combo.addItem(label, path_val)
        m_idx = self._macro_combo.findData(profile.default_macro_path)
        if m_idx >= 0:
            self._macro_combo.setCurrentIndex(m_idx)
        else:
            self._macro_combo.setCurrentText(profile.default_macro_path)
        form.addRow(tr("profiles.field_default_macro"), self._macro_combo)

        self._preset_combo = StableComboBox()
        self._preset_combo.addItem(tr("profiles.inherit_global"), "")
        for name in preset_names or []:
            self._preset_combo.addItem(name, name)
        p_idx = self._preset_combo.findData(profile.autoclicker_preset)
        self._preset_combo.setCurrentIndex(p_idx if p_idx >= 0 else 0)
        form.addRow(tr("profiles.field_clicker_preset"), self._preset_combo)

        self._theme_combo = StableComboBox()
        self._theme_combo.addItem(tr("profiles.inherit_global"), "")
        for spec in list_themes():
            self._theme_combo.addItem(spec.label, spec.id)
        t_idx = self._theme_combo.findData(profile.theme or "")
        self._theme_combo.setCurrentIndex(t_idx if t_idx >= 0 else 0)
        form.addRow(tr("profiles.field_theme"), self._theme_combo)

        lay.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self._source = profile

    def build_profile(self) -> AppProfile:
        proc = self._proc_edit.text().strip()
        title = self._title_edit.text().strip()
        mode: TargetMode = "window" if (proc or title) else "any"
        raw_theme = str(self._theme_combo.currentData() or "")
        theme: ThemeMode | None = normalize_theme(raw_theme) if raw_theme else None
        macro_data = self._macro_combo.currentData()
        macro_text = self._macro_combo.currentText().strip()
        default_macro = (
            str(macro_data)
            if isinstance(macro_data, str) and macro_data and self._macro_combo.itemText(self._macro_combo.currentIndex()) == macro_text
            else macro_text
        )
        return AppProfile(
            id=self._source.id,
            name=self._name_edit.text().strip() or self._source.name,
            target_window=TargetWindowConfig(
                mode=mode,
                hwnd=0,
                process_name=proc,
                window_title=title,
                resume_delay_ms=self._source.target_window.resume_delay_ms,
            ),
            macro_category=self._category_combo.currentText().strip(),
            default_macro_path=default_macro,
            autoclicker_preset=str(self._preset_combo.currentData() or ""),
            theme=theme,
            hotkeys_override=(
                HotkeyConfig.from_dict(self._source.hotkeys_override.to_dict())
                if self._source.hotkeys_override is not None
                else None
            ),
        )


class SettingsTab(QWidget):
    """Configurações responsivas: Aparência, Perfis, Modo PiP, Atalhos Compostos e Sistema."""

    hotkeys_changed = Signal(HotkeyConfig)
    theme_changed = Signal(str)
    theme_editor_requested = Signal()
    language_changed = Signal(str)
    profile_selected = Signal(str)
    profile_create_requested = Signal(bool)
    profile_edit_requested = Signal(str)
    profile_duplicate_requested = Signal(str)
    profile_rename_requested = Signal(str)
    profile_delete_requested = Signal(str)
    profiles_changed = Signal()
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

        self._look_title = QLabel(tr("settings.card_appearance"))
        self._look_title.setObjectName("sectionTitle")
        look_layout.addWidget(self._look_title)

        theme_host = FlowContainer(margin=0, h_spacing=12, v_spacing=8)

        theme_box = QWidget()
        tb_lay = QHBoxLayout(theme_box)
        tb_lay.setContentsMargins(0, 0, 0, 0)
        tb_lay.setSpacing(8)
        self._theme_lbl = QLabel(tr("settings.theme_label"))
        self._theme_lbl.setObjectName("mutedLabel")
        self._theme_combo = StableComboBox()
        for spec in list_themes():
            self._theme_combo.addItem(spec.label, spec.id)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_selected)
        self._customize_theme_btn = QPushButton(tr("settings.customize_theme"))
        self._customize_theme_btn.setObjectName("ghostBtn")
        self._customize_theme_btn.clicked.connect(self.theme_editor_requested.emit)
        tb_lay.addWidget(self._theme_lbl)
        tb_lay.addWidget(self._theme_combo)
        tb_lay.addWidget(self._customize_theme_btn)
        theme_host.addWidget(theme_box)

        lang_box = QWidget()
        lb_lay = QHBoxLayout(lang_box)
        lb_lay.setContentsMargins(0, 0, 0, 0)
        lb_lay.setSpacing(8)
        self._language_lbl = QLabel(tr("settings.language_label"))
        self._language_lbl.setObjectName("mutedLabel")
        self._language_combo = StableComboBox()
        for lang_code in VALID_LANGUAGES:
            self._language_combo.addItem(LANGUAGE_LABELS[lang_code], lang_code)
        self._language_combo.currentIndexChanged.connect(self._on_language_selected)
        lb_lay.addWidget(self._language_lbl)
        lb_lay.addWidget(self._language_combo)
        theme_host.addWidget(lang_box)

        # Opacidade PiP [V1]
        op_box = QWidget()
        op_lay = QHBoxLayout(op_box)
        op_lay.setContentsMargins(0, 0, 0, 0)
        op_lay.setSpacing(8)
        self._pip_opacity_title_lbl = QLabel(tr("settings.pip_opacity_label"))
        self._pip_opacity_title_lbl.setObjectName("mutedLabel")
        self._pip_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self._pip_opacity_slider.setRange(55, 100)
        self._pip_opacity_slider.setValue(85)
        self._pip_opacity_slider.setFixedWidth(120)
        self._pip_opacity_slider.valueChanged.connect(self._on_opacity_changed)
        self._pip_opacity_lbl = QLabel("85%")
        self._pip_opacity_lbl.setObjectName("mutedLabel")
        self._pip_opacity_lbl.setFixedWidth(36)
        op_lay.addWidget(self._pip_opacity_title_lbl)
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
        self._hk_title = QLabel(tr("settings.card_hotkeys"))
        self._hk_title.setObjectName("sectionTitle")
        self._clear_all_btn = QPushButton(tr("settings.clear_all"))
        self._clear_all_btn.setObjectName("ghostBtn")
        self._clear_all_btn.clicked.connect(self._clear_all_hotkeys)
        hk_header.addWidget(self._hk_title)
        hk_header.addStretch(1)
        hk_header.addWidget(self._clear_all_btn)
        hk_layout.addLayout(hk_header)

        self._hk_form = QFormLayout()
        form = self._hk_form
        form.setSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self._rows: list[tuple[str, _HotkeyCaptureButton, QPushButton]] = []
        self._slot_labels: dict[str, QLabel] = {}
        self._conflict_labels: dict[str, QLabel] = {}
        for field_name in SLOT_LABEL_KEYS:
            label_widget = QLabel(get_slot_label(field_name))
            self._slot_labels[field_name] = label_widget
            btn = _HotkeyCaptureButton(
                None,
                hotkey_manager=hotkey_manager,
                use_hook_capture=use_hook_capture,
                on_before_start_capture=self.cancel_active_captures,
            )
            btn.setToolTip(tr("settings.hotkey_tooltip"))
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
            clear_btn.setToolTip(tr("settings.hotkey_clear_tooltip"))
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

            form.addRow(label_widget, cell_lay)
            self._rows.append((field_name, btn, clear_btn))

        hk_layout.addLayout(form)
        root.addWidget(hk_card)

        # --- 2b. Card Perfis por Jogo / Aplicativo ---
        prof_card = QFrame()
        prof_card.setObjectName("card")
        prof_layout = QVBoxLayout(prof_card)
        prof_layout.setContentsMargins(14, 12, 14, 12)
        prof_layout.setSpacing(10)

        self._profiles_title = QLabel(tr("profiles.card_title"))
        self._profiles_title.setObjectName("sectionTitle")
        prof_layout.addWidget(self._profiles_title)

        prof_top = FlowContainer(margin=0, h_spacing=8, v_spacing=6)
        prof_sel_box = QWidget()
        ps_lay = QHBoxLayout(prof_sel_box)
        ps_lay.setContentsMargins(0, 0, 0, 0)
        ps_lay.setSpacing(8)
        self._profile_active_lbl = QLabel(tr("profiles.active_label"))
        self._profile_active_lbl.setObjectName("mutedLabel")
        self._profile_combo = StableComboBox()
        self._profile_combo.setMinimumWidth(140)
        self._profile_combo.activated.connect(self._on_profile_combo_activated)
        ps_lay.addWidget(self._profile_active_lbl)
        ps_lay.addWidget(self._profile_combo)
        prof_top.addWidget(prof_sel_box)

        self._profile_new_current_btn = QPushButton(tr("profiles.new_from_current"))
        self._profile_new_current_btn.setObjectName("ghostBtn")
        self._profile_new_current_btn.clicked.connect(
            lambda: self.profile_create_requested.emit(True)
        )
        self._profile_new_blank_btn = QPushButton(tr("profiles.new_btn"))
        self._profile_new_blank_btn.setObjectName("ghostBtn")
        self._profile_new_blank_btn.clicked.connect(
            lambda: self.profile_create_requested.emit(False)
        )
        self._profile_edit_btn = QPushButton(tr("profiles.edit_btn"))
        self._profile_edit_btn.setObjectName("ghostBtn")
        self._profile_edit_btn.clicked.connect(
            lambda: self.profile_edit_requested.emit(self._current_profile_id())
        )
        self._profile_dup_btn = QPushButton(tr("profiles.duplicate_btn"))
        self._profile_dup_btn.setObjectName("ghostBtn")
        self._profile_dup_btn.clicked.connect(
            lambda: self.profile_duplicate_requested.emit(self._current_profile_id())
        )
        self._profile_rename_btn = QPushButton(tr("profiles.rename_btn"))
        self._profile_rename_btn.setObjectName("ghostBtn")
        self._profile_rename_btn.clicked.connect(
            lambda: self.profile_rename_requested.emit(self._current_profile_id())
        )
        self._profile_del_btn = QPushButton(tr("profiles.delete_btn"))
        self._profile_del_btn.setObjectName("ghostBtn")
        self._profile_del_btn.clicked.connect(
            lambda: self.profile_delete_requested.emit(self._current_profile_id())
        )
        for pbtn in (
            self._profile_new_current_btn,
            self._profile_new_blank_btn,
            self._profile_edit_btn,
            self._profile_dup_btn,
            self._profile_rename_btn,
            self._profile_del_btn,
        ):
            prof_top.addWidget(pbtn)
        prof_layout.addWidget(prof_top)
        root.addWidget(prof_card)

        # --- 3. Card Sistema ---
        sys_card = QFrame()
        sys_card.setObjectName("card")
        sys_layout = QVBoxLayout(sys_card)
        sys_layout.setContentsMargins(14, 12, 14, 12)
        sys_layout.setSpacing(10)

        self._sys_title = QLabel(tr("settings.card_system"))
        self._sys_title.setObjectName("sectionTitle")
        sys_layout.addWidget(self._sys_title)

        rec_host = FlowContainer(margin=0, h_spacing=14, v_spacing=8)

        cnt_box = QWidget()
        cnt_lay = QHBoxLayout(cnt_box)
        cnt_lay.setContentsMargins(0, 0, 0, 0)
        cnt_lay.setSpacing(8)
        self._countdown_lbl = QLabel(tr("settings.countdown_label"))
        self._countdown_lbl.setObjectName("mutedLabel")
        self._countdown_combo = StableComboBox()
        self._countdown_combo.addItem(tr("settings.countdown_off"), 0)
        self._countdown_combo.addItem("3 s", 3)
        self._countdown_combo.addItem("5 s", 5)
        self._countdown_combo.currentIndexChanged.connect(self.options_changed.emit)
        cnt_lay.addWidget(self._countdown_lbl)
        cnt_lay.addWidget(self._countdown_combo)

        self._cb_ignore_self = QCheckBox(tr("settings.ignore_self"))
        self._cb_ignore_self.setChecked(True)
        self._cb_ignore_self.toggled.connect(self.options_changed.emit)

        rec_host.addWidget(cnt_box)
        rec_host.addWidget(self._cb_ignore_self)
        sys_layout.addWidget(rec_host)

        guard_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        self._cb_stop_on_user_input = QCheckBox(tr("settings.stop_on_user_input"))
        self._cb_stop_on_user_input.setToolTip(
            tr("settings.stop_on_user_input_tooltip")
        )
        self._user_input_action_combo = StableComboBox()
        self._user_input_action_combo.addItem(tr("settings.user_action_stop"), "stop")
        self._user_input_action_combo.addItem(tr("settings.user_action_pause"), "pause")
        self._user_move_threshold_spin = QSpinBox()
        self._user_move_threshold_spin.setRange(10, 500)
        self._user_move_threshold_spin.setValue(40)
        self._user_move_threshold_spin.setSuffix(" px")
        self._user_move_threshold_spin.setToolTip(
            tr("settings.user_threshold_tooltip")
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
        self._is_admin = is_running_as_admin()
        self._uac_lbl = QLabel(tr("settings.privilege_label"))
        self._uac_lbl.setObjectName("mutedLabel")
        self._uac_val_lbl = QLabel(
            tr("settings.privilege_admin")
            if self._is_admin
            else tr("settings.privilege_user")
        )
        self._uac_val_lbl.setToolTip(tr("settings.privilege_tooltip"))
        uac_host.addWidget(self._uac_lbl)
        uac_host.addWidget(self._uac_val_lbl)
        self._restart_admin_btn: QPushButton | None = None
        if not self._is_admin:
            self._restart_admin_btn = QPushButton(tr("settings.restart_admin"))
            self._restart_admin_btn.clicked.connect(self.restart_admin_requested.emit)
            uac_host.addWidget(self._restart_admin_btn)
        sys_layout.addWidget(uac_host)

        env_info = get_runtime_summary()
        env_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        self._mode_title_lbl = QLabel(tr("settings.mode_label"))
        self._mode_title_lbl.setObjectName("mutedLabel")
        self._runtime_mode_lbl = QLabel(env_info["mode_label"])
        self._macros_title_lbl = QLabel(tr("settings.macros_label"))
        self._macros_title_lbl.setObjectName("mutedLabel")
        self._macros_dir_lbl = QLabel(env_info["macros_dir"])
        self._macros_dir_lbl.setObjectName("mutedLabel")
        self._macros_dir_lbl.setToolTip(
            f"{tr('settings.macros_label')} {env_info['macros_dir']}\n{env_info['config_dir']}"
        )
        self._open_macros_btn = QPushButton(tr("common.open_folder"))
        self._open_macros_btn.setObjectName("ghostBtn")
        self._open_macros_btn.clicked.connect(self.open_macros_folder_requested.emit)
        self._guide_btn = QPushButton(tr("settings.quick_guide"))
        self._guide_btn.setObjectName("ghostBtn")
        self._guide_btn.clicked.connect(self.open_onboarding_requested.emit)
        env_host.addWidget(self._mode_title_lbl)
        env_host.addWidget(self._runtime_mode_lbl)
        env_host.addWidget(self._macros_title_lbl)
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

    def reload_themes(self, selected_theme_id: str) -> None:
        self._theme_combo.blockSignals(True)
        self._theme_combo.clear()
        for spec in list_themes(include_custom=True):
            self._theme_combo.addItem(spec.label, spec.id)
        t_idx = self._theme_combo.findData(normalize_theme(selected_theme_id))
        self._theme_combo.setCurrentIndex(t_idx if t_idx >= 0 else 0)
        self._theme_combo.blockSignals(False)

    def load_from_config(self, config: AppConfig) -> None:
        self._hotkeys = HotkeyConfig.from_dict(config.hotkeys.to_dict())
        for fname, btn, _ in self._rows:
            btn.set_binding(getattr(self._hotkeys, fname))
        self._refresh_all_conflict_labels()

        widgets = (
            self._theme_combo,
            self._language_combo,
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

        self.reload_themes(config.theme)
        t_idx = self._theme_combo.findData(config.theme)
        if t_idx >= 0:
            self._theme_combo.setCurrentIndex(t_idx)
        l_idx = self._language_combo.findData(normalize_language(config.language))
        if l_idx >= 0:
            self._language_combo.setCurrentIndex(l_idx)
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
        self.set_profiles(config.profiles, config.active_profile_id)

    def _current_profile_id(self) -> str:
        return str(self._profile_combo.currentData() or DEFAULT_PROFILE_ID)

    def _on_profile_combo_activated(self, index: int) -> None:
        prof_id = str(self._profile_combo.itemData(index) or DEFAULT_PROFILE_ID)
        self._sync_profile_action_buttons(prof_id)
        self.profile_selected.emit(prof_id)

    def _sync_profile_action_buttons(self, active_id: str) -> None:
        is_default = active_id.strip().lower() == DEFAULT_PROFILE_ID
        can_edit = not self._busy
        self._profile_combo.setEnabled(can_edit)
        self._profile_new_current_btn.setEnabled(can_edit)
        self._profile_new_blank_btn.setEnabled(can_edit)
        self._profile_edit_btn.setEnabled(can_edit)
        self._profile_dup_btn.setEnabled(can_edit)
        self._profile_rename_btn.setEnabled(can_edit and not is_default)
        self._profile_del_btn.setEnabled(can_edit and not is_default)

    def set_profiles(self, profiles: list[AppProfile], active_id: str) -> None:
        self._profile_combo.blockSignals(True)
        self._profile_combo.clear()
        sel_idx = 0
        active_low = str(active_id or DEFAULT_PROFILE_ID).strip().lower()
        for idx, prof in enumerate(profiles):
            self._profile_combo.addItem(prof.name, prof.id)
            if prof.id.lower() == active_low:
                sel_idx = idx
        if self._profile_combo.count() > 0:
            self._profile_combo.setCurrentIndex(sel_idx)
        self._profile_combo.blockSignals(False)
        self._sync_profile_action_buttons(self._current_profile_id())

    def get_options(self) -> dict[str, object]:
        return {
            "theme": normalize_theme(self._theme_combo.currentData()),
            "language": normalize_language(self._language_combo.currentData()),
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

    def _on_language_selected(self) -> None:
        lang = normalize_language(self._language_combo.currentData())
        self.language_changed.emit(lang)
        self.options_changed.emit()

    def is_capturing(self) -> bool:
        return any(btn._capturing for _fname, btn, _ in self._rows)

    def retranslate_ui(self) -> None:
        self._look_title.setText(tr("settings.card_appearance"))
        self._theme_lbl.setText(tr("settings.theme_label"))
        self._customize_theme_btn.setText(tr("settings.customize_theme"))
        self._language_lbl.setText(tr("settings.language_label"))
        self._pip_opacity_title_lbl.setText(tr("settings.pip_opacity_label"))
        self._hk_title.setText(tr("settings.card_hotkeys"))
        self._sys_title.setText(tr("settings.card_system"))
        self._countdown_lbl.setText(tr("settings.countdown_label"))
        self._user_move_threshold_spin.setToolTip(
            tr("settings.user_threshold_tooltip")
        )
        self._uac_lbl.setText(tr("settings.privilege_label"))
        self._uac_val_lbl.setText(
            tr("settings.privilege_admin")
            if self._is_admin
            else tr("settings.privilege_user")
        )
        self._uac_val_lbl.setToolTip(tr("settings.privilege_tooltip"))
        if self._restart_admin_btn is not None:
            self._restart_admin_btn.setText(tr("settings.restart_admin"))
        self._mode_title_lbl.setText(tr("settings.mode_label"))
        self._macros_title_lbl.setText(tr("settings.macros_label"))
        for fname, lbl in self._slot_labels.items():
            lbl.setText(get_slot_label(fname))
        self._refresh_all_conflict_labels()
        self._cb_pip_fade.setText(tr("settings.pip_auto_fade"))
        self._cb_pip_fade.setToolTip(tr("settings.pip_auto_fade_tooltip"))
        self._cb_pip_focus.setText(tr("settings.pip_focus_target"))
        self._cb_pip_focus.setToolTip(tr("settings.pip_focus_target_tooltip"))
        self._cb_beep.setText(tr("settings.beep"))
        self._cb_beep.setToolTip(tr("settings.beep_tooltip"))
        self._cb_hud.setText(tr("settings.hud"))
        self._cb_hud.setToolTip(tr("settings.hud_tooltip"))
        self._cb_tray.setText(tr("settings.tray"))
        self._cb_tray.setToolTip(tr("settings.tray_tooltip"))
        self._clear_all_btn.setText(tr("settings.clear_all"))
        self._cb_ignore_self.setText(tr("settings.ignore_self"))
        self._cb_stop_on_user_input.setText(tr("settings.stop_on_user_input"))
        self._cb_stop_on_user_input.setToolTip(
            tr("settings.stop_on_user_input_tooltip")
        )
        cur_ua = self._user_input_action_combo.currentData()
        self._user_input_action_combo.blockSignals(True)
        self._user_input_action_combo.clear()
        self._user_input_action_combo.addItem(tr("settings.user_action_stop"), "stop")
        self._user_input_action_combo.addItem(tr("settings.user_action_pause"), "pause")
        idx = self._user_input_action_combo.findData(cur_ua)
        self._user_input_action_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._user_input_action_combo.blockSignals(False)

        cur_cd = self._countdown_combo.currentData()
        self._countdown_combo.blockSignals(True)
        self._countdown_combo.setItemText(0, tr("settings.countdown_off"))
        idx_cd = self._countdown_combo.findData(cur_cd)
        self._countdown_combo.setCurrentIndex(idx_cd if idx_cd >= 0 else 0)
        self._countdown_combo.blockSignals(False)

        self._open_macros_btn.setText(tr("common.open_folder"))
        self._guide_btn.setText(tr("settings.quick_guide"))
        self._profiles_title.setText(tr("profiles.card_title"))
        self._profile_active_lbl.setText(tr("profiles.active_label"))
        self._profile_new_current_btn.setText(tr("profiles.new_from_current"))
        self._profile_new_blank_btn.setText(tr("profiles.new_btn"))
        self._profile_edit_btn.setText(tr("profiles.edit_btn"))
        self._profile_dup_btn.setText(tr("profiles.duplicate_btn"))
        self._profile_rename_btn.setText(tr("profiles.rename_btn"))
        self._profile_del_btn.setText(tr("profiles.delete_btn"))
        self._cb_check_updates.setText(tr("settings.check_updates_startup"))
        self._check_updates_btn.setText(tr("settings.check_updates_btn"))
        self._update_status_lbl.setText(
            tr("settings.version_label", version=__version__)
        )
        env_info = get_runtime_summary()
        self._runtime_mode_lbl.setText(env_info["mode_label"])
        for _fname, btn, clear_btn in self._rows:
            btn.retranslate_ui()
            clear_btn.setToolTip(tr("settings.hotkey_clear_tooltip"))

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
        self._sync_profile_action_buttons(self._current_profile_id())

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
            other_label = get_slot_label(other_name)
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
