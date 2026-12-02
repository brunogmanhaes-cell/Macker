"""Serviço de gravação de macros com Live Feed, chave física e filtros na origem."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from macker.models import (
    CaptureFilters,
    HotkeyBinding,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
)
from macker.native.win32_hooks import RawKeyboardEvent, RawMouseEvent, Win32HookManager
from macker.native.win32_types import ALT_VKS, CTRL_VKS, SHIFT_VKS, get_key_name
from macker.native.win32_window import is_point_in_pid

PhysicalKey = tuple[int, bool] | tuple[int]


@dataclass(slots=True)
class _PendingKeyPress:
    physical_key: PhysicalKey
    vk_code: int
    scan_code: int
    extended: bool
    key_name: str
    start_ms: int
    temp_id: str


@dataclass(frozen=True, slots=True)
class LiveKeyHold:
    """Representa uma tecla atualmente mantida pressionada durante a gravação ao vivo."""

    id: str
    vk_code: int
    scan_code: int
    extended: bool
    key_name: str
    start_ms: int
    current_duration_ms: int


@dataclass(frozen=True)
class LiveRecordingSnapshot:
    """Snapshot consistente para renderização em tempo real na UI."""

    elapsed_ms: int
    keyboard_actions: list[KeyboardAction]
    active_keys: list[LiveKeyHold]
    mouse_events: list[MouseEvent]


class MacroRecorderService:
    """Grava macros aplicando filtros na origem, deduplicando auto-repeat e expondo Live Feed."""

    def __init__(
        self,
        hook_manager: Win32HookManager | None = None,
        clock: Callable[[], float] = time.perf_counter,
        key_name_resolver: Callable[[int, int, bool], str] = get_key_name,
        point_in_pid_fn: Callable[[int, int, int], bool] = is_point_in_pid,
        on_counts_changed: Callable[[int, int], None] | None = None,
    ) -> None:
        self._hook_manager = hook_manager
        self._clock = clock
        self._key_name_resolver = key_name_resolver
        self._point_in_pid = point_in_pid_fn
        self._on_counts_changed = on_counts_changed

        self._lock = threading.Lock()
        self._is_recording = False
        self._filters = CaptureFilters()
        self._ignored_vks: set[int] = set()
        self._ignored_bindings: list[HotkeyBinding] = []
        self._ignore_pid: int = 0
        self._macro_name = "Nova Macro"
        self._start_perf = 0.0
        self._last_move_ms: int | None = None
        self._live_seq = 0

        self._pressed_keys: dict[PhysicalKey, _PendingKeyPress] = {}
        self._held_vks: set[int] = set()
        self._suppressed_phys_keys: set[PhysicalKey] = set()
        self._pressed_mouse_buttons: set[str] = set()
        self._keyboard_actions: list[KeyboardAction] = []
        self._mouse_events: list[MouseEvent] = []

    @property
    def is_recording(self) -> bool:
        return self._is_recording

    @staticmethod
    def _physical_key(event: RawKeyboardEvent) -> PhysicalKey:
        if event.scan_code > 0:
            return (event.scan_code, event.extended)
        return (event.vk_code,)

    def start(
        self,
        filters: CaptureFilters,
        *,
        ignored_vks: set[int] | None = None,
        ignored_bindings: list[HotkeyBinding] | None = None,
        ignore_pid: int = 0,
        name: str = "Nova Macro",
    ) -> None:
        with self._lock:
            if self._is_recording:
                return
            self._filters = CaptureFilters.from_dict(filters.to_dict())
            self._ignored_vks = set(ignored_vks or set())
            self._ignored_bindings = list(ignored_bindings or [])
            self._ignore_pid = int(ignore_pid or 0)
            self._macro_name = name
            self._start_perf = self._clock()
            self._last_move_ms = None
            self._live_seq = 0
            self._pressed_keys.clear()
            self._held_vks.clear()
            self._suppressed_phys_keys.clear()
            self._pressed_mouse_buttons.clear()
            self._keyboard_actions.clear()
            self._mouse_events.clear()
            self._is_recording = True

        if self._hook_manager is not None:
            if self._filters.record_keyboard:
                self._hook_manager.add_keyboard_listener(self.handle_keyboard_event)
            if self._filters.needs_mouse_hook:
                self._hook_manager.add_mouse_listener(self.handle_mouse_event)
            self._hook_manager.configure_mouse_capture(
                buttons=self._filters.record_mouse_buttons,
                movement=self._filters.record_mouse_movement,
                throttle_ms=self._filters.mouse_move_throttle_ms,
            )

    def stop(self) -> MacroDocument:
        if self._hook_manager is not None:
            self._hook_manager.remove_keyboard_listener(self.handle_keyboard_event)
            self._hook_manager.remove_mouse_listener(self.handle_mouse_event)
            self._hook_manager.configure_mouse_capture(buttons=False, movement=False)

        with self._lock:
            if not self._is_recording:
                return MacroDocument(
                    name=self._macro_name,
                    capture_filters=CaptureFilters.from_dict(self._filters.to_dict()),
                    keyboard_actions=list(self._keyboard_actions),
                    mouse_events=list(self._mouse_events),
                )

            stop_ms = max(0, int(round((self._clock() - self._start_perf) * 1000.0)))
            self._is_recording = False

            # Fecha automaticamente teclas que ainda estavam seguradas ao parar
            for pending in self._pressed_keys.values():
                duration_ms = max(1, stop_ms - pending.start_ms)
                self._keyboard_actions.append(
                    KeyboardAction(
                        vk_code=pending.vk_code,
                        scan_code=pending.scan_code,
                        extended=pending.extended,
                        key_name=pending.key_name,
                        start_ms=pending.start_ms,
                        duration_ms=duration_ms,
                    )
                )
            self._pressed_keys.clear()
            self._held_vks.clear()
            self._suppressed_phys_keys.clear()
            self._pressed_mouse_buttons.clear()

            keyboard_actions = sorted(
                self._keyboard_actions, key=lambda item: item.start_ms
            )
            mouse_events = sorted(
                self._mouse_events, key=lambda item: item.timestamp_ms
            )

            return MacroDocument(
                name=self._macro_name,
                capture_filters=CaptureFilters.from_dict(self._filters.to_dict()),
                keyboard_actions=keyboard_actions,
                mouse_events=mouse_events,
            )

    def get_live_snapshot(self) -> LiveRecordingSnapshot:
        """Retorna snapshot leve e thread-safe do que já foi gravado + teclas seguradas."""
        with self._lock:
            elapsed_ms = (
                max(0, int(round((self._clock() - self._start_perf) * 1000.0)))
                if self._is_recording
                else 0
            )
            active = [
                LiveKeyHold(
                    id=p.temp_id,
                    vk_code=p.vk_code,
                    scan_code=p.scan_code,
                    extended=p.extended,
                    key_name=p.key_name,
                    start_ms=p.start_ms,
                    current_duration_ms=max(1, elapsed_ms - p.start_ms),
                )
                for p in self._pressed_keys.values()
            ]
            return LiveRecordingSnapshot(
                elapsed_ms=elapsed_ms,
                keyboard_actions=list(self._keyboard_actions),
                active_keys=active,
                mouse_events=list(self._mouse_events),
            )

    def _matches_ignored_hotkey(self, vk_code: int) -> HotkeyBinding | None:
        if not self._ignored_bindings:
            return None
        ctrl = bool(self._held_vks & CTRL_VKS) and vk_code not in CTRL_VKS
        shift = bool(self._held_vks & SHIFT_VKS) and vk_code not in SHIFT_VKS
        alt = bool(self._held_vks & ALT_VKS) and vk_code not in ALT_VKS
        for binding in self._ignored_bindings:
            if binding.matches(vk_code, ctrl=ctrl, shift=shift, alt=alt):
                return binding
        return None

    def _discard_pending_modifiers_for_binding(self, binding: HotkeyBinding) -> None:
        """Remove modificadores pendentes usados exclusivamente para acionar o combo de parada."""
        mod_vks: set[int] = set()
        if binding.ctrl:
            mod_vks |= CTRL_VKS
        if binding.shift:
            mod_vks |= SHIFT_VKS
        if binding.alt:
            mod_vks |= ALT_VKS
        if not mod_vks:
            return

        to_drop = [
            pkey
            for pkey, pending in self._pressed_keys.items()
            if pending.vk_code in mod_vks
        ]
        for pkey in to_drop:
            self._pressed_keys.pop(pkey, None)
            self._suppressed_phys_keys.add(pkey)

    def handle_keyboard_event(self, event: RawKeyboardEvent) -> None:
        """Processa evento bruto de teclado usando tecla física (scan_code, extended)."""
        counts: tuple[int, int] | None = None

        with self._lock:
            if not self._is_recording or not self._filters.record_keyboard:
                return

            pkey = self._physical_key(event)

            if event.is_down:
                if event.vk_code in self._ignored_vks:
                    self._suppressed_phys_keys.add(pkey)
                    return

                matched_binding = self._matches_ignored_hotkey(event.vk_code)
                if matched_binding is not None:
                    self._suppressed_phys_keys.add(pkey)
                    self._discard_pending_modifiers_for_binding(matched_binding)
                    return

                self._held_vks.add(event.vk_code)

                # Ignora auto-repeat do Windows quando a mesma tecla física já está pressionada
                if pkey in self._pressed_keys:
                    return

                now_ms = max(
                    0, int(round((event.perf_time - self._start_perf) * 1000.0))
                )
                key_name = self._key_name_resolver(
                    event.vk_code, event.scan_code, event.extended
                )
                self._live_seq += 1
                self._pressed_keys[pkey] = _PendingKeyPress(
                    physical_key=pkey,
                    vk_code=event.vk_code,
                    scan_code=event.scan_code,
                    extended=event.extended,
                    key_name=key_name,
                    start_ms=now_ms,
                    temp_id=f"live-{self._live_seq}",
                )
            else:
                self._held_vks.discard(event.vk_code)
                if pkey in self._suppressed_phys_keys:
                    self._suppressed_phys_keys.discard(pkey)
                    return

                pending = self._pressed_keys.pop(pkey, None)
                if pending is None:
                    # Fallback seguro caso a tecla tenha sido aberta por VK
                    for alt_key, alt_pending in list(self._pressed_keys.items()):
                        if alt_pending.vk_code == event.vk_code:
                            pending = self._pressed_keys.pop(alt_key)
                            break
                if pending is None:
                    return

                now_ms = max(
                    0, int(round((event.perf_time - self._start_perf) * 1000.0))
                )
                duration_ms = max(1, now_ms - pending.start_ms)
                self._keyboard_actions.append(
                    KeyboardAction(
                        vk_code=pending.vk_code,
                        scan_code=pending.scan_code,
                        extended=pending.extended,
                        key_name=pending.key_name,
                        start_ms=pending.start_ms,
                        duration_ms=duration_ms,
                    )
                )
                counts = (len(self._keyboard_actions), len(self._mouse_events))

        if counts is not None and self._on_counts_changed is not None:
            self._on_counts_changed(*counts)

    def handle_mouse_event(self, event: RawMouseEvent) -> None:
        """Processa evento bruto de mouse respeitando filtros e ignorando cliques no Macker."""
        counts: tuple[int, int] | None = None

        with self._lock:
            if not self._is_recording:
                return

            now_ms = max(0, int(round((event.perf_time - self._start_perf) * 1000.0)))

            if event.event_type == "move":
                if not self._filters.record_mouse_movement:
                    return
                throttle = self._filters.mouse_move_throttle_ms
                if (
                    throttle > 0
                    and self._last_move_ms is not None
                    and (now_ms - self._last_move_ms) < throttle
                ):
                    return
                self._last_move_ms = now_ms
            elif event.event_type in ("down", "up", "wheel"):
                if not self._filters.record_mouse_buttons:
                    return
                # Evita vazar o clique no botão Gravar/Parar da própria janela do Macker
                if self._ignore_pid > 0 and self._point_in_pid(
                    event.x, event.y, self._ignore_pid
                ):
                    return
                if event.event_type == "down" and event.button:
                    self._pressed_mouse_buttons.add(event.button)
                elif event.event_type == "up" and event.button:
                    # Descarta um MouseUp órfão no início da gravação (ex.: soltar botão Gravar)
                    if event.button not in self._pressed_mouse_buttons:
                        return
                    self._pressed_mouse_buttons.discard(event.button)
            else:
                return

            self._mouse_events.append(
                MouseEvent(
                    event_type=event.event_type,  # type: ignore[arg-type]
                    timestamp_ms=now_ms,
                    x=event.x,
                    y=event.y,
                    button=event.button,  # type: ignore[arg-type]
                    wheel_delta=event.wheel_delta,
                    editable=False,
                )
            )
            counts = (len(self._keyboard_actions), len(self._mouse_events))

        if counts is not None and self._on_counts_changed is not None:
            self._on_counts_changed(*counts)
