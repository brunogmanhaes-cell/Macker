"""Testes unitários do MacroEditorService v2.0 (Undo/Redo, lote, trim e proteção do mouse)."""

from __future__ import annotations

import pytest

from macker.core.editor import (
    EventNotFoundError,
    MacroEditorService,
    ReadOnlyEventError,
)
from macker.models import KeyboardAction, MacroDocument, MouseEvent


def _sample_document() -> MacroDocument:
    return MacroDocument(
        name="MacroTeste",
        keyboard_actions=[
            KeyboardAction(
                id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=200, duration_ms=1000
            ),
            KeyboardAction(
                id="kb-2", vk_code=0x20, scan_code=57, key_name="Space", start_ms=500, duration_ms=80
            ),
            KeyboardAction(
                id="kb-3", vk_code=0x45, scan_code=18, key_name="E", start_ms=800, duration_ms=120
            ),
        ],
        mouse_events=[
            MouseEvent(id="ms-1", event_type="move", timestamp_ms=350, x=500, y=400),
            MouseEvent(id="ms-2", event_type="down", timestamp_ms=650, x=520, y=410, button="left"),
        ],
    )


def test_change_key_and_update_timing_preserves_mouse_events() -> None:
    editor = MacroEditorService(_sample_document())

    editor.change_key("kb-3", vk_code=0x46, scan_code=33, extended=False, key_name="F")
    editor.update_timing("kb-3", start_ms=400, duration_ms=250)

    kb_3 = editor.get_keyboard_action("kb-3")
    assert kb_3.key_name == "F"
    assert kb_3.start_ms == 400
    assert kb_3.duration_ms == 250
    assert [a.id for a in editor.document.keyboard_actions] == ["kb-1", "kb-3", "kb-2"]
    assert [(m.id, m.timestamp_ms) for m in editor.document.mouse_events] == [
        ("ms-1", 350),
        ("ms-2", 650),
    ]


def test_undo_redo_and_batch_delete_keyboard_only() -> None:
    editor = MacroEditorService(_sample_document())
    assert editor.is_dirty is False
    assert editor.can_undo is False

    # Exclusão em lote de duas teclas
    removed = editor.delete_actions(["kb-2", "kb-3"])
    assert [a.id for a in removed] == ["kb-2", "kb-3"]
    assert [a.id for a in editor.document.keyboard_actions] == ["kb-1"]
    assert editor.is_dirty is True
    assert editor.can_undo is True

    # Desfazer restaura ambas
    assert editor.undo() is True
    assert [a.id for a in editor.document.keyboard_actions] == ["kb-1", "kb-2", "kb-3"]
    assert editor.can_redo is True

    # Refazer remove novamente
    assert editor.redo() is True
    assert [a.id for a in editor.document.keyboard_actions] == ["kb-1"]

    # Tentar excluir em lote contendo 1 evento de mouse falha atomicamente sem apagar nada
    editor.undo()
    with pytest.raises(ReadOnlyEventError):
        editor.delete_actions(["kb-1", "ms-1"])
    assert len(editor.document.keyboard_actions) == 3


def test_trim_leading_silence_and_undo() -> None:
    editor = MacroEditorService(_sample_document())
    trimmed = editor.trim_leading_silence()
    assert trimmed == 200
    assert [a.start_ms for a in editor.document.keyboard_actions] == [0, 300, 600]
    assert [m.timestamp_ms for m in editor.document.mouse_events] == [150, 450]

    # Desfazer restaura timestamps originais
    assert editor.undo() is True
    assert [a.start_ms for a in editor.document.keyboard_actions] == [200, 500, 800]
    assert [m.timestamp_ms for m in editor.document.mouse_events] == [350, 650]


def test_reorder_swaps_start_ms_without_touching_mouse() -> None:
    editor = MacroEditorService(_sample_document())

    assert editor.move_action_up("kb-3") is True
    assert [(a.id, a.start_ms, a.duration_ms) for a in editor.document.keyboard_actions] == [
        ("kb-1", 200, 1000),
        ("kb-3", 500, 120),
        ("kb-2", 800, 80),
    ]
    assert [m.timestamp_ms for m in editor.document.mouse_events] == [350, 650]

    assert editor.move_action_down("kb-3") is True
    assert [a.id for a in editor.document.keyboard_actions] == ["kb-1", "kb-2", "kb-3"]
    assert editor.move_action_up("kb-1") is False
    assert editor.move_action_down("kb-3") is False


def test_mouse_events_are_strictly_read_only() -> None:
    editor = MacroEditorService(_sample_document())

    with pytest.raises(ReadOnlyEventError):
        editor.change_key("ms-1", vk_code=0x41, scan_code=30, extended=False, key_name="A")
    with pytest.raises(ReadOnlyEventError):
        editor.update_timing("ms-1", start_ms=0, duration_ms=10)
    with pytest.raises(ReadOnlyEventError):
        editor.delete_action("ms-2")
    with pytest.raises(ReadOnlyEventError):
        editor.move_action_up("ms-1")
    with pytest.raises(ReadOnlyEventError):
        editor.move_action_down("ms-2")
    with pytest.raises(EventNotFoundError):
        editor.delete_action("inexistente")


def test_timeline_filter_keyboard_only_hides_mouse_without_deleting() -> None:
    editor = MacroEditorService(_sample_document())

    full = editor.get_timeline(keyboard_only=False)
    assert [(item.item_id, item.editable) for item in full] == [
        ("kb-1", True),
        ("ms-1", False),
        ("kb-2", True),
        ("ms-2", False),
        ("kb-3", True),
    ]
    kb_only = editor.get_timeline(keyboard_only=True)
    assert [item.item_id for item in kb_only] == ["kb-1", "kb-2", "kb-3"]
    assert len(editor.document.mouse_events) == 2


def test_delete_actions_by_vk_shift_timing_and_search_query() -> None:
    doc = _sample_document()
    doc.keyboard_actions.append(
        KeyboardAction(
            id="kb-4", vk_code=0x20, scan_code=57, key_name="Space", start_ms=900, duration_ms=60
        )
    )
    editor = MacroEditorService(doc)

    # Busca por tecla filtra visualmente sem alterar o documento
    filtered = editor.get_timeline(keyboard_only=False, search_query="space")
    assert [item.item_id for item in filtered] == ["kb-2", "kb-4"]

    # Deslocar início em ±ms para teclas selecionadas (mouse intocado + clamp em 0)
    shifted = editor.shift_actions_timing(["kb-1", "kb-3"], -300)
    assert shifted == 2
    assert editor.get_keyboard_action("kb-1").start_ms == 0
    assert editor.get_keyboard_action("kb-3").start_ms == 500
    assert [m.timestamp_ms for m in editor.document.mouse_events] == [350, 650]

    # Tentar deslocar evento de mouse lança ReadOnlyEventError
    with pytest.raises(ReadOnlyEventError):
        editor.shift_actions_timing(["kb-1", "ms-1"], 100)

    # Remover todas as ocorrências de Space (kb-2 e kb-4) e desfazer
    removed = editor.delete_actions_by_vk(0x20)
    assert len(removed) == 2
    assert [a.id for a in editor.document.keyboard_actions] == ["kb-1", "kb-3"]
    assert len(editor.document.mouse_events) == 2

    assert editor.undo() is True
    assert len(editor.document.keyboard_actions) == 4
