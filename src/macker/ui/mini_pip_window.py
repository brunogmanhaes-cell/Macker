"""Modo Mínimo Picture-in-Picture (PiP) flutuante contextual para Macro e Auto Clicker."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QGuiApplication, QMouseEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from macker.core.autoclicker import ClickerState
from macker.core.i18n import tr
from macker.core.library import LibraryMacroEntry
from macker.core.player import PlaybackState
from macker.models import (
    DEFAULT_PROFILE_ID,
    AppProfile,
    AutoClickerConfig,
    AutoClickerPreset,
    PipMode,
)
from macker.ui.autoclicker_tab import CLAMPED_INTERVAL_TOOLTIP
from macker.ui.stable_combo import StableComboBox
from macker.ui.theme import ThemeName, get_tokens, load_app_icon, make_icon


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class MiniPipWindow(QWidget):
    """Mini janela Always-on-Top arrastável que se adapta ao contexto (Macro ou Auto Clicker)."""

    expand_requested = Signal(str)  # "macro" | "autoclicker" | "keyholder"
    mode_switched = Signal(str)     # "macro" | "autoclicker" | "keyholder"
    record_requested = Signal()
    play_requested = Signal()
    infinity_toggled = Signal(bool)
    library_macro_selected = Signal(str)
    clicker_toggle_requested = Signal()
    keyholder_toggle_all_requested = Signal()
    preset_selected = Signal(str)
    profile_selected = Signal(str)
    position_changed = Signal(int, int)

    def __init__(self, theme: ThemeName = "dark", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme: ThemeName = theme
        self._mode: PipMode = "macro"
        self._opacity_pct = 85
        self._auto_fade = True
        self._hovered = False
        self._drag_offset: QPoint | None = None
        self._allow_close = False
        self._any_busy = False

        self._recording = False
        self._playback_state: PlaybackState = "idle"
        self._clicker_state: ClickerState = "idle"
        self._keyholder_state: str = "idle"
        self._keyholder_active_count = 0
        self._keyholder_total_slots = 0
        self._countdown_kind: str | None = None
        self._countdown_left = 0
        self._pending_macro_library: tuple[list[LibraryMacroEntry], str, str | None] | None = None
        self._pending_clicker_presets: tuple[list[AutoClickerPreset], str] | None = None
        self._pending_profiles: tuple[list[AppProfile], str, bool] | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("Macker — PiP")
        self.setWindowIcon(load_app_icon())
        self.setMinimumWidth(320)
        self.setMaximumWidth(372)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._frame = QFrame()
        self._frame.setObjectName("pipFrame")
        frame_layout = QVBoxLayout(self._frame)
        frame_layout.setContentsMargins(8, 8, 8, 9)
        frame_layout.setSpacing(7)
        outer.addWidget(self._frame)

        # --- Cabeçalho compacto e arrastável ---
        top_row = QHBoxLayout()
        top_row.setSpacing(3)

        self._icon_lbl = QLabel()
        self._icon_lbl.setPixmap(load_app_icon().pixmap(16, 16))
        top_row.addWidget(self._icon_lbl)

        compact_switch_qss = "padding: 2px 5px; font-size: 10px;"

        self._btn_mode_macro = QPushButton(tr("pip.mode_macro"))
        self._btn_mode_macro.setObjectName("pipSwitchBtn")
        self._btn_mode_macro.setProperty("active", "true")
        self._btn_mode_macro.setStyleSheet(compact_switch_qss)
        self._btn_mode_macro.setMinimumWidth(0)
        self._btn_mode_macro.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )
        self._btn_mode_macro.clicked.connect(lambda: self._switch_mode("macro", emit=True))

        self._btn_mode_clicker = QPushButton(tr("pip.mode_clicker"))
        self._btn_mode_clicker.setObjectName("pipSwitchBtn")
        self._btn_mode_clicker.setProperty("active", "false")
        self._btn_mode_clicker.setStyleSheet(compact_switch_qss)
        self._btn_mode_clicker.setMinimumWidth(0)
        self._btn_mode_clicker.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )
        self._btn_mode_clicker.clicked.connect(
            lambda: self._switch_mode("autoclicker", emit=True)
        )

        self._btn_mode_keyholder = QPushButton(tr("pip.mode_keyholder"))
        self._btn_mode_keyholder.setObjectName("pipSwitchBtn")
        self._btn_mode_keyholder.setProperty("active", "false")
        self._btn_mode_keyholder.setStyleSheet(compact_switch_qss)
        self._btn_mode_keyholder.setMinimumWidth(0)
        self._btn_mode_keyholder.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )
        self._btn_mode_keyholder.clicked.connect(
            lambda: self._switch_mode("keyholder", emit=True)
        )

        self._status_pill = QLabel("PRONTO")
        self._status_pill.setObjectName("statusPill")
        self._status_pill.setProperty("state", "idle")
        self._status_pill.setProperty("pulse", "off")

        self._profile_combo = StableComboBox()
        self._profile_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._profile_combo.setMinimumContentsLength(5)
        self._profile_combo.setMaximumWidth(86)
        self._profile_combo.setToolTip(tr("profiles.active_label"))
        self._profile_combo.addItem("Padrão", DEFAULT_PROFILE_ID)
        self._profile_combo.activated.connect(self._on_profile_activated)
        self._profile_combo.popup_hidden.connect(self._on_profile_popup_hidden)

        self._expand_btn = QPushButton()
        self._expand_btn.setObjectName("pipIconBtn")
        self._expand_btn.setIconSize(QSize(14, 14))
        self._expand_btn.setFixedSize(24, 24)
        self._expand_btn.setToolTip("Voltar para a janela completa")
        self._expand_btn.clicked.connect(
            lambda: self.expand_requested.emit(self._mode)
        )

        top_row.addWidget(self._btn_mode_macro)
        top_row.addWidget(self._btn_mode_clicker)
        top_row.addWidget(self._btn_mode_keyholder)
        top_row.addWidget(self._profile_combo)
        top_row.addStretch(1)
        top_row.addWidget(self._status_pill)
        top_row.addWidget(self._expand_btn)
        frame_layout.addLayout(top_row)

        # --- Conteúdo Contextual (Macro vs. Auto Clicker) ---
        self._stack = QStackedWidget()
        frame_layout.addWidget(self._stack)

        # Página 0: PiP do Macro
        macro_page = QWidget()
        m_lay = QVBoxLayout(macro_page)
        m_lay.setContentsMargins(0, 0, 0, 0)
        m_lay.setSpacing(6)

        self._macro_lib_combo = StableComboBox()
        self._macro_lib_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._macro_lib_combo.setMinimumContentsLength(14)
        self._macro_lib_combo.setToolTip("Trocar rapidamente entre macros salvas")
        self._macro_lib_combo.addItem("Nova Macro", "")
        self._macro_lib_combo.activated.connect(self._on_library_activated)
        self._macro_lib_combo.popup_hidden.connect(self._on_macro_popup_hidden)
        m_lay.addWidget(self._macro_lib_combo)

        m_btns = QHBoxLayout()
        m_btns.setSpacing(6)

        self._rec_btn = QPushButton("Gravar")
        self._rec_btn.setObjectName("recordBtn")
        self._rec_btn.setProperty("state", "idle")
        self._rec_btn.setIconSize(QSize(13, 13))
        self._rec_btn.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._rec_btn.clicked.connect(self.record_requested.emit)

        self._play_btn = QPushButton("Reproduzir")
        self._play_btn.setObjectName("playBtn")
        self._play_btn.setProperty("state", "idle")
        self._play_btn.setIconSize(QSize(13, 13))
        self._play_btn.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._play_btn.clicked.connect(self.play_requested.emit)

        self._inf_btn = QPushButton()
        self._inf_btn.setObjectName("infinityBtn")
        self._inf_btn.setCheckable(True)
        self._inf_btn.setIconSize(QSize(15, 15))
        self._inf_btn.setToolTip("Repetição infinita")
        self._inf_btn.toggled.connect(self._on_inf_toggled)

        m_btns.addWidget(self._rec_btn, 1)
        m_btns.addWidget(self._play_btn, 1)
        m_btns.addWidget(self._inf_btn)
        m_lay.addLayout(m_btns)

        self._macro_meta = QLabel("Alvo: Qualquer janela")
        self._macro_meta.setObjectName("pipMeta")
        m_lay.addWidget(self._macro_meta)
        self._stack.addWidget(macro_page)

        # Página 1: PiP do Auto Clicker
        clicker_page = QWidget()
        c_lay = QVBoxLayout(clicker_page)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(6)

        c_top = QHBoxLayout()
        c_top.setSpacing(6)
        self._preset_combo = StableComboBox()
        self._preset_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._preset_combo.setMinimumContentsLength(10)
        self._preset_combo.addItem("Personalizado", "")
        self._preset_combo.activated.connect(self._on_preset_activated)
        self._preset_combo.popup_hidden.connect(self._on_preset_popup_hidden)

        self._clicker_summary = QLabel("Left • 100 ms")
        self._clicker_summary.setObjectName("pipMeta")
        c_top.addWidget(self._preset_combo, 1)
        c_top.addWidget(self._clicker_summary)
        c_lay.addLayout(c_top)

        c_btns = QHBoxLayout()
        c_btns.setSpacing(8)
        self._clicker_btn = QPushButton("Iniciar")
        self._clicker_btn.setObjectName("clickerToggleBtn")
        self._clicker_btn.setProperty("state", "idle")
        self._clicker_btn.setIconSize(QSize(14, 14))
        self._clicker_btn.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._clicker_btn.clicked.connect(self.clicker_toggle_requested.emit)

        self._clicks_badge = QLabel("0")
        self._clicks_badge.setObjectName("counterBadge")
        self._clicks_badge.setToolTip("Cliques executados")
        self._clicks_badge.setMinimumWidth(52)
        self._clicks_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

        c_btns.addWidget(self._clicker_btn, 1)
        c_btns.addWidget(self._clicks_badge)
        c_lay.addLayout(c_btns)

        self._clicker_meta = QLabel("Alvo: Qualquer janela  •  Cursor")
        self._clicker_meta.setObjectName("pipMeta")
        c_lay.addWidget(self._clicker_meta)
        self._stack.addWidget(clicker_page)

        # Página 2: PiP do Key Holder
        keyholder_page = QWidget()
        k_lay = QVBoxLayout(keyholder_page)
        k_lay.setContentsMargins(0, 0, 0, 0)
        k_lay.setSpacing(6)

        k_top = QHBoxLayout()
        k_top.setSpacing(6)
        self._keyholder_summary = QLabel(
            tr("keyholder.active_count", active=0, total=0)
        )
        self._keyholder_summary.setObjectName("pipTitle")
        self._keyholder_badge = QLabel("0/0")
        self._keyholder_badge.setObjectName("counterBadge")
        self._keyholder_badge.setMinimumWidth(52)
        self._keyholder_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        k_top.addWidget(self._keyholder_summary, 1)
        k_top.addWidget(self._keyholder_badge)
        k_lay.addLayout(k_top)

        self._keyholder_btn = QPushButton(tr("keyholder.start_all"))
        self._keyholder_btn.setObjectName("clickerToggleBtn")
        self._keyholder_btn.setProperty("state", "idle")
        self._keyholder_btn.setIconSize(QSize(14, 14))
        self._keyholder_btn.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._keyholder_btn.clicked.connect(self.keyholder_toggle_all_requested.emit)
        k_lay.addWidget(self._keyholder_btn)

        self._keyholder_meta = QLabel(tr("keyholder.status_idle"))
        self._keyholder_meta.setObjectName("pipMeta")
        k_lay.addWidget(self._keyholder_meta)
        self._stack.addWidget(keyholder_page)

        self.apply_theme(theme)
        self._apply_opacity()
        self.adjustSize()

    @property
    def mode(self) -> PipMode:
        return self._mode

    def set_mode(self, mode: PipMode) -> None:
        self._switch_mode(mode, emit=False)

    def _switch_mode(self, mode: PipMode, *, emit: bool) -> None:
        if mode == "autoclicker":
            self._mode = "autoclicker"
            idx = 1
        elif mode == "keyholder":
            self._mode = "keyholder"
            idx = 2
        else:
            self._mode = "macro"
            idx = 0
        self._stack.setCurrentIndex(idx)
        self._btn_mode_macro.setProperty("active", "true" if idx == 0 else "false")
        self._btn_mode_clicker.setProperty("active", "true" if idx == 1 else "false")
        self._btn_mode_keyholder.setProperty("active", "true" if idx == 2 else "false")
        _repolish(self._btn_mode_macro)
        _repolish(self._btn_mode_clicker)
        _repolish(self._btn_mode_keyholder)
        self.adjustSize()
        if emit:
            self.mode_switched.emit(self._mode)

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        t = get_tokens(theme)
        self._expand_btn.setIcon(make_icon("expand", t["text_muted"], 14))
        self._refresh_buttons()

    def set_opacity_config(self, opacity_pct: int, auto_fade: bool) -> None:
        self._opacity_pct = max(55, min(100, int(opacity_pct)))
        self._auto_fade = bool(auto_fade)
        self._apply_opacity()

    def _apply_opacity(self) -> None:
        popup_open = (
            self._macro_lib_combo.is_popup_open()
            or self._preset_combo.is_popup_open()
            or self._profile_combo.is_popup_open()
        )
        if popup_open or (self._auto_fade and self._hovered):
            self.setWindowOpacity(1.0)
        else:
            self.setWindowOpacity(self._opacity_pct / 100.0)

    def move_to_safe_position(self, x: int | None, y: int | None) -> None:
        self.adjustSize()
        w = max(320, self.width())
        h = max(120, self.height())

        if x is not None and y is not None:
            candidate = QRect(int(x), int(y), w, h)
            best_geo: QRect | None = None
            best_area = 0
            for screen in QGuiApplication.screens():
                geo = screen.availableGeometry()
                inter = geo.intersected(candidate)
                if inter.width() >= 40 and inter.height() >= 30:
                    area = inter.width() * inter.height()
                    if area > best_area:
                        best_area = area
                        best_geo = geo
            if best_geo is not None:
                clamped_x = max(best_geo.left(), min(int(x), best_geo.right() - w + 1))
                clamped_y = max(best_geo.top(), min(int(y), best_geo.bottom() - h + 1))
                self.move(clamped_x, clamped_y)
                return

        primary = QGuiApplication.primaryScreen()
        if primary is not None:
            geo = primary.availableGeometry()
            self.move(geo.right() - w - 20, geo.top() + 20)
        else:
            self.move(40, 40)

    # --- Sincronização de dados & estado ---

    def set_status_pill(
        self, text: str, state: str, *, pulse_on: bool = False
    ) -> None:
        self._status_pill.setText(text)
        self._status_pill.setProperty("state", state)
        self._status_pill.setProperty("pulse", "on" if pulse_on else "off")
        _repolish(self._status_pill)

    @staticmethod
    def _norm_path(path: str | None) -> str:
        if not path:
            return ""
        try:
            return str(Path(path).resolve()).lower()
        except OSError:
            return str(path).lower()

    def _on_macro_popup_hidden(self) -> None:
        self._apply_opacity()
        if self._pending_macro_library is not None:
            QTimer.singleShot(0, self._flush_pending_macro_library)

    def _flush_pending_macro_library(self) -> None:
        if (
            self._pending_macro_library is None
            or self._macro_lib_combo.is_popup_open()
        ):
            return
        entries, current_name, current_path = self._pending_macro_library
        self._pending_macro_library = None
        self.set_macro_library(
            entries, current_name=current_name, current_path=current_path
        )

    def _on_preset_popup_hidden(self) -> None:
        self._apply_opacity()
        if self._pending_clicker_presets is not None:
            QTimer.singleShot(0, self._flush_pending_clicker_presets)

    def _on_profile_popup_hidden(self) -> None:
        self._apply_opacity()
        if self._pending_profiles is not None:
            QTimer.singleShot(0, self._flush_pending_profiles)

    def _flush_pending_profiles(self) -> None:
        if self._pending_profiles is None or self._profile_combo.is_popup_open():
            return
        profiles, active_id, busy = self._pending_profiles
        self._pending_profiles = None
        self.set_profiles(profiles, active_id, busy=busy)

    def set_profiles(
        self, profiles: list[AppProfile], active_id: str, *, busy: bool = False
    ) -> None:
        if self._profile_combo.is_popup_open():
            self._pending_profiles = (list(profiles), active_id, bool(busy))
            return
        self._pending_profiles = None
        desired = [(p.name, p.id) for p in profiles] or [("Padrão", DEFAULT_PROFILE_ID)]
        active_low = str(active_id or DEFAULT_PROFILE_ID).strip().lower()
        sel_idx = 0
        for idx, (_name, pid) in enumerate(desired):
            if pid.lower() == active_low:
                sel_idx = idx
                break
        current_items = [
            (self._profile_combo.itemText(i), str(self._profile_combo.itemData(i) or ""))
            for i in range(self._profile_combo.count())
        ]
        if current_items != desired or self._profile_combo.currentIndex() != sel_idx:
            self._profile_combo.blockSignals(True)
            if current_items != desired:
                self._profile_combo.clear()
                for label, data in desired:
                    self._profile_combo.addItem(label, data)
            self._profile_combo.setCurrentIndex(sel_idx)
            self._profile_combo.blockSignals(False)
        self._profile_combo.setEnabled(not busy)

    def _on_profile_activated(self, index: int) -> None:
        prof_id = str(self._profile_combo.itemData(index) or DEFAULT_PROFILE_ID)
        self.profile_selected.emit(prof_id)

    def _flush_pending_clicker_presets(self) -> None:
        if (
            self._pending_clicker_presets is None
            or self._preset_combo.is_popup_open()
        ):
            return
        presets, active_name = self._pending_clicker_presets
        self._pending_clicker_presets = None
        self.set_clicker_presets(presets, active_name=active_name)

    def set_macro_library(
        self,
        entries: list[LibraryMacroEntry],
        *,
        current_name: str,
        current_path: str | None = None,
    ) -> None:
        if self._macro_lib_combo.is_popup_open():
            self._pending_macro_library = (list(entries), current_name, current_path)
            return
        self._pending_macro_library = None

        norm_current = self._norm_path(current_path)
        entry_items: list[tuple[str, str]] = []
        matched_idx = -1
        for idx, entry in enumerate(entries):
            pstr = str(entry.path)
            if entry.favorite or entry.category:
                fav_prefix = "★ " if entry.favorite else ""
                cat_prefix = f"[{entry.category}] " if entry.category else ""
                label = f"{fav_prefix}{cat_prefix}{entry.name}"
            else:
                label = entry.name
            entry_items.append((label, pstr))
            if norm_current and self._norm_path(pstr) == norm_current:
                matched_idx = idx

        if matched_idx >= 0:
            desired = entry_items
            sel_idx = matched_idx
        else:
            desired = [(current_name or "Nova Macro", ""), *entry_items]
            sel_idx = 0

        current_items = [
            (self._macro_lib_combo.itemText(i), str(self._macro_lib_combo.itemData(i) or ""))
            for i in range(self._macro_lib_combo.count())
        ]
        if current_items != desired or self._macro_lib_combo.currentIndex() != sel_idx:
            self._macro_lib_combo.blockSignals(True)
            if current_items != desired:
                self._macro_lib_combo.clear()
                for label, data in desired:
                    self._macro_lib_combo.addItem(label, data)
            self._macro_lib_combo.setCurrentIndex(sel_idx)
            self._macro_lib_combo.blockSignals(False)

    def set_macro_state(
        self,
        *,
        recording: bool,
        playback_state: PlaybackState,
        infinite_repeat: bool,
        has_events: bool,
        countdown_kind: str | None = None,
        countdown_left: int = 0,
        any_busy: bool = False,
    ) -> None:
        self._recording = recording
        self._playback_state = playback_state
        self._countdown_kind = countdown_kind
        self._countdown_left = countdown_left
        self._any_busy = bool(any_busy)

        playing_active = playback_state != "idle"
        macro_active = recording or playing_active or (countdown_kind is not None)
        other_active = self._any_busy and not macro_active
        busy = macro_active or other_active

        self._rec_btn.setEnabled(
            (not playing_active)
            and (not other_active)
            and (countdown_kind in (None, "record"))
        )
        self._play_btn.setEnabled(
            (not recording)
            and (not other_active)
            and (countdown_kind in (None, "play"))
            and (playing_active or countdown_kind == "play" or has_events)
        )
        self._macro_lib_combo.setEnabled(not busy)

        self._inf_btn.blockSignals(True)
        self._inf_btn.setChecked(bool(infinite_repeat))
        self._inf_btn.setEnabled(not busy)
        self._inf_btn.blockSignals(False)

        self._refresh_buttons()

    def set_macro_telemetry(self, text: str) -> None:
        self._macro_meta.setText(text)

    def set_clicker_presets(
        self, presets: list[AutoClickerPreset], *, active_name: str = ""
    ) -> None:
        if self._preset_combo.is_popup_open():
            self._pending_clicker_presets = (list(presets), active_name)
            return
        self._pending_clicker_presets = None

        desired: list[tuple[str, str]] = [("Personalizado", "")]
        sel = 0
        for p in presets:
            desired.append((p.name, p.name))
            if active_name and p.name == active_name:
                sel = len(desired) - 1

        current_items = [
            (self._preset_combo.itemText(i), str(self._preset_combo.itemData(i) or ""))
            for i in range(self._preset_combo.count())
        ]
        if current_items != desired or self._preset_combo.currentIndex() != sel:
            self._preset_combo.blockSignals(True)
            if current_items != desired:
                self._preset_combo.clear()
                for label, data in desired:
                    self._preset_combo.addItem(label, data)
            self._preset_combo.setCurrentIndex(sel)
            self._preset_combo.blockSignals(False)

    def set_clicker_state(
        self,
        *,
        state: ClickerState,
        config: AutoClickerConfig,
        clicks: int,
        target_label: str,
        any_busy: bool = False,
    ) -> None:
        self._clicker_state = state
        clicker_active = state != "idle"
        other_active = bool(any_busy) and not clicker_active
        self._preset_combo.setEnabled(not clicker_active and not other_active)
        self._clicker_btn.setEnabled(clicker_active or not other_active)
        hold_tag = " (Hold)" if config.activation_mode == "hold" else ""
        self._clicker_summary.setText(f"{config.summary_label()}{hold_tag}")
        is_clamped = config.click_type != "hold" and config.is_interval_clamped
        self._clicker_summary.setProperty("clamped", "true" if is_clamped else "false")
        self._clicker_summary.setToolTip(CLAMPED_INTERVAL_TOOLTIP if is_clamped else "")
        _repolish(self._clicker_summary)
        self._clicks_badge.setText(str(clicks))
        pos_txt = (
            tr("pip.meta_keyboard")
            if config.target_kind == "keyboard"
            else (
                f"{config.fixed_x}, {config.fixed_y}"
                if config.position_mode == "fixed"
                else tr("pip.meta_cursor")
            )
        )
        self._clicker_meta.setText(
            tr("pip.meta_target", target=target_label, detail=pos_txt)
        )
        self._refresh_buttons()

    def set_clicker_clicks(self, clicks: int) -> None:
        self._clicks_badge.setText(str(clicks))

    def update_keyholder_view(
        self, *, active_count: int, total_slots: int, state: str
    ) -> None:
        self._keyholder_active_count = max(0, int(active_count))
        self._keyholder_total_slots = max(0, int(total_slots))
        self._keyholder_state = str(state or "idle")
        self._keyholder_summary.setText(
            tr(
                "keyholder.active_count",
                active=self._keyholder_active_count,
                total=self._keyholder_total_slots,
            )
        )
        self._keyholder_badge.setText(
            f"{self._keyholder_active_count}/{self._keyholder_total_slots}"
        )
        if self._keyholder_state == "paused_focus":
            self._keyholder_meta.setText(tr("keyholder.status_paused_focus"))
        elif self._keyholder_state == "paused_user":
            self._keyholder_meta.setText(tr("keyholder.status_paused_key"))
        elif self._keyholder_state == "running" or self._keyholder_active_count > 0:
            self._keyholder_meta.setText(tr("keyholder.status_holding"))
        else:
            self._keyholder_meta.setText(tr("keyholder.status_idle"))
        self._refresh_buttons()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(tr("pip.window_title"))
        self._btn_mode_macro.setText(tr("pip.mode_macro"))
        self._btn_mode_clicker.setText(tr("pip.mode_clicker"))
        self._btn_mode_keyholder.setText(tr("pip.mode_keyholder"))
        self._expand_btn.setToolTip(tr("pip.expand_tooltip"))
        self._macro_lib_combo.setToolTip(tr("pip.macro_combo_tooltip"))
        self._profile_combo.setToolTip(tr("profiles.active_label"))
        self._preset_combo.blockSignals(True)
        if self._preset_combo.count() > 0:
            self._preset_combo.setItemText(0, tr("common.custom"))
        self._preset_combo.blockSignals(False)
        self.update_keyholder_view(
            active_count=self._keyholder_active_count,
            total_slots=self._keyholder_total_slots,
            state=self._keyholder_state,
        )
        self._refresh_buttons()

    def _refresh_buttons(self) -> None:
        t = get_tokens(self._theme)

        if self._countdown_kind == "record":
            self._rec_btn.setProperty("state", "countdown")
            self._rec_btn.setText(
                tr("macro.cancel_countdown", seconds=self._countdown_left)
            )
            self._rec_btn.setIcon(make_icon("stop", "#FFFFFF", 13))
        elif self._recording:
            self._rec_btn.setProperty("state", "recording")
            self._rec_btn.setText(tr("macro.stop"))
            self._rec_btn.setIcon(make_icon("stop", "#FFFFFF", 13))
        else:
            self._rec_btn.setProperty("state", "idle")
            self._rec_btn.setText(tr("macro.record"))
            self._rec_btn.setIcon(make_icon("record", t["danger"], 13))
        _repolish(self._rec_btn)

        if self._countdown_kind == "play":
            self._play_btn.setProperty("state", "playing")
            self._play_btn.setText(
                tr("macro.cancel_countdown", seconds=self._countdown_left)
            )
            self._play_btn.setIcon(make_icon("stop", "#FFFFFF", 13))
        elif self._playback_state == "running":
            self._play_btn.setProperty("state", "playing")
            self._play_btn.setText(tr("macro.stop"))
            self._play_btn.setIcon(make_icon("stop", "#FFFFFF", 13))
        elif self._playback_state == "paused_focus":
            self._play_btn.setProperty("state", "paused_focus")
            self._play_btn.setText(tr("clicker.stop_focus"))
            self._play_btn.setIcon(make_icon("stop", "#FFFFFF", 13))
        elif self._playback_state == "paused_user":
            self._play_btn.setProperty("state", "paused_user")
            self._play_btn.setText(tr("macro.resume"))
            self._play_btn.setIcon(make_icon("play", "#FFFFFF", 13))
        else:
            self._play_btn.setProperty("state", "idle")
            self._play_btn.setText(tr("macro.play"))
            self._play_btn.setIcon(make_icon("play", t["accent_fg"], 13))
        _repolish(self._play_btn)

        inf_color = t["accent_fg"] if self._inf_btn.isChecked() else t["text_muted"]
        self._inf_btn.setIcon(make_icon("infinity", inf_color, 15))

        if self._clicker_state == "running":
            self._clicker_btn.setProperty("state", "running")
            self._clicker_btn.setText(tr("clicker.stop"))
            self._clicker_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        elif self._clicker_state == "paused_focus":
            self._clicker_btn.setProperty("state", "paused_focus")
            self._clicker_btn.setText(tr("clicker.stop_focus"))
            self._clicker_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        elif self._clicker_state == "paused_user":
            self._clicker_btn.setProperty("state", "paused_user")
            self._clicker_btn.setText(tr("clicker.resume"))
            self._clicker_btn.setIcon(make_icon("play", "#FFFFFF", 14))
        else:
            self._clicker_btn.setProperty("state", "idle")
            self._clicker_btn.setText(tr("clicker.start"))
            self._clicker_btn.setIcon(make_icon("play", t["accent_fg"], 14))
        _repolish(self._clicker_btn)

        kh_active = (
            self._keyholder_state != "idle" or self._keyholder_active_count > 0
        )
        if self._keyholder_state == "paused_focus":
            self._keyholder_btn.setProperty("state", "paused_focus")
            self._keyholder_btn.setText(tr("keyholder.stop_all"))
            self._keyholder_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        elif self._keyholder_state == "paused_user":
            self._keyholder_btn.setProperty("state", "paused_user")
            self._keyholder_btn.setText(tr("keyholder.stop_all"))
            self._keyholder_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        elif kh_active:
            self._keyholder_btn.setProperty("state", "running")
            self._keyholder_btn.setText(tr("keyholder.stop_all"))
            self._keyholder_btn.setIcon(make_icon("stop", "#FFFFFF", 14))
        else:
            self._keyholder_btn.setProperty("state", "idle")
            self._keyholder_btn.setText(tr("keyholder.start_all"))
            self._keyholder_btn.setIcon(make_icon("play", t["accent_fg"], 14))
        _repolish(self._keyholder_btn)

    # --- Handlers internos & Drag / Auto-fade ---

    def _on_inf_toggled(self, checked: bool) -> None:
        self._refresh_buttons()
        self.infinity_toggled.emit(checked)

    def _on_library_activated(self, index: int) -> None:
        path = str(self._macro_lib_combo.itemData(index) or "")
        if path:
            self.library_macro_selected.emit(path)

    def _on_preset_activated(self, index: int) -> None:
        name = str(self._preset_combo.itemData(index) or "")
        if name:
            self.preset_selected.emit(name)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._apply_opacity()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._apply_opacity()
        super().leaveEvent(event)

    def _is_interactive_child_at(self, pos: QPoint) -> bool:
        child = self.childAt(pos)
        while child is not None and child is not self:
            if isinstance(child, (QComboBox, QAbstractButton)):
                return True
            child = child.parentWidget()
        return False

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._is_interactive_child_at(event.position().toPoint()):
                super().mousePressEvent(event)
                return
            self._drag_offset = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and (
            event.buttons() & Qt.MouseButton.LeftButton
        ):
            target_pos = event.globalPosition().toPoint() - self._drag_offset
            self.move(target_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._allow_close:
            event.ignore()
            self.expand_requested.emit(self._mode)
            return
        super().closeEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            self._drag_offset = None
            pos = self.pos()
            self.position_changed.emit(pos.x(), pos.y())
            event.accept()
            return
        super().mouseReleaseEvent(event)
