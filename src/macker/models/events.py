"""Modelos de eventos e documento de macro (.macker.json)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import uuid4

from .custom_theme import validate_hex_color
from macker.models.language import translate_model_text

MouseEventType = Literal["move", "down", "up", "wheel"]
MouseButton = Literal["left", "middle", "right", "x1", "x2"]
ActivationMode = Literal["toggle", "hold"]
CoordMode = Literal["absolute", "window_relative"]
VALID_COORD_MODES: tuple[CoordMode, ...] = ("absolute", "window_relative")
PixelMatchMode = Literal["equal", "not_equal"]
VALID_PIXEL_MATCH_MODES: tuple[PixelMatchMode, ...] = ("equal", "not_equal")
PixelTimeoutAction = Literal["stop", "continue", "skip"]
VALID_PIXEL_TIMEOUT_ACTIONS: tuple[PixelTimeoutAction, ...] = ("stop", "continue", "skip")
_VALID_MOUSE_BUTTONS: frozenset[str] = frozenset({"left", "middle", "right", "x1", "x2"})
_HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")

MAX_EVENT_TIME_MS = 86_400_000
MAX_PLAYBACK_REPEAT = 10_000_000
MAX_CALL_REPEAT = 10_000
MAX_TEXT_ACTION_CHARS = 10_000
MAX_PLAYLIST_STEPS = 500
MAX_SUB_LOOP_REPEATS = 1_000
MAX_NOTES_LENGTH = 8_000
MAX_MARKER_LABEL_LENGTH = 80
MIN_COORD = -32_768
MAX_COORD = 32_767
MIN_WHEEL_DELTA = -32_768
MAX_WHEEL_DELTA = 32_767


def rgb_to_hex(r: int, g: int, b: int) -> str:
    """Converte RGB (0..255 inteiros estritos) para '#RRGGBB' em maiúsculas."""
    for name, channel in (("r", r), ("g", g), ("b", b)):
        if isinstance(channel, bool) or not isinstance(channel, int):
            raise ValueError(f"Canal {name} deve ser inteiro [0..255]: {channel!r}")
        if not (0 <= channel <= 255):
            raise ValueError(f"Canal {name} fora do intervalo [0..255]: {channel}")
    return f"#{r:02X}{g:02X}{b:02X}"


def hex_to_rgb(color_hex: str) -> tuple[int, int, int]:
    """Converte '#RRGGBB' ou 'RRGGBB' para tupla (r, g, b)."""
    if not isinstance(color_hex, str):
        raise ValueError(f"Cor hexadecimal inválida: {color_hex!r}")
    match = _HEX_COLOR_RE.fullmatch(color_hex.strip())
    if match is None:
        raise ValueError(f"Cor hexadecimal inválida (esperado #RRGGBB): {color_hex!r}")
    hex_digits = match.group(1)
    return (
        int(hex_digits[0:2], 16),
        int(hex_digits[2:4], 16),
        int(hex_digits[4:6], 16),
    )


def _is_unc_path(raw: str) -> bool:
    """Retorna True para caminhos UNC (\\\\, // ou \\\\?\\UNC\\ case-insensitive)."""
    cleaned = raw.strip()
    if not cleaned:
        return False
    if cleaned.startswith("\\\\") or cleaned.startswith("//"):
        return True
    normalized = cleaned.replace("/", "\\").lower()
    return normalized.startswith("\\\\?\\unc\\")


def _validate_macro_path(value: Any, field_name: str = "macro_path") -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} deve ser uma string.")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} não pode ser vazio.")
    if _is_unc_path(cleaned):
        raise ValueError(f"{field_name} não pode usar caminho UNC: {cleaned!r}")
    return cleaned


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
    coord_mode: CoordMode = "absolute"
    rel_x: int | None = None
    rel_y: int | None = None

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
        if self.coord_mode not in VALID_COORD_MODES:
            raise ValueError(f"coord_mode inválido: {self.coord_mode!r}")
        if self.rel_x is not None:
            self.rel_x = _require_int(self.rel_x, "rel_x")
            if not (MIN_COORD <= self.rel_x <= MAX_COORD):
                raise ValueError(
                    f"rel_x fora do intervalo [{MIN_COORD}..{MAX_COORD}]: {self.rel_x}"
                )
        if self.rel_y is not None:
            self.rel_y = _require_int(self.rel_y, "rel_y")
            if not (MIN_COORD <= self.rel_y <= MAX_COORD):
                raise ValueError(
                    f"rel_y fora do intervalo [{MIN_COORD}..{MAX_COORD}]: {self.rel_y}"
                )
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
        payload: dict[str, Any] = {
            "id": self.id,
            "event_type": self.event_type,
            "timestamp_ms": self.timestamp_ms,
            "x": self.x,
            "y": self.y,
            "button": self.button,
            "wheel_delta": self.wheel_delta,
            "editable": False,
        }
        if self.coord_mode != "absolute" or self.rel_x is not None or self.rel_y is not None:
            payload["coord_mode"] = self.coord_mode
            if self.rel_x is not None:
                payload["rel_x"] = self.rel_x
            if self.rel_y is not None:
                payload["rel_y"] = self.rel_y
        return payload

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MouseEvent:
        if not isinstance(data, dict):
            raise ValueError("MouseEvent deve ser um objeto JSON.")
        try:
            raw_wheel = data.get("wheel_delta", 0)
            wheel_delta = _require_int(0 if raw_wheel is None else raw_wheel, "wheel_delta")
            raw_coord_mode = data.get("coord_mode")
            coord_mode: Any = "absolute" if raw_coord_mode is None else raw_coord_mode
            raw_rel_x = data.get("rel_x")
            rel_x = None if raw_rel_x is None else _require_int(raw_rel_x, "rel_x")
            raw_rel_y = data.get("rel_y")
            rel_y = None if raw_rel_y is None else _require_int(raw_rel_y, "rel_y")
            return cls(
                id=str(data.get("id") or _new_id("ms")),
                event_type=data["event_type"],
                timestamp_ms=_require_int(data["timestamp_ms"], "timestamp_ms"),
                x=_require_int(data["x"], "x"),
                y=_require_int(data["y"], "y"),
                button=data.get("button"),
                wheel_delta=wheel_delta,
                editable=False,
                coord_mode=coord_mode,
                rel_x=rel_x,
                rel_y=rel_y,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"MouseEvent inválido: {exc}") from exc


@dataclass
class PixelCondition:
    """Condição de comparação de cor RGB de um pixel na tela ou relativo à janela."""

    x: int
    y: int
    color_hex: str
    tolerance: int = 0
    match_mode: PixelMatchMode = "equal"
    coord_mode: CoordMode = "absolute"
    rel_x: int | None = None
    rel_y: int | None = None

    def __post_init__(self) -> None:
        self.x = _require_int(self.x, "x")
        self.y = _require_int(self.y, "y")
        if not (MIN_COORD <= self.x <= MAX_COORD):
            raise ValueError(f"x fora do intervalo [{MIN_COORD}..{MAX_COORD}]: {self.x}")
        if not (MIN_COORD <= self.y <= MAX_COORD):
            raise ValueError(f"y fora do intervalo [{MIN_COORD}..{MAX_COORD}]: {self.y}")

        r, g, b = hex_to_rgb(self.color_hex)
        self.color_hex = rgb_to_hex(r, g, b)

        tol = _require_int(self.tolerance, "tolerance")
        self.tolerance = max(0, min(255, tol))

        if self.match_mode not in VALID_PIXEL_MATCH_MODES:
            raise ValueError(f"match_mode inválido: {self.match_mode!r}")
        if self.coord_mode not in VALID_COORD_MODES:
            raise ValueError(f"coord_mode inválido: {self.coord_mode!r}")

        if self.rel_x is not None:
            self.rel_x = _require_int(self.rel_x, "rel_x")
            if not (MIN_COORD <= self.rel_x <= MAX_COORD):
                raise ValueError(
                    f"rel_x fora do intervalo [{MIN_COORD}..{MAX_COORD}]: {self.rel_x}"
                )
        if self.rel_y is not None:
            self.rel_y = _require_int(self.rel_y, "rel_y")
            if not (MIN_COORD <= self.rel_y <= MAX_COORD):
                raise ValueError(
                    f"rel_y fora do intervalo [{MIN_COORD}..{MAX_COORD}]: {self.rel_y}"
                )

    def to_dict(self) -> dict[str, Any]:
        return {
            "x": self.x,
            "y": self.y,
            "color_hex": self.color_hex,
            "tolerance": self.tolerance,
            "match_mode": self.match_mode,
            "coord_mode": self.coord_mode,
            "rel_x": self.rel_x,
            "rel_y": self.rel_y,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PixelCondition:
        if not isinstance(data, dict):
            raise ValueError("PixelCondition deve ser um objeto JSON.")
        try:
            raw_tol = data.get("tolerance", 0)
            tolerance = _require_int(0 if raw_tol is None else raw_tol, "tolerance")
            raw_match = data.get("match_mode")
            match_mode: Any = "equal" if raw_match is None else raw_match
            raw_coord = data.get("coord_mode")
            coord_mode: Any = "absolute" if raw_coord is None else raw_coord
            raw_rel_x = data.get("rel_x")
            rel_x = None if raw_rel_x is None else _require_int(raw_rel_x, "rel_x")
            raw_rel_y = data.get("rel_y")
            rel_y = None if raw_rel_y is None else _require_int(raw_rel_y, "rel_y")
            return cls(
                x=_require_int(data["x"], "x"),
                y=_require_int(data["y"], "y"),
                color_hex=data["color_hex"],
                tolerance=tolerance,
                match_mode=match_mode,
                coord_mode=coord_mode,
                rel_x=rel_x,
                rel_y=rel_y,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"PixelCondition inválida: {exc}") from exc


@dataclass
class PixelWaitAction:
    """Ação condicional que aguarda um pixel satisfazer uma condição RGB."""

    condition: PixelCondition
    timestamp_ms: int
    timeout_ms: int = 5000
    poll_interval_ms: int = 50
    on_timeout: PixelTimeoutAction = "stop"
    id: str = field(default_factory=lambda: _new_id("px"))

    def __post_init__(self) -> None:
        if not isinstance(self.condition, PixelCondition):
            raise ValueError("condition deve ser uma instância de PixelCondition.")
        self.timestamp_ms = _require_int(self.timestamp_ms, "timestamp_ms")
        if not (0 <= self.timestamp_ms <= MAX_EVENT_TIME_MS):
            raise ValueError(
                f"timestamp_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {self.timestamp_ms}"
            )
        self.timeout_ms = _require_int(self.timeout_ms, "timeout_ms")
        if not (0 <= self.timeout_ms <= MAX_EVENT_TIME_MS):
            raise ValueError(
                f"timeout_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {self.timeout_ms}"
            )
        self.poll_interval_ms = _require_int(self.poll_interval_ms, "poll_interval_ms")
        if not (10 <= self.poll_interval_ms <= 5000):
            raise ValueError(
                f"poll_interval_ms fora do intervalo [10..5000]: {self.poll_interval_ms}"
            )
        if self.on_timeout not in VALID_PIXEL_TIMEOUT_ACTIONS:
            raise ValueError(f"on_timeout inválido: {self.on_timeout!r}")
        self.id = str(self.id).strip() if self.id is not None else ""
        if not self.id:
            self.id = _new_id("px")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "condition": self.condition.to_dict(),
            "timestamp_ms": self.timestamp_ms,
            "timeout_ms": self.timeout_ms,
            "poll_interval_ms": self.poll_interval_ms,
            "on_timeout": self.on_timeout,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PixelWaitAction:
        if not isinstance(data, dict):
            raise ValueError("PixelWaitAction deve ser um objeto JSON.")
        try:
            condition = PixelCondition.from_dict(data["condition"])
            raw_timeout = data.get("timeout_ms", 5000)
            timeout_ms = _require_int(
                5000 if raw_timeout is None else raw_timeout, "timeout_ms"
            )
            raw_poll = data.get("poll_interval_ms", 50)
            poll_interval_ms = _require_int(
                50 if raw_poll is None else raw_poll, "poll_interval_ms"
            )
            raw_on_timeout = data.get("on_timeout")
            on_timeout: Any = "stop" if raw_on_timeout is None else raw_on_timeout
            return cls(
                id=str(data.get("id") or _new_id("px")),
                condition=condition,
                timestamp_ms=_require_int(data["timestamp_ms"], "timestamp_ms"),
                timeout_ms=timeout_ms,
                poll_interval_ms=poll_interval_ms,
                on_timeout=on_timeout,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"PixelWaitAction inválida: {exc}") from exc


@dataclass
class CallMacroAction:
    """Ação que encadeia a execução de outra macro dentro da timeline."""

    macro_path: str
    timestamp_ms: int
    repeat: int = 1
    speed: float = 1.0
    id: str = field(default_factory=lambda: _new_id("cm"))

    def __post_init__(self) -> None:
        self.macro_path = _validate_macro_path(self.macro_path, "macro_path")
        self.timestamp_ms = _require_int(self.timestamp_ms, "timestamp_ms")
        if not (0 <= self.timestamp_ms <= MAX_EVENT_TIME_MS):
            raise ValueError(
                f"timestamp_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {self.timestamp_ms}"
            )
        self.repeat = _require_int(self.repeat, "repeat")
        if not (1 <= self.repeat <= MAX_CALL_REPEAT):
            raise ValueError(
                f"repeat fora do intervalo [1..{MAX_CALL_REPEAT}]: {self.repeat}"
            )
        self.speed = _require_finite_float(self.speed, "speed")
        if not (0.1 <= self.speed <= 10.0):
            raise ValueError(f"speed fora do intervalo [0.1..10.0]: {self.speed}")
        self.id = str(self.id).strip() if self.id is not None else ""
        if not self.id:
            self.id = _new_id("cm")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "macro_path": self.macro_path,
            "timestamp_ms": self.timestamp_ms,
            "repeat": self.repeat,
            "speed": self.speed,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CallMacroAction:
        if not isinstance(data, dict):
            raise ValueError("CallMacroAction deve ser um objeto JSON.")
        try:
            raw_repeat = data.get("repeat", 1)
            repeat = _require_int(1 if raw_repeat is None else raw_repeat, "repeat")
            raw_speed = data.get("speed", 1.0)
            speed = _require_finite_float(1.0 if raw_speed is None else raw_speed, "speed")
            return cls(
                id=str(data.get("id") or _new_id("cm")),
                macro_path=data["macro_path"],
                timestamp_ms=_require_int(data["timestamp_ms"], "timestamp_ms"),
                repeat=repeat,
                speed=speed,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"CallMacroAction inválida: {exc}") from exc


@dataclass
class PlaylistStep:
    """Etapa individual de uma playlist sequencial de macros."""

    macro_path: str
    repeat: int = 1
    delay_after_ms: int = 0
    speed: float = 1.0
    enabled: bool = True
    id: str = field(default_factory=lambda: _new_id("ps"))

    def __post_init__(self) -> None:
        self.macro_path = _validate_macro_path(self.macro_path, "macro_path")
        self.repeat = _require_int(self.repeat, "repeat")
        if not (1 <= self.repeat <= MAX_CALL_REPEAT):
            raise ValueError(
                f"repeat fora do intervalo [1..{MAX_CALL_REPEAT}]: {self.repeat}"
            )
        self.delay_after_ms = _require_int(self.delay_after_ms, "delay_after_ms")
        if not (0 <= self.delay_after_ms <= MAX_EVENT_TIME_MS):
            raise ValueError(
                f"delay_after_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {self.delay_after_ms}"
            )
        self.speed = _require_finite_float(self.speed, "speed")
        if not (0.1 <= self.speed <= 10.0):
            raise ValueError(f"speed fora do intervalo [0.1..10.0]: {self.speed}")
        self.enabled = bool(self.enabled)
        self.id = str(self.id).strip() if self.id is not None else ""
        if not self.id:
            self.id = _new_id("ps")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "macro_path": self.macro_path,
            "repeat": self.repeat,
            "delay_after_ms": self.delay_after_ms,
            "speed": self.speed,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlaylistStep:
        if not isinstance(data, dict):
            raise ValueError("PlaylistStep deve ser um objeto JSON.")
        try:
            raw_repeat = data.get("repeat", 1)
            repeat = _require_int(1 if raw_repeat is None else raw_repeat, "repeat")
            raw_delay = data.get("delay_after_ms", 0)
            delay_after_ms = _require_int(
                0 if raw_delay is None else raw_delay, "delay_after_ms"
            )
            raw_speed = data.get("speed", 1.0)
            speed = _require_finite_float(1.0 if raw_speed is None else raw_speed, "speed")
            raw_enabled = data.get("enabled", True)
            enabled = True if raw_enabled is None else bool(raw_enabled)
            return cls(
                id=str(data.get("id") or _new_id("ps")),
                macro_path=data["macro_path"],
                repeat=repeat,
                delay_after_ms=delay_after_ms,
                speed=speed,
                enabled=enabled,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"PlaylistStep inválido: {exc}") from exc


@dataclass
class MacroPlaylist:
    """Lista ordenada de macros para execução sequencial ou em loop."""

    name: str
    version: str = "1.0"
    steps: list[PlaylistStep] = field(default_factory=list)
    loop: bool = False
    stop_on_error: bool = True

    def __post_init__(self) -> None:
        self.name = str(self.name or "").strip() or "Nova Playlist"
        self.version = str(self.version or "1.0")
        if not isinstance(self.steps, list):
            raise ValueError("steps deve ser uma lista de PlaylistStep.")
        if len(self.steps) > MAX_PLAYLIST_STEPS:
            raise ValueError(
                f"steps excede o limite máximo de {MAX_PLAYLIST_STEPS} itens: {len(self.steps)}"
            )
        seen_ids: set[str] = set()
        for step in self.steps:
            if not isinstance(step, PlaylistStep):
                raise ValueError(f"Item inválido em steps: {step!r}")
            if not step.id or step.id in seen_ids:
                step.id = _new_id("ps")
                while step.id in seen_ids:
                    step.id = _new_id("ps")
            seen_ids.add(step.id)
        self.loop = bool(self.loop)
        self.stop_on_error = bool(self.stop_on_error)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "name": self.name,
            "loop": self.loop,
            "stop_on_error": self.stop_on_error,
            "steps": [s.to_dict() for s in self.steps],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MacroPlaylist:
        if not isinstance(data, dict):
            raise ValueError("MacroPlaylist deve ser um objeto JSON.")
        raw_steps = data.get("steps")
        if raw_steps is None:
            steps_list: list[Any] = []
        elif isinstance(raw_steps, list):
            steps_list = raw_steps
        else:
            raise ValueError("steps inválido: esperado lista JSON ou null.")
        raw_stop_on_error = data.get("stop_on_error", True)
        return cls(
            name=str(data.get("name") or "Nova Playlist"),
            version=str(data.get("version") or "1.0"),
            steps=[PlaylistStep.from_dict(item) for item in steps_list],
            loop=bool(data.get("loop", False)),
            stop_on_error=True if raw_stop_on_error is None else bool(raw_stop_on_error),
        )


@dataclass
class TextAction:
    """Ação de digitação direta de texto Unicode via KEYEVENTF_UNICODE."""

    text: str
    timestamp_ms: int
    char_delay_ms: int = 15
    char_jitter_ms: int = 0
    press_enter_after: bool = False
    id: str = field(default_factory=lambda: _new_id("tx"))

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise ValueError(f"text deve ser uma string: {self.text!r}")
        if len(self.text) > MAX_TEXT_ACTION_CHARS:
            raise ValueError(
                f"text excede o limite máximo de {MAX_TEXT_ACTION_CHARS} caracteres."
            )
        self.timestamp_ms = _require_int(self.timestamp_ms, "timestamp_ms")
        if not (0 <= self.timestamp_ms <= MAX_EVENT_TIME_MS):
            raise ValueError(
                f"timestamp_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {self.timestamp_ms}"
            )
        self.char_delay_ms = _require_int(self.char_delay_ms, "char_delay_ms")
        if not (0 <= self.char_delay_ms <= 5000):
            raise ValueError(
                f"char_delay_ms fora do intervalo [0..5000]: {self.char_delay_ms}"
            )
        self.char_jitter_ms = _require_int(self.char_jitter_ms, "char_jitter_ms")
        if not (0 <= self.char_jitter_ms <= 1000):
            raise ValueError(
                f"char_jitter_ms fora do intervalo [0..1000]: {self.char_jitter_ms}"
            )
        self.press_enter_after = bool(self.press_enter_after)
        self.id = str(self.id).strip() if self.id is not None else ""
        if not self.id:
            self.id = _new_id("tx")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "timestamp_ms": self.timestamp_ms,
            "char_delay_ms": self.char_delay_ms,
            "char_jitter_ms": self.char_jitter_ms,
            "press_enter_after": self.press_enter_after,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TextAction:
        if not isinstance(data, dict):
            raise ValueError("TextAction deve ser um objeto JSON.")
        try:
            raw_delay = data.get("char_delay_ms", 15)
            char_delay_ms = _require_int(
                15 if raw_delay is None else raw_delay, "char_delay_ms"
            )
            raw_jitter = data.get("char_jitter_ms", 0)
            char_jitter_ms = _require_int(
                0 if raw_jitter is None else raw_jitter, "char_jitter_ms"
            )
            return cls(
                id=str(data.get("id") or _new_id("tx")),
                text=data["text"],
                timestamp_ms=_require_int(data["timestamp_ms"], "timestamp_ms"),
                char_delay_ms=char_delay_ms,
                char_jitter_ms=char_jitter_ms,
                press_enter_after=bool(data.get("press_enter_after", False)),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"TextAction inválida: {exc}") from exc


@dataclass
class HumanizationConfig:
    """Parâmetros opcionais de humanização user-mode (defaults determinísticos)."""

    speed_variance_pct: float = 0.0
    key_duration_jitter_ms: int = 0
    cycle_delay_jitter_ms: int = 0
    smooth_mouse_curves: bool = False
    curve_steps: int = 12
    mouse_position_jitter_px: int = 0
    action_pause_min_ms: int = 0
    action_pause_max_ms: int = 0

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

        mpj = _require_int(self.mouse_position_jitter_px, "mouse_position_jitter_px")
        self.mouse_position_jitter_px = max(0, min(50, mpj))

        ap_min = _require_int(self.action_pause_min_ms, "action_pause_min_ms")
        self.action_pause_min_ms = max(0, min(5000, ap_min))

        ap_max = _require_int(self.action_pause_max_ms, "action_pause_max_ms")
        self.action_pause_max_ms = max(0, min(5000, ap_max))
        if self.action_pause_max_ms < self.action_pause_min_ms:
            self.action_pause_max_ms = self.action_pause_min_ms

    @property
    def is_active(self) -> bool:
        return (
            self.speed_variance_pct > 0.0
            or self.key_duration_jitter_ms > 0
            or self.cycle_delay_jitter_ms > 0
            or self.smooth_mouse_curves
            or self.mouse_position_jitter_px > 0
            or self.action_pause_max_ms > 0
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
        if self.mouse_position_jitter_px > 0:
            parts.append(
                translate_model_text(
                    "humanize.pos_jitter", px=self.mouse_position_jitter_px
                )
            )
        if self.action_pause_max_ms > 0:
            parts.append(
                translate_model_text(
                    "humanize.action_pause",
                    min_ms=self.action_pause_min_ms,
                    max_ms=self.action_pause_max_ms,
                )
            )
        return " • ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "speed_variance_pct": self.speed_variance_pct,
            "key_duration_jitter_ms": self.key_duration_jitter_ms,
            "cycle_delay_jitter_ms": self.cycle_delay_jitter_ms,
            "smooth_mouse_curves": self.smooth_mouse_curves,
            "curve_steps": self.curve_steps,
            "mouse_position_jitter_px": self.mouse_position_jitter_px,
            "action_pause_min_ms": self.action_pause_min_ms,
            "action_pause_max_ms": self.action_pause_max_ms,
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
        raw_mpj = data.get("mouse_position_jitter_px", 0)
        raw_ap_min = data.get("action_pause_min_ms", 0)
        raw_ap_max = data.get("action_pause_max_ms", 0)
        return cls(
            speed_variance_pct=0.0 if raw_sv is None else raw_sv,
            key_duration_jitter_ms=0 if raw_kdj is None else raw_kdj,
            cycle_delay_jitter_ms=0 if raw_cdj is None else raw_cdj,
            smooth_mouse_curves=raw_smooth,
            curve_steps=12 if raw_steps is None else raw_steps,
            mouse_position_jitter_px=0 if raw_mpj is None else raw_mpj,
            action_pause_min_ms=0 if raw_ap_min is None else raw_ap_min,
            action_pause_max_ms=0 if raw_ap_max is None else raw_ap_max,
        )


@dataclass
class TimelineMarker:
    """Marcador nomeado posicionado na régua da timeline."""

    time_ms: int
    label: str
    color: str = "#3B82F6"
    id: str = field(default_factory=lambda: _new_id("mk"))

    def __post_init__(self) -> None:
        self.time_ms = _require_int(self.time_ms, "time_ms")
        if not (0 <= self.time_ms <= MAX_EVENT_TIME_MS):
            raise ValueError(
                f"time_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {self.time_ms}"
            )
        if not isinstance(self.label, str):
            raise ValueError(f"label deve ser uma string: {self.label!r}")
        cleaned_label = self.label.strip()
        if not cleaned_label:
            raise ValueError("label não pode ser vazio.")
        if len(cleaned_label) > MAX_MARKER_LABEL_LENGTH:
            raise ValueError(
                f"label excede o limite de {MAX_MARKER_LABEL_LENGTH} caracteres."
            )
        self.label = cleaned_label
        self.color = validate_hex_color(self.color)
        self.id = str(self.id).strip() if self.id is not None else ""
        if not self.id:
            self.id = _new_id("mk")

    def clone(self, *, new_id: bool = False) -> TimelineMarker:
        return TimelineMarker(
            time_ms=self.time_ms,
            label=self.label,
            color=self.color,
            id=_new_id("mk") if new_id else self.id,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "time_ms": self.time_ms,
            "label": self.label,
            "color": self.color,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TimelineMarker:
        if not isinstance(data, dict):
            raise ValueError("TimelineMarker deve ser um objeto JSON.")
        try:
            time_ms = _require_int(data["time_ms"], "time_ms")
            raw_label = data["label"]
            if not isinstance(raw_label, str):
                raise ValueError(f"label inválido: {raw_label!r}")
            raw_color = data.get("color")
            color = "#3B82F6" if raw_color is None else raw_color
            return cls(
                id=str(data.get("id") or _new_id("mk")),
                time_ms=time_ms,
                label=raw_label,
                color=color,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"TimelineMarker inválido: {exc}") from exc


@dataclass
class WaitAction:
    """Pausa explícita e editável posicionada na timeline."""

    start_ms: int
    duration_ms: int
    jitter_ms: int = 0
    label: str = ""
    id: str = field(default_factory=lambda: _new_id("wt"))
    editable: bool = True

    def __post_init__(self) -> None:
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
        self.jitter_ms = _require_int(self.jitter_ms, "jitter_ms")
        if not (0 <= self.jitter_ms <= 60_000):
            raise ValueError(
                f"jitter_ms fora do intervalo [0..60000]: {self.jitter_ms}"
            )
        if not isinstance(self.label, str):
            raise ValueError(f"label deve ser uma string: {self.label!r}")
        cleaned_label = self.label.strip()
        if len(cleaned_label) > MAX_MARKER_LABEL_LENGTH:
            raise ValueError(
                f"label excede o limite de {MAX_MARKER_LABEL_LENGTH} caracteres."
            )
        self.label = cleaned_label
        self.id = str(self.id).strip() if self.id is not None else ""
        if not self.id:
            self.id = _new_id("wt")
        self.editable = True

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms

    def clone(self, *, new_id: bool = False) -> WaitAction:
        return WaitAction(
            start_ms=self.start_ms,
            duration_ms=self.duration_ms,
            jitter_ms=self.jitter_ms,
            label=self.label,
            id=_new_id("wt") if new_id else self.id,
            editable=True,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "start_ms": self.start_ms,
            "duration_ms": self.duration_ms,
            "jitter_ms": self.jitter_ms,
            "label": self.label,
            "editable": True,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WaitAction:
        if not isinstance(data, dict):
            raise ValueError("WaitAction deve ser um objeto JSON.")
        try:
            start_ms = _require_int(data["start_ms"], "start_ms")
            duration_ms = _require_int(data["duration_ms"], "duration_ms")
            raw_jitter = data.get("jitter_ms", 0)
            jitter_ms = _require_int(
                0 if raw_jitter is None else raw_jitter, "jitter_ms"
            )
            raw_label = data.get("label")
            if raw_label is None:
                label = ""
            elif isinstance(raw_label, str):
                label = raw_label
            else:
                raise ValueError(f"label inválido: {raw_label!r}")
            return cls(
                id=str(data.get("id") or _new_id("wt")),
                start_ms=start_ms,
                duration_ms=duration_ms,
                jitter_ms=jitter_ms,
                label=label,
                editable=True,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"WaitAction inválida: {exc}") from exc


@dataclass
class SubLoopBlock:
    """Bloco visual de repetição local para um intervalo [start_ms, end_ms)."""

    start_ms: int
    end_ms: int
    repeats: int = 2
    label: str = ""
    id: str = field(default_factory=lambda: _new_id("sl"))

    def __post_init__(self) -> None:
        self.start_ms = _require_int(self.start_ms, "start_ms")
        self.end_ms = _require_int(self.end_ms, "end_ms")
        if not (0 <= self.start_ms < self.end_ms <= MAX_EVENT_TIME_MS):
            raise ValueError(
                f"Intervalo inválido (esperado 0 <= start_ms < end_ms <= {MAX_EVENT_TIME_MS}): "
                f"start_ms={self.start_ms}, end_ms={self.end_ms}"
            )
        self.repeats = _require_int(self.repeats, "repeats")
        if not (1 <= self.repeats <= MAX_SUB_LOOP_REPEATS):
            raise ValueError(
                f"repeats fora do intervalo [1..{MAX_SUB_LOOP_REPEATS}]: {self.repeats}"
            )
        if not isinstance(self.label, str):
            raise ValueError(f"label deve ser uma string: {self.label!r}")
        cleaned_label = self.label.strip()
        if len(cleaned_label) > MAX_MARKER_LABEL_LENGTH:
            raise ValueError(
                f"label excede o limite de {MAX_MARKER_LABEL_LENGTH} caracteres."
            )
        self.label = cleaned_label
        self.id = str(self.id).strip() if self.id is not None else ""
        if not self.id:
            self.id = _new_id("sl")

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms

    def clone(self, *, new_id: bool = False) -> SubLoopBlock:
        return SubLoopBlock(
            start_ms=self.start_ms,
            end_ms=self.end_ms,
            repeats=self.repeats,
            label=self.label,
            id=_new_id("sl") if new_id else self.id,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "repeats": self.repeats,
            "label": self.label,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SubLoopBlock:
        if not isinstance(data, dict):
            raise ValueError("SubLoopBlock deve ser um objeto JSON.")
        try:
            start_ms = _require_int(data["start_ms"], "start_ms")
            end_ms = _require_int(data["end_ms"], "end_ms")
            raw_repeats = data.get("repeats", 2)
            repeats = _require_int(
                2 if raw_repeats is None else raw_repeats, "repeats"
            )
            raw_label = data.get("label")
            if raw_label is None:
                label = ""
            elif isinstance(raw_label, str):
                label = raw_label
            else:
                raise ValueError(f"label inválido: {raw_label!r}")
            return cls(
                id=str(data.get("id") or _new_id("sl")),
                start_ms=start_ms,
                end_ms=end_ms,
                repeats=repeats,
                label=label,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"SubLoopBlock inválido: {exc}") from exc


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
    text_actions: list[TextAction] = field(default_factory=list)
    pixel_wait_actions: list[PixelWaitAction] = field(default_factory=list)
    call_macro_actions: list[CallMacroAction] = field(default_factory=list)
    markers: list[TimelineMarker] = field(default_factory=list)
    notes: str = ""
    locked: bool = False
    sub_loops: list[SubLoopBlock] = field(default_factory=list)
    wait_actions: list[WaitAction] = field(default_factory=list)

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
        if not isinstance(self.notes, str):
            raise ValueError(f"notes deve ser uma string: {type(self.notes).__name__}")
        if len(self.notes) > MAX_NOTES_LENGTH:
            raise ValueError(
                f"notes excede o limite de {MAX_NOTES_LENGTH} caracteres."
            )
        if not isinstance(self.locked, bool):
            raise ValueError(f"locked deve ser um booleano: {self.locked!r}")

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
        for tx in self.text_actions:
            if not tx.id or tx.id in seen_ids:
                tx.id = _new_id("tx")
                while tx.id in seen_ids:
                    tx.id = _new_id("tx")
            seen_ids.add(tx.id)
        for px in self.pixel_wait_actions:
            if not px.id or px.id in seen_ids:
                px.id = _new_id("px")
                while px.id in seen_ids:
                    px.id = _new_id("px")
            seen_ids.add(px.id)
        for cm in self.call_macro_actions:
            if not cm.id or cm.id in seen_ids:
                cm.id = _new_id("cm")
                while cm.id in seen_ids:
                    cm.id = _new_id("cm")
            seen_ids.add(cm.id)
        for mk in self.markers:
            if not mk.id or mk.id in seen_ids:
                mk.id = _new_id("mk")
                while mk.id in seen_ids:
                    mk.id = _new_id("mk")
            seen_ids.add(mk.id)
        for wt in self.wait_actions:
            if not wt.id or wt.id in seen_ids:
                wt.id = _new_id("wt")
                while wt.id in seen_ids:
                    wt.id = _new_id("wt")
            seen_ids.add(wt.id)
        for sl in self.sub_loops:
            if not sl.id or sl.id in seen_ids:
                sl.id = _new_id("sl")
                while sl.id in seen_ids:
                    sl.id = _new_id("sl")
            seen_ids.add(sl.id)

        self.markers.sort(key=lambda m: m.time_ms)
        self.wait_actions.sort(key=lambda w: w.start_ms)
        self.sub_loops.sort(key=lambda s: (s.start_ms, s.end_ms))

    @property
    def effective_cycles(self) -> int:
        """Retorna 0 para loop infinito ou a quantidade exata de repetições."""
        return 0 if self.infinite_repeat else self.playback_repeat

    @property
    def total_duration_ms(self) -> int:
        max_kb = max((a.end_ms for a in self.keyboard_actions), default=0)
        max_ms = max((e.timestamp_ms for e in self.mouse_events), default=0)
        max_tx = max(
            (t.timestamp_ms + len(t.text) * t.char_delay_ms for t in self.text_actions),
            default=0,
        )
        max_px = max((p.timestamp_ms for p in self.pixel_wait_actions), default=0)
        max_cm = max((c.timestamp_ms for c in self.call_macro_actions), default=0)
        max_wt = max((w.end_ms for w in self.wait_actions), default=0)
        max_sl = max((s.end_ms for s in self.sub_loops), default=0)
        max_mk = max((m.time_ms for m in self.markers), default=0)
        return max(max_kb, max_ms, max_tx, max_px, max_cm, max_wt, max_sl, max_mk)

    @property
    def is_empty(self) -> bool:
        return (
            not self.keyboard_actions
            and not self.mouse_events
            and not self.text_actions
            and not self.pixel_wait_actions
            and not self.call_macro_actions
            and not self.wait_actions
        )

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
        if self.text_actions:
            payload["text_actions"] = [t.to_dict() for t in self.text_actions]
        if self.pixel_wait_actions:
            payload["pixel_wait_actions"] = [p.to_dict() for p in self.pixel_wait_actions]
        if self.call_macro_actions:
            payload["call_macro_actions"] = [c.to_dict() for c in self.call_macro_actions]
        if self.markers:
            payload["markers"] = [m.to_dict() for m in self.markers]
        if self.notes:
            payload["notes"] = self.notes
        if self.locked:
            payload["locked"] = True
        if self.sub_loops:
            payload["sub_loops"] = [s.to_dict() for s in self.sub_loops]
        if self.wait_actions:
            payload["wait_actions"] = [w.to_dict() for w in self.wait_actions]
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

        raw_tx = data.get("text_actions")
        if raw_tx is None:
            tx_list: list[Any] = []
        elif isinstance(raw_tx, list):
            tx_list = raw_tx
        else:
            raise ValueError("text_actions inválido: esperado lista JSON ou null.")

        raw_px = data.get("pixel_wait_actions")
        if raw_px is None:
            px_list: list[Any] = []
        elif isinstance(raw_px, list):
            px_list = raw_px
        else:
            raise ValueError("pixel_wait_actions inválido: esperado lista JSON ou null.")

        raw_cm = data.get("call_macro_actions")
        if raw_cm is None:
            cm_list: list[Any] = []
        elif isinstance(raw_cm, list):
            cm_list = raw_cm
        else:
            raise ValueError("call_macro_actions inválido: esperado lista JSON ou null.")

        raw_markers = data.get("markers")
        if raw_markers is None:
            marker_list: list[Any] = []
        elif isinstance(raw_markers, list):
            marker_list = raw_markers
        else:
            raise ValueError("markers inválido: esperado lista JSON ou null.")

        raw_notes = data.get("notes")
        if raw_notes is None:
            notes = ""
        elif isinstance(raw_notes, str):
            notes = raw_notes
        else:
            raise ValueError("notes inválido: esperado string ou null.")

        raw_locked = data.get("locked")
        if raw_locked is None:
            locked = False
        elif isinstance(raw_locked, bool):
            locked = raw_locked
        else:
            raise ValueError("locked inválido: esperado booleano ou null.")

        raw_sub_loops = data.get("sub_loops")
        if raw_sub_loops is None:
            sub_loop_list: list[Any] = []
        elif isinstance(raw_sub_loops, list):
            sub_loop_list = raw_sub_loops
        else:
            raise ValueError("sub_loops inválido: esperado lista JSON ou null.")

        raw_waits = data.get("wait_actions")
        if raw_waits is None:
            wait_list: list[Any] = []
        elif isinstance(raw_waits, list):
            wait_list = raw_waits
        else:
            raise ValueError("wait_actions inválido: esperado lista JSON ou null.")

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
            text_actions=[TextAction.from_dict(item) for item in tx_list],
            pixel_wait_actions=[PixelWaitAction.from_dict(item) for item in px_list],
            call_macro_actions=[CallMacroAction.from_dict(item) for item in cm_list],
            markers=[TimelineMarker.from_dict(item) for item in marker_list],
            notes=notes,
            locked=locked,
            sub_loops=[SubLoopBlock.from_dict(item) for item in sub_loop_list],
            wait_actions=[WaitAction.from_dict(item) for item in wait_list],
        )
