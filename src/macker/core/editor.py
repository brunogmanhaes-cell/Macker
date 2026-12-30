"""Serviço de edição completa restrita ao teclado/wait com Undo/Redo, lote, bloqueio e proteção do mouse."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from macker.core.mouse_simplify import preview_simplify_mouse_movement
from macker.models import (
    MAX_EVENT_TIME_MS,
    MAX_NOTES_LENGTH,
    ActivationMode,
    CallMacroAction,
    CaptureFilters,
    HumanizationConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    PixelWaitAction,
    SubLoopBlock,
    TextAction,
    TimelineMarker,
    WaitAction,
)
from macker.models.events import _new_id, _require_int
from macker.models.key_names import VK_NAMES, get_static_key_name

_MAX_HISTORY = 100
_MIN_STRETCH_FACTOR = 0.25
_MAX_STRETCH_FACTOR = 4.0
_SHIFT_VK = 0xA0
_SHIFT_SCAN = 0x2A

_SHIFTED_CHAR_TO_VK: dict[str, int] = {
    "!": 0x31,
    "@": 0x32,
    "#": 0x33,
    "$": 0x34,
    "%": 0x35,
    "^": 0x36,
    "&": 0x37,
    "*": 0x38,
    "(": 0x39,
    ")": 0x30,
    "_": 0xBD,
    "+": 0xBB,
    "{": 0xDB,
    "}": 0xDD,
    "|": 0xDC,
    ":": 0xBA,
    '"': 0xDE,
    "<": 0xBC,
    ">": 0xBE,
    "?": 0xBF,
    "~": 0xC0,
}

_UNSHIFTED_SYMBOL_TO_VK: dict[str, int] = {
    label: vk
    for vk, label in VK_NAMES.items()
    if len(label) == 1 and not label.isalnum()
}


def _resolve_char_to_key(ch: str) -> tuple[int, bool, str]:
    """Mapeia um caractere ASCII/controle para `(vk_code, needs_shift, key_name)`."""
    if ch == "\n":
        return 0x0D, False, get_static_key_name(0x0D) or "Enter"
    if ch == "\t":
        return 0x09, False, get_static_key_name(0x09) or "Tab"
    if ch == " ":
        return 0x20, False, get_static_key_name(0x20) or "Space"
    if "a" <= ch <= "z":
        vk = ord(ch.upper())
        return vk, False, get_static_key_name(vk) or ch.upper()
    if "A" <= ch <= "Z":
        vk = ord(ch)
        return vk, True, get_static_key_name(vk) or ch
    if "0" <= ch <= "9":
        vk = ord(ch)
        return vk, False, get_static_key_name(vk) or ch
    if ch in _UNSHIFTED_SYMBOL_TO_VK:
        vk = _UNSHIFTED_SYMBOL_TO_VK[ch]
        return vk, False, get_static_key_name(vk) or ch
    if ch in _SHIFTED_CHAR_TO_VK:
        vk = _SHIFTED_CHAR_TO_VK[ch]
        return vk, True, get_static_key_name(vk) or ch
    raise ValueError(f"Caractere não suportado para conversão em teclas: {ch!r}")


@dataclass(slots=True)
class _EditorSnapshot:
    keyboard_actions: list[KeyboardAction]
    mouse_events: list[MouseEvent]
    text_actions: list[TextAction]
    pixel_wait_actions: list[PixelWaitAction]
    call_macro_actions: list[CallMacroAction]
    markers: list[TimelineMarker]
    notes: str
    locked: bool
    sub_loops: list[SubLoopBlock]
    wait_actions: list[WaitAction]
    name: str
    version: str
    capture_filters: CaptureFilters
    playback_repeat: int
    infinite_repeat: bool
    playback_speed: float
    cycle_delay_ms: int
    playback_activation_mode: ActivationMode
    humanization: HumanizationConfig
    tags: list[str]


class LockedMacroError(PermissionError):
    """Lançada quando há tentativa de mutar uma macro bloqueada (somente leitura)."""


class ReadOnlyEventError(PermissionError):
    """Lançada quando há tentativa de alterar, mover ou excluir um evento de mouse."""


class EventNotFoundError(KeyError):
    """Lançada quando o ID informado não existe no documento da macro."""


@dataclass(frozen=True)
class TimelineItem:
    """Linha unificada para exibição cronológica na tabela virtualizada do editor."""

    item_id: str
    category: Literal["keyboard", "mouse", "wait"]
    label: str
    start_ms: int
    duration_ms: int | None
    editable: bool
    is_live: bool = False
    keyboard_action: KeyboardAction | None = None
    mouse_event: MouseEvent | None = None
    wait_action: WaitAction | None = None


class MacroEditorService:
    """Aplica edições completas em KeyboardAction/WaitAction/metadados mantendo MouseEvent somente leitura.

    Operações estruturais explícitas autorizadas a deslocar/remover MouseEvent em bloco:
    `trim_leading_silence()`, `append_document()`, `simplify_mouse_movement()`,
    `duplicate_range()` e `cut_range()`.
    """

    def __init__(self, document: MacroDocument | None = None) -> None:
        self._document = document or MacroDocument()
        self._undo_stack: list[_EditorSnapshot] = []
        self._redo_stack: list[_EditorSnapshot] = []
        self._dirty = False
        self._saved_undo_depth: int | None = 0

    @property
    def document(self) -> MacroDocument:
        return self._document

    @property
    def is_dirty(self) -> bool:
        return self._dirty

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def _ensure_unlocked(self) -> None:
        if self._document.locked:
            raise LockedMacroError(
                "A macro está bloqueada (somente leitura). Desbloqueie antes de editar."
            )

    def set_locked(self, locked: bool) -> None:
        """Ativa ou desativa o cadeado somente-leitura sem empilhar Undo."""
        new_locked = bool(locked)
        if self._document.locked == new_locked:
            return
        self._document.locked = new_locked
        self.mark_dirty()

    def mark_dirty(self) -> None:
        self._dirty = True
        self._saved_undo_depth = None

    def mark_saved(self) -> None:
        self._dirty = False
        self._saved_undo_depth = len(self._undo_stack)

    def set_document(self, document: MacroDocument, *, dirty: bool = False) -> None:
        self._document = document
        self._normalize_all_orders()
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._dirty = bool(dirty)
        self._saved_undo_depth = None if self._dirty else 0

    def replace_document_undoable(
        self, document: MacroDocument, *, dirty: bool = True
    ) -> None:
        """Substitui o documento atual preservando o estado anterior na pilha de Undo."""
        self._ensure_unlocked()
        self._push_undo()
        self._document.name = document.name
        self._document.version = document.version
        self._document.capture_filters = CaptureFilters.from_dict(
            document.capture_filters.to_dict()
        )
        self._document.keyboard_actions = [a.clone() for a in document.keyboard_actions]
        self._document.mouse_events = [
            MouseEvent.from_dict(m.to_dict()) for m in document.mouse_events
        ]
        self._document.text_actions = [
            TextAction.from_dict(t.to_dict()) for t in document.text_actions
        ]
        self._document.pixel_wait_actions = [
            PixelWaitAction.from_dict(p.to_dict()) for p in document.pixel_wait_actions
        ]
        self._document.call_macro_actions = [
            CallMacroAction.from_dict(c.to_dict()) for c in document.call_macro_actions
        ]
        self._document.markers = [m.clone() for m in document.markers]
        self._document.notes = document.notes
        self._document.locked = bool(document.locked)
        self._document.sub_loops = [s.clone() for s in document.sub_loops]
        self._document.wait_actions = [w.clone() for w in document.wait_actions]
        self._document.playback_repeat = document.playback_repeat
        self._document.infinite_repeat = document.infinite_repeat
        self._document.playback_speed = document.playback_speed
        self._document.cycle_delay_ms = document.cycle_delay_ms
        self._document.playback_activation_mode = document.playback_activation_mode
        self._document.humanization = HumanizationConfig.from_dict(
            document.humanization.to_dict()
        )
        self._document.tags = list(document.tags)
        self._normalize_all_orders()
        self._dirty = bool(dirty)

    def _snapshot(self) -> _EditorSnapshot:
        return _EditorSnapshot(
            keyboard_actions=[a.clone() for a in self._document.keyboard_actions],
            mouse_events=[
                MouseEvent.from_dict(m.to_dict()) for m in self._document.mouse_events
            ],
            text_actions=[
                TextAction.from_dict(t.to_dict()) for t in self._document.text_actions
            ],
            pixel_wait_actions=[
                PixelWaitAction.from_dict(p.to_dict())
                for p in self._document.pixel_wait_actions
            ],
            call_macro_actions=[
                CallMacroAction.from_dict(c.to_dict())
                for c in self._document.call_macro_actions
            ],
            markers=[m.clone() for m in self._document.markers],
            notes=self._document.notes,
            locked=bool(self._document.locked),
            sub_loops=[s.clone() for s in self._document.sub_loops],
            wait_actions=[w.clone() for w in self._document.wait_actions],
            name=self._document.name,
            version=self._document.version,
            capture_filters=CaptureFilters.from_dict(
                self._document.capture_filters.to_dict()
            ),
            playback_repeat=self._document.playback_repeat,
            infinite_repeat=self._document.infinite_repeat,
            playback_speed=self._document.playback_speed,
            cycle_delay_ms=self._document.cycle_delay_ms,
            playback_activation_mode=self._document.playback_activation_mode,
            humanization=HumanizationConfig.from_dict(
                self._document.humanization.to_dict()
            ),
            tags=list(self._document.tags),
        )

    def _apply_snapshot(self, snap: _EditorSnapshot) -> None:
        self._document.keyboard_actions = snap.keyboard_actions
        self._document.mouse_events = snap.mouse_events
        self._document.text_actions = snap.text_actions
        self._document.pixel_wait_actions = snap.pixel_wait_actions
        self._document.call_macro_actions = snap.call_macro_actions
        self._document.markers = snap.markers
        self._document.notes = snap.notes
        self._document.locked = bool(snap.locked)
        self._document.sub_loops = snap.sub_loops
        self._document.wait_actions = snap.wait_actions
        self._document.name = snap.name
        self._document.version = snap.version
        self._document.capture_filters = snap.capture_filters
        self._document.playback_repeat = snap.playback_repeat
        self._document.infinite_repeat = snap.infinite_repeat
        self._document.playback_speed = snap.playback_speed
        self._document.cycle_delay_ms = snap.cycle_delay_ms
        self._document.playback_activation_mode = snap.playback_activation_mode
        self._document.humanization = snap.humanization
        self._document.tags = list(snap.tags)

    def _push_undo(self) -> None:
        if (
            self._saved_undo_depth is not None
            and len(self._undo_stack) < self._saved_undo_depth
        ):
            self._saved_undo_depth = None
        self._undo_stack.append(self._snapshot())
        if len(self._undo_stack) > _MAX_HISTORY:
            self._undo_stack.pop(0)
            if self._saved_undo_depth is not None:
                self._saved_undo_depth -= 1
                if self._saved_undo_depth < 0:
                    self._saved_undo_depth = None
        self._redo_stack.clear()
        self._dirty = True

    def undo(self) -> bool:
        self._ensure_unlocked()
        if not self._undo_stack:
            return False
        self._redo_stack.append(self._snapshot())
        self._apply_snapshot(self._undo_stack.pop())
        self._dirty = (
            self._saved_undo_depth is None
            or len(self._undo_stack) != self._saved_undo_depth
        )
        return True

    def redo(self) -> bool:
        self._ensure_unlocked()
        if not self._redo_stack:
            return False
        self._undo_stack.append(self._snapshot())
        self._apply_snapshot(self._redo_stack.pop())
        self._dirty = (
            self._saved_undo_depth is None
            or len(self._undo_stack) != self._saved_undo_depth
        )
        return True

    def _is_mouse_event_id(self, event_id: str) -> bool:
        return any(ev.id == event_id for ev in self._document.mouse_events)

    def _find_keyboard_action(self, action_id: str) -> tuple[int, KeyboardAction]:
        if self._is_mouse_event_id(action_id):
            raise ReadOnlyEventError(
                "Eventos de mouse são somente leitura e não podem ser editados."
            )
        for idx, action in enumerate(self._document.keyboard_actions):
            if action.id == action_id:
                return idx, action
        raise EventNotFoundError(f"Ação de teclado não encontrada: {action_id}")

    def _find_marker(self, marker_id: str) -> tuple[int, TimelineMarker]:
        for idx, marker in enumerate(self._document.markers):
            if marker.id == marker_id:
                return idx, marker
        raise EventNotFoundError(f"Marcador não encontrado: {marker_id}")

    def _find_wait_action(self, action_id: str) -> tuple[int, WaitAction]:
        if self._is_mouse_event_id(action_id):
            raise ReadOnlyEventError(
                "Eventos de mouse são somente leitura e não podem ser editados."
            )
        for idx, wait in enumerate(self._document.wait_actions):
            if wait.id == action_id:
                return idx, wait
        raise EventNotFoundError(f"Ação de pausa não encontrada: {action_id}")

    def _find_sub_loop(self, block_id: str) -> tuple[int, SubLoopBlock]:
        for idx, block in enumerate(self._document.sub_loops):
            if block.id == block_id:
                return idx, block
        raise EventNotFoundError(f"Bloco de sub-loop não encontrado: {block_id}")

    def _normalize_keyboard_order(self) -> None:
        # Sort estável preserva a ordem relativa definida pelo usuário em empates de start_ms
        self._document.keyboard_actions.sort(key=lambda action: action.start_ms)

    def _normalize_all_orders(self) -> None:
        self._normalize_keyboard_order()
        self._document.mouse_events.sort(key=lambda item: item.timestamp_ms)
        self._document.text_actions.sort(key=lambda item: item.timestamp_ms)
        self._document.pixel_wait_actions.sort(key=lambda item: item.timestamp_ms)
        self._document.call_macro_actions.sort(key=lambda item: item.timestamp_ms)
        self._document.markers.sort(key=lambda item: item.time_ms)
        self._document.wait_actions.sort(key=lambda item: item.start_ms)
        self._document.sub_loops.sort(key=lambda item: (item.start_ms, item.end_ms))

    def _existing_ids(self) -> set[str]:
        return (
            {a.id for a in self._document.keyboard_actions}
            | {m.id for m in self._document.mouse_events}
            | {t.id for t in self._document.text_actions}
            | {p.id for p in self._document.pixel_wait_actions}
            | {c.id for c in self._document.call_macro_actions}
            | {mk.id for mk in self._document.markers}
            | {wt.id for wt in self._document.wait_actions}
            | {sl.id for sl in self._document.sub_loops}
        )

    @staticmethod
    def _allocate_id(prefix: str, used_ids: set[str], candidate: str = "") -> str:
        new_id = candidate.strip() if candidate else ""
        if not new_id or new_id in used_ids:
            new_id = _new_id(prefix)
            while new_id in used_ids:
                new_id = _new_id(prefix)
        used_ids.add(new_id)
        return new_id

    @staticmethod
    def _validate_range(start_ms: int, end_ms: int) -> tuple[int, int]:
        start = _require_int(start_ms, "start_ms")
        end = _require_int(end_ms, "end_ms")
        if start < 0 or end > MAX_EVENT_TIME_MS or start >= end:
            raise ValueError(
                f"Intervalo inválido (esperado 0 <= start_ms < end_ms <= {MAX_EVENT_TIME_MS}): "
                f"[{start_ms}, {end_ms}]"
            )
        return start, end

    def _validate_sub_loop_no_overlap(
        self, start_ms: int, end_ms: int, *, exclude_id: str | None = None
    ) -> None:
        for existing in self._document.sub_loops:
            if exclude_id is not None and existing.id == exclude_id:
                continue
            if start_ms < existing.end_ms and existing.start_ms < end_ms:
                raise ValueError(
                    f"Sub-loop [{start_ms}, {end_ms}) sobrepõe o bloco existente "
                    f"'{existing.label or existing.id}' [{existing.start_ms}, {existing.end_ms})."
                )

    def get_keyboard_action(self, action_id: str) -> KeyboardAction:
        _, action = self._find_keyboard_action(action_id)
        return action

    def get_marker(self, marker_id: str) -> TimelineMarker:
        _, marker = self._find_marker(marker_id)
        return marker

    def get_wait_action(self, action_id: str) -> WaitAction:
        _, wait = self._find_wait_action(action_id)
        return wait

    def get_sub_loop(self, block_id: str) -> SubLoopBlock:
        _, block = self._find_sub_loop(block_id)
        return block

    @staticmethod
    def _validate_keyboard_fields(
        *,
        vk_code: int,
        scan_code: int,
        extended: bool,
        key_name: str,
        start_ms: int,
        duration_ms: int,
    ) -> KeyboardAction:
        return KeyboardAction(
            vk_code=vk_code,
            scan_code=scan_code,
            extended=extended,
            key_name=key_name,
            start_ms=start_ms,
            duration_ms=duration_ms,
        )

    def add_keyboard_action(
        self,
        *,
        vk_code: int,
        scan_code: int,
        extended: bool,
        key_name: str,
        start_ms: int,
        duration_ms: int,
    ) -> KeyboardAction:
        self._ensure_unlocked()
        action = self._validate_keyboard_fields(
            vk_code=vk_code,
            scan_code=scan_code,
            extended=extended,
            key_name=key_name,
            start_ms=start_ms,
            duration_ms=duration_ms,
        )
        self._push_undo()
        self._document.keyboard_actions.append(action)
        self._normalize_keyboard_order()
        return action

    def duplicate_action(
        self, action_id: str, *, offset_ms: int = 50
    ) -> KeyboardAction:
        self._ensure_unlocked()
        _, original = self._find_keyboard_action(action_id)
        copy = original.clone(new_id=True)
        copy.start_ms = max(0, min(MAX_EVENT_TIME_MS, original.start_ms + int(offset_ms)))
        self._push_undo()
        self._document.keyboard_actions.append(copy)
        self._normalize_keyboard_order()
        return copy

    def change_key(
        self,
        action_id: str,
        *,
        vk_code: int,
        scan_code: int,
        extended: bool,
        key_name: str,
    ) -> KeyboardAction:
        self._ensure_unlocked()
        _, action = self._find_keyboard_action(action_id)
        validated = self._validate_keyboard_fields(
            vk_code=vk_code,
            scan_code=scan_code,
            extended=extended,
            key_name=key_name,
            start_ms=action.start_ms,
            duration_ms=action.duration_ms,
        )
        self._push_undo()
        action.vk_code = validated.vk_code
        action.scan_code = validated.scan_code
        action.extended = validated.extended
        action.key_name = validated.key_name
        return action

    def update_timing(
        self,
        action_id: str,
        *,
        start_ms: int,
        duration_ms: int,
    ) -> KeyboardAction:
        self._ensure_unlocked()
        _, action = self._find_keyboard_action(action_id)
        validated = self._validate_keyboard_fields(
            vk_code=action.vk_code,
            scan_code=action.scan_code,
            extended=action.extended,
            key_name=action.key_name,
            start_ms=start_ms,
            duration_ms=duration_ms,
        )
        self._push_undo()
        action.start_ms = validated.start_ms
        action.duration_ms = validated.duration_ms
        self._normalize_keyboard_order()
        return action

    def update_keyboard_action(
        self,
        action_id: str,
        *,
        vk_code: int,
        scan_code: int,
        extended: bool,
        key_name: str,
        start_ms: int,
        duration_ms: int,
    ) -> KeyboardAction:
        self._ensure_unlocked()
        _, action = self._find_keyboard_action(action_id)
        validated = self._validate_keyboard_fields(
            vk_code=vk_code,
            scan_code=scan_code,
            extended=extended,
            key_name=key_name,
            start_ms=start_ms,
            duration_ms=duration_ms,
        )
        self._push_undo()
        action.vk_code = validated.vk_code
        action.scan_code = validated.scan_code
        action.extended = validated.extended
        action.key_name = validated.key_name
        action.start_ms = validated.start_ms
        action.duration_ms = validated.duration_ms
        self._normalize_keyboard_order()
        return action

    def delete_action(self, action_id: str) -> KeyboardAction:
        self._ensure_unlocked()
        idx, _ = self._find_keyboard_action(action_id)
        self._push_undo()
        return self._document.keyboard_actions.pop(idx)

    def delete_actions(self, action_ids: list[str]) -> list[KeyboardAction]:
        """Remove várias ações de teclado de uma vez (valida tudo antes de mutar)."""
        self._ensure_unlocked()
        unique_ids = list(dict.fromkeys(action_ids))
        if not unique_ids:
            return []

        for aid in unique_ids:
            self._find_keyboard_action(aid)

        self._push_undo()
        id_set = set(unique_ids)
        removed: list[KeyboardAction] = []
        remaining: list[KeyboardAction] = []
        for action in self._document.keyboard_actions:
            if action.id in id_set:
                removed.append(action)
            else:
                remaining.append(action)
        self._document.keyboard_actions = remaining
        return removed

    def delete_actions_by_vk(
        self, vk_code: int, *, extended: bool | None = None
    ) -> list[KeyboardAction]:
        """Remove todas as ocorrências de uma tecla específica (nunca altera mouse)."""
        self._ensure_unlocked()
        target_vk = int(vk_code)
        target_ext = None if extended is None else bool(extended)
        matching = [
            action
            for action in self._document.keyboard_actions
            if action.vk_code == target_vk
            and (target_ext is None or bool(action.extended) == target_ext)
        ]
        if not matching:
            return []

        self._push_undo()
        self._document.keyboard_actions = [
            action
            for action in self._document.keyboard_actions
            if not (
                action.vk_code == target_vk
                and (target_ext is None or bool(action.extended) == target_ext)
            )
        ]
        return matching

    def shift_actions_timing(
        self, action_ids: list[str], delta_ms: int
    ) -> int:
        """Desloca start_ms em ±delta_ms para ações de teclado selecionadas (mouse intocado)."""
        self._ensure_unlocked()
        unique_ids = list(dict.fromkeys(action_ids))
        if not unique_ids or int(delta_ms) == 0:
            return 0

        targets: list[KeyboardAction] = []
        for aid in unique_ids:
            _, action = self._find_keyboard_action(aid)
            targets.append(action)

        self._push_undo()
        shift = int(delta_ms)
        id_set = set(unique_ids)
        for action in self._document.keyboard_actions:
            if action.id in id_set:
                action.start_ms = max(0, min(MAX_EVENT_TIME_MS, action.start_ms + shift))
        self._normalize_keyboard_order()
        return len(targets)

    def shift_wait_actions_timing(
        self, action_ids: Sequence[str], delta_ms: int
    ) -> int:
        """Desloca start_ms em ±delta_ms para WaitActions selecionadas (helper de multi-drag)."""
        self._ensure_unlocked()
        unique_ids = list(dict.fromkeys(action_ids))
        if not unique_ids or int(delta_ms) == 0:
            return 0

        targets: list[WaitAction] = []
        for aid in unique_ids:
            _, wait = self._find_wait_action(aid)
            targets.append(wait)

        self._push_undo()
        shift = int(delta_ms)
        id_set = set(unique_ids)
        for wait in self._document.wait_actions:
            if wait.id in id_set:
                wait.start_ms = max(0, min(MAX_EVENT_TIME_MS, wait.start_ms + shift))
        self._document.wait_actions.sort(key=lambda w: w.start_ms)
        return len(targets)

    def move_action_up(self, action_id: str) -> bool:
        """Move a ação de teclado uma posição para cima trocando start_ms com a vizinha."""
        self._ensure_unlocked()
        return self._move_action(action_id, direction=-1)

    def move_action_down(self, action_id: str) -> bool:
        """Move a ação de teclado uma posição para baixo trocando start_ms com a vizinha."""
        self._ensure_unlocked()
        return self._move_action(action_id, direction=+1)

    def _move_action(self, action_id: str, *, direction: int) -> bool:
        self._ensure_unlocked()
        self._normalize_keyboard_order()
        idx, _ = self._find_keyboard_action(action_id)
        neighbor_idx = idx + direction
        if neighbor_idx < 0 or neighbor_idx >= len(self._document.keyboard_actions):
            return False

        self._push_undo()
        actions = self._document.keyboard_actions
        current = actions[idx]
        neighbor = actions[neighbor_idx]
        # Troca os instantes de início mantendo a duração de cada tecla e o mouse intacto
        current.start_ms, neighbor.start_ms = neighbor.start_ms, current.start_ms
        actions[idx], actions[neighbor_idx] = actions[neighbor_idx], actions[idx]
        return True

    def trim_leading_silence(self) -> int:
        """Desloca toda a macro para que o primeiro evento comece em 0 ms."""
        self._ensure_unlocked()
        starts = [a.start_ms for a in self._document.keyboard_actions]
        starts.extend(ev.timestamp_ms for ev in self._document.mouse_events)
        starts.extend(w.start_ms for w in self._document.wait_actions)
        starts.extend(t.timestamp_ms for t in self._document.text_actions)
        starts.extend(p.timestamp_ms for p in self._document.pixel_wait_actions)
        starts.extend(c.timestamp_ms for c in self._document.call_macro_actions)
        starts.extend(m.time_ms for m in self._document.markers)
        starts.extend(s.start_ms for s in self._document.sub_loops)
        if not starts:
            return 0
        offset = min(starts)
        if offset <= 0:
            return 0

        self._push_undo()
        for action in self._document.keyboard_actions:
            action.start_ms = max(0, action.start_ms - offset)
        for ev in self._document.mouse_events:
            ev.timestamp_ms = max(0, ev.timestamp_ms - offset)
        for wait in self._document.wait_actions:
            wait.start_ms = max(0, wait.start_ms - offset)
        for tx in self._document.text_actions:
            tx.timestamp_ms = max(0, tx.timestamp_ms - offset)
        for px in self._document.pixel_wait_actions:
            px.timestamp_ms = max(0, px.timestamp_ms - offset)
        for cm in self._document.call_macro_actions:
            cm.timestamp_ms = max(0, cm.timestamp_ms - offset)
        for mk in self._document.markers:
            mk.time_ms = max(0, mk.time_ms - offset)
        for sl in self._document.sub_loops:
            sl.start_ms = max(0, sl.start_ms - offset)
            sl.end_ms = max(sl.start_ms + 1, sl.end_ms - offset)
        return offset

    def simplify_mouse_movement(self, epsilon_px: float = 2.0) -> tuple[int, int]:
        """Simplifica trechos contíguos de `move` via RDP em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        simplified, before_count, after_count = preview_simplify_mouse_movement(
            self._document.mouse_events, epsilon_px
        )
        if after_count < before_count:
            self._push_undo()
            self._document.mouse_events = simplified
        return before_count, after_count

    def append_document(
        self,
        extra: MacroDocument,
        *,
        gap_ms: int = 100,
    ) -> None:
        """Anexa eventos e blocos estruturais de `extra` ao final da macro atual em 1 Undo."""
        self._ensure_unlocked()
        if isinstance(gap_ms, bool) or not isinstance(gap_ms, int) or gap_ms < 0:
            raise ValueError(f"gap_ms deve ser inteiro >= 0: {gap_ms!r}")
        if extra.is_empty and not extra.markers and not extra.sub_loops:
            return

        base_offset = (
            0
            if self._document.is_empty
            and not self._document.markers
            and not self._document.sub_loops
            else (self._document.total_duration_ms + gap_ms)
        )
        used_ids = self._existing_ids()

        new_kb_actions: list[KeyboardAction] = []
        for action in extra.keyboard_actions:
            new_id = self._allocate_id("kb", used_ids, action.id)
            new_kb_actions.append(
                KeyboardAction(
                    id=new_id,
                    vk_code=action.vk_code,
                    scan_code=action.scan_code,
                    extended=action.extended,
                    key_name=action.key_name,
                    start_ms=action.start_ms + base_offset,
                    duration_ms=action.duration_ms,
                    editable=True,
                )
            )

        new_ms_events: list[MouseEvent] = []
        for ev in extra.mouse_events:
            new_id = self._allocate_id("ms", used_ids, ev.id)
            new_ms_events.append(
                MouseEvent(
                    id=new_id,
                    event_type=ev.event_type,
                    timestamp_ms=ev.timestamp_ms + base_offset,
                    x=ev.x,
                    y=ev.y,
                    button=ev.button,
                    wheel_delta=ev.wheel_delta,
                    editable=False,
                    coord_mode=ev.coord_mode,
                    rel_x=ev.rel_x,
                    rel_y=ev.rel_y,
                )
            )

        new_text_actions: list[TextAction] = []
        for tx in extra.text_actions:
            new_id = self._allocate_id("tx", used_ids, tx.id)
            cloned_tx = TextAction.from_dict(tx.to_dict())
            cloned_tx.id = new_id
            cloned_tx.timestamp_ms = min(
                MAX_EVENT_TIME_MS, cloned_tx.timestamp_ms + base_offset
            )
            new_text_actions.append(cloned_tx)

        new_pixel_actions: list[PixelWaitAction] = []
        for px in extra.pixel_wait_actions:
            new_id = self._allocate_id("px", used_ids, px.id)
            cloned_px = PixelWaitAction.from_dict(px.to_dict())
            cloned_px.id = new_id
            cloned_px.timestamp_ms = min(
                MAX_EVENT_TIME_MS, cloned_px.timestamp_ms + base_offset
            )
            new_pixel_actions.append(cloned_px)

        new_call_actions: list[CallMacroAction] = []
        for cm in extra.call_macro_actions:
            new_id = self._allocate_id("cm", used_ids, cm.id)
            cloned_cm = CallMacroAction.from_dict(cm.to_dict())
            cloned_cm.id = new_id
            cloned_cm.timestamp_ms = min(
                MAX_EVENT_TIME_MS, cloned_cm.timestamp_ms + base_offset
            )
            new_call_actions.append(cloned_cm)

        new_markers: list[TimelineMarker] = []
        for mk in extra.markers:
            new_id = self._allocate_id("mk", used_ids, mk.id)
            cloned_mk = mk.clone()
            cloned_mk.id = new_id
            cloned_mk.time_ms = min(MAX_EVENT_TIME_MS, cloned_mk.time_ms + base_offset)
            new_markers.append(cloned_mk)

        new_wait_actions: list[WaitAction] = []
        for wt in extra.wait_actions:
            new_id = self._allocate_id("wt", used_ids, wt.id)
            cloned_wt = wt.clone()
            cloned_wt.id = new_id
            cloned_wt.start_ms = min(MAX_EVENT_TIME_MS, cloned_wt.start_ms + base_offset)
            new_wait_actions.append(cloned_wt)

        new_sub_loops: list[SubLoopBlock] = []
        for sl in extra.sub_loops:
            new_start = min(MAX_EVENT_TIME_MS - 1, sl.start_ms + base_offset)
            new_end = min(MAX_EVENT_TIME_MS, sl.end_ms + base_offset)
            if new_start >= new_end:
                continue
            new_id = self._allocate_id("sl", used_ids, sl.id)
            new_sub_loops.append(
                SubLoopBlock(
                    id=new_id,
                    start_ms=new_start,
                    end_ms=new_end,
                    repeats=sl.repeats,
                    label=sl.label,
                )
            )

        self._push_undo()
        self._document.keyboard_actions.extend(new_kb_actions)
        self._document.mouse_events.extend(new_ms_events)
        self._document.text_actions.extend(new_text_actions)
        self._document.pixel_wait_actions.extend(new_pixel_actions)
        self._document.call_macro_actions.extend(new_call_actions)
        self._document.markers.extend(new_markers)
        self._document.wait_actions.extend(new_wait_actions)
        self._document.sub_loops.extend(new_sub_loops)
        self._normalize_all_orders()

    def add_text_action(self, action: TextAction) -> TextAction:
        """Adiciona uma TextAction em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        cloned = TextAction.from_dict(action.to_dict())
        used = self._existing_ids()
        cloned.id = self._allocate_id("tx", used, cloned.id)
        self._push_undo()
        self._document.text_actions.append(cloned)
        self._document.text_actions.sort(key=lambda item: item.timestamp_ms)
        return cloned

    def add_pixel_wait_action(self, action: PixelWaitAction) -> PixelWaitAction:
        """Adiciona uma PixelWaitAction em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        cloned = PixelWaitAction.from_dict(action.to_dict())
        used = self._existing_ids()
        cloned.id = self._allocate_id("px", used, cloned.id)
        self._push_undo()
        self._document.pixel_wait_actions.append(cloned)
        self._document.pixel_wait_actions.sort(key=lambda item: item.timestamp_ms)
        return cloned

    def add_call_macro_action(self, action: CallMacroAction) -> CallMacroAction:
        """Adiciona uma CallMacroAction em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        cloned = CallMacroAction.from_dict(action.to_dict())
        used = self._existing_ids()
        cloned.id = self._allocate_id("cm", used, cloned.id)
        self._push_undo()
        self._document.call_macro_actions.append(cloned)
        self._document.call_macro_actions.sort(key=lambda item: item.timestamp_ms)
        return cloned

    def delete_extra_action(self, action_id: str) -> bool:
        """Remove uma ação extra (text/pixel_wait/call_macro) por ID com Undo atômico."""
        self._ensure_unlocked()
        for attr in ("text_actions", "pixel_wait_actions", "call_macro_actions"):
            items = getattr(self._document, attr)
            for idx, item in enumerate(items):
                if item.id == action_id:
                    self._push_undo()
                    items.pop(idx)
                    return True
        return False

    def set_notes(self, notes: str) -> None:
        """Atualiza as notas da macro em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        if not isinstance(notes, str):
            raise ValueError(f"notes deve ser uma string: {type(notes).__name__}")
        if len(notes) > MAX_NOTES_LENGTH:
            raise ValueError(
                f"notes excede o limite de {MAX_NOTES_LENGTH} caracteres."
            )
        if self._document.notes == notes:
            return
        self._push_undo()
        self._document.notes = notes

    def add_marker(self, marker: TimelineMarker) -> TimelineMarker:
        """Adiciona um TimelineMarker em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        if not isinstance(marker, TimelineMarker):
            raise ValueError("marker deve ser uma instância de TimelineMarker.")
        cloned = marker.clone()
        used = self._existing_ids()
        cloned.id = self._allocate_id("mk", used, cloned.id)
        self._push_undo()
        self._document.markers.append(cloned)
        self._document.markers.sort(key=lambda item: item.time_ms)
        return cloned

    def update_marker(
        self,
        marker_id: str,
        *,
        time_ms: int | None = None,
        label: str | None = None,
        color: str | None = None,
    ) -> TimelineMarker:
        """Atualiza um TimelineMarker existente em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        _, current = self._find_marker(marker_id)
        validated = TimelineMarker(
            id=current.id,
            time_ms=current.time_ms if time_ms is None else time_ms,
            label=current.label if label is None else label,
            color=current.color if color is None else color,
        )
        self._push_undo()
        current.time_ms = validated.time_ms
        current.label = validated.label
        current.color = validated.color
        self._document.markers.sort(key=lambda item: item.time_ms)
        return current

    def delete_marker(self, marker_id: str) -> bool:
        """Remove um TimelineMarker por ID em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        for idx, marker in enumerate(self._document.markers):
            if marker.id == marker_id:
                self._push_undo()
                self._document.markers.pop(idx)
                return True
        return False

    def add_wait_action(self, action: WaitAction) -> WaitAction:
        """Adiciona uma WaitAction em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        if not isinstance(action, WaitAction):
            raise ValueError("action deve ser uma instância de WaitAction.")
        cloned = action.clone()
        used = self._existing_ids()
        cloned.id = self._allocate_id("wt", used, cloned.id)
        self._push_undo()
        self._document.wait_actions.append(cloned)
        self._document.wait_actions.sort(key=lambda item: item.start_ms)
        return cloned

    def update_wait_action(
        self,
        action_id: str,
        *,
        start_ms: int | None = None,
        duration_ms: int | None = None,
        jitter_ms: int | None = None,
        label: str | None = None,
    ) -> WaitAction:
        """Atualiza uma WaitAction existente em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        _, current = self._find_wait_action(action_id)
        validated = WaitAction(
            id=current.id,
            start_ms=current.start_ms if start_ms is None else start_ms,
            duration_ms=current.duration_ms if duration_ms is None else duration_ms,
            jitter_ms=current.jitter_ms if jitter_ms is None else jitter_ms,
            label=current.label if label is None else label,
            editable=True,
        )
        self._push_undo()
        current.start_ms = validated.start_ms
        current.duration_ms = validated.duration_ms
        current.jitter_ms = validated.jitter_ms
        current.label = validated.label
        self._document.wait_actions.sort(key=lambda item: item.start_ms)
        return current

    def delete_wait_action(self, action_id: str) -> bool:
        """Remove uma WaitAction por ID em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        for idx, wait in enumerate(self._document.wait_actions):
            if wait.id == action_id:
                self._push_undo()
                self._document.wait_actions.pop(idx)
                return True
        return False

    def add_sub_loop(self, block: SubLoopBlock) -> SubLoopBlock:
        """Adiciona um SubLoopBlock não-sobreposto em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        if not isinstance(block, SubLoopBlock):
            raise ValueError("block deve ser uma instância de SubLoopBlock.")
        self._validate_sub_loop_no_overlap(block.start_ms, block.end_ms)
        cloned = block.clone()
        used = self._existing_ids()
        cloned.id = self._allocate_id("sl", used, cloned.id)
        self._push_undo()
        self._document.sub_loops.append(cloned)
        self._document.sub_loops.sort(key=lambda item: (item.start_ms, item.end_ms))
        return cloned

    def update_sub_loop(
        self,
        block_id: str,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        repeats: int | None = None,
        label: str | None = None,
    ) -> SubLoopBlock:
        """Atualiza um SubLoopBlock validando não-sobreposição em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        _, current = self._find_sub_loop(block_id)
        validated = SubLoopBlock(
            id=current.id,
            start_ms=current.start_ms if start_ms is None else start_ms,
            end_ms=current.end_ms if end_ms is None else end_ms,
            repeats=current.repeats if repeats is None else repeats,
            label=current.label if label is None else label,
        )
        self._validate_sub_loop_no_overlap(
            validated.start_ms, validated.end_ms, exclude_id=current.id
        )
        self._push_undo()
        current.start_ms = validated.start_ms
        current.end_ms = validated.end_ms
        current.repeats = validated.repeats
        current.label = validated.label
        self._document.sub_loops.sort(key=lambda item: (item.start_ms, item.end_ms))
        return current

    def delete_sub_loop(self, block_id: str) -> bool:
        """Remove um SubLoopBlock por ID em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        for idx, block in enumerate(self._document.sub_loops):
            if block.id == block_id:
                self._push_undo()
                self._document.sub_loops.pop(idx)
                return True
        return False

    def extract_range_document(
        self, start_ms: int, end_ms: int, *, name: str = ""
    ) -> MacroDocument:
        """Extrai o trecho [start_ms, end_ms] normalizado em 0 ms sem mutar o documento."""
        start, end = self._validate_range(start_ms, end_ms)
        doc_name = name.strip() if isinstance(name, str) and name.strip() else f"{self._document.name} (trecho)"

        kb_actions: list[KeyboardAction] = []
        for a in self._document.keyboard_actions:
            if start <= a.start_ms and a.end_ms <= end:
                cloned_kb = a.clone(new_id=True)
                cloned_kb.start_ms = a.start_ms - start
                kb_actions.append(cloned_kb)

        ms_events: list[MouseEvent] = []
        for m in self._document.mouse_events:
            if start <= m.timestamp_ms <= end:
                data = m.to_dict()
                data["id"] = _new_id("ms")
                data["timestamp_ms"] = m.timestamp_ms - start
                ms_events.append(MouseEvent.from_dict(data))

        wt_actions: list[WaitAction] = []
        for w in self._document.wait_actions:
            if start <= w.start_ms and w.end_ms <= end:
                cloned_wt = w.clone(new_id=True)
                cloned_wt.start_ms = w.start_ms - start
                wt_actions.append(cloned_wt)

        markers: list[TimelineMarker] = []
        for mk in self._document.markers:
            if start <= mk.time_ms <= end:
                cloned_mk = mk.clone(new_id=True)
                cloned_mk.time_ms = mk.time_ms - start
                markers.append(cloned_mk)

        sub_loops: list[SubLoopBlock] = []
        for sl in self._document.sub_loops:
            if start <= sl.start_ms and sl.end_ms <= end:
                cloned_sl = sl.clone(new_id=True)
                cloned_sl.start_ms = sl.start_ms - start
                cloned_sl.end_ms = sl.end_ms - start
                sub_loops.append(cloned_sl)

        text_actions: list[TextAction] = []
        for tx in self._document.text_actions:
            if start <= tx.timestamp_ms <= end:
                cloned_tx = TextAction.from_dict(tx.to_dict())
                cloned_tx.id = _new_id("tx")
                cloned_tx.timestamp_ms = tx.timestamp_ms - start
                text_actions.append(cloned_tx)

        pixel_actions: list[PixelWaitAction] = []
        for px in self._document.pixel_wait_actions:
            if start <= px.timestamp_ms <= end:
                cloned_px = PixelWaitAction.from_dict(px.to_dict())
                cloned_px.id = _new_id("px")
                cloned_px.timestamp_ms = px.timestamp_ms - start
                pixel_actions.append(cloned_px)

        call_actions: list[CallMacroAction] = []
        for cm in self._document.call_macro_actions:
            if start <= cm.timestamp_ms <= end:
                cloned_cm = CallMacroAction.from_dict(cm.to_dict())
                cloned_cm.id = _new_id("cm")
                cloned_cm.timestamp_ms = cm.timestamp_ms - start
                call_actions.append(cloned_cm)

        return MacroDocument(
            name=doc_name,
            version=self._document.version,
            capture_filters=CaptureFilters.from_dict(
                self._document.capture_filters.to_dict()
            ),
            keyboard_actions=kb_actions,
            mouse_events=ms_events,
            playback_repeat=1,
            infinite_repeat=False,
            playback_speed=self._document.playback_speed,
            cycle_delay_ms=0,
            playback_activation_mode=self._document.playback_activation_mode,
            humanization=HumanizationConfig.from_dict(
                self._document.humanization.to_dict()
            ),
            tags=list(self._document.tags),
            text_actions=text_actions,
            pixel_wait_actions=pixel_actions,
            call_macro_actions=call_actions,
            markers=markers,
            notes="",
            locked=False,
            sub_loops=sub_loops,
            wait_actions=wt_actions,
        )

    def duplicate_range(
        self, start_ms: int, end_ms: int, *, insert_at_ms: int | None = None
    ) -> int:
        """Duplica o trecho [start_ms, end_ms] em `insert_at_ms` (padrão: end_ms) em 1 Undo."""
        self._ensure_unlocked()
        start, end = self._validate_range(start_ms, end_ms)
        span = end - start
        dest = end if insert_at_ms is None else _require_int(insert_at_ms, "insert_at_ms")
        if not (0 <= dest <= MAX_EVENT_TIME_MS):
            raise ValueError(
                f"insert_at_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {dest}"
            )

        for sl in self._document.sub_loops:
            if sl.start_ms < dest < sl.end_ms:
                raise ValueError(
                    f"insert_at_ms={dest} divide o sub-loop existente "
                    f"'{sl.label or sl.id}' [{sl.start_ms}, {sl.end_ms})."
                )

        src_kb = [a for a in self._document.keyboard_actions if start <= a.start_ms and a.end_ms <= end]
        src_ms = [m for m in self._document.mouse_events if start <= m.timestamp_ms <= end]
        src_wt = [w for w in self._document.wait_actions if start <= w.start_ms and w.end_ms <= end]
        src_mk = [mk for mk in self._document.markers if start <= mk.time_ms <= end]
        src_sl = [sl for sl in self._document.sub_loops if start <= sl.start_ms and sl.end_ms <= end]
        src_tx = [t for t in self._document.text_actions if start <= t.timestamp_ms <= end]
        src_px = [p for p in self._document.pixel_wait_actions if start <= p.timestamp_ms <= end]
        src_cm = [c for c in self._document.call_macro_actions if start <= c.timestamp_ms <= end]

        total = (
            len(src_kb)
            + len(src_ms)
            + len(src_wt)
            + len(src_mk)
            + len(src_sl)
            + len(src_tx)
            + len(src_px)
            + len(src_cm)
        )
        if total == 0:
            return 0

        source_ids: set[str] = set()
        if dest == end:
            source_ids = (
                {a.id for a in src_kb}
                | {m.id for m in src_ms}
                | {w.id for w in src_wt}
                | {mk.id for mk in src_mk}
                | {sl.id for sl in src_sl}
                | {t.id for t in src_tx}
                | {p.id for p in src_px}
                | {c.id for c in src_cm}
            )

        used_ids = self._existing_ids()

        cloned_kb: list[KeyboardAction] = []
        for a in src_kb:
            cloned_a = a.clone()
            cloned_a.id = self._allocate_id("kb", used_ids)
            cloned_a.start_ms = min(MAX_EVENT_TIME_MS, dest + (a.start_ms - start))
            cloned_kb.append(cloned_a)

        cloned_ms: list[MouseEvent] = []
        for m in src_ms:
            data = m.to_dict()
            data["id"] = self._allocate_id("ms", used_ids)
            data["timestamp_ms"] = min(MAX_EVENT_TIME_MS, dest + (m.timestamp_ms - start))
            cloned_ms.append(MouseEvent.from_dict(data))

        cloned_wt: list[WaitAction] = []
        for w in src_wt:
            cloned_w = w.clone()
            cloned_w.id = self._allocate_id("wt", used_ids)
            cloned_w.start_ms = min(MAX_EVENT_TIME_MS, dest + (w.start_ms - start))
            cloned_wt.append(cloned_w)

        cloned_mk: list[TimelineMarker] = []
        for mk in src_mk:
            cloned_m = mk.clone()
            cloned_m.id = self._allocate_id("mk", used_ids)
            cloned_m.time_ms = min(MAX_EVENT_TIME_MS, dest + (mk.time_ms - start))
            cloned_mk.append(cloned_m)

        cloned_sl: list[SubLoopBlock] = []
        for sl in src_sl:
            new_s = min(MAX_EVENT_TIME_MS - 1, dest + (sl.start_ms - start))
            new_e = min(MAX_EVENT_TIME_MS, dest + (sl.end_ms - start))
            if new_s < new_e:
                cloned_sl.append(
                    SubLoopBlock(
                        id=self._allocate_id("sl", used_ids),
                        start_ms=new_s,
                        end_ms=new_e,
                        repeats=sl.repeats,
                        label=sl.label,
                    )
                )

        cloned_tx: list[TextAction] = []
        for tx in src_tx:
            cloned_t = TextAction.from_dict(tx.to_dict())
            cloned_t.id = self._allocate_id("tx", used_ids)
            cloned_t.timestamp_ms = min(MAX_EVENT_TIME_MS, dest + (tx.timestamp_ms - start))
            cloned_tx.append(cloned_t)

        cloned_px: list[PixelWaitAction] = []
        for px in src_px:
            cloned_p = PixelWaitAction.from_dict(px.to_dict())
            cloned_p.id = self._allocate_id("px", used_ids)
            cloned_p.timestamp_ms = min(MAX_EVENT_TIME_MS, dest + (px.timestamp_ms - start))
            cloned_px.append(cloned_p)

        cloned_cm: list[CallMacroAction] = []
        for cm in src_cm:
            cloned_c = CallMacroAction.from_dict(cm.to_dict())
            cloned_c.id = self._allocate_id("cm", used_ids)
            cloned_c.timestamp_ms = min(MAX_EVENT_TIME_MS, dest + (cm.timestamp_ms - start))
            cloned_cm.append(cloned_c)

        self._push_undo()
        for a in self._document.keyboard_actions:
            if a.start_ms >= dest and a.id not in source_ids:
                a.start_ms = min(MAX_EVENT_TIME_MS, a.start_ms + span)
        for m in self._document.mouse_events:
            if m.timestamp_ms >= dest and m.id not in source_ids:
                m.timestamp_ms = min(MAX_EVENT_TIME_MS, m.timestamp_ms + span)
        for w in self._document.wait_actions:
            if w.start_ms >= dest and w.id not in source_ids:
                w.start_ms = min(MAX_EVENT_TIME_MS, w.start_ms + span)
        for mk in self._document.markers:
            if mk.time_ms >= dest and mk.id not in source_ids:
                mk.time_ms = min(MAX_EVENT_TIME_MS, mk.time_ms + span)
        for sl in self._document.sub_loops:
            if sl.start_ms >= dest and sl.id not in source_ids:
                new_s = min(MAX_EVENT_TIME_MS - 1, sl.start_ms + span)
                new_e = min(MAX_EVENT_TIME_MS, sl.end_ms + span)
                sl.start_ms = new_s
                sl.end_ms = max(new_s + 1, new_e)
        for tx in self._document.text_actions:
            if tx.timestamp_ms >= dest and tx.id not in source_ids:
                tx.timestamp_ms = min(MAX_EVENT_TIME_MS, tx.timestamp_ms + span)
        for px in self._document.pixel_wait_actions:
            if px.timestamp_ms >= dest and px.id not in source_ids:
                px.timestamp_ms = min(MAX_EVENT_TIME_MS, px.timestamp_ms + span)
        for cm in self._document.call_macro_actions:
            if cm.timestamp_ms >= dest and cm.id not in source_ids:
                cm.timestamp_ms = min(MAX_EVENT_TIME_MS, cm.timestamp_ms + span)

        self._document.keyboard_actions.extend(cloned_kb)
        self._document.mouse_events.extend(cloned_ms)
        self._document.wait_actions.extend(cloned_wt)
        self._document.markers.extend(cloned_mk)
        self._document.sub_loops.extend(cloned_sl)
        self._document.text_actions.extend(cloned_tx)
        self._document.pixel_wait_actions.extend(cloned_px)
        self._document.call_macro_actions.extend(cloned_cm)
        self._normalize_all_orders()
        return (
            len(cloned_kb)
            + len(cloned_ms)
            + len(cloned_wt)
            + len(cloned_mk)
            + len(cloned_sl)
            + len(cloned_tx)
            + len(cloned_px)
            + len(cloned_cm)
        )

    def cut_range(
        self, start_ms: int, end_ms: int, *, close_gap: bool = True
    ) -> int:
        """Remove itens inteiramente dentro de [start_ms, end_ms] em 1 Undo (compactação opcional)."""
        self._ensure_unlocked()
        start, end = self._validate_range(start_ms, end_ms)
        span = end - start

        rem_kb = [a for a in self._document.keyboard_actions if not (start <= a.start_ms and a.end_ms <= end)]
        rem_ms = [m for m in self._document.mouse_events if not (start <= m.timestamp_ms <= end)]
        rem_wt = [w for w in self._document.wait_actions if not (start <= w.start_ms and w.end_ms <= end)]
        rem_mk = [mk for mk in self._document.markers if not (start <= mk.time_ms <= end)]
        rem_sl = [sl for sl in self._document.sub_loops if not (start <= sl.start_ms and sl.end_ms <= end)]
        rem_tx = [t for t in self._document.text_actions if not (start <= t.timestamp_ms <= end)]
        rem_px = [p for p in self._document.pixel_wait_actions if not (start <= p.timestamp_ms <= end)]
        rem_cm = [c for c in self._document.call_macro_actions if not (start <= c.timestamp_ms <= end)]

        removed_count = (
            (len(self._document.keyboard_actions) - len(rem_kb))
            + (len(self._document.mouse_events) - len(rem_ms))
            + (len(self._document.wait_actions) - len(rem_wt))
            + (len(self._document.markers) - len(rem_mk))
            + (len(self._document.sub_loops) - len(rem_sl))
            + (len(self._document.text_actions) - len(rem_tx))
            + (len(self._document.pixel_wait_actions) - len(rem_px))
            + (len(self._document.call_macro_actions) - len(rem_cm))
        )

        has_after = bool(close_gap) and (
            any(a.start_ms > end for a in rem_kb)
            or any(m.timestamp_ms > end for m in rem_ms)
            or any(w.start_ms > end for w in rem_wt)
            or any(mk.time_ms > end for mk in rem_mk)
            or any(sl.start_ms > end for sl in rem_sl)
            or any(t.timestamp_ms > end for t in rem_tx)
            or any(p.timestamp_ms > end for p in rem_px)
            or any(c.timestamp_ms > end for c in rem_cm)
        )
        if removed_count == 0 and not has_after:
            return 0

        self._push_undo()
        self._document.keyboard_actions = rem_kb
        self._document.mouse_events = rem_ms
        self._document.wait_actions = rem_wt
        self._document.markers = rem_mk
        self._document.sub_loops = rem_sl
        self._document.text_actions = rem_tx
        self._document.pixel_wait_actions = rem_px
        self._document.call_macro_actions = rem_cm

        if close_gap:
            for a in self._document.keyboard_actions:
                if a.start_ms > end:
                    a.start_ms = max(0, a.start_ms - span)
            for m in self._document.mouse_events:
                if m.timestamp_ms > end:
                    m.timestamp_ms = max(0, m.timestamp_ms - span)
            for w in self._document.wait_actions:
                if w.start_ms > end:
                    w.start_ms = max(0, w.start_ms - span)
            for mk in self._document.markers:
                if mk.time_ms > end:
                    mk.time_ms = max(0, mk.time_ms - span)
            for sl in self._document.sub_loops:
                if sl.start_ms > end:
                    sl.start_ms = max(0, sl.start_ms - span)
                    sl.end_ms = max(sl.start_ms + 1, sl.end_ms - span)
            for tx in self._document.text_actions:
                if tx.timestamp_ms > end:
                    tx.timestamp_ms = max(0, tx.timestamp_ms - span)
            for px in self._document.pixel_wait_actions:
                if px.timestamp_ms > end:
                    px.timestamp_ms = max(0, px.timestamp_ms - span)
            for cm in self._document.call_macro_actions:
                if cm.timestamp_ms > end:
                    cm.timestamp_ms = max(0, cm.timestamp_ms - span)

        self._normalize_all_orders()
        return removed_count

    def insert_chord(
        self,
        keys: Sequence[tuple[int, int, bool, str]],
        *,
        start_ms: int,
        duration_ms: int = 80,
    ) -> list[KeyboardAction]:
        """Insere um acorde simultâneo (mesmo start_ms) em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        if not keys:
            raise ValueError("keys não pode ser vazio.")
        start = _require_int(start_ms, "start_ms")
        dur = _require_int(duration_ms, "duration_ms")
        used_ids = self._existing_ids()
        created: list[KeyboardAction] = []
        for entry in keys:
            if len(entry) != 4:
                raise ValueError(
                    f"Cada tecla do acorde deve ser (vk_code, scan_code, extended, key_name): {entry!r}"
                )
            vk_code, scan_code, extended, key_name = entry
            action = self._validate_keyboard_fields(
                vk_code=vk_code,
                scan_code=scan_code,
                extended=extended,
                key_name=key_name,
                start_ms=start,
                duration_ms=dur,
            )
            action.id = self._allocate_id("kb", used_ids)
            created.append(action)

        self._push_undo()
        self._document.keyboard_actions.extend(created)
        self._normalize_keyboard_order()
        return created

    def insert_text_actions(
        self,
        text: str,
        *,
        start_ms: int,
        key_duration_ms: int = 40,
        gap_ms: int = 25,
    ) -> list[KeyboardAction]:
        """Converte texto ASCII em sequência de KeyboardActions (com Shift automático) em 1 Undo."""
        self._ensure_unlocked()
        if not isinstance(text, str):
            raise ValueError(f"text deve ser uma string: {type(text).__name__}")
        start = _require_int(start_ms, "start_ms")
        key_dur = _require_int(key_duration_ms, "key_duration_ms")
        gap = _require_int(gap_ms, "gap_ms")
        if not (0 <= start <= MAX_EVENT_TIME_MS):
            raise ValueError(f"start_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {start}")
        if not (1 <= key_dur <= MAX_EVENT_TIME_MS):
            raise ValueError(f"key_duration_ms fora do intervalo [1..{MAX_EVENT_TIME_MS}]: {key_dur}")
        if not (0 <= gap <= MAX_EVENT_TIME_MS):
            raise ValueError(f"gap_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {gap}")

        used_ids = self._existing_ids()
        created: list[KeyboardAction] = []
        cursor_ms = start
        shift_name = get_static_key_name(_SHIFT_VK) or "LShift"

        for ch in text:
            if ch == "\r":
                continue
            vk_code, needs_shift, key_name = _resolve_char_to_key(ch)
            clamped_start = min(MAX_EVENT_TIME_MS, cursor_ms)
            if needs_shift:
                shift_action = self._validate_keyboard_fields(
                    vk_code=_SHIFT_VK,
                    scan_code=_SHIFT_SCAN,
                    extended=False,
                    key_name=shift_name,
                    start_ms=clamped_start,
                    duration_ms=key_dur,
                )
                shift_action.id = self._allocate_id("kb", used_ids)
                created.append(shift_action)
            key_action = self._validate_keyboard_fields(
                vk_code=vk_code,
                scan_code=0,
                extended=False,
                key_name=key_name,
                start_ms=clamped_start,
                duration_ms=key_dur,
            )
            key_action.id = self._allocate_id("kb", used_ids)
            created.append(key_action)
            cursor_ms = min(MAX_EVENT_TIME_MS, cursor_ms + key_dur + gap)

        if not created:
            return []

        self._push_undo()
        self._document.keyboard_actions.extend(created)
        self._normalize_keyboard_order()
        return created

    def staircase_actions(
        self,
        action_ids: Sequence[str],
        *,
        step_ms: int,
        from_end: bool = False,
    ) -> int:
        """Alinha KeyboardActions selecionadas em escada sequencial em 1 passo atômico de Undo."""
        self._ensure_unlocked()
        step = _require_int(step_ms, "step_ms")
        if step < 0 or step > MAX_EVENT_TIME_MS:
            raise ValueError(f"step_ms fora do intervalo [0..{MAX_EVENT_TIME_MS}]: {step}")

        unique_ids = list(dict.fromkeys(action_ids))
        targets: list[KeyboardAction] = []
        for aid in unique_ids:
            _, action = self._find_keyboard_action(aid)
            targets.append(action)

        if len(targets) <= 1:
            return 0

        targets.sort(key=lambda a: (a.start_ms, a.id))
        self._push_undo()
        prev = targets[0]
        for curr in targets[1:]:
            base = prev.end_ms if from_end else prev.start_ms
            curr.start_ms = min(MAX_EVENT_TIME_MS, base + step)
            prev = curr
        self._normalize_keyboard_order()
        return len(targets)

    def stretch_actions(
        self,
        action_ids: Sequence[str],
        *,
        factor: float,
    ) -> int:
        """Estica proporcionalmente offsets relativos e durações de KeyboardActions em 1 Undo."""
        self._ensure_unlocked()
        if isinstance(factor, bool) or not isinstance(factor, (int, float)):
            raise ValueError(f"factor inválido: {factor!r}")
        factor_f = float(factor)
        if not math.isfinite(factor_f) or not (
            _MIN_STRETCH_FACTOR <= factor_f <= _MAX_STRETCH_FACTOR
        ):
            raise ValueError(
                f"factor fora do intervalo [{_MIN_STRETCH_FACTOR}..{_MAX_STRETCH_FACTOR}]: {factor_f}"
            )

        unique_ids = list(dict.fromkeys(action_ids))
        targets: list[KeyboardAction] = []
        for aid in unique_ids:
            _, action = self._find_keyboard_action(aid)
            targets.append(action)

        if not targets:
            return 0

        anchor = min(a.start_ms for a in targets)
        self._push_undo()
        for action in targets:
            rel = action.start_ms - anchor
            action.start_ms = min(MAX_EVENT_TIME_MS, max(0, anchor + round(rel * factor_f)))
            action.duration_ms = min(MAX_EVENT_TIME_MS, max(1, round(action.duration_ms * factor_f)))
        self._normalize_keyboard_order()
        return len(targets)

    def get_timeline(
        self, *, keyboard_only: bool = False, search_query: str = ""
    ) -> list[TimelineItem]:
        """Retorna os itens da timeline ordenados cronologicamente com filtro opcional."""
        self._normalize_keyboard_order()
        query = search_query.strip().lower()

        indexed_items: list[tuple[int, int, int, TimelineItem]] = []
        for order, action in enumerate(self._document.keyboard_actions):
            if query and query not in action.key_name.lower():
                continue
            indexed_items.append(
                (
                    action.start_ms,
                    0,
                    order,
                    TimelineItem(
                        item_id=action.id,
                        category="keyboard",
                        label=action.key_name,
                        start_ms=action.start_ms,
                        duration_ms=action.duration_ms,
                        editable=True,
                        is_live=False,
                        keyboard_action=action,
                    ),
                )
            )

        for order, wait in enumerate(self._document.wait_actions):
            label = (
                f"{wait.label} ({wait.duration_ms} ms)"
                if wait.label
                else f"Wait ({wait.duration_ms} ms)"
            )
            if query and query not in f"{label} wait espera".lower():
                continue
            indexed_items.append(
                (
                    wait.start_ms,
                    1,
                    order,
                    TimelineItem(
                        item_id=wait.id,
                        category="wait",
                        label=label,
                        start_ms=wait.start_ms,
                        duration_ms=wait.duration_ms,
                        editable=True,
                        is_live=False,
                        wait_action=wait,
                    ),
                )
            )

        if not keyboard_only:
            for order, ev in enumerate(self._document.mouse_events):
                desc = ev.describe()
                if query and query not in desc.lower():
                    continue
                indexed_items.append(
                    (
                        ev.timestamp_ms,
                        2,
                        order,
                        TimelineItem(
                            item_id=ev.id,
                            category="mouse",
                            label=desc,
                            start_ms=ev.timestamp_ms,
                            duration_ms=None,
                            editable=False,
                            is_live=False,
                            mouse_event=ev,
                        ),
                    )
                )

        indexed_items.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
        return [entry[3] for entry in indexed_items]
