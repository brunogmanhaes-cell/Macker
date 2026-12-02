"""Modelos de eventos e documento de macro (.macker.json)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import uuid4

MouseEventType = Literal["move", "down", "up", "wheel"]
MouseButton = Literal["left", "middle", "right", "x1", "x2"]


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


@dataclass
class CaptureFilters:
    """Filtros aplicados na origem durante a gravação da macro."""

    record_keyboard: bool = True
    record_mouse_buttons: bool = True
    record_mouse_movement: bool = True
    mouse_move_throttle_ms: int = 10

    def __post_init__(self) -> None:
        self.mouse_move_throttle_ms = max(0, int(self.mouse_move_throttle_ms))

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
    def from_dict(cls, data: dict[str, Any]) -> CaptureFilters:
        return cls(
            record_keyboard=bool(data.get("record_keyboard", True)),
            record_mouse_buttons=bool(data.get("record_mouse_buttons", True)),
            record_mouse_movement=bool(data.get("record_mouse_movement", True)),
            mouse_move_throttle_ms=int(data.get("mouse_move_throttle_ms", 10)),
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
        self.vk_code = int(self.vk_code)
        self.scan_code = int(self.scan_code)
        self.extended = bool(self.extended)
        self.start_ms = max(0, int(self.start_ms))
        self.duration_ms = max(1, int(self.duration_ms))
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
        return cls(
            id=str(data.get("id") or _new_id("kb")),
            vk_code=int(data["vk_code"]),
            scan_code=int(data.get("scan_code", 0)),
            extended=bool(data.get("extended", False)),
            key_name=str(data.get("key_name", f"VK_{data['vk_code']}")),
            start_ms=int(data["start_ms"]),
            duration_ms=int(data["duration_ms"]),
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
        self.timestamp_ms = max(0, int(self.timestamp_ms))
        self.x = int(self.x)
        self.y = int(self.y)
        self.wheel_delta = int(self.wheel_delta)
        # Regra arquitetural: eventos de mouse nunca são editáveis.
        self.editable = False

    def describe(self) -> str:
        """Descrição curta e legível do evento para exibição na timeline."""
        if self.event_type == "move":
            return f"Mover ({self.x}, {self.y})"
        if self.event_type == "down":
            btn = (self.button or "?").capitalize()
            return f"{btn} Down ({self.x}, {self.y})"
        if self.event_type == "up":
            btn = (self.button or "?").capitalize()
            return f"{btn} Up ({self.x}, {self.y})"
        direction = "Cima" if self.wheel_delta >= 0 else "Baixo"
        return f"Scroll {direction} ({self.wheel_delta})"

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
        return cls(
            id=str(data.get("id") or _new_id("ms")),
            event_type=data["event_type"],
            timestamp_ms=int(data["timestamp_ms"]),
            x=int(data["x"]),
            y=int(data["y"]),
            button=data.get("button"),
            wheel_delta=int(data.get("wheel_delta", 0)),
            editable=False,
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

    def __post_init__(self) -> None:
        raw_repeat = int(self.playback_repeat)
        if raw_repeat == 0:
            # Retrocompatibilidade v1: playback_repeat == 0 significava infinito
            self.infinite_repeat = True
            self.playback_repeat = 1
        else:
            self.playback_repeat = max(1, raw_repeat)
        self.infinite_repeat = bool(self.infinite_repeat)
        self.playback_speed = max(0.1, min(10.0, float(self.playback_speed)))
        self.cycle_delay_ms = max(0, int(self.cycle_delay_ms))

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
        return {
            "version": self.version,
            "name": self.name,
            "capture_filters": self.capture_filters.to_dict(),
            "playback_repeat": self.playback_repeat,
            "infinite_repeat": self.infinite_repeat,
            "playback_speed": self.playback_speed,
            "cycle_delay_ms": self.cycle_delay_ms,
            "keyboard_actions": [a.to_dict() for a in self.keyboard_actions],
            "mouse_events": [e.to_dict() for e in self.mouse_events],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MacroDocument:
        raw_repeat = int(data.get("playback_repeat", 1))
        has_infinite = "infinite_repeat" in data
        infinite_repeat = (
            bool(data["infinite_repeat"]) if has_infinite else (raw_repeat == 0)
        )
        return cls(
            version=str(data.get("version", "2.0")),
            name=str(data.get("name", "Macro Sem Nome")),
            capture_filters=CaptureFilters.from_dict(data.get("capture_filters", {})),
            playback_repeat=1 if raw_repeat <= 0 else raw_repeat,
            infinite_repeat=infinite_repeat,
            playback_speed=float(data.get("playback_speed", 1.0)),
            cycle_delay_ms=int(data.get("cycle_delay_ms", 0)),
            keyboard_actions=[
                KeyboardAction.from_dict(item)
                for item in data.get("keyboard_actions", [])
            ],
            mouse_events=[
                MouseEvent.from_dict(item)
                for item in data.get("mouse_events", [])
            ],
        )
