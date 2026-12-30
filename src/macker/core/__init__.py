"""Camada Core do Macker v3.6.0 (lazy imports PEP 562, independente de UI)."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .anti_afk import AntiAfkService, AntiAfkState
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
    from .diagnostics import create_diagnostic_bundle, redact_text
    from .editor import (
        EventNotFoundError,
        MacroEditorService,
        ReadOnlyEventError,
        TimelineItem,
    )
    from .hotkey_validator import (
        SLOT_LABELS,
        HotkeySeverity,
        HotkeyValidationResult,
        normalize_hotkey_text,
        validate_dynamic_hotkey_binding,
        validate_hotkey_binding,
    )
    from .hotkeys import GlobalHotkeyManager
    from .i18n import (
        DEFAULT_LANGUAGE,
        EN_US,
        LANGUAGE_LABELS,
        PT_BR,
        VALID_LANGUAGES,
        LanguageCode,
        get_catalog,
        get_language,
        normalize_language,
        set_language,
        tr,
    )
    from .key_holder import KeyHolderService, KeyHolderState, SlotRuntimeState
    from .library import (
        MACRO_FILE_EXTENSIONS,
        LibraryMacroEntry,
        clear_default_macros_dir_cache,
        create_library_category,
        delete_library_macro,
        display_name_from_path,
        duplicate_library_macro,
        ensure_macros_dir,
        get_app_base_dir,
        get_default_macros_dir,
        get_legacy_macros_dir,
        is_supported_macro_file,
        list_library_categories,
        list_library_macros,
        load_macro_from_library,
        migrate_legacy_macros,
        move_library_macro,
        rename_library_macro,
        save_macro_to_library,
    )
    from .library_meta import (
        LibraryMetadata,
        MacroMetaEntry,
        load_library_meta,
        normalize_relative_macro_key,
        save_library_meta,
    )
    from .logging_setup import get_default_log_path, setup_logging
    from .mouse_simplify import preview_simplify_mouse_movement, rdp_simplify_indices
    from .pixel_trigger import (
        PixelWaitResult,
        color_distance_rgb,
        pixel_matches,
        resolve_pixel_coords,
        wait_for_pixel,
    )
    from .player import MacroPlayerService, PlaybackState, ScheduledInput, build_schedule
    from .playlist_player import (
        MAX_CALL_DEPTH,
        MacroPlaylistPlayer,
        PlaylistState,
        detect_macro_cycles,
        resolve_call_macro_path,
    )
    from .profile_watcher import ProfileWatcherService
    from .recorder import LiveKeyHold, LiveRecordingSnapshot, MacroRecorderService
    from .sleep_timer import SleepTimerService, SleepTriggerReason
    from .sound_feedback import SoundEvent, play_feedback_tone
    from .storage import (
        MAX_MACRO_FILE_BYTES,
        get_default_config_path,
        get_default_library_meta_path,
        load_config,
        load_macro,
        load_playlist,
        save_config,
        save_macro,
        save_playlist,
        write_json_atomic,
    )
    from .target_safety import (
        TargetLostReason,
        TargetLostTracker,
        TargetLostTransition,
        evaluate_target_lost_transition,
    )
    from .updater import (
        ALLOWED_UPDATE_HOSTS,
        ASSET_NAME_RE,
        DEFAULT_GITHUB_REPO,
        GITHUB_API_LATEST_TEMPLATE,
        MAX_DOWNLOAD_BYTES,
        ReleaseAsset,
        UpdateCheckResult,
        UpdateService,
        compute_file_sha256,
        is_newer_version,
        parse_semver,
        parse_sha256_sidecar,
        validate_https_url,
        verify_file_sha256,
    )
    from .user_input_guard import GUARD_MOUSE_OWNER, UserInputGuard

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    # anti_afk
    "AntiAfkService": ("anti_afk", "AntiAfkService"),
    "AntiAfkState": ("anti_afk", "AntiAfkState"),
    # app_paths
    "INSTALLED_MANIFEST_NAME": ("app_paths", "INSTALLED_MANIFEST_NAME"),
    "PORTABLE_FLAG_NAME": ("app_paths", "PORTABLE_FLAG_NAME"),
    "RuntimeMode": ("app_paths", "RuntimeMode"),
    "detect_runtime_mode": ("app_paths", "detect_runtime_mode"),
    "get_default_macros_dir_for_mode": ("app_paths", "get_default_macros_dir_for_mode"),
    "get_roaming_data_dir": ("app_paths", "get_roaming_data_dir"),
    "get_runtime_summary": ("app_paths", "get_runtime_summary"),
    "get_user_data_dir": ("app_paths", "get_user_data_dir"),
    "is_self_contained_portable": ("app_paths", "is_self_contained_portable"),
    # autoclicker
    "AutoClickerService": ("autoclicker", "AutoClickerService"),
    "ClickerState": ("autoclicker", "ClickerState"),
    # diagnostics
    "create_diagnostic_bundle": ("diagnostics", "create_diagnostic_bundle"),
    "redact_text": ("diagnostics", "redact_text"),
    # editor
    "EventNotFoundError": ("editor", "EventNotFoundError"),
    "MacroEditorService": ("editor", "MacroEditorService"),
    "ReadOnlyEventError": ("editor", "ReadOnlyEventError"),
    "TimelineItem": ("editor", "TimelineItem"),
    # hotkeys
    "GlobalHotkeyManager": ("hotkeys", "GlobalHotkeyManager"),
    # hotkey_validator
    "HotkeySeverity": ("hotkey_validator", "HotkeySeverity"),
    "HotkeyValidationResult": ("hotkey_validator", "HotkeyValidationResult"),
    "SLOT_LABELS": ("hotkey_validator", "SLOT_LABELS"),
    "normalize_hotkey_text": ("hotkey_validator", "normalize_hotkey_text"),
    "validate_dynamic_hotkey_binding": (
        "hotkey_validator",
        "validate_dynamic_hotkey_binding",
    ),
    "validate_hotkey_binding": ("hotkey_validator", "validate_hotkey_binding"),
    # i18n
    "DEFAULT_LANGUAGE": ("i18n", "DEFAULT_LANGUAGE"),
    "EN_US": ("i18n", "EN_US"),
    "LANGUAGE_LABELS": ("i18n", "LANGUAGE_LABELS"),
    "LanguageCode": ("i18n", "LanguageCode"),
    "PT_BR": ("i18n", "PT_BR"),
    "VALID_LANGUAGES": ("i18n", "VALID_LANGUAGES"),
    "get_catalog": ("i18n", "get_catalog"),
    "get_language": ("i18n", "get_language"),
    "normalize_language": ("i18n", "normalize_language"),
    "set_language": ("i18n", "set_language"),
    "tr": ("i18n", "tr"),
    # key_holder
    "KeyHolderService": ("key_holder", "KeyHolderService"),
    "KeyHolderState": ("key_holder", "KeyHolderState"),
    "SlotRuntimeState": ("key_holder", "SlotRuntimeState"),
    # library
    "LibraryMacroEntry": ("library", "LibraryMacroEntry"),
    "MACRO_FILE_EXTENSIONS": ("library", "MACRO_FILE_EXTENSIONS"),
    "clear_default_macros_dir_cache": ("library", "clear_default_macros_dir_cache"),
    "create_library_category": ("library", "create_library_category"),
    "delete_library_macro": ("library", "delete_library_macro"),
    "display_name_from_path": ("library", "display_name_from_path"),
    "duplicate_library_macro": ("library", "duplicate_library_macro"),
    "ensure_macros_dir": ("library", "ensure_macros_dir"),
    "get_app_base_dir": ("library", "get_app_base_dir"),
    "get_default_macros_dir": ("library", "get_default_macros_dir"),
    "get_legacy_macros_dir": ("library", "get_legacy_macros_dir"),
    "is_supported_macro_file": ("library", "is_supported_macro_file"),
    "list_library_categories": ("library", "list_library_categories"),
    "list_library_macros": ("library", "list_library_macros"),
    "load_macro_from_library": ("library", "load_macro_from_library"),
    "migrate_legacy_macros": ("library", "migrate_legacy_macros"),
    "move_library_macro": ("library", "move_library_macro"),
    "rename_library_macro": ("library", "rename_library_macro"),
    "save_macro_to_library": ("library", "save_macro_to_library"),
    # library_meta
    "LibraryMetadata": ("library_meta", "LibraryMetadata"),
    "MacroMetaEntry": ("library_meta", "MacroMetaEntry"),
    "load_library_meta": ("library_meta", "load_library_meta"),
    "normalize_relative_macro_key": ("library_meta", "normalize_relative_macro_key"),
    "save_library_meta": ("library_meta", "save_library_meta"),
    # logging_setup
    "get_default_log_path": ("logging_setup", "get_default_log_path"),
    "setup_logging": ("logging_setup", "setup_logging"),
    # mouse_simplify
    "preview_simplify_mouse_movement": ("mouse_simplify", "preview_simplify_mouse_movement"),
    "rdp_simplify_indices": ("mouse_simplify", "rdp_simplify_indices"),
    # pixel_trigger
    "PixelWaitResult": ("pixel_trigger", "PixelWaitResult"),
    "color_distance_rgb": ("pixel_trigger", "color_distance_rgb"),
    "pixel_matches": ("pixel_trigger", "pixel_matches"),
    "resolve_pixel_coords": ("pixel_trigger", "resolve_pixel_coords"),
    "wait_for_pixel": ("pixel_trigger", "wait_for_pixel"),
    # player
    "MacroPlayerService": ("player", "MacroPlayerService"),
    "PlaybackState": ("player", "PlaybackState"),
    "ScheduledInput": ("player", "ScheduledInput"),
    "build_schedule": ("player", "build_schedule"),
    # playlist_player
    "MAX_CALL_DEPTH": ("playlist_player", "MAX_CALL_DEPTH"),
    "MacroPlaylistPlayer": ("playlist_player", "MacroPlaylistPlayer"),
    "PlaylistState": ("playlist_player", "PlaylistState"),
    "detect_macro_cycles": ("playlist_player", "detect_macro_cycles"),
    "resolve_call_macro_path": ("playlist_player", "resolve_call_macro_path"),
    # profile_watcher
    "ProfileWatcherService": ("profile_watcher", "ProfileWatcherService"),
    # recorder
    "LiveKeyHold": ("recorder", "LiveKeyHold"),
    "LiveRecordingSnapshot": ("recorder", "LiveRecordingSnapshot"),
    "MacroRecorderService": ("recorder", "MacroRecorderService"),
    # sleep_timer
    "SleepTimerService": ("sleep_timer", "SleepTimerService"),
    "SleepTriggerReason": ("sleep_timer", "SleepTriggerReason"),
    # sound_feedback
    "SoundEvent": ("sound_feedback", "SoundEvent"),
    "play_feedback_tone": ("sound_feedback", "play_feedback_tone"),
    # storage
    "MAX_MACRO_FILE_BYTES": ("storage", "MAX_MACRO_FILE_BYTES"),
    "get_default_config_path": ("storage", "get_default_config_path"),
    "get_default_library_meta_path": ("storage", "get_default_library_meta_path"),
    "load_config": ("storage", "load_config"),
    "load_macro": ("storage", "load_macro"),
    "load_playlist": ("storage", "load_playlist"),
    "save_config": ("storage", "save_config"),
    "save_macro": ("storage", "save_macro"),
    "save_playlist": ("storage", "save_playlist"),
    "write_json_atomic": ("storage", "write_json_atomic"),
    # target_safety
    "TargetLostReason": ("target_safety", "TargetLostReason"),
    "TargetLostTracker": ("target_safety", "TargetLostTracker"),
    "TargetLostTransition": ("target_safety", "TargetLostTransition"),
    "evaluate_target_lost_transition": (
        "target_safety",
        "evaluate_target_lost_transition",
    ),
    # updater
    "ALLOWED_UPDATE_HOSTS": ("updater", "ALLOWED_UPDATE_HOSTS"),
    "ASSET_NAME_RE": ("updater", "ASSET_NAME_RE"),
    "DEFAULT_GITHUB_REPO": ("updater", "DEFAULT_GITHUB_REPO"),
    "GITHUB_API_LATEST_TEMPLATE": ("updater", "GITHUB_API_LATEST_TEMPLATE"),
    "MAX_DOWNLOAD_BYTES": ("updater", "MAX_DOWNLOAD_BYTES"),
    "ReleaseAsset": ("updater", "ReleaseAsset"),
    "UpdateCheckResult": ("updater", "UpdateCheckResult"),
    "UpdateService": ("updater", "UpdateService"),
    "compute_file_sha256": ("updater", "compute_file_sha256"),
    "is_newer_version": ("updater", "is_newer_version"),
    "parse_semver": ("updater", "parse_semver"),
    "parse_sha256_sidecar": ("updater", "parse_sha256_sidecar"),
    "validate_https_url": ("updater", "validate_https_url"),
    "verify_file_sha256": ("updater", "verify_file_sha256"),
    # user_input_guard
    "GUARD_MOUSE_OWNER": ("user_input_guard", "GUARD_MOUSE_OWNER"),
    "UserInputGuard": ("user_input_guard", "UserInputGuard"),
}

__all__ = [
    "ALLOWED_UPDATE_HOSTS",
    "ASSET_NAME_RE",
    "AntiAfkService",
    "AntiAfkState",
    "AutoClickerService",
    "ClickerState",
    "DEFAULT_GITHUB_REPO",
    "DEFAULT_LANGUAGE",
    "EN_US",
    "EventNotFoundError",
    "GITHUB_API_LATEST_TEMPLATE",
    "GlobalHotkeyManager",
    "GUARD_MOUSE_OWNER",
    "HotkeySeverity",
    "HotkeyValidationResult",
    "INSTALLED_MANIFEST_NAME",
    "KeyHolderService",
    "KeyHolderState",
    "LANGUAGE_LABELS",
    "LanguageCode",
    "LibraryMacroEntry",
    "LibraryMetadata",
    "LiveKeyHold",
    "LiveRecordingSnapshot",
    "MACRO_FILE_EXTENSIONS",
    "MAX_CALL_DEPTH",
    "MAX_DOWNLOAD_BYTES",
    "MAX_MACRO_FILE_BYTES",
    "MacroEditorService",
    "MacroMetaEntry",
    "MacroPlayerService",
    "MacroPlaylistPlayer",
    "MacroRecorderService",
    "PORTABLE_FLAG_NAME",
    "PT_BR",
    "PixelWaitResult",
    "PlaybackState",
    "PlaylistState",
    "ProfileWatcherService",
    "ReadOnlyEventError",
    "ReleaseAsset",
    "RuntimeMode",
    "SLOT_LABELS",
    "ScheduledInput",
    "SleepTimerService",
    "SleepTriggerReason",
    "SlotRuntimeState",
    "SoundEvent",
    "TargetLostReason",
    "TargetLostTracker",
    "TargetLostTransition",
    "TimelineItem",
    "UpdateCheckResult",
    "UpdateService",
    "UserInputGuard",
    "VALID_LANGUAGES",
    "build_schedule",
    "clear_default_macros_dir_cache",
    "color_distance_rgb",
    "compute_file_sha256",
    "create_diagnostic_bundle",
    "create_library_category",
    "delete_library_macro",
    "detect_macro_cycles",
    "detect_runtime_mode",
    "display_name_from_path",
    "duplicate_library_macro",
    "ensure_macros_dir",
    "evaluate_target_lost_transition",
    "get_app_base_dir",
    "get_catalog",
    "get_default_config_path",
    "get_default_library_meta_path",
    "get_default_log_path",
    "get_default_macros_dir",
    "get_default_macros_dir_for_mode",
    "get_language",
    "get_legacy_macros_dir",
    "get_roaming_data_dir",
    "get_runtime_summary",
    "get_user_data_dir",
    "is_newer_version",
    "is_self_contained_portable",
    "is_supported_macro_file",
    "list_library_categories",
    "list_library_macros",
    "load_config",
    "load_library_meta",
    "load_macro",
    "load_macro_from_library",
    "load_playlist",
    "migrate_legacy_macros",
    "move_library_macro",
    "normalize_hotkey_text",
    "normalize_language",
    "normalize_relative_macro_key",
    "parse_semver",
    "parse_sha256_sidecar",
    "pixel_matches",
    "play_feedback_tone",
    "preview_simplify_mouse_movement",
    "rdp_simplify_indices",
    "redact_text",
    "rename_library_macro",
    "resolve_call_macro_path",
    "resolve_pixel_coords",
    "save_config",
    "save_library_meta",
    "save_macro",
    "save_macro_to_library",
    "save_playlist",
    "set_language",
    "setup_logging",
    "tr",
    "validate_dynamic_hotkey_binding",
    "validate_hotkey_binding",
    "validate_https_url",
    "verify_file_sha256",
    "wait_for_pixel",
    "write_json_atomic",
]


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    module = importlib.import_module(f".{mod_name}", __name__)
    value = getattr(module, attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
