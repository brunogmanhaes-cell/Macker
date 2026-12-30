"""Serviço de edição completa restrita ao teclado com Undo/Redo, lote e proteção do mouse."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from macker.core.mouse_simplify import preview_simplify_mouse_movement
from macker.models import (
    MAX_EVENT_TIME_MS,
    ActivationMode,
    CallMacroAction,
    CaptureFilters,
    HumanizationConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    PixelWaitAction,
    TextAction,
)
from macker.models.events import _new_id

_MAX_HISTORY = 100


@dataclass(slots=True)
class _EditorSnapshot:
    keyboard_actions: list[KeyboardAction]
    mouse_events: list[MouseEvent]
    text_actions: list[TextAction]
    pixel_wait_actions: list[PixelWaitAction]
    call_macro_actions: list[CallMacroAction]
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


class ReadOnlyEventError(PermissionError):
    """Lançada quando há tentativa de alterar, mover ou excluir um evento de mouse."""


class EventNotFoundError(KeyError):
    """Lançada quando o ID informado não existe no documento da macro."""


@dataclass(frozen=True)
class TimelineItem:
    """Linha unificada para exibição cronológica na tabela virtualizada do editor."""

    item_id: str
    category: Literal["keyboard", "mouse"]
    label: str
    start_ms: int
    duration_ms: int | None
    editable: bool
    is_live: bool = False
    keyboard_action: KeyboardAction | None = None
    mouse_event: MouseEvent | None = None


class MacroEditorService:
    """Aplica edições completas em KeyboardAction mantendo MouseEvent estritamente somente leitura.

    Observação: `trim_leading_silence()` é a única operação global que desloca
    uniformemente `timestamp_ms` de mouse junto com o início da macro.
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

    def mark_dirty(self) -> None:
        self._dirty = True
        self._saved_undo_depth = None

    def mark_saved(self) -> None:
        self._dirty = False
        self._saved_undo_depth = len(self._undo_stack)

    def set_document(self, document: MacroDocument, *, dirty: bool = False) -> None:
        self._document = document
        self._normalize_keyboard_order()
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._dirty = bool(dirty)
        self._saved_undo_depth = None if self._dirty else 0

    def replace_document_undoable(
        self, document: MacroDocument, *, dirty: bool = True
    ) -> None:
        """Substitui o documento atual preservando o estado anterior na pilha de Undo."""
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
        self._document.playback_repeat = document.playback_repeat
        self._document.infinite_repeat = document.infinite_repeat
        self._document.playback_speed = document.playback_speed
        self._document.cycle_delay_ms = document.cycle_delay_ms
        self._document.playback_activation_mode = document.playback_activation_mode
        self._document.humanization = HumanizationConfig.from_dict(
            document.humanization.to_dict()
        )
        self._document.tags = list(document.tags)
        self._normalize_keyboard_order()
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

    def _normalize_keyboard_order(self) -> None:
        # Sort estável preserva a ordem relativa definida pelo usuário em empates de start_ms
        self._document.keyboard_actions.sort(key=lambda action: action.start_ms)

    def get_keyboard_action(self, action_id: str) -> KeyboardAction:
        _, action = self._find_keyboard_action(action_id)
        return action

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
        idx, _ = self._find_keyboard_action(action_id)
        self._push_undo()
        return self._document.keyboard_actions.pop(idx)

    def delete_actions(self, action_ids: list[str]) -> list[KeyboardAction]:
        """Remove várias ações de teclado de uma vez (valida tudo antes de mutar)."""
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

    def move_action_up(self, action_id: str) -> bool:
        """Move a ação de teclado uma posição para cima trocando start_ms com a vizinha."""
        return self._move_action(action_id, direction=-1)

    def move_action_down(self, action_id: str) -> bool:
        """Move a ação de teclado uma posição para baixo trocando start_ms com a vizinha."""
        return self._move_action(action_id, direction=+1)

    def _move_action(self, action_id: str, *, direction: int) -> bool:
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
        starts = [a.start_ms for a in self._document.keyboard_actions]
        starts.extend(ev.timestamp_ms for ev in self._document.mouse_events)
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
        return offset

    def simplify_mouse_movement(self, epsilon_px: float = 2.0) -> tuple[int, int]:
        """Simplifica trechos contíguos de `move` via RDP em 1 passo atômico de Undo."""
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
        """Anexa eventos de `extra` ao final da macro atual em 1 passo atômico de Undo."""
        if isinstance(gap_ms, bool) or not isinstance(gap_ms, int) or gap_ms < 0:
            raise ValueError(f"gap_ms deve ser inteiro >= 0: {gap_ms!r}")
        if extra.is_empty:
            return

        base_offset = (
            0
            if self._document.is_empty
            else (self._document.total_duration_ms + gap_ms)
        )
        used_ids = (
            {a.id for a in self._document.keyboard_actions}
            | {m.id for m in self._document.mouse_events}
            | {t.id for t in self._document.text_actions}
            | {p.id for p in self._document.pixel_wait_actions}
            | {c.id for c in self._document.call_macro_actions}
        )

        new_kb_actions: list[KeyboardAction] = []
        for action in extra.keyboard_actions:
            new_id = action.id
            if not new_id or new_id in used_ids:
                new_id = _new_id("kb")
                while new_id in used_ids:
                    new_id = _new_id("kb")
            used_ids.add(new_id)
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
            new_id = ev.id
            if not new_id or new_id in used_ids:
                new_id = _new_id("ms")
                while new_id in used_ids:
                    new_id = _new_id("ms")
            used_ids.add(new_id)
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
            new_id = tx.id
            if not new_id or new_id in used_ids:
                new_id = _new_id("tx")
                while new_id in used_ids:
                    new_id = _new_id("tx")
            used_ids.add(new_id)
            cloned_tx = TextAction.from_dict(tx.to_dict())
            cloned_tx.id = new_id
            cloned_tx.timestamp_ms = min(
                MAX_EVENT_TIME_MS, cloned_tx.timestamp_ms + base_offset
            )
            new_text_actions.append(cloned_tx)

        new_pixel_actions: list[PixelWaitAction] = []
        for px in extra.pixel_wait_actions:
            new_id = px.id
            if not new_id or new_id in used_ids:
                new_id = _new_id("px")
                while new_id in used_ids:
                    new_id = _new_id("px")
            used_ids.add(new_id)
            cloned_px = PixelWaitAction.from_dict(px.to_dict())
            cloned_px.id = new_id
            cloned_px.timestamp_ms = min(
                MAX_EVENT_TIME_MS, cloned_px.timestamp_ms + base_offset
            )
            new_pixel_actions.append(cloned_px)

        new_call_actions: list[CallMacroAction] = []
        for cm in extra.call_macro_actions:
            new_id = cm.id
            if not new_id or new_id in used_ids:
                new_id = _new_id("cm")
                while new_id in used_ids:
                    new_id = _new_id("cm")
            used_ids.add(new_id)
            cloned_cm = CallMacroAction.from_dict(cm.to_dict())
            cloned_cm.id = new_id
            cloned_cm.timestamp_ms = min(
                MAX_EVENT_TIME_MS, cloned_cm.timestamp_ms + base_offset
            )
            new_call_actions.append(cloned_cm)

        self._push_undo()
        self._document.keyboard_actions.extend(new_kb_actions)
        self._document.mouse_events.extend(new_ms_events)
        self._document.text_actions.extend(new_text_actions)
        self._document.pixel_wait_actions.extend(new_pixel_actions)
        self._document.call_macro_actions.extend(new_call_actions)
        self._normalize_keyboard_order()
        self._document.mouse_events.sort(key=lambda item: item.timestamp_ms)
        self._document.text_actions.sort(key=lambda item: item.timestamp_ms)
        self._document.pixel_wait_actions.sort(key=lambda item: item.timestamp_ms)
        self._document.call_macro_actions.sort(key=lambda item: item.timestamp_ms)

    def _existing_ids(self) -> set[str]:
        return (
            {a.id for a in self._document.keyboard_actions}
            | {m.id for m in self._document.mouse_events}
            | {t.id for t in self._document.text_actions}
            | {p.id for p in self._document.pixel_wait_actions}
            | {c.id for c in self._document.call_macro_actions}
        )

    def add_text_action(self, action: TextAction) -> TextAction:
        """Adiciona uma TextAction em 1 passo atômico de Undo."""
        cloned = TextAction.from_dict(action.to_dict())
        used = self._existing_ids()
        if not cloned.id or cloned.id in used:
            cloned.id = _new_id("tx")
            while cloned.id in used:
                cloned.id = _new_id("tx")
        self._push_undo()
        self._document.text_actions.append(cloned)
        self._document.text_actions.sort(key=lambda item: item.timestamp_ms)
        return cloned

    def add_pixel_wait_action(self, action: PixelWaitAction) -> PixelWaitAction:
        """Adiciona uma PixelWaitAction em 1 passo atômico de Undo."""
        cloned = PixelWaitAction.from_dict(action.to_dict())
        used = self._existing_ids()
        if not cloned.id or cloned.id in used:
            cloned.id = _new_id("px")
            while cloned.id in used:
                cloned.id = _new_id("px")
        self._push_undo()
        self._document.pixel_wait_actions.append(cloned)
        self._document.pixel_wait_actions.sort(key=lambda item: item.timestamp_ms)
        return cloned

    def add_call_macro_action(self, action: CallMacroAction) -> CallMacroAction:
        """Adiciona uma CallMacroAction em 1 passo atômico de Undo."""
        cloned = CallMacroAction.from_dict(action.to_dict())
        used = self._existing_ids()
        if not cloned.id or cloned.id in used:
            cloned.id = _new_id("cm")
            while cloned.id in used:
                cloned.id = _new_id("cm")
        self._push_undo()
        self._document.call_macro_actions.append(cloned)
        self._document.call_macro_actions.sort(key=lambda item: item.timestamp_ms)
        return cloned

    def delete_extra_action(self, action_id: str) -> bool:
        """Remove uma ação extra (text/pixel_wait/call_macro) por ID com Undo atômico."""
        for attr in ("text_actions", "pixel_wait_actions", "call_macro_actions"):
            items = getattr(self._document, attr)
            for idx, item in enumerate(items):
                if item.id == action_id:
                    self._push_undo()
                    items.pop(idx)
                    return True
        return False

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

        if not keyboard_only:
            for order, ev in enumerate(self._document.mouse_events):
                desc = ev.describe()
                if query and query not in desc.lower():
                    continue
                indexed_items.append(
                    (
                        ev.timestamp_ms,
                        1,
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
