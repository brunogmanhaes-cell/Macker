"""Testes unitarios do MacroEditorService v3.7.0, bloqueio e Undo/Redo atomico."""

from __future__ import annotations

import pytest

from macker.core.editor import (
    LockedMacroError,
    MacroEditorService,
    ReadOnlyEventError,
)
from macker.models import (
    CallMacroAction,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    PixelCondition,
    PixelWaitAction,
    SubLoopBlock,
    TextAction,
    TimelineMarker,
    WaitAction,
)


def _make_sample_editor() -> MacroEditorService:
    doc = MacroDocument(
        name="Base",
        keyboard_actions=[
            KeyboardAction(id="kb-1", vk_code=0x41, scan_code=0x1E, key_name="A", start_ms=100, duration_ms=50),
            KeyboardAction(id="kb-2", vk_code=0x42, scan_code=0x30, key_name="B", start_ms=200, duration_ms=60),
            KeyboardAction(id="kb-3", vk_code=0x43, scan_code=0x2E, key_name="C", start_ms=400, duration_ms=40),
        ],
        mouse_events=[
            MouseEvent(id="ms-1", event_type="move", timestamp_ms=120, x=10, y=10),
            MouseEvent(id="ms-2", event_type="move", timestamp_ms=150, x=20, y=10),
            MouseEvent(id="ms-3", event_type="move", timestamp_ms=180, x=30, y=10),
            MouseEvent(id="ms-4", event_type="down", timestamp_ms=450, x=30, y=10, button="left"),
        ],
        text_actions=[TextAction(id="tx-1", text="hi", timestamp_ms=110)],
        pixel_wait_actions=[
            PixelWaitAction(
                id="px-1",
                condition=PixelCondition(x=5, y=5, color_hex="#FFFFFF"),
                timestamp_ms=210,
            )
        ],
        call_macro_actions=[
            CallMacroAction(id="cm-1", macro_path="sub.macker.json", timestamp_ms=310)
        ],
        markers=[TimelineMarker(id="mk-1", time_ms=100, label="Inicio")],
        wait_actions=[WaitAction(id="wt-1", start_ms=260, duration_ms=90, label="Pausa")],
        sub_loops=[SubLoopBlock(id="sl-1", start_ms=100, end_ms=300, repeats=2, label="Loop")],
        notes="Nota inicial",
    )
    return MacroEditorService(doc)


def test_locked_macro_blocks_all_mutators_and_allows_safe_ops() -> None:
    assert issubclass(LockedMacroError, PermissionError)
    editor = _make_sample_editor()
    editor.mark_saved()
    assert not editor.is_dirty

    editor.set_locked(True)
    assert editor.document.locked is True
    assert editor.is_dirty is True
    assert not editor.can_undo

    extra_doc = MacroDocument(
        keyboard_actions=[
            KeyboardAction(vk_code=0x44, scan_code=0x20, key_name="D", start_ms=0, duration_ms=40)
        ]
    )
    mutator_calls = [
        lambda: editor.undo(),
        lambda: editor.redo(),
        lambda: editor.replace_document_undoable(extra_doc),
        lambda: editor.add_keyboard_action(
            vk_code=0x44, scan_code=0x20, extended=False, key_name="D", start_ms=0, duration_ms=40
        ),
        lambda: editor.duplicate_action("kb-1"),
        lambda: editor.change_key(
            "kb-1", vk_code=0x44, scan_code=0x20, extended=False, key_name="D"
        ),
        lambda: editor.update_timing("kb-1", start_ms=120, duration_ms=60),
        lambda: editor.update_keyboard_action(
            "kb-1", vk_code=0x44, scan_code=0x20, extended=False, key_name="D", start_ms=120, duration_ms=60
        ),
        lambda: editor.delete_action("kb-1"),
        lambda: editor.delete_actions(["kb-1"]),
        lambda: editor.delete_actions_by_vk(0x41),
        lambda: editor.shift_actions_timing(["kb-1"], 20),
        lambda: editor.shift_wait_actions_timing(["wt-1"], 20),
        lambda: editor.move_action_up("kb-2"),
        lambda: editor.move_action_down("kb-1"),
        lambda: editor.trim_leading_silence(),
        lambda: editor.simplify_mouse_movement(2.0),
        lambda: editor.append_document(extra_doc),
        lambda: editor.add_text_action(TextAction(text="abc", timestamp_ms=50)),
        lambda: editor.add_pixel_wait_action(
            PixelWaitAction(condition=PixelCondition(x=1, y=1, color_hex="#000000"), timestamp_ms=50)
        ),
        lambda: editor.add_call_macro_action(
            CallMacroAction(macro_path="a.macker.json", timestamp_ms=50)
        ),
        lambda: editor.delete_extra_action("tx-1"),
        lambda: editor.set_notes("Alterada"),
        lambda: editor.add_marker(TimelineMarker(time_ms=50, label="Novo")),
        lambda: editor.update_marker("mk-1", label="Editado"),
        lambda: editor.delete_marker("mk-1"),
        lambda: editor.add_wait_action(WaitAction(start_ms=50, duration_ms=100)),
        lambda: editor.update_wait_action("wt-1", duration_ms=200),
        lambda: editor.delete_wait_action("wt-1"),
        lambda: editor.add_sub_loop(SubLoopBlock(start_ms=500, end_ms=600, repeats=2)),
        lambda: editor.update_sub_loop("sl-1", repeats=3),
        lambda: editor.delete_sub_loop("sl-1"),
        lambda: editor.duplicate_range(100, 300),
        lambda: editor.cut_range(100, 300),
        lambda: editor.insert_chord([(0x11, 0x1D, False, "LCtrl"), (0x43, 0x2E, False, "C")], start_ms=0),
        lambda: editor.insert_text_actions("abc", start_ms=0),
        lambda: editor.staircase_actions(["kb-1", "kb-2"], step_ms=50),
        lambda: editor.stretch_actions(["kb-1", "kb-2"], factor=2.0),
    ]

    for call in mutator_calls:
        with pytest.raises(LockedMacroError, match="bloqueada"):
            call()

    # Operacoes permitidas com locked=True
    extracted = editor.extract_range_document(100, 300, name="Trecho")
    assert extracted.name == "Trecho"
    assert extracted.locked is False
    assert extracted.keyboard_actions[0].start_ms == 0

    editor.set_locked(False)
    assert editor.document.locked is False
    editor.set_notes("Agora editavel")
    assert editor.document.notes == "Agora editavel"

    # set_document continua permitido mesmo quando travado
    editor.set_locked(True)
    editor.set_document(MacroDocument(name="Nova", locked=False), dirty=False)
    assert editor.document.name == "Nova"
    assert editor.document.locked is False
    assert editor.is_dirty is False


def test_atomic_undo_redo_for_notes_markers_waits_and_sub_loops() -> None:
    editor = MacroEditorService(MacroDocument(name="Notas"))

    # Notas
    editor.set_notes("Ola")
    assert editor.document.notes == "Ola"
    editor.set_notes("Ola")
    assert editor.undo() is True
    assert editor.document.notes == ""
    assert editor.undo() is False
    assert editor.redo() is True
    assert editor.document.notes == "Ola"

    # Marcadores
    mk = editor.add_marker(TimelineMarker(time_ms=500, label="Ponto A", color="#10B981"))
    assert len(editor.document.markers) == 1
    editor.update_marker(mk.id, time_ms=250, label="Ponto B", color="#EF4444")
    assert editor.document.markers[0].time_ms == 250
    assert editor.document.markers[0].label == "Ponto B"
    assert editor.undo() is True
    assert editor.document.markers[0].label == "Ponto A"
    assert editor.undo() is True
    assert editor.document.markers == []
    assert editor.redo() is True
    assert len(editor.document.markers) == 1
    assert editor.delete_marker(mk.id) is True
    assert editor.document.markers == []
    assert editor.undo() is True
    assert len(editor.document.markers) == 1

    # Waits
    wt = editor.add_wait_action(WaitAction(start_ms=100, duration_ms=200, jitter_ms=10, label="W1"))
    assert len(editor.document.wait_actions) == 1
    editor.update_wait_action(wt.id, start_ms=300, duration_ms=400, jitter_ms=20, label="W2")
    assert editor.document.wait_actions[0].label == "W2"
    assert editor.undo() is True
    assert editor.document.wait_actions[0].label == "W1"
    assert editor.delete_wait_action(wt.id) is True
    assert editor.document.wait_actions == []
    assert editor.undo() is True
    assert len(editor.document.wait_actions) == 1

    # Sub-loops com validacao de nao-sobreposicao
    sl1 = editor.add_sub_loop(SubLoopBlock(start_ms=100, end_ms=300, repeats=2, label="S1"))
    sl2 = editor.add_sub_loop(SubLoopBlock(start_ms=300, end_ms=500, repeats=3, label="S2"))
    with pytest.raises(ValueError, match="sobrep"):
        editor.add_sub_loop(SubLoopBlock(start_ms=250, end_ms=350, repeats=2))
    with pytest.raises(ValueError, match="sobrep"):
        editor.update_sub_loop(sl2.id, start_ms=299)

    editor.update_sub_loop(sl1.id, repeats=5, label="S1+")
    assert editor.get_sub_loop(sl1.id).repeats == 5
    assert editor.undo() is True
    assert editor.get_sub_loop(sl1.id).repeats == 2
    assert editor.delete_sub_loop(sl2.id) is True
    assert len(editor.document.sub_loops) == 1
    assert editor.undo() is True
    assert len(editor.document.sub_loops) == 2


def test_atomic_undo_redo_for_range_operations() -> None:
    editor = _make_sample_editor()
    original_snapshot = editor.document.to_dict()

    # extract_range_document nao muta e normaliza para 0 ms
    extracted = editor.extract_range_document(100, 300, name="Exportado")
    assert editor.document.to_dict() == original_snapshot
    assert not editor.can_undo
    assert extracted.name == "Exportado"
    assert [a.start_ms for a in extracted.keyboard_actions] == [0, 100]
    assert [m.timestamp_ms for m in extracted.mouse_events] == [20, 50, 80]
    assert [mk.time_ms for mk in extracted.markers] == [0]
    assert [sl.start_ms for sl in extracted.sub_loops] == [0]

    # duplicate_range em 1 Undo atomico:
    # 2 kb (kb-1, kb-2) + 3 ms (ms-1..3) + 1 tx (tx-1) + 1 px (px-1) + 1 mk (mk-1) + 1 sl (sl-1) = 9
    count = editor.duplicate_range(100, 300)
    assert count == 9
    assert editor.undo() is True
    assert editor.document.to_dict() == original_snapshot
    assert editor.redo() is True
    assert len(editor.document.keyboard_actions) == 5

    # Undo volta ao original para testar cut_range
    assert editor.undo() is True
    removed = editor.cut_range(100, 300, close_gap=True)
    assert removed > 0
    # kb-3 estava em 400 ms; com span=200 compactado deve ir para 200 ms
    assert [a.key_name for a in editor.document.keyboard_actions] == ["C"]
    assert editor.document.keyboard_actions[0].start_ms == 200
    assert editor.document.mouse_events[0].timestamp_ms == 250
    assert editor.undo() is True
    assert editor.document.to_dict() == original_snapshot

    # cut_range sem close_gap preserva tempos posteriores
    editor.cut_range(100, 300, close_gap=False)
    assert editor.document.keyboard_actions[0].start_ms == 400
    assert editor.undo() is True
    assert editor.document.to_dict() == original_snapshot

    # duplicate_range dividindo um sub-loop existente deve falhar
    with pytest.raises(ValueError, match="divide o sub-loop"):
        editor.duplicate_range(100, 200, insert_at_ms=250)


def test_insert_chord_and_insert_text_actions_atomic_undo() -> None:
    editor = MacroEditorService(MacroDocument(name="Acordes"))

    chord = editor.insert_chord(
        [
            (0x11, 0x1D, False, "LCtrl"),
            (0x10, 0x2A, False, "LShift"),
            (0x1B, 0x01, False, "Esc"),
        ],
        start_ms=250,
        duration_ms=90,
    )
    assert len(chord) == 3
    assert all(a.start_ms == 250 and a.duration_ms == 90 for a in chord)
    assert editor.undo() is True
    assert editor.document.keyboard_actions == []
    assert editor.redo() is True
    assert len(editor.document.keyboard_actions) == 3

    # Texto com maiuscula, simbolo shifted, espaco, tab e enter
    editor2 = MacroEditorService(MacroDocument(name="Texto"))
    created = editor2.insert_text_actions("A!\n\t ", start_ms=100, key_duration_ms=40, gap_ms=20)
    # 'A' (Shift+A), '!' (Shift+1), '\n' (Enter), '\t' (Tab), ' ' (Space) => 7 acoes
    assert len(created) == 7
    assert created[0].vk_code == 0xA0  # LShift
    assert created[1].vk_code == ord("A")
    assert created[0].start_ms == created[1].start_ms == 100
    assert created[2].vk_code == 0xA0  # LShift
    assert created[3].vk_code == 0x31  # '1' para '!'
    assert created[2].start_ms == created[3].start_ms == 160
    assert created[4].vk_code == 0x0D  # Enter
    assert created[4].start_ms == 220
    assert created[5].vk_code == 0x09  # Tab
    assert created[5].start_ms == 280
    assert created[6].vk_code == 0x20  # Space
    assert created[6].start_ms == 340

    assert editor2.undo() is True
    assert editor2.document.keyboard_actions == []
    assert editor2.redo() is True
    assert len(editor2.document.keyboard_actions) == 7


def test_staircase_and_stretch_atomic_undo_and_reject_mouse_event() -> None:
    editor = _make_sample_editor()

    # Rejeicao de MouseEvent com ReadOnlyEventError
    with pytest.raises(ReadOnlyEventError):
        editor.staircase_actions(["kb-1", "ms-1"], step_ms=50)
    with pytest.raises(ReadOnlyEventError):
        editor.stretch_actions(["kb-1", "ms-4"], factor=1.5)

    # Staircase a partir do start_ms
    before_stair = editor.document.to_dict()
    assert editor.staircase_actions(["kb-1", "kb-2", "kb-3"], step_ms=75, from_end=False) == 3
    assert [a.start_ms for a in editor.document.keyboard_actions] == [100, 175, 250]
    assert editor.undo() is True
    assert editor.document.to_dict() == before_stair

    # Staircase a partir do end_ms
    assert editor.staircase_actions(["kb-1", "kb-2", "kb-3"], step_ms=20, from_end=True) == 3
    # kb-1: 100..150 -> kb-2: 170..230 -> kb-3: 250..290
    assert [a.start_ms for a in editor.document.keyboard_actions] == [100, 170, 250]
    assert editor.undo() is True
    assert editor.document.to_dict() == before_stair

    # Stretch 2.0x preservando ancora em 100 ms
    assert editor.stretch_actions(["kb-1", "kb-2", "kb-3"], factor=2.0) == 3
    assert [(a.start_ms, a.duration_ms) for a in editor.document.keyboard_actions] == [
        (100, 100),
        (300, 120),
        (700, 80),
    ]
    assert editor.undo() is True
    assert editor.document.to_dict() == before_stair
    assert editor.redo() is True
    assert [(a.start_ms, a.duration_ms) for a in editor.document.keyboard_actions] == [
        (100, 100),
        (300, 120),
        (700, 80),
    ]

    for bad_factor in (0.1, 5.0, True, float("nan")):
        with pytest.raises(ValueError):
            editor.stretch_actions(["kb-1"], factor=bad_factor)  # type: ignore[arg-type]


def test_timeline_item_wait_category_and_search() -> None:
    editor = _make_sample_editor()
    all_items = editor.get_timeline()
    wait_items = [item for item in all_items if item.category == "wait"]
    assert len(wait_items) == 1
    assert wait_items[0].item_id == "wt-1"
    assert wait_items[0].editable is True
    assert wait_items[0].duration_ms == 90
    assert wait_items[0].wait_action is not None

    by_wait = editor.get_timeline(search_query="wait")
    assert [item.item_id for item in by_wait] == ["wt-1"]

    by_espera = editor.get_timeline(search_query="ESPERA")
    assert [item.item_id for item in by_espera] == ["wt-1"]

    kb_only = editor.get_timeline(keyboard_only=True)
    assert any(item.category == "wait" for item in kb_only)
    assert not any(item.category == "mouse" for item in kb_only)
