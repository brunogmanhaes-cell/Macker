"""Camada Core do Macker v2.1 (independente de interface gráfica)."""

from .app_paths import (
    INSTALLED_MANIFEST_NAME,
    PORTABLE_FLAG_NAME,
    RuntimeMode,
    detect_runtime_mode,
    get_default_macros_dir_for_mode,
    get_roaming_data_dir,
    get_runtime_summary,
    get_user_data_dir,
    is_self_contained_portable,
)
from .autoclicker import AutoClickerService, ClickerState
from .editor import (
    EventNotFoundError,
    MacroEditorService,
    ReadOnlyEventError,
    TimelineItem,
)
from .hotkeys import GlobalHotkeyManager
from .library import (
    MACRO_FILE_EXTENSIONS,
    LibraryMacroEntry,
    clear_default_macros_dir_cache,
    delete_library_macro,
    duplicate_library_macro,
    ensure_macros_dir,
    get_app_base_dir,
    get_default_macros_dir,
    get_legacy_macros_dir,
    is_supported_macro_file,
    list_library_macros,
    load_macro_from_library,
    migrate_legacy_macros,
    rename_library_macro,
    save_macro_to_library,
)
from .logging_setup import get_default_log_path, setup_logging
from .player import MacroPlayerService, PlaybackState, ScheduledInput, build_schedule
from .recorder import LiveKeyHold, LiveRecordingSnapshot, MacroRecorderService
from .sound_feedback import SoundEvent, play_feedback_tone
from .storage import (
    get_default_config_path,
    load_config,
    load_macro,
    save_config,
    save_macro,
)

__all__ = [
    "AutoClickerService",
    "ClickerState",
    "EventNotFoundError",
    "GlobalHotkeyManager",
    "INSTALLED_MANIFEST_NAME",
    "LibraryMacroEntry",
    "LiveKeyHold",
    "LiveRecordingSnapshot",
    "MACRO_FILE_EXTENSIONS",
    "MacroEditorService",
    "MacroPlayerService",
    "MacroRecorderService",
    "PORTABLE_FLAG_NAME",
    "PlaybackState",
    "ReadOnlyEventError",
    "RuntimeMode",
    "ScheduledInput",
    "SoundEvent",
    "TimelineItem",
    "build_schedule",
    "clear_default_macros_dir_cache",
    "delete_library_macro",
    "detect_runtime_mode",
    "duplicate_library_macro",
    "ensure_macros_dir",
    "get_app_base_dir",
    "get_default_config_path",
    "get_default_log_path",
    "get_default_macros_dir",
    "get_default_macros_dir_for_mode",
    "get_legacy_macros_dir",
    "get_roaming_data_dir",
    "get_runtime_summary",
    "get_user_data_dir",
    "is_self_contained_portable",
    "is_supported_macro_file",
    "list_library_macros",
    "load_config",
    "load_macro",
    "load_macro_from_library",
    "migrate_legacy_macros",
    "play_feedback_tone",
    "rename_library_macro",
    "save_config",
    "save_macro",
    "save_macro_to_library",
    "setup_logging",
]
