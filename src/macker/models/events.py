"""Modelos de eventos e documento de macro (.macker.json)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import uuid4

from macker.models.language import translate_model_text

MouseEventType = Literal["move", "down", "up", "wheel"]
MouseButton = Literal["left", "middle", "right", "x1", "x2"]
ActivationMode = Literal["toggle", "hold"]
_VALID_MOUSE_BUTTONS: frozenset[str] = frozenset({"left", "middle", "right", "x1", "x2"})

MAX_EVENT_TIME_MS = 86_400_000
MAX_PLAYBACK_REPEAT = 10_000_000
MIN_COORD = -32_768
MAX_COORD = 32_767
MIN_WHEEL_DELTA = -32_768
MAX_WHEEL_DELTA = 32_767


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


def _require_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field_name} inválido: {value!r}")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{field_name} inválido: {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} inválido: {value!r}") from exc


def _require_finite_float(value: Any, field_name: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field_name} inválido: {value!r}")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} inválido: {value!r}") from exc
    if not math.isfinite(num):
        raise ValueError(f"{field_name} deve ser finito: {value!r}")
    return num


@dataclass
class CaptureFilters:
    """Filtros aplicados na origem durante a gravação da macro."""

    record_keyboard: bool = True
    record_mouse_buttons: bool = True
    record_mouse_movement: bool = True
    mouse_move_throttle_ms: int = 10

    def __post_init__(self) -> None:
        throttle = _require_int(self.mouse_move_throttle_ms, "mouse_move_throttle_ms")
        self.mouse_move_throttle_ms = max(0, min(60_000, throttle))
        self.record_keyboard = bool(self.record_keyboard)
        self.record_mouse_buttons = bool(self.record_mouse_buttons)
        self.record_mouse_movement = bool(self.record_mouse_movement)

    @property
    def needs_mouse_hook(self) -> bool:
        """Retorna True somente se alguma captura de mouse estiver ativa."""
        return self.record_mouse_buttons or self.record_mouse_movement

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_keyboard": bool(self.record_keyboard),
            "record_mouse_buttons": bool(self.record_mouse_buttons),
            "record_mouse_movement": bool(self.record_mouse_movement),
            "mouse_move_throttle_ms": int(self.mouse_move_throttle_ms),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CaptureFilters:
        if not isinstance(data, dict):
            return cls()
        raw_throttle = data.get("mouse_move_throttle_ms", 10)
        if raw_throttle is None or isinstance(raw_throttle, bool):
            raw_throttle = 10
        try:
            throttle = int(raw_throttle)
        except (TypeError, ValueError):
            throttle = 10
        return cls(
            record_keyboard=bool(
                True if data.get("record_keyboard") is None else data.get("record_keyboard", True)
            ),
            record_mouse_buttons=bool(
                True
                if data.get("record_mouse_buttons") is None
                else data.get("record_mouse_buttons", True)
            ),
            record_mouse_movement=bool(
                True
                if data.get("record_mouse_movement") is None
                else data.get("record_mouse_movement", True)
            ),
            mouse_move_throttle_ms=throttle,
        )


@dataclass
class KeyboardAction:
    """Ação completa de teclado agrupando KeyDown (start_ms) e KeyUp (end_ms)."""

    vk_code: int
    scan_code: int
    key_name: str
    start_ms: int
    duration_ms: int
    extended: bool = False
    id: str = field(default_factory=lambda: _new_id("kb"))
    editable: bool = True

    def __post_init__(self) -> None:
        self.vk_code = _require_int(self.vk_code, "vk_code")
        self.scan_code = _require_int(self.scan_code, "scan_code")
        if not (0 <= self.vk_code <= 0xFF):
            raise ValueError(f"vk_code fora do intervalo [0..255]: {self.vk_code}")
        if not (0 <= self.scan_code <= 0xFFFF):
            raise ValueError(f"scan_code fora do intervalo [0..65535]: {self.scan_code}")
        if self.vk_code == 0 and self.scan_code == 0:
            raise ValueError("vk_code e scan_code não podem ser ambos zero.")

        if not isinstance(self.key_name, str) or not self.key_name.strip():
            raise ValueError("key_name deve ser uma string não vazia.")
        self.key_name = self.key_name.strip()

        self.start_ms = _require_int(self.start_ms, "start_ms")
        if not (0 <= self.start_ms <= MAX_EVENT_TIME_MS):
            raise ValueError(
                f"start_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {self.start_ms}"
            )

        self.duration_ms = _require_int(self.duration_ms, "duration_ms")
        if not (1 <= self.duration_ms <= MAX_EVENT_TIME_MS):
            raise ValueError(
                f"duration_ms fora do intervalo [1..{MAX_EVENT_TIME_MS}]: {self.duration_ms}"
            )

        self.extended = bool(self.extended)
        self.id = str(self.id).strip() if self.id is not None else ""
        if not self.id:
            self.id = _new_id("kb")
        self.editable = True

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms

    def clone(self, *, new_id: bool = False) -> KeyboardAction:
        return KeyboardAction(
            id=_new_id("kb") if new_id else self.id,
            vk_code=self.vk_code,
            scan_code=self.scan_code,
            extended=self.extended,
            key_name=self.key_name,
            start_ms=self.start_ms,
            duration_ms=self.duration_ms,
            editable=True,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "vk_code": self.vk_code,
            "scan_code": self.scan_code,
            "extended": self.extended,
            "key_name": self.key_name,
            "start_ms": self.start_ms,
            "duration_ms": self.duration_ms,
            "editable": True,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> KeyboardAction:
        if not isinstance(data, dict):
            raise ValueError("KeyboardAction deve ser um objeto JSON.")
        try:
            vk = _require_int(data["vk_code"], "vk_code")
            raw_sc = data.get("scan_code", 0)
            sc = _require_int(0 if raw_sc is None else raw_sc, "scan_code")
            raw_key_name = data.get("key_name")
            if raw_key_name is None:
                key_name = f"VK_{vk}"
            elif isinstance(raw_key_name, str):
                key_name = raw_key_name
            else:
                raise ValueError(f"key_name inválido: {raw_key_name!r}")
            start_ms = _require_int(data["start_ms"], "start_ms")
            duration_ms = _require_int(data["duration_ms"], "duration_ms")
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"KeyboardAction inválida: {exc}") from exc

        return cls(
            id=str(data.get("id") or _new_id("kb")),
            vk_code=vk,
            scan_code=sc,
            extended=bool(data.get("extended", False)),
            key_name=key_name,
            start_ms=start_ms,
            duration_ms=duration_ms,
            editable=True,
        )


@dataclass
class MouseEvent:
    """Evento de mouse somente leitura na edição."""

    event_type: MouseEventType
    timestamp_ms: int
    x: int
    y: int
    button: MouseButton | None = None
    wheel_delta: int = 0
    id: str = field(default_factory=lambda: _new_id("ms"))
    editable: bool = False

    def __post_init__(self) -> None:
        if self.event_type not in ("move", "down", "up", "wheel"):
            raise ValueError(f"Tipo de evento de mouse inválido: {self.event_type}")

        self.timestamp_ms = _require_int(self.timestamp_ms, "timestamp_ms")
        if not (0 <= self.timestamp_ms <= MAX_EVENT_TIME_MS):
            raise ValueError(
                f"timestamp_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {self.timestamp_ms}"
            )

        self.x = _require_int(self.x, "x")
        self.y = _require_int(self.y, "y")
        if not (MIN_COORD <= self.x <= MAX_COORD):
            raise ValueError(f"x fora do intervalo [{MIN_COORD}..{MAX_COORD}]: {self.x}")
        if not (MIN_COORD <= self.y <= MAX_COORD):
            raise ValueError(f"y fora do intervalo [{MIN_COORD}..{MAX_COORD}]: {self.y}")
        self.wheel_delta = _require_int(self.wheel_delta, "wheel_delta")
        if not (MIN_WHEEL_DELTA <= self.wheel_delta <= MAX_WHEEL_DELTA):
            raise ValueError(
                f"wheel_delta fora do intervalo [{MIN_WHEEL_DELTA}..{MAX_WHEEL_DELTA}]: {self.wheel_delta}"
            )

        if self.event_type in ("down", "up"):
            if not isinstance(self.button, str):
                raise ValueError(f"Botão inválido para '{self.event_type}': {self.button!r}")
            btn = self.button.strip().lower()
            if btn not in _VALID_MOUSE_BUTTONS:
                raise ValueError(f"Botão de mouse inválido: {self.button!r}")
            self.button = btn  # type: ignore[assignment]
        else:
            self.button = None

        self.id = str(self.id).strip() if self.id is not None else ""
        if not self.id:
            self.id = _new_id("ms")
        # Regra arquitetural: eventos de mouse nunca são editáveis.
        self.editable = False

    def describe(self) -> str:
        """Descrição curta e legível do evento para exibição na timeline."""
        if self.event_type == "move":
            return translate_model_text("mouse.move", x=self.x, y=self.y)
        if self.event_type == "down":
            btn = (self.button or "?").capitalize()
            return translate_model_text("mouse.down", button=btn, x=self.x, y=self.y)
        if self.event_type == "up":
            btn = (self.button or "?").capitalize()
            return translate_model_text("mouse.up", button=btn, x=self.x, y=self.y)
        if self.wheel_delta == 0:
            return translate_model_text("mouse.scroll_zero")
        direction = translate_model_text(
            "mouse.dir_up" if self.wheel_delta > 0 else "mouse.dir_down"
        )
        return translate_model_text(
            "mouse.scroll_dir", direction=direction, delta=self.wheel_delta
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "event_type": self.event_type,
            "timestamp_ms": self.timestamp_ms,
            "x": self.x,
            "y": self.y,
            "button": self.button,
            "wheel_delta": self.wheel_delta,
            "editable": False,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MouseEvent:
        if not isinstance(data, dict):
            raise ValueError("MouseEvent deve ser um objeto JSON.")
        try:
            raw_wheel = data.get("wheel_delta", 0)
            wheel_delta = _require_int(0 if raw_wheel is None else raw_wheel, "wheel_delta")
            return cls(
                id=str(data.get("id") or _new_id("ms")),
                event_type=data["event_type"],
                timestamp_ms=_require_int(data["timestamp_ms"], "timestamp_ms"),
                x=_require_int(data["x"], "x"),
                y=_require_int(data["y"], "y"),
                button=data.get("button"),
                wheel_delta=wheel_delta,
                editable=False,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"MouseEvent inválido: {exc}") from exc


@dataclass
class HumanizationConfig:
    """Parâmetros opcionais de humanização user-mode (defaults determinísticos)."""

    speed_variance_pct: float = 0.0
    key_duration_jitter_ms: int = 0
    cycle_delay_jitter_ms: int = 0
    smooth_mouse_curves: bool = False
    curve_steps: int = 12

    def __post_init__(self) -> None:
        sv = _require_finite_float(self.speed_variance_pct, "speed_variance_pct")
        self.speed_variance_pct = max(0.0, min(30.0, sv))

        kdj = _require_int(self.key_duration_jitter_ms, "key_duration_jitter_ms")
        self.key_duration_jitter_ms = max(0, min(100, kdj))

        cdj = _require_int(self.cycle_delay_jitter_ms, "cycle_delay_jitter_ms")
        self.cycle_delay_jitter_ms = max(0, min(5000, cdj))

        if not isinstance(self.smooth_mouse_curves, bool):
            raise ValueError(
                f"smooth_mouse_curves inválido: {self.smooth_mouse_curves!r}"
            )
        steps = _require_int(self.curve_steps, "curve_steps")
        self.curve_steps = max(2, min(30, steps))

    @property
    def is_active(self) -> bool:
        return (
            self.speed_variance_pct > 0.0
            or self.key_duration_jitter_ms > 0
            or self.cycle_delay_jitter_ms > 0
            or self.smooth_mouse_curves
        )

    def summary_label(self) -> str:
        if not self.is_active:
            return translate_model_text("humanize.off")
        parts: list[str] = []
        if self.speed_variance_pct > 0.0:
            parts.append(
                translate_model_text("humanize.speed", pct=self.speed_variance_pct)
            )
        if self.key_duration_jitter_ms > 0:
            parts.append(
                translate_model_text(
                    "humanize.key_jitter", ms=self.key_duration_jitter_ms
                )
            )
        if self.cycle_delay_jitter_ms > 0:
            parts.append(
                translate_model_text(
                    "humanize.delay_jitter", ms=self.cycle_delay_jitter_ms
                )
            )
        if self.smooth_mouse_curves:
            parts.append(translate_model_text("humanize.curves"))
        return " • ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "speed_variance_pct": self.speed_variance_pct,
            "key_duration_jitter_ms": self.key_duration_jitter_ms,
            "cycle_delay_jitter_ms": self.cycle_delay_jitter_ms,
            "smooth_mouse_curves": self.smooth_mouse_curves,
            "curve_steps": self.curve_steps,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> HumanizationConfig:
        if not data or not isinstance(data, dict):
            return cls()
        raw_sv = data.get("speed_variance_pct", 0.0)
        raw_kdj = data.get("key_duration_jitter_ms", 0)
        raw_cdj = data.get("cycle_delay_jitter_ms", 0)
        raw_smooth = data.get("smooth_mouse_curves", False)
        if not isinstance(raw_smooth, bool):
            raw_smooth = False
        raw_steps = data.get("curve_steps", 12)
        return cls(
            speed_variance_pct=0.0 if raw_sv is None else raw_sv,
            key_duration_jitter_ms=0 if raw_kdj is None else raw_kdj,
            cycle_delay_jitter_ms=0 if raw_cdj is None else raw_cdj,
            smooth_mouse_curves=raw_smooth,
            curve_steps=12 if raw_steps is None else raw_steps,
        )


@dataclass
class MacroDocument:
    """Documento completo de uma macro gravada pelo Macker."""

    name: str = "Nova Macro"
    version: str = "2.0"
    capture_filters: CaptureFilters = field(default_factory=CaptureFilters)
    keyboard_actions: list[KeyboardAction] = field(default_factory=list)
    mouse_events: list[MouseEvent] = field(default_factory=list)
    playback_repeat: int = 1
    infinite_repeat: bool = False
    playback_speed: float = 1.0
    cycle_delay_ms: int = 0
    playback_activation_mode: ActivationMode = "toggle"
    humanization: HumanizationConfig = field(default_factory=HumanizationConfig)
    tags: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.name = str(self.name or "Nova Macro")
        self.version = str(self.version or "2.0")

        raw_repeat = _require_int(self.playback_repeat, "playback_repeat")
        if raw_repeat > MAX_PLAYBACK_REPEAT:
            raise ValueError(
                f"playback_repeat fora do intervalo [1..{MAX_PLAYBACK_REPEAT}]: {raw_repeat}"
            )
        self.playback_repeat = max(1, raw_repeat)
        self.infinite_repeat = bool(self.infinite_repeat)

        speed = _require_finite_float(self.playback_speed, "playback_speed")
        self.playback_speed = max(0.1, min(10.0, speed))

        delay = _require_int(self.cycle_delay_ms, "cycle_delay_ms")
        if delay > MAX_EVENT_TIME_MS:
            raise ValueError(
                f"cycle_delay_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {delay}"
            )
        self.cycle_delay_ms = max(0, delay)
        if self.playback_activation_mode not in ("toggle", "hold"):
            raise ValueError(
                f"playback_activation_mode inválido: {self.playback_activation_mode!r}"
            )
        dedup_tags: list[str] = []
        seen_tags: set[str] = set()
        for raw_tag in self.tags or []:
            if not isinstance(raw_tag, str):
                continue
            cleaned_tag = raw_tag.strip()
            if not cleaned_tag or cleaned_tag.lower() in seen_tags:
                continue
            seen_tags.add(cleaned_tag.lower())
            dedup_tags.append(cleaned_tag)
        self.tags = dedup_tags

        seen_ids: set[str] = set()
        for action in self.keyboard_actions:
            if not action.id or action.id in seen_ids:
                action.id = _new_id("kb")
                while action.id in seen_ids:
                    action.id = _new_id("kb")
            seen_ids.add(action.id)
        for ev in self.mouse_events:
            if not ev.id or ev.id in seen_ids:
                ev.id = _new_id("ms")
                while ev.id in seen_ids:
                    ev.id = _new_id("ms")
            seen_ids.add(ev.id)

    @property
    def effective_cycles(self) -> int:
        """Retorna 0 para loop infinito ou a quantidade exata de repetições."""
        return 0 if self.infinite_repeat else self.playback_repeat

    @property
    def total_duration_ms(self) -> int:
        max_kb = max((a.end_ms for a in self.keyboard_actions), default=0)
        max_ms = max((e.timestamp_ms for e in self.mouse_events), default=0)
        return max(max_kb, max_ms)

    @property
    def is_empty(self) -> bool:
        return not self.keyboard_actions and not self.mouse_events

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "version": self.version,
            "name": self.name,
            "capture_filters": self.capture_filters.to_dict(),
            "playback_repeat": self.playback_repeat,
            "infinite_repeat": self.infinite_repeat,
            "playback_speed": self.playback_speed,
            "cycle_delay_ms": self.cycle_delay_ms,
            "playback_activation_mode": self.playback_activation_mode,
            "humanization": self.humanization.to_dict(),
            "keyboard_actions": [a.to_dict() for a in self.keyboard_actions],
            "mouse_events": [e.to_dict() for e in self.mouse_events],
        }
        if self.tags:
            payload["tags"] = list(self.tags)
        return payload

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MacroDocument:
        if not isinstance(data, dict):
            raise ValueError("MacroDocument deve ser um objeto JSON.")

        raw_filters = data.get("capture_filters")
        if raw_filters is None:
            capture_filters = CaptureFilters()
        elif isinstance(raw_filters, dict):
            capture_filters = CaptureFilters.from_dict(raw_filters)
        else:
            raise ValueError("capture_filters inválido: esperado objeto JSON ou null.")

        raw_kb = data.get("keyboard_actions")
        if raw_kb is None:
            kb_list: list[Any] = []
        elif isinstance(raw_kb, list):
            kb_list = raw_kb
        else:
            raise ValueError("keyboard_actions inválido: esperado lista JSON ou null.")

        raw_ms = data.get("mouse_events")
        if raw_ms is None:
            ms_list: list[Any] = []
        elif isinstance(raw_ms, list):
            ms_list = raw_ms
        else:
            raise ValueError("mouse_events inválido: esperado lista JSON ou null.")

        raw_repeat_val = data.get("playback_repeat", 1)
        raw_repeat = _require_int(
            1 if raw_repeat_val is None else raw_repeat_val, "playback_repeat"
        )
        has_infinite = "infinite_repeat" in data and data["infinite_repeat"] is not None
        infinite_repeat = (
            bool(data["infinite_repeat"]) if has_infinite else (raw_repeat == 0)
        )

        raw_speed = data.get("playback_speed", 1.0)
        speed = _require_finite_float(1.0 if raw_speed is None else raw_speed, "playback_speed")

        raw_delay = data.get("cycle_delay_ms", 0)
        delay = _require_int(0 if raw_delay is None else raw_delay, "cycle_delay_ms")

        raw_act = str(data.get("playback_activation_mode") or "toggle").strip().lower()
        act_mode: ActivationMode = "hold" if raw_act == "hold" else "toggle"
        raw_hum = data.get("humanization")
        humanization = (
            HumanizationConfig.from_dict(raw_hum)
            if isinstance(raw_hum, dict)
            else HumanizationConfig()
        )
        raw_tags = data.get("tags")
        tags = (
            [t for t in raw_tags if isinstance(t, str)]
            if isinstance(raw_tags, list)
            else []
        )

        return cls(
            version=str(data.get("version") or "2.0"),
            name=str(data.get("name") or "Macro Sem Nome"),
            capture_filters=capture_filters,
            playback_repeat=1 if raw_repeat <= 0 else raw_repeat,
            infinite_repeat=infinite_repeat,
            playback_speed=speed,
            cycle_delay_ms=delay,
            playback_activation_mode=act_mode,
            humanization=humanization,
            tags=tags,
            keyboard_actions=[KeyboardAction.from_dict(item) for item in kb_list],
            mouse_events=[MouseEvent.from_dict(item) for item in ms_list],
        )
