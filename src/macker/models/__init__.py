"""Modelos de dados de eventos, documentos de macro e configurações do Macker v2.1."""

from .config import (
    MIN_AUTOCLICKER_INTERVAL_MS,
    VALID_THEMES,
    VALID_USER_INPUT_ACTIONS,
    AppConfig,
    AutoClickerConfig,
    AutoClickerPreset,
    HotkeyBinding,
    HotkeyConfig,
    PipMode,
    TargetWindowConfig,
    ThemeMode,
    UserInputAction,
)
from .events import CaptureFilters, KeyboardAction, MacroDocument, MouseEvent
from .key_names import (
    ALT_VKS,
    CTRL_VKS,
    MODIFIER_VKS,
    SHIFT_VKS,
    VK_NAMES,
    format_static_key_name,
    get_static_key_name,
)

__all__ = [
    "ALT_VKS",
    "CTRL_VKS",
    "MIN_AUTOCLICKER_INTERVAL_MS",
    "MODIFIER_VKS",
    "SHIFT_VKS",
    "VALID_THEMES",
    "VALID_USER_INPUT_ACTIONS",
    "VK_NAMES",
    "AppConfig",
    "AutoClickerConfig",
    "AutoClickerPreset",
    "CaptureFilters",
    "HotkeyBinding",
    "HotkeyConfig",
    "KeyboardAction",
    "MacroDocument",
    "MouseEvent",
    "PipMode",
    "TargetWindowConfig",
    "ThemeMode",
    "UserInputAction",
    "format_static_key_name",
    "get_static_key_name",
]
