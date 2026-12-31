"""Aba Configurações v2.1: scroll responsivo, PiP opacidade/auto-fade/foco, som e atalhos."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import re
import uuid

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QHideEvent, QKeyEvent, QMouseEvent, QWheelEvent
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
    validate_dynamic_hotkey_binding,
    validate_hotkey_binding,
)
from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.i18n import LANGUAGE_LABELS, VALID_LANGUAGES, normalize_language, tr
from macker.models import (
    DEFAULT_PROFILE_ID,
    AntiAfkConfig,
    AntiAfkMode,
    AppConfig,
    AppProfile,
    DynamicHotkeyBinding,
    DynamicHotkeyTargetKind,
    HotkeyBinding,
    HotkeyConfig,
    HotkeyTriggerKind,
    OverlayConfig,
    SleepTimerAction,
    SleepTimerConfig,
    SleepTimerMode,
    TargetLostAction,
    TargetWindowConfig,
    ThemeMode,
)
from macker.models.config import (
    DEFAULT_DOUBLE_TAP_WINDOW_MS,
    DEFAULT_TARGET_LOST_TIMEOUT_S,
    VALID_ANTI_AFK_MODES,
    VALID_OSD_ANCHORS,
    VALID_PICKER_COLOR_FORMATS,
    VALID_SLEEP_TIMER_ACTIONS,
    VALID_SLEEP_TIMER_MODES,
    VALID_TARGET_LOST_ACTIONS,
    OsdAnchor,
    PickerColorFormat,
    PickerLoupeZoom,
    TargetMode,
)
from macker.native.win32_startup import should_warn_portable_startup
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
        self.setMinimumWidth(140)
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
            self.setText(tr("settings.hotkey_capturing"))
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

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self._capturing and not self._use_hook_capture:
            delta_y = int(event.angleDelta().y())
            if delta_y == 0:
                event.accept()
                return
            trigger_kind: HotkeyTriggerKind = (
                "wheel_up" if delta_y > 0 else "wheel_down"
            )
            mods = event.modifiers()
            binding = HotkeyBinding(
                vk_code=0,
                ctrl=bool(mods & Qt.KeyboardModifier.ControlModifier),
                shift=bool(mods & Qt.KeyboardModifier.ShiftModifier),
                alt=bool(mods & Qt.KeyboardModifier.AltModifier),
                trigger_kind=trigger_kind,
            )
            self.releaseKeyboard()
            self._apply_captured_binding(binding)
            event.accept()
            return
        super().wheelEvent(event)


@dataclass
class _DynamicHotkeyRow:
    """Referências dos widgets de uma linha de atalho dinâmico."""

    row_id: str
    container: QFrame
    enabled_cb: QCheckBox
    kind_combo: StableComboBox
    ref_combo: StableComboBox
    capture_btn: _HotkeyCaptureButton
    double_tap_cb: QCheckBox
    double_tap_ms_spin: QSpinBox
    swallow_cb: QCheckBox
    clear_btn: QPushButton
    remove_btn: QPushButton
    conflict_lbl: QLabel
    label: str = ""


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
    dynamic_hotkeys_changed = Signal(object)  # list[DynamicHotkeyBinding]
    target_lost_settings_changed = Signal(str, int)  # action, timeout_s
    reinstall_hooks_requested = Signal()
    panic_flush_requested = Signal()
    export_diagnostics_requested = Signal()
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
    overlay_config_changed = Signal()
    hud_unlock_toggled = Signal(bool)
    automation_settings_changed = Signal(bool, int, object, object)
    anti_afk_toggle_requested = Signal()
    sleep_timer_toggle_requested = Signal()
    startup_settings_changed = Signal(bool, bool)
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
        self._hotkey_manager = hotkey_manager
        self._use_hook_capture = bool(use_hook_capture and hotkey_manager is not None)
        self._on_capture_state_changed = on_capture_state_changed
        self._busy = False
        self._dyn_macros: list[str] = []
        self._dyn_presets: list[str] = []
        self._dyn_slots: list[tuple[str, str]] = []
        self._dynamic_hk_rows: list[_DynamicHotkeyRow] = []
        self._anti_afk_key_vk_code: int = 0x10
        self._anti_afk_running: bool = False
        self._sleep_timer_active: bool = False
        self._sleep_status_custom_text: str | None = None
        self._last_valid_sleep_clock: str = "02:00"
        self._loading: bool = False
        self._overlay_osd_x: int | None = None
        self._overlay_osd_y: int | None = None
        self._overlay_hud_x: int | None = None
        self._overlay_hud_y: int | None = None
        self._overlay_session_panel_collapsed: bool = True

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

        # --- 1b. Card Overlays & HUD (v3.8.0) ---
        overlay_card = QFrame()
        overlay_card.setObjectName("card")
        overlay_layout = QVBoxLayout(overlay_card)
        overlay_layout.setContentsMargins(14, 12, 14, 12)
        overlay_layout.setSpacing(10)

        self._overlay_title = QLabel(tr("overlay.card_title"))
        self._overlay_title.setObjectName("sectionTitle")
        overlay_layout.addWidget(self._overlay_title)

        self._overlay_subtitle = QLabel(tr("overlay.card_subtitle"))
        self._overlay_subtitle.setObjectName("mutedLabel")
        self._overlay_subtitle.setWordWrap(True)
        overlay_layout.addWidget(self._overlay_subtitle)

        # 4.1 Keystroke & Mouse OSD
        osd_host = FlowContainer(margin=0, h_spacing=12, v_spacing=6)
        self._cb_osd_enabled = QCheckBox(tr("overlay.osd_enabled"))
        self._cb_osd_enabled.toggled.connect(self._on_overlay_control_changed)
        self._cb_osd_show_mouse = QCheckBox(tr("overlay.osd_show_mouse"))
        self._cb_osd_show_mouse.setChecked(True)
        self._cb_osd_show_mouse.toggled.connect(self._on_overlay_control_changed)

        osd_anchor_box = QWidget()
        oa_lay = QHBoxLayout(osd_anchor_box)
        oa_lay.setContentsMargins(0, 0, 0, 0)
        oa_lay.setSpacing(6)
        self._osd_anchor_lbl = QLabel(tr("overlay.osd_anchor"))
        self._osd_anchor_lbl.setObjectName("mutedLabel")
        self._osd_anchor_combo = StableComboBox()
        self._populate_osd_anchor_combo("bottom_left")
        self._osd_anchor_combo.currentIndexChanged.connect(
            self._on_overlay_control_changed
        )
        oa_lay.addWidget(self._osd_anchor_lbl)
        oa_lay.addWidget(self._osd_anchor_combo)

        osd_opacity_box = QWidget()
        oo_lay = QHBoxLayout(osd_opacity_box)
        oo_lay.setContentsMargins(0, 0, 0, 0)
        oo_lay.setSpacing(6)
        self._osd_opacity_lbl = QLabel(tr("overlay.osd_opacity"))
        self._osd_opacity_lbl.setObjectName("mutedLabel")
        self._osd_opacity_spin = QSpinBox()
        self._osd_opacity_spin.setRange(40, 100)
        self._osd_opacity_spin.setValue(88)
        self._osd_opacity_spin.setSuffix(" %")
        self._osd_opacity_spin.setFixedWidth(74)
        self._osd_opacity_spin.valueChanged.connect(self._on_overlay_control_changed)
        oo_lay.addWidget(self._osd_opacity_lbl)
        oo_lay.addWidget(self._osd_opacity_spin)

        osd_fade_box = QWidget()
        of_lay = QHBoxLayout(osd_fade_box)
        of_lay.setContentsMargins(0, 0, 0, 0)
        of_lay.setSpacing(6)
        self._osd_fade_ms_lbl = QLabel(tr("overlay.osd_fade_ms"))
        self._osd_fade_ms_lbl.setObjectName("mutedLabel")
        self._osd_fade_ms_spin = QSpinBox()
        self._osd_fade_ms_spin.setRange(300, 10000)
        self._osd_fade_ms_spin.setSingleStep(100)
        self._osd_fade_ms_spin.setValue(1500)
        self._osd_fade_ms_spin.setSuffix(" ms")
        self._osd_fade_ms_spin.setFixedWidth(92)
        self._osd_fade_ms_spin.valueChanged.connect(self._on_overlay_control_changed)
        of_lay.addWidget(self._osd_fade_ms_lbl)
        of_lay.addWidget(self._osd_fade_ms_spin)

        osd_max_box = QWidget()
        om_lay = QHBoxLayout(osd_max_box)
        om_lay.setContentsMargins(0, 0, 0, 0)
        om_lay.setSpacing(6)
        self._osd_max_items_lbl = QLabel(tr("overlay.osd_max_items"))
        self._osd_max_items_lbl.setObjectName("mutedLabel")
        self._osd_max_items_spin = QSpinBox()
        self._osd_max_items_spin.setRange(1, 12)
        self._osd_max_items_spin.setValue(5)
        self._osd_max_items_spin.setFixedWidth(64)
        self._osd_max_items_spin.valueChanged.connect(self._on_overlay_control_changed)
        om_lay.addWidget(self._osd_max_items_lbl)
        om_lay.addWidget(self._osd_max_items_spin)

        osd_host.addWidget(self._cb_osd_enabled)
        osd_host.addWidget(self._cb_osd_show_mouse)
        osd_host.addWidget(osd_anchor_box)
        osd_host.addWidget(osd_opacity_box)
        osd_host.addWidget(osd_fade_box)
        osd_host.addWidget(osd_max_box)
        overlay_layout.addWidget(osd_host)

        # 4.2 Click Points
        cp_host = FlowContainer(margin=0, h_spacing=12, v_spacing=6)
        self._cb_click_points_enabled = QCheckBox(tr("overlay.click_points_enabled"))
        self._cb_click_points_enabled.toggled.connect(self._on_overlay_control_changed)
        self._cb_click_points_macro = QCheckBox(tr("overlay.click_points_macro"))
        self._cb_click_points_macro.setChecked(True)
        self._cb_click_points_macro.toggled.connect(self._on_overlay_control_changed)
        self._cb_click_points_clicker = QCheckBox(tr("overlay.click_points_clicker"))
        self._cb_click_points_clicker.setChecked(True)
        self._cb_click_points_clicker.toggled.connect(self._on_overlay_control_changed)

        cp_max_box = QWidget()
        cm_lay = QHBoxLayout(cp_max_box)
        cm_lay.setContentsMargins(0, 0, 0, 0)
        cm_lay.setSpacing(6)
        self._click_points_max_lbl = QLabel(tr("overlay.click_points_max_markers"))
        self._click_points_max_lbl.setObjectName("mutedLabel")
        self._click_points_max_spin = QSpinBox()
        self._click_points_max_spin.setRange(10, 500)
        self._click_points_max_spin.setSingleStep(10)
        self._click_points_max_spin.setValue(120)
        self._click_points_max_spin.setFixedWidth(74)
        self._click_points_max_spin.valueChanged.connect(
            self._on_overlay_control_changed
        )
        cm_lay.addWidget(self._click_points_max_lbl)
        cm_lay.addWidget(self._click_points_max_spin)

        cp_host.addWidget(self._cb_click_points_enabled)
        cp_host.addWidget(self._cb_click_points_macro)
        cp_host.addWidget(self._cb_click_points_clicker)
        cp_host.addWidget(cp_max_box)
        overlay_layout.addWidget(cp_host)

        # 4.3 Picker Loupe & 4.4 Target Border
        lp_host = FlowContainer(margin=0, h_spacing=12, v_spacing=6)
        self._cb_picker_loupe_enabled = QCheckBox(tr("overlay.picker_loupe_enabled"))
        self._cb_picker_loupe_enabled.setChecked(True)
        self._cb_picker_loupe_enabled.toggled.connect(self._on_overlay_control_changed)

        lp_zoom_box = QWidget()
        lz_lay = QHBoxLayout(lp_zoom_box)
        lz_lay.setContentsMargins(0, 0, 0, 0)
        lz_lay.setSpacing(6)
        self._picker_loupe_zoom_lbl = QLabel(tr("overlay.picker_loupe_zoom"))
        self._picker_loupe_zoom_lbl.setObjectName("mutedLabel")
        self._picker_loupe_zoom_combo = StableComboBox()
        self._picker_loupe_zoom_combo.addItem("4x", 4)
        self._picker_loupe_zoom_combo.addItem("8x", 8)
        self._picker_loupe_zoom_combo.currentIndexChanged.connect(
            self._on_overlay_control_changed
        )
        lz_lay.addWidget(self._picker_loupe_zoom_lbl)
        lz_lay.addWidget(self._picker_loupe_zoom_combo)

        lp_fmt_box = QWidget()
        lf_lay = QHBoxLayout(lp_fmt_box)
        lf_lay.setContentsMargins(0, 0, 0, 0)
        lf_lay.setSpacing(6)
        self._picker_color_format_lbl = QLabel(tr("overlay.picker_color_format"))
        self._picker_color_format_lbl.setObjectName("mutedLabel")
        self._picker_color_format_combo = StableComboBox()
        self._picker_color_format_combo.addItem("HEX", "hex")
        self._picker_color_format_combo.addItem("RGB", "rgb")
        self._picker_color_format_combo.currentIndexChanged.connect(
            self._on_overlay_control_changed
        )
        lf_lay.addWidget(self._picker_color_format_lbl)
        lf_lay.addWidget(self._picker_color_format_combo)

        self._cb_target_border_enabled = QCheckBox(tr("overlay.target_border_enabled"))
        self._cb_target_border_enabled.toggled.connect(
            self._on_overlay_control_changed
        )

        tb_thick_box = QWidget()
        tt_lay = QHBoxLayout(tb_thick_box)
        tt_lay.setContentsMargins(0, 0, 0, 0)
        tt_lay.setSpacing(6)
        self._target_border_thickness_lbl = QLabel(
            tr("overlay.target_border_thickness")
        )
        self._target_border_thickness_lbl.setObjectName("mutedLabel")
        self._target_border_thickness_spin = QSpinBox()
        self._target_border_thickness_spin.setRange(1, 10)
        self._target_border_thickness_spin.setValue(3)
        self._target_border_thickness_spin.setSuffix(" px")
        self._target_border_thickness_spin.setFixedWidth(70)
        self._target_border_thickness_spin.valueChanged.connect(
            self._on_overlay_control_changed
        )
        tt_lay.addWidget(self._target_border_thickness_lbl)
        tt_lay.addWidget(self._target_border_thickness_spin)

        lp_host.addWidget(self._cb_picker_loupe_enabled)
        lp_host.addWidget(lp_zoom_box)
        lp_host.addWidget(lp_fmt_box)
        lp_host.addWidget(self._cb_target_border_enabled)
        lp_host.addWidget(tb_thick_box)
        overlay_layout.addWidget(lp_host)

        # 4.5 Modular HUD & 4.6 Dry-Run
        hud_dr_host = FlowContainer(margin=0, h_spacing=14, v_spacing=6)
        self._cb_hud_unlocked = QCheckBox(tr("overlay.hud_unlocked"))
        self._cb_hud_unlocked.toggled.connect(self._on_hud_unlocked_toggled)
        self._cb_hud_show_progress = QCheckBox(tr("overlay.hud_show_progress"))
        self._cb_hud_show_progress.setChecked(True)
        self._cb_hud_show_progress.toggled.connect(self._on_overlay_control_changed)
        self._cb_hud_show_eta = QCheckBox(tr("overlay.hud_show_eta"))
        self._cb_hud_show_eta.setChecked(True)
        self._cb_hud_show_eta.toggled.connect(self._on_overlay_control_changed)
        self._cb_hud_show_cps = QCheckBox(tr("overlay.hud_show_cps"))
        self._cb_hud_show_cps.setChecked(True)
        self._cb_hud_show_cps.toggled.connect(self._on_overlay_control_changed)
        self._cb_dry_run_trail = QCheckBox(tr("overlay.dry_run_trail"))
        self._cb_dry_run_trail.setChecked(True)
        self._cb_dry_run_trail.toggled.connect(self._on_overlay_control_changed)
        self._cb_dry_run_ripples = QCheckBox(tr("overlay.dry_run_ripples"))
        self._cb_dry_run_ripples.setChecked(True)
        self._cb_dry_run_ripples.toggled.connect(self._on_overlay_control_changed)

        for cb in (
            self._cb_hud_unlocked,
            self._cb_hud_show_progress,
            self._cb_hud_show_eta,
            self._cb_hud_show_cps,
            self._cb_dry_run_trail,
            self._cb_dry_run_ripples,
        ):
            hud_dr_host.addWidget(cb)
        overlay_layout.addWidget(hud_dr_host)

        root.addWidget(overlay_card)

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
        self._hk_opts: dict[str, tuple[QCheckBox, QSpinBox, QCheckBox]] = {}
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

            dt_cb = QCheckBox(tr("settings.hotkey_double_tap"))
            dt_cb.setToolTip(tr("settings.hotkey_double_tap_tooltip"))
            dt_spin = QSpinBox()
            dt_spin.setRange(100, 1000)
            dt_spin.setSingleStep(50)
            dt_spin.setValue(DEFAULT_DOUBLE_TAP_WINDOW_MS)
            dt_spin.setSuffix(" ms")
            dt_spin.setFixedWidth(74)
            dt_spin.setToolTip(tr("settings.hotkey_double_tap_ms_tooltip"))
            dt_spin.setEnabled(False)

            sw_cb = QCheckBox(tr("settings.hotkey_swallow"))
            if field_name == "emergency_stop":
                sw_cb.setChecked(False)
                sw_cb.setEnabled(False)
                sw_cb.setToolTip(tr("settings.hotkey_swallow_emergency_tooltip"))
            else:
                sw_cb.setToolTip(tr("settings.hotkey_swallow_tooltip"))

            dt_cb.toggled.connect(
                lambda _checked, fname=field_name: self._on_hotkey_opt_changed(fname)
            )
            dt_spin.valueChanged.connect(
                lambda _val, fname=field_name: self._on_hotkey_opt_changed(fname)
            )
            sw_cb.toggled.connect(
                lambda _checked, fname=field_name: self._on_hotkey_opt_changed(fname)
            )
            self._hk_opts[field_name] = (dt_cb, dt_spin, sw_cb)

            cell_lay = QVBoxLayout()
            cell_lay.setContentsMargins(0, 0, 0, 0)
            cell_lay.setSpacing(3)
            row_box = QHBoxLayout()
            row_box.setSpacing(6)
            row_box.addWidget(btn, 1)
            row_box.addWidget(clear_btn)
            cell_lay.addLayout(row_box)

            opts_host = FlowContainer(margin=0, h_spacing=8, v_spacing=4)
            opts_host.addWidget(dt_cb)
            opts_host.addWidget(dt_spin)
            opts_host.addWidget(sw_cb)
            cell_lay.addWidget(opts_host)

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

        # --- 2a. Card Atalhos Dinâmicos ---
        dyn_card = QFrame()
        dyn_card.setObjectName("card")
        dyn_layout = QVBoxLayout(dyn_card)
        dyn_layout.setContentsMargins(14, 12, 14, 12)
        dyn_layout.setSpacing(8)

        dyn_header = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        self._dyn_hk_title = QLabel(tr("settings.card_dynamic_hotkeys"))
        self._dyn_hk_title.setObjectName("sectionTitle")
        self._add_dyn_hk_btn = QPushButton(tr("settings.dyn_hk_add"))
        self._add_dyn_hk_btn.setObjectName("ghostBtn")
        self._add_dyn_hk_btn.clicked.connect(self._on_add_dynamic_hotkey)
        dyn_header.addWidget(self._dyn_hk_title)
        dyn_header.addWidget(self._add_dyn_hk_btn)
        dyn_layout.addWidget(dyn_header)

        self._dyn_empty_lbl = QLabel(tr("settings.dyn_hk_empty"))
        self._dyn_empty_lbl.setObjectName("mutedLabel")
        self._dyn_empty_lbl.setWordWrap(True)
        dyn_layout.addWidget(self._dyn_empty_lbl)

        self._dyn_rows_layout = QVBoxLayout()
        self._dyn_rows_layout.setContentsMargins(0, 0, 0, 0)
        self._dyn_rows_layout.setSpacing(6)
        dyn_layout.addLayout(self._dyn_rows_layout)

        root.addWidget(dyn_card)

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

        # --- 2c. Card Automação e Inicialização (v3.6.0) ---
        auto_card = QFrame()
        auto_card.setObjectName("card")
        auto_layout = QVBoxLayout(auto_card)
        auto_layout.setContentsMargins(14, 12, 14, 12)
        auto_layout.setSpacing(10)

        self._auto_title = QLabel(tr("settings.card_automation"))
        self._auto_title.setObjectName("sectionTitle")
        auto_layout.addWidget(self._auto_title)

        # 5.1 Auto-Switch Profiles
        prof_watch_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        self._cb_auto_profile = QCheckBox(tr("profile_watch.auto_switch"))
        self._cb_auto_profile.setToolTip(tr("profile_watch.auto_switch_tooltip"))
        self._cb_auto_profile.toggled.connect(self._on_automation_control_changed)
        prof_poll_box = QWidget()
        pp_lay = QHBoxLayout(prof_poll_box)
        pp_lay.setContentsMargins(0, 0, 0, 0)
        pp_lay.setSpacing(6)
        self._profile_poll_lbl = QLabel(tr("profile_watch.poll_label"))
        self._profile_poll_lbl.setObjectName("mutedLabel")
        self._profile_poll_spin = QSpinBox()
        self._profile_poll_spin.setRange(150, 5000)
        self._profile_poll_spin.setSingleStep(50)
        self._profile_poll_spin.setValue(500)
        self._profile_poll_spin.setSuffix(" ms")
        self._profile_poll_spin.setFixedWidth(90)
        self._profile_poll_spin.setToolTip(tr("profile_watch.poll_tooltip"))
        self._profile_poll_spin.setEnabled(False)
        self._profile_poll_spin.valueChanged.connect(self._on_automation_control_changed)
        pp_lay.addWidget(self._profile_poll_lbl)
        pp_lay.addWidget(self._profile_poll_spin)
        prof_watch_host.addWidget(self._cb_auto_profile)
        prof_watch_host.addWidget(prof_poll_box)
        auto_layout.addWidget(prof_watch_host)

        # 5.2 Anti-AFK
        afk_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        self._cb_anti_afk = QCheckBox(tr("anti_afk.enable"))
        self._cb_anti_afk.toggled.connect(self._on_automation_control_changed)

        afk_mode_box = QWidget()
        am_lay = QHBoxLayout(afk_mode_box)
        am_lay.setContentsMargins(0, 0, 0, 0)
        am_lay.setSpacing(6)
        self._anti_afk_mode_lbl = QLabel(tr("anti_afk.mode_label"))
        self._anti_afk_mode_lbl.setObjectName("mutedLabel")
        self._anti_afk_mode_combo = StableComboBox()
        self._anti_afk_mode_combo.addItem(tr("anti_afk.mode_jiggle"), "mouse_jiggle")
        self._anti_afk_mode_combo.addItem(tr("anti_afk.mode_key"), "key_tap")
        self._anti_afk_mode_combo.addItem(tr("anti_afk.mode_scroll"), "scroll")
        self._anti_afk_mode_combo.currentIndexChanged.connect(
            self._on_automation_control_changed
        )
        am_lay.addWidget(self._anti_afk_mode_lbl)
        am_lay.addWidget(self._anti_afk_mode_combo)

        afk_int_box = QWidget()
        ai_lay = QHBoxLayout(afk_int_box)
        ai_lay.setContentsMargins(0, 0, 0, 0)
        ai_lay.setSpacing(6)
        self._anti_afk_interval_lbl = QLabel(tr("anti_afk.interval_label"))
        self._anti_afk_interval_lbl.setObjectName("mutedLabel")
        self._anti_afk_interval_spin = QSpinBox()
        self._anti_afk_interval_spin.setRange(10, 3600)
        self._anti_afk_interval_spin.setValue(60)
        self._anti_afk_interval_spin.setSuffix(" s")
        self._anti_afk_interval_spin.setFixedWidth(78)
        self._anti_afk_interval_spin.valueChanged.connect(
            self._on_automation_control_changed
        )
        ai_lay.addWidget(self._anti_afk_interval_lbl)
        ai_lay.addWidget(self._anti_afk_interval_spin)

        afk_jit_box = QWidget()
        aj_lay = QHBoxLayout(afk_jit_box)
        aj_lay.setContentsMargins(0, 0, 0, 0)
        aj_lay.setSpacing(6)
        self._anti_afk_jitter_lbl = QLabel(tr("anti_afk.jitter_label"))
        self._anti_afk_jitter_lbl.setObjectName("mutedLabel")
        self._anti_afk_jitter_spin = QSpinBox()
        self._anti_afk_jitter_spin.setRange(0, 300)
        self._anti_afk_jitter_spin.setValue(10)
        self._anti_afk_jitter_spin.setSuffix(" s")
        self._anti_afk_jitter_spin.setFixedWidth(72)
        self._anti_afk_jitter_spin.valueChanged.connect(
            self._on_automation_control_changed
        )
        aj_lay.addWidget(self._anti_afk_jitter_lbl)
        aj_lay.addWidget(self._anti_afk_jitter_spin)

        afk_jig_box = QWidget()
        ag_lay = QHBoxLayout(afk_jig_box)
        ag_lay.setContentsMargins(0, 0, 0, 0)
        ag_lay.setSpacing(6)
        self._anti_afk_jiggle_lbl = QLabel(tr("anti_afk.jiggle_label"))
        self._anti_afk_jiggle_lbl.setObjectName("mutedLabel")
        self._anti_afk_jiggle_spin = QSpinBox()
        self._anti_afk_jiggle_spin.setRange(1, 16)
        self._anti_afk_jiggle_spin.setValue(2)
        self._anti_afk_jiggle_spin.setSuffix(" px")
        self._anti_afk_jiggle_spin.setFixedWidth(68)
        self._anti_afk_jiggle_spin.valueChanged.connect(
            self._on_automation_control_changed
        )
        ag_lay.addWidget(self._anti_afk_jiggle_lbl)
        ag_lay.addWidget(self._anti_afk_jiggle_spin)

        self._cb_anti_afk_focus_only = QCheckBox(tr("anti_afk.focus_only"))
        self._cb_anti_afk_focus_only.setChecked(True)
        self._cb_anti_afk_focus_only.toggled.connect(
            self._on_automation_control_changed
        )

        self._anti_afk_btn = QPushButton(tr("anti_afk.start"))
        self._anti_afk_btn.setObjectName("ghostBtn")
        self._anti_afk_btn.clicked.connect(self.anti_afk_toggle_requested.emit)

        self._anti_afk_status_lbl = QLabel(tr("anti_afk.status_stopped"))
        self._anti_afk_status_lbl.setStyleSheet("font-size: 11px; font-weight: 600;")

        afk_host.addWidget(self._cb_anti_afk)
        afk_host.addWidget(afk_mode_box)
        afk_host.addWidget(afk_int_box)
        afk_host.addWidget(afk_jit_box)
        afk_host.addWidget(afk_jig_box)
        afk_host.addWidget(self._cb_anti_afk_focus_only)
        afk_host.addWidget(self._anti_afk_btn)
        afk_host.addWidget(self._anti_afk_status_lbl)
        auto_layout.addWidget(afk_host)

        # 5.3 Sleep Timer & Idle
        sleep_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        sleep_mode_box = QWidget()
        sm_lay = QHBoxLayout(sleep_mode_box)
        sm_lay.setContentsMargins(0, 0, 0, 0)
        sm_lay.setSpacing(6)
        self._sleep_mode_lbl = QLabel(tr("sleep_timer.mode_label"))
        self._sleep_mode_lbl.setObjectName("mutedLabel")
        self._sleep_mode_combo = StableComboBox()
        self._sleep_mode_combo.addItem(tr("sleep_timer.mode_off"), "off")
        self._sleep_mode_combo.addItem(tr("sleep_timer.mode_duration"), "duration")
        self._sleep_mode_combo.addItem(tr("sleep_timer.mode_clock"), "clock_time")
        self._sleep_mode_combo.currentIndexChanged.connect(
            self._on_automation_control_changed
        )
        sm_lay.addWidget(self._sleep_mode_lbl)
        sm_lay.addWidget(self._sleep_mode_combo)

        sleep_dur_box = QWidget()
        sd_lay = QHBoxLayout(sleep_dur_box)
        sd_lay.setContentsMargins(0, 0, 0, 0)
        sd_lay.setSpacing(6)
        self._sleep_duration_lbl = QLabel(tr("sleep_timer.duration_label"))
        self._sleep_duration_lbl.setObjectName("mutedLabel")
        self._sleep_duration_spin = QSpinBox()
        self._sleep_duration_spin.setRange(1, 1440)
        self._sleep_duration_spin.setValue(60)
        self._sleep_duration_spin.setSuffix(" min")
        self._sleep_duration_spin.setFixedWidth(86)
        self._sleep_duration_spin.setEnabled(False)
        self._sleep_duration_spin.valueChanged.connect(
            self._on_automation_control_changed
        )
        sd_lay.addWidget(self._sleep_duration_lbl)
        sd_lay.addWidget(self._sleep_duration_spin)

        sleep_clk_box = QWidget()
        sc_lay = QHBoxLayout(sleep_clk_box)
        sc_lay.setContentsMargins(0, 0, 0, 0)
        sc_lay.setSpacing(6)
        self._sleep_clock_lbl = QLabel(tr("sleep_timer.clock_label"))
        self._sleep_clock_lbl.setObjectName("mutedLabel")
        self._sleep_clock_edit = QLineEdit("02:00")
        self._sleep_clock_edit.setPlaceholderText("HH:MM")
        self._sleep_clock_edit.setMaxLength(5)
        self._sleep_clock_edit.setFixedWidth(68)
        self._sleep_clock_edit.setToolTip(tr("sleep_timer.clock_tooltip"))
        self._sleep_clock_edit.setEnabled(False)
        self._sleep_clock_edit.textChanged.connect(self._on_sleep_clock_text_changed)
        sc_lay.addWidget(self._sleep_clock_lbl)
        sc_lay.addWidget(self._sleep_clock_edit)

        self._cb_sleep_idle = QCheckBox(tr("sleep_timer.idle_enable"))
        self._cb_sleep_idle.toggled.connect(self._on_automation_control_changed)

        sleep_idle_box = QWidget()
        si_lay = QHBoxLayout(sleep_idle_box)
        si_lay.setContentsMargins(0, 0, 0, 0)
        si_lay.setSpacing(6)
        self._sleep_idle_s_lbl = QLabel(tr("sleep_timer.idle_seconds_label"))
        self._sleep_idle_s_lbl.setObjectName("mutedLabel")
        self._sleep_idle_s_spin = QSpinBox()
        self._sleep_idle_s_spin.setRange(10, 86_400)
        self._sleep_idle_s_spin.setValue(300)
        self._sleep_idle_s_spin.setSuffix(" s")
        self._sleep_idle_s_spin.setFixedWidth(92)
        self._sleep_idle_s_spin.setEnabled(False)
        self._sleep_idle_s_spin.valueChanged.connect(
            self._on_automation_control_changed
        )
        si_lay.addWidget(self._sleep_idle_s_lbl)
        si_lay.addWidget(self._sleep_idle_s_spin)

        sleep_act_box = QWidget()
        sa_lay = QHBoxLayout(sleep_act_box)
        sa_lay.setContentsMargins(0, 0, 0, 0)
        sa_lay.setSpacing(6)
        self._sleep_action_lbl = QLabel(tr("sleep_timer.action_label"))
        self._sleep_action_lbl.setObjectName("mutedLabel")
        self._sleep_action_combo = StableComboBox()
        self._sleep_action_combo.addItem(tr("sleep_timer.action_stop_all"), "stop_all")
        self._sleep_action_combo.addItem(
            tr("sleep_timer.action_pause_all"), "pause_all"
        )
        self._sleep_action_combo.currentIndexChanged.connect(
            self._on_automation_control_changed
        )
        sa_lay.addWidget(self._sleep_action_lbl)
        sa_lay.addWidget(self._sleep_action_combo)

        self._sleep_timer_btn = QPushButton(tr("sleep_timer.start"))
        self._sleep_timer_btn.setObjectName("ghostBtn")
        self._sleep_timer_btn.clicked.connect(self.sleep_timer_toggle_requested.emit)

        self._sleep_status_lbl = QLabel(tr("sleep_timer.status_inactive"))
        self._sleep_status_lbl.setObjectName("mutedLabel")

        sleep_host.addWidget(sleep_mode_box)
        sleep_host.addWidget(sleep_dur_box)
        sleep_host.addWidget(sleep_clk_box)
        sleep_host.addWidget(self._cb_sleep_idle)
        sleep_host.addWidget(sleep_idle_box)
        sleep_host.addWidget(sleep_act_box)
        sleep_host.addWidget(self._sleep_timer_btn)
        sleep_host.addWidget(self._sleep_status_lbl)
        auto_layout.addWidget(sleep_host)

        # 6.1 Windows Startup
        startup_host = FlowContainer(margin=0, h_spacing=12, v_spacing=6)
        self._cb_start_windows = QCheckBox(tr("startup.enable"))
        self._cb_start_windows.setToolTip(tr("startup.enable_tooltip"))
        self._cb_start_windows.toggled.connect(self._on_startup_control_changed)
        self._cb_start_minimized = QCheckBox(tr("startup.minimized"))
        self._cb_start_minimized.setToolTip(tr("startup.minimized_tooltip"))
        self._cb_start_minimized.setEnabled(False)
        self._cb_start_minimized.toggled.connect(self._on_startup_control_changed)
        startup_host.addWidget(self._cb_start_windows)
        startup_host.addWidget(self._cb_start_minimized)
        auto_layout.addWidget(startup_host)

        self._startup_portable_warn_lbl = QLabel(tr("startup.portable_warning"))
        self._startup_portable_warn_lbl.setWordWrap(True)
        self._startup_portable_warn_lbl.setStyleSheet("font-size: 11px; font-weight: 600;")
        self._startup_portable_warn_lbl.setVisible(should_warn_portable_startup())
        auto_layout.addWidget(self._startup_portable_warn_lbl)

        root.addWidget(auto_card)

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

        target_lost_host = FlowContainer(margin=0, h_spacing=10, v_spacing=6)
        self._target_lost_lbl = QLabel(tr("settings.target_lost_label"))
        self._target_lost_lbl.setObjectName("mutedLabel")
        self._target_lost_action_combo = StableComboBox()
        self._target_lost_action_combo.setToolTip(tr("settings.target_lost_tooltip"))
        self._target_lost_action_combo.addItem(tr("settings.target_lost_pause"), "pause")
        self._target_lost_action_combo.addItem(tr("settings.target_lost_stop"), "stop")
        self._target_lost_action_combo.addItem(tr("settings.target_lost_alert"), "alert")
        self._target_lost_timeout_lbl = QLabel(tr("settings.target_lost_timeout_label"))
        self._target_lost_timeout_lbl.setObjectName("mutedLabel")
        self._target_lost_timeout_spin = QSpinBox()
        self._target_lost_timeout_spin.setRange(0, 300)
        self._target_lost_timeout_spin.setValue(DEFAULT_TARGET_LOST_TIMEOUT_S)
        self._target_lost_timeout_spin.setSuffix(" s")
        self._target_lost_timeout_spin.setSpecialValueText(
            tr("settings.target_lost_no_timeout")
        )
        self._target_lost_timeout_spin.setToolTip(tr("settings.target_lost_tooltip"))
        self._target_lost_action_combo.currentIndexChanged.connect(
            self._on_target_lost_changed
        )
        self._target_lost_timeout_spin.valueChanged.connect(
            self._on_target_lost_changed
        )
        target_lost_host.addWidget(self._target_lost_lbl)
        target_lost_host.addWidget(self._target_lost_action_combo)
        target_lost_host.addWidget(self._target_lost_timeout_lbl)
        target_lost_host.addWidget(self._target_lost_timeout_spin)
        sys_layout.addWidget(target_lost_host)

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

        # --- 4. Card Diagnóstico e Integridade ---
        diag_card = QFrame()
        diag_card.setObjectName("card")
        diag_layout = QVBoxLayout(diag_card)
        diag_layout.setContentsMargins(14, 12, 14, 12)
        diag_layout.setSpacing(10)

        self._diag_title = QLabel(tr("settings.card_diagnostics"))
        self._diag_title.setObjectName("sectionTitle")
        diag_layout.addWidget(self._diag_title)

        diag_status_host = FlowContainer(margin=0, h_spacing=14, v_spacing=6)
        hook_box = QWidget()
        hb_lay = QHBoxLayout(hook_box)
        hb_lay.setContentsMargins(0, 0, 0, 0)
        hb_lay.setSpacing(6)
        self._diag_hook_title_lbl = QLabel(tr("settings.diag_hook_label"))
        self._diag_hook_title_lbl.setObjectName("mutedLabel")
        self._diag_hook_val_lbl = QLabel(tr("settings.diag_hook_unknown"))
        hb_lay.addWidget(self._diag_hook_title_lbl)
        hb_lay.addWidget(self._diag_hook_val_lbl)

        uipi_box = QWidget()
        ub_lay = QHBoxLayout(uipi_box)
        ub_lay.setContentsMargins(0, 0, 0, 0)
        ub_lay.setSpacing(6)
        self._diag_uipi_title_lbl = QLabel(tr("settings.diag_uipi_label"))
        self._diag_uipi_title_lbl.setObjectName("mutedLabel")
        self._diag_uipi_val_lbl = QLabel(tr("settings.diag_uipi_default"))
        ub_lay.addWidget(self._diag_uipi_title_lbl)
        ub_lay.addWidget(self._diag_uipi_val_lbl)

        diag_status_host.addWidget(hook_box)
        diag_status_host.addWidget(uipi_box)
        diag_layout.addWidget(diag_status_host)

        diag_actions_host = FlowContainer(margin=0, h_spacing=8, v_spacing=6)
        self._reinstall_hooks_btn = QPushButton(tr("settings.diag_reinstall_hooks"))
        self._reinstall_hooks_btn.setObjectName("ghostBtn")
        self._reinstall_hooks_btn.clicked.connect(self.reinstall_hooks_requested.emit)

        self._panic_flush_btn = QPushButton(tr("settings.diag_panic_flush"))
        self._panic_flush_btn.setObjectName("ghostBtn")
        self._panic_flush_btn.clicked.connect(self.panic_flush_requested.emit)

        self._export_diag_btn = QPushButton(tr("settings.diag_export_zip"))
        self._export_diag_btn.setObjectName("ghostBtn")
        self._export_diag_btn.clicked.connect(self.export_diagnostics_requested.emit)

        diag_actions_host.addWidget(self._reinstall_hooks_btn)
        diag_actions_host.addWidget(self._panic_flush_btn)
        diag_actions_host.addWidget(self._export_diag_btn)
        diag_layout.addWidget(diag_actions_host)

        root.addWidget(diag_card)
        root.addStretch(1)

        self.apply_theme(theme)

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        t = get_tokens(theme)
        for _fname, _btn, clear_btn in self._rows:
            clear_btn.setIcon(make_icon("clear", t["text_muted"], 13))
        for row in self._dynamic_hk_rows:
            row.container.setStyleSheet(
                f"QFrame#dynHotkeyRow {{ border: 1px solid {t['border']}; border-radius: 6px; }}"
            )
            row.clear_btn.setIcon(make_icon("clear", t["text_muted"], 13))
            row.remove_btn.setIcon(make_icon("trash", t["danger"], 13))
        self._apply_automation_status_styles()
        self._refresh_all_conflict_labels()

    def reload_themes(self, selected_theme_id: str) -> None:
        self._theme_combo.blockSignals(True)
        self._theme_combo.clear()
        for spec in list_themes(include_custom=True):
            self._theme_combo.addItem(spec.label, spec.id)
        t_idx = self._theme_combo.findData(normalize_theme(selected_theme_id))
        self._theme_combo.setCurrentIndex(t_idx if t_idx >= 0 else 0)
        self._theme_combo.blockSignals(False)

    def load_from_config(self, config: AppConfig) -> None:
        self._loading = True
        try:
            self._hotkeys = HotkeyConfig.from_dict(config.hotkeys.to_dict())
            for fname, btn, _ in self._rows:
                binding = getattr(self._hotkeys, fname)
                btn.set_binding(binding)
                self._sync_hk_opts_from_binding(fname, binding)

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
            self.load_overlay_config(config.overlays)
            self.set_target_lost_config(
                config.target_window.on_target_lost_action,
                config.target_window.target_lost_timeout_s,
            )
            self.set_automation_config(
                config.auto_switch_profile_on_focus,
                config.profile_switch_poll_ms,
                config.anti_afk,
                config.sleep_timer,
            )
            self.set_startup_config(
                config.start_with_windows,
                config.start_minimized,
            )
            self.set_dynamic_hotkeys(config.dynamic_hotkeys)
            self._refresh_all_conflict_labels()
            self.set_profiles(config.profiles, config.active_profile_id)
        finally:
            self._loading = False

    def _populate_osd_anchor_combo(self, selected: str) -> None:
        self._osd_anchor_combo.blockSignals(True)
        self._osd_anchor_combo.clear()
        self._osd_anchor_combo.addItem(tr("overlay.anchor_bottom_left"), "bottom_left")
        self._osd_anchor_combo.addItem(tr("overlay.anchor_bottom_right"), "bottom_right")
        self._osd_anchor_combo.addItem(tr("overlay.anchor_top_left"), "top_left")
        self._osd_anchor_combo.addItem(tr("overlay.anchor_top_right"), "top_right")
        self._osd_anchor_combo.addItem(tr("overlay.anchor_custom"), "custom")
        idx = self._osd_anchor_combo.findData(selected)
        self._osd_anchor_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._osd_anchor_combo.blockSignals(False)

    def _sync_overlay_enabled_states(self) -> None:
        editable = not self._busy
        osd_on = self._cb_osd_enabled.isChecked()
        self._cb_osd_enabled.setEnabled(editable)
        self._cb_osd_show_mouse.setEnabled(editable and osd_on)
        self._osd_anchor_combo.setEnabled(editable and osd_on)
        self._osd_opacity_spin.setEnabled(editable and osd_on)
        self._osd_fade_ms_spin.setEnabled(editable and osd_on)
        self._osd_max_items_spin.setEnabled(editable and osd_on)

        cp_on = self._cb_click_points_enabled.isChecked()
        self._cb_click_points_enabled.setEnabled(editable)
        self._cb_click_points_macro.setEnabled(editable and cp_on)
        self._cb_click_points_clicker.setEnabled(editable and cp_on)
        self._click_points_max_spin.setEnabled(editable and cp_on)

        loupe_on = self._cb_picker_loupe_enabled.isChecked()
        self._cb_picker_loupe_enabled.setEnabled(editable)
        self._picker_loupe_zoom_combo.setEnabled(editable and loupe_on)
        self._picker_color_format_combo.setEnabled(editable and loupe_on)

        border_on = self._cb_target_border_enabled.isChecked()
        self._cb_target_border_enabled.setEnabled(editable)
        self._target_border_thickness_spin.setEnabled(editable and border_on)

        self._cb_hud_unlocked.setEnabled(editable)
        self._cb_hud_show_progress.setEnabled(editable)
        self._cb_hud_show_eta.setEnabled(editable)
        self._cb_hud_show_cps.setEnabled(editable)
        self._cb_dry_run_trail.setEnabled(editable)
        self._cb_dry_run_ripples.setEnabled(editable)

    def _on_overlay_control_changed(self) -> None:
        self._sync_overlay_enabled_states()
        if not self._loading:
            self.overlay_config_changed.emit()

    def _on_hud_unlocked_toggled(self, checked: bool) -> None:
        if not self._loading:
            self.hud_unlock_toggled.emit(bool(checked))
            self.overlay_config_changed.emit()

    def load_overlay_config(self, cfg: OverlayConfig) -> None:
        prev_loading = self._loading
        self._loading = True
        widgets = (
            self._cb_osd_enabled,
            self._cb_osd_show_mouse,
            self._osd_anchor_combo,
            self._osd_opacity_spin,
            self._osd_fade_ms_spin,
            self._osd_max_items_spin,
            self._cb_click_points_enabled,
            self._cb_click_points_macro,
            self._cb_click_points_clicker,
            self._click_points_max_spin,
            self._cb_picker_loupe_enabled,
            self._picker_loupe_zoom_combo,
            self._picker_color_format_combo,
            self._cb_target_border_enabled,
            self._target_border_thickness_spin,
            self._cb_hud_unlocked,
            self._cb_hud_show_progress,
            self._cb_hud_show_eta,
            self._cb_hud_show_cps,
            self._cb_dry_run_trail,
            self._cb_dry_run_ripples,
        )
        try:
            for w in widgets:
                w.blockSignals(True)

            self._overlay_osd_x = cfg.keystroke_osd_x
            self._overlay_osd_y = cfg.keystroke_osd_y
            self._overlay_hud_x = cfg.hud_x
            self._overlay_hud_y = cfg.hud_y
            self._overlay_session_panel_collapsed = bool(cfg.session_panel_collapsed)

            self._cb_osd_enabled.setChecked(bool(cfg.keystroke_osd_enabled))
            self._cb_osd_show_mouse.setChecked(bool(cfg.keystroke_osd_show_mouse))
            a_idx = self._osd_anchor_combo.findData(cfg.keystroke_osd_anchor)
            self._osd_anchor_combo.setCurrentIndex(a_idx if a_idx >= 0 else 0)
            self._osd_opacity_spin.setValue(int(cfg.keystroke_osd_opacity))
            self._osd_fade_ms_spin.setValue(int(cfg.keystroke_osd_fade_ms))
            self._osd_max_items_spin.setValue(int(cfg.keystroke_osd_max_items))

            self._cb_click_points_enabled.setChecked(
                bool(cfg.click_points_overlay_enabled)
            )
            self._cb_click_points_macro.setChecked(bool(cfg.click_points_show_macro))
            self._cb_click_points_clicker.setChecked(
                bool(cfg.click_points_show_autoclicker)
            )
            self._click_points_max_spin.setValue(int(cfg.click_points_max_macro_markers))

            self._cb_picker_loupe_enabled.setChecked(bool(cfg.picker_loupe_enabled))
            z_idx = self._picker_loupe_zoom_combo.findData(int(cfg.picker_loupe_zoom))
            self._picker_loupe_zoom_combo.setCurrentIndex(z_idx if z_idx >= 0 else 0)
            f_idx = self._picker_color_format_combo.findData(cfg.picker_color_format)
            self._picker_color_format_combo.setCurrentIndex(f_idx if f_idx >= 0 else 0)

            self._cb_target_border_enabled.setChecked(bool(cfg.target_border_enabled))
            self._target_border_thickness_spin.setValue(
                int(cfg.target_border_thickness_px)
            )

            self._cb_hud_unlocked.setChecked(bool(cfg.hud_unlocked))
            self._cb_hud_show_progress.setChecked(bool(cfg.hud_show_progress))
            self._cb_hud_show_eta.setChecked(bool(cfg.hud_show_eta))
            self._cb_hud_show_cps.setChecked(bool(cfg.hud_show_cps))
            self._cb_dry_run_trail.setChecked(bool(cfg.dry_run_show_trail))
            self._cb_dry_run_ripples.setChecked(bool(cfg.dry_run_show_ripples))
        finally:
            for w in widgets:
                w.blockSignals(False)
            self._sync_overlay_enabled_states()
            self._loading = prev_loading

    def collect_overlay_config(self) -> OverlayConfig:
        raw_anchor = str(self._osd_anchor_combo.currentData() or "bottom_left")
        anchor: OsdAnchor = (
            raw_anchor if raw_anchor in VALID_OSD_ANCHORS else "bottom_left"  # type: ignore[assignment]
        )
        raw_zoom = self._picker_loupe_zoom_combo.currentData()
        zoom: PickerLoupeZoom = 8 if int(raw_zoom or 4) == 8 else 4
        raw_fmt = str(self._picker_color_format_combo.currentData() or "hex")
        color_fmt: PickerColorFormat = (
            raw_fmt if raw_fmt in VALID_PICKER_COLOR_FORMATS else "hex"  # type: ignore[assignment]
        )
        return OverlayConfig(
            keystroke_osd_enabled=self._cb_osd_enabled.isChecked(),
            keystroke_osd_show_mouse=self._cb_osd_show_mouse.isChecked(),
            keystroke_osd_anchor=anchor,
            keystroke_osd_x=self._overlay_osd_x,
            keystroke_osd_y=self._overlay_osd_y,
            keystroke_osd_opacity=int(self._osd_opacity_spin.value()),
            keystroke_osd_fade_ms=int(self._osd_fade_ms_spin.value()),
            keystroke_osd_max_items=int(self._osd_max_items_spin.value()),
            click_points_overlay_enabled=self._cb_click_points_enabled.isChecked(),
            click_points_show_macro=self._cb_click_points_macro.isChecked(),
            click_points_show_autoclicker=self._cb_click_points_clicker.isChecked(),
            click_points_max_macro_markers=int(self._click_points_max_spin.value()),
            picker_loupe_enabled=self._cb_picker_loupe_enabled.isChecked(),
            picker_loupe_zoom=zoom,
            picker_color_format=color_fmt,
            target_border_enabled=self._cb_target_border_enabled.isChecked(),
            target_border_thickness_px=int(self._target_border_thickness_spin.value()),
            hud_unlocked=self._cb_hud_unlocked.isChecked(),
            hud_x=self._overlay_hud_x,
            hud_y=self._overlay_hud_y,
            hud_show_progress=self._cb_hud_show_progress.isChecked(),
            hud_show_eta=self._cb_hud_show_eta.isChecked(),
            hud_show_cps=self._cb_hud_show_cps.isChecked(),
            dry_run_show_trail=self._cb_dry_run_trail.isChecked(),
            dry_run_show_ripples=self._cb_dry_run_ripples.isChecked(),
            session_panel_collapsed=self._overlay_session_panel_collapsed,
        )

    def set_hud_unlocked_ui(self, unlocked: bool) -> None:
        self._cb_hud_unlocked.blockSignals(True)
        self._cb_hud_unlocked.setChecked(bool(unlocked))
        self._cb_hud_unlocked.blockSignals(False)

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

    def set_target_lost_config(self, action: str, timeout_s: int) -> None:
        norm_action: TargetLostAction = (
            action if action in VALID_TARGET_LOST_ACTIONS else "pause"  # type: ignore[assignment]
        )
        clamped_timeout = max(0, min(300, int(timeout_s)))
        self._target_lost_action_combo.blockSignals(True)
        self._target_lost_timeout_spin.blockSignals(True)
        idx = self._target_lost_action_combo.findData(norm_action)
        self._target_lost_action_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._target_lost_timeout_spin.setValue(clamped_timeout)
        self._target_lost_timeout_spin.setEnabled(
            not self._busy and norm_action == "pause"
        )
        self._target_lost_action_combo.blockSignals(False)
        self._target_lost_timeout_spin.blockSignals(False)

    def set_diagnostics_status(self, *, hook_text: str, uipi_text: str) -> None:
        self._diag_hook_val_lbl.setText(hook_text)
        self._diag_uipi_val_lbl.setText(uipi_text)

    def _apply_automation_status_styles(self) -> None:
        t = get_tokens(self._theme)
        afk_color = t["success"] if self._anti_afk_running else t["text_muted"]
        self._anti_afk_status_lbl.setStyleSheet(
            f"color: {afk_color}; font-size: 11px; font-weight: 600;"
        )
        sleep_color = t["warning"] if self._sleep_timer_active else t["text_muted"]
        self._sleep_status_lbl.setStyleSheet(
            f"color: {sleep_color}; font-size: 11px;"
        )
        self._startup_portable_warn_lbl.setStyleSheet(
            f"color: {t['warning']}; font-size: 11px; font-weight: 600;"
        )

    def _sync_automation_enabled_states(self) -> None:
        editable = not self._busy
        self._cb_auto_profile.setEnabled(editable)
        self._profile_poll_spin.setEnabled(
            editable and self._cb_auto_profile.isChecked()
        )
        self._cb_anti_afk.setEnabled(editable)
        self._anti_afk_mode_combo.setEnabled(editable)
        self._anti_afk_interval_spin.setEnabled(editable)
        self._anti_afk_jitter_spin.setEnabled(editable)
        afk_mode = str(self._anti_afk_mode_combo.currentData() or "mouse_jiggle")
        self._anti_afk_jiggle_spin.setEnabled(editable and afk_mode == "mouse_jiggle")
        self._cb_anti_afk_focus_only.setEnabled(editable)
        # Keep quick toggle buttons enabled even when busy so users can stop them.
        self._anti_afk_btn.setEnabled(True)

        self._sleep_mode_combo.setEnabled(editable)
        sleep_mode = str(self._sleep_mode_combo.currentData() or "off")
        self._sleep_duration_spin.setEnabled(editable and sleep_mode == "duration")
        self._sleep_clock_edit.setEnabled(editable and sleep_mode == "clock_time")
        self._cb_sleep_idle.setEnabled(editable)
        self._sleep_idle_s_spin.setEnabled(editable and self._cb_sleep_idle.isChecked())
        self._sleep_action_combo.setEnabled(editable)
        self._sleep_timer_btn.setEnabled(True)

        self._cb_start_windows.setEnabled(editable)
        self._cb_start_minimized.setEnabled(
            editable and self._cb_start_windows.isChecked()
        )

    def _build_anti_afk_config(self) -> AntiAfkConfig:
        raw_mode = str(self._anti_afk_mode_combo.currentData() or "mouse_jiggle")
        mode: AntiAfkMode = (
            raw_mode if raw_mode in VALID_ANTI_AFK_MODES else "mouse_jiggle"  # type: ignore[assignment]
        )
        return AntiAfkConfig(
            enabled=self._cb_anti_afk.isChecked(),
            mode=mode,
            interval_s=int(self._anti_afk_interval_spin.value()),
            jitter_s=int(self._anti_afk_jitter_spin.value()),
            jiggle_px=int(self._anti_afk_jiggle_spin.value()),
            key_vk_code=self._anti_afk_key_vk_code,
            only_when_target_focused=self._cb_anti_afk_focus_only.isChecked(),
        )

    def _build_sleep_timer_config(self) -> SleepTimerConfig:
        raw_mode = str(self._sleep_mode_combo.currentData() or "off")
        mode: SleepTimerMode = (
            raw_mode if raw_mode in VALID_SLEEP_TIMER_MODES else "off"  # type: ignore[assignment]
        )
        raw_action = str(self._sleep_action_combo.currentData() or "stop_all")
        action: SleepTimerAction = (
            raw_action if raw_action in VALID_SLEEP_TIMER_ACTIONS else "stop_all"  # type: ignore[assignment]
        )
        raw_clock = self._sleep_clock_edit.text().strip()
        stop_at = (
            raw_clock
            if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", raw_clock)
            else self._last_valid_sleep_clock
        )
        return SleepTimerConfig(
            mode=mode,
            duration_min=int(self._sleep_duration_spin.value()),
            stop_at_hhmm=stop_at,
            idle_trigger_enabled=self._cb_sleep_idle.isChecked(),
            idle_trigger_s=int(self._sleep_idle_s_spin.value()),
            action=action,
        )

    def _emit_automation_settings(self) -> None:
        self.automation_settings_changed.emit(
            self._cb_auto_profile.isChecked(),
            int(self._profile_poll_spin.value()),
            self._build_anti_afk_config(),
            self._build_sleep_timer_config(),
        )

    def _on_automation_control_changed(self) -> None:
        self._sync_automation_enabled_states()
        self._emit_automation_settings()

    def _on_sleep_clock_text_changed(self, text: str) -> None:
        cleaned = text.strip()
        if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", cleaned):
            self._last_valid_sleep_clock = cleaned
            self._emit_automation_settings()

    def _on_startup_control_changed(self) -> None:
        self._sync_automation_enabled_states()
        self.startup_settings_changed.emit(
            self._cb_start_windows.isChecked(),
            self._cb_start_minimized.isChecked(),
        )

    def set_automation_config(
        self,
        auto_switch: bool,
        poll_ms: int,
        anti_afk: AntiAfkConfig,
        sleep_timer: SleepTimerConfig,
    ) -> None:
        widgets = (
            self._cb_auto_profile,
            self._profile_poll_spin,
            self._cb_anti_afk,
            self._anti_afk_mode_combo,
            self._anti_afk_interval_spin,
            self._anti_afk_jitter_spin,
            self._anti_afk_jiggle_spin,
            self._cb_anti_afk_focus_only,
            self._sleep_mode_combo,
            self._sleep_duration_spin,
            self._sleep_clock_edit,
            self._cb_sleep_idle,
            self._sleep_idle_s_spin,
            self._sleep_action_combo,
        )
        for w in widgets:
            w.blockSignals(True)

        self._cb_auto_profile.setChecked(bool(auto_switch))
        self._profile_poll_spin.setValue(max(150, min(5000, int(poll_ms))))

        self._anti_afk_key_vk_code = int(anti_afk.key_vk_code)
        self._cb_anti_afk.setChecked(bool(anti_afk.enabled))
        am_idx = self._anti_afk_mode_combo.findData(anti_afk.mode)
        self._anti_afk_mode_combo.setCurrentIndex(am_idx if am_idx >= 0 else 0)
        self._anti_afk_interval_spin.setValue(
            max(10, min(3600, int(anti_afk.interval_s)))
        )
        self._anti_afk_jitter_spin.setValue(max(0, min(300, int(anti_afk.jitter_s))))
        self._anti_afk_jiggle_spin.setValue(max(1, min(16, int(anti_afk.jiggle_px))))
        self._cb_anti_afk_focus_only.setChecked(bool(anti_afk.only_when_target_focused))

        sm_idx = self._sleep_mode_combo.findData(sleep_timer.mode)
        self._sleep_mode_combo.setCurrentIndex(sm_idx if sm_idx >= 0 else 0)
        self._sleep_duration_spin.setValue(
            max(1, min(1440, int(sleep_timer.duration_min)))
        )
        self._last_valid_sleep_clock = sleep_timer.stop_at_hhmm
        self._sleep_clock_edit.setText(sleep_timer.stop_at_hhmm)
        self._cb_sleep_idle.setChecked(bool(sleep_timer.idle_trigger_enabled))
        self._sleep_idle_s_spin.setValue(
            max(10, min(86_400, int(sleep_timer.idle_trigger_s)))
        )
        sa_idx = self._sleep_action_combo.findData(sleep_timer.action)
        self._sleep_action_combo.setCurrentIndex(sa_idx if sa_idx >= 0 else 0)

        for w in widgets:
            w.blockSignals(False)
        self._sync_automation_enabled_states()

    def set_startup_config(
        self, start_with_windows: bool, start_minimized: bool
    ) -> None:
        self._cb_start_windows.blockSignals(True)
        self._cb_start_minimized.blockSignals(True)
        self._cb_start_windows.setChecked(bool(start_with_windows))
        self._cb_start_minimized.setChecked(bool(start_minimized))
        self._cb_start_windows.blockSignals(False)
        self._cb_start_minimized.blockSignals(False)
        self._sync_automation_enabled_states()

    def set_anti_afk_running(self, running: bool) -> None:
        self._anti_afk_running = bool(running)
        if self._anti_afk_running:
            self._anti_afk_btn.setText(tr("anti_afk.stop"))
            self._anti_afk_status_lbl.setText(tr("anti_afk.status_running"))
        else:
            self._anti_afk_btn.setText(tr("anti_afk.start"))
            self._anti_afk_status_lbl.setText(tr("anti_afk.status_stopped"))
        self._apply_automation_status_styles()

    def set_sleep_timer_status(self, text: str, *, active: bool = False) -> None:
        self._sleep_timer_active = bool(active)
        self._sleep_status_custom_text = text if text else None
        self._sleep_timer_btn.setText(
            tr("sleep_timer.cancel") if self._sleep_timer_active else tr("sleep_timer.start")
        )
        self._sleep_status_lbl.setText(
            text if text else tr("sleep_timer.status_inactive")
        )
        self._apply_automation_status_styles()

    def set_dynamic_hotkey_targets(
        self,
        *,
        macros: list[str],
        presets: list[str],
        slots: list[tuple[str, str]],
    ) -> None:
        self._dyn_macros = list(macros)
        self._dyn_presets = list(presets)
        self._dyn_slots = list(slots)
        for row in self._dynamic_hk_rows:
            cur_kind = self._get_row_target_kind(row)
            cur_ref = self._get_row_target_ref(row)
            self._populate_ref_combo(row, cur_kind, cur_ref)

    def set_dynamic_hotkeys(self, bindings: list[DynamicHotkeyBinding]) -> None:
        self._clear_dynamic_rows_widgets()
        for entry in bindings:
            row = self._create_dynamic_row(
                row_id=entry.id,
                enabled=entry.enabled,
                target_kind=entry.target_kind,
                target_ref=entry.target_ref,
                binding=HotkeyBinding.from_dict(entry.binding.to_dict()),
                label=entry.label,
            )
            self._dynamic_hk_rows.append(row)
            self._dyn_rows_layout.addWidget(row.container)
        self._update_dynamic_empty_state()
        self.apply_theme(self._theme)
        self.set_operations_busy(self._busy)

    def get_dynamic_hotkeys(self) -> list[DynamicHotkeyBinding]:
        result: list[DynamicHotkeyBinding] = []
        for row in self._dynamic_hk_rows:
            binding = self._build_dynamic_row_binding(row)
            target_ref = self._get_row_target_ref(row)
            if binding is None or not target_ref:
                continue
            try:
                result.append(
                    DynamicHotkeyBinding(
                        id=row.row_id,
                        target_kind=self._get_row_target_kind(row),
                        target_ref=target_ref,
                        binding=binding,
                        enabled=row.enabled_cb.isChecked(),
                        label=row.label,
                    )
                )
            except ValueError:
                continue
        return result

    def _on_target_lost_changed(self) -> None:
        raw_action = str(self._target_lost_action_combo.currentData() or "pause")
        action: TargetLostAction = (
            raw_action if raw_action in VALID_TARGET_LOST_ACTIONS else "pause"  # type: ignore[assignment]
        )
        timeout_s = max(0, min(300, int(self._target_lost_timeout_spin.value())))
        self._target_lost_timeout_spin.setEnabled(
            not self._busy and action == "pause"
        )
        self.target_lost_settings_changed.emit(action, timeout_s)

    def _all_capture_buttons(self) -> list[_HotkeyCaptureButton]:
        buttons = [btn for _fname, btn, _ in self._rows]
        buttons.extend(row.capture_btn for row in self._dynamic_hk_rows)
        return buttons

    def _sync_hk_opts_from_binding(
        self, field_name: str, binding: HotkeyBinding | None
    ) -> None:
        dt_cb, dt_spin, sw_cb = self._hk_opts[field_name]
        for w in (dt_cb, dt_spin, sw_cb):
            w.blockSignals(True)
        if binding is None:
            dt_cb.setChecked(False)
            dt_spin.setValue(DEFAULT_DOUBLE_TAP_WINDOW_MS)
            sw_cb.setChecked(False)
        else:
            dt_cb.setChecked(bool(binding.double_tap))
            dt_spin.setValue(int(binding.double_tap_window_ms))
            sw_cb.setChecked(False if field_name == "emergency_stop" else bool(binding.swallow))
        dt_spin.setEnabled(not self._busy and dt_cb.isChecked())
        sw_cb.setEnabled(not self._busy and field_name != "emergency_stop")
        for w in (dt_cb, dt_spin, sw_cb):
            w.blockSignals(False)

    def _apply_opts_to_binding(
        self, field_name: str, binding: HotkeyBinding
    ) -> HotkeyBinding:
        dt_cb, dt_spin, sw_cb = self._hk_opts[field_name]
        swallow = False if field_name == "emergency_stop" else sw_cb.isChecked()
        return HotkeyBinding(
            vk_code=0 if binding.is_wheel_trigger else binding.vk_code,
            ctrl=binding.ctrl,
            shift=binding.shift,
            alt=binding.alt,
            trigger_kind=binding.trigger_kind,
            double_tap=dt_cb.isChecked(),
            double_tap_window_ms=int(dt_spin.value()),
            swallow=swallow,
        )

    def _on_hotkey_opt_changed(self, field_name: str) -> None:
        dt_cb, dt_spin, _sw_cb = self._hk_opts[field_name]
        dt_spin.setEnabled(not self._busy and dt_cb.isChecked())
        current = getattr(self._hotkeys, field_name)
        if current is None:
            return
        updated = self._apply_opts_to_binding(field_name, current)
        setattr(self._hotkeys, field_name, updated)
        for row_name, row_btn, _ in self._rows:
            if row_name == field_name:
                row_btn.set_binding(updated)
                break
        self._refresh_all_conflict_labels()
        self.hotkeys_changed.emit(HotkeyConfig.from_dict(self._hotkeys.to_dict()))

    def _clear_dynamic_rows_widgets(self) -> None:
        for row in self._dynamic_hk_rows:
            if row.capture_btn._capturing or row.capture_btn.isChecked():
                row.capture_btn._set_capturing(False)
            self._dyn_rows_layout.removeWidget(row.container)
            row.container.deleteLater()
        self._dynamic_hk_rows.clear()

    def _update_dynamic_empty_state(self) -> None:
        self._dyn_empty_lbl.setVisible(len(self._dynamic_hk_rows) == 0)

    def _get_row_target_kind(self, row: _DynamicHotkeyRow) -> DynamicHotkeyTargetKind:
        raw = str(row.kind_combo.currentData() or "macro")
        if raw in ("macro", "autoclicker_preset", "keyholder_slot"):
            return raw  # type: ignore[return-value]
        return "macro"

    def _get_row_target_ref(self, row: _DynamicHotkeyRow) -> str:
        idx = row.ref_combo.currentIndex()
        text = row.ref_combo.currentText().strip()
        if idx >= 0 and row.ref_combo.itemText(idx) == text:
            data = row.ref_combo.itemData(idx)
            if isinstance(data, str) and data.strip():
                return data.strip()
        return text

    def _populate_ref_combo(
        self,
        row: _DynamicHotkeyRow,
        target_kind: DynamicHotkeyTargetKind,
        current_ref: str,
    ) -> None:
        combo = row.ref_combo
        combo.blockSignals(True)
        combo.clear()
        if target_kind == "macro":
            for name in self._dyn_macros:
                combo.addItem(name, name)
        elif target_kind == "autoclicker_preset":
            for name in self._dyn_presets:
                combo.addItem(name, name)
        else:
            for slot_id, slot_label in self._dyn_slots:
                display = slot_label.strip() or slot_id
                combo.addItem(display, slot_id)

        matched_idx = combo.findData(current_ref) if current_ref else -1
        if matched_idx >= 0:
            combo.setCurrentIndex(matched_idx)
        else:
            combo.setCurrentText(current_ref)
        line_edit = combo.lineEdit()
        if line_edit is not None:
            line_edit.setPlaceholderText(tr("settings.dyn_hk_target_placeholder"))
        combo.blockSignals(False)

    def _build_dynamic_row_binding(
        self, row: _DynamicHotkeyRow
    ) -> HotkeyBinding | None:
        raw = row.capture_btn.binding
        if raw is None:
            return None
        return HotkeyBinding(
            vk_code=0 if raw.is_wheel_trigger else raw.vk_code,
            ctrl=raw.ctrl,
            shift=raw.shift,
            alt=raw.alt,
            trigger_kind=raw.trigger_kind,
            double_tap=row.double_tap_cb.isChecked(),
            double_tap_window_ms=int(row.double_tap_ms_spin.value()),
            swallow=row.swallow_cb.isChecked(),
        )

    def _create_dynamic_row(
        self,
        *,
        row_id: str,
        enabled: bool,
        target_kind: DynamicHotkeyTargetKind,
        target_ref: str,
        binding: HotkeyBinding | None,
        label: str = "",
    ) -> _DynamicHotkeyRow:
        container = QFrame()
        container.setObjectName("dynHotkeyRow")
        outer = QVBoxLayout(container)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(4)

        top_host = FlowContainer(margin=0, h_spacing=6, v_spacing=4)
        enabled_cb = QCheckBox()
        enabled_cb.setChecked(bool(enabled))
        enabled_cb.setToolTip(tr("settings.dyn_hk_enabled_tooltip"))

        kind_combo = StableComboBox()
        kind_combo.addItem(tr("settings.dyn_hk_kind_macro"), "macro")
        kind_combo.addItem(tr("settings.dyn_hk_kind_preset"), "autoclicker_preset")
        kind_combo.addItem(tr("settings.dyn_hk_kind_slot"), "keyholder_slot")
        k_idx = kind_combo.findData(target_kind)
        kind_combo.setCurrentIndex(k_idx if k_idx >= 0 else 0)
        kind_combo.setMinimumWidth(110)

        ref_combo = StableComboBox()
        ref_combo.setEditable(True)
        ref_combo.setMinimumWidth(120)
        ref_combo.setMaximumWidth(220)
        ref_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )

        top_host.addWidget(enabled_cb)
        top_host.addWidget(kind_combo)
        top_host.addWidget(ref_combo)
        outer.addWidget(top_host)

        ctrl_host = FlowContainer(margin=0, h_spacing=6, v_spacing=4)
        capture_btn = _HotkeyCaptureButton(
            binding,
            hotkey_manager=self._hotkey_manager,
            use_hook_capture=self._use_hook_capture,
            on_before_start_capture=self.cancel_active_captures,
        )
        capture_btn.setToolTip(tr("settings.hotkey_tooltip"))
        capture_btn.setMinimumWidth(125)
        capture_btn.setMaximumWidth(210)

        dt_cb = QCheckBox(tr("settings.hotkey_double_tap"))
        dt_cb.setToolTip(tr("settings.hotkey_double_tap_tooltip"))
        dt_cb.setChecked(bool(binding.double_tap) if binding is not None else False)

        dt_spin = QSpinBox()
        dt_spin.setRange(100, 1000)
        dt_spin.setSingleStep(50)
        dt_spin.setValue(
            int(binding.double_tap_window_ms)
            if binding is not None
            else DEFAULT_DOUBLE_TAP_WINDOW_MS
        )
        dt_spin.setSuffix(" ms")
        dt_spin.setFixedWidth(74)
        dt_spin.setToolTip(tr("settings.hotkey_double_tap_ms_tooltip"))
        dt_spin.setEnabled(dt_cb.isChecked())

        sw_cb = QCheckBox(tr("settings.hotkey_swallow"))
        sw_cb.setToolTip(tr("settings.hotkey_swallow_tooltip"))
        sw_cb.setChecked(bool(binding.swallow) if binding is not None else False)

        t = get_tokens(self._theme)
        clear_btn = QPushButton()
        clear_btn.setObjectName("iconToolBtn")
        clear_btn.setIconSize(QSize(13, 13))
        clear_btn.setFixedWidth(28)
        clear_btn.setIcon(make_icon("clear", t["text_muted"], 13))
        clear_btn.setToolTip(tr("settings.hotkey_clear_tooltip"))

        remove_btn = QPushButton()
        remove_btn.setObjectName("iconToolBtn")
        remove_btn.setIconSize(QSize(13, 13))
        remove_btn.setFixedWidth(28)
        remove_btn.setIcon(make_icon("trash", t["danger"], 13))
        remove_btn.setToolTip(tr("settings.dyn_hk_remove_tooltip"))

        ctrl_host.addWidget(capture_btn)
        ctrl_host.addWidget(dt_cb)
        ctrl_host.addWidget(dt_spin)
        ctrl_host.addWidget(sw_cb)
        ctrl_host.addWidget(clear_btn)
        ctrl_host.addWidget(remove_btn)
        outer.addWidget(ctrl_host)

        conflict_lbl = QLabel("")
        conflict_lbl.setWordWrap(True)
        conflict_lbl.setStyleSheet("font-size: 11px;")
        conflict_lbl.setVisible(False)
        outer.addWidget(conflict_lbl)

        row = _DynamicHotkeyRow(
            row_id=row_id,
            container=container,
            enabled_cb=enabled_cb,
            kind_combo=kind_combo,
            ref_combo=ref_combo,
            capture_btn=capture_btn,
            double_tap_cb=dt_cb,
            double_tap_ms_spin=dt_spin,
            swallow_cb=sw_cb,
            clear_btn=clear_btn,
            remove_btn=remove_btn,
            conflict_lbl=conflict_lbl,
            label=label,
        )
        self._populate_ref_combo(row, target_kind, target_ref)

        enabled_cb.toggled.connect(lambda _c, r=row: self._on_dynamic_row_changed(r))
        kind_combo.currentIndexChanged.connect(
            lambda _i, r=row: self._on_dynamic_kind_changed(r)
        )
        ref_combo.currentTextChanged.connect(
            lambda _t, r=row: self._on_dynamic_row_changed(r)
        )
        dt_cb.toggled.connect(lambda _c, r=row: self._on_dynamic_opt_changed(r))
        dt_spin.valueChanged.connect(lambda _v, r=row: self._on_dynamic_opt_changed(r))
        sw_cb.toggled.connect(lambda _c, r=row: self._on_dynamic_opt_changed(r))
        capture_btn.binding_captured.connect(
            lambda b, r=row: self._on_dynamic_binding_captured(r, b)
        )
        capture_btn.capture_toggled.connect(
            lambda active, bt=capture_btn: self._on_btn_capture_toggled(bt, active)
        )
        clear_btn.clicked.connect(lambda _=False, r=row: self._clear_dynamic_row(r))
        remove_btn.clicked.connect(lambda _=False, r=row: self._remove_dynamic_row(r))
        return row

    def _on_add_dynamic_hotkey(self) -> None:
        default_ref = self._dyn_macros[0] if self._dyn_macros else ""
        row = self._create_dynamic_row(
            row_id=f"dhk_{uuid.uuid4().hex[:8]}",
            enabled=True,
            target_kind="macro",
            target_ref=default_ref,
            binding=None,
        )
        self._dynamic_hk_rows.append(row)
        self._dyn_rows_layout.addWidget(row.container)
        self._update_dynamic_empty_state()
        self.apply_theme(self._theme)
        self.set_operations_busy(self._busy)

    def _on_dynamic_kind_changed(self, row: _DynamicHotkeyRow) -> None:
        kind = self._get_row_target_kind(row)
        self._populate_ref_combo(row, kind, "")
        self._refresh_all_conflict_labels()
        self.dynamic_hotkeys_changed.emit(self.get_dynamic_hotkeys())

    def _on_dynamic_opt_changed(self, row: _DynamicHotkeyRow) -> None:
        row.double_tap_ms_spin.setEnabled(
            not self._busy and row.double_tap_cb.isChecked()
        )
        updated = self._build_dynamic_row_binding(row)
        if updated is not None:
            row.capture_btn.set_binding(updated)
        self._refresh_all_conflict_labels()
        self.dynamic_hotkeys_changed.emit(self.get_dynamic_hotkeys())

    def _on_dynamic_binding_captured(
        self, row: _DynamicHotkeyRow, binding: HotkeyBinding
    ) -> None:
        merged = HotkeyBinding(
            vk_code=0 if binding.is_wheel_trigger else binding.vk_code,
            ctrl=binding.ctrl,
            shift=binding.shift,
            alt=binding.alt,
            trigger_kind=binding.trigger_kind,
            double_tap=row.double_tap_cb.isChecked(),
            double_tap_window_ms=int(row.double_tap_ms_spin.value()),
            swallow=row.swallow_cb.isChecked(),
        )
        row.capture_btn.set_binding(merged)
        self._refresh_all_conflict_labels()
        self.dynamic_hotkeys_changed.emit(self.get_dynamic_hotkeys())

    def _on_dynamic_row_changed(self, row: _DynamicHotkeyRow) -> None:
        _ = row
        self._refresh_all_conflict_labels()
        self.dynamic_hotkeys_changed.emit(self.get_dynamic_hotkeys())

    def _clear_dynamic_row(self, row: _DynamicHotkeyRow) -> None:
        row.capture_btn.set_binding(None)
        self._refresh_all_conflict_labels()
        self.dynamic_hotkeys_changed.emit(self.get_dynamic_hotkeys())

    def _remove_dynamic_row(self, row: _DynamicHotkeyRow) -> None:
        if row.capture_btn._capturing or row.capture_btn.isChecked():
            row.capture_btn._set_capturing(False)
        if row in self._dynamic_hk_rows:
            self._dynamic_hk_rows.remove(row)
        self._dyn_rows_layout.removeWidget(row.container)
        row.container.deleteLater()
        self._update_dynamic_empty_state()
        self._refresh_all_conflict_labels()
        self.dynamic_hotkeys_changed.emit(self.get_dynamic_hotkeys())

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
        return any(btn._capturing for btn in self._all_capture_buttons())

    def retranslate_ui(self) -> None:
        self._look_title.setText(tr("settings.card_appearance"))
        self._theme_lbl.setText(tr("settings.theme_label"))
        self._customize_theme_btn.setText(tr("settings.customize_theme"))
        self._language_lbl.setText(tr("settings.language_label"))
        self._pip_opacity_title_lbl.setText(tr("settings.pip_opacity_label"))
        self._hk_title.setText(tr("settings.card_hotkeys"))
        self._dyn_hk_title.setText(tr("settings.card_dynamic_hotkeys"))
        self._add_dyn_hk_btn.setText(tr("settings.dyn_hk_add"))
        self._dyn_empty_lbl.setText(tr("settings.dyn_hk_empty"))
        self._sys_title.setText(tr("settings.card_system"))
        self._countdown_lbl.setText(tr("settings.countdown_label"))
        self._user_move_threshold_spin.setToolTip(
            tr("settings.user_threshold_tooltip")
        )
        self._target_lost_lbl.setText(tr("settings.target_lost_label"))
        self._target_lost_timeout_lbl.setText(tr("settings.target_lost_timeout_label"))
        self._target_lost_action_combo.setToolTip(tr("settings.target_lost_tooltip"))
        self._target_lost_timeout_spin.setToolTip(tr("settings.target_lost_tooltip"))
        self._target_lost_timeout_spin.setSpecialValueText(
            tr("settings.target_lost_no_timeout")
        )
        cur_tl = self._target_lost_action_combo.currentData()
        self._target_lost_action_combo.blockSignals(True)
        self._target_lost_action_combo.clear()
        self._target_lost_action_combo.addItem(tr("settings.target_lost_pause"), "pause")
        self._target_lost_action_combo.addItem(tr("settings.target_lost_stop"), "stop")
        self._target_lost_action_combo.addItem(tr("settings.target_lost_alert"), "alert")
        tl_idx = self._target_lost_action_combo.findData(cur_tl)
        self._target_lost_action_combo.setCurrentIndex(tl_idx if tl_idx >= 0 else 0)
        self._target_lost_action_combo.blockSignals(False)

        self._diag_title.setText(tr("settings.card_diagnostics"))
        self._diag_hook_title_lbl.setText(tr("settings.diag_hook_label"))
        self._diag_uipi_title_lbl.setText(tr("settings.diag_uipi_label"))
        self._reinstall_hooks_btn.setText(tr("settings.diag_reinstall_hooks"))
        self._panic_flush_btn.setText(tr("settings.diag_panic_flush"))
        self._export_diag_btn.setText(tr("settings.diag_export_zip"))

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
        for fname, (dt_cb, dt_spin, sw_cb) in self._hk_opts.items():
            dt_cb.setText(tr("settings.hotkey_double_tap"))
            dt_cb.setToolTip(tr("settings.hotkey_double_tap_tooltip"))
            dt_spin.setToolTip(tr("settings.hotkey_double_tap_ms_tooltip"))
            sw_cb.setText(tr("settings.hotkey_swallow"))
            sw_cb.setToolTip(
                tr("settings.hotkey_swallow_emergency_tooltip")
                if fname == "emergency_stop"
                else tr("settings.hotkey_swallow_tooltip")
            )
        for row in self._dynamic_hk_rows:
            row.enabled_cb.setToolTip(tr("settings.dyn_hk_enabled_tooltip"))
            cur_kind = self._get_row_target_kind(row)
            row.kind_combo.blockSignals(True)
            row.kind_combo.clear()
            row.kind_combo.addItem(tr("settings.dyn_hk_kind_macro"), "macro")
            row.kind_combo.addItem(tr("settings.dyn_hk_kind_preset"), "autoclicker_preset")
            row.kind_combo.addItem(tr("settings.dyn_hk_kind_slot"), "keyholder_slot")
            k_idx = row.kind_combo.findData(cur_kind)
            row.kind_combo.setCurrentIndex(k_idx if k_idx >= 0 else 0)
            row.kind_combo.blockSignals(False)
            line_edit = row.ref_combo.lineEdit()
            if line_edit is not None:
                line_edit.setPlaceholderText(tr("settings.dyn_hk_target_placeholder"))
            row.capture_btn.retranslate_ui()
            row.double_tap_cb.setText(tr("settings.hotkey_double_tap"))
            row.double_tap_cb.setToolTip(tr("settings.hotkey_double_tap_tooltip"))
            row.double_tap_ms_spin.setToolTip(tr("settings.hotkey_double_tap_ms_tooltip"))
            row.swallow_cb.setText(tr("settings.hotkey_swallow"))
            row.swallow_cb.setToolTip(tr("settings.hotkey_swallow_tooltip"))
            row.clear_btn.setToolTip(tr("settings.hotkey_clear_tooltip"))
            row.remove_btn.setToolTip(tr("settings.dyn_hk_remove_tooltip"))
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

        self._overlay_title.setText(tr("overlay.card_title"))
        self._overlay_subtitle.setText(tr("overlay.card_subtitle"))
        self._cb_osd_enabled.setText(tr("overlay.osd_enabled"))
        self._cb_osd_show_mouse.setText(tr("overlay.osd_show_mouse"))
        self._osd_anchor_lbl.setText(tr("overlay.osd_anchor"))
        cur_anchor = str(self._osd_anchor_combo.currentData() or "bottom_left")
        self._populate_osd_anchor_combo(cur_anchor)
        self._osd_opacity_lbl.setText(tr("overlay.osd_opacity"))
        self._osd_fade_ms_lbl.setText(tr("overlay.osd_fade_ms"))
        self._osd_max_items_lbl.setText(tr("overlay.osd_max_items"))
        self._cb_click_points_enabled.setText(tr("overlay.click_points_enabled"))
        self._cb_click_points_macro.setText(tr("overlay.click_points_macro"))
        self._cb_click_points_clicker.setText(tr("overlay.click_points_clicker"))
        self._click_points_max_lbl.setText(tr("overlay.click_points_max_markers"))
        self._cb_picker_loupe_enabled.setText(tr("overlay.picker_loupe_enabled"))
        self._picker_loupe_zoom_lbl.setText(tr("overlay.picker_loupe_zoom"))
        self._picker_color_format_lbl.setText(tr("overlay.picker_color_format"))
        self._cb_target_border_enabled.setText(tr("overlay.target_border_enabled"))
        self._target_border_thickness_lbl.setText(
            tr("overlay.target_border_thickness")
        )
        self._cb_hud_unlocked.setText(tr("overlay.hud_unlocked"))
        self._cb_hud_show_progress.setText(tr("overlay.hud_show_progress"))
        self._cb_hud_show_eta.setText(tr("overlay.hud_show_eta"))
        self._cb_hud_show_cps.setText(tr("overlay.hud_show_cps"))
        self._cb_dry_run_trail.setText(tr("overlay.dry_run_trail"))
        self._cb_dry_run_ripples.setText(tr("overlay.dry_run_ripples"))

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

        self._auto_title.setText(tr("settings.card_automation"))
        self._cb_auto_profile.setText(tr("profile_watch.auto_switch"))
        self._cb_auto_profile.setToolTip(tr("profile_watch.auto_switch_tooltip"))
        self._profile_poll_lbl.setText(tr("profile_watch.poll_label"))
        self._profile_poll_spin.setToolTip(tr("profile_watch.poll_tooltip"))

        self._cb_anti_afk.setText(tr("anti_afk.enable"))
        self._anti_afk_mode_lbl.setText(tr("anti_afk.mode_label"))
        cur_am = self._anti_afk_mode_combo.currentData()
        self._anti_afk_mode_combo.blockSignals(True)
        self._anti_afk_mode_combo.clear()
        self._anti_afk_mode_combo.addItem(tr("anti_afk.mode_jiggle"), "mouse_jiggle")
        self._anti_afk_mode_combo.addItem(tr("anti_afk.mode_key"), "key_tap")
        self._anti_afk_mode_combo.addItem(tr("anti_afk.mode_scroll"), "scroll")
        am_idx = self._anti_afk_mode_combo.findData(cur_am)
        self._anti_afk_mode_combo.setCurrentIndex(am_idx if am_idx >= 0 else 0)
        self._anti_afk_mode_combo.blockSignals(False)
        self._anti_afk_interval_lbl.setText(tr("anti_afk.interval_label"))
        self._anti_afk_jitter_lbl.setText(tr("anti_afk.jitter_label"))
        self._anti_afk_jiggle_lbl.setText(tr("anti_afk.jiggle_label"))
        self._cb_anti_afk_focus_only.setText(tr("anti_afk.focus_only"))
        self.set_anti_afk_running(self._anti_afk_running)

        self._sleep_mode_lbl.setText(tr("sleep_timer.mode_label"))
        cur_sm = self._sleep_mode_combo.currentData()
        self._sleep_mode_combo.blockSignals(True)
        self._sleep_mode_combo.clear()
        self._sleep_mode_combo.addItem(tr("sleep_timer.mode_off"), "off")
        self._sleep_mode_combo.addItem(tr("sleep_timer.mode_duration"), "duration")
        self._sleep_mode_combo.addItem(tr("sleep_timer.mode_clock"), "clock_time")
        sm_idx = self._sleep_mode_combo.findData(cur_sm)
        self._sleep_mode_combo.setCurrentIndex(sm_idx if sm_idx >= 0 else 0)
        self._sleep_mode_combo.blockSignals(False)
        self._sleep_duration_lbl.setText(tr("sleep_timer.duration_label"))
        self._sleep_clock_lbl.setText(tr("sleep_timer.clock_label"))
        self._sleep_clock_edit.setToolTip(tr("sleep_timer.clock_tooltip"))
        self._cb_sleep_idle.setText(tr("sleep_timer.idle_enable"))
        self._sleep_idle_s_lbl.setText(tr("sleep_timer.idle_seconds_label"))
        self._sleep_action_lbl.setText(tr("sleep_timer.action_label"))
        cur_sa = self._sleep_action_combo.currentData()
        self._sleep_action_combo.blockSignals(True)
        self._sleep_action_combo.clear()
        self._sleep_action_combo.addItem(tr("sleep_timer.action_stop_all"), "stop_all")
        self._sleep_action_combo.addItem(
            tr("sleep_timer.action_pause_all"), "pause_all"
        )
        sa_idx = self._sleep_action_combo.findData(cur_sa)
        self._sleep_action_combo.setCurrentIndex(sa_idx if sa_idx >= 0 else 0)
        self._sleep_action_combo.blockSignals(False)
        self._sleep_timer_btn.setText(
            tr("sleep_timer.cancel") if self._sleep_timer_active else tr("sleep_timer.start")
        )
        if self._sleep_status_custom_text is None:
            self._sleep_status_lbl.setText(tr("sleep_timer.status_inactive"))
        self._apply_automation_status_styles()

        self._cb_start_windows.setText(tr("startup.enable"))
        self._cb_start_windows.setToolTip(tr("startup.enable_tooltip"))
        self._cb_start_minimized.setText(tr("startup.minimized"))
        self._cb_start_minimized.setToolTip(tr("startup.minimized_tooltip"))
        self._startup_portable_warn_lbl.setText(tr("startup.portable_warning"))
        self._startup_portable_warn_lbl.setVisible(should_warn_portable_startup())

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
        for btn in self._all_capture_buttons():
            if btn._capturing or btn.isChecked():
                btn._set_capturing(False)

    def set_operations_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        if self._busy:
            self.cancel_active_captures()
        self._clear_all_btn.setEnabled(not self._busy)
        for fname, btn, clear_btn in self._rows:
            btn.setEnabled(not self._busy)
            clear_btn.setEnabled(not self._busy)
            dt_cb, dt_spin, sw_cb = self._hk_opts[fname]
            dt_cb.setEnabled(not self._busy)
            dt_spin.setEnabled(not self._busy and dt_cb.isChecked())
            sw_cb.setEnabled(not self._busy and fname != "emergency_stop")
        self._add_dyn_hk_btn.setEnabled(not self._busy)
        for row in self._dynamic_hk_rows:
            row.enabled_cb.setEnabled(not self._busy)
            row.kind_combo.setEnabled(not self._busy)
            row.ref_combo.setEnabled(not self._busy)
            row.capture_btn.setEnabled(not self._busy)
            row.double_tap_cb.setEnabled(not self._busy)
            row.double_tap_ms_spin.setEnabled(
                not self._busy and row.double_tap_cb.isChecked()
            )
            row.swallow_cb.setEnabled(not self._busy)
            row.clear_btn.setEnabled(not self._busy)
            row.remove_btn.setEnabled(not self._busy)
        tl_action = str(self._target_lost_action_combo.currentData() or "pause")
        self._target_lost_action_combo.setEnabled(not self._busy)
        self._target_lost_timeout_spin.setEnabled(
            not self._busy and tl_action == "pause"
        )
        self._reinstall_hooks_btn.setEnabled(not self._busy)
        self._sync_overlay_enabled_states()
        self._sync_automation_enabled_states()
        self._sync_profile_action_buttons(self._current_profile_id())

    def hideEvent(self, event: QHideEvent) -> None:
        self.cancel_active_captures()
        super().hideEvent(event)

    def _on_btn_capture_toggled(
        self, source_btn: _HotkeyCaptureButton, active: bool
    ) -> None:
        all_btns = self._all_capture_buttons()
        if active:
            for btn in all_btns:
                if btn is not source_btn and btn.isChecked():
                    btn._set_capturing(False)
            if self._on_capture_state_changed is not None:
                self._on_capture_state_changed(True)
        else:
            still_capturing = any(btn._capturing for btn in all_btns)
            if not still_capturing and self._on_capture_state_changed is not None:
                self._on_capture_state_changed(False)

    def _apply_validation_style(
        self, lbl: QLabel, severity: str, message: str
    ) -> None:
        if not message or severity == "ok":
            lbl.setText("")
            lbl.setVisible(False)
            return
        t = get_tokens(self._theme)
        color = t["danger"] if severity in ("error", "duplicate") else t["warning"]
        lbl.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: 600;")
        lbl.setText(message)
        lbl.setVisible(True)

    def _set_conflict_label(
        self, field_name: str, severity: str, message: str
    ) -> None:
        lbl = self._conflict_labels.get(field_name)
        if lbl is None:
            return
        self._apply_validation_style(lbl, severity, message)

    def _refresh_all_conflict_labels(self) -> None:
        dyn_bindings = self.get_dynamic_hotkeys()
        for fname, _btn, _clear in self._rows:
            binding = getattr(self._hotkeys, fname)
            result = validate_hotkey_binding(
                fname, binding, self._hotkeys, dynamic_bindings=dyn_bindings
            )
            self._set_conflict_label(fname, result.severity, result.message)

        for row in self._dynamic_hk_rows:
            if not row.enabled_cb.isChecked():
                self._apply_validation_style(row.conflict_lbl, "ok", "")
                continue
            binding = self._build_dynamic_row_binding(row)
            if binding is None:
                self._apply_validation_style(row.conflict_lbl, "ok", "")
                continue
            ref = self._get_row_target_ref(row)
            if not ref:
                res = validate_hotkey_binding(
                    f"dynamic:{row.row_id}",
                    binding,
                    self._hotkeys,
                    dynamic_bindings=dyn_bindings,
                    ignore_dynamic_id=row.row_id,
                )
                if res.severity == "ok":
                    self._apply_validation_style(
                        row.conflict_lbl,
                        "warning",
                        tr("settings.dyn_hk_missing_target"),
                    )
                else:
                    self._apply_validation_style(
                        row.conflict_lbl, res.severity, res.message
                    )
                continue
            item = DynamicHotkeyBinding(
                id=row.row_id,
                target_kind=self._get_row_target_kind(row),
                target_ref=ref,
                binding=binding,
                enabled=True,
                label=row.label,
            )
            res = validate_dynamic_hotkey_binding(item, self._hotkeys, dyn_bindings)
            self._apply_validation_style(row.conflict_lbl, res.severity, res.message)

    def _on_binding_captured(
        self,
        field_name: str,
        button: _HotkeyCaptureButton,
        binding: HotkeyBinding,
    ) -> None:
        effective = self._apply_opts_to_binding(field_name, binding)
        dyn_bindings = self.get_dynamic_hotkeys()
        result = validate_hotkey_binding(
            field_name, effective, self._hotkeys, dynamic_bindings=dyn_bindings
        )
        if result.severity == "error":
            button.set_binding(getattr(self._hotkeys, field_name))
            self._set_conflict_label(field_name, "error", result.message)
            self.status_hint.emit(result.message)
            return

        if result.severity == "duplicate" and result.conflicting_slot is not None:
            other_name = result.conflicting_slot
            if other_name not in SLOT_LABEL_KEYS:
                button.set_binding(getattr(self._hotkeys, field_name))
                self._set_conflict_label(field_name, "duplicate", result.message)
                self.status_hint.emit(result.message)
                return
            other_label = get_slot_label(other_name)
            ans = QMessageBox.question(
                self,
                tr("settings.hotkey_duplicate_title"),
                tr(
                    "settings.hotkey_duplicate_body",
                    hotkey=effective.format_label(),
                    slot=other_label,
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                button.set_binding(getattr(self._hotkeys, field_name))
                self._refresh_all_conflict_labels()
                self.status_hint.emit(
                    tr(
                        "settings.hotkey_kept_hint",
                        hotkey=effective.format_label(),
                        slot=other_label,
                    )
                )
                return

            setattr(self._hotkeys, other_name, None)
            for row_name, row_btn, _ in self._rows:
                if row_name == other_name:
                    row_btn.set_binding(None)
                    self._sync_hk_opts_from_binding(other_name, None)
                    break

        setattr(self._hotkeys, field_name, effective)
        button.set_binding(effective)
        self._refresh_all_conflict_labels()
        self.hotkeys_changed.emit(HotkeyConfig.from_dict(self._hotkeys.to_dict()))
        if result.severity == "warning":
            self.status_hint.emit(
                tr(
                    "settings.hotkey_set_warning_hint",
                    hotkey=effective.format_label(),
                    message=result.message,
                )
            )
        else:
            self.status_hint.emit(
                tr("settings.hotkey_set_hint", hotkey=effective.format_label())
            )

    def _clear_single(
        self, field_name: str, button: _HotkeyCaptureButton
    ) -> None:
        setattr(self._hotkeys, field_name, None)
        button.set_binding(None)
        self._sync_hk_opts_from_binding(field_name, None)
        self._refresh_all_conflict_labels()
        self.hotkeys_changed.emit(HotkeyConfig.from_dict(self._hotkeys.to_dict()))
        self.status_hint.emit(tr("settings.hotkey_removed_hint"))

    def _clear_all_hotkeys(self) -> None:
        self._hotkeys = HotkeyConfig()
        for fname, btn, _ in self._rows:
            btn.set_binding(None)
            self._sync_hk_opts_from_binding(fname, None)
        self._refresh_all_conflict_labels()
        self.hotkeys_changed.emit(HotkeyConfig())
        self.status_hint.emit(tr("settings.hotkey_all_cleared_hint"))
