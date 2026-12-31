"""Janela principal do Macker v2.2: layout mínimo blindado, pasta macros/, PiP contextual e Pin."""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from PySide6.QtCore import (
    QFileSystemWatcher,
    QMimeData,
    QObject,
    QPoint,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QDesktopServices,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QKeySequence,
    QResizeEvent,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from macker import __version__
from macker.core import (
    AntiAfkService,
    AutoClickerService,
    ClickerState,
    DryRunInputBackend,
    GlobalHotkeyManager,
    KeyHolderService,
    KeyHolderState,
    LibraryMacroEntry,
    MacroEditorService,
    MacroPlayerService,
    MacroPlaylistPlayer,
    MacroRecorderService,
    PlaybackState,
    ProfileWatcherService,
    SleepTimerService,
    UpdateCheckResult,
    UpdateService,
    UsageStatsService,
    UserInputGuard,
    create_diagnostic_bundle,
    create_library_category,
    delete_library_macro,
    duplicate_library_macro,
    ensure_macros_dir,
    get_default_log_path,
    list_library_categories,
    list_library_macros,
    load_config,
    load_library_meta,
    load_macro,
    load_macro_from_library,
    migrate_legacy_macros,
    move_library_macro,
    play_feedback_tone,
    rename_library_macro,
    save_config,
    save_library_meta,
    save_macro_to_library,
)
from macker.core.i18n import (
    LANGUAGE_LABELS,
    VALID_LANGUAGES,
    normalize_language,
    set_language,
    tr,
)
from macker.core.library import (
    display_name_from_path,
    is_supported_macro_file,
    sanitize_macro_filename,
)
from macker.core.storage import (
    get_default_config_path,
    get_default_library_meta_path,
    save_macro,
)
from macker.models import (
    DEFAULT_PROFILE_ID,
    AntiAfkConfig,
    AppConfig,
    AppProfile,
    AutoClickerConfig,
    CustomThemeSpec,
    DynamicHotkeyBinding,
    HotkeyConfig,
    HumanizationConfig,
    KeyHolderConfig,
    MacroDocument,
    MacroPlaylist,
    PipMode,
    SleepTimerConfig,
    TargetLostAction,
    TargetWindowConfig,
)
from macker.native import (
    CursorLockManager,
    StartupManager,
    TargetWindowStatus,
    Win32HookManager,
    Win32InputSimulator,
    Win32PixelReader,
    WindowInfo,
    apply_titlebar_theme,
    focus_target_window,
    get_client_origin_and_size,
    get_foreground_window_info,
    inspect_target_window_status,
    is_running_as_admin,
    is_vk_physically_down,
    list_visible_windows,
    panic_unstick_all,
    restart_as_admin,
)
from macker.native.win32_hooks import RawKeyboardEvent, RawMouseEvent
from macker.native.win32_types import get_key_name, is_modifier_vk
from macker.ui.autoclicker_tab import AutoClickerTab
from macker.ui.click_points_overlay import ClickPointsOverlay
from macker.ui.command_palette import (
    CommandItem,
    CommandPaletteDialog,
    CommandRegistry,
)
from macker.ui.dry_run_overlay import DryRunOverlay
from macker.ui.flow_layout import FlowContainer
from macker.ui.keyholder_tab import KeyHolderTab
from macker.ui.keystroke_osd import KeystrokeOsdOverlay
from macker.ui.live_hud import LiveHudOverlay
from macker.ui.macro_tab import MacroTab
from macker.ui.mini_pip_window import MiniPipWindow
from macker.ui.onboarding_dialog import OnboardingDialog
from macker.ui.position_picker_overlay import PositionPickerOverlay
from macker.ui.settings_tab import ProfileEditDialog, SettingsTab
from macker.ui.stable_combo import StableComboBox
from macker.ui.target_border_overlay import TargetBorderOverlay
from macker.ui.update_dialog import UpdateDialog
from macker.ui.theme import (
    ThemeName,
    build_stylesheet,
    get_tokens,
    is_dark_theme,
    list_themes,
    load_app_icon,
    make_icon,
    normalize_theme,
    register_custom_themes,
)
from macker.ui.theme_editor_dialog import ThemeEditorDialog

_logger = logging.getLogger(__name__)


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class _SignalBridge(QObject):
    """Ponte thread-safe entre hooks/workers e a UI principal Qt."""

    record_toggle_requested = Signal()
    play_toggle_requested = Signal()
    autoclicker_toggle_requested = Signal()
    emergency_stop_requested = Signal()
    player_state_changed = Signal(str)
    playback_progress_ms = Signal(object)
    autoclicker_state_changed = Signal(str)
    ipc_command_requested = Signal(str, str)
    user_input_triggered = Signal(str, str)
    update_check_finished = Signal(object, bool)
    autoclicker_hold_start_requested = Signal()
    autoclicker_hold_stop_requested = Signal()
    play_hold_start_requested = Signal()
    play_hold_stop_requested = Signal()
    dynamic_hotkey_triggered = Signal(object)
    dynamic_hotkey_hold_started = Signal(object)
    dynamic_hotkey_hold_stopped = Signal(object)
    keyholder_state_changed = Signal(str)
    keyholder_snapshot_changed = Signal(object)
    target_lost_occurred = Signal(str, str)
    hook_error_occurred = Signal(str)
    playlist_state_changed = Signal(str)
    playlist_step_changed = Signal(int, str, str)
    profile_watch_matched = Signal(str)
    anti_afk_state_changed = Signal(str)
    sleep_timer_triggered = Signal(str)
    ipc_request_queued = Signal(object)
    osd_key_event = Signal(object)
    osd_mouse_event = Signal(object)
    dry_run_player_state_changed = Signal(str)
    dry_run_clicker_state_changed = Signal(str)


class MainWindow(QMainWindow):
    """Janela principal responsiva do Macker v2.1 com Modo PiP contextual."""

    PAGE_TITLES = ("Macro", "Auto Clicker", "Key Holder", "Configurações")
    _RAIL_COMPACT_BREAKPOINT = 960

    def __init__(
        self,
        *,
        enable_hooks: bool = True,
        initial_macro_file: Path | None = None,
        is_restarting: bool = False,
        on_release_single_instance: Callable[[], None] | None = None,
        on_reacquire_single_instance: Callable[[], None] | None = None,
        start_minimized: bool = False,
        headless: bool = False,
        startup_manager: StartupManager | None = None,
    ) -> None:
        super().__init__()
        self._enable_hooks = enable_hooks
        self._start_minimized = bool(start_minimized)
        self._headless = bool(headless)
        self._startup_manager: StartupManager | None = startup_manager
        self._shutting_down_event = threading.Event()
        self._ipc_req_lock = threading.Lock()
        self._pending_ipc_requests: list[tuple[dict[str, Any], threading.Event, dict[str, Any]]] = []
        self._initial_macro_file = Path(initial_macro_file) if initial_macro_file else None
        self._had_initial_macro_file = self._initial_macro_file is not None
        self._is_restarting = bool(is_restarting)
        self._onboarding_checked = False
        self._update_cancel_event = threading.Event()
        self._update_check_in_progress = False
        self._update_service = UpdateService()
        self._on_release_single_instance = on_release_single_instance
        self._on_reacquire_single_instance = on_reacquire_single_instance
        self._config: AppConfig = load_config()
        set_language(self._config.language)
        register_custom_themes(self._config.custom_themes)
        self._theme: ThemeName = normalize_theme(self._config.theme)
        self._current_macro_path: Path | None = None
        self._macros_dir: Path | None = None
        self._library_meta = load_library_meta()
        self._usage_stats = UsageStatsService()
        self._pending_library_watcher_refresh = False
        self._force_quit = False
        self._last_playback_progress_ms: int | None = None
        self._player_run_start_mono: float | None = None
        self._player_run_clicks_per_cycle = 0
        self._player_run_keys_per_cycle = 0
        self._player_run_cycles_seen = 0
        self._clicker_run_start_mono: float | None = None
        self._clicker_run_is_keyboard = False
        self._last_clicker_clicks_recorded = 0
        self._pixel_pick_callbacks: (
            tuple[Callable[[int, int, int, int, int], None], Callable[[], None]] | None
        ) = None
        self._osd_listeners_attached = False
        self._osd_active_modifiers: dict[int, str] = {}
        self._dry_run_kind: Literal["none", "macro", "autoclicker"] = "none"
        self._tray_menu: QMenu | None = None

        self._countdown_kind: str | None = None
        self._countdown_left = 0
        self._recording_append_mode = False
        self._visible_windows: list[WindowInfo] = []
        self._library_entries: list[LibraryMacroEntry] = []
        self._pending_target_refresh: bool | None = None
        self._pending_profile_refresh = False
        self._effective_hotkeys = HotkeyConfig.from_dict(self._config.hotkeys.to_dict())
        self._is_capturing_key = False
        self._palette_open = False
        self._command_registry = CommandRegistry()

        self._rail_user_override: bool | None = None
        self._rail_compact = False
        self._pip_active = False
        self._rec_pulse_on = False
        self._current_pill_text = "PRONTO"
        self._current_pill_state = "idle"

        self._icon = load_app_icon()
        self.setWindowIcon(self._icon)
        self.setAcceptDrops(True)
        self.resize(1040, 700)
        self.setMinimumSize(680, 480)

        # Camada nativa + Core
        self._bridge = _SignalBridge()
        self._input_simulator = Win32InputSimulator()
        self._hook_manager = Win32HookManager(
            on_hook_error=self._bridge.hook_error_occurred.emit
        )
        self._editor = MacroEditorService(
            MacroDocument(capture_filters=self._config.capture_filters)
        )
        self._recorder = MacroRecorderService(hook_manager=self._hook_manager)
        self._user_input_guard = UserInputGuard(
            hook_manager=self._hook_manager,
            on_trigger=self._on_user_input_guard_triggered,
        )
        safe_real_input = (
            self._enable_hooks
            and QApplication.platformName().lower() != "offscreen"
        )
        self._pixel_reader: Win32PixelReader | None = (
            Win32PixelReader() if safe_real_input else None
        )
        self._raw_client_origin_fn: Callable[[int], tuple[int, int, int, int] | None] | None = (
            get_client_origin_and_size if safe_real_input else None
        )
        self._client_origin_fn: Callable[[int], tuple[int, int] | None] | None = (
            (lambda hwnd: (res[0], res[1]) if (res := get_client_origin_and_size(hwnd)) is not None else None)
            if safe_real_input
            else None
        )
        self._player = MacroPlayerService(
            input_backend=self._input_simulator,
            on_state_changed=self._bridge.player_state_changed.emit,
            on_app_mouse_move=self._user_input_guard.notify_app_mouse_move,
            on_progress_ms=self._bridge.playback_progress_ms.emit,
            pixel_reader=self._pixel_reader,
            client_origin_fn=self._client_origin_fn,
            macros_dir=self._macros_dir,
        )
        self._playlist_player = MacroPlaylistPlayer(
            self._player,
            macros_dir=self._macros_dir,
            on_step_changed=self._bridge.playlist_step_changed.emit,
            on_state_changed=self._bridge.playlist_state_changed.emit,
        )
        self._cursor_lock = CursorLockManager(
            clip_fn=(None if safe_real_input else (lambda _rect: True)),
            unclip_fn=(None if safe_real_input else (lambda: None)),
            hook_move_suppress_fn=(
                self._set_cursor_lock_move_suppress if safe_real_input else None
            ),
        )
        self._autoclicker = AutoClickerService(
            input_backend=self._input_simulator,
            on_state_changed=self._bridge.autoclicker_state_changed.emit,
            on_app_mouse_move=self._user_input_guard.notify_app_mouse_move,
            cursor_lock=self._cursor_lock,
            target_status_checker=(
                self._inspect_target_status if self._enable_hooks else None
            ),
            on_target_lost=self._bridge.target_lost_occurred.emit,
            client_origin_fn=self._client_origin_fn,
        )
        # Dry-Run: backend isolado com 0 chamadas a SendInput / Win32InputSimulator
        self._dry_run_backend = DryRunInputBackend()
        self._dry_run_player = MacroPlayerService(
            input_backend=self._dry_run_backend,
            on_state_changed=self._bridge.dry_run_player_state_changed.emit,
            on_progress_ms=self._bridge.playback_progress_ms.emit,
            macros_dir=self._macros_dir,
        )
        self._dry_run_clicker = AutoClickerService(
            input_backend=self._dry_run_backend,
            on_state_changed=self._bridge.dry_run_clicker_state_changed.emit,
        )
        self._profile_watcher = ProfileWatcherService(
            profiles_provider=lambda: list(self._config.profiles),
            active_profile_provider=lambda: self._config.active_profile_id,
            can_switch_fn=lambda: not self._is_any_operation_active(),
            on_profile_match=self._bridge.profile_watch_matched.emit,
            poll_interval_ms=self._config.profile_switch_poll_ms,
        )
        self._anti_afk = AntiAfkService(
            self._input_simulator,
            is_busy_fn=self._is_any_operation_active,
            on_state_changed=self._bridge.anti_afk_state_changed.emit,
        )
        self._sleep_timer = SleepTimerService(
            on_trigger=self._bridge.sleep_timer_triggered.emit,
        )
        self._keyholder = KeyHolderService(
            self._input_simulator,
            config=self._config.key_holder,
            target_window=self._config.target_window,
            key_state_fn=(is_vk_physically_down if self._enable_hooks else None),
            target_status_checker=(
                self._inspect_target_status if self._enable_hooks else None
            ),
            on_state_changed=self._bridge.keyholder_state_changed.emit,
            on_snapshot_changed=self._bridge.keyholder_snapshot_changed.emit,
            on_target_lost=self._bridge.target_lost_occurred.emit,
        )
        self._hotkeys = GlobalHotkeyManager(
            hook_manager=self._hook_manager,
            config=self._config.hotkeys,
        )
        self._hotkeys.set_callbacks(
            on_record_toggle=self._bridge.record_toggle_requested.emit,
            on_play_toggle=self._bridge.play_toggle_requested.emit,
            on_autoclicker_toggle=self._bridge.autoclicker_toggle_requested.emit,
            on_emergency_stop=self._bridge.emergency_stop_requested.emit,
            is_operation_active=self._is_any_operation_active,
            on_autoclicker_hold_start=self._bridge.autoclicker_hold_start_requested.emit,
            on_autoclicker_hold_stop=self._bridge.autoclicker_hold_stop_requested.emit,
            on_play_hold_start=self._bridge.play_hold_start_requested.emit,
            on_play_hold_stop=self._bridge.play_hold_stop_requested.emit,
            on_dynamic_trigger=self._bridge.dynamic_hotkey_triggered.emit,
            on_dynamic_hold_start=self._bridge.dynamic_hotkey_hold_started.emit,
            on_dynamic_hold_stop=self._bridge.dynamic_hotkey_hold_stopped.emit,
        )
        self._hotkeys.set_dynamic_bindings(self._config.dynamic_hotkeys)
        self._active_dyn_macro_id: str | None = None
        self._active_dyn_preset_id: str | None = None
        self._active_dyn_slot_holds: dict[str, str] = {}

        # Timers (debounce de config, polling leve, pulso REC e contagem regressiva)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(300)
        self._save_timer.timeout.connect(self._flush_config_to_disk)

        self._ui_poll_timer = QTimer(self)
        self._ui_poll_timer.setInterval(70)
        self._ui_poll_timer.timeout.connect(self._on_ui_poll_tick)

        self._rec_pulse_timer = QTimer(self)
        self._rec_pulse_timer.setInterval(480)
        self._rec_pulse_timer.timeout.connect(self._on_rec_pulse_tick)

        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(1000)
        self._countdown_timer.timeout.connect(self._on_countdown_tick)

        self._macros_watcher = QFileSystemWatcher(self)
        self._macros_watcher.directoryChanged.connect(self._on_macros_dir_changed)
        self._macros_watch_debounce = QTimer(self)
        self._macros_watch_debounce.setSingleShot(True)
        self._macros_watch_debounce.setInterval(150)
        self._macros_watch_debounce.timeout.connect(self._on_macros_watcher_debounced)

        self._watchdog_timer = QTimer(self)
        self._watchdog_timer.setInterval(5000)
        self._watchdog_timer.timeout.connect(self._on_watchdog_tick)

        self._sleep_ui_timer = QTimer(self)
        self._sleep_ui_timer.setInterval(1000)
        self._sleep_ui_timer.timeout.connect(self._refresh_sleep_timer_ui)

        self._dry_run_poll_timer = QTimer(self)
        self._dry_run_poll_timer.setInterval(33)
        self._dry_run_poll_timer.timeout.connect(self._on_dry_run_poll_tick)

        # Overlays e PiP contextual
        self._hud = LiveHudOverlay(theme=self._theme)
        self._pip = MiniPipWindow(theme=self._theme)
        self._picker_overlay = PositionPickerOverlay()
        self._picker_overlay.position_picked.connect(self._on_position_picked)
        self._picker_overlay.color_picked.connect(self._on_pixel_color_picked)
        self._picker_overlay.cancelled.connect(self._on_position_pick_cancelled)
        self._keystroke_osd = KeystrokeOsdOverlay(theme=self._theme)
        self._click_points_overlay = ClickPointsOverlay(theme=self._theme)
        self._target_border_overlay = TargetBorderOverlay(theme=self._theme)
        self._dry_run_overlay = DryRunOverlay(theme=self._theme)

        self._build_ui()
        self._register_command_palette_providers()
        self._palette_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self._palette_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._palette_shortcut.activated.connect(
            lambda: self.open_command_palette(from_shortcut=True)
        )
        self._connect_signals()
        self._apply_theme(self._theme)
        self._apply_loaded_config()
        self._refresh_target_windows(preserve_saved=True)
        self._init_macros_folder_and_watcher()
        self._sync_profile_combos()
        if self._config.active_profile_id.strip().lower() != DEFAULT_PROFILE_ID:
            self.apply_profile(
                self._config.active_profile_id,
                interactive=False,
                save_config_after=False,
                respect_initial_macro=self._had_initial_macro_file,
            )
        self._setup_tray()
        self._update_window_title()
        self._sync_pip_view()

        if self._config.always_on_top:
            self._apply_always_on_top(True)

        if enable_hooks and not self._hook_manager.start():
            self._on_hook_error(
                self._hook_manager.last_error
                or "Falha ao iniciar hooks globais Win32."
            )
        if self._enable_hooks:
            self._watchdog_timer.start()
        self._refresh_diagnostics_panel()
        self._refresh_dynamic_hotkey_targets()
        self._clicker_tab.set_client_origin_fn(self._raw_client_origin_fn)
        self._clicker_tab.set_target_window(self._config.target_window)
        self._macro_tab.set_macros_dir(self._macros_dir)
        self._macro_tab.set_pack_paths(
            macros_dir=self._macros_dir,
            config_path=get_default_config_path(),
            library_meta_path=get_default_library_meta_path(),
        )
        self._macro_tab.set_current_macro_path(self._current_macro_path)
        self._settings_tab.set_anti_afk_running(self._anti_afk.is_running)
        self._refresh_sleep_timer_ui()
        self._apply_overlay_config()
        self._refresh_usage_stats_ui()

        if self._enable_hooks and self._config.auto_switch_profile_on_focus:
            self._profile_watcher.start()
        if self._enable_hooks and self._config.anti_afk.enabled:
            self._anti_afk.start(
                self._config.anti_afk, target_window=self._config.target_window
            )

        if (
            self._enable_hooks
            and QApplication.platformName().lower() != "offscreen"
            and not self._headless
            and not self._start_minimized
            and self._config.check_updates_on_startup
        ):
            QTimer.singleShot(1500, lambda: self._start_update_check(manual=False))

    def _inspect_target_status(self, target: TargetWindowConfig) -> TargetWindowStatus:
        return inspect_target_window_status(target, get_foreground_window_info())

    def _is_real_input_allowed(self) -> bool:
        return (
            self._enable_hooks
            and QApplication.platformName().lower() != "offscreen"
        )

    def _set_cursor_lock_move_suppress(self, suppress: bool) -> None:
        if not self._enable_hooks:
            return
        try:
            snap = self._hook_manager._swallow_snapshot
            self._hook_manager.set_swallow_rules(
                snap[0],
                snap[1],
                wheel_up_mods=snap[2],
                wheel_down_mods=snap[3],
                suppress_physical_mouse_move=bool(suppress),
            )
        except Exception as exc:
            _logger.debug("Falha ao ajustar suppress_physical_mouse_move: %s", exc)

    def _is_dry_run_active(self) -> bool:
        return (
            self._dry_run_kind != "none"
            or self._dry_run_player.is_playing
            or self._dry_run_clicker.is_running
        )

    def _is_any_operation_active(self) -> bool:
        return (
            self._recorder.is_recording
            or self._player.is_playing
            or self._playlist_player.is_running
            or self._autoclicker.is_running
            or self._keyholder.is_running
            or self._is_dry_run_active()
            or self._countdown_kind is not None
            or self._picker_overlay.isVisible()
        )

    def _dialog_parent(self) -> QWidget:
        return self._pip if (self._pip_active and self._pip.isVisible()) else self

    @staticmethod
    def _same_path(a: Path | None, b: Path | None) -> bool:
        if a is None or b is None:
            return False
        try:
            return Path(a).resolve() == Path(b).resolve()
        except OSError:
            return str(a).lower() == str(b).lower()

    def _hud_anchor_point(self) -> QPoint | None:
        return self.frameGeometry().center() if self.isVisible() else None

    def _sync_busy_states(self) -> None:
        macro_busy = (
            self._recorder.is_recording
            or self._player.is_playing
            or self._playlist_player.is_running
            or (self._countdown_kind is not None)
        )
        clicker_busy = self._autoclicker.is_running
        keyholder_busy = self._keyholder.is_running
        dry_run_busy = self._is_dry_run_active()
        picker_busy = self._picker_overlay.isVisible()
        any_busy = (
            macro_busy
            or clicker_busy
            or picker_busy
            or keyholder_busy
            or dry_run_busy
        )

        self._macro_tab.set_runtime_state(
            recording=self._recorder.is_recording,
            playback_state=self._player.state,
            countdown_kind=self._countdown_kind,
            countdown_left=self._countdown_left,
            external_busy=(clicker_busy or picker_busy or dry_run_busy),
        )
        self._clicker_tab.set_runtime_state(
            self._autoclicker.state,
            other_busy=(macro_busy or picker_busy or dry_run_busy),
        )
        self._macro_tab.set_dry_run_active(self._dry_run_kind == "macro")
        self._clicker_tab.set_dry_run_active(self._dry_run_kind == "autoclicker")
        self._keyholder_tab.set_operations_busy(picker_busy)
        self._settings_tab.set_operations_busy(any_busy)
        if hasattr(self, "_profile_combo"):
            self._profile_combo.setEnabled(not any_busy)
        if not any_busy and self._pending_library_watcher_refresh:
            self._pending_library_watcher_refresh = False
            QTimer.singleShot(0, self._on_macros_watcher_debounced)
        self._sync_pip_view()

    def _stop_active_operations_for_dialog(self) -> None:
        if self._picker_overlay.isVisible():
            self._picker_overlay._finish_close()
            self._hotkeys.resume()
        if self._is_dry_run_active():
            self._stop_dry_run()
        if self._countdown_kind is not None:
            self._countdown_timer.stop()
            self._countdown_kind = None
            self._countdown_left = 0
        if self._recorder.is_recording:
            self._stop_recording()
        if self._playlist_player.is_running:
            self._playlist_player.stop(wait=True)
        if self._player.is_playing:
            self._player.stop(wait=True)
        if self._autoclicker.is_running:
            self._autoclicker.stop(wait=True)
        if self._keyholder.is_running:
            self._keyholder.stop_all(wait=True)
        if self._anti_afk.is_running:
            self._anti_afk.stop(wait=True)
        if self._sleep_timer.is_active:
            self._sleep_timer.stop(wait=True)
            self._sleep_ui_timer.stop()
            self._refresh_sleep_timer_ui()
        if self._profile_watcher.is_running:
            self._profile_watcher.stop(wait=True)
        self._cursor_lock.unlock()
        self._hud.hide()
        self._set_status_pill("PRONTO", "idle")
        self._sync_busy_states()
        self._sync_polling_timer()

    def _build_ui(self) -> None:
        root_widget = QWidget()
        root_widget.setObjectName("centralRoot")
        self._central_root = root_widget
        root_layout = QHBoxLayout(root_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # --- Rail lateral adaptativo ---
        self._sidebar = QFrame()
        self._sidebar.setObjectName("sidebar")
        self._sidebar.setFixedWidth(176)
        side_layout = QVBoxLayout(self._sidebar)
        side_layout.setContentsMargins(10, 12, 10, 12)
        side_layout.setSpacing(4)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(6)
        self._brand_icon_lbl = QLabel()
        self._brand_icon_lbl.setPixmap(self._icon.pixmap(22, 22))
        self._brand_lbl = QLabel("MACKER")
        self._brand_lbl.setObjectName("brandTitle")

        self._rail_toggle_btn = QPushButton()
        self._rail_toggle_btn.setObjectName("railToggleBtn")
        self._rail_toggle_btn.setIconSize(QSize(14, 14))
        self._rail_toggle_btn.setFixedSize(26, 26)
        self._rail_toggle_btn.setToolTip("Recolher / expandir barra lateral")
        self._rail_toggle_btn.clicked.connect(self._toggle_rail_manual)

        brand_row.addWidget(self._brand_icon_lbl)
        brand_row.addWidget(self._brand_lbl)
        brand_row.addStretch(1)
        brand_row.addWidget(self._rail_toggle_btn)
        side_layout.addLayout(brand_row)
        side_layout.addSpacing(12)

        self._nav_buttons: list[QPushButton] = []
        for idx, (label, icon_name) in enumerate(
            (
                (tr("nav.macro"), "macro"),
                (tr("nav.autoclicker"), "clicker"),
                (tr("nav.keyholder"), "keyholder"),
                (tr("nav.settings"), "settings"),
            )
        ):
            btn = QPushButton(f"  {label}")
            btn.setObjectName("navBtn")
            btn.setProperty("active", "true" if idx == 0 else "false")
            btn.setProperty("compact", "false")
            btn.setProperty("iconName", icon_name)
            btn.setProperty("fullLabel", label)
            btn.setToolTip(label)
            btn.setIconSize(QSize(16, 16))
            btn.clicked.connect(lambda _=False, page=idx: self._switch_page(page))
            side_layout.addWidget(btn)
            self._nav_buttons.append(btn)

        side_layout.addStretch(1)

        self._ver_lbl = QLabel(f"v{__version__}")
        self._ver_lbl.setObjectName("mutedLabel")
        self._ver_lbl.setContentsMargins(6, 0, 0, 0)
        side_layout.addWidget(self._ver_lbl)

        root_layout.addWidget(self._sidebar)

        # --- Área principal direita ---
        content_wrap = QWidget()
        content_layout = QVBoxLayout(content_wrap)
        content_layout.setContentsMargins(14, 10, 14, 8)
        content_layout.setSpacing(10)

        # Cabeçalho adaptativo (FlowContainer garante zero sobreposição em janelas estreitas)
        self._header_host = FlowContainer(margin=0, h_spacing=8, v_spacing=6)

        self._page_heading = QLabel(self.PAGE_TITLES[0])
        self._page_heading.setObjectName("pageHeading")
        self._page_heading.setMinimumWidth(110)

        target_box = QWidget()
        tb_lay = QHBoxLayout(target_box)
        tb_lay.setContentsMargins(0, 0, 0, 0)
        tb_lay.setSpacing(6)
        target_lbl = QLabel(tr("header.target_label"))
        target_lbl.setObjectName("mutedLabel")
        target_lbl.setToolTip(tr("header.target_tooltip"))
        self._target_lbl = target_lbl

        self._target_combo = StableComboBox()
        self._target_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._target_combo.setMinimumContentsLength(12)
        self._target_combo.setMinimumWidth(155)
        self._target_combo.setMaximumWidth(235)
        self._target_combo.setMinimumHeight(28)
        self._target_combo.setToolTip(
            "Escolha uma janela específica para pausar automaticamente ao dar Alt+Tab."
        )
        self._target_combo.currentIndexChanged.connect(self._on_target_window_changed)
        self._target_combo.popup_hidden.connect(self._schedule_pending_target_refresh)

        self._refresh_win_btn = QPushButton()
        self._refresh_win_btn.setObjectName("iconToolBtn")
        self._refresh_win_btn.setIconSize(QSize(14, 14))
        self._refresh_win_btn.setFixedWidth(30)
        self._refresh_win_btn.setToolTip("Atualizar lista de janelas abertas")
        self._refresh_win_btn.clicked.connect(
            lambda: self._refresh_target_windows(preserve_saved=True)
        )
        tb_lay.addWidget(target_lbl)
        tb_lay.addWidget(self._target_combo)
        tb_lay.addWidget(self._refresh_win_btn)

        self._pin_btn = QPushButton()
        self._pin_btn.setObjectName("pinBtn")
        self._pin_btn.setCheckable(True)
        self._pin_btn.setIconSize(QSize(14, 14))
        self._pin_btn.setFixedWidth(32)
        self._pin_btn.setToolTip("Sempre no topo (Pin)")
        self._pin_btn.toggled.connect(self._on_pin_toggled)

        self._palette_btn = QPushButton(tr("header.palette_btn"))
        self._palette_btn.setObjectName("pipBtn")
        self._palette_btn.setIconSize(QSize(13, 13))
        self._palette_btn.setToolTip(tr("header.palette_tooltip"))
        self._palette_btn.clicked.connect(
            lambda: self.open_command_palette(from_shortcut=False)
        )

        self._pip_btn = QPushButton("PiP")
        self._pip_btn.setObjectName("pipBtn")
        self._pip_btn.setIconSize(QSize(14, 14))
        self._pip_btn.setToolTip("Recolher para Modo Mínimo flutuante (Picture-in-Picture)")
        self._pip_btn.clicked.connect(lambda: self.enter_pip_mode())

        self._status_pill = QLabel("PRONTO")
        self._status_pill.setObjectName("statusPill")
        self._status_pill.setProperty("state", "idle")
        self._status_pill.setProperty("pulse", "off")

        self._profile_combo = StableComboBox()
        self._profile_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._profile_combo.setMinimumContentsLength(6)
        self._profile_combo.setMinimumWidth(105)
        self._profile_combo.setMaximumWidth(145)
        self._profile_combo.setMinimumHeight(28)
        self._profile_combo.setToolTip(tr("header.profile_tooltip"))
        self._profile_combo.activated.connect(self._on_header_profile_activated)
        self._profile_combo.popup_hidden.connect(self._flush_pending_profile_refresh)

        for w in (
            self._page_heading,
            self._profile_combo,
            target_box,
            self._palette_btn,
            self._pin_btn,
            self._pip_btn,
            self._status_pill,
        ):
            self._header_host.addWidget(w)

        content_layout.addWidget(self._header_host)

        # Páginas empilhadas
        self._stack = QStackedWidget()
        self._macro_tab = MacroTab(
            self._editor,
            hotkey_manager=self._hotkeys,
            use_hook_capture=self._enable_hooks,
            on_key_capture_state_changed=self._on_capture_pause_hotkeys,
            theme=self._theme,
        )
        self._clicker_tab = AutoClickerTab(
            theme=self._theme,
            hotkey_manager=self._hotkeys,
            use_hook_capture=self._enable_hooks,
            on_key_capture_state_changed=self._on_capture_pause_hotkeys,
        )
        self._keyholder_tab = KeyHolderTab(
            theme=self._theme,
            hotkey_manager=self._hotkeys,
            use_hook_capture=self._enable_hooks,
            on_key_capture_state_changed=self._on_capture_pause_hotkeys,
        )
        self._settings_tab = SettingsTab(
            hotkey_manager=self._hotkeys,
            use_hook_capture=self._enable_hooks,
            on_capture_state_changed=self._on_capture_pause_hotkeys,
            theme=self._theme,
        )

        self._stack.addWidget(self._macro_tab)
        self._stack.addWidget(self._clicker_tab)
        self._stack.addWidget(self._keyholder_tab)
        self._stack.addWidget(self._settings_tab)
        content_layout.addWidget(self._stack, 1)

        root_layout.addWidget(content_wrap, 1)
        self.setCentralWidget(root_widget)

        # Barra de status
        status_bar = QStatusBar()
        self.setStatusBar(status_bar)
        status_bar.showMessage(tr("status.ready"))

        self._status_admin_lbl: QLabel | None = None
        self._status_admin_btn: QPushButton | None = None
        if is_running_as_admin():
            self._status_admin_lbl = QLabel(tr("header.admin_badge"))
            self._status_admin_lbl.setStyleSheet("color: #22C55E; font-weight: 600; padding: 0 8px;")
            status_bar.addPermanentWidget(self._status_admin_lbl)
        else:
            self._status_admin_btn = QPushButton(tr("header.elevate_uac"))
            self._status_admin_btn.setObjectName("ghostBtn")
            self._status_admin_btn.setStyleSheet("padding: 2px 8px; font-size: 11px;")
            self._status_admin_btn.clicked.connect(self._on_restart_as_admin)
            status_bar.addPermanentWidget(self._status_admin_btn)

    def _connect_signals(self) -> None:
        self._bridge.record_toggle_requested.connect(
            lambda: self._toggle_recording(from_hotkey=True)
        )
        self._bridge.play_toggle_requested.connect(
            lambda: self._toggle_playback(from_hotkey=True)
        )
        self._bridge.autoclicker_toggle_requested.connect(
            lambda: self._toggle_autoclicker(from_hotkey=True)
        )
        self._bridge.emergency_stop_requested.connect(self._emergency_stop_all)
        self._bridge.player_state_changed.connect(self._on_player_state_changed)
        self._bridge.autoclicker_state_changed.connect(self._on_autoclicker_state_changed)
        self._bridge.ipc_command_requested.connect(self._on_ipc_command)
        self._bridge.user_input_triggered.connect(self._on_user_input_triggered)
        self._bridge.update_check_finished.connect(self._on_update_check_finished)
        self._bridge.autoclicker_hold_start_requested.connect(self._on_autoclicker_hold_start)
        self._bridge.autoclicker_hold_stop_requested.connect(self._on_autoclicker_hold_stop)
        self._bridge.play_hold_start_requested.connect(self._on_play_hold_start)
        self._bridge.play_hold_stop_requested.connect(self._on_play_hold_stop)
        self._bridge.dynamic_hotkey_triggered.connect(self._on_dynamic_hotkey_triggered)
        self._bridge.dynamic_hotkey_hold_started.connect(
            self._on_dynamic_hotkey_hold_start
        )
        self._bridge.dynamic_hotkey_hold_stopped.connect(
            self._on_dynamic_hotkey_hold_stop
        )
        self._bridge.keyholder_state_changed.connect(self._on_keyholder_state_changed)
        self._bridge.keyholder_snapshot_changed.connect(
            self._on_keyholder_snapshot_changed
        )
        self._bridge.target_lost_occurred.connect(self._on_target_lost_occurred)
        self._bridge.hook_error_occurred.connect(self._on_hook_error)
        self._bridge.playlist_state_changed.connect(self._on_playlist_state_changed)
        self._bridge.playlist_step_changed.connect(self._on_playlist_step_changed)
        self._bridge.profile_watch_matched.connect(self._on_profile_watch_matched)
        self._bridge.anti_afk_state_changed.connect(self._on_anti_afk_state_changed)
        self._bridge.sleep_timer_triggered.connect(self._on_sleep_timer_triggered)
        self._bridge.ipc_request_queued.connect(self._on_ipc_request_queued)
        self._bridge.playback_progress_ms.connect(self._on_playback_progress_ms)
        self._bridge.osd_key_event.connect(self._on_osd_key_event)
        self._bridge.osd_mouse_event.connect(self._on_osd_mouse_event)
        self._bridge.dry_run_player_state_changed.connect(
            self._on_dry_run_player_state_changed
        )
        self._bridge.dry_run_clicker_state_changed.connect(
            self._on_dry_run_clicker_state_changed
        )

        # MacroTab
        self._macro_tab.record_requested.connect(self._toggle_recording)
        self._macro_tab.append_record_requested.connect(
            lambda: self._toggle_recording(append=True)
        )
        self._macro_tab.play_requested.connect(self._toggle_playback)
        self._macro_tab.dry_run_requested.connect(self._on_toggle_macro_dry_run)
        self._macro_tab.session_panel_toggled.connect(self._on_session_panel_toggled)
        self._macro_tab.recent_macro_clicked.connect(self._on_open_recent_macro)
        self._macro_tab.reset_stats_requested.connect(self._on_reset_stats_requested)
        self._macro_tab.macro_points_changed.connect(self._on_macro_points_changed)
        self._macro_tab.set_pixel_picker_handler(self._request_pixel_pick_from_dialog)
        self._macro_tab.new_macro_requested.connect(self._on_new_macro)
        self._macro_tab.open_macro_requested.connect(self._on_open_macro)
        self._macro_tab.save_macro_requested.connect(self._on_save_macro)
        self._macro_tab.library_macro_selected.connect(self._on_load_from_library)
        self._macro_tab.duplicate_macro_requested.connect(self._on_duplicate_library_macro)
        self._macro_tab.rename_macro_requested.connect(self._on_rename_library_macro)
        self._macro_tab.delete_macro_requested.connect(self._on_delete_library_macro)
        self._macro_tab.open_macros_folder_requested.connect(self._on_open_macros_folder)
        self._macro_tab.library_filter_changed.connect(self._refresh_macro_library)
        self._macro_tab.favorite_macro_toggled.connect(self._on_toggle_favorite_macro)
        self._macro_tab.edit_macro_tags_requested.connect(self._on_edit_macro_tags)
        self._macro_tab.move_macro_category_requested.connect(
            self._on_move_macro_category
        )
        self._macro_tab.create_category_requested.connect(
            self._on_create_library_category
        )
        self._macro_tab.cards_collapsed_changed.connect(self._on_cards_collapsed_changed)
        self._macro_tab.timeline_view_mode_changed.connect(
            self._on_timeline_view_mode_changed
        )
        self._macro_tab.timeline_snap_changed.connect(self._on_timeline_snap_changed)
        self._macro_tab.inspector_visibility_changed.connect(
            self._on_inspector_visibility_changed
        )
        self._macro_tab.play_from_requested.connect(self._on_play_from_requested)
        self._macro_tab.playlist_play_requested.connect(self._on_playlist_play_requested)
        self._macro_tab.filters_changed.connect(self._schedule_config_save)
        self._macro_tab.document_changed.connect(self._on_document_changed)
        self._macro_tab.status_hint.connect(
            lambda msg: self.statusBar().showMessage(msg, 4000)
        )

        # AutoClickerTab
        self._clicker_tab.toggle_requested.connect(self._toggle_autoclicker)
        self._clicker_tab.dry_run_requested.connect(self._on_toggle_clicker_dry_run)
        self._clicker_tab.overlay_points_changed.connect(
            self._on_autoclicker_overlay_points_changed
        )
        self._clicker_tab.pick_location_requested.connect(self._start_pick_location)
        self._clicker_tab.config_changed.connect(self._on_clicker_config_changed)
        self._clicker_tab.presets_changed.connect(self._on_clicker_presets_changed)

        # KeyHolderTab
        self._keyholder_tab.config_changed.connect(self._on_keyholder_config_changed)
        self._keyholder_tab.slot_toggle_requested.connect(
            self._on_keyholder_slot_toggle
        )
        self._keyholder_tab.slot_active_requested.connect(
            self._on_keyholder_slot_active
        )
        self._keyholder_tab.start_all_requested.connect(self._on_keyholder_start_all)
        self._keyholder_tab.stop_all_requested.connect(self._on_keyholder_stop_all)

        # SettingsTab
        self._settings_tab.hotkeys_changed.connect(self._on_hotkeys_changed)
        self._settings_tab.dynamic_hotkeys_changed.connect(
            self._on_dynamic_hotkeys_changed
        )
        self._settings_tab.target_lost_settings_changed.connect(
            self._on_target_lost_settings_changed
        )
        self._settings_tab.reinstall_hooks_requested.connect(self._on_reinstall_hooks)
        self._settings_tab.panic_flush_requested.connect(self._on_panic_flush)
        self._settings_tab.export_diagnostics_requested.connect(
            self._on_export_diagnostics
        )
        self._settings_tab.theme_changed.connect(self._on_theme_changed)
        self._settings_tab.theme_editor_requested.connect(self.open_theme_editor)
        self._settings_tab.language_changed.connect(self._on_language_changed)
        self._settings_tab.profile_selected.connect(self._on_profile_selected)
        self._settings_tab.profile_create_requested.connect(self._on_create_profile)
        self._settings_tab.profile_edit_requested.connect(self._on_edit_profile)
        self._settings_tab.profile_duplicate_requested.connect(
            self._on_duplicate_profile
        )
        self._settings_tab.profile_rename_requested.connect(self._on_rename_profile)
        self._settings_tab.profile_delete_requested.connect(self._on_delete_profile)
        self._settings_tab.options_changed.connect(self._on_settings_options_changed)
        self._settings_tab.overlay_config_changed.connect(
            self._on_overlay_config_changed
        )
        self._settings_tab.hud_unlock_toggled.connect(self._on_hud_unlock_toggled)
        self._hud.position_changed.connect(self._on_hud_position_changed)
        self._settings_tab.automation_settings_changed.connect(
            self._on_automation_settings_changed
        )
        self._settings_tab.anti_afk_toggle_requested.connect(
            self._on_anti_afk_toggle_requested
        )
        self._settings_tab.sleep_timer_toggle_requested.connect(
            self._on_sleep_timer_toggle_requested
        )
        self._settings_tab.startup_settings_changed.connect(
            self._on_startup_settings_changed
        )
        self._settings_tab.restart_admin_requested.connect(self._on_restart_as_admin)
        self._settings_tab.open_macros_folder_requested.connect(
            self._on_open_macros_folder
        )
        self._settings_tab.open_onboarding_requested.connect(
            lambda: self.open_onboarding_dialog(mark_completed=True)
        )
        self._settings_tab.check_updates_requested.connect(
            lambda: self._start_update_check(manual=True)
        )
        self._settings_tab.status_hint.connect(
            lambda msg: self.statusBar().showMessage(msg, 4000)
        )

        # MiniPipWindow
        self._pip.expand_requested.connect(self.exit_pip_mode)
        self._pip.mode_switched.connect(self._on_pip_mode_switched)
        self._pip.record_requested.connect(self._toggle_recording)
        self._pip.play_requested.connect(lambda: self._toggle_playback(from_pip=True))
        self._pip.infinity_toggled.connect(self._macro_tab.set_infinite_repeat)
        self._pip.library_macro_selected.connect(self._on_load_from_library)
        self._pip.clicker_toggle_requested.connect(
            lambda: self._toggle_autoclicker(from_pip=True)
        )
        self._pip.keyholder_toggle_all_requested.connect(
            self._on_keyholder_toggle_all
        )
        self._pip.preset_selected.connect(self._on_pip_preset_selected)
        self._pip.profile_selected.connect(self._on_profile_selected)
        self._pip.position_changed.connect(self._on_pip_position_changed)

    # --- Navegação & Rail Adaptativo ---

    def _toggle_rail_manual(self) -> None:
        self._rail_user_override = not self._rail_compact
        self._apply_rail_compact(self._rail_user_override)

    def _apply_rail_compact(self, compact: bool) -> None:
        if self._rail_compact == compact:
            return
        self._rail_compact = compact
        self._sidebar.setFixedWidth(58 if compact else 176)
        self._brand_lbl.setVisible(not compact)
        self._brand_icon_lbl.setVisible(not compact)
        self._ver_lbl.setVisible(not compact)

        for btn in self._nav_buttons:
            full_label = str(btn.property("fullLabel"))
            btn.setText("" if compact else f"  {full_label}")
            btn.setProperty("compact", "true" if compact else "false")
            _repolish(btn)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._rail_user_override is None:
            self._apply_rail_compact(
                event.size().width() < self._RAIL_COMPACT_BREAKPOINT
            )
        self._header_host.sync_height()

    def _switch_page(self, index: int) -> None:
        self._settings_tab.cancel_active_captures()
        self._clicker_tab.cancel_key_capture()
        self._keyholder_tab.cancel_active_captures()
        self._stack.setCurrentIndex(index)
        self._page_heading.setText(self.PAGE_TITLES[index])
        if index == 0:
            self._config.pip_last_mode = "macro"
        elif index == 1:
            self._config.pip_last_mode = "autoclicker"
        elif index == 2:
            self._config.pip_last_mode = "keyholder"

        for i, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", "true" if i == index else "false")
            _repolish(btn)
        self._update_nav_icons()

    def _update_nav_icons(self) -> None:
        t = get_tokens(self._theme)
        for btn in self._nav_buttons:
            active = btn.property("active") == "true"
            color = t["text"] if active else t["text_muted"]
            icon_name = str(btn.property("iconName"))
            btn.setIcon(make_icon(icon_name, color, 16))

    # --- Modo Mínimo Picture-in-Picture (PiP) Contextual ---

    def _resolve_pip_mode_for_current_tab(self) -> PipMode:
        idx = self._stack.currentIndex()
        if idx == 0:
            return "macro"
        if idx == 1:
            return "autoclicker"
        if idx == 2:
            return "keyholder"
        return self._config.pip_last_mode

    def enter_pip_mode(self, mode: PipMode | None = None) -> None:
        self._settings_tab.cancel_active_captures()
        self._clicker_tab.cancel_key_capture()
        self._keyholder_tab.cancel_active_captures()
        chosen: PipMode = mode or self._resolve_pip_mode_for_current_tab()
        self._config.pip_last_mode = chosen
        self._pip.set_mode(chosen)
        self._pip.set_opacity_config(
            self._config.pip_opacity, self._config.pip_auto_fade
        )
        self._sync_pip_view()
        self._pip.move_to_safe_position(self._config.pip_x, self._config.pip_y)
        self._pip_active = True
        self._hud.hide()
        self.hide()
        self._pip.show()
        self._pip.raise_()

    def exit_pip_mode(self, mode: str | None = None) -> None:
        self._pip_active = False
        self._pip.hide()
        if mode == "macro":
            self._switch_page(0)
        elif mode == "autoclicker":
            self._switch_page(1)
        elif mode == "keyholder":
            self._switch_page(2)
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _on_pip_mode_switched(self, mode: str) -> None:
        if mode == "autoclicker":
            self._config.pip_last_mode = "autoclicker"
        elif mode == "keyholder":
            self._config.pip_last_mode = "keyholder"
        else:
            self._config.pip_last_mode = "macro"
        self._sync_pip_view()
        self._schedule_config_save()

    def _on_pip_position_changed(self, x: int, y: int) -> None:
        self._config.pip_x = int(x)
        self._config.pip_y = int(y)
        self._schedule_config_save()

    def _on_pip_preset_selected(self, name: str) -> None:
        self._clicker_tab.apply_preset_by_name(name)
        self._sync_pip_view()

    def _sync_pip_view(self) -> None:
        doc = self._editor.document
        target_lbl = self._config.target_window.display_label()
        any_busy = self._is_any_operation_active()
        self._pip.set_status_pill(
            self._current_pill_text,
            self._current_pill_state,
            pulse_on=self._rec_pulse_on,
        )
        self._pip.set_macro_library(
            self._library_entries,
            current_name=doc.name,
            current_path=str(self._current_macro_path)
            if self._current_macro_path
            else None,
        )
        self._pip.set_macro_state(
            recording=self._recorder.is_recording,
            playback_state=self._player.state,
            infinite_repeat=doc.infinite_repeat,
            has_events=not doc.is_empty,
            countdown_kind=self._countdown_kind,
            countdown_left=self._countdown_left,
            any_busy=any_busy,
        )
        if not self._recorder.is_recording and not self._player.is_playing:
            self._pip.set_macro_telemetry(
                f"Alvo: {target_lbl}  •  {len(doc.keyboard_actions)} teclas"
            )
        self._pip.set_clicker_presets(
            self._config.autoclicker_presets,
            active_name=str(self._clicker_tab._preset_combo.currentData() or ""),
        )
        self._pip.set_clicker_state(
            state=self._autoclicker.state,
            config=self._clicker_tab.get_config(),
            clicks=self._autoclicker.clicks_performed,
            target_label=target_lbl,
            any_busy=any_busy,
        )
        kh_snap = self._keyholder.get_snapshot()
        kh_active = sum(1 for item in kh_snap.values() if item.active)
        self._pip.update_keyholder_view(
            active_count=kh_active,
            total_slots=len(self._config.key_holder.slots),
            state=self._keyholder.state,
        )
        self._pip.set_profiles(
            self._config.profiles,
            self._config.active_profile_id,
            busy=any_busy,
        )

    # --- Pin Sempre no Topo [V2] ---

    def _on_pin_toggled(self, checked: bool) -> None:
        self._config.always_on_top = bool(checked)
        self._apply_always_on_top(bool(checked))
        self._schedule_config_save()

    def _apply_always_on_top(self, enabled: bool) -> None:
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        if was_visible:
            self.show()
        apply_titlebar_theme(int(self.winId()), dark=is_dark_theme(self._theme))
        self._update_header_icons()

    # --- Tema & Ícones ---

    def _update_header_icons(self) -> None:
        t = get_tokens(self._theme)
        self._refresh_win_btn.setIcon(make_icon("refresh", t["text_muted"], 14))
        self._rail_toggle_btn.setIcon(make_icon("sidebar", t["text_muted"], 14))
        self._pip_btn.setIcon(make_icon("pip", t["text"], 14))
        self._palette_btn.setIcon(make_icon("search", t["text_muted"], 13))
        pin_color = t["accent"] if self._pin_btn.isChecked() else t["text_muted"]
        self._pin_btn.setIcon(make_icon("pin", pin_color, 14))

    def _apply_theme(self, theme: ThemeName) -> None:
        theme = normalize_theme(theme)
        self._theme = theme
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setStyleSheet(build_stylesheet(theme))
        apply_titlebar_theme(int(self.winId()), dark=is_dark_theme(theme))

        self._update_header_icons()
        self._update_nav_icons()
        self._macro_tab.apply_theme(theme)
        self._clicker_tab.apply_theme(theme)
        self._keyholder_tab.apply_theme(theme)
        self._settings_tab.apply_theme(theme)
        self._pip.apply_theme(theme)
        self._hud.apply_theme(theme)
        self._keystroke_osd.apply_theme(theme)
        self._click_points_overlay.apply_theme(theme)
        self._target_border_overlay.apply_theme(theme)
        self._dry_run_overlay.apply_theme(theme)

    def _apply_loaded_config(self) -> None:
        self._macro_tab.set_capture_filters(self._config.capture_filters)
        self._macro_tab.set_keyboard_only_filter(
            self._config.show_keyboard_only_in_editor
        )
        self._macro_tab.set_cards_collapsed(
            self._config.macro_cards_collapsed, emit=False
        )
        self._macro_tab.set_timeline_view_mode(
            self._config.timeline_view_mode, emit=False
        )
        self._macro_tab.set_timeline_snap_ms(self._config.timeline_snap_ms)
        self._macro_tab.set_inspector_visible(
            self._config.inspector_visible, emit=False
        )
        self._macro_tab.set_hotkey_labels(self._config.hotkeys)

        self._clicker_tab.set_config(self._config.autoclicker)
        self._clicker_tab.set_presets(self._config.autoclicker_presets)
        self._clicker_tab.set_hotkey_labels(self._config.hotkeys)
        self._hotkeys.set_autoclicker_activation_mode(
            self._config.autoclicker.activation_mode
        )
        self._clicker_tab._refresh_hold_warning()

        self._keyholder_tab.set_config(self._config.key_holder)
        self._keyholder_tab.set_snapshot(self._keyholder.get_snapshot())
        self._keyholder_tab.set_overall_state(self._keyholder.state)

        self._settings_tab.load_from_config(self._config)
        self._pin_btn.blockSignals(True)
        self._pin_btn.setChecked(self._config.always_on_top)
        self._pin_btn.blockSignals(False)
        self._pip.set_opacity_config(
            self._config.pip_opacity, self._config.pip_auto_fade
        )
        self._sync_profile_combos()
        self._update_header_icons()
        if hasattr(self, "_keystroke_osd"):
            self._apply_overlay_config()

    def _on_cards_collapsed_changed(self, collapsed: bool) -> None:
        self._config.macro_cards_collapsed = bool(collapsed)
        self._schedule_config_save()

    def _on_timeline_view_mode_changed(self, mode: str) -> None:
        self._config.timeline_view_mode = "timeline" if mode == "timeline" else "table"
        self._schedule_config_save()

    def _on_timeline_snap_changed(self, snap_ms: int) -> None:
        self._config.timeline_snap_ms = max(0, int(snap_ms))
        self._schedule_config_save()

    def _on_inspector_visibility_changed(self, visible: bool) -> None:
        self._config.inspector_visible = bool(visible)
        self._schedule_config_save()

    def open_theme_editor(self) -> bool:
        """Abre o Editor de Temas Personalizados (3.14) com preview ao vivo e rollback."""
        prev_theme = self._theme
        prev_custom = [CustomThemeSpec.from_dict(ct.to_dict()) for ct in self._config.custom_themes]

        def _preview(draft: CustomThemeSpec | None) -> None:
            if draft is None:
                register_custom_themes(prev_custom)
                self._apply_theme(prev_theme)
                return
            merged = [ct for ct in prev_custom if ct.id != draft.id]
            merged.append(draft)
            register_custom_themes(merged)
            self._apply_theme(draft.id)  # type: ignore[arg-type]

        dlg = ThemeEditorDialog(
            list(self._config.custom_themes),
            active_theme_id=self._theme,
            preview_callback=_preview,
            parent=self._dialog_parent(),
        )
        if dlg.exec() != dlg.DialogCode.Accepted:
            register_custom_themes(prev_custom)
            self._apply_theme(prev_theme)
            return False

        self._config.custom_themes = list(dlg.result_themes)
        register_custom_themes(self._config.custom_themes)
        valid_ids = {ct.id for ct in self._config.custom_themes}
        # Se um perfil referenciava um tema excluído, cai silenciosamente para None (herda global)
        for prof in self._config.profiles:
            if prof.theme is not None and prof.theme.startswith("custom:") and prof.theme not in valid_ids:
                prof.theme = None

        chosen = normalize_theme(dlg.selected_theme_id)
        if self._config.theme.startswith("custom:") and self._config.theme not in valid_ids:
            self._config.theme = "dark"
        self._config.theme = chosen
        self._settings_tab.reload_themes(chosen)
        self._apply_theme(chosen)
        self._schedule_config_save()
        return True

    def _update_window_title(self) -> None:
        name = self._editor.document.name
        dirty_mark = " *" if self._editor.is_dirty else ""
        self.setWindowTitle(f"Macker — {name}{dirty_mark}")
        self._hotkeys.set_playback_activation_mode(
            self._editor.document.playback_activation_mode
        )
        if hasattr(self, "_macro_tab"):
            self._macro_tab.set_current_macro_path(self._current_macro_path)

    def _on_document_changed(self) -> None:
        self._update_window_title()
        self._sync_pip_view()

    def _on_clicker_config_changed(self) -> None:
        self._schedule_config_save()
        self._sync_pip_view()

    def _on_clicker_presets_changed(self) -> None:
        self._config.autoclicker_presets = self._clicker_tab.get_presets()
        self._refresh_dynamic_hotkey_targets()
        self._schedule_config_save()
        self._sync_pip_view()
        self.statusBar().showMessage("Presets do Auto Clicker atualizados.", 3000)

    # --- Pasta dedicada macros/, Watcher [S2], Gestão [S3] e Última Macro [S4] ---

    def _sync_macros_watcher_paths(self) -> None:
        if self._macros_dir is None or not self._macros_dir.exists():
            return
        desired: set[str] = {str(self._macros_dir)}
        for cat in list_library_categories(self._macros_dir):
            sub = self._macros_dir / Path(*cat.split("/"))
            if sub.is_dir():
                desired.add(str(sub))
        current = set(self._macros_watcher.directories())
        to_remove = sorted(current - desired)
        to_add = sorted(desired - current)
        if to_remove:
            self._macros_watcher.removePaths(to_remove)
        if to_add:
            self._macros_watcher.addPaths(to_add)

    def _init_macros_folder_and_watcher(self) -> None:
        self._macros_dir = ensure_macros_dir()
        self._player._macros_dir = self._macros_dir
        self._playlist_player._macros_dir = self._macros_dir
        if hasattr(self, "_macro_tab"):
            self._macro_tab.set_macros_dir(self._macros_dir)
            self._macro_tab.set_pack_paths(
                macros_dir=self._macros_dir,
                config_path=get_default_config_path(),
                library_meta_path=get_default_library_meta_path(),
            )
        self._library_meta = load_library_meta()
        migrated: list[Path] = []
        if not self._config.legacy_macros_migrated:
            migrated = migrate_legacy_macros(target_dir=self._macros_dir)
            self._config.legacy_macros_migrated = True
            self._schedule_config_save()
        self._sync_macros_watcher_paths()

        self._refresh_macro_library()
        if self._initial_macro_file is not None:
            opened_cli = self.open_macro_from_external_path(self._initial_macro_file)
            self._initial_macro_file = None
            reopened = opened_cli
        else:
            reopened = self._reopen_last_macro(self._macros_dir)
        if migrated and not reopened:
            self.statusBar().showMessage(
                f"{len(migrated)} macro(s) migrada(s) para a pasta macros/.", 5000
            )

    def _on_macros_dir_changed(self, _path: str) -> None:
        self._macros_watch_debounce.start()

    def _on_macros_watcher_debounced(self) -> None:
        if self._is_any_operation_active():
            self._pending_library_watcher_refresh = True
            return
        self._pending_library_watcher_refresh = False
        self._sync_macros_watcher_paths()
        self._refresh_macro_library()

    def _rel_macro_key(self, path: Path) -> str | None:
        if self._macros_dir is None:
            return None
        try:
            return path.resolve().relative_to(self._macros_dir.resolve()).as_posix()
        except (OSError, ValueError):
            return None

    def _reopen_last_macro(self, macros_dir: Path) -> bool:
        saved_path = (self._config.last_macro_path or "").strip()
        if not saved_path:
            return False
        candidate = Path(saved_path)
        if not candidate.exists():
            alt = macros_dir / candidate.name
            if alt.exists() and alt.is_file():
                candidate = alt
            else:
                self._config.last_macro_path = ""
                return False
        if not candidate.is_file():
            return False
        try:
            doc = load_macro(candidate)
        except Exception as exc:
            _logger.warning("Falha ao reabrir última macro %s: %s", candidate, exc)
            self._config.last_macro_path = ""
            return False

        self._current_macro_path = candidate
        self._config.last_macro_path = str(candidate)
        self._macro_tab.load_document_into_ui(doc, dirty=False)
        self._refresh_macro_library()
        return True

    def _refresh_macro_library(self) -> None:
        self._library_meta = load_library_meta()
        categories = list_library_categories(self._macros_dir)
        self._macro_tab.set_library_categories(categories)
        cat_filter, fav_only, query = self._macro_tab.get_library_filters()

        if (
            cat_filter is None
            and not fav_only
            and not query
            and self._macros_dir is not None
            and self._macros_dir.is_dir()
        ):
            all_disk_keys: list[str] = []
            walk_ok = True
            try:
                for root, dirs, files in os.walk(self._macros_dir, followlinks=False):
                    dirs[:] = [
                        d
                        for d in dirs
                        if not d.startswith(".") and not (Path(root) / d).is_symlink()
                    ]
                    root_path = Path(root)
                    cat = (
                        ""
                        if root_path == self._macros_dir
                        else root_path.relative_to(self._macros_dir).as_posix()
                    )
                    for fname in files:
                        fpath = root_path / fname
                        if not fpath.is_symlink() and is_supported_macro_file(fpath):
                            all_disk_keys.append(f"{cat}/{fname}" if cat else fname)
            except OSError:
                walk_ok = False
            if (
                walk_ok
                and len(all_disk_keys) > 0
                and self._library_meta.prune_orphans(all_disk_keys) > 0
            ):
                save_library_meta(self._library_meta)

        self._library_entries = list_library_macros(
            directory=self._macros_dir,
            recursive=True,
            meta=self._library_meta,
            category=cat_filter,
            favorites_only=fav_only,
            query=query,
            favorites_first=(fav_only or any(
                self._library_meta.get_entry(k).favorite
                for k in self._library_meta.all_keys()
            )),
        )
        cur_path = str(self._current_macro_path) if self._current_macro_path else None
        self._macro_tab.set_library_entries(
            self._library_entries, current_path=cur_path
        )
        self._refresh_dynamic_hotkey_targets()
        if hasattr(self, "_macro_tab"):
            self._macro_tab.set_current_macro_path(self._current_macro_path)
        self._sync_pip_view()

    def _on_toggle_favorite_macro(self, path_str: str, favorite: bool) -> None:
        rel = self._rel_macro_key(Path(path_str))
        if not rel:
            return
        self._library_meta.set_favorite(rel, favorite)
        save_library_meta(self._library_meta)
        self._refresh_macro_library()
        name = display_name_from_path(Path(path_str))
        key = "library.status_fav_added" if favorite else "library.status_fav_removed"
        self.statusBar().showMessage(tr(key, name=name), 3000)

    def _on_edit_macro_tags(self, path_str: str) -> None:
        rel = self._rel_macro_key(Path(path_str))
        if not rel:
            return
        cur_tags = ", ".join(self._library_meta.get_entry(rel).tags)
        raw, ok = QInputDialog.getText(
            self._dialog_parent(),
            tr("library.dialog_tags_title"),
            tr("library.dialog_tags_prompt"),
            text=cur_tags,
        )
        if not ok:
            return
        tags = [part.strip() for part in raw.split(",") if part.strip()]
        self._library_meta.set_tags(rel, tags)
        save_library_meta(self._library_meta)
        if self._same_path(self._current_macro_path, Path(path_str)):
            self._editor.document.tags = list(tags)
        self._refresh_macro_library()
        self.statusBar().showMessage(
            tr("library.status_tags_updated", name=display_name_from_path(Path(path_str))), 3000
        )

    def _on_move_macro_category(self, path_str: str) -> None:
        if self._is_any_operation_active() or self._macros_dir is None:
            return
        cats = ["", *list_library_categories(self._macros_dir)]
        dest, ok = QInputDialog.getItem(
            self._dialog_parent(),
            tr("library.dialog_move_title"),
            tr("library.dialog_move_prompt"),
            cats,
            0,
            True,
        )
        if not ok:
            return
        src = Path(path_str)
        try:
            moved = move_library_macro(
                src, dest, directory=self._macros_dir, meta_path=None
            )
            old_rel = self._rel_macro_key(src)
            new_rel = self._rel_macro_key(moved)
            if old_rel and new_rel and self._library_meta.rename_key(old_rel, new_rel):
                save_library_meta(self._library_meta)
        except Exception as exc:
            QMessageBox.critical(self._dialog_parent(), tr("library.dialog_move_title"), str(exc))
            return
        if self._same_path(self._current_macro_path, src):
            self._current_macro_path = moved
            self._config.last_macro_path = str(moved)
            self._schedule_config_save()
        self._sync_macros_watcher_paths()
        self._refresh_macro_library()
        self.statusBar().showMessage(
            tr("library.status_moved", category=dest or tr("library.cat_root")), 3500
        )

    def _on_create_library_category(self) -> None:
        if self._is_any_operation_active() or self._macros_dir is None:
            return
        name, ok = QInputDialog.getText(
            self._dialog_parent(),
            tr("library.dialog_new_cat_title"),
            tr("library.dialog_new_cat_prompt"),
        )
        if not ok or not name.strip():
            return
        try:
            create_library_category(name.strip(), directory=self._macros_dir)
        except Exception as exc:
            QMessageBox.critical(self._dialog_parent(), tr("library.dialog_new_cat_title"), str(exc))
            return
        self._sync_macros_watcher_paths()
        self._refresh_macro_library()
        self.statusBar().showMessage(
            tr("library.status_cat_created", name=name.strip()), 3500
        )

    def _on_open_macros_folder(self) -> None:
        folder = ensure_macros_dir(self._macros_dir)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _on_load_from_library(self, path_str: str) -> None:
        if self._is_any_operation_active():
            self._refresh_macro_library()
            return
        target_path = Path(path_str)
        if not self._editor.is_dirty and self._same_path(
            self._current_macro_path, target_path
        ):
            return
        if not self._confirm_discard_unsaved():
            self._refresh_macro_library()
            return
        try:
            doc = load_macro_from_library(path_str)
        except Exception as exc:
            self._refresh_macro_library()
            QMessageBox.critical(self._dialog_parent(), "Erro ao abrir macro", str(exc))
            return
        self._current_macro_path = target_path
        self._config.last_macro_path = str(self._current_macro_path)
        self._macro_tab.set_capture_filters(doc.capture_filters)
        self._macro_tab.load_document_into_ui(doc, dirty=False)
        self._usage_stats.record_recent_macro(target_path, name=doc.name, save=True)
        self._refresh_usage_stats_ui()
        self._update_window_title()
        self._refresh_macro_library()
        self._schedule_config_save()
        self.statusBar().showMessage(f"Macro carregada: {doc.name}", 4000)

    def _on_duplicate_library_macro(self, path_str: str) -> None:
        if self._is_any_operation_active():
            return
        src_path = Path(path_str)
        if not src_path.exists():
            self._refresh_macro_library()
            return
        try:
            new_path = duplicate_library_macro(
                src_path,
                meta_path=get_default_library_meta_path(),
                base_dir=self._macros_dir,
            )
        except Exception as exc:
            QMessageBox.critical(self._dialog_parent(), "Erro ao duplicar macro", str(exc))
            return
        self._refresh_macro_library()
        self.statusBar().showMessage(f"Cópia criada: {new_path.name}", 4000)

    def _on_rename_library_macro(self, path_str: str) -> None:
        if self._is_any_operation_active():
            return
        old_path = Path(path_str)
        if not old_path.exists():
            self._refresh_macro_library()
            return
        current_label = display_name_from_path(old_path)

        new_name, ok = QInputDialog.getText(
            self._dialog_parent(),
            "Renomear macro",
            "Novo nome da macro:",
            text=current_label,
        )
        if not ok:
            return
        cleaned = new_name.strip()
        if not cleaned or cleaned == current_label:
            return

        is_current = self._same_path(self._current_macro_path, old_path)
        try:
            if is_current and self._editor.is_dirty:
                target_dir = old_path.parent
                doc = self._editor.document
                doc.name = cleaned
                doc.capture_filters = self._macro_tab.get_capture_filters()
                ext = ".macker" if old_path.name.lower().endswith(".macker") else ".macker.json"
                candidate_new = target_dir / f"{sanitize_macro_filename(cleaned)}{ext}"
                if candidate_new.exists() and not self._same_path(old_path, candidate_new):
                    raise FileExistsError(
                        f"Já existe uma macro com o nome '{candidate_new.name}'."
                    )
                new_path = save_macro_to_library(
                    doc, name=cleaned, directory=target_dir, extension=ext
                )
                if not self._same_path(old_path, new_path) and old_path.exists():
                    delete_library_macro(old_path)
                old_rel = self._rel_macro_key(old_path)
                new_rel = self._rel_macro_key(new_path)
                if old_rel and new_rel and self._library_meta.rename_key(old_rel, new_rel):
                    save_library_meta(self._library_meta)
                self._editor.mark_saved()
            else:
                new_path = rename_library_macro(
                    old_path,
                    cleaned,
                    meta_path=None,
                    base_dir=self._macros_dir,
                )
                old_rel = self._rel_macro_key(old_path)
                new_rel = self._rel_macro_key(new_path)
                if old_rel and new_rel and self._library_meta.rename_key(old_rel, new_rel):
                    save_library_meta(self._library_meta)
        except Exception as exc:
            QMessageBox.critical(self._dialog_parent(), "Erro ao renomear macro", str(exc))
            return

        if is_current:
            self._current_macro_path = new_path
            self._config.last_macro_path = str(new_path)
            self._editor.document.name = cleaned
            self._macro_tab._name_edit.blockSignals(True)
            self._macro_tab._name_edit.setText(cleaned)
            self._macro_tab._name_edit.blockSignals(False)
            self._update_window_title()
            self._schedule_config_save()

        self._refresh_macro_library()
        self.statusBar().showMessage(f"Macro renomeada para '{cleaned}'.", 4000)

    def _on_delete_library_macro(self, path_str: str) -> None:
        if self._is_any_operation_active():
            return
        target = Path(path_str)
        if not target.exists():
            self._refresh_macro_library()
            return
        ans = QMessageBox.question(
            self._dialog_parent(),
            tr("dialog.delete_macro_title"),
            tr("dialog.delete_macro_body", name=target.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        old_rel = self._rel_macro_key(target)
        try:
            delete_library_macro(target)
        except Exception as exc:
            QMessageBox.critical(self._dialog_parent(), "Erro ao excluir macro", str(exc))
            return
        if old_rel and self._library_meta.remove_key(old_rel):
            save_library_meta(self._library_meta)

        if self._same_path(self._current_macro_path, target):
            self._current_macro_path = None
            self._config.last_macro_path = ""
            if not self._editor.is_dirty:
                fresh = MacroDocument(
                    capture_filters=self._macro_tab.get_capture_filters()
                )
                self._macro_tab.load_document_into_ui(fresh, dirty=False)
            self._update_window_title()
            self._schedule_config_save()

        self._refresh_macro_library()
        self.statusBar().showMessage(f"Macro excluída: {target.name}", 4000)

    # --- Seletor de Janela Alvo (Foco Seguro) ---

    def _schedule_pending_target_refresh(self) -> None:
        if self._pending_target_refresh is not None:
            QTimer.singleShot(0, self._flush_pending_target_refresh)

    def _flush_pending_target_refresh(self) -> None:
        if self._pending_target_refresh is None or self._target_combo.is_popup_open():
            return
        preserve = self._pending_target_refresh
        self._pending_target_refresh = None
        self._refresh_target_windows(preserve_saved=preserve)

    def _refresh_target_windows(self, *, preserve_saved: bool = True) -> None:
        if self._target_combo.is_popup_open():
            self._pending_target_refresh = preserve_saved
            return
        self._pending_target_refresh = None
        saved = self._config.target_window
        self._visible_windows = list_visible_windows(exclude_pid=os.getpid())

        self._target_combo.blockSignals(True)
        self._target_combo.clear()
        self._target_combo.addItem("Qualquer janela", TargetWindowConfig(mode="any"))

        window_cfgs: list[TargetWindowConfig] = []
        for win in self._visible_windows:
            cfg = TargetWindowConfig(
                mode="window",
                hwnd=win.hwnd,
                process_name=win.process_name,
                window_title=win.title,
                resume_delay_ms=saved.resume_delay_ms,
            )
            self._target_combo.addItem(win.display_label(), cfg)
            window_cfgs.append(cfg)

        selected_idx = 0
        if preserve_saved and saved.is_window_targeted:
            saved_proc = saved.process_name.strip().lower()
            saved_title = saved.window_title.strip().lower()
            if saved.hwnd > 0:
                for i, cfg in enumerate(window_cfgs, start=1):
                    win_proc = cfg.process_name.strip().lower()
                    if cfg.hwnd == saved.hwnd and (
                        not saved_proc or win_proc == saved_proc
                    ):
                        selected_idx = i
                        break
            if selected_idx == 0 and saved_proc and saved_title:
                for i, cfg in enumerate(window_cfgs, start=1):
                    win_proc = cfg.process_name.strip().lower()
                    win_title = cfg.window_title.strip().lower()
                    if win_proc == saved_proc and (
                        win_title == saved_title or saved_title in win_title
                    ):
                        selected_idx = i
                        break
            if selected_idx == 0 and saved_proc:
                for i, cfg in enumerate(window_cfgs, start=1):
                    if cfg.process_name.strip().lower() == saved_proc:
                        selected_idx = i
                        break

        if preserve_saved and saved.is_window_targeted and selected_idx == 0:
            self._target_combo.addItem(
                f"{saved.display_label()} {tr('header.target_closed_suffix')}", saved
            )
            selected_idx = self._target_combo.count() - 1
        elif preserve_saved and selected_idx > 0:
            sel_cfg = self._target_combo.itemData(selected_idx)
            if isinstance(sel_cfg, TargetWindowConfig):
                self._config.target_window = TargetWindowConfig.from_dict(
                    sel_cfg.to_dict()
                )

        self._target_combo.setCurrentIndex(selected_idx)
        self._target_combo.setToolTip(self._target_combo.currentText())
        self._target_combo.blockSignals(False)
        if hasattr(self, "_clicker_tab"):
            self._clicker_tab.set_target_window(self._config.target_window)

    def _on_target_window_changed(self) -> None:
        data = self._target_combo.currentData()
        self._target_combo.setToolTip(self._target_combo.currentText())
        if isinstance(data, TargetWindowConfig):
            self._config.target_window = TargetWindowConfig.from_dict(data.to_dict())
            self._keyholder.update_config(
                self._config.key_holder,
                target_window=self._config.target_window,
            )
            self._clicker_tab.set_target_window(self._config.target_window)
            self._sync_target_border()
            self._schedule_config_save()
            self._sync_pip_view()

    # --- Persistência com Debounce ---

    def _schedule_config_save(self) -> None:
        self._config.capture_filters = self._macro_tab.get_capture_filters()
        self._config.show_keyboard_only_in_editor = (
            self._macro_tab.is_keyboard_only_filter()
        )
        self._config.macro_cards_collapsed = self._macro_tab.is_cards_collapsed()
        self._config.last_macro_path = (
            str(self._current_macro_path) if self._current_macro_path else ""
        )
        self._config.autoclicker = self._clicker_tab.get_config()
        self._config.autoclicker_presets = self._clicker_tab.get_presets()
        self._hotkeys.set_autoclicker_activation_mode(
            self._config.autoclicker.activation_mode
        )
        self._hotkeys.set_playback_activation_mode(
            self._editor.document.playback_activation_mode
        )
        self._save_timer.start()

    def _flush_config_to_disk(self) -> None:
        self._save_timer.stop()
        self._config.capture_filters = self._macro_tab.get_capture_filters()
        self._config.show_keyboard_only_in_editor = (
            self._macro_tab.is_keyboard_only_filter()
        )
        self._config.macro_cards_collapsed = self._macro_tab.is_cards_collapsed()
        self._config.last_macro_path = (
            str(self._current_macro_path) if self._current_macro_path else ""
        )
        self._config.autoclicker = self._clicker_tab.get_config()
        self._config.autoclicker_presets = self._clicker_tab.get_presets()
        try:
            save_config(self._config)
        except OSError as exc:
            _logger.warning("Falha ao salvar config.json: %s", exc)

    # --- Status Pill, Pulso REC [V3], Polling Leve e HUD ---

    def _set_status_pill(self, text: str, state: str) -> None:
        self._current_pill_text = text
        self._current_pill_state = state
        if state != "recording":
            self._rec_pulse_on = False
            self._rec_pulse_timer.stop()
        elif not self._rec_pulse_timer.isActive():
            self._rec_pulse_timer.start()

        self._status_pill.setText(text)
        self._status_pill.setProperty("state", state)
        self._status_pill.setProperty("pulse", "on" if self._rec_pulse_on else "off")
        _repolish(self._status_pill)
        self._pip.set_status_pill(text, state, pulse_on=self._rec_pulse_on)

    def _on_rec_pulse_tick(self) -> None:
        if not self._recorder.is_recording:
            self._rec_pulse_timer.stop()
            return
        self._rec_pulse_on = not self._rec_pulse_on
        self._status_pill.setProperty("pulse", "on" if self._rec_pulse_on else "off")
        _repolish(self._status_pill)
        self._pip.set_status_pill(
            self._current_pill_text,
            self._current_pill_state,
            pulse_on=self._rec_pulse_on,
        )

    def _sync_polling_timer(self) -> None:
        should_poll = (
            self._recorder.is_recording
            or self._player.is_playing
            or self._autoclicker.is_running
        )
        if should_poll and not self._ui_poll_timer.isActive():
            self._ui_poll_timer.start()
        elif not should_poll and self._ui_poll_timer.isActive():
            self._ui_poll_timer.stop()

        if (not should_poll and self._countdown_kind is None) or self._pip_active:
            self._hud.hide()

    def _on_ui_poll_tick(self) -> None:
        if self._autoclicker.is_running or self._player.is_playing:
            skip_ac_vk: int | None = None
            ac_cfg = self._config.autoclicker
            ac_trigger = self._effective_hotkeys.autoclicker_toggle
            if (
                self._autoclicker.is_running
                and ac_cfg.activation_mode == "hold"
                and ac_trigger is not None
            ):
                if ac_cfg.target_kind == "keyboard" and ac_trigger.vk_code == ac_cfg.key_vk_code:
                    skip_ac_vk = ac_trigger.vk_code
                elif ac_cfg.target_kind == "mouse" and ac_trigger.mouse_button_name == ac_cfg.button:
                    skip_ac_vk = ac_trigger.vk_code
            self._hotkeys.reconcile_hold_states(skip_autoclicker_vk=skip_ac_vk)

        target_lbl = self._config.target_window.display_label()

        if self._recorder.is_recording:
            snap = self._recorder.get_live_snapshot()
            self._macro_tab.update_live_snapshot(
                snap, appending=self._recording_append_mode
            )
            sec = snap.elapsed_ms // 1000
            total_ev = (
                len(snap.keyboard_actions)
                + len(snap.active_keys)
                + len(snap.mouse_events)
            )
            self._pip.set_macro_telemetry(
                f"REC {sec // 60:02d}:{sec % 60:02d}  •  {total_ev} eventos"
            )
            if self._config.show_hud and not self._pip_active:
                self._hud.show_status(
                    tr("hud.recording", mm=sec // 60, ss=sec % 60, count=total_ev),
                    "recording",
                    anchor_point=self._hud_anchor_point(),
                )
            return

        if self._player.is_playing:
            st = self._player.state
            cyc = self._player.current_cycle
            tot = self._player.total_cycles
            tot_txt = "∞" if tot == 0 else str(tot)
            if st == "paused_focus":
                self.statusBar().showMessage(
                    f"Pausado — aguardando foco em {target_lbl}"
                )
                self._pip.set_macro_telemetry(f"Aguardando foco: {target_lbl}")
                if self._config.show_hud and not self._pip_active:
                    self._hud.show_status(
                        "PAUSADO  •  Foco",
                        "paused_focus",
                        anchor_point=self._hud_anchor_point(),
                    )
            elif st == "paused_user":
                self.statusBar().showMessage(
                    "Pausado por entrada do usuário — clique em Retomar ou pressione o atalho."
                )
                self._pip.set_macro_telemetry("Pausado (Usuário)")
                if self._config.show_hud and not self._pip_active:
                    self._hud.show_status(
                        tr("hud.paused_user"),
                        "paused_user",
                        anchor_point=self._hud_anchor_point(),
                    )
            else:
                self.statusBar().showMessage(f"Reproduzindo — ciclo {cyc}/{tot_txt}")
                self._pip.set_macro_telemetry(
                    f"Alvo: {target_lbl}  •  Ciclo {cyc}/{tot_txt}"
                )
                self._update_hud_player_telemetry(cyc, tot, tot_txt)
                if self._config.show_hud and not self._pip_active:
                    self._hud.show_status(
                        tr("hud.playing", cycle=cyc, total=tot_txt),
                        "playing",
                        anchor_point=self._hud_anchor_point(),
                    )
            return

        if self._autoclicker.is_running:
            clicks = self._autoclicker.clicks_performed
            self._clicker_tab.set_click_count(clicks)
            self._pip.set_clicker_clicks(clicks)
            self._update_hud_clicker_telemetry(clicks)
            if self._autoclicker.state == "paused_focus":
                self.statusBar().showMessage(
                    f"Pausado — aguardando foco em {target_lbl}"
                )
                if self._config.show_hud and not self._pip_active:
                    self._hud.show_status(
                        "PAUSADO  •  Foco",
                        "paused_focus",
                        anchor_point=self._hud_anchor_point(),
                    )
            elif self._autoclicker.state == "paused_user":
                self.statusBar().showMessage(
                    "Pausado por entrada do usuário — clique em Retomar ou pressione o atalho."
                )
                if self._config.show_hud and not self._pip_active:
                    self._hud.show_status(
                        tr("hud.paused_user"),
                        "paused_user",
                        anchor_point=self._hud_anchor_point(),
                    )
            elif self._config.show_hud and not self._pip_active:
                self._hud.show_status(
                    tr("hud.clicker", count=clicks),
                    "running",
                    anchor_point=self._hud_anchor_point(),
                )

    # --- Contagem Regressiva ---

    def _start_countdown(self, kind: str) -> None:
        self._countdown_kind = kind
        self._countdown_left = self._config.countdown_s
        self._sync_busy_states()
        self._set_status_pill(f"EM {self._countdown_left}s", "countdown")
        if self._config.show_hud and not self._pip_active:
            self._hud.show_status(
                tr("hud.countdown", seconds=self._countdown_left),
                "countdown",
                anchor_point=self._hud_anchor_point(),
            )
        self._countdown_timer.start()

    def _cancel_countdown(self) -> None:
        if self._countdown_kind is None:
            return
        was_append = self._recording_append_mode
        self._countdown_timer.stop()
        self._countdown_kind = None
        self._countdown_left = 0
        self._recording_append_mode = False
        if was_append:
            self._macro_tab.refresh_timeline()
        self._sync_busy_states()
        self._set_status_pill("PRONTO", "idle")
        self._hud.hide()
        self.statusBar().showMessage("Contagem cancelada.", 3000)

    def _on_countdown_tick(self) -> None:
        self._countdown_left -= 1
        if self._countdown_left > 0:
            self._sync_busy_states()
            self._set_status_pill(f"EM {self._countdown_left}s", "countdown")
            if self._config.show_hud and not self._pip_active:
                self._hud.show_status(
                    f"INICIANDO EM {self._countdown_left}s",
                    "countdown",
                    anchor_point=self._hud_anchor_point(),
                )
            return

        kind = self._countdown_kind
        self._countdown_timer.stop()
        self._countdown_kind = None
        self._countdown_left = 0
        if kind == "record":
            self._begin_recording_now()
        elif kind == "play":
            self._begin_playback_now()

    # --- Fluxo Macro Recorder ---

    def _toggle_recording(
        self, *, from_hotkey: bool = False, append: bool = False
    ) -> None:
        if from_hotkey and QApplication.activeModalWidget() is not None:
            return
        if self._countdown_kind == "record":
            self._cancel_countdown()
            return
        if self._recorder.is_recording:
            self._stop_recording()
            return
        if (
            self._player.is_playing
            or self._autoclicker.is_running
            or self._countdown_kind is not None
            or self._picker_overlay.isVisible()
        ):
            self.statusBar().showMessage("Pare a operação atual antes de gravar.", 3000)
            return

        filters = self._macro_tab.get_capture_filters()
        if (
            not filters.record_keyboard
            and not filters.record_mouse_buttons
            and not filters.record_mouse_movement
        ):
            QMessageBox.warning(
                self._dialog_parent(),
                "Nenhum filtro ativo",
                "Ative pelo menos uma opção de captura (Teclado, Cliques ou Movimento).",
            )
            return

        if not append and not from_hotkey and not self._pip_active and self.isVisible():
            if not self._confirm_discard_unsaved():
                return

        self._recording_append_mode = bool(append)
        if self._config.countdown_s > 0:
            self._start_countdown("record")
        else:
            self._begin_recording_now()

    def _begin_recording_now(self) -> None:
        filters = self._macro_tab.get_capture_filters()
        current_doc = self._editor.document
        ignore_pid = os.getpid() if self._config.ignore_macker_window_on_record else 0

        self._recorder.start(
            filters,
            ignored_bindings=[
                b
                for b in (
                    self._effective_hotkeys.record_toggle,
                    self._effective_hotkeys.emergency_stop,
                )
                if b is not None
            ],
            ignore_pid=ignore_pid,
            name=current_doc.name,
            initial_held_vks=self._hotkeys.get_pressed_vks(),
        )
        play_feedback_tone("record_start", enabled=self._config.beep_feedback)
        self._sync_busy_states()
        self._set_status_pill("GRAVANDO", "recording")
        self.statusBar().showMessage("Gravando...")
        self._sync_polling_timer()

    def _stop_recording(self) -> None:
        if not self._recorder.is_recording:
            return
        was_append = self._recording_append_mode
        try:
            prev = self._editor.document
            doc = self._recorder.stop()
            play_feedback_tone("record_stop", enabled=self._config.beep_feedback)

            if doc.is_empty:
                self._recording_append_mode = False
                self._macro_tab.refresh_timeline()
                self._sync_busy_states()
                self._set_status_pill("PRONTO", "idle")
                self._sync_polling_timer()
                self.statusBar().showMessage("Gravação vazia descartada.", 4000)
                return

            if was_append:
                self._editor.append_document(doc, gap_ms=100)
                self._recording_append_mode = False
                self._macro_tab.refresh_timeline()
                self._sync_busy_states()
                self._set_status_pill("PRONTO", "idle")
                self._update_window_title()
                self._sync_pip_view()
                self._sync_polling_timer()
                self.statusBar().showMessage(
                    f"Anexado: +{len(doc.keyboard_actions)} teclas, +{len(doc.mouse_events)} mouse (Ctrl+Z para desfazer).",
                    5000,
                )
                return

            doc.playback_repeat = prev.playback_repeat
            doc.infinite_repeat = prev.infinite_repeat
            doc.playback_speed = prev.playback_speed
            doc.cycle_delay_ms = prev.cycle_delay_ms
            doc.playback_activation_mode = prev.playback_activation_mode
            doc.humanization = HumanizationConfig.from_dict(prev.humanization.to_dict())
            doc.tags = list(prev.tags)

            self._macro_tab.load_document_into_ui(doc, dirty=True, undoable=True)
            self._sync_busy_states()
            self._set_status_pill("PRONTO", "idle")
            self._update_window_title()
            self._sync_polling_timer()
            self.statusBar().showMessage(
                f"Gravação concluída: {len(doc.keyboard_actions)} teclas, {len(doc.mouse_events)} mouse.",
                5000,
            )
        finally:
            self._recording_append_mode = False

    def _on_user_input_guard_triggered(self, action: str, reason: str) -> None:
        if action == "pause":
            if self._player.is_playing:
                self._player.pause()
            if self._autoclicker.is_running:
                self._autoclicker.pause()
        else:
            if self._player.is_playing:
                self._player.stop(wait=False)
            if self._autoclicker.is_running:
                self._autoclicker.stop(wait=False)
        self._bridge.user_input_triggered.emit(action, reason)

    def _on_user_input_triggered(self, action: str, _reason: str) -> None:
        if action == "pause":
            self.statusBar().showMessage(
                "Pausado por entrada do usuário — clique em Retomar ou pressione o atalho.",
                6000,
            )
        else:
            self.statusBar().showMessage(
                tr("status.user_stopped"),
                5000,
            )

    def _sync_user_input_guard(self, state: str) -> None:
        if state == "running" and self._config.stop_on_user_input:
            self._user_input_guard.arm(
                action=self._config.user_input_action,
                threshold_px=self._config.user_move_threshold_px,
                hotkeys=self._effective_hotkeys,
                initial_held_vks=self._hotkeys.get_pressed_vks(),
            )
        else:
            self._user_input_guard.disarm()

    def _toggle_playback(
        self, *, from_pip: bool = False, from_hotkey: bool = False
    ) -> None:
        if from_hotkey and QApplication.activeModalWidget() is not None:
            return
        if self._countdown_kind == "play":
            self._cancel_countdown()
            return
        if self._player.is_paused_by_user:
            self._player.resume()
            return
        if self._player.is_playing:
            self._player.stop(wait=False)
            return
        if (
            self._recorder.is_recording
            or self._autoclicker.is_running
            or self._countdown_kind is not None
            or self._picker_overlay.isVisible()
        ):
            self.statusBar().showMessage("Pare a operação atual antes de reproduzir.", 3000)
            return

        if self._editor.document.is_empty:
            self.statusBar().showMessage("A macro atual está vazia.", 3000)
            return

        if (
            from_pip
            and self._config.pip_focus_target_on_start
            and self._config.target_window.is_window_targeted
        ):
            if not focus_target_window(self._config.target_window):
                self.statusBar().showMessage(
                    "Não foi possível focar a janela alvo automaticamente.", 4000
                )

        if self._config.countdown_s > 0:
            self._start_countdown("play")
        else:
            self._begin_playback_now()

    def _begin_playback_now(self, *, start_offset_ms: int = 0) -> None:
        doc = self._editor.document
        if not self._player.play(
            doc,
            target_window=self._config.target_window,
            start_offset_ms=max(0, int(start_offset_ms)),
        ):
            self._sync_busy_states()
            self._set_status_pill("PRONTO", "idle")
            self._hud.hide()
            self._sync_polling_timer()
            self.statusBar().showMessage("Não foi possível iniciar a reprodução.", 3000)
            return
        self._sync_busy_states()
        self._sync_polling_timer()

    def _on_play_from_requested(self, start_ms: int) -> None:
        if (
            self._recorder.is_recording
            or self._player.is_playing
            or self._autoclicker.is_running
            or self._countdown_kind is not None
            or self._picker_overlay.isVisible()
        ):
            self.statusBar().showMessage("Pare a operação atual antes de reproduzir.", 3000)
            return
        if self._editor.document.is_empty:
            self.statusBar().showMessage("A macro atual está vazia.", 3000)
            return
        self._begin_playback_now(start_offset_ms=max(0, int(start_ms)))

    def _on_player_state_changed(self, state_str: str) -> None:
        state: PlaybackState = state_str  # type: ignore[assignment]
        self._sync_user_input_guard(state)
        self._sync_busy_states()
        self._sync_target_border()
        if state == "running":
            if self._player_run_start_mono is None:
                doc = self._editor.document
                self._player_run_start_mono = time.monotonic()
                self._player_run_clicks_per_cycle = sum(
                    1 for ev in doc.mouse_events if ev.event_type in ("down", "click")
                )
                self._player_run_keys_per_cycle = len(doc.keyboard_actions)
                self._player_run_cycles_seen = 0
            play_feedback_tone("play_start", enabled=self._config.beep_feedback)
            self._set_status_pill("REPRODUZINDO", "playing")
            self.statusBar().showMessage("Reproduzindo macro...")
        elif state == "paused_focus":
            self._usage_stats.record_focus_pause(save=False)
            self._refresh_usage_stats_ui()
            play_feedback_tone("pause_focus", enabled=self._config.beep_feedback)
            self._set_status_pill("PAUSADO: FOCO", "paused_focus")
            self.statusBar().showMessage(
                f"Pausado — aguardando foco em {self._config.target_window.display_label()}"
            )
        elif state == "paused_user":
            play_feedback_tone("pause_focus", enabled=self._config.beep_feedback)
            self._set_status_pill("PAUSADO", "paused_user")
            self.statusBar().showMessage(
                "Pausado por entrada do usuário — clique em Retomar ou pressione o atalho."
            )
        elif not self._recorder.is_recording and not self._autoclicker.is_running:
            self._finalize_player_stats()
            self._hud.clear_telemetry()
            play_feedback_tone("play_stop", enabled=self._config.beep_feedback)
            self._set_status_pill("PRONTO", "idle")
            self.statusBar().showMessage("Reprodução finalizada.", 4000)
        self._sync_pip_view()
        self._sync_polling_timer()

    # --- Fluxo Auto Clicker ---

    def _toggle_autoclicker(
        self, *, from_pip: bool = False, from_hotkey: bool = False
    ) -> None:
        if from_hotkey and QApplication.activeModalWidget() is not None:
            return
        if self._autoclicker.is_paused_by_user:
            self._autoclicker.resume()
            return
        if self._autoclicker.is_running:
            self._autoclicker.stop(wait=False)
            return
        if (
            self._recorder.is_recording
            or self._player.is_playing
            or self._countdown_kind is not None
            or self._picker_overlay.isVisible()
        ):
            self.statusBar().showMessage("Pare a operação atual antes de iniciar.", 3000)
            return

        if (
            from_pip
            and self._config.pip_focus_target_on_start
            and self._config.target_window.is_window_targeted
        ):
            if not focus_target_window(self._config.target_window):
                self.statusBar().showMessage(
                    "Não foi possível focar a janela alvo automaticamente.", 4000
                )

        cfg = self._clicker_tab.get_config()
        self._schedule_config_save()
        self._clicker_tab.set_click_count(0)
        if not self._autoclicker.start(cfg, target_window=self._config.target_window):
            self._sync_busy_states()
            self._set_status_pill("PRONTO", "idle")
            self._hud.hide()
            self._sync_polling_timer()
            self.statusBar().showMessage("Não foi possível iniciar o Auto Clicker.", 3000)
            return
        self._sync_busy_states()
        self._sync_polling_timer()

    def _on_autoclicker_state_changed(self, state_str: str) -> None:
        state: ClickerState = state_str  # type: ignore[assignment]
        self._sync_user_input_guard(state)
        clicks = self._autoclicker.clicks_performed
        self._clicker_tab.set_click_count(clicks)
        self._sync_busy_states()
        self._sync_target_border()
        if state == "running":
            if self._clicker_run_start_mono is None:
                self._clicker_run_start_mono = time.monotonic()
                self._clicker_run_is_keyboard = (
                    self._clicker_tab.get_config().target_kind == "keyboard"
                )
                self._last_clicker_clicks_recorded = 0
            play_feedback_tone("play_start", enabled=self._config.beep_feedback)
            self._set_status_pill("AUTO CLICKER", "running")
            self.statusBar().showMessage("Auto Clicker ativo.")
        elif state == "paused_focus":
            self._usage_stats.record_focus_pause(save=False)
            self._refresh_usage_stats_ui()
            play_feedback_tone("pause_focus", enabled=self._config.beep_feedback)
            self._set_status_pill("PAUSADO: FOCO", "paused_focus")
            self.statusBar().showMessage(
                f"Pausado — aguardando foco em {self._config.target_window.display_label()}"
            )
        elif state == "paused_user":
            play_feedback_tone("pause_focus", enabled=self._config.beep_feedback)
            self._set_status_pill("PAUSADO", "paused_user")
            self.statusBar().showMessage(
                "Pausado por entrada do usuário — clique em Retomar ou pressione o atalho."
            )
        elif not self._recorder.is_recording and not self._player.is_playing:
            self._finalize_clicker_stats(clicks)
            self._hud.clear_telemetry()
            play_feedback_tone("play_stop", enabled=self._config.beep_feedback)
            self._set_status_pill("PRONTO", "idle")
            self.statusBar().showMessage("Auto Clicker parado.", 4000)
        self._sync_pip_view()
        self._sync_polling_timer()

    def _start_pick_location(self) -> None:
        if self._is_any_operation_active():
            return
        self._pixel_pick_callbacks = None
        self._hotkeys.pause()
        self._picker_overlay.open_fullscreen(mode="position")
        self._sync_busy_states()

    def _request_pixel_pick_from_dialog(
        self,
        on_picked: Callable[[int, int, int, int, int], None],
        on_cancel: Callable[[], None],
    ) -> None:
        if self._is_any_operation_active():
            on_cancel()
            return
        self._pixel_pick_callbacks = (on_picked, on_cancel)
        self._hotkeys.pause()
        self._picker_overlay.open_fullscreen(mode="pixel")
        self._sync_busy_states()

    def _on_position_picked(self, x: int, y: int) -> None:
        self._hotkeys.resume()
        self._clicker_tab.set_picked_position(x, y)
        self._schedule_config_save()
        self._sync_busy_states()
        self.statusBar().showMessage(f"Coordenada capturada: X={x}, Y={y}.", 4000)

    def _on_pixel_color_picked(
        self, x: int, y: int, r: int, g: int, b: int
    ) -> None:
        self._hotkeys.resume()
        callbacks = self._pixel_pick_callbacks
        self._pixel_pick_callbacks = None
        self._sync_busy_states()
        if callbacks is not None:
            callbacks[0](x, y, r, g, b)
        self.statusBar().showMessage(
            f"Pixel capturado: X={x}, Y={y} RGB({r}, {g}, {b}).", 4000
        )

    def _on_position_pick_cancelled(self) -> None:
        self._hotkeys.resume()
        callbacks = self._pixel_pick_callbacks
        self._pixel_pick_callbacks = None
        self._sync_busy_states()
        if callbacks is not None:
            callbacks[1]()
        self.statusBar().showMessage("Captura cancelada.", 3000)

    # --- Kill-Switch ---

    def _on_play_hold_start(self) -> None:
        if QApplication.activeModalWidget() is not None:
            return
        if self._editor.document.playback_activation_mode != "hold":
            return
        if self._player.is_paused_by_user:
            self._player.resume()
            return
        if (
            self._player.is_playing
            or self._recorder.is_recording
            or self._autoclicker.is_running
            or self._countdown_kind is not None
            or self._picker_overlay.isVisible()
            or self._editor.document.is_empty
        ):
            return
        self._begin_playback_now()

    def _on_play_hold_stop(self) -> None:
        if self._player.is_playing:
            self._player.stop(wait=False)

    def _on_autoclicker_hold_start(self) -> None:
        if QApplication.activeModalWidget() is not None:
            return
        cfg = self._clicker_tab.get_config()
        if cfg.activation_mode != "hold":
            return
        if self._autoclicker.is_paused_by_user:
            self._autoclicker.resume()
            return
        if (
            self._autoclicker.is_running
            or self._recorder.is_recording
            or self._player.is_playing
            or self._countdown_kind is not None
            or self._picker_overlay.isVisible()
        ):
            return
        self._clicker_tab.set_click_count(0)
        if not self._autoclicker.start(cfg, target_window=self._config.target_window):
            self._sync_busy_states()
            self._set_status_pill("PRONTO", "idle")
            self._hud.hide()
            self._sync_polling_timer()
            return
        self._sync_busy_states()
        self._sync_polling_timer()

    def _on_autoclicker_hold_stop(self) -> None:
        if self._autoclicker.is_running:
            self._autoclicker.stop(wait=False)

    def _emergency_stop_all(self) -> None:
        self._user_input_guard.disarm()
        self._hotkeys.reset_hold_states()
        self._active_dyn_macro_id = None
        self._active_dyn_preset_id = None
        self._active_dyn_slot_holds.clear()
        held_vks, held_buttons = self._keyholder.get_held_vks_and_buttons()
        self._cursor_lock.unlock()
        if self._picker_overlay.isVisible():
            self._picker_overlay._finish_close()
            self._hotkeys.resume()
        if self._is_dry_run_active():
            self._stop_dry_run()
        if self._countdown_kind is not None:
            self._cancel_countdown()
        if self._recorder.is_recording:
            self._stop_recording()
        if self._playlist_player.is_running:
            self._playlist_player.stop(wait=False)
        if self._player.is_playing:
            self._player.stop(wait=False)
        if self._autoclicker.is_running:
            self._autoclicker.stop(wait=False)
        if self._keyholder.is_running:
            self._keyholder.stop_all(wait=False)
        if self._anti_afk.is_running:
            self._anti_afk.stop(wait=False)
        if self._sleep_timer.is_active:
            self._sleep_timer.stop(wait=False)
            self._sleep_ui_timer.stop()
            self._refresh_sleep_timer_ui()
        if self._is_real_input_allowed():
            panic_unstick_all(
                input_backend=self._input_simulator,
                key_state_fn=is_vk_physically_down,
                unclip_fn=self._cursor_lock.unlock,
                tracked_vks=held_vks,
                tracked_buttons=held_buttons,
            )
        self._recording_append_mode = False
        self._set_status_pill("PRONTO", "idle")
        self._sync_busy_states()
        self._sync_polling_timer()
        self.statusBar().showMessage("Operação interrompida.", 4000)

    # --- Key Holder, Target Lost, Dynamic Hotkeys & Diagnostics (v3.5) ---

    def _on_keyholder_config_changed(self, cfg_obj: object) -> None:
        if not isinstance(cfg_obj, KeyHolderConfig):
            return
        self._config.key_holder = KeyHolderConfig.from_dict(cfg_obj.to_dict())
        self._keyholder.update_config(
            self._config.key_holder,
            target_window=self._config.target_window,
        )
        self._refresh_dynamic_hotkey_targets()
        self._schedule_config_save()
        self._sync_pip_view()

    def _on_keyholder_slot_toggle(self, slot_id: str) -> None:
        self._keyholder.toggle_slot(slot_id)
        self._sync_busy_states()

    def _on_keyholder_slot_active(self, slot_id: str, active: bool) -> None:
        self._keyholder.set_slot_active(slot_id, bool(active))
        self._sync_busy_states()

    def _on_keyholder_start_all(self) -> None:
        self._keyholder.start_all()
        self._sync_busy_states()

    def _on_keyholder_stop_all(self) -> None:
        self._keyholder.stop_all(wait=False)
        self._sync_busy_states()

    def _on_keyholder_toggle_all(self) -> None:
        if self._keyholder.is_running:
            self._keyholder.stop_all(wait=False)
        else:
            self._keyholder.start_all()
        self._sync_busy_states()

    def _on_keyholder_state_changed(self, state_str: str) -> None:
        state: KeyHolderState = state_str  # type: ignore[assignment]
        self._keyholder_tab.set_overall_state(state)
        self._sync_busy_states()
        self._sync_pip_view()

    def _on_keyholder_snapshot_changed(self, snapshot_obj: object) -> None:
        if isinstance(snapshot_obj, dict):
            self._keyholder_tab.set_snapshot(
                snapshot_obj  # type: ignore[arg-type]
            )
        self._sync_pip_view()

    def _on_target_lost_settings_changed(self, action: str, timeout_s: int) -> None:
        norm_action: TargetLostAction = (
            action if action in ("pause", "stop", "alert") else "pause"  # type: ignore[assignment]
        )
        self._config.target_window.on_target_lost_action = norm_action
        self._config.target_window.target_lost_timeout_s = max(
            0, min(300, int(timeout_s))
        )
        self._keyholder.update_config(
            self._config.key_holder,
            target_window=self._config.target_window,
        )
        self._schedule_config_save()

    def _on_target_lost_occurred(self, status: str, reason: str) -> None:
        target_lbl = self._config.target_window.display_label()
        if reason == "paused" or (reason == "timeout" and status != "closed"):
            if reason == "timeout":
                self.statusBar().showMessage(
                    tr("status.target_lost_stopped", target=target_lbl), 5000
                )
            else:
                self.statusBar().showMessage(
                    tr("status.target_lost_paused", target=target_lbl), 4500
                )
        elif reason in ("stopped", "timeout"):
            self.statusBar().showMessage(
                tr("status.target_lost_stopped", target=target_lbl), 5000
            )
        else:
            self.statusBar().showMessage(
                tr("status.target_lost_alert", target=target_lbl), 5000
            )

    def _refresh_dynamic_hotkey_targets(self) -> None:
        macros = [entry.name for entry in self._library_entries]
        presets = [preset.name for preset in self._config.autoclicker_presets]
        slots = [
            (slot.id, slot.label or slot.id)
            for slot in self._config.key_holder.slots
        ]
        self._settings_tab.set_dynamic_hotkey_targets(
            macros=macros,
            presets=presets,
            slots=slots,
        )

    def _on_dynamic_hotkeys_changed(self, bindings_obj: object) -> None:
        if not isinstance(bindings_obj, list):
            return
        bindings = [
            item
            for item in bindings_obj
            if isinstance(item, DynamicHotkeyBinding)
        ]
        self._config.dynamic_hotkeys = bindings
        self._hotkeys.set_dynamic_bindings(bindings)
        self._schedule_config_save()

    def _find_library_entry_for_ref(self, ref: str) -> LibraryMacroEntry | None:
        needle = ref.strip().lower()
        if not needle:
            return None
        for entry in self._library_entries:
            if (
                entry.relative_path.lower() == needle
                or str(entry.path).lower() == needle
                or entry.name.lower() == needle
            ):
                return entry
        return None

    def _on_dynamic_hotkey_triggered(self, binding_obj: object) -> None:
        if QApplication.activeModalWidget() is not None:
            return
        if not isinstance(binding_obj, DynamicHotkeyBinding):
            return
        kind = binding_obj.target_kind
        ref = binding_obj.target_ref.strip()
        if kind == "keyholder_slot":
            if not self._keyholder.toggle_slot(ref):
                self.statusBar().showMessage(
                    tr("status.dyn_hk_slot_missing", slot=ref), 4000
                )
            self._sync_busy_states()
            return
        if kind == "autoclicker_preset":
            if not any(
                p.name.lower() == ref.lower()
                for p in self._config.autoclicker_presets
            ):
                self.statusBar().showMessage(
                    tr("status.dyn_hk_preset_missing", name=ref), 4000
                )
                return
            if self._autoclicker.is_running:
                self._autoclicker.stop(wait=False)
                return
            self._clicker_tab.apply_preset_by_name(ref)
            self._toggle_autoclicker(from_hotkey=True)
            return
        if kind == "macro":
            entry = self._find_library_entry_for_ref(ref)
            if entry is None:
                self.statusBar().showMessage(
                    tr("status.dyn_hk_macro_missing", name=ref), 4000
                )
                return
            if self._player.is_playing:
                self._player.stop(wait=False)
                return
            self._on_load_from_library(str(entry.path))
            if self._same_path(self._current_macro_path, entry.path):
                self._toggle_playback(from_hotkey=True)

    def _on_dynamic_hotkey_hold_start(self, binding_obj: object) -> None:
        if QApplication.activeModalWidget() is not None:
            return
        if not isinstance(binding_obj, DynamicHotkeyBinding):
            return
        kind = binding_obj.target_kind
        ref = binding_obj.target_ref.strip()
        if kind == "keyholder_slot":
            if self._keyholder.set_slot_active(ref, True):
                self._active_dyn_slot_holds[binding_obj.id] = ref
            self._sync_busy_states()
            return
        if kind == "autoclicker_preset":
            if self._autoclicker.is_running or self._recorder.is_recording or self._player.is_playing:
                return
            if not any(
                p.name.lower() == ref.lower()
                for p in self._config.autoclicker_presets
            ):
                return
            self._clicker_tab.apply_preset_by_name(ref)
            cfg = self._clicker_tab.get_config()
            self._clicker_tab.set_click_count(0)
            if self._autoclicker.start(cfg, target_window=self._config.target_window):
                self._active_dyn_preset_id = binding_obj.id
                self._sync_busy_states()
                self._sync_polling_timer()
            return
        if kind == "macro":
            if self._player.is_playing or self._recorder.is_recording or self._autoclicker.is_running:
                return
            entry = self._find_library_entry_for_ref(ref)
            if entry is None:
                return
            self._on_load_from_library(str(entry.path))
            if self._same_path(self._current_macro_path, entry.path):
                self._active_dyn_macro_id = binding_obj.id
                self._begin_playback_now()

    def _on_dynamic_hotkey_hold_stop(self, binding_obj: object) -> None:
        if not isinstance(binding_obj, DynamicHotkeyBinding):
            return
        kind = binding_obj.target_kind
        if kind == "keyholder_slot":
            slot_id = self._active_dyn_slot_holds.pop(
                binding_obj.id, binding_obj.target_ref.strip()
            )
            self._keyholder.set_slot_active(slot_id, False)
            self._sync_busy_states()
            return
        if kind == "autoclicker_preset" and self._active_dyn_preset_id == binding_obj.id:
            self._active_dyn_preset_id = None
            if self._autoclicker.is_running:
                self._autoclicker.stop(wait=False)
            return
        if kind == "macro" and self._active_dyn_macro_id == binding_obj.id:
            self._active_dyn_macro_id = None
            if self._player.is_playing:
                self._player.stop(wait=False)

    def _on_watchdog_tick(self) -> None:
        if not self._enable_hooks:
            return
        health = self._hook_manager.get_health_status()
        if health.running and (
            not health.hook_thread_alive or not health.kb_hook_installed
        ):
            _logger.warning(
                "Watchdog detectou hook degradado (alive=%s, kb=%s); reinstalando.",
                health.hook_thread_alive,
                health.kb_hook_installed,
            )
            self._hook_manager.reinstall_hooks()
        self._refresh_diagnostics_panel()

    def _refresh_diagnostics_panel(self) -> None:
        if not self._enable_hooks:
            hook_text = tr("status.diagnostics_hook_off")
        else:
            health = self._hook_manager.get_health_status()
            if (
                health.running
                and health.hook_thread_alive
                and health.kb_hook_installed
            ):
                hook_text = tr("status.diagnostics_hook_ok")
            else:
                reason = health.last_error or "hook"
                hook_text = tr("status.diagnostics_hook_degraded", reason=reason)
        uipi = self._input_simulator.get_uipi_stats()
        uipi_text = tr(
            "status.diagnostics_uipi",
            blocked=int(uipi.get("blocked", 0)),
            denied=int(uipi.get("denied", 0)),
        )
        self._settings_tab.set_diagnostics_status(
            hook_text=hook_text,
            uipi_text=uipi_text,
        )

    def _on_reinstall_hooks(self) -> None:
        ok = self._hook_manager.reinstall_hooks() if self._enable_hooks else False
        self._refresh_diagnostics_panel()
        msg_key = (
            "status.hooks_reinstalled" if ok else "status.hooks_reinstall_failed"
        )
        self.statusBar().showMessage(tr(msg_key), 4500)

    def _on_panic_flush(self) -> None:
        held_vks, held_buttons = self._keyholder.get_held_vks_and_buttons()
        self._cursor_lock.unlock()
        self._user_input_guard.disarm()
        self._hotkeys.reset_hold_states()
        if self._recorder.is_recording:
            self._stop_recording()
        if self._player.is_playing:
            self._player.stop(wait=False)
        if self._autoclicker.is_running:
            self._autoclicker.stop(wait=False)
        if self._keyholder.is_running:
            self._keyholder.stop_all(wait=False)
        keys_rel = 0
        btns_rel = 0
        if self._is_real_input_allowed():
            report = panic_unstick_all(
                input_backend=self._input_simulator,
                key_state_fn=is_vk_physically_down,
                unclip_fn=self._cursor_lock.unlock,
                tracked_vks=held_vks,
                tracked_buttons=held_buttons,
            )
            keys_rel = len(report.released_vks)
            btns_rel = len(report.released_buttons)
        self._sync_busy_states()
        self._sync_polling_timer()
        self.statusBar().showMessage(
            tr("status.panic_flush_done", keys=keys_rel, buttons=btns_rel), 5000
        )

    def _on_export_diagnostics(self) -> None:
        default_name = f"macker-diagnostics-v{__version__}.zip"
        file_path, _ = QFileDialog.getSaveFileName(
            self._dialog_parent(),
            tr("diag.export_title"),
            default_name,
            tr("diag.zip_filter"),
        )
        if not file_path:
            return
        try:
            health = (
                self._hook_manager.get_health_status()
                if self._enable_hooks
                else None
            )
            out = create_diagnostic_bundle(
                Path(file_path),
                config=self._config,
                hook_health=health,
                uipi_stats=self._input_simulator.get_uipi_stats(),
                log_path=get_default_log_path(),
                extra_runtime={
                    "keyholder_state": self._keyholder.state,
                    "autoclicker_state": self._autoclicker.state,
                    "player_state": self._player.state,
                    "recording": self._recorder.is_recording,
                },
            )
            self.statusBar().showMessage(
                tr("status.diagnostics_exported", path=str(out)), 5000
            )
        except Exception as exc:
            self.statusBar().showMessage(
                tr("status.diagnostics_export_failed", error=str(exc)), 6000
            )

    # --- Arquivos de Macro ---

    def _confirm_discard_unsaved(self) -> bool:
        if not self._editor.is_dirty:
            return True
        ans = QMessageBox.question(
            self._dialog_parent(),
            tr("dialog.unsaved_title"),
            tr("dialog.unsaved_body"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return ans == QMessageBox.StandardButton.Yes

    def _on_new_macro(self) -> None:
        if self._is_any_operation_active():
            return
        if not self._confirm_discard_unsaved():
            return
        self._current_macro_path = None
        self._config.last_macro_path = ""
        doc = MacroDocument(capture_filters=self._macro_tab.get_capture_filters())
        self._macro_tab.load_document_into_ui(doc, dirty=False)
        self._update_window_title()
        self._refresh_macro_library()
        self._schedule_config_save()
        self.statusBar().showMessage("Nova macro.", 3000)

    def _on_open_macro(self) -> None:
        if self._is_any_operation_active():
            return
        if not self._confirm_discard_unsaved():
            return
        default_dir = str(ensure_macros_dir(self._macros_dir))
        file_path, _ = QFileDialog.getOpenFileName(
            self._dialog_parent(),
            "Abrir Macro",
            default_dir,
            "Macros do Macker (*.macker *.macker.json *.json);;Todos os arquivos (*.*)",
        )
        if not file_path:
            return
        try:
            doc = load_macro(file_path)
        except Exception as exc:
            QMessageBox.critical(self._dialog_parent(), "Erro ao abrir", str(exc))
            return

        self._current_macro_path = Path(file_path)
        self._config.last_macro_path = str(self._current_macro_path)
        self._macro_tab.set_capture_filters(doc.capture_filters)
        self._macro_tab.load_document_into_ui(doc, dirty=False)
        self._usage_stats.record_recent_macro(
            self._current_macro_path, name=doc.name, save=True
        )
        self._refresh_usage_stats_ui()
        self._update_window_title()
        self._refresh_macro_library()
        self._schedule_config_save()
        self.statusBar().showMessage(f"Aberta: {self._current_macro_path.name}", 4000)

    def _on_save_macro(self) -> None:
        if self._is_any_operation_active():
            return
        doc = self._editor.document
        raw_name = self._macro_tab.get_macro_name()
        doc.name = raw_name
        doc.capture_filters = self._macro_tab.get_capture_filters()

        macros_dir = ensure_macros_dir(self._macros_dir)
        safe_name = sanitize_macro_filename(raw_name)
        preferred_ext = (
            ".macker"
            if self._current_macro_path is not None
            and self._current_macro_path.name.lower().endswith(".macker")
            else ".macker.json"
        )
        library_target = macros_dir / f"{safe_name}{preferred_ext}"

        in_library = False
        save_dir = macros_dir
        active_cat = ""
        if self._current_macro_path is not None:
            try:
                in_library = self._current_macro_path.resolve().is_relative_to(
                    macros_dir.resolve()
                )
                if in_library:
                    save_dir = self._current_macro_path.parent
            except OSError:
                in_library = (
                    str(self._current_macro_path.parent).lower()
                    == str(macros_dir).lower()
                )
        else:
            cat_filter, _fav, _q = self._macro_tab.get_library_filters()
            if cat_filter:
                active_cat = cat_filter
                save_dir = macros_dir / Path(*active_cat.split("/"))
        library_target = save_dir / f"{safe_name}{preferred_ext}"

        if self._current_macro_path is not None and not in_library:
            target_path = self._current_macro_path
            save_to_external = True
        else:
            target_path = library_target
            save_to_external = False

        if target_path.exists() and not self._same_path(
            self._current_macro_path, target_path
        ):
            ans = QMessageBox.question(
                self._dialog_parent(),
                "Sobrescrever macro",
                f"Já existe uma macro chamada '{target_path.name}'. Deseja sobrescrever?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        try:
            if save_to_external:
                saved = save_macro(doc, target_path)
            elif active_cat:
                saved = save_macro_to_library(
                    doc, directory=macros_dir, category=active_cat, extension=preferred_ext
                )
            else:
                saved = save_macro_to_library(
                    doc, directory=save_dir, extension=preferred_ext
                )
        except Exception as exc:
            QMessageBox.critical(self._dialog_parent(), "Erro ao salvar", str(exc))
            return

        self._current_macro_path = saved
        self._config.last_macro_path = str(saved)
        self._editor.mark_saved()
        self._update_window_title()
        self._refresh_macro_library()
        self._schedule_config_save()
        if save_to_external:
            label = saved.name
        else:
            rel_saved = self._rel_macro_key(saved)
            label = f"macros/{rel_saved or saved.name}"
        self.statusBar().showMessage(f"Salva em {label}", 4000)

    # --- Configurações, Tema e UAC ---

    def _on_capture_pause_hotkeys(self, capturing: bool) -> None:
        self._is_capturing_key = bool(capturing)
        if hasattr(self, "_palette_shortcut"):
            self._palette_shortcut.setEnabled(not self._is_capturing_key)
        if capturing:
            self._hotkeys.pause()
        else:
            self._hotkeys.resume()

    # --- Paleta de Comandos (Ctrl+K, v3.3.0 - 3.5) ---

    def _close_open_stable_combos(self) -> None:
        for combo in (
            self._target_combo,
            self._profile_combo,
            self._macro_tab._library_combo,
            self._macro_tab._category_filter_combo,
            self._clicker_tab._preset_combo,
            self._settings_tab._theme_combo,
            self._settings_tab._language_combo,
            self._settings_tab._profile_combo,
        ):
            if combo.is_popup_open():
                combo.hidePopup()

    def _can_open_command_palette(self, *, from_shortcut: bool = False) -> bool:
        if self._palette_open:
            return False
        if QApplication.activeModalWidget() is not None:
            return False
        if (
            self._is_capturing_key
            or self._settings_tab.is_capturing()
            or self._hotkeys.is_capturing
        ):
            return False
        if (
            self._recorder.is_recording
            or self._picker_overlay.isVisible()
            or self._countdown_kind is not None
            or self._pip_active
        ):
            return False
        if from_shortcut:
            fw = QApplication.focusWidget()
            if isinstance(fw, (QLineEdit, QAbstractSpinBox)):
                return False
        return True

    def open_command_palette(self, *, from_shortcut: bool = False) -> bool:
        if not self._can_open_command_palette(from_shortcut=from_shortcut):
            return False
        self._close_open_stable_combos()
        busy = self._is_any_operation_active()
        self._palette_open = True
        self._hotkeys.pause(keep_emergency_stop=busy)
        chosen: CommandItem | None = None
        try:
            dlg = CommandPaletteDialog(
                self._command_registry,
                theme=self._theme,
                parent=self,
            )
            if dlg.exec() == dlg.DialogCode.Accepted:
                chosen = dlg.selected_command
        finally:
            self._palette_open = False
            if not self._is_capturing_key and not self._hotkeys.is_capturing:
                self._hotkeys.resume()
        if chosen is not None and chosen.enabled:
            chosen.action()
            return True
        return False

    def _run_library_macro_from_palette(self, path_str: str) -> None:
        if self._is_any_operation_active():
            return
        self._on_load_from_library(path_str)
        if self._same_path(self._current_macro_path, Path(path_str)):
            self._toggle_playback(from_hotkey=False)

    def _register_command_palette_providers(self) -> None:
        reg = self._command_registry
        reg.register_provider("macros", self._palette_macro_items)
        reg.register_provider("presets", self._palette_preset_items)
        reg.register_provider("profiles", self._palette_profile_items)
        reg.register_provider("themes", self._palette_theme_items)
        reg.register_provider("languages", self._palette_language_items)
        reg.register_provider("actions", self._palette_quick_action_items)

    def _open_macro_from_palette(self, path_str: str) -> None:
        self._switch_page(0)
        self._on_load_from_library(path_str)

    def _apply_preset_from_palette(self, name: str) -> None:
        self._switch_page(1)
        self._clicker_tab.apply_preset_by_name(name)
        self._sync_pip_view()

    def _apply_profile_from_palette(self, profile_id: str) -> None:
        self.apply_profile(profile_id, interactive=True)

    def _simplify_mouse_from_palette(self) -> None:
        self._switch_page(0)
        self._macro_tab._on_simplify_mouse()

    def _toggle_cards_from_palette(self) -> None:
        self._switch_page(0)
        self._macro_tab.set_cards_collapsed(
            not self._macro_tab.is_cards_collapsed(), emit=True
        )

    def _make_action(self, fn: Callable[..., object], *args: object) -> Callable[[], None]:
        def _runner() -> None:
            fn(*args)

        return _runner

    def _palette_macro_items(self) -> list[CommandItem]:
        busy = self._is_any_operation_active()
        cat_lbl = tr("palette.cat_macro")
        items: list[CommandItem] = []
        for entry in self._library_entries:
            pstr = str(entry.path)
            prio = 20 if entry.favorite else 5
            badge = "★" if entry.favorite else ""
            kws = (entry.category, *entry.tags, "macro", "abrir", "open")
            sub = entry.category or tr("palette.cmd_open_macro_sub")
            items.append(
                CommandItem(
                    id=f"macro.open:{entry.relative_path or pstr}",
                    title=entry.name,
                    subtitle=sub,
                    category=cat_lbl,
                    keywords=kws,
                    icon_name="star_filled" if entry.favorite else "macro",
                    badge=badge,
                    enabled=not busy,
                    priority=prio,
                    action=self._make_action(self._open_macro_from_palette, pstr),
                )
            )
            items.append(
                CommandItem(
                    id=f"macro.run:{entry.relative_path or pstr}",
                    title=entry.name,
                    subtitle=tr("palette.cmd_run_macro_sub"),
                    category=cat_lbl,
                    keywords=(*kws, "play", "run", "reproduzir", "executar"),
                    icon_name="play",
                    badge=badge,
                    enabled=not busy,
                    priority=prio - 1,
                    action=self._make_action(self._run_library_macro_from_palette, pstr),
                )
            )
        return items

    def _palette_preset_items(self) -> list[CommandItem]:
        busy = self._is_any_operation_active()
        cat_lbl = tr("palette.cat_preset")
        items: list[CommandItem] = []
        for preset in self._config.autoclicker_presets:
            pname = preset.name
            items.append(
                CommandItem(
                    id=f"preset:{pname}",
                    title=pname,
                    subtitle=preset.config.summary_label(),
                    category=cat_lbl,
                    keywords=("preset", "autoclicker", "clicker", "key", "tecla"),
                    icon_name="clicker",
                    enabled=not busy,
                    priority=4,
                    action=self._make_action(self._apply_preset_from_palette, pname),
                )
            )
        return items

    def _palette_profile_items(self) -> list[CommandItem]:
        busy = self._is_any_operation_active()
        cat_lbl = tr("palette.cat_profile")
        active_low = self._config.active_profile_id.lower()
        items: list[CommandItem] = []
        for prof in self._config.profiles:
            is_cur = prof.id.lower() == active_low
            items.append(
                CommandItem(
                    id=f"profile:{prof.id}",
                    title=prof.name,
                    subtitle=prof.target_window.display_label(),
                    category=cat_lbl,
                    keywords=("profile", "perfil", "jogo", "game", prof.macro_category),
                    icon_name="profile",
                    badge="●" if is_cur else "",
                    enabled=not busy,
                    priority=8 if is_cur else 6,
                    action=self._make_action(self._apply_profile_from_palette, prof.id),
                )
            )
        return items

    def _palette_theme_items(self) -> list[CommandItem]:
        cat_lbl = tr("palette.cat_theme")
        items: list[CommandItem] = []
        for spec in list_themes():
            is_cur = spec.id == self._theme
            items.append(
                CommandItem(
                    id=f"theme:{spec.id}",
                    title=spec.label,
                    category=cat_lbl,
                    keywords=("theme", "tema", "cor", "color", spec.id),
                    icon_name="settings",
                    badge="●" if is_cur else "",
                    enabled=True,
                    priority=3 if is_cur else 2,
                    action=self._make_action(self._on_theme_changed, spec.id),
                )
            )
        return items

    def _palette_language_items(self) -> list[CommandItem]:
        cat_lbl = tr("palette.cat_language")
        cur_lang = normalize_language(self._config.language)
        items: list[CommandItem] = []
        for code in VALID_LANGUAGES:
            is_cur = code == cur_lang
            items.append(
                CommandItem(
                    id=f"lang:{code}",
                    title=LANGUAGE_LABELS[code],
                    category=cat_lbl,
                    keywords=("language", "idioma", "lang", code),
                    icon_name="command",
                    badge="●" if is_cur else "",
                    enabled=True,
                    priority=2,
                    action=self._make_action(self._on_language_changed, code),
                )
            )
        return items

    def _macro_tab_action(self, fn: Callable[[], None]) -> Callable[[], None]:
        def _invoke() -> None:
            self._switch_page(0)
            fn()

        return _invoke

    def _palette_quick_action_items(self) -> list[CommandItem]:
        busy = self._is_any_operation_active()
        act_lbl = tr("palette.cat_action")
        nav_lbl = tr("palette.cat_nav")
        return [
            CommandItem(
                id="action.stop_all",
                title=tr("palette.cmd_stop_all"),
                category=act_lbl,
                keywords=("stop", "parar", "emergencia", "emergency", "kill"),
                icon_name="stop",
                enabled=True,
                priority=100 if busy else 10,
                action=self._emergency_stop_all,
            ),
            CommandItem(
                id="action.record_toggle",
                title=tr("palette.cmd_record_toggle"),
                category=act_lbl,
                keywords=("record", "gravar", "rec"),
                icon_name="record",
                enabled=not busy,
                priority=9,
                action=lambda: self._toggle_recording(from_hotkey=False),
            ),
            CommandItem(
                id="action.play_toggle",
                title=tr("palette.cmd_play_toggle"),
                category=act_lbl,
                keywords=("play", "reproduzir", "executar"),
                icon_name="play",
                enabled=not self._recorder.is_recording,
                priority=9,
                action=lambda: self._toggle_playback(from_hotkey=False),
            ),
            CommandItem(
                id="action.clicker_toggle",
                title=tr("palette.cmd_clicker_toggle"),
                category=act_lbl,
                keywords=("clicker", "autoclicker", "iniciar", "start"),
                icon_name="clicker",
                enabled=not (self._recorder.is_recording or self._player.is_playing),
                priority=8,
                action=lambda: self._toggle_autoclicker(from_hotkey=False),
            ),
            CommandItem(
                id="action.keyholder_toggle_all",
                title=tr("palette.cmd_keyholder_toggle_all"),
                category=act_lbl,
                keywords=("keyholder", "keys", "segurar", "hold", "slots"),
                icon_name="keyholder",
                enabled=True,
                priority=8,
                action=self._on_keyholder_toggle_all,
            ),
            CommandItem(
                id="action.panic_flush",
                title=tr("palette.cmd_panic_flush"),
                category=act_lbl,
                keywords=("panic", "flush", "unstick", "liberar", "presas"),
                icon_name="stop",
                enabled=True,
                priority=7,
                action=self._on_panic_flush,
            ),
            CommandItem(
                id="action.reinstall_hooks",
                title=tr("palette.cmd_reinstall_hooks"),
                category=act_lbl,
                keywords=("hooks", "reinstall", "reinstalar", "watchdog"),
                icon_name="refresh",
                enabled=True,
                priority=4,
                action=self._on_reinstall_hooks,
            ),
            CommandItem(
                id="action.export_diagnostics",
                title=tr("palette.cmd_export_diagnostics"),
                category=act_lbl,
                keywords=("diagnostics", "diagnostico", "zip", "export", "log"),
                icon_name="save",
                enabled=True,
                priority=3,
                action=self._on_export_diagnostics,
            ),
            CommandItem(
                id="action.pip_macro",
                title=tr("palette.cmd_pip_macro"),
                category=act_lbl,
                keywords=("pip", "mini", "macro"),
                icon_name="pip",
                enabled=True,
                priority=5,
                action=lambda: self.enter_pip_mode("macro"),
            ),
            CommandItem(
                id="action.pip_clicker",
                title=tr("palette.cmd_pip_clicker"),
                category=act_lbl,
                keywords=("pip", "mini", "clicker"),
                icon_name="pip",
                enabled=True,
                priority=5,
                action=lambda: self.enter_pip_mode("autoclicker"),
            ),
            CommandItem(
                id="action.pip_keyholder",
                title=tr("palette.cmd_pip_keyholder"),
                category=act_lbl,
                keywords=("pip", "mini", "keyholder", "keys"),
                icon_name="pip",
                enabled=True,
                priority=5,
                action=lambda: self.enter_pip_mode("keyholder"),
            ),
            CommandItem(
                id="action.toggle_pin",
                title=tr("palette.cmd_toggle_pin"),
                category=act_lbl,
                keywords=("pin", "topo", "top"),
                icon_name="pin",
                enabled=True,
                priority=4,
                action=lambda: self._pin_btn.setChecked(not self._pin_btn.isChecked()),
            ),
            CommandItem(
                id="action.new_macro",
                title=tr("palette.cmd_new_macro"),
                category=act_lbl,
                keywords=("new", "nova", "macro"),
                icon_name="macro",
                enabled=not busy,
                priority=4,
                action=self._on_new_macro,
            ),
            CommandItem(
                id="action.open_macro",
                title=tr("palette.cmd_open_macro"),
                category=act_lbl,
                keywords=("open", "abrir", "macro", "file"),
                icon_name="folder_open",
                enabled=not busy,
                priority=4,
                action=self._on_open_macro,
            ),
            CommandItem(
                id="action.save_macro",
                title=tr("palette.cmd_save_macro"),
                category=act_lbl,
                keywords=("save", "salvar", "macro"),
                icon_name="save",
                enabled=not busy,
                priority=4,
                action=self._on_save_macro,
            ),
            CommandItem(
                id="action.open_folder",
                title=tr("palette.cmd_open_folder"),
                category=act_lbl,
                keywords=("folder", "pasta", "macros", "explorer"),
                icon_name="folder_open",
                enabled=True,
                priority=4,
                action=self._on_open_macros_folder,
            ),
            CommandItem(
                id="action.check_updates",
                title=tr("palette.cmd_check_updates"),
                category=act_lbl,
                keywords=("update", "atualizar", "atualizacoes", "release"),
                icon_name="refresh",
                enabled=True,
                priority=3,
                action=lambda: self._start_update_check(manual=True),
            ),
            CommandItem(
                id="action.simplify_mouse",
                title=tr("palette.cmd_simplify_mouse"),
                category=act_lbl,
                keywords=("mouse", "otimizar", "simplify", "rdp"),
                icon_name="clicker",
                enabled=not busy,
                priority=3,
                action=self._simplify_mouse_from_palette,
            ),
            CommandItem(
                id="action.toggle_cards",
                title=tr("palette.cmd_toggle_cards"),
                category=act_lbl,
                keywords=("cards", "ocultar", "mostrar", "collapse"),
                icon_name="sidebar",
                enabled=True,
                priority=3,
                action=self._toggle_cards_from_palette,
            ),
            CommandItem(
                id="action.refresh_windows",
                title=tr("palette.cmd_refresh_windows"),
                category=act_lbl,
                keywords=("refresh", "atualizar", "janelas", "windows"),
                icon_name="refresh",
                enabled=True,
                priority=3,
                action=lambda: self._refresh_target_windows(preserve_saved=True),
            ),
            CommandItem(
                id="action.quick_guide",
                title=tr("palette.cmd_quick_guide"),
                category=act_lbl,
                keywords=("guide", "guia", "onboarding", "ajuda", "help"),
                icon_name="command",
                enabled=not busy,
                priority=2,
                action=lambda: self.open_onboarding_dialog(mark_completed=True),
            ),
            CommandItem(
                id="action.anti_afk_toggle",
                title=tr("palette.cmd_anti_afk_toggle"),
                category=act_lbl,
                keywords=("anti", "afk", "antiafk", "idle", "jiggle"),
                icon_name="refresh",
                enabled=True,
                priority=5,
                action=self._on_anti_afk_toggle_requested,
            ),
            CommandItem(
                id="action.sleep_timer_toggle",
                title=tr("palette.cmd_sleep_timer_toggle"),
                category=act_lbl,
                keywords=("sleep", "timer", "desligar", "agendar", "inatividade"),
                icon_name="stop",
                enabled=True,
                priority=5,
                action=self._on_sleep_timer_toggle_requested,
            ),
            CommandItem(
                id="action.open_playlist",
                title=tr("palette.cmd_open_playlist"),
                category=act_lbl,
                keywords=("playlist", "fila", "queue", "sequencia", "macros"),
                icon_name="macro",
                enabled=not busy,
                priority=5,
                action=self._open_playlist_from_palette,
            ),
            CommandItem(
                id="action.auto_profile_toggle",
                title=tr("palette.cmd_auto_profile_toggle"),
                category=act_lbl,
                keywords=("profile", "perfil", "auto", "focus", "foco", "switch"),
                icon_name="profile",
                enabled=True,
                priority=4,
                action=self._toggle_auto_profile_from_palette,
            ),
            CommandItem(
                id="action.play_from_playhead",
                title=tr("palette.cmd_play_from_playhead"),
                category=act_lbl,
                keywords=("play", "playhead", "daqui", "offset", "cursor"),
                icon_name="play",
                enabled=(not busy) and (not self._editor.document.is_empty),
                priority=6,
                action=self._macro_tab_action(
                    self._macro_tab._on_play_from_button_clicked
                ),
            ),
            CommandItem(
                id="action.toggle_inspector",
                title=tr("palette.cmd_toggle_inspector"),
                category=act_lbl,
                keywords=("inspector", "inspetor", "notas", "notes", "detalhes"),
                icon_name="sidebar",
                enabled=True,
                priority=5,
                action=self._macro_tab_action(self._macro_tab.open_inspector_toggle),
            ),
            CommandItem(
                id="action.chord_text_dialog",
                title=tr("palette.cmd_chord_text_dialog"),
                category=act_lbl,
                keywords=("chord", "acorde", "text", "texto", "atalho", "converter"),
                icon_name="edit",
                enabled=(not busy) and (not self._editor.document.locked),
                priority=4,
                action=self._macro_tab_action(self._macro_tab.open_chord_text_dialog),
            ),
            CommandItem(
                id="action.add_wait",
                title=tr("palette.cmd_add_wait"),
                category=act_lbl,
                keywords=("wait", "espera", "pausa", "delay", "sleep"),
                icon_name="plus",
                enabled=(not busy) and (not self._editor.document.locked),
                priority=4,
                action=self._macro_tab_action(self._macro_tab.add_wait_dialog),
            ),
            CommandItem(
                id="action.add_sub_loop",
                title=tr("palette.cmd_add_sub_loop"),
                category=act_lbl,
                keywords=("subloop", "sub-loop", "loop", "repetir", "bloco"),
                icon_name="refresh",
                enabled=(not busy) and (not self._editor.document.locked),
                priority=4,
                action=self._macro_tab_action(self._macro_tab.add_sub_loop_dialog),
            ),
            CommandItem(
                id="action.add_marker",
                title=tr("palette.cmd_add_marker"),
                category=act_lbl,
                keywords=("marker", "marcador", "nota", "ponto", "bookmark"),
                icon_name="pin",
                enabled=(not busy) and (not self._editor.document.locked),
                priority=4,
                action=self._macro_tab_action(
                    self._macro_tab._on_add_marker_at_playhead
                ),
            ),
            CommandItem(
                id="action.staircase_selected",
                title=tr("palette.cmd_staircase_selected"),
                category=act_lbl,
                keywords=("staircase", "escada", "alinhar", "batch", "lote"),
                icon_name="shift_time",
                enabled=(not busy) and (not self._editor.document.locked),
                priority=3,
                action=self._macro_tab_action(self._macro_tab._on_staircase_dialog),
            ),
            CommandItem(
                id="action.stretch_selected",
                title=tr("palette.cmd_stretch_selected"),
                category=act_lbl,
                keywords=("stretch", "esticar", "velocidade", "escala", "lote"),
                icon_name="shift_time",
                enabled=(not busy) and (not self._editor.document.locked),
                priority=3,
                action=self._macro_tab_action(self._macro_tab._on_stretch_dialog),
            ),
            CommandItem(
                id="action.share_copy_code",
                title=tr("palette.cmd_share_copy_code"),
                category=act_lbl,
                keywords=("share", "compartilhar", "macker1", "copiar", "export"),
                icon_name="copy",
                enabled=not busy,
                priority=4,
                action=self._macro_tab_action(self._macro_tab.copy_share_code),
            ),
            CommandItem(
                id="action.share_import_code",
                title=tr("palette.cmd_share_import_code"),
                category=act_lbl,
                keywords=("share", "importar", "macker1", "colar", "import"),
                icon_name="copy",
                enabled=(not busy) and (not self._editor.document.locked),
                priority=4,
                action=self._macro_tab_action(self._macro_tab.import_share_code),
            ),
            CommandItem(
                id="action.open_templates",
                title=tr("palette.cmd_open_templates"),
                category=act_lbl,
                keywords=("template", "templates", "modelo", "modelos", "starter"),
                icon_name="library",
                enabled=(not busy) and (not self._editor.document.locked),
                priority=4,
                action=self._macro_tab_action(self._macro_tab.open_templates_dialog),
            ),
            CommandItem(
                id="action.open_pack_dialog",
                title=tr("palette.cmd_open_pack_dialog"),
                category=act_lbl,
                keywords=("pack", "pacote", "zip", "mackerpack", "backup", "export"),
                icon_name="folder_open",
                enabled=not busy,
                priority=4,
                action=self._macro_tab_action(self._macro_tab.open_pack_dialog),
            ),
            CommandItem(
                id="action.open_backups",
                title=tr("palette.cmd_open_backups"),
                category=act_lbl,
                keywords=("backup", "backups", "historico", "restaurar", "restore"),
                icon_name="refresh",
                enabled=not busy,
                priority=4,
                action=self._macro_tab_action(self._macro_tab.open_backup_dialog),
            ),
            CommandItem(
                id="action.toggle_lock",
                title=tr("palette.cmd_toggle_lock"),
                category=act_lbl,
                keywords=("lock", "unlock", "bloquear", "desbloquear", "readonly"),
                icon_name="pin",
                enabled=not busy,
                priority=4,
                action=self._macro_tab_action(self._macro_tab.toggle_lock),
            ),
            CommandItem(
                id="action.toggle_keystroke_osd",
                title=tr("palette.cmd_toggle_keystroke_osd"),
                category=act_lbl,
                keywords=("osd", "keystroke", "teclas", "overlay", "mouse"),
                icon_name="command",
                enabled=True,
                priority=4,
                action=self._toggle_keystroke_osd_from_palette,
            ),
            CommandItem(
                id="action.toggle_click_points",
                title=tr("palette.cmd_toggle_click_points"),
                category=act_lbl,
                keywords=("points", "pontos", "jitter", "overlay", "fixo"),
                icon_name="clicker",
                enabled=True,
                priority=4,
                action=self._toggle_click_points_from_palette,
            ),
            CommandItem(
                id="action.toggle_target_border",
                title=tr("palette.cmd_toggle_target_border"),
                category=act_lbl,
                keywords=("border", "moldura", "target", "alvo", "overlay"),
                icon_name="pin",
                enabled=True,
                priority=4,
                action=self._toggle_target_border_from_palette,
            ),
            CommandItem(
                id="action.toggle_hud_lock",
                title=tr("palette.cmd_toggle_hud_lock"),
                category=act_lbl,
                keywords=("hud", "lock", "unlock", "travar", "destravar", "drag"),
                icon_name="pin",
                enabled=True,
                priority=4,
                action=self._toggle_hud_lock_from_palette,
            ),
            CommandItem(
                id="action.start_dry_run",
                title=tr("palette.cmd_start_dry_run"),
                category=act_lbl,
                keywords=("dry", "run", "dry-run", "ensaio", "simulacao", "preview"),
                icon_name="play",
                enabled=(not busy) and (not self._editor.document.is_empty)
                or self._is_dry_run_active(),
                priority=5,
                action=self._on_toggle_macro_dry_run,
            ),
            CommandItem(
                id="action.toggle_stats_panel",
                title=tr("palette.cmd_toggle_stats_panel"),
                category=act_lbl,
                keywords=("stats", "estatisticas", "recentes", "sessao", "recents"),
                icon_name="sidebar",
                enabled=True,
                priority=3,
                action=self._macro_tab_action(self._macro_tab.toggle_session_panel),
            ),
            CommandItem(
                id="action.reset_stats",
                title=tr("palette.cmd_reset_stats"),
                category=act_lbl,
                keywords=("stats", "reset", "limpar", "estatisticas", "clear"),
                icon_name="trash",
                enabled=True,
                priority=2,
                action=self._on_reset_stats_requested,
            ),
            CommandItem(
                id="nav.macro",
                title=tr("palette.cmd_go_macro"),
                category=nav_lbl,
                keywords=("tab", "aba", "macro"),
                icon_name="macro",
                enabled=True,
                priority=2,
                action=lambda: self._switch_page(0),
            ),
            CommandItem(
                id="nav.clicker",
                title=tr("palette.cmd_go_clicker"),
                category=nav_lbl,
                keywords=("tab", "aba", "autoclicker", "clicker"),
                icon_name="clicker",
                enabled=True,
                priority=2,
                action=lambda: self._switch_page(1),
            ),
            CommandItem(
                id="nav.keyholder",
                title=tr("palette.cmd_go_keyholder"),
                category=nav_lbl,
                keywords=("tab", "aba", "keyholder", "keys", "segurar"),
                icon_name="keyholder",
                enabled=True,
                priority=2,
                action=lambda: self._switch_page(2),
            ),
            CommandItem(
                id="nav.settings",
                title=tr("palette.cmd_go_settings"),
                category=nav_lbl,
                keywords=("tab", "aba", "config", "settings", "configuracoes"),
                icon_name="settings",
                enabled=True,
                priority=2,
                action=lambda: self._switch_page(3),
            ),
        ]

    def _on_hotkeys_changed(self, hotkeys: HotkeyConfig) -> None:
        self._config.hotkeys = hotkeys
        eff = self._resolve_effective_hotkeys(self._config.get_active_profile())
        self._apply_effective_hotkeys(eff)
        self._schedule_config_save()

    # --- Perfis por Jogo / Aplicativo (v3.3.0 - 3.4) ---

    def _flush_pending_profile_refresh(self) -> None:
        if self._pending_profile_refresh and not self._profile_combo.is_popup_open():
            self._pending_profile_refresh = False
            self._sync_profile_combos()

    def _sync_profile_combos(self) -> None:
        self._config.ensure_default_profile()
        if self._profile_combo.is_popup_open():
            self._pending_profile_refresh = True
        else:
            self._pending_profile_refresh = False
            self._profile_combo.blockSignals(True)
            self._profile_combo.clear()
            sel_idx = 0
            active_low = self._config.active_profile_id.lower()
            for idx, prof in enumerate(self._config.profiles):
                self._profile_combo.addItem(prof.name, prof.id)
                if prof.id.lower() == active_low:
                    sel_idx = idx
            if self._profile_combo.count() > 0:
                self._profile_combo.setCurrentIndex(sel_idx)
            self._profile_combo.blockSignals(False)
        self._settings_tab.set_profiles(
            self._config.profiles, self._config.active_profile_id
        )
        self._pip.set_profiles(
            self._config.profiles,
            self._config.active_profile_id,
            busy=self._is_any_operation_active(),
        )

    def _on_header_profile_activated(self, index: int) -> None:
        prof_id = str(self._profile_combo.itemData(index) or DEFAULT_PROFILE_ID)
        self._on_profile_selected(prof_id)

    def _on_profile_selected(self, profile_id: str) -> None:
        if not self.apply_profile(profile_id, interactive=True):
            self._sync_profile_combos()

    def _resolve_effective_hotkeys(self, profile: AppProfile) -> HotkeyConfig:
        if profile.hotkeys_override is None:
            return HotkeyConfig.from_dict(self._config.hotkeys.to_dict())
        eff = HotkeyConfig.from_dict(profile.hotkeys_override.to_dict())
        if eff.emergency_stop is None and self._config.hotkeys.emergency_stop is not None:
            eff.emergency_stop = self._config.hotkeys.emergency_stop
        return eff

    def _apply_effective_hotkeys(self, hotkeys: HotkeyConfig) -> None:
        self._effective_hotkeys = HotkeyConfig.from_dict(hotkeys.to_dict())
        self._hotkeys.pause()
        try:
            self._hotkeys.set_config(hotkeys)
            self._hotkeys.set_dynamic_bindings(self._config.dynamic_hotkeys)
            self._macro_tab.set_hotkey_labels(hotkeys)
            self._clicker_tab.set_hotkey_labels(hotkeys)
            self._clicker_tab._refresh_hold_warning()
        finally:
            self._hotkeys.resume()

    def _apply_profile_target(self, target: TargetWindowConfig) -> None:
        safe_target = TargetWindowConfig.from_dict(target.to_dict(include_hwnd=False))
        safe_target.hwnd = 0
        self._config.target_window = safe_target
        self._keyholder.update_config(
            self._config.key_holder,
            target_window=self._config.target_window,
        )
        self._clicker_tab.set_target_window(self._config.target_window)
        self._refresh_target_windows(preserve_saved=True)

    def _apply_profile_macro_category(self, category: str) -> None:
        self._macro_tab.set_selected_library_category(category or None)
        self._refresh_macro_library()

    def _apply_profile_default_macro(self, macro_path_str: str) -> None:
        raw = macro_path_str.strip()
        if not raw:
            return
        candidate = Path(raw)
        if not candidate.is_file():
            self.statusBar().showMessage(
                tr("profiles.macro_missing", path=raw), 5000
            )
            return
        doc = load_macro(candidate)
        self._current_macro_path = candidate
        self._config.last_macro_path = str(candidate)
        self._macro_tab.set_capture_filters(doc.capture_filters)
        self._macro_tab.load_document_into_ui(doc, dirty=False)
        self._update_window_title()
        self._refresh_macro_library()

    def _apply_profile_preset(self, preset_name: str) -> None:
        name = preset_name.strip()
        if not name:
            return
        if any(p.name.lower() == name.lower() for p in self._config.autoclicker_presets):
            self._clicker_tab.apply_preset_by_name(name)

    def _apply_profile_theme(self, theme: ThemeName) -> None:
        self._apply_theme(normalize_theme(theme))

    def apply_profile(
        self,
        profile_id: str,
        *,
        interactive: bool = True,
        save_config_after: bool = True,
        respect_initial_macro: bool = False,
    ) -> bool:
        """Aplica perfil de forma atômica com rollback integral em erro."""
        if self._is_any_operation_active():
            self.statusBar().showMessage(tr("profiles.blocked_busy"), 4000)
            return False
        profile = self._config.get_profile(profile_id)
        if profile is None:
            return False

        self._settings_tab.cancel_active_captures()
        self._clicker_tab.cancel_key_capture()

        target_macro_raw = profile.default_macro_path.strip()
        if (
            not respect_initial_macro
            and target_macro_raw
            and self._editor.is_dirty
        ):
            cand = Path(target_macro_raw)
            if not self._same_path(self._current_macro_path, cand) and interactive:
                if not self._confirm_discard_unsaved():
                    return False

        # Snapshot completo para rollback transacional
        prev_profile_id = self._config.active_profile_id
        prev_target = TargetWindowConfig.from_dict(
            self._config.target_window.to_dict(include_hwnd=False)
        )
        prev_category, _prev_fav, _prev_query = self._macro_tab.get_library_filters()
        prev_hotkeys = HotkeyConfig.from_dict(self._effective_hotkeys.to_dict())
        prev_theme = self._theme
        prev_macro_path = self._current_macro_path
        prev_doc = MacroDocument.from_dict(self._editor.document.to_dict())
        prev_dirty = self._editor.is_dirty
        prev_clicker_cfg = AutoClickerConfig.from_dict(
            self._clicker_tab.get_config().to_dict()
        )

        try:
            self._config.active_profile_id = profile.id
            self._apply_profile_target(profile.target_window)
            self._apply_profile_macro_category(profile.macro_category)
            if not respect_initial_macro:
                self._apply_profile_default_macro(profile.default_macro_path)
            self._apply_profile_preset(profile.autoclicker_preset)
            self._apply_profile_theme(profile.theme or self._config.theme)
            self._apply_effective_hotkeys(self._resolve_effective_hotkeys(profile))
            self._sync_profile_combos()
            self._sync_pip_view()
            if save_config_after:
                self._schedule_config_save()
            self.statusBar().showMessage(
                tr("profiles.switched", name=profile.name), 3500
            )
            return True
        except Exception as exc:
            _logger.warning("Erro ao aplicar perfil '%s', executando rollback: %s", profile.id, exc)
            self._config.active_profile_id = prev_profile_id
            self._config.target_window = prev_target
            self._refresh_target_windows(preserve_saved=True)
            self._macro_tab.set_selected_library_category(prev_category)
            self._current_macro_path = prev_macro_path
            self._macro_tab.load_document_into_ui(prev_doc, dirty=prev_dirty)
            self._clicker_tab.set_config(prev_clicker_cfg)
            self._apply_theme(prev_theme)
            self._apply_effective_hotkeys(prev_hotkeys)
            self._refresh_macro_library()
            self._sync_profile_combos()
            self._sync_pip_view()
            return False

    def _on_create_profile(self, from_current: bool) -> None:
        if self._is_any_operation_active():
            return
        name, ok = QInputDialog.getText(
            self._dialog_parent(),
            tr("profiles.new_btn"),
            tr("profiles.field_name"),
        )
        if not ok or not name.strip():
            return
        cleaned = name.strip()
        slug = sanitize_macro_filename(cleaned).lower().replace(" ", "_")
        base_id = slug or "profile"
        new_id = base_id
        suffix = 2
        while self._config.get_profile(new_id) is not None:
            new_id = f"{base_id}_{suffix}"
            suffix += 1
        if from_current:
            prev_active = self._config.get_active_profile()
            cat, _fav, _q = self._macro_tab.get_library_filters()
            preset_name = str(self._clicker_tab._preset_combo.currentData() or "")
            hk_copy = (
                HotkeyConfig.from_dict(prev_active.hotkeys_override.to_dict())
                if prev_active.hotkeys_override is not None
                else None
            )
            prof = AppProfile(
                id=new_id,
                name=cleaned,
                target_window=TargetWindowConfig.from_dict(
                    self._config.target_window.to_dict(include_hwnd=False)
                ),
                macro_category=cat or "",
                default_macro_path=(
                    str(self._current_macro_path) if self._current_macro_path else ""
                ),
                autoclicker_preset=preset_name,
                theme=self._theme if self._theme != self._config.theme else None,
                hotkeys_override=hk_copy,
            )
        else:
            prof = AppProfile(id=new_id, name=cleaned)
        self._config.profiles.append(prof)
        self.apply_profile(prof.id, interactive=False)
        self._settings_tab.profiles_changed.emit()

    def _on_edit_profile(self, profile_id: str) -> None:
        if self._is_any_operation_active():
            return
        prof = self._config.get_profile(profile_id)
        if prof is None:
            return
        cats = list_library_categories(self._macros_dir)
        presets = [p.name for p in self._config.autoclicker_presets]
        macros = [(e.name, str(e.path)) for e in self._library_entries]
        dlg = ProfileEditDialog(
            prof,
            categories=cats,
            preset_names=presets,
            macro_paths=macros,
            parent=self._dialog_parent(),
        )
        if dlg.exec() != dlg.DialogCode.Accepted:
            return
        updated = dlg.build_profile()
        for idx, item in enumerate(self._config.profiles):
            if item.id.lower() == prof.id.lower():
                self._config.profiles[idx] = updated
                break
        if self._config.active_profile_id.lower() == updated.id.lower():
            self.apply_profile(updated.id, interactive=False)
        else:
            self._sync_profile_combos()
            self._schedule_config_save()
        self._settings_tab.profiles_changed.emit()

    def _on_duplicate_profile(self, profile_id: str) -> None:
        if self._is_any_operation_active():
            return
        src = self._config.get_profile(profile_id)
        if src is None:
            return
        new_id = f"{src.id}_copy"
        suffix = 2
        while self._config.get_profile(new_id) is not None:
            new_id = f"{src.id}_copy_{suffix}"
            suffix += 1
        data = src.to_dict()
        data["id"] = new_id
        data["name"] = f"{src.name}{tr('library.copy_suffix')}"
        clone = AppProfile.from_dict(data)
        self._config.profiles.append(clone)
        self._sync_profile_combos()
        self._settings_tab.profiles_changed.emit()
        self._schedule_config_save()

    def _on_rename_profile(self, profile_id: str) -> None:
        if self._is_any_operation_active():
            return
        if profile_id.strip().lower() == DEFAULT_PROFILE_ID:
            return
        prof = self._config.get_profile(profile_id)
        if prof is None:
            return
        name, ok = QInputDialog.getText(
            self._dialog_parent(),
            tr("profiles.rename_btn"),
            tr("profiles.field_name"),
            text=prof.name,
        )
        if not ok or not name.strip():
            return
        prof.name = name.strip()
        self._sync_profile_combos()
        self._settings_tab.profiles_changed.emit()
        self._schedule_config_save()

    def _on_delete_profile(self, profile_id: str) -> None:
        if self._is_any_operation_active():
            return
        if profile_id.strip().lower() == DEFAULT_PROFILE_ID:
            self.statusBar().showMessage(tr("profiles.cannot_delete_default"), 4000)
            return
        prof = self._config.get_profile(profile_id)
        if prof is None:
            return
        ans = QMessageBox.question(
            self._dialog_parent(),
            tr("profiles.delete_btn"),
            tr("profiles.delete_confirm", name=prof.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._config.profiles = [
            p for p in self._config.profiles if p.id.lower() != prof.id.lower()
        ]
        if self._config.active_profile_id.lower() == prof.id.lower():
            self.apply_profile(DEFAULT_PROFILE_ID, interactive=False)
        else:
            self._sync_profile_combos()
            self._schedule_config_save()
        self._settings_tab.profiles_changed.emit()

    def _on_theme_changed(self, theme_str: str) -> None:
        theme = normalize_theme(theme_str)
        self._config.theme = theme
        self._apply_theme(theme)
        self._schedule_config_save()

    def _on_language_changed(self, lang_str: str) -> None:
        lang = set_language(normalize_language(lang_str))
        self._config.language = lang
        self.retranslate_ui()
        self._schedule_config_save()
        self.statusBar().showMessage(
            tr("status.language_changed", label=LANGUAGE_LABELS[lang]), 3000
        )

    def retranslate_ui(self) -> None:
        titles = (
            tr("nav.macro"),
            tr("nav.autoclicker"),
            tr("nav.keyholder"),
            tr("nav.settings"),
        )
        self.PAGE_TITLES = titles
        cur_idx = self._stack.currentIndex()
        if 0 <= cur_idx < len(titles):
            self._page_heading.setText(titles[cur_idx])
        for btn, title in zip(self._nav_buttons, titles):
            btn.setProperty("fullLabel", title)
            btn.setToolTip(title)
            btn.setText("" if self._rail_compact else f"  {title}")
        self._rail_toggle_btn.setToolTip(tr("nav.sidebar_toggle_tooltip"))
        self._target_lbl.setText(tr("header.target_label"))
        self._target_lbl.setToolTip(tr("header.target_tooltip"))
        self._profile_combo.setToolTip(tr("header.profile_tooltip"))
        self._target_combo.setToolTip(tr("header.target_combo_tooltip"))
        self._target_combo.blockSignals(True)
        if self._target_combo.count() > 0:
            self._target_combo.setItemText(0, tr("header.target_any"))
        self._target_combo.blockSignals(False)
        self._refresh_win_btn.setToolTip(tr("header.refresh_windows_tooltip"))
        self._pin_btn.setToolTip(tr("header.pin_tooltip"))
        self._palette_btn.setText(tr("header.palette_btn"))
        self._palette_btn.setToolTip(tr("header.palette_tooltip"))
        if self._status_admin_lbl is not None:
            self._status_admin_lbl.setText(tr("header.admin_badge"))
        if self._status_admin_btn is not None:
            self._status_admin_btn.setText(tr("header.elevate_uac"))
        self._pip_btn.setText(tr("header.pip"))
        self._pip_btn.setToolTip(tr("header.pip_tooltip"))
        if hasattr(self, "_tray") and self._tray is not None:
            if self._tray_menu is not None:
                self._populate_tray_menu(self._tray_menu)
            elif hasattr(self, "_tray_show_action"):
                self._tray_show_action.setText(tr("tray.open"))
        self._macro_tab.retranslate_ui()
        self._clicker_tab.retranslate_ui()
        self._keyholder_tab.retranslate_ui()
        self._settings_tab.retranslate_ui()
        self._settings_tab.set_anti_afk_running(self._anti_afk.is_running)
        self._refresh_sleep_timer_ui()
        self._pip.retranslate_ui()
        self._refresh_diagnostics_panel()
        self._header_host.sync_height()
        self._macro_tab._sync_flow_containers()
        self._sync_pip_view()
        if self._pip.isVisible():
            self._pip.adjustSize()

    def _on_settings_options_changed(self) -> None:
        opts = self._settings_tab.get_options()
        self._config.pip_opacity = int(opts["pip_opacity"])  # type: ignore[call-overload]
        self._config.pip_auto_fade = bool(opts["pip_auto_fade"])
        self._config.pip_focus_target_on_start = bool(opts["pip_focus_target_on_start"])
        self._config.beep_feedback = bool(opts["beep_feedback"])
        self._config.show_hud = bool(opts["show_hud"])
        self._config.minimize_to_tray = bool(opts["minimize_to_tray"])
        self._config.countdown_s = int(opts["countdown_s"])  # type: ignore[call-overload]
        self._config.ignore_macker_window_on_record = bool(
            opts["ignore_macker_window_on_record"]
        )
        self._config.stop_on_user_input = bool(opts["stop_on_user_input"])
        ua = str(opts["user_input_action"])
        self._config.user_input_action = "pause" if ua == "pause" else "stop"
        self._config.user_move_threshold_px = int(opts["user_move_threshold_px"])  # type: ignore[call-overload]
        self._config.check_updates_on_startup = bool(opts["check_updates_on_startup"])
        if not self._config.stop_on_user_input:
            self._user_input_guard.disarm()
        self._pip.set_opacity_config(
            self._config.pip_opacity, self._config.pip_auto_fade
        )
        if not self._config.show_hud:
            self._hud.hide()
        self._schedule_config_save()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._should_show_onboarding():
            QTimer.singleShot(0, self._maybe_show_onboarding)

    def _should_show_onboarding(self) -> bool:
        if self._config.onboarding_completed or self._onboarding_checked:
            return False
        if not self._enable_hooks:
            return False
        if self._headless or self._start_minimized:
            return False
        if QApplication.platformName().lower() == "offscreen":
            return False
        if self._is_restarting or self.isMinimized():
            return False
        if self._had_initial_macro_file:
            return False
        return True

    def _maybe_show_onboarding(self) -> None:
        if not self._should_show_onboarding():
            return
        self._onboarding_checked = True
        self.open_onboarding_dialog(mark_completed=True)

    def open_onboarding_dialog(self, *, mark_completed: bool = True) -> None:
        self._settings_tab.cancel_active_captures()
        self._hotkeys.pause()
        try:
            dlg = OnboardingDialog(theme=self._theme, parent=self._dialog_parent())
            dlg.exec()
        finally:
            self._hotkeys.resume()
            if mark_completed and not self._config.onboarding_completed:
                self._config.onboarding_completed = True
                self._schedule_config_save()

    def _start_update_check(self, *, manual: bool) -> None:
        if self._update_check_in_progress or self._update_cancel_event.is_set():
            return
        self._update_check_in_progress = True
        if manual:
            self._settings_tab.set_update_status("Verificando atualizações...", busy=True)

        def _worker() -> None:
            result = self._update_service.check_for_updates(
                cancel_event=self._update_cancel_event
            )
            if not self._update_cancel_event.is_set():
                self._bridge.update_check_finished.emit(result, manual)

        threading.Thread(target=_worker, name="macker-update-check", daemon=True).start()

    def _on_update_check_finished(self, result_obj: object, manual: bool) -> None:
        self._update_check_in_progress = False
        if not isinstance(result_obj, UpdateCheckResult):
            if manual:
                self._settings_tab.set_update_status("Erro ao verificar.", busy=False)
            return
        result = result_obj

        if result.status == "error":
            if manual:
                self._settings_tab.set_update_status("Falha na verificação.", busy=False)
                self.statusBar().showMessage(result.error_message, 5000)
                QMessageBox.information(
                    self._dialog_parent(),
                    "Verificar atualizações",
                    result.error_message,
                )
            return

        if result.status == "up_to_date":
            if manual:
                self._settings_tab.set_update_status(
                    f"Atualizado (v{result.current_version})", busy=False
                )
                QMessageBox.information(
                    self._dialog_parent(),
                    "Verificar atualizações",
                    f"Você já está na versão mais recente (v{result.current_version}).",
                )
            return

        # update_available
        self._settings_tab.set_update_status(
            f"Nova versão: v{result.latest_version}", busy=False
        )
        self.statusBar().showMessage(
            f"Nova versão do Macker disponível: v{result.latest_version}", 6000
        )
        if manual:
            self._open_update_dialog(result)

    def _open_update_dialog(self, result: UpdateCheckResult) -> None:
        self._settings_tab.cancel_active_captures()
        self._hotkeys.pause()
        try:
            dlg = UpdateDialog(
                result,
                self._update_service,
                on_install_verified=self._launch_verified_installer,
                theme=self._theme,
                parent=self._dialog_parent(),
            )
            dlg.exec()
        finally:
            if not self._force_quit:
                self._hotkeys.resume()

    def _launch_verified_installer(self, installer_path: Path) -> None:
        if not installer_path.is_file():
            return
        self._stop_active_operations_for_dialog()
        self._force_quit = True
        self.shutdown()
        if self._on_release_single_instance is not None:
            self._on_release_single_instance()
        try:
            subprocess.Popen([str(installer_path)])
        except OSError as exc:
            _logger.error("Falha ao iniciar instalador verificado: %s", exc)
        QApplication.quit()

    @staticmethod
    def _extract_dropped_macro_path(mime_data: QMimeData | None) -> Path | None:
        if mime_data is None or not mime_data.hasUrls():
            return None
        urls = mime_data.urls()
        if len(urls) != 1:
            return None
        url = urls[0]
        if not url.isLocalFile():
            return None
        candidate = Path(url.toLocalFile())
        if not candidate.is_file():
            return None
        if not is_supported_macro_file(candidate):
            return None
        return candidate

    def _set_drop_active(self, active: bool) -> None:
        val = "true" if active else "false"
        if self._central_root.property("dropActive") == val:
            return
        self._central_root.setProperty("dropActive", val)
        _repolish(self._central_root)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if (
            not self._is_any_operation_active()
            and self._extract_dropped_macro_path(event.mimeData()) is not None
        ):
            self._set_drop_active(True)
            self.statusBar().showMessage("Solte para abrir a macro...", 2000)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if (
            not self._is_any_operation_active()
            and self._extract_dropped_macro_path(event.mimeData()) is not None
        ):
            event.acceptProposedAction()
            return
        self._set_drop_active(False)
        event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._set_drop_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drop_active(False)
        if self._is_any_operation_active():
            self.statusBar().showMessage(
                "Pare a operação atual antes de abrir outro arquivo.", 4000
            )
            event.ignore()
            return
        target = self._extract_dropped_macro_path(event.mimeData())
        if target is None:
            event.ignore()
            return
        event.acceptProposedAction()
        QTimer.singleShot(0, lambda p=target: self.open_macro_from_external_path(p))

    def _restore_window_preserving_state(self) -> None:
        if self.isMinimized():
            self.showNormal()
        elif not self.isVisible():
            self.show()
        self.raise_()
        self.activateWindow()

    # --- V3.6 Automation, Playlist, Startup & Headless IPC ---

    def _effective_startup_manager(self) -> StartupManager | None:
        if self._startup_manager is not None:
            return self._startup_manager
        if self._is_real_input_allowed():
            self._startup_manager = StartupManager()
            return self._startup_manager
        return None

    def _open_playlist_from_palette(self) -> None:
        self._switch_page(0)
        self._macro_tab.open_playlist_dialog()

    def _toggle_auto_profile_from_palette(self) -> None:
        new_val = not self._config.auto_switch_profile_on_focus
        self._on_automation_settings_changed(
            new_val,
            self._config.profile_switch_poll_ms,
            self._config.anti_afk,
            self._config.sleep_timer,
        )
        self._settings_tab.set_automation_config(
            self._config.auto_switch_profile_on_focus,
            self._config.profile_switch_poll_ms,
            self._config.anti_afk,
            self._config.sleep_timer,
        )

    def _on_playlist_play_requested(self, playlist_obj: object) -> None:
        if not isinstance(playlist_obj, MacroPlaylist):
            return
        if self._is_any_operation_active():
            self.statusBar().showMessage(tr("playlist.busy_warning"), 4000)
            return
        base_dir = self._current_macro_path.parent if self._current_macro_path else self._macros_dir
        if self._playlist_player.play(
            playlist_obj,
            target_window=self._config.target_window,
            base_dir=base_dir,
        ):
            self._sync_busy_states()
            self._sync_polling_timer()

    def _on_playlist_state_changed(self, state: str) -> None:
        self._sync_busy_states()
        if state == "running":
            self._set_status_pill("REPRODUZINDO", "playing")
        elif state == "idle":
            if not self._recorder.is_recording and not self._player.is_playing and not self._autoclicker.is_running:
                self._set_status_pill("PRONTO", "idle")
                self.statusBar().showMessage(tr("playlist.status_finished"), 4000)
        self._sync_polling_timer()

    def _on_playlist_step_changed(self, step_index: int, step_state: str, error_msg: str) -> None:
        if step_state == "running":
            self.statusBar().showMessage(
                tr("playlist.status_running", step=step_index + 1), 3000
            )
        elif step_state == "error":
            self.statusBar().showMessage(
                tr("playlist.status_step_error", step=step_index + 1, error=error_msg),
                5000,
            )

    def _on_profile_watch_matched(self, profile_id: str) -> None:
        if self._is_any_operation_active():
            return
        if not self._config.auto_switch_profile_on_focus:
            return
        if profile_id.strip().lower() == self._config.active_profile_id.strip().lower():
            return
        self.apply_profile(profile_id, interactive=False)

    def _on_automation_settings_changed(
        self,
        auto_switch: bool,
        poll_ms: int,
        anti_afk_obj: object,
        sleep_timer_obj: object,
    ) -> None:
        self._config.auto_switch_profile_on_focus = bool(auto_switch)
        self._config.profile_switch_poll_ms = max(150, min(5000, int(poll_ms)))
        self._profile_watcher.set_poll_interval_ms(self._config.profile_switch_poll_ms)
        if isinstance(anti_afk_obj, AntiAfkConfig):
            self._config.anti_afk = AntiAfkConfig.from_dict(anti_afk_obj.to_dict())
        if isinstance(sleep_timer_obj, SleepTimerConfig):
            self._config.sleep_timer = SleepTimerConfig.from_dict(
                sleep_timer_obj.to_dict()
            )
        if self._enable_hooks and self._config.auto_switch_profile_on_focus:
            if not self._profile_watcher.is_running:
                self._profile_watcher.start()
        elif self._profile_watcher.is_running:
            self._profile_watcher.stop(wait=False)
        self._schedule_config_save()

    def _on_anti_afk_toggle_requested(self) -> None:
        if self._anti_afk.is_running:
            self._anti_afk.stop(wait=False)
        else:
            self._anti_afk.start(
                self._config.anti_afk,
                target_window=self._config.target_window,
            )
        self._settings_tab.set_anti_afk_running(self._anti_afk.is_running)

    def _on_anti_afk_state_changed(self, state: str) -> None:
        self._settings_tab.set_anti_afk_running(state != "idle")

    def _refresh_sleep_timer_ui(self) -> None:
        if not self._sleep_timer.is_active:
            if self._sleep_ui_timer.isActive():
                self._sleep_ui_timer.stop()
            self._settings_tab.set_sleep_timer_status(
                tr("sleep_timer.status_inactive"), active=False
            )
            return
        rem = self._sleep_timer.remaining_seconds()
        if rem is None:
            text = tr("sleep_timer.status_idle_only")
        else:
            hrs, rem_s = divmod(max(0, rem), 3600)
            mins, secs = divmod(rem_s, 60)
            formatted = f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs > 0 else f"{mins:02d}:{secs:02d}"
            text = tr("sleep_timer.status_remaining", time=formatted)
        self._settings_tab.set_sleep_timer_status(text, active=True)
        if not self._sleep_ui_timer.isActive():
            self._sleep_ui_timer.start()

    def _on_sleep_timer_toggle_requested(self) -> None:
        if self._sleep_timer.is_active:
            self._sleep_timer.stop(wait=False)
            self._sleep_ui_timer.stop()
        else:
            self._sleep_timer.start(self._config.sleep_timer)
        self._refresh_sleep_timer_ui()

    def _on_sleep_timer_triggered(self, reason: str) -> None:
        self._sleep_ui_timer.stop()
        if self._config.sleep_timer.action == "pause_all":
            if self._player.is_playing:
                self._player.pause()
            if self._autoclicker.is_running:
                self._autoclicker.pause()
            if self._keyholder.is_running:
                self._keyholder.pause_by_user()
            self._sync_busy_states()
        else:
            self._emergency_stop_all()
        self._refresh_sleep_timer_ui()
        self.statusBar().showMessage(
            tr("sleep_timer.status_triggered", reason=reason), 5000
        )

    def _on_startup_settings_changed(self, enabled: bool, minimized: bool) -> None:
        self._config.start_with_windows = bool(enabled)
        self._config.start_minimized = bool(minimized)
        mgr = self._effective_startup_manager()
        if mgr is not None:
            try:
                mgr.sync(bool(enabled), minimized=bool(minimized))
            except OSError as exc:
                _logger.warning("Falha ao atualizar inicialização com o Windows: %s", exc)
        self._schedule_config_save()

    def _on_ipc_command(self, action: str, file_path: str) -> None:
        if self._pip_active:
            self.exit_pip_mode("macro")
        self._restore_window_preserving_state()
        if action == "open_file" and file_path:
            self.open_macro_from_external_path(Path(file_path))

    def handle_ipc_request(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Despacha requisições IPC de forma thread-safe (sem restaurar janela em ações headless)."""
        if self._shutting_down_event.is_set():
            return {"ok": False, "error": "shutting_down"}
        app = QApplication.instance()
        is_main_thread = (
            app is not None and QThread.currentThread() is app.thread()
        ) or (app is None and threading.current_thread() is threading.main_thread())
        if is_main_thread:
            return self._dispatch_ipc_request(payload)

        done_event = threading.Event()
        result_box: dict[str, Any] = {}
        entry = (payload, done_event, result_box)
        with self._ipc_req_lock:
            if self._shutting_down_event.is_set():
                return {"ok": False, "error": "shutting_down"}
            self._pending_ipc_requests.append(entry)
        self._bridge.ipc_request_queued.emit(entry)
        if not done_event.wait(timeout=1.2):
            with self._ipc_req_lock:
                if entry in self._pending_ipc_requests:
                    self._pending_ipc_requests.remove(entry)
            return {
                "ok": False,
                "error": "shutting_down" if self._shutting_down_event.is_set() else "timeout",
            }
        return result_box.get("response", {"ok": False, "error": "shutting_down"})

    def _on_ipc_request_queued(self, entry_obj: object) -> None:
        if not isinstance(entry_obj, tuple) or len(entry_obj) != 3:
            return
        payload, done_event, result_box = entry_obj
        with self._ipc_req_lock:
            if entry_obj in self._pending_ipc_requests:
                self._pending_ipc_requests.remove(entry_obj)
        if self._shutting_down_event.is_set():
            result_box["response"] = {"ok": False, "error": "shutting_down"}
            done_event.set()
            return
        try:
            result_box["response"] = self._dispatch_ipc_request(payload)
        except Exception as exc:
            _logger.exception("Erro ao despachar requisição IPC")
            result_box["response"] = {"ok": False, "error": str(exc)}
        finally:
            done_event.set()

    def _dispatch_ipc_request(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = str(payload.get("action") or "").strip()
        if action == "status":
            return {
                "ok": True,
                "version": __version__,
                "active_profile_id": self._config.active_profile_id,
                "player_state": self._player.state,
                "clicker_state": self._autoclicker.state,
                "anti_afk_running": self._anti_afk.is_running,
                "recorder_active": self._recorder.is_recording,
                "current_macro_name": self._editor.document.name,
                "sleep_timer_remaining_s": self._sleep_timer.remaining_seconds(),
            }
        if action == "stop_all":
            self._emergency_stop_all()
            return {"ok": True}
        if action == "switch_profile":
            pid = str(payload.get("profile_id") or "").strip()
            if not pid:
                return {"ok": False, "error": "missing_profile_id"}
            ok = self.apply_profile(pid, interactive=False)
            return {
                "ok": ok,
                "active_profile_id": self._config.active_profile_id,
            } if ok else {"ok": False, "error": "profile_switch_failed"}
        if action == "clicker_control":
            cmd = str(payload.get("command") or "").strip().lower()
            if cmd == "stop":
                if self._autoclicker.is_running:
                    self._autoclicker.stop(wait=False)
                self._sync_busy_states()
                return {"ok": True, "clicker_state": self._autoclicker.state}
            if cmd == "start":
                if self._autoclicker.is_paused_by_user:
                    self._autoclicker.resume()
                    return {"ok": True, "clicker_state": self._autoclicker.state}
                if self._autoclicker.is_running:
                    return {"ok": True, "clicker_state": self._autoclicker.state}
                if self._is_any_operation_active():
                    return {"ok": False, "error": "busy"}
                cfg = self._clicker_tab.get_config()
                started = self._autoclicker.start(
                    cfg, target_window=self._config.target_window
                )
                self._sync_busy_states()
                self._sync_polling_timer()
                return (
                    {"ok": True, "clicker_state": self._autoclicker.state}
                    if started
                    else {"ok": False, "error": "start_failed"}
                )
            if cmd == "toggle":
                self._toggle_autoclicker(from_hotkey=False)
                return {"ok": True, "clicker_state": self._autoclicker.state}
            return {"ok": False, "error": "invalid_command"}
        if action == "play_macro":
            if self._is_any_operation_active():
                return {"ok": False, "error": "busy"}
            raw_path = payload.get("path")
            doc = self._editor.document
            if raw_path is not None and str(raw_path).strip():
                path_str = str(raw_path).strip()
                if path_str.startswith(("\\\\", "//")) or path_str.lower().startswith(
                    "\\\\?\\unc\\"
                ):
                    return {"ok": False, "error": "unc_blocked"}
                candidate = Path(path_str)
                if not is_supported_macro_file(candidate):
                    return {"ok": False, "error": "unsupported_extension"}
                if not candidate.is_file():
                    return {"ok": False, "error": "file_not_found"}
                try:
                    doc = load_macro(candidate)
                except Exception:
                    return {"ok": False, "error": "load_failed"}
                self._current_macro_path = candidate
                self._config.last_macro_path = str(candidate)
                self._macro_tab.set_capture_filters(doc.capture_filters)
                self._macro_tab.load_document_into_ui(doc, dirty=False)
                self._update_window_title()
                self._refresh_macro_library()
            if doc.is_empty:
                return {"ok": False, "error": "empty_macro"}
            repeat_opt: int | None = None
            if "repeat" in payload and payload["repeat"] is not None:
                repeat_opt = max(1, int(payload["repeat"]))
            speed_opt: float | None = None
            if "speed" in payload and payload["speed"] is not None:
                speed_opt = float(payload["speed"])
            ok = self._player.play(
                doc,
                repeat=repeat_opt,
                speed=speed_opt,
                target_window=self._config.target_window,
            )
            self._sync_busy_states()
            self._sync_polling_timer()
            return (
                {
                    "ok": True,
                    "macro_name": doc.name,
                    "player_state": self._player.state,
                }
                if ok
                else {"ok": False, "error": "play_failed"}
            )
        if action in ("activate", "open_file"):
            self._on_ipc_command(action, str(payload.get("path") or ""))
            return {"ok": True}
        return {"ok": False, "error": "unknown_action"}

    def _on_hook_error(self, message: str) -> None:
        detail = str(message or "").strip() or "Erro nos hooks globais Win32."
        _logger.warning("Aviso de hook global: %s", detail)
        self.statusBar().showMessage(f"Aviso de hook global: {detail}", 8000)

    def open_macro_from_external_path(self, path: Path) -> bool:
        """Abre um arquivo de macro vindo da CLI ou IPC respeitando operações ativas e dirty."""
        if self._is_any_operation_active():
            self.statusBar().showMessage(
                "Pare a operação atual antes de abrir outro arquivo.", 5000
            )
            return False
        raw_path = str(path)
        if raw_path.startswith(("\\\\", "//")) or raw_path.lower().startswith("\\\\?\\unc\\"):
            self.statusBar().showMessage(
                "Caminho de rede UNC bloqueado por segurança.", 5000
            )
            return False
        if not is_supported_macro_file(Path(raw_path)):
            self.statusBar().showMessage(
                "Formato de arquivo de macro não suportado.", 5000
            )
            return False
        try:
            target = Path(raw_path).resolve()
        except OSError:
            target = Path(os.path.abspath(raw_path))
        if not target.is_file():
            self.statusBar().showMessage("Arquivo de macro não encontrado.", 5000)
            return False
        if not self._confirm_discard_unsaved():
            return False
        try:
            doc = load_macro(target)
        except Exception as exc:
            QMessageBox.warning(
                self._dialog_parent(),
                "Não foi possível abrir a macro",
                f"Falha ao carregar '{target.name}':\n{exc}",
            )
            return False

        self._switch_page(0)
        self._current_macro_path = target
        self._config.last_macro_path = str(target)
        self._macro_tab.set_capture_filters(doc.capture_filters)
        self._macro_tab.load_document_into_ui(doc, dirty=False)
        self._usage_stats.record_recent_macro(target, name=doc.name, save=True)
        self._refresh_usage_stats_ui()
        self._update_window_title()
        self._refresh_macro_library()
        self._schedule_config_save()
        self.statusBar().showMessage(f"Aberta: {target.name}", 4000)
        return True

    def _recover_after_cancelled_restart(self) -> None:
        self._update_cancel_event.clear()
        self._update_check_in_progress = False
        if self._on_reacquire_single_instance is not None:
            self._on_reacquire_single_instance()
        self._hotkeys.reopen()
        if self._enable_hooks and not self._hook_manager.start():
            self._on_hook_error(
                self._hook_manager.last_error
                or "Falha ao reiniciar hooks globais Win32."
            )
        self._sync_macros_watcher_paths()
        if self._tray is not None:
            self._tray.show()

    def _on_restart_as_admin(self) -> None:
        self._stop_active_operations_for_dialog()
        if not self._confirm_discard_unsaved():
            return
        self.shutdown()
        if self._on_release_single_instance is not None:
            self._on_release_single_instance()
        if restart_as_admin(extra_args=("--restarting",)):
            self._force_quit = True
            QApplication.quit()
        else:
            self._recover_after_cancelled_restart()
            self.statusBar().showMessage("Elevação UAC cancelada.", 3000)

    # --- Overlays, Dry-Run & Estatísticas Locais (v3.8.0) ---

    def _on_playback_progress_ms(self, ms: object) -> None:
        val = int(ms) if isinstance(ms, int) and not isinstance(ms, bool) else None
        self._last_playback_progress_ms = val
        self._macro_tab.set_playhead_ms(val)

    def _apply_overlay_config(self) -> None:
        ov = self._config.overlays
        self._keystroke_osd.configure(
            anchor=ov.keystroke_osd_anchor,
            custom_x=ov.keystroke_osd_x,
            custom_y=ov.keystroke_osd_y,
            opacity=ov.keystroke_osd_opacity,
            fade_ms=ov.keystroke_osd_fade_ms,
            max_items=ov.keystroke_osd_max_items,
            show_mouse=ov.keystroke_osd_show_mouse,
        )
        if not ov.keystroke_osd_enabled:
            self._keystroke_osd.clear()
            self._osd_active_modifiers.clear()
        self._sync_osd_hook_listeners()

        self._click_points_overlay.set_visible_layers(
            ov.click_points_show_autoclicker,
            ov.click_points_show_macro,
        )
        self._click_points_overlay.set_macro_points(
            self._macro_tab.extract_click_points(
                max_markers=ov.click_points_max_macro_markers
            ),
            max_markers=ov.click_points_max_macro_markers,
        )
        ac_enabled, ac_x, ac_y, ac_jitter = self._clicker_tab.get_overlay_point_state()
        self._click_points_overlay.set_autoclicker_point(
            ac_enabled, ac_x, ac_y, ac_jitter
        )
        self._click_points_overlay.set_overlay_enabled(
            ov.click_points_overlay_enabled
        )

        self._picker_overlay.configure_loupe(
            enabled=ov.picker_loupe_enabled,
            zoom=ov.picker_loupe_zoom,
            color_format=ov.picker_color_format,
        )
        self._target_border_overlay.set_thickness(ov.target_border_thickness_px)
        self._sync_target_border()

        self._hud.set_modules(
            show_progress=ov.hud_show_progress,
            show_eta=ov.hud_show_eta,
            show_cps=ov.hud_show_cps,
        )
        self._hud.set_saved_position(ov.hud_x, ov.hud_y)
        self._hud.set_unlocked(ov.hud_unlocked)
        self._dry_run_overlay.configure(
            show_trail=ov.dry_run_show_trail,
            show_ripples=ov.dry_run_show_ripples,
        )
        self._macro_tab.set_session_panel_collapsed(ov.session_panel_collapsed)

    def _on_overlay_config_changed(self) -> None:
        self._config.overlays = self._settings_tab.collect_overlay_config()
        self._apply_overlay_config()
        self._schedule_config_save()

    def _on_hud_unlock_toggled(self, unlocked: bool) -> None:
        self._config.overlays.hud_unlocked = bool(unlocked)
        self._hud.set_unlocked(bool(unlocked))
        self._schedule_config_save()

    def _on_hud_position_changed(self, x: int, y: int) -> None:
        self._config.overlays.hud_x = int(x)
        self._config.overlays.hud_y = int(y)
        self._schedule_config_save()

    def _on_macro_points_changed(self, points: object) -> None:
        ov = self._config.overlays
        if isinstance(points, list):
            self._click_points_overlay.set_macro_points(
                points, max_markers=ov.click_points_max_macro_markers
            )

    def _on_autoclicker_overlay_points_changed(
        self, enabled: bool, x: int, y: int, jitter_px: int
    ) -> None:
        self._click_points_overlay.set_autoclicker_point(
            bool(enabled), int(x), int(y), int(jitter_px)
        )

    def _sync_target_border(self) -> None:
        ov = self._config.overlays
        target = self._config.target_window
        if (
            not ov.target_border_enabled
            or not target.is_window_targeted
            or target.hwnd <= 0
        ):
            self._target_border_overlay.set_target_state(0, "hidden")
            return
        if self._player.is_playing:
            state: Literal["hidden", "running", "paused"] = (
                "paused"
                if self._player.state in ("paused_focus", "paused_user")
                else "running"
            )
        elif self._autoclicker.is_running:
            state = (
                "paused"
                if self._autoclicker.state in ("paused_focus", "paused_user")
                else "running"
            )
        elif self._is_dry_run_active():
            state = "running"
        else:
            state = "hidden"
        self._target_border_overlay.set_target_state(int(target.hwnd), state)

    def _sync_osd_hook_listeners(self) -> None:
        want = bool(self._config.overlays.keystroke_osd_enabled and self._enable_hooks)
        if want and not self._osd_listeners_attached:
            self._hook_manager.add_keyboard_listener(self._on_raw_osd_key_hook)
            self._hook_manager.add_mouse_listener(self._on_raw_osd_mouse_hook)
            self._osd_listeners_attached = True
        elif not want and self._osd_listeners_attached:
            self._hook_manager.remove_keyboard_listener(self._on_raw_osd_key_hook)
            self._hook_manager.remove_mouse_listener(self._on_raw_osd_mouse_hook)
            self._osd_listeners_attached = False
        if self._enable_hooks:
            self._hook_manager.set_mouse_requirement(
                "keystroke_osd",
                buttons=bool(
                    want and self._config.overlays.keystroke_osd_show_mouse
                ),
                movement=False,
                wheel=bool(
                    want and self._config.overlays.keystroke_osd_show_mouse
                ),
            )

    def _on_raw_osd_key_hook(self, ev: RawKeyboardEvent) -> None:
        self._bridge.osd_key_event.emit(ev)

    def _on_raw_osd_mouse_hook(self, ev: RawMouseEvent) -> None:
        if ev.event_type in ("down", "wheel"):
            self._bridge.osd_mouse_event.emit(ev)

    def _on_osd_key_event(self, ev: object) -> None:
        if not self._config.overlays.keystroke_osd_enabled:
            return
        if not isinstance(ev, RawKeyboardEvent):
            return
        vk = int(ev.vk_code)
        mod_map = {
            0x11: "Ctrl",
            0xA2: "Ctrl",
            0xA3: "Ctrl",
            0x10: "Shift",
            0xA0: "Shift",
            0xA1: "Shift",
            0x12: "Alt",
            0xA4: "Alt",
            0xA5: "Alt",
            0x5B: "Win",
            0x5C: "Win",
        }
        if not ev.is_down:
            self._osd_active_modifiers.pop(vk, None)
            return
        if is_modifier_vk(vk):
            label = mod_map.get(vk) or get_key_name(vk, extended=ev.extended)
            self._osd_active_modifiers[vk] = label
            self._keystroke_osd.push_key(label, is_modifier=True)
            return
        label = get_key_name(vk, extended=ev.extended)
        mods: list[str] = []
        for mod_name in self._osd_active_modifiers.values():
            if mod_name not in mods:
                mods.append(mod_name)
        self._keystroke_osd.push_key(label, is_modifier=False, modifiers=mods)

    def _on_osd_mouse_event(self, ev: object) -> None:
        if not self._config.overlays.keystroke_osd_enabled:
            return
        if not self._config.overlays.keystroke_osd_show_mouse:
            return
        if not isinstance(ev, RawMouseEvent):
            return
        if ev.event_type == "wheel":
            self._keystroke_osd.push_mouse("", wheel_delta=int(ev.wheel_delta))
        elif ev.event_type == "down" and ev.button:
            self._keystroke_osd.push_mouse(ev.button)

    def _update_hud_player_telemetry(
        self, cyc: int, tot: int, tot_txt: str
    ) -> None:
        doc_dur = max(0, int(self._editor.document.total_duration_ms))
        cur_ms = self._last_playback_progress_ms or 0
        progress_pct: float | None = None
        eta_s: float | None = None
        if doc_dur > 0:
            if tot > 0:
                total_all = doc_dur * tot
                done_all = max(0, (max(1, cyc) - 1) * doc_dur + cur_ms)
                progress_pct = min(100.0, (done_all / total_all) * 100.0)
                spd = max(0.01, float(self._editor.document.playback_speed or 1.0))
                eta_s = max(0.0, (total_all - done_all) / (1000.0 * spd))
            else:
                progress_pct = min(100.0, (cur_ms / doc_dur) * 100.0)
        self._hud.update_telemetry(
            progress_pct=progress_pct,
            eta_s=eta_s,
            cps=None,
            cycle_text=f"{cyc}/{tot_txt}",
        )

    def _update_hud_clicker_telemetry(self, clicks: int) -> None:
        cps: float | None = None
        if self._clicker_run_start_mono is not None:
            elapsed = max(0.001, time.monotonic() - self._clicker_run_start_mono)
            cps = clicks / elapsed
        cfg = self._clicker_tab.get_config()
        progress_pct: float | None = None
        eta_s: float | None = None
        cycle_text: str | None = None
        if cfg.repeat_mode == "count" and cfg.repeat_count > 0:
            progress_pct = min(100.0, (clicks / cfg.repeat_count) * 100.0)
            cycle_text = f"{clicks}/{cfg.repeat_count}"
            if cps and cps > 0.0:
                eta_s = max(0.0, (cfg.repeat_count - clicks) / cps)
        self._hud.update_telemetry(
            progress_pct=progress_pct,
            eta_s=eta_s,
            cps=cps,
            cycle_text=cycle_text,
        )

    def _finalize_player_stats(self) -> None:
        if self._player_run_start_mono is None:
            return
        elapsed_ms = max(0, int((time.monotonic() - self._player_run_start_mono) * 1000.0))
        cycles = max(self._player_run_cycles_seen, self._player.current_cycle)
        self._usage_stats.add_run_sample(
            clicks_sent=self._player_run_clicks_per_cycle * cycles,
            key_presses=self._player_run_keys_per_cycle * cycles,
            cycles_completed=cycles,
            automation_ms=elapsed_ms,
            save=True,
        )
        self._player_run_start_mono = None
        self._player_run_cycles_seen = 0
        self._refresh_usage_stats_ui()

    def _finalize_clicker_stats(self, total_clicks: int) -> None:
        if self._clicker_run_start_mono is None:
            return
        elapsed_ms = max(
            0, int((time.monotonic() - self._clicker_run_start_mono) * 1000.0)
        )
        delta = max(0, total_clicks - self._last_clicker_clicks_recorded)
        self._last_clicker_clicks_recorded = total_clicks
        self._usage_stats.add_run_sample(
            clicks_sent=0 if self._clicker_run_is_keyboard else delta,
            key_presses=delta if self._clicker_run_is_keyboard else 0,
            cycles_completed=1 if delta > 0 else 0,
            automation_ms=elapsed_ms,
            save=True,
        )
        self._clicker_run_start_mono = None
        self._refresh_usage_stats_ui()

    def _refresh_usage_stats_ui(self) -> None:
        self._macro_tab.update_usage_stats(
            self._usage_stats.recent_macros,
            self._usage_stats.session,
            self._usage_stats.totals,
        )

    def _on_session_panel_toggled(self, collapsed: bool) -> None:
        self._config.overlays.session_panel_collapsed = bool(collapsed)
        self._schedule_config_save()

    def _on_open_recent_macro(self, path_str: str) -> None:
        if not path_str:
            return
        if not Path(path_str).is_file():
            self._usage_stats.remove_missing_or_path(path_str, save=True)
            self._refresh_usage_stats_ui()
            self.statusBar().showMessage("Arquivo de macro não encontrado.", 4000)
            return
        self._on_load_from_library(path_str)

    def _on_reset_stats_requested(self) -> None:
        self._usage_stats.reset_all(save=True)
        self._refresh_usage_stats_ui()
        self.statusBar().showMessage(tr("stats.reset_done"), 3000)

    def _on_toggle_macro_dry_run(self) -> None:
        if self._is_dry_run_active():
            self._stop_dry_run()
            return
        if self._is_any_operation_active() or self._editor.document.is_empty:
            return
        self._dry_run_backend.reset()
        self._dry_run_overlay.clear()
        self._dry_run_overlay.set_active(True)
        self._dry_run_kind = "macro"
        self._dry_run_poll_timer.start()
        self._set_status_pill(tr("dry_run.hud_label"), "running")
        self.statusBar().showMessage(tr("dry_run.running_status"))
        self._sync_busy_states()
        self._sync_target_border()
        ok = self._dry_run_player.play(
            self._editor.document,
            target_window=TargetWindowConfig(mode="any"),
        )
        if not ok:
            self._finish_dry_run(completed=False)

    def _on_toggle_clicker_dry_run(self) -> None:
        if self._is_dry_run_active():
            self._stop_dry_run()
            return
        if self._is_any_operation_active():
            return
        self._dry_run_backend.reset()
        self._dry_run_overlay.clear()
        self._dry_run_overlay.set_active(True)
        self._dry_run_kind = "autoclicker"
        self._dry_run_poll_timer.start()
        self._set_status_pill(tr("dry_run.hud_label"), "running")
        self.statusBar().showMessage(tr("dry_run.running_status"))
        self._sync_busy_states()
        self._sync_target_border()
        ok = self._dry_run_clicker.start(
            self._clicker_tab.get_config(),
            target_window=TargetWindowConfig(mode="any"),
        )
        if not ok:
            self._finish_dry_run(completed=False)

    def _on_dry_run_poll_tick(self) -> None:
        events = self._dry_run_backend.drain_events()
        if events:
            self._dry_run_overlay.ingest_events(events)
        if self._config.show_hud and not self._pip_active:
            self._hud.show_status(
                tr("dry_run.hud_label"),
                "running",
                anchor_point=self._hud_anchor_point(),
            )
        if (
            self._dry_run_kind != "none"
            and not self._dry_run_player.is_playing
            and not self._dry_run_clicker.is_running
        ):
            self._finish_dry_run(completed=True)

    def _on_dry_run_player_state_changed(self, state_str: str) -> None:
        if self._dry_run_kind == "macro" and state_str == "idle":
            self._finish_dry_run(completed=True)

    def _on_dry_run_clicker_state_changed(self, state_str: str) -> None:
        if self._dry_run_kind == "autoclicker" and state_str == "idle":
            self._finish_dry_run(completed=True)

    def _stop_dry_run(self) -> None:
        self._dry_run_poll_timer.stop()
        was_active = self._dry_run_kind != "none"
        self._dry_run_kind = "none"
        if self._dry_run_player.is_playing:
            self._dry_run_player.stop(wait=False)
        if self._dry_run_clicker.is_running:
            self._dry_run_clicker.stop(wait=False)
        if was_active:
            self._finish_dry_run(completed=False)

    def _finish_dry_run(self, *, completed: bool) -> None:
        self._dry_run_poll_timer.stop()
        if self._dry_run_kind == "none" and not completed:
            self._dry_run_overlay.set_active(False)
            self._sync_busy_states()
            self._sync_target_border()
            return
        self._dry_run_kind = "none"
        remaining = self._dry_run_backend.drain_events()
        if remaining:
            self._dry_run_overlay.ingest_events(remaining)
        self._dry_run_overlay.set_active(False)
        self._macro_tab.set_dry_run_active(False)
        self._clicker_tab.set_dry_run_active(False)
        if (
            not self._recorder.is_recording
            and not self._player.is_playing
            and not self._autoclicker.is_running
            and self._countdown_kind is None
        ):
            self._hud.hide()
            self._set_status_pill("PRONTO", "idle")
        if completed:
            self._usage_stats.record_dry_run_completed(save=True)
            self._refresh_usage_stats_ui()
            self.statusBar().showMessage(tr("dry_run.finished_status"), 4000)
        self._sync_busy_states()
        self._sync_target_border()

    def _toggle_keystroke_osd_from_palette(self) -> None:
        self._config.overlays.keystroke_osd_enabled = (
            not self._config.overlays.keystroke_osd_enabled
        )
        self._settings_tab.load_overlay_config(self._config.overlays)
        self._apply_overlay_config()
        self._schedule_config_save()

    def _toggle_click_points_from_palette(self) -> None:
        self._config.overlays.click_points_overlay_enabled = (
            not self._config.overlays.click_points_overlay_enabled
        )
        self._settings_tab.load_overlay_config(self._config.overlays)
        self._apply_overlay_config()
        self._schedule_config_save()

    def _toggle_target_border_from_palette(self) -> None:
        self._config.overlays.target_border_enabled = (
            not self._config.overlays.target_border_enabled
        )
        self._settings_tab.load_overlay_config(self._config.overlays)
        self._apply_overlay_config()
        self._schedule_config_save()

    def _toggle_hud_lock_from_palette(self) -> None:
        new_unlocked = not self._config.overlays.hud_unlocked
        self._config.overlays.hud_unlocked = new_unlocked
        self._settings_tab.set_hud_unlocked_ui(new_unlocked)
        self._hud.set_unlocked(new_unlocked)
        self._schedule_config_save()

    # --- Bandeja & Encerramento ---

    def _apply_clicker_preset_from_tray(self, preset_name: str) -> None:
        if self._is_any_operation_active():
            return
        self._clicker_tab.apply_preset_by_name(preset_name)
        self._sync_pip_view()
        self._schedule_config_save()

    def _populate_tray_menu(self, menu: QMenu) -> None:
        """Reconstrói o menu da bandeja dinamicamente (testável em offscreen)."""
        menu.clear()
        busy = self._is_any_operation_active()

        show_action = QAction(tr("tray.open"), menu)
        show_action.triggered.connect(self._restore_from_tray)
        pip_macro_action = QAction(tr("tray.pip_macro"), menu)
        pip_macro_action.triggered.connect(lambda: self.enter_pip_mode("macro"))
        pip_clicker_action = QAction(tr("tray.pip_clicker"), menu)
        pip_clicker_action.triggered.connect(
            lambda: self.enter_pip_mode("autoclicker")
        )
        pip_keyholder_action = QAction(tr("tray.pip_keyholder"), menu)
        pip_keyholder_action.triggered.connect(
            lambda: self.enter_pip_mode("keyholder")
        )
        stop_action = QAction(tr("tray.stop_all"), menu)
        stop_action.triggered.connect(self._emergency_stop_all)
        quit_action = QAction(tr("tray.quit"), menu)
        quit_action.triggered.connect(self._quit_application)

        self._tray_show_action = show_action
        self._tray_pip_macro_action = pip_macro_action
        self._tray_pip_clicker_action = pip_clicker_action
        self._tray_pip_keyholder_action = pip_keyholder_action
        self._tray_stop_action = stop_action
        self._tray_quit_action = quit_action

        menu.addAction(show_action)
        menu.addAction(pip_macro_action)
        menu.addAction(pip_clicker_action)
        menu.addAction(pip_keyholder_action)
        menu.addSeparator()

        # Submenu ★ Favoritas (5.7)
        fav_menu = menu.addMenu(tr("tray.favorites"))
        try:
            favorites = list_library_macros(
                directory=self._macros_dir,
                recursive=True,
                meta=self._library_meta,
                favorites_only=True,
            )
        except Exception:
            favorites = []
        if not favorites:
            empty_fav = QAction(tr("tray.favorites_empty"), fav_menu)
            empty_fav.setEnabled(False)
            fav_menu.addAction(empty_fav)
        else:
            for entry in favorites:
                act = QAction(entry.name, fav_menu)
                p_str = str(entry.path)
                act.triggered.connect(
                    lambda _checked=False, path_val=p_str: self._on_load_from_library(
                        path_val
                    )
                )
                fav_menu.addAction(act)

        # Submenu Perfis (5.7)
        prof_menu = menu.addMenu(tr("tray.profiles"))
        active_pid = self._config.active_profile_id.strip().lower()
        for prof in self._config.profiles:
            p_act = QAction(prof.name, prof_menu)
            p_act.setCheckable(True)
            p_act.setChecked(prof.id.strip().lower() == active_pid)
            p_act.setEnabled(not busy)
            pid = prof.id
            p_act.triggered.connect(
                lambda _checked=False, profile_id=pid: self.apply_profile(
                    profile_id, interactive=True
                )
            )
            prof_menu.addAction(p_act)

        # Submenu Presets Auto Clicker (5.7)
        preset_menu = menu.addMenu(tr("tray.presets"))
        if not self._config.autoclicker_presets:
            empty_preset = QAction(tr("tray.presets_empty"), preset_menu)
            empty_preset.setEnabled(False)
            preset_menu.addAction(empty_preset)
        else:
            for preset in self._config.autoclicker_presets:
                pr_act = QAction(preset.name, preset_menu)
                pr_act.setEnabled(not busy)
                pr_name = preset.name
                pr_act.triggered.connect(
                    lambda _checked=False, name_val=pr_name: self._apply_clicker_preset_from_tray(
                        name_val
                    )
                )
                preset_menu.addAction(pr_act)

        menu.addSeparator()
        menu.addAction(stop_action)
        menu.addSeparator()
        menu.addAction(quit_action)

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray: QSystemTrayIcon | None = None
            self._tray_menu = None
            return

        self._tray = QSystemTrayIcon(self._icon, self)
        self._tray.setToolTip("Macker")

        menu = QMenu(self)
        self._tray_menu = menu
        self._populate_tray_menu(menu)
        menu.aboutToShow.connect(lambda: self._populate_tray_menu(menu))

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _restore_from_tray(self) -> None:
        if self._pip_active:
            self.exit_pip_mode()
            return
        self._restore_window_preserving_state()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._restore_from_tray()

    def _quit_application(self) -> None:
        self._force_quit = True
        if self._pip_active:
            self._pip.hide()
            self._pip_active = False
        self.close()

    def _destroy_aux_windows(self) -> None:
        self._pip._allow_close = True
        self._hud.deleteLater()
        self._pip.deleteLater()
        self._picker_overlay.deleteLater()
        self._keystroke_osd.deleteLater()
        self._click_points_overlay.deleteLater()
        self._target_border_overlay.deleteLater()
        self._dry_run_overlay.deleteLater()

    def shutdown(self, *, destroy_aux: bool = False) -> None:
        """Encerra com segurança todos os serviços, hooks, timers e overlays."""
        self._shutting_down_event.set()
        with self._ipc_req_lock:
            pending = list(self._pending_ipc_requests)
            self._pending_ipc_requests.clear()
        for _payload, done_ev, result_box in pending:
            result_box["response"] = {"ok": False, "error": "shutting_down"}
            done_ev.set()
        self._update_cancel_event.set()
        self._watchdog_timer.stop()
        self._sleep_ui_timer.stop()
        self._ui_poll_timer.stop()
        self._dry_run_poll_timer.stop()
        self._rec_pulse_timer.stop()
        self._countdown_timer.stop()
        self._macros_watch_debounce.stop()
        watched = self._macros_watcher.directories()
        if watched:
            self._macros_watcher.removePaths(watched)
        self._hud.hide()
        self._pip.hide()
        self._pip_active = False
        self._keystroke_osd.clear()
        self._click_points_overlay.hide()
        self._target_border_overlay.set_target_state(0, "hidden")
        self._dry_run_overlay.clear()
        if self._picker_overlay.isVisible():
            self._picker_overlay._finish_close()
        if self._osd_listeners_attached:
            self._hook_manager.remove_keyboard_listener(self._on_raw_osd_key_hook)
            self._hook_manager.remove_mouse_listener(self._on_raw_osd_mouse_hook)
            self._osd_listeners_attached = False
        if self._recorder.is_recording:
            self._recorder.stop()
        self._dry_run_player.stop(wait=True)
        self._dry_run_clicker.stop(wait=True)
        self._dry_run_kind = "none"
        self._user_input_guard.disarm()
        self._cursor_lock.unlock()
        self._profile_watcher.stop(wait=True)
        self._sleep_timer.stop(wait=True)
        self._anti_afk.stop(wait=True)
        self._playlist_player.stop(wait=True)
        self._player.stop(wait=True)
        self._autoclicker.stop(wait=True)
        self._keyholder.stop_all(wait=False)
        self._hotkeys.close()
        self._hook_manager.stop()
        if self._tray is not None:
            self._tray.hide()
        self._usage_stats.save()
        self._flush_config_to_disk()
        if destroy_aux:
            self._destroy_aux_windows()

    def closeEvent(self, event: QCloseEvent) -> None:
        if (
            not self._force_quit
            and self._config.minimize_to_tray
            and self._tray is not None
        ):
            self.hide()
            self._tray.showMessage(
                "Macker",
                tr("tray.bg_msg"),
                QSystemTrayIcon.MessageIcon.Information,
                2000,
            )
            event.ignore()
            return

        if not self._force_quit:
            self._stop_active_operations_for_dialog()
            if not self._confirm_discard_unsaved():
                event.ignore()
                return

        self.shutdown()
        self._destroy_aux_windows()
        event.accept()
        QApplication.quit()
