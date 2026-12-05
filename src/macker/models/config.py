"""Modelos de configuração v2.1: atalhos compostos, foco seguro, presets, PiP e tema."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from .events import CaptureFilters

AutoClickerButton = Literal["left", "middle", "right"]
AutoClickerType = Literal["single", "double", "hold"]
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


@dataclass
class HotkeyBinding:
    """Combinação de atalho global (ex.: Ctrl+F1, Shift+Esc, ou tecla simples F8)."""

    vk_code: int
    ctrl: bool = False
    shift: bool = False
    alt: bool = False

    def __post_init__(self) -> None:
        self.vk_code = int(self.vk_code)
        if self.vk_code <= 0:
            raise ValueError("vk_code deve ser positivo.")
        self.ctrl = bool(self.ctrl)
        self.shift = bool(self.shift)
        self.alt = bool(self.alt)

    def signature(self) -> tuple[int, bool, bool, bool]:
        return (self.vk_code, self.ctrl, self.shift, self.alt)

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
        if key_name_resolver is None:
            from macker.native.win32_types import get_key_name

            key_name_resolver = get_key_name

        parts: list[str] = []
        if self.ctrl:
            parts.append("Ctrl")
        if self.shift:
            parts.append("Shift")
        if self.alt:
            parts.append("Alt")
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
        vk = int(data.get("vk_code", 0))
        if vk <= 0:
            return None
        return cls(
            vk_code=vk,
            ctrl=bool(data.get("ctrl", False)),
            shift=bool(data.get("shift", False)),
            alt=bool(data.get("alt", False)),
        )


@dataclass
class HotkeyConfig:
    """Atalhos globais do Macker. Todos iniciam em branco (None) por padrão."""

    record_toggle: HotkeyBinding | None = None
    play_toggle: HotkeyBinding | None = None
    autoclicker_toggle: HotkeyBinding | None = None
    emergency_stop: HotkeyBinding | None = None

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
    def from_dict(cls, data: dict[str, Any]) -> HotkeyConfig:
        if not isinstance(data, dict):
            return cls()

        def _parse_slot(v2_key: str, v1_key: str) -> HotkeyBinding | None:
            if v2_key in data:
                return HotkeyBinding.from_dict(data.get(v2_key))
            if v1_key in data and data[v1_key]:
                vk = int(data[v1_key])
                if vk > 0:
                    return HotkeyBinding(vk_code=vk)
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
        self.hwnd = max(0, int(self.hwnd))
        self.process_name = str(self.process_name or "")
        self.window_title = str(self.window_title or "")
        self.resume_delay_ms = max(0, min(5000, int(self.resume_delay_ms)))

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

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "hwnd": self.hwnd,
            "process_name": self.process_name,
            "window_title": self.window_title,
            "resume_delay_ms": self.resume_delay_ms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TargetWindowConfig:
        if not isinstance(data, dict):
            return cls()
        return cls(
            mode=data.get("mode", "any"),
            hwnd=int(data.get("hwnd", 0)),
            process_name=str(data.get("process_name", "")),
            window_title=str(data.get("window_title", "")),
            resume_delay_ms=int(data.get("resume_delay_ms", 200)),
        )


@dataclass
class AutoClickerConfig:
    """Configuração completa do módulo Auto Clicker."""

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

    def __post_init__(self) -> None:
        if self.button not in ("left", "middle", "right"):
            raise ValueError(f"Botão inválido: {self.button}")
        if self.click_type not in ("single", "double", "hold"):
            raise ValueError(f"Tipo de clique inválido: {self.click_type}")
        if self.repeat_mode not in ("infinite", "count"):
            raise ValueError(f"Modo de repetição inválido: {self.repeat_mode}")
        if self.position_mode not in ("current", "fixed"):
            raise ValueError(f"Modo de posição inválido: {self.position_mode}")
        self.hours = max(0, int(self.hours))
        self.minutes = max(0, int(self.minutes))
        self.seconds = max(0, int(self.seconds))
        self.milliseconds = max(0, int(self.milliseconds))
        self.jitter_ms = max(0, int(self.jitter_ms))
        self.click_hold_ms = max(0, min(1000, int(self.click_hold_ms)))
        self.repeat_count = max(1, int(self.repeat_count))
        self.fixed_x = int(self.fixed_x)
        self.fixed_y = int(self.fixed_y)
        self.position_jitter_px = max(0, min(100, int(self.position_jitter_px)))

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
        btn = self.button.capitalize()
        if self.click_type == "hold":
            return f"{btn} • Segurar"
        if self.is_interval_clamped:
            return f"{btn} • {self.base_interval_ms} ms (mín.)"
        return f"{btn} • {self.base_interval_ms} ms"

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
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AutoClickerConfig:
        return cls(
            button=data.get("button", "left"),
            click_type=data.get("click_type", "single"),
            hours=int(data.get("hours", 0)),
            minutes=int(data.get("minutes", 0)),
            seconds=int(data.get("seconds", 0)),
            milliseconds=int(data.get("milliseconds", 100)),
            jitter_ms=int(data.get("jitter_ms", 0)),
            click_hold_ms=int(data.get("click_hold_ms", 10)),
            repeat_mode=data.get("repeat_mode", "infinite"),
            repeat_count=int(data.get("repeat_count", 100)),
            position_mode=data.get("position_mode", "current"),
            fixed_x=int(data.get("fixed_x", 0)),
            fixed_y=int(data.get("fixed_y", 0)),
            position_jitter_px=int(data.get("position_jitter_px", 0)),
        )


@dataclass
class AutoClickerPreset:
    """Preset nomeado de configuração do Auto Clicker."""

    name: str
    config: AutoClickerConfig = field(default_factory=AutoClickerConfig)

    def __post_init__(self) -> None:
        self.name = str(self.name).strip() or "Preset"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "config": self.config.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AutoClickerPreset:
        return cls(
            name=str(data.get("name", "Preset")),
            config=AutoClickerConfig.from_dict(data.get("config", {})),
        )


@dataclass
class AppConfig:
    """Configurações persistentes da aplicação Macker v2.2."""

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

    def __post_init__(self) -> None:
        if self.theme not in VALID_THEMES:
            self.theme = "dark"
        if self.pip_last_mode not in ("macro", "autoclicker"):
            self.pip_last_mode = "macro"
        self.countdown_s = max(0, min(10, int(self.countdown_s)))
        self.pip_opacity = max(55, min(100, int(self.pip_opacity)))
        self.pip_x = int(self.pip_x) if self.pip_x is not None else None
        self.pip_y = int(self.pip_y) if self.pip_y is not None else None
        self.last_macro_path = str(self.last_macro_path or "")
        self.macro_cards_collapsed = bool(self.macro_cards_collapsed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "config_version": 2,
            "theme": self.theme,
            "hotkeys": self.hotkeys.to_dict(),
            "capture_filters": self.capture_filters.to_dict(),
            "autoclicker": self.autoclicker.to_dict(),
            "autoclicker_presets": [p.to_dict() for p in self.autoclicker_presets],
            "target_window": self.target_window.to_dict(),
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
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        raw_presets = data.get("autoclicker_presets", [])
        presets = [
            AutoClickerPreset.from_dict(item)
            for item in raw_presets
            if isinstance(item, dict)
        ]
        return cls(
            config_version=int(data.get("config_version", 2)),
            theme=data.get("theme", "dark"),
            hotkeys=HotkeyConfig.from_dict(data.get("hotkeys", {})),
            capture_filters=CaptureFilters.from_dict(data.get("capture_filters", {})),
            autoclicker=AutoClickerConfig.from_dict(data.get("autoclicker", {})),
            autoclicker_presets=presets,
            target_window=TargetWindowConfig.from_dict(data.get("target_window", {})),
            show_keyboard_only_in_editor=bool(
                data.get("show_keyboard_only_in_editor", False)
            ),
            minimize_to_tray=bool(data.get("minimize_to_tray", False)),
            show_hud=bool(data.get("show_hud", False)),
            countdown_s=int(data.get("countdown_s", 0)),
            ignore_macker_window_on_record=bool(
                data.get("ignore_macker_window_on_record", True)
            ),
            always_on_top=bool(data.get("always_on_top", False)),
            beep_feedback=bool(data.get("beep_feedback", False)),
            pip_x=data.get("pip_x"),
            pip_y=data.get("pip_y"),
            pip_last_mode=data.get("pip_last_mode", "macro"),
            pip_opacity=int(data.get("pip_opacity", 85)),
            pip_auto_fade=bool(data.get("pip_auto_fade", True)),
            pip_focus_target_on_start=bool(
                data.get("pip_focus_target_on_start", True)
            ),
            last_macro_path=str(data.get("last_macro_path", "") or ""),
            macro_cards_collapsed=bool(data.get("macro_cards_collapsed", False)),
        )
