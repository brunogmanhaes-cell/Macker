"""Aba dedicada Key Holder: múltiplos slots simultâneos de teclado/mouse com auto-repress e press-to-release."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Literal

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QHideEvent, QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.i18n import tr
from macker.core.key_holder import SlotRuntimeState
from macker.models import (
    MAX_KEY_HOLDER_SLOTS,
    MIN_AUTO_REPRESS_MS,
    KeyHolderConfig,
    KeyHolderSlot,
    format_static_key_name,
)
from macker.native.win32_hooks import RawKeyboardEvent
from macker.native.win32_types import get_key_name, is_extended_vk, vk_to_scan_code
from macker.ui.flow_layout import FlowContainer
from macker.ui.stable_combo import StableComboBox
from macker.ui.theme import ThemeName, get_tokens, make_icon

_MAX_PAUSE_VKS = 8
_BUTTON_ITEMS: tuple[tuple[str, str], ...] = (
    ("clicker.button_left", "left"),
    ("clicker.button_middle", "middle"),
    ("clicker.button_right", "right"),
    ("clicker.button_x1", "x1"),
    ("clicker.button_x2", "x2"),
)

_CaptureKind = Literal["none", "global_pause", "slot_key", "slot_p2r"]


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _inline_pair(*widgets: QWidget, spacing: int = 5) -> QWidget:
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for w in widgets:
        lay.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
    box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return box


def _format_vk_list(vks: list[int]) -> str:
    if not vks:
        return "-"
    return ", ".join(format_static_key_name(vk) for vk in vks)


def _new_slot_id() -> str:
    return f"slot_{uuid.uuid4().hex[:8]}"


class _SlotCard(QFrame):
    """Cartão compacto e responsivo para configuração/estado de um KeyHolderSlot."""

    def __init__(
        self,
        slot: KeyHolderSlot,
        owner: KeyHolderTab,
        *,
        theme: ThemeName,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self._owner = owner
        self._theme: ThemeName = theme
        self.slot_id = slot.id
        self._vk_code = slot.vk_code
        self._scan_code = slot.scan_code
        self._extended = slot.extended
        self._key_name = slot.key_name
        self._press_to_release_vks: list[int] = list(slot.press_to_release_vks)
        self._runtime: SlotRuntimeState | None = None
        self._busy = False
        self._capturing_key = False
        self._capturing_p2r = False

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # --- Linha 1: Cabeçalho ---
        header = FlowContainer(margin=0, h_spacing=6, v_spacing=4)
        self._header_flow = header

        self._enabled_cb = QCheckBox()
        self._enabled_cb.setChecked(slot.enabled)
        self._enabled_cb.toggled.connect(self._on_edited)

        self._label_edit = QLineEdit(slot.label)
        self._label_edit.setPlaceholderText(tr("keyholder.slot_label_placeholder"))
        self._label_edit.setMinimumWidth(110)
        self._label_edit.setMaximumWidth(200)
        self._label_edit.textChanged.connect(self._on_edited)

        self._status_badge = QLabel(tr("keyholder.status_idle"))
        self._status_badge.setObjectName("statusPill")
        self._status_badge.setProperty("state", "idle")

        self._toggle_btn = QPushButton(tr("keyholder.btn_hold"))
        self._toggle_btn.setObjectName("clickerToggleBtn")
        self._toggle_btn.setProperty("state", "idle")
        self._toggle_btn.setIconSize(QSize(13, 13))
        self._toggle_btn.clicked.connect(
            lambda: self._owner._on_slot_toggle_clicked(self.slot_id)
        )

        self._dup_btn = QPushButton(tr("keyholder.btn_duplicate"))
        self._dup_btn.setObjectName("ghostBtn")
        self._dup_btn.setIconSize(QSize(13, 13))
        self._dup_btn.clicked.connect(
            lambda: self._owner._on_slot_duplicate_clicked(self.slot_id)
        )

        self._remove_btn = QPushButton(tr("keyholder.btn_remove"))
        self._remove_btn.setObjectName("ghostBtn")
        self._remove_btn.setIconSize(QSize(13, 13))
        self._remove_btn.clicked.connect(
            lambda: self._owner._on_slot_remove_clicked(self.slot_id)
        )

        header.addWidget(self._enabled_cb)
        header.addWidget(self._label_edit)
        header.addWidget(self._status_badge)
        header.addWidget(self._toggle_btn)
        header.addWidget(self._dup_btn)
        header.addWidget(self._remove_btn)
        root.addWidget(header)

        # --- Linha 2: Alvo (Teclado / Mouse) ---
        target_row = FlowContainer(margin=0, h_spacing=8, v_spacing=4)
        self._target_flow = target_row

        self._target_kind_combo = StableComboBox()
        self._target_kind_combo.addItem(tr("keyholder.target_keyboard"), "keyboard")
        self._target_kind_combo.addItem(tr("keyholder.target_mouse"), "mouse")
        tgt_idx = self._target_kind_combo.findData(slot.target_kind)
        self._target_kind_combo.setCurrentIndex(tgt_idx if tgt_idx >= 0 else 0)
        self._target_kind_combo.currentIndexChanged.connect(self._on_target_changed)

        self._key_badge = QLabel(self._key_name)
        self._key_badge.setObjectName("counterBadge")
        self._key_badge.setMinimumWidth(64)
        self._key_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._capture_key_btn = QPushButton(tr("keyholder.capture_key"))
        self._capture_key_btn.setObjectName("ghostBtn")
        self._capture_key_btn.setCheckable(True)
        self._capture_key_btn.clicked.connect(self._on_capture_key_clicked)

        self._key_box = _inline_pair(self._key_badge, self._capture_key_btn, spacing=5)

        self._mouse_btn_combo = StableComboBox()
        for btn_key, btn_val in _BUTTON_ITEMS:
            self._mouse_btn_combo.addItem(tr(btn_key), btn_val)
        btn_idx = self._mouse_btn_combo.findData(slot.mouse_button)
        self._mouse_btn_combo.setCurrentIndex(btn_idx if btn_idx >= 0 else 0)
        self._mouse_btn_combo.currentIndexChanged.connect(self._on_edited)

        self._mode_combo = StableComboBox()
        self._mode_combo.addItem(tr("keyholder.mode_toggle"), "toggle")
        self._mode_combo.addItem(tr("keyholder.mode_hold"), "hold")
        mode_idx = self._mode_combo.findData(slot.activation_mode)
        self._mode_combo.setCurrentIndex(mode_idx if mode_idx >= 0 else 0)
        self._mode_combo.currentIndexChanged.connect(self._on_edited)

        self._respect_target_cb = QCheckBox(tr("keyholder.respect_target"))
        self._respect_target_cb.setChecked(slot.respect_target_window)
        self._respect_target_cb.toggled.connect(self._on_edited)

        target_row.addWidget(self._target_kind_combo)
        target_row.addWidget(self._key_box)
        target_row.addWidget(self._mouse_btn_combo)
        target_row.addWidget(self._mode_combo)
        target_row.addWidget(self._respect_target_cb)
        root.addWidget(target_row)

        # --- Linha 3: Comportamento (Auto-Repress & Press-to-Release) ---
        behavior_row = FlowContainer(margin=0, h_spacing=8, v_spacing=4)
        self._behavior_flow = behavior_row

        self._repress_lbl = QLabel(tr("keyholder.auto_repress"))
        self._repress_lbl.setObjectName("mutedLabel")
        self._repress_spin = QSpinBox()
        self._repress_spin.setRange(0, 60_000)
        self._repress_spin.setSingleStep(50)
        self._repress_spin.setSuffix(" ms")
        self._repress_spin.setSpecialValueText(tr("keyholder.auto_repress_off"))
        self._repress_spin.setValue(slot.auto_repress_ms)
        self._repress_spin.valueChanged.connect(self._on_repress_changed)

        self._p2r_lbl = QLabel(tr("keyholder.press_to_release"))
        self._p2r_lbl.setObjectName("mutedLabel")
        self._p2r_badge = QLabel(_format_vk_list(self._press_to_release_vks))
        self._p2r_badge.setObjectName("mutedLabel")
        self._p2r_badge.setMaximumWidth(180)
        self._p2r_add_btn = QPushButton(tr("keyholder.capture_key"))
        self._p2r_add_btn.setObjectName("ghostBtn")
        self._p2r_add_btn.setCheckable(True)
        self._p2r_add_btn.clicked.connect(self._on_capture_p2r_clicked)
        self._p2r_clear_btn = QPushButton(tr("keyholder.clear_keys"))
        self._p2r_clear_btn.setObjectName("ghostBtn")
        self._p2r_clear_btn.setEnabled(bool(self._press_to_release_vks))
        self._p2r_clear_btn.clicked.connect(self._on_clear_p2r_clicked)

        behavior_row.addWidget(_inline_pair(self._repress_lbl, self._repress_spin))
        behavior_row.addWidget(
            _inline_pair(
                self._p2r_lbl,
                self._p2r_badge,
                self._p2r_add_btn,
                self._p2r_clear_btn,
                spacing=4,
            )
        )
        root.addWidget(behavior_row)

        self._sync_target_visibility()
        self.apply_theme(theme)

    def _on_edited(self) -> None:
        self._owner._emit_config_changed()

    def _on_target_changed(self) -> None:
        self._sync_target_visibility()
        self._owner._emit_config_changed()

    def _on_repress_changed(self, value: int) -> None:
        if 0 < value < MIN_AUTO_REPRESS_MS:
            self._repress_spin.blockSignals(True)
            self._repress_spin.setValue(MIN_AUTO_REPRESS_MS)
            self._repress_spin.blockSignals(False)
        self._owner._emit_config_changed()

    def _on_capture_key_clicked(self, checked: bool) -> None:
        if checked:
            self._owner._begin_capture("slot_key", self.slot_id)
        else:
            self._owner.cancel_active_captures()

    def _on_capture_p2r_clicked(self, checked: bool) -> None:
        if checked:
            if len(self._press_to_release_vks) >= _MAX_PAUSE_VKS:
                self._p2r_add_btn.blockSignals(True)
                self._p2r_add_btn.setChecked(False)
                self._p2r_add_btn.blockSignals(False)
                return
            self._owner._begin_capture("slot_p2r", self.slot_id)
        else:
            self._owner.cancel_active_captures()

    def _on_clear_p2r_clicked(self) -> None:
        if not self._press_to_release_vks:
            return
        self._press_to_release_vks.clear()
        self._p2r_badge.setText(_format_vk_list(self._press_to_release_vks))
        self._p2r_clear_btn.setEnabled(False)
        self._behavior_flow.sync_height()
        self._owner._emit_config_changed()

    def set_capture_state(self, *, key_active: bool, p2r_active: bool) -> None:
        self._capturing_key = key_active
        self._capturing_p2r = p2r_active
        self._capture_key_btn.blockSignals(True)
        self._capture_key_btn.setChecked(key_active)
        self._capture_key_btn.setText(
            tr("keyholder.capturing") if key_active else tr("keyholder.capture_key")
        )
        self._capture_key_btn.blockSignals(False)
        self._p2r_add_btn.blockSignals(True)
        self._p2r_add_btn.setChecked(p2r_active)
        self._p2r_add_btn.setText(
            tr("keyholder.capturing") if p2r_active else tr("keyholder.capture_key")
        )
        self._p2r_add_btn.blockSignals(False)

    def apply_captured_slot_key(
        self, vk_code: int, scan_code: int, extended: bool, key_name: str
    ) -> None:
        self._vk_code = int(vk_code)
        self._scan_code = int(scan_code)
        self._extended = bool(extended)
        self._key_name = key_name or format_static_key_name(vk_code, extended=extended)
        self._key_badge.setText(self._key_name)
        self._target_flow.sync_height()

    def add_captured_p2r_vk(self, vk_code: int) -> bool:
        vk = int(vk_code)
        if vk <= 0 or vk > 0xFF or vk in self._press_to_release_vks:
            return False
        if len(self._press_to_release_vks) >= _MAX_PAUSE_VKS:
            return False
        self._press_to_release_vks.append(vk)
        self._p2r_badge.setText(_format_vk_list(self._press_to_release_vks))
        self._p2r_clear_btn.setEnabled(not self._busy)
        self._p2r_add_btn.setEnabled(
            (not self._busy) and len(self._press_to_release_vks) < _MAX_PAUSE_VKS
        )
        self._behavior_flow.sync_height()
        return True

    def _sync_target_visibility(self) -> None:
        is_kb = self._target_kind_combo.currentData() == "keyboard"
        self._key_box.setVisible(is_kb)
        self._mouse_btn_combo.setVisible(not is_kb)
        self._target_flow.sync_height()
        self._behavior_flow.sync_height()
        self._header_flow.sync_height()

    def to_model(self) -> KeyHolderSlot:
        tgt = str(self._target_kind_combo.currentData() or "keyboard")
        btn = str(self._mouse_btn_combo.currentData() or "left")
        mode = str(self._mode_combo.currentData() or "toggle")
        return KeyHolderSlot(
            id=self.slot_id,
            label=self._label_edit.text().strip(),
            enabled=self._enabled_cb.isChecked(),
            target_kind="mouse" if tgt == "mouse" else "keyboard",
            vk_code=self._vk_code,
            scan_code=self._scan_code,
            extended=self._extended,
            key_name=self._key_name,
            mouse_button=btn,  # type: ignore[arg-type]
            activation_mode="hold" if mode == "hold" else "toggle",
            auto_repress_ms=int(self._repress_spin.value()),
            press_to_release_vks=list(self._press_to_release_vks),
            respect_target_window=self._respect_target_cb.isChecked(),
        )

    def apply_model(self, slot: KeyHolderSlot) -> None:
        self._vk_code = slot.vk_code
        self._scan_code = slot.scan_code
        self._extended = slot.extended
        self._key_name = slot.key_name
        self._press_to_release_vks = list(slot.press_to_release_vks)

        for w in (
            self._enabled_cb,
            self._label_edit,
            self._target_kind_combo,
            self._mouse_btn_combo,
            self._mode_combo,
            self._repress_spin,
            self._respect_target_cb,
        ):
            w.blockSignals(True)

        self._enabled_cb.setChecked(slot.enabled)
        self._label_edit.setText(slot.label)
        self._key_badge.setText(self._key_name)
        tgt_idx = self._target_kind_combo.findData(slot.target_kind)
        if tgt_idx >= 0:
            self._target_kind_combo.setCurrentIndex(tgt_idx)
        btn_idx = self._mouse_btn_combo.findData(slot.mouse_button)
        if btn_idx >= 0:
            self._mouse_btn_combo.setCurrentIndex(btn_idx)
        mode_idx = self._mode_combo.findData(slot.activation_mode)
        if mode_idx >= 0:
            self._mode_combo.setCurrentIndex(mode_idx)
        self._repress_spin.setValue(slot.auto_repress_ms)
        self._respect_target_cb.setChecked(slot.respect_target_window)
        self._p2r_badge.setText(_format_vk_list(self._press_to_release_vks))
        self._p2r_clear_btn.setEnabled(
            (not self._busy) and bool(self._press_to_release_vks)
        )
        self._p2r_add_btn.setEnabled(
            (not self._busy) and len(self._press_to_release_vks) < _MAX_PAUSE_VKS
        )

        for w in (
            self._enabled_cb,
            self._label_edit,
            self._target_kind_combo,
            self._mouse_btn_combo,
            self._mode_combo,
            self._repress_spin,
            self._respect_target_cb,
        ):
            w.blockSignals(False)

        self._sync_target_visibility()

    def set_runtime_state(self, state: SlotRuntimeState | None) -> None:
        self._runtime = state
        t = get_tokens(self._theme)
        is_active = bool(state and state.active)
        if state is None or not state.active:
            self._status_badge.setText(tr("keyholder.status_idle"))
            self._status_badge.setProperty("state", "idle")
        elif state.paused_by_focus:
            self._status_badge.setText(tr("keyholder.status_paused_focus"))
            self._status_badge.setProperty("state", "paused_focus")
        elif state.paused_by_key:
            self._status_badge.setText(tr("keyholder.status_paused_key"))
            self._status_badge.setProperty("state", "paused_user")
        elif state.repress_count > 0:
            self._status_badge.setText(
                tr("keyholder.status_repress", count=state.repress_count)
            )
            self._status_badge.setProperty("state", "running")
        else:
            self._status_badge.setText(tr("keyholder.status_holding"))
            self._status_badge.setProperty("state", "running")
        _repolish(self._status_badge)

        if is_active:
            self._toggle_btn.setProperty("state", "running")
            self._toggle_btn.setText(tr("keyholder.btn_release"))
            self._toggle_btn.setIcon(make_icon("stop", "#FFFFFF", 13))
        else:
            self._toggle_btn.setProperty("state", "idle")
            self._toggle_btn.setText(tr("keyholder.btn_hold"))
            self._toggle_btn.setIcon(make_icon("play", t["accent_fg"], 13))
        _repolish(self._toggle_btn)
        self._header_flow.sync_height()

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        for w in (
            self._enabled_cb,
            self._label_edit,
            self._target_kind_combo,
            self._capture_key_btn,
            self._mouse_btn_combo,
            self._mode_combo,
            self._repress_spin,
            self._respect_target_cb,
            self._dup_btn,
            self._remove_btn,
            self._toggle_btn,
        ):
            w.setEnabled(not self._busy)
        self._p2r_add_btn.setEnabled(
            (not self._busy) and len(self._press_to_release_vks) < _MAX_PAUSE_VKS
        )
        self._p2r_clear_btn.setEnabled(
            (not self._busy) and bool(self._press_to_release_vks)
        )

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        t = get_tokens(theme)
        self._dup_btn.setIcon(make_icon("copy", t["text"], 13))
        self._remove_btn.setIcon(make_icon("trash", t["text"], 13))
        self.set_runtime_state(self._runtime)

    def retranslate_ui(self) -> None:
        self._label_edit.setPlaceholderText(tr("keyholder.slot_label_placeholder"))
        self._dup_btn.setText(tr("keyholder.btn_duplicate"))
        self._remove_btn.setText(tr("keyholder.btn_remove"))
        self._repress_lbl.setText(tr("keyholder.auto_repress"))
        self._repress_spin.setSpecialValueText(tr("keyholder.auto_repress_off"))
        self._p2r_lbl.setText(tr("keyholder.press_to_release"))
        self._p2r_clear_btn.setText(tr("keyholder.clear_keys"))
        self._respect_target_cb.setText(tr("keyholder.respect_target"))
        self.set_capture_state(
            key_active=self._capturing_key,
            p2r_active=self._capturing_p2r,
        )

        self._target_kind_combo.blockSignals(True)
        self._target_kind_combo.setItemText(0, tr("keyholder.target_keyboard"))
        self._target_kind_combo.setItemText(1, tr("keyholder.target_mouse"))
        self._target_kind_combo.blockSignals(False)

        self._mouse_btn_combo.blockSignals(True)
        for i, (btn_key, _btn_val) in enumerate(_BUTTON_ITEMS):
            self._mouse_btn_combo.setItemText(i, tr(btn_key))
        self._mouse_btn_combo.blockSignals(False)

        self._mode_combo.blockSignals(True)
        self._mode_combo.setItemText(0, tr("keyholder.mode_toggle"))
        self._mode_combo.setItemText(1, tr("keyholder.mode_hold"))
        self._mode_combo.blockSignals(False)

        self.set_runtime_state(self._runtime)
        self._sync_target_visibility()


class KeyHolderTab(QWidget):
    """Interface responsiva para gerenciar múltiplos slots do Key Holder."""

    config_changed = Signal(object)  # KeyHolderConfig
    slot_toggle_requested = Signal(str)  # slot_id
    slot_active_requested = Signal(str, bool)  # slot_id, active
    start_all_requested = Signal()
    stop_all_requested = Signal()
    _hook_key_captured = Signal(object)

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
        self._capture_kind: _CaptureKind = "none"
        self._capture_slot_id = ""
        self._capture_session_id: int | None = None
        self._global_pause_vks: list[int] = []
        self._cards: dict[str, _SlotCard] = {}
        self._card_order: list[str] = []
        self._last_snapshot: dict[str, SlotRuntimeState] = {}
        self._overall_state = "idle"
        self._busy = False
        self._suppress_emit = False
        self._hook_key_captured.connect(self._on_hook_key_captured)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self._scroll)

        body = QWidget()
        self._body_layout = QVBoxLayout(body)
        self._body_layout.setContentsMargins(0, 0, 4, 4)
        self._body_layout.setSpacing(10)
        self._scroll.setWidget(body)

        # --- Barra de controle superior ---
        top_card = QFrame()
        top_card.setObjectName("card")
        top_lay = QVBoxLayout(top_card)
        top_lay.setContentsMargins(12, 10, 12, 10)
        top_lay.setSpacing(8)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self._title_lbl = QLabel(tr("keyholder.title"))
        self._title_lbl.setObjectName("sectionTitle")
        self._active_count_badge = QLabel(
            tr("keyholder.active_count", active=0, total=0)
        )
        self._active_count_badge.setObjectName("counterBadge")
        title_row.addWidget(self._title_lbl)
        title_row.addStretch(1)
        title_row.addWidget(self._active_count_badge)
        top_lay.addLayout(title_row)

        self._controls_flow = FlowContainer(margin=0, h_spacing=8, v_spacing=6)

        self._start_all_btn = QPushButton(tr("keyholder.start_all"))
        self._start_all_btn.setObjectName("clickerToggleBtn")
        self._start_all_btn.setProperty("state", "idle")
        self._start_all_btn.setIconSize(QSize(14, 14))
        self._start_all_btn.clicked.connect(self.start_all_requested.emit)

        self._stop_all_btn = QPushButton(tr("keyholder.stop_all"))
        self._stop_all_btn.setObjectName("clickerToggleBtn")
        self._stop_all_btn.setProperty("state", "running")
        self._stop_all_btn.setIconSize(QSize(14, 14))
        self._stop_all_btn.clicked.connect(self.stop_all_requested.emit)

        self._add_slot_btn = QPushButton(tr("keyholder.add_slot"))
        self._add_slot_btn.setIconSize(QSize(14, 14))
        self._add_slot_btn.clicked.connect(self._on_add_slot_clicked)

        self._global_pause_lbl = QLabel(tr("keyholder.global_pause"))
        self._global_pause_lbl.setObjectName("mutedLabel")
        self._global_pause_badge = QLabel(_format_vk_list(self._global_pause_vks))
        self._global_pause_badge.setObjectName("mutedLabel")
        self._global_pause_badge.setMaximumWidth(180)
        self._global_pause_add_btn = QPushButton(tr("keyholder.capture_key"))
        self._global_pause_add_btn.setObjectName("ghostBtn")
        self._global_pause_add_btn.setCheckable(True)
        self._global_pause_add_btn.clicked.connect(self._on_global_pause_add_clicked)
        self._global_pause_clear_btn = QPushButton(tr("keyholder.global_pause_clear"))
        self._global_pause_clear_btn.setObjectName("ghostBtn")
        self._global_pause_clear_btn.setEnabled(False)
        self._global_pause_clear_btn.clicked.connect(self._on_global_pause_clear_clicked)

        self._controls_flow.addWidget(self._start_all_btn)
        self._controls_flow.addWidget(self._stop_all_btn)
        self._controls_flow.addWidget(self._add_slot_btn)
        self._controls_flow.addWidget(
            _inline_pair(
                self._global_pause_lbl,
                self._global_pause_badge,
                self._global_pause_add_btn,
                self._global_pause_clear_btn,
                spacing=4,
            )
        )
        top_lay.addWidget(self._controls_flow)
        self._body_layout.addWidget(top_card)

        # --- Lista dinâmica de slots ---
        self._empty_lbl = QLabel(tr("keyholder.empty"))
        self._empty_lbl.setObjectName("mutedLabel")
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_lbl.setWordWrap(True)
        self._empty_lbl.setContentsMargins(16, 28, 16, 28)
        self._body_layout.addWidget(self._empty_lbl)

        self._slots_container = QWidget()
        self._slots_layout = QVBoxLayout(self._slots_container)
        self._slots_layout.setContentsMargins(0, 0, 0, 0)
        self._slots_layout.setSpacing(8)
        self._body_layout.addWidget(self._slots_container)
        self._body_layout.addStretch(1)

        self.apply_theme(theme)
        self._refresh_header_state()

    # --- API Pública ---

    def set_hotkey_manager(
        self,
        mgr: GlobalHotkeyManager | None,
        *,
        use_hook_capture: bool | None = None,
    ) -> None:
        self.cancel_active_captures()
        self._hotkey_manager = mgr
        if use_hook_capture is not None:
            self._use_hook_capture = bool(use_hook_capture and mgr is not None)
        else:
            self._use_hook_capture = mgr is not None

    def set_config(self, config: KeyHolderConfig) -> None:
        self.cancel_active_captures()
        self._suppress_emit = True
        try:
            self._global_pause_vks = list(config.global_pause_vks)
            self._global_pause_badge.setText(_format_vk_list(self._global_pause_vks))
            self._global_pause_clear_btn.setEnabled(
                (not self._busy) and bool(self._global_pause_vks)
            )
            self._global_pause_add_btn.setEnabled(
                (not self._busy) and len(self._global_pause_vks) < _MAX_PAUSE_VKS
            )

            desired_ids = [slot.id for slot in config.slots]
            if desired_ids == self._card_order:
                for slot in config.slots:
                    self._cards[slot.id].apply_model(slot)
            else:
                self._rebuild_cards(config.slots)

            self._apply_snapshot_to_cards()
            self._refresh_header_state()
        finally:
            self._suppress_emit = False

    def get_config(self) -> KeyHolderConfig:
        slots = [self._cards[sid].to_model() for sid in self._card_order]
        return KeyHolderConfig(
            slots=slots,
            global_pause_vks=list(self._global_pause_vks),
        )

    def set_snapshot(self, snapshot: dict[str, SlotRuntimeState]) -> None:
        self._last_snapshot = dict(snapshot)
        self._apply_snapshot_to_cards()
        self._refresh_header_state()

    def set_overall_state(self, state: str) -> None:
        self._overall_state = str(state or "idle")
        self._refresh_header_state()

    def set_operations_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        if self._busy:
            self.cancel_active_captures()
        self._start_all_btn.setEnabled(not self._busy)
        self._stop_all_btn.setEnabled(not self._busy)
        self._add_slot_btn.setEnabled(
            (not self._busy) and len(self._card_order) < MAX_KEY_HOLDER_SLOTS
        )
        self._global_pause_add_btn.setEnabled(
            (not self._busy) and len(self._global_pause_vks) < _MAX_PAUSE_VKS
        )
        self._global_pause_clear_btn.setEnabled(
            (not self._busy) and bool(self._global_pause_vks)
        )
        for card in self._cards.values():
            card.set_busy(self._busy)
        self._refresh_header_state()

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        t = get_tokens(theme)
        self._start_all_btn.setIcon(make_icon("play", t["accent_fg"], 14))
        self._stop_all_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        self._add_slot_btn.setIcon(make_icon("plus", t["text"], 14))
        for card in self._cards.values():
            card.apply_theme(theme)

    def retranslate_ui(self) -> None:
        self._title_lbl.setText(tr("keyholder.title"))
        self._start_all_btn.setText(tr("keyholder.start_all"))
        self._stop_all_btn.setText(tr("keyholder.stop_all"))
        self._add_slot_btn.setText(tr("keyholder.add_slot"))
        self._empty_lbl.setText(tr("keyholder.empty"))
        self._global_pause_lbl.setText(tr("keyholder.global_pause"))
        self._global_pause_clear_btn.setText(tr("keyholder.global_pause_clear"))
        self._global_pause_add_btn.setText(
            tr("keyholder.capturing")
            if self._capture_kind == "global_pause"
            else tr("keyholder.capture_key")
        )
        for card in self._cards.values():
            card.retranslate_ui()
        self._controls_flow.sync_height()
        self._refresh_header_state()

    def cancel_active_captures(self) -> None:
        if self._capture_kind == "none":
            return
        prev_kind = self._capture_kind
        prev_slot_id = self._capture_slot_id
        self._capture_kind = "none"
        self._capture_slot_id = ""

        if self._capture_session_id is not None and self._hotkey_manager is not None:
            sid = self._capture_session_id
            self._capture_session_id = None
            self._hotkey_manager.cancel_capture(sid)
        else:
            self.releaseKeyboard()

        self._global_pause_add_btn.blockSignals(True)
        self._global_pause_add_btn.setChecked(False)
        self._global_pause_add_btn.setText(tr("keyholder.capture_key"))
        self._global_pause_add_btn.blockSignals(False)

        if prev_kind in ("slot_key", "slot_p2r") and prev_slot_id in self._cards:
            self._cards[prev_slot_id].set_capture_state(
                key_active=False, p2r_active=False
            )

        if self._on_key_capture_state_changed is not None:
            self._on_key_capture_state_changed(False)

    # --- Eventos Qt ---

    def hideEvent(self, event: QHideEvent) -> None:
        self.cancel_active_captures()
        super().hideEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._capture_kind != "none" and not self._use_hook_capture:
            if event.key() == Qt.Key.Key_Escape:
                self.cancel_active_captures()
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
                self._apply_captured_event(vk, sc, extended, name)
                event.accept()
                return
        super().keyPressEvent(event)

    # --- Internos ---

    def _rebuild_cards(self, slots: list[KeyHolderSlot]) -> None:
        while self._slots_layout.count():
            item = self._slots_layout.takeAt(0)
            if item is not None:
                w = item.widget()
                if w is not None:
                    w.deleteLater()
        self._cards.clear()
        self._card_order.clear()
        for slot in slots:
            card = _SlotCard(slot, self, theme=self._theme, parent=self._slots_container)
            card.set_busy(self._busy)
            self._slots_layout.addWidget(card)
            self._cards[slot.id] = card
            self._card_order.append(slot.id)

    def _apply_snapshot_to_cards(self) -> None:
        for sid, card in self._cards.items():
            card.set_runtime_state(self._last_snapshot.get(sid))

    def _refresh_header_state(self) -> None:
        total = len(self._card_order)
        active = sum(
            1
            for sid in self._card_order
            if (st := self._last_snapshot.get(sid)) is not None and st.active
        )
        self._empty_lbl.setVisible(total == 0)
        self._slots_container.setVisible(total > 0)
        self._active_count_badge.setText(
            tr("keyholder.active_count", active=active, total=total)
        )
        self._add_slot_btn.setEnabled(
            (not self._busy) and total < MAX_KEY_HOLDER_SLOTS
        )
        has_slots = total > 0
        self._start_all_btn.setEnabled((not self._busy) and has_slots)
        self._stop_all_btn.setEnabled(
            (not self._busy) and (active > 0 or self._overall_state != "idle")
        )
        self._controls_flow.sync_height()

    def _emit_config_changed(self) -> None:
        if self._suppress_emit:
            return
        self.config_changed.emit(self.get_config())

    def _on_add_slot_clicked(self) -> None:
        if self._busy or len(self._card_order) >= MAX_KEY_HOLDER_SLOTS:
            return
        self.cancel_active_captures()
        idx = len(self._card_order) + 1
        slot = KeyHolderSlot(
            id=_new_slot_id(),
            label=tr("keyholder.default_slot_label", index=idx),
            vk_code=0x57,
            key_name="W",
        )
        card = _SlotCard(slot, self, theme=self._theme, parent=self._slots_container)
        card.set_busy(self._busy)
        self._slots_layout.addWidget(card)
        self._cards[slot.id] = card
        self._card_order.append(slot.id)
        self._refresh_header_state()
        self._emit_config_changed()

    def _on_slot_toggle_clicked(self, slot_id: str) -> None:
        self.slot_toggle_requested.emit(slot_id)

    def _on_slot_duplicate_clicked(self, slot_id: str) -> None:
        if (
            self._busy
            or slot_id not in self._cards
            or len(self._card_order) >= MAX_KEY_HOLDER_SLOTS
        ):
            return
        self.cancel_active_captures()
        src = self._cards[slot_id].to_model()
        dup = KeyHolderSlot(
            id=_new_slot_id(),
            label=src.label,
            enabled=src.enabled,
            target_kind=src.target_kind,
            vk_code=src.vk_code,
            scan_code=src.scan_code,
            extended=src.extended,
            key_name=src.key_name,
            mouse_button=src.mouse_button,
            activation_mode=src.activation_mode,
            auto_repress_ms=src.auto_repress_ms,
            press_to_release_vks=list(src.press_to_release_vks),
            respect_target_window=src.respect_target_window,
        )
        pos = self._card_order.index(slot_id) + 1
        card = _SlotCard(dup, self, theme=self._theme, parent=self._slots_container)
        card.set_busy(self._busy)
        self._slots_layout.insertWidget(pos, card)
        self._cards[dup.id] = card
        self._card_order.insert(pos, dup.id)
        self._refresh_header_state()
        self._emit_config_changed()

    def _on_slot_remove_clicked(self, slot_id: str) -> None:
        if self._busy or slot_id not in self._cards:
            return
        self.cancel_active_captures()
        card = self._cards.pop(slot_id)
        self._card_order.remove(slot_id)
        self._slots_layout.removeWidget(card)
        card.deleteLater()
        self._last_snapshot.pop(slot_id, None)
        self._refresh_header_state()
        self._emit_config_changed()

    def _on_global_pause_add_clicked(self, checked: bool) -> None:
        if checked:
            if len(self._global_pause_vks) >= _MAX_PAUSE_VKS:
                self._global_pause_add_btn.blockSignals(True)
                self._global_pause_add_btn.setChecked(False)
                self._global_pause_add_btn.blockSignals(False)
                return
            self._begin_capture("global_pause", "")
        else:
            self.cancel_active_captures()

    def _on_global_pause_clear_clicked(self) -> None:
        if self._busy or not self._global_pause_vks:
            return
        self._global_pause_vks.clear()
        self._global_pause_badge.setText(_format_vk_list(self._global_pause_vks))
        self._global_pause_clear_btn.setEnabled(False)
        self._global_pause_add_btn.setEnabled(not self._busy)
        self._controls_flow.sync_height()
        self._emit_config_changed()

    def _begin_capture(self, kind: _CaptureKind, slot_id: str) -> None:
        self.cancel_active_captures()
        if self._busy:
            return
        self._capture_kind = kind
        self._capture_slot_id = slot_id
        if kind == "global_pause":
            self._global_pause_add_btn.blockSignals(True)
            self._global_pause_add_btn.setChecked(True)
            self._global_pause_add_btn.setText(tr("keyholder.capturing"))
            self._global_pause_add_btn.blockSignals(False)
        elif kind in ("slot_key", "slot_p2r") and slot_id in self._cards:
            self._cards[slot_id].set_capture_state(
                key_active=(kind == "slot_key"),
                p2r_active=(kind == "slot_p2r"),
            )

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
        if self._capture_kind == "none" or not isinstance(ev_obj, RawKeyboardEvent):
            return
        name = get_key_name(ev_obj.vk_code, ev_obj.scan_code, ev_obj.extended)
        self._apply_captured_event(
            ev_obj.vk_code,
            ev_obj.scan_code,
            ev_obj.extended,
            name or format_static_key_name(ev_obj.vk_code, extended=ev_obj.extended),
        )

    def _apply_captured_event(
        self, vk_code: int, scan_code: int, extended: bool, key_name: str
    ) -> None:
        kind = self._capture_kind
        slot_id = self._capture_slot_id
        changed = False
        if kind == "global_pause":
            vk = int(vk_code)
            if 0 < vk <= 0xFF and vk not in self._global_pause_vks:
                if len(self._global_pause_vks) < _MAX_PAUSE_VKS:
                    self._global_pause_vks.append(vk)
                    self._global_pause_badge.setText(
                        _format_vk_list(self._global_pause_vks)
                    )
                    self._global_pause_clear_btn.setEnabled(not self._busy)
                    self._global_pause_add_btn.setEnabled(
                        (not self._busy)
                        and len(self._global_pause_vks) < _MAX_PAUSE_VKS
                    )
                    self._controls_flow.sync_height()
                    changed = True
        elif kind == "slot_key" and slot_id in self._cards:
            self._cards[slot_id].apply_captured_slot_key(
                vk_code, scan_code, extended, key_name
            )
            changed = True
        elif kind == "slot_p2r" and slot_id in self._cards:
            changed = self._cards[slot_id].add_captured_p2r_vk(vk_code)

        self.cancel_active_captures()
        if changed:
            self._emit_config_changed()
