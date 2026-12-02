"""Camada Core do Macker v2.1 (independente de interface gráfica)."""

from .autoclicker import AutoClickerService, ClickerState
from .editor import (
    EventNotFoundError,
    MacroEditorService,
    ReadOnlyEventError,
    TimelineItem,
)
from .hotkeys import GlobalHotkeyManager
from .library import (
    LibraryMacroEntry,
    delete_library_macro,
    get_default_macros_dir,
    list_library_macros,
    load_macro_from_library,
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
    "LibraryMacroEntry",
    "LiveKeyHold",
    "LiveRecordingSnapshot",
    "MacroEditorService",
    "MacroPlayerService",
    "MacroRecorderService",
    "PlaybackState",
    "ReadOnlyEventError",
    "ScheduledInput",
    "SoundEvent",
    "TimelineItem",
    "build_schedule",
    "delete_library_macro",
    "get_default_config_path",
    "get_default_log_path",
    "get_default_macros_dir",
    "list_library_macros",
    "load_config",
    "load_macro",
    "load_macro_from_library",
    "play_feedback_tone",
    "save_config",
    "save_macro",
    "save_macro_to_library",
    "setup_logging",
]
