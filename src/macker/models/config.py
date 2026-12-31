"""Modelos de configuração v2.3: atalhos compostos, foco seguro, presets, PiP, tema e migração."""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from .custom_theme import (
    CustomThemeSpec,
    is_valid_custom_theme_id,
)
from .events import CaptureFilters, CoordMode, VALID_COORD_MODES
from .key_names import (
    ALT_VKS,
    CTRL_VKS,
    MOUSE_TRIGGER_VKS,
    SHIFT_VKS,
    format_static_key_name,
    format_trigger_name,
)
from .language import LanguageCode, normalize_language, translate_model_text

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
PipMode = Literal["macro", "autoclicker", "keyholder"]
VALID_PIP_MODES: tuple[PipMode, ...] = ("macro", "autoclicker", "keyholder")
TimelineViewMode = Literal["table", "timeline"]
VALID_TIMELINE_VIEW_MODES: tuple[TimelineViewMode, ...] = ("table", "timeline")
HotkeyTriggerKind = Literal["key", "mouse_x", "wheel_up", "wheel_down"]
VALID_HOTKEY_TRIGGER_KINDS: tuple[HotkeyTriggerKind, ...] = (
    "key",
    "mouse_x",
    "wheel_up",
    "wheel_down",
)
DynamicHotkeyTargetKind = Literal["macro", "autoclicker_preset", "keyholder_slot"]
VALID_DYNAMIC_HOTKEY_TARGET_KINDS: tuple[DynamicHotkeyTargetKind, ...] = (
    "macro",
    "autoclicker_preset",
    "keyholder_slot",
)
TargetLostAction = Literal["pause", "stop", "alert"]
VALID_TARGET_LOST_ACTIONS: tuple[TargetLostAction, ...] = ("pause", "stop", "alert")
KeyHolderTargetKind = Literal["keyboard", "mouse"]
VALID_KEY_HOLDER_TARGET_KINDS: tuple[KeyHolderTargetKind, ...] = ("keyboard", "mouse")
AntiAfkMode = Literal["mouse_jiggle", "key_tap", "scroll"]
VALID_ANTI_AFK_MODES: tuple[AntiAfkMode, ...] = ("mouse_jiggle", "key_tap", "scroll")
SleepTimerMode = Literal["off", "duration", "clock_time"]
VALID_SLEEP_TIMER_MODES: tuple[SleepTimerMode, ...] = ("off", "duration", "clock_time")
SleepTimerAction = Literal["stop_all", "pause_all"]
VALID_SLEEP_TIMER_ACTIONS: tuple[SleepTimerAction, ...] = ("stop_all", "pause_all")
OsdAnchor = Literal["bottom_left", "bottom_right", "top_left", "top_right", "custom"]
VALID_OSD_ANCHORS: tuple[OsdAnchor, ...] = (
    "bottom_left",
    "bottom_right",
    "top_left",
    "top_right",
    "custom",
)
PickerLoupeZoom = Literal[4, 8]
VALID_PICKER_LOUPE_ZOOMS: tuple[PickerLoupeZoom, ...] = (4, 8)
PickerColorFormat = Literal["hex", "rgb"]
VALID_PICKER_COLOR_FORMATS: tuple[PickerColorFormat, ...] = ("hex", "rgb")
_CLOCK_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

DEFAULT_PROFILE_ID = "default"
MIN_AUTOCLICKER_INTERVAL_MS = 10
MIN_AUTO_REPRESS_MS = 50
MAX_AUTO_REPRESS_MS = 60_000
DEFAULT_DOUBLE_TAP_WINDOW_MS = 300
DEFAULT_TARGET_LOST_TIMEOUT_S = 10
MAX_KEY_HOLDER_SLOTS = 32
MAX_KEY_SEQUENCE_STEPS = 32
_MAX_PRESS_TO_RELEASE_VKS = 8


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


def _optional_int(value: Any, min_val: int, max_val: int) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        num = int(value)
    except (TypeError, ValueError):
        return None
    return max(min_val, min(max_val, num))


def _sanitize_vk_list(raw: Any, *, max_items: int = _MAX_PRESS_TO_RELEASE_VKS) -> list[int]:
    if not isinstance(raw, list):
        return []
    result: list[int] = []
    seen: set[int] = set()
    for item in raw:
        if isinstance(item, bool) or item is None:
            continue
        if isinstance(item, float) and not math.isfinite(item):
            continue
        try:
            vk = int(item)
        except (TypeError, ValueError):
            continue
        if not (1 <= vk <= 0xFF) or vk in seen:
            continue
        seen.add(vk)
        result.append(vk)
        if len(result) >= max_items:
            break
    return result


def _normalize_auto_repress_ms(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, float) and not math.isfinite(value):
        return 0
    try:
        num = int(value)
    except (TypeError, ValueError):
        return 0
    if num <= 0:
        return 0
    return max(MIN_AUTO_REPRESS_MS, min(MAX_AUTO_REPRESS_MS, num))


@dataclass
class HotkeyBinding:
    """Combinação de atalho global (ex.: Ctrl+F1, Shift+Esc, Wheel Up ou duplo-toque)."""

    vk_code: int = 0
    ctrl: bool = False
    shift: bool = False
    alt: bool = False
    trigger_kind: HotkeyTriggerKind = "key"
    double_tap: bool = False
    double_tap_window_ms: int = DEFAULT_DOUBLE_TAP_WINDOW_MS
    swallow: bool = False

    def __post_init__(self) -> None:
        if self.trigger_kind not in VALID_HOTKEY_TRIGGER_KINDS:
            raise ValueError(f"trigger_kind inválido: {self.trigger_kind!r}")
        self.ctrl = bool(self.ctrl)
        self.shift = bool(self.shift)
        self.alt = bool(self.alt)
        self.double_tap = bool(self.double_tap)
        self.double_tap_window_ms = _safe_int(
            self.double_tap_window_ms, DEFAULT_DOUBLE_TAP_WINDOW_MS, 100, 1000
        )
        self.swallow = bool(self.swallow)

        if self.trigger_kind in ("wheel_up", "wheel_down"):
            self.vk_code = 0
            return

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
        if self.trigger_kind == "key" and vk in MOUSE_TRIGGER_VKS:
            self.trigger_kind = "mouse_x"

        if vk in CTRL_VKS:
            self.ctrl = False
        if vk in SHIFT_VKS:
            self.shift = False
        if vk in ALT_VKS:
            self.alt = False

    def signature(self) -> tuple[int, bool, bool, bool]:
        return (self.vk_code, self.ctrl, self.shift, self.alt)

    def trigger_signature(
        self,
    ) -> tuple[HotkeyTriggerKind, int, bool, bool, bool, bool]:
        return (
            self.trigger_kind,
            self.vk_code,
            self.ctrl,
            self.shift,
            self.alt,
            self.double_tap,
        )

    @property
    def is_wheel_trigger(self) -> bool:
        return self.trigger_kind in ("wheel_up", "wheel_down")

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
        if self.is_wheel_trigger:
            return False
        if isinstance(vk_code, bool) or vk_code is None:
            return False
        try:
            vk = int(vk_code)
        except (TypeError, ValueError):
            return False
        return (
            self.vk_code == vk
            and self.ctrl == bool(ctrl)
            and self.shift == bool(shift)
            and self.alt == bool(alt)
        )

    def matches_trigger(
        self,
        trigger_kind: HotkeyTriggerKind,
        vk_code: int,
        *,
        ctrl: bool = False,
        shift: bool = False,
        alt: bool = False,
    ) -> bool:
        if self.trigger_kind != trigger_kind:
            return False
        if (
            self.ctrl != bool(ctrl)
            or self.shift != bool(shift)
            or self.alt != bool(alt)
        ):
            return False
        if self.is_wheel_trigger:
            return True
        if isinstance(vk_code, bool) or vk_code is None:
            return False
        try:
            vk = int(vk_code)
        except (TypeError, ValueError):
            return False
        return self.vk_code == vk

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
        if self.is_wheel_trigger:
            parts.append(format_trigger_name(self.trigger_kind, 0))
        elif key_name_resolver is None:
            parts.append(format_static_key_name(self.vk_code))
        else:
            parts.append(key_name_resolver(self.vk_code))
        label = "+".join(parts)
        if self.double_tap:
            label += " (2\u00d7)"
        return label

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "vk_code": self.vk_code,
            "ctrl": self.ctrl,
            "shift": self.shift,
            "alt": self.alt,
        }
        if self.trigger_kind != "key":
            payload["trigger_kind"] = self.trigger_kind
        if self.double_tap:
            payload["double_tap"] = True
        if self.double_tap or self.double_tap_window_ms != DEFAULT_DOUBLE_TAP_WINDOW_MS:
            payload["double_tap_window_ms"] = self.double_tap_window_ms
        if self.swallow:
            payload["swallow"] = True
        return payload

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> HotkeyBinding | None:
        if not data or not isinstance(data, dict):
            return None

        raw_kind = data.get("trigger_kind", "key")
        if raw_kind is None:
            trigger_kind: HotkeyTriggerKind = "key"
        elif isinstance(raw_kind, str) and raw_kind in VALID_HOTKEY_TRIGGER_KINDS:
            trigger_kind = raw_kind  # type: ignore[assignment]
        else:
            _logger.warning("Ignorando HotkeyBinding com trigger_kind inválido: %r", raw_kind)
            return None

        double_tap = bool(data.get("double_tap", False))
        double_tap_window_ms = _safe_int(
            data.get("double_tap_window_ms", DEFAULT_DOUBLE_TAP_WINDOW_MS),
            DEFAULT_DOUBLE_TAP_WINDOW_MS,
            100,
            1000,
        )
        swallow = bool(data.get("swallow", False))
        ctrl = bool(data.get("ctrl", False))
        shift = bool(data.get("shift", False))
        alt = bool(data.get("alt", False))

        if trigger_kind in ("wheel_up", "wheel_down"):
            return cls(
                vk_code=0,
                ctrl=ctrl,
                shift=shift,
                alt=alt,
                trigger_kind=trigger_kind,
                double_tap=double_tap,
                double_tap_window_ms=double_tap_window_ms,
                swallow=swallow,
            )

        raw_vk = data.get("vk_code")
        if (
            isinstance(raw_vk, bool)
            or raw_vk is None
            or (isinstance(raw_vk, float) and not math.isfinite(raw_vk))
        ):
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
                ctrl=ctrl,
                shift=shift,
                alt=alt,
                trigger_kind=trigger_kind,
                double_tap=double_tap,
                double_tap_window_ms=double_tap_window_ms,
                swallow=swallow,
            )
        except (TypeError, ValueError) as exc:
            _logger.warning("Ignorando HotkeyBinding inválido (%s): %r", exc, data)
            return None


@dataclass
class DynamicHotkeyBinding:
    """Atalho dinâmico vinculado a uma macro, preset de clicker ou slot de Key Holder."""

    id: str
    target_kind: DynamicHotkeyTargetKind
    target_ref: str
    binding: HotkeyBinding
    enabled: bool = True
    label: str = ""

    def __post_init__(self) -> None:
        raw_id = str(self.id or "").strip()
        if not raw_id:
            raise ValueError("DynamicHotkeyBinding.id não pode ser vazio.")
        if self.target_kind not in VALID_DYNAMIC_HOTKEY_TARGET_KINDS:
            raise ValueError(f"target_kind inválido: {self.target_kind!r}")
        raw_ref = str(self.target_ref or "").strip()
        if not raw_ref:
            raise ValueError("DynamicHotkeyBinding.target_ref não pode ser vazio.")
        if not isinstance(self.binding, HotkeyBinding):
            raise ValueError("DynamicHotkeyBinding.binding deve ser HotkeyBinding.")
        self.id = raw_id
        self.target_ref = raw_ref
        self.enabled = bool(self.enabled)
        self.label = str(self.label or "").strip()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "target_kind": self.target_kind,
            "target_ref": self.target_ref,
            "binding": self.binding.to_dict(),
            "enabled": self.enabled,
            "label": self.label,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> DynamicHotkeyBinding | None:
        if not isinstance(data, dict):
            if data is not None:
                _logger.warning("Ignorando DynamicHotkeyBinding não-objeto: %r", data)
            return None
        raw_id = str(data.get("id") or "").strip()
        raw_kind = data.get("target_kind")
        raw_ref = str(data.get("target_ref") or "").strip()
        if not raw_id or raw_kind not in VALID_DYNAMIC_HOTKEY_TARGET_KINDS or not raw_ref:
            _logger.warning("Ignorando DynamicHotkeyBinding inválido: %r", data)
            return None
        binding = HotkeyBinding.from_dict(data.get("binding"))
        if binding is None:
            _logger.warning("Ignorando DynamicHotkeyBinding com binding inválido: %r", data)
            return None
        raw_enabled = data.get("enabled", True)
        return cls(
            id=raw_id,
            target_kind=raw_kind,  # type: ignore[arg-type]
            target_ref=raw_ref,
            binding=binding,
            enabled=True if raw_enabled is None else bool(raw_enabled),
            label=str(data.get("label") or "").strip(),
        )


@dataclass
class KeyHolderSlot:
    """Slot individual do Key Holder (tecla ou botão de mouse mantido pressionado)."""

    id: str
    label: str = ""
    enabled: bool = True
    target_kind: KeyHolderTargetKind = "keyboard"
    vk_code: int = 0x57
    scan_code: int = 0
    extended: bool = False
    key_name: str = "W"
    mouse_button: AutoClickerButton = "left"
    activation_mode: ActivationMode = "toggle"
    auto_repress_ms: int = 0
    press_to_release_vks: list[int] = field(default_factory=list)
    respect_target_window: bool = True

    def __post_init__(self) -> None:
        raw_id = str(self.id or "").strip()
        if not raw_id:
            raise ValueError("KeyHolderSlot.id não pode ser vazio.")
        self.id = raw_id
        self.label = str(self.label or "").strip()
        self.enabled = bool(self.enabled)
        if self.target_kind not in VALID_KEY_HOLDER_TARGET_KINDS:
            self.target_kind = "keyboard"
        self.vk_code = _safe_int(self.vk_code, 0x57, 0, 0xFF)
        self.scan_code = _safe_int(self.scan_code, 0, 0, 0xFFFF)
        self.extended = bool(self.extended)
        raw_name = str(self.key_name or "").strip()
        self.key_name = raw_name or format_static_key_name(
            self.vk_code, extended=self.extended
        )
        if self.mouse_button not in _VALID_AUTOCLICKER_BUTTONS:
            self.mouse_button = "left"
        if self.activation_mode not in ("toggle", "hold"):
            self.activation_mode = "toggle"
        self.auto_repress_ms = _normalize_auto_repress_ms(self.auto_repress_ms)
        self.press_to_release_vks = _sanitize_vk_list(
            self.press_to_release_vks, max_items=_MAX_PRESS_TO_RELEASE_VKS
        )
        self.respect_target_window = bool(self.respect_target_window)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "enabled": self.enabled,
            "target_kind": self.target_kind,
            "vk_code": self.vk_code,
            "scan_code": self.scan_code,
            "extended": self.extended,
            "key_name": self.key_name,
            "mouse_button": self.mouse_button,
            "activation_mode": self.activation_mode,
            "auto_repress_ms": self.auto_repress_ms,
            "press_to_release_vks": list(self.press_to_release_vks),
            "respect_target_window": self.respect_target_window,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> KeyHolderSlot | None:
        if not isinstance(data, dict):
            if data is not None:
                _logger.warning("Ignorando KeyHolderSlot não-objeto: %r", data)
            return None
        raw_id = str(data.get("id") or "").strip()
        if not raw_id:
            _logger.warning("Ignorando KeyHolderSlot sem id válido: %r", data)
            return None
        raw_enabled = data.get("enabled", True)
        raw_respect = data.get("respect_target_window", True)
        raw_target = data.get("target_kind", "keyboard")
        if raw_target not in VALID_KEY_HOLDER_TARGET_KINDS:
            _logger.warning(
                "KeyHolderSlot '%s' com target_kind inválido (%r); usando 'keyboard'.",
                raw_id,
                raw_target,
            )
            raw_target = "keyboard"
        raw_button = data.get("mouse_button", "left")
        if raw_button not in _VALID_AUTOCLICKER_BUTTONS:
            raw_button = "left"
        raw_activation = data.get("activation_mode", "toggle")
        if raw_activation not in ("toggle", "hold"):
            raw_activation = "toggle"
        return cls(
            id=raw_id,
            label=str(data.get("label") or "").strip(),
            enabled=True if raw_enabled is None else bool(raw_enabled),
            target_kind=raw_target,  # type: ignore[arg-type]
            vk_code=_safe_int(data.get("vk_code", 0x57), 0x57, 0, 0xFF),
            scan_code=_safe_int(data.get("scan_code", 0), 0, 0, 0xFFFF),
            extended=bool(data.get("extended", False)),
            key_name=str(data.get("key_name") or ""),
            mouse_button=raw_button,  # type: ignore[arg-type]
            activation_mode=raw_activation,  # type: ignore[arg-type]
            auto_repress_ms=_normalize_auto_repress_ms(data.get("auto_repress_ms", 0)),
            press_to_release_vks=_sanitize_vk_list(
                data.get("press_to_release_vks"), max_items=_MAX_PRESS_TO_RELEASE_VKS
            ),
            respect_target_window=True if raw_respect is None else bool(raw_respect),
        )


@dataclass
class KeyHolderConfig:
    """Configuração global do serviço Key Holder."""

    slots: list[KeyHolderSlot] = field(default_factory=list)
    global_pause_vks: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        deduped: list[KeyHolderSlot] = []
        seen_ids: set[str] = set()
        if isinstance(self.slots, list):
            for slot in self.slots:
                if not isinstance(slot, KeyHolderSlot):
                    continue
                key = slot.id.strip().lower()
                if not key or key in seen_ids:
                    _logger.warning("Descartando KeyHolderSlot duplicado: %r", slot.id)
                    continue
                seen_ids.add(key)
                deduped.append(slot)
                if len(deduped) >= MAX_KEY_HOLDER_SLOTS:
                    break
        self.slots = deduped
        self.global_pause_vks = _sanitize_vk_list(
            self.global_pause_vks, max_items=_MAX_PRESS_TO_RELEASE_VKS
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "slots": [s.to_dict() for s in self.slots],
            "global_pause_vks": list(self.global_pause_vks),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> KeyHolderConfig:
        if not isinstance(data, dict):
            return cls()
        raw_slots = data.get("slots")
        slots: list[KeyHolderSlot] = []
        seen_ids: set[str] = set()
        if isinstance(raw_slots, list):
            for item in raw_slots:
                slot = KeyHolderSlot.from_dict(item)
                if slot is None:
                    continue
                key = slot.id.strip().lower()
                if key in seen_ids:
                    _logger.warning("Descartando KeyHolderSlot duplicado em config.json: %s", slot.id)
                    continue
                seen_ids.add(key)
                slots.append(slot)
                if len(slots) >= MAX_KEY_HOLDER_SLOTS:
                    break
        return cls(
            slots=slots,
            global_pause_vks=_sanitize_vk_list(
                data.get("global_pause_vks"), max_items=_MAX_PRESS_TO_RELEASE_VKS
            ),
        )


@dataclass
class KeySequenceStep:
    """Etapa individual da sequência cíclica de teclas do Auto Clicker."""

    vk_code: int
    scan_code: int = 0
    extended: bool = False
    key_name: str = ""
    hold_ms: int = 10

    def __post_init__(self) -> None:
        self.vk_code = _strict_int(self.vk_code, "vk_code", 0, 0xFF)
        self.scan_code = _strict_int(self.scan_code, "scan_code", 0, 0xFFFF)
        if self.vk_code == 0 and self.scan_code == 0:
            raise ValueError("KeySequenceStep exige vk_code ou scan_code diferente de zero.")
        self.extended = bool(self.extended)
        self.hold_ms = _safe_int(self.hold_ms, 10, 0, 1_000)
        raw_name = str(self.key_name or "").strip()
        self.key_name = raw_name or format_static_key_name(
            self.vk_code, extended=self.extended
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "vk_code": self.vk_code,
            "scan_code": self.scan_code,
            "extended": self.extended,
            "key_name": self.key_name,
            "hold_ms": self.hold_ms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> KeySequenceStep | None:
        if not isinstance(data, dict):
            if data is not None:
                _logger.warning("Ignorando KeySequenceStep não-objeto: %r", data)
            return None
        try:
            return cls(
                vk_code=data.get("vk_code", 0),  # type: ignore[arg-type]
                scan_code=data.get("scan_code", 0),
                extended=bool(data.get("extended", False)),
                key_name=str(data.get("key_name") or ""),
                hold_ms=_safe_int(data.get("hold_ms", 10), 10, 0, 1_000),
            )
        except (ValueError, TypeError) as exc:
            _logger.warning("Ignorando KeySequenceStep inválido (%s): %r", exc, data)
            return None


@dataclass
class HotkeyConfig:
    """Atalhos globais do Macker. Todos iniciam em branco (None) por padrão."""

    record_toggle: HotkeyBinding | None = None
    play_toggle: HotkeyBinding | None = None
    autoclicker_toggle: HotkeyBinding | None = None
    emergency_stop: HotkeyBinding | None = None

    def __post_init__(self) -> None:
        seen: set[tuple[HotkeyTriggerKind, int, bool, bool, bool, bool]] = set()
        for slot_name in (
            "record_toggle",
            "play_toggle",
            "autoclicker_toggle",
            "emergency_stop",
        ):
            binding = getattr(self, slot_name)
            if binding is None:
                continue
            sig = binding.trigger_signature()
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
        return {b.vk_code for b in self.all_bindings() if b.vk_code > 0}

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
    on_target_lost_action: TargetLostAction = "pause"
    target_lost_timeout_s: int = DEFAULT_TARGET_LOST_TIMEOUT_S

    def __post_init__(self) -> None:
        if self.mode not in ("any", "window"):
            self.mode = "any"
        self.hwnd = _safe_int(self.hwnd, 0, 0, 0x7FFF_FFFF_FFFF_FFFF)
        self.process_name = str(self.process_name or "")
        self.window_title = str(self.window_title or "")
        self.resume_delay_ms = _safe_int(self.resume_delay_ms, 200, 0, 5000)
        if self.on_target_lost_action not in VALID_TARGET_LOST_ACTIONS:
            self.on_target_lost_action = "pause"
        self.target_lost_timeout_s = _safe_int(
            self.target_lost_timeout_s, DEFAULT_TARGET_LOST_TIMEOUT_S, 0, 300
        )

    @property
    def is_window_targeted(self) -> bool:
        return self.mode == "window" and bool(
            self.hwnd or self.process_name or self.window_title
        )

    def display_label(self, *, language: LanguageCode | None = None) -> str:
        if self.mode != "window":
            return translate_model_text("header.target_any", language=language)
        if self.window_title and self.process_name:
            return f"{self.window_title} ({self.process_name})"
        return (
            self.window_title
            or self.process_name
            or translate_model_text("header.target_none", language=language)
        )

    def to_dict(self, *, include_hwnd: bool = True) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "hwnd": self.hwnd if include_hwnd else 0,
            "process_name": self.process_name,
            "window_title": self.window_title,
            "resume_delay_ms": self.resume_delay_ms,
            "on_target_lost_action": self.on_target_lost_action,
            "target_lost_timeout_s": self.target_lost_timeout_s,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> TargetWindowConfig:
        if not isinstance(data, dict):
            return cls()
        raw_action = data.get("on_target_lost_action", "pause")
        if raw_action is None:
            action: TargetLostAction = "pause"
        elif isinstance(raw_action, str) and raw_action in VALID_TARGET_LOST_ACTIONS:
            action = raw_action  # type: ignore[assignment]
        else:
            _logger.warning(
                "TargetWindowConfig com on_target_lost_action inválido (%r); usando 'pause'.",
                raw_action,
            )
            action = "pause"
        return cls(
            mode=data.get("mode", "any"),
            hwnd=_safe_int(data.get("hwnd", 0), 0, 0, 0x7FFF_FFFF_FFFF_FFFF),
            process_name=str(data.get("process_name") or ""),
            window_title=str(data.get("window_title") or ""),
            resume_delay_ms=_safe_int(data.get("resume_delay_ms", 200), 200, 0, 5000),
            on_target_lost_action=action,
            target_lost_timeout_s=_safe_int(
                data.get("target_lost_timeout_s", DEFAULT_TARGET_LOST_TIMEOUT_S),
                DEFAULT_TARGET_LOST_TIMEOUT_S,
                0,
                300,
            ),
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
    burst_enabled: bool = False
    burst_count: int = 5
    burst_pause_ms: int = 250
    key_sequence: list[KeySequenceStep] = field(default_factory=list)
    cursor_lock_enabled: bool = False
    coord_mode: CoordMode = "absolute"
    rel_x: int = 0
    rel_y: int = 0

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
        self.burst_enabled = bool(self.burst_enabled)
        self.burst_count = _safe_int(self.burst_count, 5, 1, 1000)
        self.burst_pause_ms = _safe_int(self.burst_pause_ms, 250, 0, 60_000)
        cleaned_seq: list[KeySequenceStep] = []
        if isinstance(self.key_sequence, list):
            for step in self.key_sequence:
                if isinstance(step, KeySequenceStep):
                    cleaned_seq.append(step)
                    if len(cleaned_seq) >= MAX_KEY_SEQUENCE_STEPS:
                        break
        self.key_sequence = cleaned_seq
        self.cursor_lock_enabled = bool(self.cursor_lock_enabled)
        if self.coord_mode not in VALID_COORD_MODES:
            self.coord_mode = "absolute"
        self.rel_x = _safe_int(self.rel_x, 0, -32_768, 32_767)
        self.rel_y = _safe_int(self.rel_y, 0, -32_768, 32_767)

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

    def summary_label(self, *, language: LanguageCode | None = None) -> str:
        prefix = (
            translate_model_text("keypresser.prefix", language=language, key=self.key_name)
            if self.target_kind == "keyboard"
            else self.button.capitalize()
        )
        if self.click_type == "hold":
            return translate_model_text("clicker.summary_hold", language=language, prefix=prefix)
        if self.is_interval_clamped:
            return translate_model_text(
                "clicker.summary_clamped",
                language=language,
                prefix=prefix,
                ms=self.base_interval_ms,
            )
        return translate_model_text(
            "clicker.summary_normal",
            language=language,
            prefix=prefix,
            ms=self.base_interval_ms,
        )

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
            "burst_enabled": self.burst_enabled,
            "burst_count": self.burst_count,
            "burst_pause_ms": self.burst_pause_ms,
            "key_sequence": [step.to_dict() for step in self.key_sequence],
            "cursor_lock_enabled": self.cursor_lock_enabled,
            "coord_mode": self.coord_mode,
            "rel_x": self.rel_x,
            "rel_y": self.rel_y,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> AutoClickerConfig:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ValueError("AutoClickerConfig deve ser um objeto JSON.")
        raw_seq = data.get("key_sequence")
        seq: list[KeySequenceStep] = []
        if isinstance(raw_seq, list):
            for item in raw_seq:
                step = KeySequenceStep.from_dict(item)
                if step is None:
                    continue
                seq.append(step)
                if len(seq) >= MAX_KEY_SEQUENCE_STEPS:
                    break
        raw_coord_mode = data.get("coord_mode", "absolute")
        coord_mode: CoordMode = (
            raw_coord_mode
            if isinstance(raw_coord_mode, str) and raw_coord_mode in VALID_COORD_MODES
            else "absolute"  # type: ignore[assignment]
        )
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
            burst_enabled=bool(data.get("burst_enabled", False)),
            burst_count=_safe_int(data.get("burst_count", 5), 5, 1, 1000),
            burst_pause_ms=_safe_int(data.get("burst_pause_ms", 250), 250, 0, 60_000),
            key_sequence=seq,
            cursor_lock_enabled=bool(data.get("cursor_lock_enabled", False)),
            coord_mode=coord_mode,
            rel_x=_safe_int(data.get("rel_x", 0), 0, -32_768, 32_767),
            rel_y=_safe_int(data.get("rel_y", 0), 0, -32_768, 32_767),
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
class AppProfile:
    """Perfil por jogo / aplicativo (janela alvo, categoria, macro, preset, tema e atalhos)."""

    id: str
    name: str
    target_window: TargetWindowConfig = field(default_factory=TargetWindowConfig)
    macro_category: str = ""
    default_macro_path: str = ""
    autoclicker_preset: str = ""
    theme: ThemeMode | None = None
    hotkeys_override: HotkeyConfig | None = None

    def __post_init__(self) -> None:
        self.id = str(self.id or "").strip() or DEFAULT_PROFILE_ID
        self.name = str(self.name or "").strip() or (
            "Padrão" if self.id.lower() == DEFAULT_PROFILE_ID else self.id
        )
        self.target_window.hwnd = 0
        self.macro_category = str(self.macro_category or "").strip().replace("\\", "/").strip("/")
        self.default_macro_path = str(self.default_macro_path or "").strip()
        self.autoclicker_preset = str(self.autoclicker_preset or "").strip()
        if (
            self.theme is not None
            and self.theme not in VALID_THEMES
            and not is_valid_custom_theme_id(self.theme)
        ):
            self.theme = None

    @classmethod
    def create_default(cls) -> AppProfile:
        return cls(id=DEFAULT_PROFILE_ID, name="Padrão")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "target_window": self.target_window.to_dict(include_hwnd=False),
            "macro_category": self.macro_category,
            "default_macro_path": self.default_macro_path,
            "autoclicker_preset": self.autoclicker_preset,
            "theme": self.theme,
            "hotkeys_override": (
                self.hotkeys_override.to_dict()
                if self.hotkeys_override is not None
                else None
            ),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppProfile:
        if not isinstance(data, dict):
            raise ValueError("AppProfile deve ser um objeto JSON.")
        raw_id = str(data.get("id") or "").strip()
        raw_name = str(data.get("name") or "").strip()
        if not raw_id:
            raise ValueError("AppProfile sem 'id' válido.")
        tw = TargetWindowConfig.from_dict(data.get("target_window"))
        tw.hwnd = 0
        raw_theme = data.get("theme")
        theme: ThemeMode | None = (
            raw_theme
            if (raw_theme in VALID_THEMES or is_valid_custom_theme_id(raw_theme))
            else None
        )
        raw_hk = data.get("hotkeys_override")
        hk_override = (
            HotkeyConfig.from_dict(raw_hk) if isinstance(raw_hk, dict) else None
        )
        return cls(
            id=raw_id,
            name=raw_name or raw_id,
            target_window=tw,
            macro_category=str(data.get("macro_category") or ""),
            default_macro_path=str(data.get("default_macro_path") or ""),
            autoclicker_preset=str(data.get("autoclicker_preset") or ""),
            theme=theme,
            hotkeys_override=hk_override,
        )


@dataclass
class AntiAfkConfig:
    """Configuração do modo Anti-AFK inteligente e discreto."""

    enabled: bool = False
    mode: AntiAfkMode = "mouse_jiggle"
    interval_s: int = 60
    jitter_s: int = 10
    jiggle_px: int = 2
    key_vk_code: int = 0x10
    only_when_target_focused: bool = True

    def __post_init__(self) -> None:
        self.enabled = bool(self.enabled)
        if self.mode not in VALID_ANTI_AFK_MODES:
            self.mode = "mouse_jiggle"
        self.interval_s = _safe_int(self.interval_s, 60, 10, 3600)
        self.jitter_s = _safe_int(self.jitter_s, 10, 0, 300)
        self.jiggle_px = _safe_int(self.jiggle_px, 2, 1, 16)
        self.key_vk_code = _safe_int(self.key_vk_code, 0x10, 1, 0xFF)
        self.only_when_target_focused = bool(self.only_when_target_focused)

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "mode": self.mode,
            "interval_s": self.interval_s,
            "jitter_s": self.jitter_s,
            "jiggle_px": self.jiggle_px,
            "key_vk_code": self.key_vk_code,
            "only_when_target_focused": self.only_when_target_focused,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> AntiAfkConfig:
        if not isinstance(data, dict):
            return cls()
        raw_mode = data.get("mode", "mouse_jiggle")
        mode: AntiAfkMode = (
            raw_mode
            if isinstance(raw_mode, str) and raw_mode in VALID_ANTI_AFK_MODES
            else "mouse_jiggle"  # type: ignore[assignment]
        )
        raw_only_focused = data.get("only_when_target_focused", True)
        return cls(
            enabled=bool(data.get("enabled", False)),
            mode=mode,
            interval_s=_safe_int(data.get("interval_s", 60), 60, 10, 3600),
            jitter_s=_safe_int(data.get("jitter_s", 10), 10, 0, 300),
            jiggle_px=_safe_int(data.get("jiggle_px", 2), 2, 1, 16),
            key_vk_code=_safe_int(data.get("key_vk_code", 0x10), 0x10, 1, 0xFF),
            only_when_target_focused=(
                True if raw_only_focused is None else bool(raw_only_focused)
            ),
        )


@dataclass
class SleepTimerConfig:
    """Configuração do Sleep Timer e gatilho de inatividade do sistema."""

    mode: SleepTimerMode = "off"
    duration_min: int = 60
    stop_at_hhmm: str = "02:00"
    idle_trigger_enabled: bool = False
    idle_trigger_s: int = 300
    action: SleepTimerAction = "stop_all"

    def __post_init__(self) -> None:
        if self.mode not in VALID_SLEEP_TIMER_MODES:
            self.mode = "off"
        self.duration_min = _safe_int(self.duration_min, 60, 1, 1440)
        raw_hhmm = self.stop_at_hhmm if isinstance(self.stop_at_hhmm, str) else ""
        cleaned_hhmm = raw_hhmm.strip()
        self.stop_at_hhmm = (
            cleaned_hhmm if _CLOCK_HHMM_RE.fullmatch(cleaned_hhmm) else "02:00"
        )
        self.idle_trigger_enabled = bool(self.idle_trigger_enabled)
        self.idle_trigger_s = _safe_int(self.idle_trigger_s, 300, 10, 86_400)
        if self.action not in VALID_SLEEP_TIMER_ACTIONS:
            self.action = "stop_all"

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "duration_min": self.duration_min,
            "stop_at_hhmm": self.stop_at_hhmm,
            "idle_trigger_enabled": self.idle_trigger_enabled,
            "idle_trigger_s": self.idle_trigger_s,
            "action": self.action,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> SleepTimerConfig:
        if not isinstance(data, dict):
            return cls()
        raw_mode = data.get("mode", "off")
        mode: SleepTimerMode = (
            raw_mode
            if isinstance(raw_mode, str) and raw_mode in VALID_SLEEP_TIMER_MODES
            else "off"  # type: ignore[assignment]
        )
        raw_action = data.get("action", "stop_all")
        action: SleepTimerAction = (
            raw_action
            if isinstance(raw_action, str) and raw_action in VALID_SLEEP_TIMER_ACTIONS
            else "stop_all"  # type: ignore[assignment]
        )
        raw_hhmm = data.get("stop_at_hhmm", "02:00")
        return cls(
            mode=mode,
            duration_min=_safe_int(data.get("duration_min", 60), 60, 1, 1440),
            stop_at_hhmm=raw_hhmm if isinstance(raw_hhmm, str) else "02:00",
            idle_trigger_enabled=bool(data.get("idle_trigger_enabled", False)),
            idle_trigger_s=_safe_int(data.get("idle_trigger_s", 300), 300, 10, 86_400),
            action=action,
        )


def _normalize_loupe_zoom(value: Any) -> PickerLoupeZoom:
    if isinstance(value, bool) or value is None:
        return 4
    if isinstance(value, float) and (not math.isfinite(value) or value not in (4.0, 8.0)):
        return 4
    try:
        num = int(value)
    except (TypeError, ValueError):
        return 4
    if num == 8:
        return 8
    return 4


def _bool_with_default(data: dict[str, Any], key: str, default: bool) -> bool:
    raw = data.get(key, default)
    return default if raw is None else bool(raw)


def _optional_pair(
    raw_x: Any, raw_y: Any, min_val: int, max_val: int
) -> tuple[int | None, int | None]:
    x = _optional_int(raw_x, min_val, max_val)
    y = _optional_int(raw_y, min_val, max_val)
    if (x is None) != (y is None):
        return (None, None)
    return (x, y)


@dataclass
class OverlayConfig:
    """Configuração dos overlays visuais, lupa, moldura da janela alvo, HUD e dry-run."""

    keystroke_osd_enabled: bool = False
    keystroke_osd_show_mouse: bool = True
    keystroke_osd_anchor: OsdAnchor = "bottom_left"
    keystroke_osd_x: int | None = None
    keystroke_osd_y: int | None = None
    keystroke_osd_opacity: int = 88
    keystroke_osd_fade_ms: int = 1500
    keystroke_osd_max_items: int = 5
    click_points_overlay_enabled: bool = False
    click_points_show_macro: bool = True
    click_points_show_autoclicker: bool = True
    click_points_max_macro_markers: int = 120
    picker_loupe_enabled: bool = True
    picker_loupe_zoom: PickerLoupeZoom = 4
    picker_color_format: PickerColorFormat = "hex"
    target_border_enabled: bool = False
    target_border_thickness_px: int = 3
    hud_unlocked: bool = False
    hud_x: int | None = None
    hud_y: int | None = None
    hud_show_progress: bool = True
    hud_show_eta: bool = True
    hud_show_cps: bool = True
    dry_run_show_trail: bool = True
    dry_run_show_ripples: bool = True
    session_panel_collapsed: bool = True

    def __post_init__(self) -> None:
        self.keystroke_osd_enabled = bool(self.keystroke_osd_enabled)
        self.keystroke_osd_show_mouse = bool(self.keystroke_osd_show_mouse)
        if self.keystroke_osd_anchor not in VALID_OSD_ANCHORS:
            self.keystroke_osd_anchor = "bottom_left"
        self.keystroke_osd_x, self.keystroke_osd_y = _optional_pair(
            self.keystroke_osd_x, self.keystroke_osd_y, -32_768, 32_767
        )
        self.keystroke_osd_opacity = _safe_int(self.keystroke_osd_opacity, 88, 40, 100)
        self.keystroke_osd_fade_ms = _safe_int(self.keystroke_osd_fade_ms, 1500, 300, 10_000)
        self.keystroke_osd_max_items = _safe_int(self.keystroke_osd_max_items, 5, 1, 12)

        self.click_points_overlay_enabled = bool(self.click_points_overlay_enabled)
        self.click_points_show_macro = bool(self.click_points_show_macro)
        self.click_points_show_autoclicker = bool(self.click_points_show_autoclicker)
        self.click_points_max_macro_markers = _safe_int(
            self.click_points_max_macro_markers, 120, 10, 500
        )

        self.picker_loupe_enabled = bool(self.picker_loupe_enabled)
        self.picker_loupe_zoom = _normalize_loupe_zoom(self.picker_loupe_zoom)
        if self.picker_color_format not in VALID_PICKER_COLOR_FORMATS:
            self.picker_color_format = "hex"

        self.target_border_enabled = bool(self.target_border_enabled)
        self.target_border_thickness_px = _safe_int(
            self.target_border_thickness_px, 3, 1, 10
        )

        self.hud_unlocked = bool(self.hud_unlocked)
        self.hud_x, self.hud_y = _optional_pair(self.hud_x, self.hud_y, -32_768, 32_767)
        self.hud_show_progress = bool(self.hud_show_progress)
        self.hud_show_eta = bool(self.hud_show_eta)
        self.hud_show_cps = bool(self.hud_show_cps)

        self.dry_run_show_trail = bool(self.dry_run_show_trail)
        self.dry_run_show_ripples = bool(self.dry_run_show_ripples)
        self.session_panel_collapsed = bool(self.session_panel_collapsed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "keystroke_osd_enabled": self.keystroke_osd_enabled,
            "keystroke_osd_show_mouse": self.keystroke_osd_show_mouse,
            "keystroke_osd_anchor": self.keystroke_osd_anchor,
            "keystroke_osd_x": self.keystroke_osd_x,
            "keystroke_osd_y": self.keystroke_osd_y,
            "keystroke_osd_opacity": self.keystroke_osd_opacity,
            "keystroke_osd_fade_ms": self.keystroke_osd_fade_ms,
            "keystroke_osd_max_items": self.keystroke_osd_max_items,
            "click_points_overlay_enabled": self.click_points_overlay_enabled,
            "click_points_show_macro": self.click_points_show_macro,
            "click_points_show_autoclicker": self.click_points_show_autoclicker,
            "click_points_max_macro_markers": self.click_points_max_macro_markers,
            "picker_loupe_enabled": self.picker_loupe_enabled,
            "picker_loupe_zoom": self.picker_loupe_zoom,
            "picker_color_format": self.picker_color_format,
            "target_border_enabled": self.target_border_enabled,
            "target_border_thickness_px": self.target_border_thickness_px,
            "hud_unlocked": self.hud_unlocked,
            "hud_x": self.hud_x,
            "hud_y": self.hud_y,
            "hud_show_progress": self.hud_show_progress,
            "hud_show_eta": self.hud_show_eta,
            "hud_show_cps": self.hud_show_cps,
            "dry_run_show_trail": self.dry_run_show_trail,
            "dry_run_show_ripples": self.dry_run_show_ripples,
            "session_panel_collapsed": self.session_panel_collapsed,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> OverlayConfig:
        if not isinstance(data, dict):
            return cls()
        raw_anchor = data.get("keystroke_osd_anchor", "bottom_left")
        anchor: OsdAnchor = (
            raw_anchor
            if isinstance(raw_anchor, str) and raw_anchor in VALID_OSD_ANCHORS
            else "bottom_left"  # type: ignore[assignment]
        )
        raw_color_fmt = data.get("picker_color_format", "hex")
        color_fmt: PickerColorFormat = (
            raw_color_fmt
            if isinstance(raw_color_fmt, str) and raw_color_fmt in VALID_PICKER_COLOR_FORMATS
            else "hex"  # type: ignore[assignment]
        )
        osd_x, osd_y = _optional_pair(
            data.get("keystroke_osd_x"),
            data.get("keystroke_osd_y"),
            -32_768,
            32_767,
        )
        hud_x, hud_y = _optional_pair(
            data.get("hud_x"),
            data.get("hud_y"),
            -32_768,
            32_767,
        )
        return cls(
            keystroke_osd_enabled=_bool_with_default(data, "keystroke_osd_enabled", False),
            keystroke_osd_show_mouse=_bool_with_default(data, "keystroke_osd_show_mouse", True),
            keystroke_osd_anchor=anchor,
            keystroke_osd_x=osd_x,
            keystroke_osd_y=osd_y,
            keystroke_osd_opacity=_safe_int(data.get("keystroke_osd_opacity", 88), 88, 40, 100),
            keystroke_osd_fade_ms=_safe_int(
                data.get("keystroke_osd_fade_ms", 1500), 1500, 300, 10_000
            ),
            keystroke_osd_max_items=_safe_int(data.get("keystroke_osd_max_items", 5), 5, 1, 12),
            click_points_overlay_enabled=_bool_with_default(
                data, "click_points_overlay_enabled", False
            ),
            click_points_show_macro=_bool_with_default(data, "click_points_show_macro", True),
            click_points_show_autoclicker=_bool_with_default(
                data, "click_points_show_autoclicker", True
            ),
            click_points_max_macro_markers=_safe_int(
                data.get("click_points_max_macro_markers", 120), 120, 10, 500
            ),
            picker_loupe_enabled=_bool_with_default(data, "picker_loupe_enabled", True),
            picker_loupe_zoom=_normalize_loupe_zoom(data.get("picker_loupe_zoom", 4)),
            picker_color_format=color_fmt,
            target_border_enabled=_bool_with_default(data, "target_border_enabled", False),
            target_border_thickness_px=_safe_int(
                data.get("target_border_thickness_px", 3), 3, 1, 10
            ),
            hud_unlocked=_bool_with_default(data, "hud_unlocked", False),
            hud_x=hud_x,
            hud_y=hud_y,
            hud_show_progress=_bool_with_default(data, "hud_show_progress", True),
            hud_show_eta=_bool_with_default(data, "hud_show_eta", True),
            hud_show_cps=_bool_with_default(data, "hud_show_cps", True),
            dry_run_show_trail=_bool_with_default(data, "dry_run_show_trail", True),
            dry_run_show_ripples=_bool_with_default(data, "dry_run_show_ripples", True),
            session_panel_collapsed=_bool_with_default(data, "session_panel_collapsed", True),
        )


@dataclass
class AppConfig:
    """Configurações persistentes da aplicação Macker v2.3."""

    config_version: int = 2
    theme: ThemeMode = "dark"
    language: LanguageCode = "pt_BR"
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
    profiles: list[AppProfile] = field(default_factory=lambda: [AppProfile.create_default()])
    active_profile_id: str = DEFAULT_PROFILE_ID
    custom_themes: list[CustomThemeSpec] = field(default_factory=list)
    timeline_view_mode: TimelineViewMode = "table"
    timeline_snap_ms: int = 10
    key_holder: KeyHolderConfig = field(default_factory=KeyHolderConfig)
    dynamic_hotkeys: list[DynamicHotkeyBinding] = field(default_factory=list)
    auto_switch_profile_on_focus: bool = False
    profile_switch_poll_ms: int = 500
    anti_afk: AntiAfkConfig = field(default_factory=AntiAfkConfig)
    sleep_timer: SleepTimerConfig = field(default_factory=SleepTimerConfig)
    start_with_windows: bool = False
    start_minimized: bool = False
    inspector_visible: bool = False
    overlays: OverlayConfig = field(default_factory=OverlayConfig)

    def __post_init__(self) -> None:
        dedup_themes: list[CustomThemeSpec] = []
        seen_theme_ids: set[str] = set()
        for ct in self.custom_themes:
            if not isinstance(ct, CustomThemeSpec):
                continue
            if ct.id in seen_theme_ids or not is_valid_custom_theme_id(ct.id):
                continue
            seen_theme_ids.add(ct.id)
            dedup_themes.append(ct)
        self.custom_themes = dedup_themes
        if self.theme not in VALID_THEMES and self.theme not in seen_theme_ids:
            self.theme = "dark"
        if self.timeline_view_mode not in VALID_TIMELINE_VIEW_MODES:
            self.timeline_view_mode = "table"
        self.timeline_snap_ms = _safe_int(self.timeline_snap_ms, 10, 0, 1000)
        self.language = normalize_language(self.language)
        if self.pip_last_mode not in VALID_PIP_MODES:
            self.pip_last_mode = "macro"
        self.config_version = _safe_int(self.config_version, 2, 1, 100)
        self.countdown_s = _safe_int(self.countdown_s, 0, 0, 10)
        self.pip_opacity = _safe_int(self.pip_opacity, 85, 55, 100)
        self.pip_x = _optional_int(self.pip_x, -32_768, 32_767)
        self.pip_y = _optional_int(self.pip_y, -32_768, 32_767)
        if (self.pip_x is None) != (self.pip_y is None):
            self.pip_x = None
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
        self.ensure_default_profile()
        for prof in self.profiles:
            if (
                prof.theme is not None
                and prof.theme not in VALID_THEMES
                and prof.theme not in seen_theme_ids
            ):
                prof.theme = None
        if not isinstance(self.key_holder, KeyHolderConfig):
            self.key_holder = KeyHolderConfig()
        dedup_dhk: list[DynamicHotkeyBinding] = []
        seen_dhk_ids: set[str] = set()
        if isinstance(self.dynamic_hotkeys, list):
            for entry in self.dynamic_hotkeys:
                if not isinstance(entry, DynamicHotkeyBinding):
                    continue
                key = entry.id.strip().lower()
                if not key or key in seen_dhk_ids:
                    _logger.warning("Descartando DynamicHotkeyBinding duplicado: %r", entry.id)
                    continue
                seen_dhk_ids.add(key)
                dedup_dhk.append(entry)
        self.dynamic_hotkeys = dedup_dhk
        self.auto_switch_profile_on_focus = bool(self.auto_switch_profile_on_focus)
        self.profile_switch_poll_ms = _safe_int(
            self.profile_switch_poll_ms, 500, 150, 5000
        )
        if not isinstance(self.anti_afk, AntiAfkConfig):
            self.anti_afk = AntiAfkConfig()
        if not isinstance(self.sleep_timer, SleepTimerConfig):
            self.sleep_timer = SleepTimerConfig()
        self.start_with_windows = bool(self.start_with_windows)
        self.start_minimized = bool(self.start_minimized)
        self.inspector_visible = bool(self.inspector_visible)
        if not isinstance(self.overlays, OverlayConfig):
            self.overlays = OverlayConfig()

    def ensure_default_profile(self) -> None:
        deduped: list[AppProfile] = []
        seen_ids: set[str] = set()
        for prof in self.profiles:
            if not isinstance(prof, AppProfile):
                continue
            key = prof.id.strip().lower()
            if not key or key in seen_ids:
                continue
            seen_ids.add(key)
            prof.target_window.hwnd = 0
            deduped.append(prof)
        if DEFAULT_PROFILE_ID not in seen_ids:
            deduped.insert(0, AppProfile.create_default())
        self.profiles = deduped
        active = str(self.active_profile_id or "").strip().lower()
        if active not in seen_ids and active != DEFAULT_PROFILE_ID:
            self.active_profile_id = DEFAULT_PROFILE_ID
        else:
            for prof in self.profiles:
                if prof.id.lower() == active:
                    self.active_profile_id = prof.id
                    break
            else:
                self.active_profile_id = DEFAULT_PROFILE_ID

    def get_profile(self, profile_id: str) -> AppProfile | None:
        target = str(profile_id or "").strip().lower()
        for prof in self.profiles:
            if prof.id.lower() == target:
                return prof
        return None

    def get_active_profile(self) -> AppProfile:
        self.ensure_default_profile()
        found = self.get_profile(self.active_profile_id)
        if found is not None:
            return found
        return self.profiles[0]

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_version": 2,
            "theme": self.theme,
            "language": self.language,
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
            "profiles": [p.to_dict() for p in self.profiles],
            "active_profile_id": self.active_profile_id,
            "custom_themes": [ct.to_dict() for ct in self.custom_themes],
            "timeline_view_mode": self.timeline_view_mode,
            "timeline_snap_ms": int(self.timeline_snap_ms),
            "key_holder": self.key_holder.to_dict(),
            "dynamic_hotkeys": [d.to_dict() for d in self.dynamic_hotkeys],
            "auto_switch_profile_on_focus": bool(self.auto_switch_profile_on_focus),
            "profile_switch_poll_ms": int(self.profile_switch_poll_ms),
            "anti_afk": self.anti_afk.to_dict(),
            "sleep_timer": self.sleep_timer.to_dict(),
            "start_with_windows": bool(self.start_with_windows),
            "start_minimized": bool(self.start_minimized),
            "inspector_visible": bool(self.inspector_visible),
            "overlays": self.overlays.to_dict(),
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

        pip_x = _optional_int(data.get("pip_x"), -32_768, 32_767)
        pip_y = _optional_int(data.get("pip_y"), -32_768, 32_767)
        if (pip_x is None) != (pip_y is None):
            pip_x = None
            pip_y = None

        target_window = TargetWindowConfig.from_dict(data.get("target_window"))
        target_window.hwnd = 0

        raw_profiles = data.get("profiles")
        profiles: list[AppProfile] = []
        seen_profile_ids: set[str] = set()
        if isinstance(raw_profiles, list):
            for item in raw_profiles:
                if not isinstance(item, dict):
                    _logger.warning("Descartando perfil não-objeto em config.json: %r", item)
                    continue
                try:
                    prof = AppProfile.from_dict(item)
                except (ValueError, TypeError, KeyError) as exc:
                    _logger.warning("Descartando perfil corrompido em config.json: %s", exc)
                    continue
                key = prof.id.strip().lower()
                if key in seen_profile_ids:
                    _logger.warning("Descartando perfil duplicado em config.json: %s", prof.id)
                    continue
                seen_profile_ids.add(key)
                profiles.append(prof)
        if not profiles:
            profiles = [AppProfile.create_default()]
        raw_active_profile = str(data.get("active_profile_id") or DEFAULT_PROFILE_ID).strip()

        raw_custom_themes = data.get("custom_themes")
        custom_themes: list[CustomThemeSpec] = []
        seen_ct_ids: set[str] = set()
        if isinstance(raw_custom_themes, list):
            for item in raw_custom_themes:
                if not isinstance(item, dict):
                    continue
                try:
                    ct = CustomThemeSpec.from_dict(item)
                except (ValueError, TypeError, KeyError) as exc:
                    _logger.warning("Descartando tema customizado inválido: %s", exc)
                    continue
                if ct.id in seen_ct_ids:
                    continue
                seen_ct_ids.add(ct.id)
                custom_themes.append(ct)

        raw_theme = data.get("theme", "dark")
        theme_val: Any = (
            raw_theme
            if (raw_theme in VALID_THEMES or raw_theme in seen_ct_ids)
            else "dark"
        )
        raw_view_mode = str(data.get("timeline_view_mode") or "table")
        view_mode: TimelineViewMode = (
            raw_view_mode if raw_view_mode in VALID_TIMELINE_VIEW_MODES else "table"  # type: ignore[assignment]
        )

        key_holder = KeyHolderConfig.from_dict(data.get("key_holder"))
        raw_dhk = data.get("dynamic_hotkeys")
        dynamic_hotkeys: list[DynamicHotkeyBinding] = []
        seen_dhk_ids: set[str] = set()
        if isinstance(raw_dhk, list):
            for item in raw_dhk:
                entry = DynamicHotkeyBinding.from_dict(item)
                if entry is None:
                    continue
                key = entry.id.strip().lower()
                if key in seen_dhk_ids:
                    _logger.warning(
                        "Descartando DynamicHotkeyBinding duplicado em config.json: %s",
                        entry.id,
                    )
                    continue
                seen_dhk_ids.add(key)
                dynamic_hotkeys.append(entry)

        return cls(
            config_version=_safe_int(data.get("config_version", 2), 2, 1, 100),
            theme=theme_val,
            language=normalize_language(data.get("language", "pt_BR")),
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
            profiles=profiles,
            active_profile_id=raw_active_profile,
            custom_themes=custom_themes,
            timeline_view_mode=view_mode,
            timeline_snap_ms=_safe_int(data.get("timeline_snap_ms", 10), 10, 0, 1000),
            key_holder=key_holder,
            dynamic_hotkeys=dynamic_hotkeys,
            auto_switch_profile_on_focus=bool(
                data.get("auto_switch_profile_on_focus", False)
            ),
            profile_switch_poll_ms=_safe_int(
                data.get("profile_switch_poll_ms", 500), 500, 150, 5000
            ),
            anti_afk=AntiAfkConfig.from_dict(data.get("anti_afk")),
            sleep_timer=SleepTimerConfig.from_dict(data.get("sleep_timer")),
            start_with_windows=bool(data.get("start_with_windows", False)),
            start_minimized=bool(data.get("start_minimized", False)),
            inspector_visible=bool(data.get("inspector_visible", False)),
            overlays=OverlayConfig.from_dict(data.get("overlays")),
        )
