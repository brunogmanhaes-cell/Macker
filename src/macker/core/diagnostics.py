"""Gerador local e anônimo de pacote de diagnóstico (.zip) do Macker v3.5."""

from __future__ import annotations

import dataclasses
import json
import os
import platform
import re
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import __version__
from ..models.config import AppConfig, AutoClickerConfig, HotkeyBinding, HotkeyConfig
from .app_paths import detect_runtime_mode

_LOG_TAIL_MAX_LINES = 500

_WIN_USER_PATH_RE = re.compile(
    r"([A-Za-z]:\\Users\\)[^\\/:*?\"<>|\r\n]+",
    re.IGNORECASE,
)
_WIN_USER_PATH_FWD_RE = re.compile(
    r"([A-Za-z]:/Users/)[^\\/:*?\"<>|\r\n]+",
    re.IGNORECASE,
)
_HOME_USER_PATH_RE = re.compile(
    r"(/home/)[^/\s\"'<>|\r\n]+",
    re.IGNORECASE,
)
_MACRO_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/][^\r\n\"'<>|]*?|(?<![A-Za-z0-9_])[^\s\"'<>|/\\]*?)"
    r"\.macker(?:\.json)?\b",
    re.IGNORECASE,
)
_BEARER_TOKEN_RE = re.compile(
    r"\b(Bearer\s+)[A-Za-z0-9\-._~+/]+=*",
    re.IGNORECASE,
)
_PREFIXED_TOKEN_RE = re.compile(
    r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat|glpat|sk)_[A-Za-z0-9_\-]{12,}\b",
)
_KV_SECRET_RE = re.compile(
    r"\b(token|api[_-]?key|secret|password|authorization)(\s*[:=]\s*)"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;\"']+)",
    re.IGNORECASE,
)


def redact_text(text: str) -> str:
    """Remove caminhos de usuário, arquivos pessoais de macro e tokens sensíveis."""
    if not text:
        return ""
    cleaned = _WIN_USER_PATH_RE.sub(r"\1<REDACTED>", text)
    cleaned = _WIN_USER_PATH_FWD_RE.sub(r"\1<REDACTED>", cleaned)
    cleaned = _HOME_USER_PATH_RE.sub(r"\1<REDACTED>", cleaned)
    cleaned = _MACRO_PATH_RE.sub("<MACRO_FILE>", cleaned)
    cleaned = _BEARER_TOKEN_RE.sub(r"\1<REDACTED>", cleaned)
    cleaned = _PREFIXED_TOKEN_RE.sub("<REDACTED_TOKEN>", cleaned)
    cleaned = _KV_SECRET_RE.sub(r"\1\2<REDACTED>", cleaned)
    return cleaned


def _safe_is_admin() -> bool:
    try:
        from ..native.win32_types import is_running_as_admin

        return bool(is_running_as_admin())
    except Exception:
        return False


def _safe_runtime_mode() -> str:
    try:
        return str(detect_runtime_mode())
    except Exception:
        return "unknown"


def _sanitize_scalar_or_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else None
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, (list, tuple)):
        return [_sanitize_scalar_or_value(item) for item in value]
    if isinstance(value, dict):
        return {
            str(k): _sanitize_scalar_or_value(v)
            for k, v in value.items()
        }
    return redact_text(str(value))


def _serialize_hook_health(hook_health: object | None) -> dict[str, Any] | None:
    if hook_health is None:
        return None
    raw: dict[str, Any]
    if dataclasses.is_dataclass(hook_health) and not isinstance(hook_health, type):
        raw = dataclasses.asdict(hook_health)
    elif isinstance(hook_health, dict):
        raw = dict(hook_health)
    else:
        raw = {
            name: getattr(hook_health, name)
            for name in dir(hook_health)
            if not name.startswith("_")
            and not callable(getattr(hook_health, name, None))
        }
    return {str(k): _sanitize_scalar_or_value(v) for k, v in raw.items()}


def _sanitize_uipi_stats(uipi_stats: dict[str, int] | None) -> dict[str, int]:
    if not isinstance(uipi_stats, dict):
        return {}
    result: dict[str, int] = {}
    for key, val in uipi_stats.items():
        if isinstance(val, bool):
            continue
        try:
            result[str(key)] = int(val)
        except (TypeError, ValueError):
            continue
    return result


def _sanitize_extra_runtime(extra_runtime: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(extra_runtime, dict):
        return {}
    counts: dict[str, Any] = {}
    for key, val in extra_runtime.items():
        safe_key = str(key)
        if isinstance(val, bool):
            counts[safe_key] = val
        elif isinstance(val, int):
            counts[safe_key] = val
        elif isinstance(val, float):
            if val == val and val not in (float("inf"), float("-inf")):
                counts[safe_key] = val
        elif isinstance(val, (list, tuple, set, dict)):
            counts[f"{safe_key}_count"] = len(val)
    return counts


def _sanitize_binding(binding: HotkeyBinding | None) -> dict[str, Any] | None:
    if binding is None:
        return None
    return {
        "trigger_kind": binding.trigger_kind,
        "has_vk": binding.vk_code > 0,
        "ctrl": bool(binding.ctrl),
        "shift": bool(binding.shift),
        "alt": bool(binding.alt),
        "double_tap": bool(binding.double_tap),
        "double_tap_window_ms": int(binding.double_tap_window_ms),
        "swallow": bool(binding.swallow),
    }


def _sanitize_hotkeys(hotkeys: HotkeyConfig) -> dict[str, Any]:
    return {
        "record_toggle": _sanitize_binding(hotkeys.record_toggle),
        "play_toggle": _sanitize_binding(hotkeys.play_toggle),
        "autoclicker_toggle": _sanitize_binding(hotkeys.autoclicker_toggle),
        "emergency_stop": _sanitize_binding(hotkeys.emergency_stop),
    }


def _sanitize_autoclicker(ac: AutoClickerConfig) -> dict[str, Any]:
    return {
        "button": ac.button,
        "click_type": ac.click_type,
        "raw_interval_ms": int(ac.raw_interval_ms),
        "base_interval_ms": int(ac.base_interval_ms),
        "jitter_ms": int(ac.jitter_ms),
        "click_hold_ms": int(ac.click_hold_ms),
        "repeat_mode": ac.repeat_mode,
        "repeat_count": int(ac.repeat_count),
        "position_mode": ac.position_mode,
        "position_jitter_px": int(ac.position_jitter_px),
        "target_kind": ac.target_kind,
        "key_hold_ms": int(ac.key_hold_ms),
        "activation_mode": ac.activation_mode,
        "burst_enabled": bool(ac.burst_enabled),
        "burst_count": int(ac.burst_count),
        "burst_pause_ms": int(ac.burst_pause_ms),
        "key_sequence_count": len(ac.key_sequence),
        "cursor_lock_enabled": bool(ac.cursor_lock_enabled),
    }


def _sanitize_config(config: AppConfig) -> dict[str, Any]:
    return {
        "config_version": int(config.config_version),
        "theme": "custom" if str(config.theme).startswith("custom:") else str(config.theme),
        "language": str(config.language),
        "hotkeys": _sanitize_hotkeys(config.hotkeys),
        "capture_filters": {
            "record_keyboard": bool(config.capture_filters.record_keyboard),
            "record_mouse_buttons": bool(config.capture_filters.record_mouse_buttons),
            "record_mouse_movement": bool(config.capture_filters.record_mouse_movement),
            "mouse_move_throttle_ms": int(config.capture_filters.mouse_move_throttle_ms),
        },
        "autoclicker": _sanitize_autoclicker(config.autoclicker),
        "autoclicker_preset_count": len(config.autoclicker_presets),
        "target_window": {
            "mode": config.target_window.mode,
            "is_window_targeted": bool(config.target_window.is_window_targeted),
            "resume_delay_ms": int(config.target_window.resume_delay_ms),
            "on_target_lost_action": config.target_window.on_target_lost_action,
            "target_lost_timeout_s": int(config.target_window.target_lost_timeout_s),
        },
        "show_keyboard_only_in_editor": bool(config.show_keyboard_only_in_editor),
        "minimize_to_tray": bool(config.minimize_to_tray),
        "show_hud": bool(config.show_hud),
        "countdown_s": int(config.countdown_s),
        "ignore_macker_window_on_record": bool(config.ignore_macker_window_on_record),
        "always_on_top": bool(config.always_on_top),
        "beep_feedback": bool(config.beep_feedback),
        "pip_last_mode": config.pip_last_mode,
        "pip_opacity": int(config.pip_opacity),
        "pip_auto_fade": bool(config.pip_auto_fade),
        "pip_focus_target_on_start": bool(config.pip_focus_target_on_start),
        "has_last_macro_path": bool(config.last_macro_path),
        "macro_cards_collapsed": bool(config.macro_cards_collapsed),
        "legacy_macros_migrated": bool(config.legacy_macros_migrated),
        "check_updates_on_startup": bool(config.check_updates_on_startup),
        "onboarding_completed": bool(config.onboarding_completed),
        "stop_on_user_input": bool(config.stop_on_user_input),
        "user_input_action": config.user_input_action,
        "user_move_threshold_px": int(config.user_move_threshold_px),
        "profile_count": len(config.profiles),
        "profiles": [
            {
                "target_window": {
                    "mode": prof.target_window.mode,
                    "is_window_targeted": bool(prof.target_window.is_window_targeted),
                    "resume_delay_ms": int(prof.target_window.resume_delay_ms),
                    "on_target_lost_action": prof.target_window.on_target_lost_action,
                    "target_lost_timeout_s": int(prof.target_window.target_lost_timeout_s),
                },
                "has_macro_category": bool(prof.macro_category),
                "has_default_macro_path": bool(prof.default_macro_path),
                "has_autoclicker_preset": bool(prof.autoclicker_preset),
                "has_theme_override": prof.theme is not None,
                "has_hotkeys_override": prof.hotkeys_override is not None,
            }
            for prof in config.profiles
        ],
        "custom_theme_count": len(config.custom_themes),
        "timeline_view_mode": config.timeline_view_mode,
        "timeline_snap_ms": int(config.timeline_snap_ms),
        "key_holder": {
            "slot_count": len(config.key_holder.slots),
            "global_pause_vk_count": len(config.key_holder.global_pause_vks),
            "slots": [
                {
                    "enabled": bool(slot.enabled),
                    "target_kind": slot.target_kind,
                    "mouse_button": slot.mouse_button,
                    "activation_mode": slot.activation_mode,
                    "auto_repress_ms": int(slot.auto_repress_ms),
                    "press_to_release_count": len(slot.press_to_release_vks),
                    "respect_target_window": bool(slot.respect_target_window),
                }
                for slot in config.key_holder.slots
            ],
        },
        "dynamic_hotkey_count": len(config.dynamic_hotkeys),
        "dynamic_hotkeys": [
            {
                "target_kind": dhk.target_kind,
                "enabled": bool(dhk.enabled),
                "binding": _sanitize_binding(dhk.binding),
            }
            for dhk in config.dynamic_hotkeys
        ],
    }


def _read_redacted_log_tail(log_path: Path | None) -> str:
    if log_path is None:
        return "(no log file provided)\n"
    path = Path(log_path)
    if not path.is_file():
        return "(log file not found)\n"
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "(log file unreadable)\n"
    lines = raw.splitlines()
    tail = lines[-_LOG_TAIL_MAX_LINES:]
    redacted = [redact_text(line) for line in tail]
    return "\n".join(redacted) + ("\n" if redacted else "")


def create_diagnostic_bundle(
    output_path: Path,
    *,
    config: AppConfig,
    hook_health: object | None = None,
    uipi_stats: dict[str, int] | None = None,
    log_path: Path | None = None,
    extra_runtime: dict[str, Any] | None = None,
) -> Path:
    """Cria de forma atômica um pacote `.zip` anônimo de diagnóstico com 3 arquivos."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    system_info = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "version": __version__,
        "runtime_mode": _safe_runtime_mode(),
        "platform": platform.platform(),
        "python_version": sys.version,
        "is_admin": _safe_is_admin(),
        "hook_health": _serialize_hook_health(hook_health),
        "uipi_stats": _sanitize_uipi_stats(uipi_stats),
        "extra_runtime": _sanitize_extra_runtime(extra_runtime),
    }
    config_sanitized = _sanitize_config(config)
    log_tail = _read_redacted_log_tail(log_path)

    fd, tmp_name = tempfile.mkstemp(
        prefix=".macker_diag_",
        suffix=".zip.tmp",
        dir=str(target.parent),
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "system_info.json",
                json.dumps(system_info, indent=2, ensure_ascii=False) + "\n",
            )
            zf.writestr(
                "config_sanitized.json",
                json.dumps(config_sanitized, indent=2, ensure_ascii=False) + "\n",
            )
            zf.writestr("macker_log_tail.txt", log_tail.encode("utf-8"))
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target
