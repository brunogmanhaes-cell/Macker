"""Serviço de edição completa restrita ao teclado com Undo/Redo, lote e proteção do mouse."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from macker.models import KeyboardAction, MacroDocument, MouseEvent

_MAX_HISTORY = 100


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
    """Aplica edições completas em KeyboardAction mantendo MouseEvent estritamente imutável."""

    def __init__(self, document: MacroDocument | None = None) -> None:
        self._document = document or MacroDocument()
        self._undo_stack: list[tuple[list[KeyboardAction], list[MouseEvent]]] = []
        self._redo_stack: list[tuple[list[KeyboardAction], list[MouseEvent]]] = []
        self._dirty = False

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

    def mark_saved(self) -> None:
        self._dirty = False

    def set_document(self, document: MacroDocument, *, dirty: bool = False) -> None:
        self._document = document
        self._normalize_keyboard_order()
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._dirty = dirty

    def _snapshot(self) -> tuple[list[KeyboardAction], list[MouseEvent]]:
        kb_copy = [a.clone() for a in self._document.keyboard_actions]
        ms_copy = [MouseEvent.from_dict(m.to_dict()) for m in self._document.mouse_events]
        return kb_copy, ms_copy

    def _push_undo(self) -> None:
        self._undo_stack.append(self._snapshot())
        if len(self._undo_stack) > _MAX_HISTORY:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._dirty = True

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        self._redo_stack.append(self._snapshot())
        kb_prev, ms_prev = self._undo_stack.pop()
        self._document.keyboard_actions = kb_prev
        self._document.mouse_events = ms_prev
        self._dirty = True
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self._undo_stack.append(self._snapshot())
        kb_next, ms_next = self._redo_stack.pop()
        self._document.keyboard_actions = kb_next
        self._document.mouse_events = ms_next
        self._dirty = True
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
        if start_ms < 0:
            raise ValueError("start_ms deve ser >= 0.")
        if duration_ms < 1:
            raise ValueError("duration_ms deve ser >= 1.")

        self._push_undo()
        action = KeyboardAction(
            vk_code=vk_code,
            scan_code=scan_code,
            extended=extended,
            key_name=key_name,
            start_ms=start_ms,
            duration_ms=duration_ms,
        )
        self._document.keyboard_actions.append(action)
        self._normalize_keyboard_order()
        return action

    def duplicate_action(
        self, action_id: str, *, offset_ms: int = 50
    ) -> KeyboardAction:
        _, original = self._find_keyboard_action(action_id)
        self._push_undo()
        copy = original.clone(new_id=True)
        copy.start_ms = max(0, original.start_ms + int(offset_ms))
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
        self._push_undo()
        action.vk_code = int(vk_code)
        action.scan_code = int(scan_code)
        action.extended = bool(extended)
        action.key_name = str(key_name)
        return action

    def update_timing(
        self,
        action_id: str,
        *,
        start_ms: int,
        duration_ms: int,
    ) -> KeyboardAction:
        if start_ms < 0:
            raise ValueError("start_ms deve ser >= 0.")
        if duration_ms < 1:
            raise ValueError("duration_ms deve ser >= 1.")

        _, action = self._find_keyboard_action(action_id)
        self._push_undo()
        action.start_ms = int(start_ms)
        action.duration_ms = int(duration_ms)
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
        if start_ms < 0:
            raise ValueError("start_ms deve ser >= 0.")
        if duration_ms < 1:
            raise ValueError("duration_ms deve ser >= 1.")

        _, action = self._find_keyboard_action(action_id)
        self._push_undo()
        action.vk_code = int(vk_code)
        action.scan_code = int(scan_code)
        action.extended = bool(extended)
        action.key_name = str(key_name)
        action.start_ms = int(start_ms)
        action.duration_ms = int(duration_ms)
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

    def delete_actions_by_vk(self, vk_code: int) -> list[KeyboardAction]:
        """Remove todas as ocorrências de uma tecla específica (nunca altera mouse)."""
        target_vk = int(vk_code)
        matching = [
            action
            for action in self._document.keyboard_actions
            if action.vk_code == target_vk
        ]
        if not matching:
            return []

        self._push_undo()
        self._document.keyboard_actions = [
            action
            for action in self._document.keyboard_actions
            if action.vk_code != target_vk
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
                action.start_ms = max(0, action.start_ms + shift)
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
