"""Modelos de configuração v2.3: atalhos compostos, foco seguro, presets, PiP, tema e migração."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from .events import CaptureFilters
from .key_names import (
    ALT_VKS,
    CTRL_VKS,
    MOUSE_TRIGGER_VKS,
    SHIFT_VKS,
    format_static_key_name,
)

_logger = logging.getLogger(__name__)

AutoClickerButton = Literal["left", "middle", "right", "x1", "x2"]
AutoClickerTargetKind = Literal["mouse", "keyboard"]
ActivationMode = Literal["toggle", "hold"]
AutoClickerType = Literal["single", "double", "hold"]
_VALID_AUTOCLICKER_BUTTONS: frozenset[str] = frozenset(
    {"left", "middle", "right", "x1", "x2"}
)
RepeatMode = Literal["infinite", "count"]
PositionMode = Literal["current", "fixed"]
TargetMode = Literal["any", "window"]
ThemeMode = Literal[
    "dark",
    "light",
    "midnight",
    "amethyst",
    "emerald",
    "rose",
    "obsidian_amber",
    "nord",
]
UserInputAction = Literal["stop", "pause"]
VALID_USER_INPUT_ACTIONS: tuple[UserInputAction, ...] = ("stop", "pause")
VALID_THEMES: tuple[ThemeMode, ...] = (
    "dark",
    "light",
    "midnight",
    "amethyst",
    "emerald",
    "rose",
    "obsidian_amber",
    "nord",
)
PipMode = Literal["macro", "autoclicker"]

MIN_AUTOCLICKER_INTERVAL_MS = 10


def _strict_int(value: Any, field_name: str, min_val: int, max_val: int) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field_name} inválido: {value!r}")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{field_name} inválido: {value!r}")
    try:
        num = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} inválido: {value!r}") from exc
    return max(min_val, min(max_val, num))


def _safe_int(value: Any, default: int, min_val: int, max_val: int) -> int:
    if isinstance(value, bool) or value is None:
        return default
    if isinstance(value, float) and not math.isfinite(value):
        return default
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(min_val, min(max_val, num))


@dataclass
class HotkeyBinding:
    """Combinação de atalho global (ex.: Ctrl+F1, Shift+Esc, ou tecla simples F8)."""

    vk_code: int
    ctrl: bool = False
    shift: bool = False
    alt: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.vk_code, bool) or self.vk_code is None:
            raise ValueError(f"vk_code inválido: {self.vk_code!r}")
        if isinstance(self.vk_code, float) and not math.isfinite(self.vk_code):
            raise ValueError(f"vk_code inválido: {self.vk_code!r}")
        try:
            vk = int(self.vk_code)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"vk_code inválido: {self.vk_code!r}") from exc
        if not (1 <= vk <= 0xFF):
            raise ValueError(f"vk_code deve estar entre 1 e 255: {vk}")
        self.vk_code = vk
        self.ctrl = bool(self.ctrl)
        self.shift = bool(self.shift)
        self.alt = bool(self.alt)

        if vk in CTRL_VKS:
            self.ctrl = False
        if vk in SHIFT_VKS:
            self.shift = False
        if vk in ALT_VKS:
            self.alt = False

    def signature(self) -> tuple[int, bool, bool, bool]:
        return (self.vk_code, self.ctrl, self.shift, self.alt)

    @property
    def is_mouse_button(self) -> bool:
        return self.vk_code in MOUSE_TRIGGER_VKS

    @property
    def mouse_button_name(self) -> Literal["x1", "x2"] | None:
        if self.vk_code == 0x05:
            return "x1"
        if self.vk_code == 0x06:
            return "x2"
        return None

    def matches(
        self,
        vk_code: int,
        *,
        ctrl: bool = False,
        shift: bool = False,
        alt: bool = False,
    ) -> bool:
        return (
            self.vk_code == int(vk_code)
            and self.ctrl == bool(ctrl)
            and self.shift == bool(shift)
            and self.alt == bool(alt)
        )

    def format_label(
        self, key_name_resolver: Callable[[int], str] | None = None
    ) -> str:
        parts: list[str] = []
        if self.ctrl:
            parts.append("Ctrl")
        if self.shift:
            parts.append("Shift")
        if self.alt:
            parts.append("Alt")
        if key_name_resolver is None:
            parts.append(format_static_key_name(self.vk_code))
        else:
            parts.append(key_name_resolver(self.vk_code))
        return "+".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "vk_code": self.vk_code,
            "ctrl": self.ctrl,
            "shift": self.shift,
            "alt": self.alt,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> HotkeyBinding | None:
        if not data or not isinstance(data, dict):
            return None
        raw_vk = data.get("vk_code")
        if isinstance(raw_vk, bool) or raw_vk is None:
            if raw_vk is not None:
                _logger.warning("Ignorando HotkeyBinding com vk_code inválido: %r", raw_vk)
            return None
        try:
            vk = int(raw_vk)
            if not (1 <= vk <= 0xFF):
                _logger.warning("Ignorando HotkeyBinding com vk_code fora da faixa: %r", vk)
                return None
            return cls(
                vk_code=vk,
                ctrl=bool(data.get("ctrl", False)),
                shift=bool(data.get("shift", False)),
                alt=bool(data.get("alt", False)),
            )
        except (TypeError, ValueError) as exc:
            _logger.warning("Ignorando HotkeyBinding inválido (%s): %r", exc, data)
            return None


@dataclass
class HotkeyConfig:
    """Atalhos globais do Macker. Todos iniciam em branco (None) por padrão."""

    record_toggle: HotkeyBinding | None = None
    play_toggle: HotkeyBinding | None = None
    autoclicker_toggle: HotkeyBinding | None = None
    emergency_stop: HotkeyBinding | None = None

    def __post_init__(self) -> None:
        seen: set[tuple[int, bool, bool, bool]] = set()
        for slot_name in (
            "record_toggle",
            "play_toggle",
            "autoclicker_toggle",
            "emergency_stop",
        ):
            binding = getattr(self, slot_name)
            if binding is None:
                continue
            sig = binding.signature()
            if sig in seen:
                _logger.warning(
                    "Atalho duplicado removido do slot '%s': %s",
                    slot_name,
                    binding.format_label(),
                )
                setattr(self, slot_name, None)
            else:
                seen.add(sig)

    def all_bindings(self) -> list[HotkeyBinding]:
        return [
            b
            for b in (
                self.record_toggle,
                self.play_toggle,
                self.autoclicker_toggle,
                self.emergency_stop,
            )
            if b is not None
        ]

    def all_vks(self) -> set[int]:
        return {b.vk_code for b in self.all_bindings()}

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_toggle": self.record_toggle.to_dict() if self.record_toggle else None,
            "play_toggle": self.play_toggle.to_dict() if self.play_toggle else None,
            "autoclicker_toggle": (
                self.autoclicker_toggle.to_dict() if self.autoclicker_toggle else None
            ),
            "emergency_stop": self.emergency_stop.to_dict() if self.emergency_stop else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> HotkeyConfig:
        if not isinstance(data, dict):
            return cls()

        def _parse_slot(v2_key: str, v1_key: str) -> HotkeyBinding | None:
            if v2_key in data:
                return HotkeyBinding.from_dict(data.get(v2_key))
            if v1_key in data and data[v1_key] is not None:
                raw_v1 = data[v1_key]
                if not isinstance(raw_v1, bool):
                    try:
                        vk = int(raw_v1)
                        if 1 <= vk <= 0xFF:
                            return HotkeyBinding(vk_code=vk)
                    except (TypeError, ValueError):
                        pass
            return None

        return cls(
            record_toggle=_parse_slot("record_toggle", "record_toggle_vk"),
            play_toggle=_parse_slot("play_toggle", "play_toggle_vk"),
            autoclicker_toggle=_parse_slot(
                "autoclicker_toggle", "autoclicker_toggle_vk"
            ),
            emergency_stop=_parse_slot("emergency_stop", "emergency_stop_vk"),
        )


@dataclass
class TargetWindowConfig:
    """Configuração do Modo Foco Seguro (atua apenas quando a janela alvo está ativa)."""

    mode: TargetMode = "any"
    hwnd: int = 0
    process_name: str = ""
    window_title: str = ""
    resume_delay_ms: int = 200

    def __post_init__(self) -> None:
        if self.mode not in ("any", "window"):
            self.mode = "any"
        self.hwnd = _safe_int(self.hwnd, 0, 0, 0x7FFF_FFFF_FFFF_FFFF)
        self.process_name = str(self.process_name or "")
        self.window_title = str(self.window_title or "")
        self.resume_delay_ms = _safe_int(self.resume_delay_ms, 200, 0, 5000)

    @property
    def is_window_targeted(self) -> bool:
        return self.mode == "window" and bool(
            self.hwnd or self.process_name or self.window_title
        )

    def display_label(self) -> str:
        if self.mode != "window":
            return "Qualquer janela"
        if self.window_title and self.process_name:
            return f"{self.window_title} ({self.process_name})"
        return self.window_title or self.process_name or "Nenhuma janela selecionada"

    def to_dict(self, *, include_hwnd: bool = True) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "hwnd": self.hwnd if include_hwnd else 0,
            "process_name": self.process_name,
            "window_title": self.window_title,
            "resume_delay_ms": self.resume_delay_ms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> TargetWindowConfig:
        if not isinstance(data, dict):
            return cls()
        return cls(
            mode=data.get("mode", "any"),
            hwnd=_safe_int(data.get("hwnd", 0), 0, 0, 0x7FFF_FFFF_FFFF_FFFF),
            process_name=str(data.get("process_name") or ""),
            window_title=str(data.get("window_title") or ""),
            resume_delay_ms=_safe_int(data.get("resume_delay_ms", 200), 200, 0, 5000),
        )


@dataclass
class AutoClickerConfig:
    """Configuração unificada de Auto Clicker (Mouse) e Auto Key Presser (Teclado)."""

    button: AutoClickerButton = "left"
    click_type: AutoClickerType = "single"
    hours: int = 0
    minutes: int = 0
    seconds: int = 0
    milliseconds: int = 100
    jitter_ms: int = 0
    click_hold_ms: int = 10
    repeat_mode: RepeatMode = "infinite"
    repeat_count: int = 100
    position_mode: PositionMode = "current"
    fixed_x: int = 0
    fixed_y: int = 0
    position_jitter_px: int = 0
    target_kind: AutoClickerTargetKind = "mouse"
    key_vk_code: int = 0x20
    key_scan_code: int = 0
    key_extended: bool = False
    key_name: str = "Space"
    key_hold_ms: int = 10
    activation_mode: ActivationMode = "toggle"

    def __post_init__(self) -> None:
        if self.button not in _VALID_AUTOCLICKER_BUTTONS:
            raise ValueError(f"Botão inválido: {self.button}")
        if self.click_type not in ("single", "double", "hold"):
            raise ValueError(f"Tipo de clique inválido: {self.click_type}")
        if self.repeat_mode not in ("infinite", "count"):
            raise ValueError(f"Modo de repetição inválido: {self.repeat_mode}")
        if self.position_mode not in ("current", "fixed"):
            raise ValueError(f"Modo de posição inválido: {self.position_mode}")
        if self.target_kind not in ("mouse", "keyboard"):
            raise ValueError(f"Alvo inválido: {self.target_kind}")
        if self.activation_mode not in ("toggle", "hold"):
            raise ValueError(f"Modo de ativação inválido: {self.activation_mode}")
        self.hours = _strict_int(self.hours, "hours", 0, 999)
        self.minutes = _strict_int(self.minutes, "minutes", 0, 59)
        self.seconds = _strict_int(self.seconds, "seconds", 0, 59)
        self.milliseconds = _strict_int(self.milliseconds, "milliseconds", 0, 999)
        self.jitter_ms = _strict_int(self.jitter_ms, "jitter_ms", 0, 60_000)
        self.click_hold_ms = _strict_int(self.click_hold_ms, "click_hold_ms", 0, 1_000)
        self.repeat_count = _strict_int(self.repeat_count, "repeat_count", 1, 10_000_000)
        self.fixed_x = _strict_int(self.fixed_x, "fixed_x", -32_768, 32_767)
        self.fixed_y = _strict_int(self.fixed_y, "fixed_y", -32_768, 32_767)
        self.position_jitter_px = _strict_int(
            self.position_jitter_px, "position_jitter_px", 0, 100
        )
        self.key_vk_code = _strict_int(self.key_vk_code, "key_vk_code", 0, 0xFF)
        self.key_scan_code = _strict_int(self.key_scan_code, "key_scan_code", 0, 0xFFFF)
        self.key_extended = bool(self.key_extended)
        self.key_hold_ms = _strict_int(self.key_hold_ms, "key_hold_ms", 0, 1_000)
        if self.target_kind == "keyboard" and self.key_vk_code == 0 and self.key_scan_code == 0:
            raise ValueError("key_vk_code e key_scan_code não podem ser ambos zero no modo teclado.")
        raw_name = str(self.key_name or "").strip()
        self.key_name = raw_name or format_static_key_name(
            self.key_vk_code, extended=self.key_extended
        )

    @property
    def raw_interval_ms(self) -> int:
        return (
            ((self.hours * 3600) + (self.minutes * 60) + self.seconds) * 1000
            + self.milliseconds
        )

    @property
    def is_interval_clamped(self) -> bool:
        return self.raw_interval_ms < MIN_AUTOCLICKER_INTERVAL_MS

    @property
    def base_interval_ms(self) -> int:
        return max(MIN_AUTOCLICKER_INTERVAL_MS, self.raw_interval_ms)

    def summary_label(self) -> str:
        prefix = (
            f"Tecla {self.key_name}"
            if self.target_kind == "keyboard"
            else self.button.capitalize()
        )
        if self.click_type == "hold":
            return f"{prefix} • Segurar"
        if self.is_interval_clamped:
            return f"{prefix} • {self.base_interval_ms} ms (mín.)"
        return f"{prefix} • {self.base_interval_ms} ms"

    def to_dict(self) -> dict[str, Any]:
        return {
            "button": self.button,
            "click_type": self.click_type,
            "hours": self.hours,
            "minutes": self.minutes,
            "seconds": self.seconds,
            "milliseconds": self.milliseconds,
            "jitter_ms": self.jitter_ms,
            "click_hold_ms": self.click_hold_ms,
            "repeat_mode": self.repeat_mode,
            "repeat_count": self.repeat_count,
            "position_mode": self.position_mode,
            "fixed_x": self.fixed_x,
            "fixed_y": self.fixed_y,
            "position_jitter_px": self.position_jitter_px,
            "target_kind": self.target_kind,
            "key_vk_code": self.key_vk_code,
            "key_scan_code": self.key_scan_code,
            "key_extended": self.key_extended,
            "key_name": self.key_name,
            "key_hold_ms": self.key_hold_ms,
            "activation_mode": self.activation_mode,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> AutoClickerConfig:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ValueError("AutoClickerConfig deve ser um objeto JSON.")
        return cls(
            button=data.get("button", "left"),
            click_type=data.get("click_type", "single"),
            hours=data.get("hours", 0),
            minutes=data.get("minutes", 0),
            seconds=data.get("seconds", 0),
            milliseconds=data.get("milliseconds", 100),
            jitter_ms=data.get("jitter_ms", 0),
            click_hold_ms=data.get("click_hold_ms", 10),
            repeat_mode=data.get("repeat_mode", "infinite"),
            repeat_count=data.get("repeat_count", 100),
            position_mode=data.get("position_mode", "current"),
            fixed_x=data.get("fixed_x", 0),
            fixed_y=data.get("fixed_y", 0),
            position_jitter_px=data.get("position_jitter_px", 0),
            target_kind=data.get("target_kind", "mouse"),
            key_vk_code=data.get("key_vk_code", 0x20),
            key_scan_code=data.get("key_scan_code", 0),
            key_extended=bool(data.get("key_extended", False)),
            key_name=data.get("key_name", "Space"),
            key_hold_ms=data.get("key_hold_ms", 10),
            activation_mode=data.get("activation_mode", "toggle"),
        )


@dataclass
class AutoClickerPreset:
    """Preset nomeado de configuração do Auto Clicker."""

    name: str
    config: AutoClickerConfig = field(default_factory=AutoClickerConfig)

    def __post_init__(self) -> None:
        self.name = str(self.name or "").strip() or "Preset"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "config": self.config.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AutoClickerPreset:
        if not isinstance(data, dict):
            raise ValueError("AutoClickerPreset deve ser um objeto JSON.")
        return cls(
            name=str(data.get("name") or "Preset"),
            config=AutoClickerConfig.from_dict(data.get("config", {})),
        )


@dataclass
class AppConfig:
    """Configurações persistentes da aplicação Macker v2.3."""

    config_version: int = 2
    theme: ThemeMode = "dark"
    hotkeys: HotkeyConfig = field(default_factory=HotkeyConfig)
    capture_filters: CaptureFilters = field(default_factory=CaptureFilters)
    autoclicker: AutoClickerConfig = field(default_factory=AutoClickerConfig)
    autoclicker_presets: list[AutoClickerPreset] = field(default_factory=list)
    target_window: TargetWindowConfig = field(default_factory=TargetWindowConfig)
    show_keyboard_only_in_editor: bool = False
    minimize_to_tray: bool = False
    show_hud: bool = False
    countdown_s: int = 0
    ignore_macker_window_on_record: bool = True
    always_on_top: bool = False
    beep_feedback: bool = False
    pip_x: int | None = None
    pip_y: int | None = None
    pip_last_mode: PipMode = "macro"
    pip_opacity: int = 85
    pip_auto_fade: bool = True
    pip_focus_target_on_start: bool = True
    last_macro_path: str = ""
    macro_cards_collapsed: bool = False
    legacy_macros_migrated: bool = False
    check_updates_on_startup: bool = True
    onboarding_completed: bool = False
    stop_on_user_input: bool = False
    user_input_action: UserInputAction = "stop"
    user_move_threshold_px: int = 40

    def __post_init__(self) -> None:
        if self.theme not in VALID_THEMES:
            self.theme = "dark"
        if self.pip_last_mode not in ("macro", "autoclicker"):
            self.pip_last_mode = "macro"
        self.config_version = _safe_int(self.config_version, 2, 1, 100)
        self.countdown_s = _safe_int(self.countdown_s, 0, 0, 10)
        self.pip_opacity = _safe_int(self.pip_opacity, 85, 55, 100)
        if self.pip_x is not None and not isinstance(self.pip_x, bool):
            self.pip_x = _safe_int(self.pip_x, 0, -32_768, 32_767)
        else:
            self.pip_x = None
        if self.pip_y is not None and not isinstance(self.pip_y, bool):
            self.pip_y = _safe_int(self.pip_y, 0, -32_768, 32_767)
        else:
            self.pip_y = None
        self.last_macro_path = str(self.last_macro_path or "")
        self.macro_cards_collapsed = bool(self.macro_cards_collapsed)
        self.legacy_macros_migrated = bool(self.legacy_macros_migrated)
        self.check_updates_on_startup = bool(self.check_updates_on_startup)
        self.onboarding_completed = bool(self.onboarding_completed)
        self.stop_on_user_input = bool(self.stop_on_user_input)
        if self.user_input_action not in VALID_USER_INPUT_ACTIONS:
            self.user_input_action = "stop"
        self.user_move_threshold_px = _safe_int(
            self.user_move_threshold_px, 40, 10, 500
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_version": 2,
            "theme": self.theme,
            "hotkeys": self.hotkeys.to_dict(),
            "capture_filters": self.capture_filters.to_dict(),
            "autoclicker": self.autoclicker.to_dict(),
            "autoclicker_presets": [p.to_dict() for p in self.autoclicker_presets],
            "target_window": self.target_window.to_dict(include_hwnd=False),
            "show_keyboard_only_in_editor": bool(self.show_keyboard_only_in_editor),
            "minimize_to_tray": bool(self.minimize_to_tray),
            "show_hud": bool(self.show_hud),
            "countdown_s": int(self.countdown_s),
            "ignore_macker_window_on_record": bool(
                self.ignore_macker_window_on_record
            ),
            "always_on_top": bool(self.always_on_top),
            "beep_feedback": bool(self.beep_feedback),
            "pip_x": self.pip_x,
            "pip_y": self.pip_y,
            "pip_last_mode": self.pip_last_mode,
            "pip_opacity": int(self.pip_opacity),
            "pip_auto_fade": bool(self.pip_auto_fade),
            "pip_focus_target_on_start": bool(self.pip_focus_target_on_start),
            "last_macro_path": self.last_macro_path,
            "macro_cards_collapsed": bool(self.macro_cards_collapsed),
            "legacy_macros_migrated": bool(self.legacy_macros_migrated),
            "check_updates_on_startup": bool(self.check_updates_on_startup),
            "onboarding_completed": bool(self.onboarding_completed),
            "stop_on_user_input": bool(self.stop_on_user_input),
            "user_input_action": self.user_input_action,
            "user_move_threshold_px": int(self.user_move_threshold_px),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> AppConfig:
        if not isinstance(data, dict):
            return cls()

        raw_presets = data.get("autoclicker_presets")
        presets: list[AutoClickerPreset] = []
        seen_preset_names: set[str] = set()
        if isinstance(raw_presets, list):
            for item in raw_presets:
                if not isinstance(item, dict):
                    _logger.warning("Descartando preset não-objeto em config.json: %r", item)
                    continue
                try:
                    preset = AutoClickerPreset.from_dict(item)
                except (ValueError, TypeError, KeyError) as exc:
                    _logger.warning("Descartando preset corrompido em config.json: %s", exc)
                    continue
                key = preset.name.strip().lower()
                if key in seen_preset_names:
                    _logger.warning("Descartando preset duplicado em config.json: %s", preset.name)
                    continue
                seen_preset_names.add(key)
                presets.append(preset)

        raw_ac = data.get("autoclicker")
        try:
            autoclicker = (
                AutoClickerConfig.from_dict(raw_ac)
                if isinstance(raw_ac, dict)
                else AutoClickerConfig()
            )
        except (ValueError, TypeError, KeyError) as exc:
            _logger.warning("AutoClickerConfig inválido em config.json, usando padrão: %s", exc)
            autoclicker = AutoClickerConfig()

        raw_pip_x = data.get("pip_x")
        raw_pip_y = data.get("pip_y")
        pip_x = _safe_int(raw_pip_x, 0, -32_768, 32_767) if (raw_pip_x is not None and not isinstance(raw_pip_x, bool)) else None
        pip_y = _safe_int(raw_pip_y, 0, -32_768, 32_767) if (raw_pip_y is not None and not isinstance(raw_pip_y, bool)) else None

        target_window = TargetWindowConfig.from_dict(data.get("target_window"))
        target_window.hwnd = 0

        return cls(
            config_version=_safe_int(data.get("config_version", 2), 2, 1, 100),
            theme=data.get("theme", "dark"),
            hotkeys=HotkeyConfig.from_dict(data.get("hotkeys")),
            capture_filters=CaptureFilters.from_dict(data.get("capture_filters")),
            autoclicker=autoclicker,
            autoclicker_presets=presets,
            target_window=target_window,
            show_keyboard_only_in_editor=bool(
                data.get("show_keyboard_only_in_editor", False)
            ),
            minimize_to_tray=bool(data.get("minimize_to_tray", False)),
            show_hud=bool(data.get("show_hud", False)),
            countdown_s=_safe_int(data.get("countdown_s", 0), 0, 0, 10),
            ignore_macker_window_on_record=bool(
                True
                if data.get("ignore_macker_window_on_record") is None
                else data.get("ignore_macker_window_on_record", True)
            ),
            always_on_top=bool(data.get("always_on_top", False)),
            beep_feedback=bool(data.get("beep_feedback", False)),
            pip_x=pip_x,
            pip_y=pip_y,
            pip_last_mode=data.get("pip_last_mode", "macro"),
            pip_opacity=_safe_int(data.get("pip_opacity", 85), 85, 55, 100),
            pip_auto_fade=bool(
                True
                if data.get("pip_auto_fade") is None
                else data.get("pip_auto_fade", True)
            ),
            pip_focus_target_on_start=bool(
                True
                if data.get("pip_focus_target_on_start") is None
                else data.get("pip_focus_target_on_start", True)
            ),
            last_macro_path=str(data.get("last_macro_path") or ""),
            macro_cards_collapsed=bool(data.get("macro_cards_collapsed", False)),
            legacy_macros_migrated=bool(data.get("legacy_macros_migrated", False)),
            check_updates_on_startup=bool(
                True
                if data.get("check_updates_on_startup") is None
                else data.get("check_updates_on_startup", True)
            ),
            onboarding_completed=bool(data.get("onboarding_completed", False)),
            stop_on_user_input=bool(data.get("stop_on_user_input", False)),
            user_input_action=data.get("user_input_action", "stop"),
            user_move_threshold_px=_safe_int(
                data.get("user_move_threshold_px", 40), 40, 10, 500
            ),
        )
