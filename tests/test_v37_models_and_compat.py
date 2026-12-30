"""Testes unitarios dos modelos v3.7.0, validacoes e retrocompatibilidade."""

from __future__ import annotations

import pytest

from macker.models import (
    MAX_EVENT_TIME_MS,
    MAX_MARKER_LABEL_LENGTH,
    MAX_NOTES_LENGTH,
    MAX_SUB_LOOP_REPEATS,
    AppConfig,
    CallMacroAction,
    CaptureFilters,
    HumanizationConfig,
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


def _make_full_v37_document() -> MacroDocument:
    return MacroDocument(
        name="Macro Completa v3.7",
        version="3.7",
        capture_filters=CaptureFilters(
            record_keyboard=True,
            record_mouse_buttons=True,
            record_mouse_movement=False,
            mouse_move_throttle_ms=25,
        ),
        playback_repeat=3,
        infinite_repeat=False,
        playback_speed=1.5,
        cycle_delay_ms=250,
        playback_activation_mode="hold",
        humanization=HumanizationConfig(
            speed_variance_pct=5.0,
            key_duration_jitter_ms=10,
            cycle_delay_jitter_ms=50,
            smooth_mouse_curves=True,
            curve_steps=8,
            mouse_position_jitter_px=3,
            action_pause_min_ms=5,
            action_pause_max_ms=20,
        ),
        tags=["rpg", "craft"],
        keyboard_actions=[
            KeyboardAction(
                id="kb-1",
                vk_code=0x41,
                scan_code=0x1E,
                extended=False,
                key_name="A",
                start_ms=100,
                duration_ms=80,
            )
        ],
        mouse_events=[
            MouseEvent(
                id="ms-1",
                event_type="down",
                timestamp_ms=200,
                x=150,
                y=260,
                button="left",
                coord_mode="window_relative",
                rel_x=10,
                rel_y=20,
            ),
            MouseEvent(
                id="ms-2",
                event_type="up",
                timestamp_ms=250,
                x=150,
                y=260,
                button="left",
            ),
        ],
        text_actions=[
            TextAction(
                id="tx-1",
                text="Ola mundo",
                timestamp_ms=300,
                char_delay_ms=20,
                char_jitter_ms=5,
                press_enter_after=True,
            )
        ],
        pixel_wait_actions=[
            PixelWaitAction(
                id="px-1",
                condition=PixelCondition(
                    x=100,
                    y=120,
                    color_hex="#00ff88",
                    tolerance=12,
                    match_mode="equal",
                    coord_mode="window_relative",
                    rel_x=15,
                    rel_y=25,
                ),
                timestamp_ms=400,
                timeout_ms=3000,
                poll_interval_ms=40,
                on_timeout="skip",
            )
        ],
        call_macro_actions=[
            CallMacroAction(
                id="cm-1",
                macro_path="sub/helper.macker.json",
                timestamp_ms=500,
                repeat=2,
                speed=1.25,
            )
        ],
        markers=[
            TimelineMarker(id="mk-2", time_ms=900, label="Fim", color="#ef4444"),
            TimelineMarker(id="mk-1", time_ms=50, label="Inicio", color="#22c55e"),
        ],
        notes="Notas detalhadas da macro.\nSegunda linha.",
        locked=True,
        sub_loops=[
            SubLoopBlock(id="sl-2", start_ms=600, end_ms=800, repeats=3, label="Combo"),
            SubLoopBlock(id="sl-1", start_ms=100, end_ms=400, repeats=2, label="Abertura"),
        ],
        wait_actions=[
            WaitAction(id="wt-2", start_ms=750, duration_ms=150, jitter_ms=25, label="Respiro"),
            WaitAction(id="wt-1", start_ms=260, duration_ms=100, jitter_ms=0, label="Pausa 1"),
        ],
    )


def test_timeline_marker_roundtrip_and_clone() -> None:
    marker = TimelineMarker(id="mk-abc", time_ms=1234, label="  Checkpoint  ", color="#3b82f6")
    assert marker.label == "Checkpoint"
    assert marker.color == "#3B82F6"

    restored = TimelineMarker.from_dict(marker.to_dict())
    assert restored == marker

    same_id = marker.clone(new_id=False)
    assert same_id == marker
    assert same_id is not marker

    new_id = marker.clone(new_id=True)
    assert new_id.id != marker.id
    assert new_id.time_ms == marker.time_ms
    assert new_id.label == marker.label
    assert new_id.color == marker.color

    default_color = TimelineMarker.from_dict({"time_ms": 10, "label": "X", "color": None})
    assert default_color.color == "#3B82F6"


def test_wait_action_roundtrip_clone_and_properties() -> None:
    wait = WaitAction(
        id="wt-abc",
        start_ms=500,
        duration_ms=250,
        jitter_ms=30,
        label="  Aguardar cooldown  ",
        editable=False,
    )
    assert wait.editable is True
    assert wait.end_ms == 750
    assert wait.label == "Aguardar cooldown"

    payload = wait.to_dict()
    assert payload["editable"] is True
    restored = WaitAction.from_dict(payload)
    assert restored == wait

    cloned = wait.clone(new_id=True)
    assert cloned.id != wait.id
    assert cloned.start_ms == wait.start_ms
    assert cloned.duration_ms == wait.duration_ms
    assert cloned.jitter_ms == wait.jitter_ms
    assert cloned.label == wait.label

    null_defaults = WaitAction.from_dict(
        {"start_ms": 0, "duration_ms": 10, "jitter_ms": None, "label": None}
    )
    assert null_defaults.jitter_ms == 0
    assert null_defaults.label == ""


def test_sub_loop_block_roundtrip_clone_and_properties() -> None:
    loop = SubLoopBlock(id="sl-abc", start_ms=100, end_ms=550, repeats=4, label="  Loop A  ")
    assert loop.duration_ms == 450
    assert loop.label == "Loop A"

    restored = SubLoopBlock.from_dict(loop.to_dict())
    assert restored == loop

    cloned = loop.clone(new_id=True)
    assert cloned.id != loop.id
    assert cloned.start_ms == loop.start_ms
    assert cloned.end_ms == loop.end_ms
    assert cloned.repeats == loop.repeats
    assert cloned.label == loop.label

    null_defaults = SubLoopBlock.from_dict(
        {"start_ms": 10, "end_ms": 50, "repeats": None, "label": None}
    )
    assert null_defaults.repeats == 2
    assert null_defaults.label == ""


def test_macro_document_full_v36_and_v37_roundtrip() -> None:
    doc = _make_full_v37_document()
    assert [m.id for m in doc.markers] == ["mk-1", "mk-2"]
    assert [s.id for s in doc.sub_loops] == ["sl-1", "sl-2"]
    assert [w.id for w in doc.wait_actions] == ["wt-1", "wt-2"]

    payload = doc.to_dict()
    for key in (
        "text_actions",
        "pixel_wait_actions",
        "call_macro_actions",
        "markers",
        "notes",
        "locked",
        "sub_loops",
        "wait_actions",
    ):
        assert key in payload

    restored = MacroDocument.from_dict(payload)
    assert restored.name == doc.name
    assert restored.version == doc.version
    assert restored.capture_filters == doc.capture_filters
    assert restored.playback_repeat == doc.playback_repeat
    assert restored.infinite_repeat == doc.infinite_repeat
    assert restored.playback_speed == doc.playback_speed
    assert restored.cycle_delay_ms == doc.cycle_delay_ms
    assert restored.playback_activation_mode == doc.playback_activation_mode
    assert restored.humanization == doc.humanization
    assert restored.tags == doc.tags
    assert restored.keyboard_actions == doc.keyboard_actions
    assert restored.mouse_events == doc.mouse_events
    assert restored.text_actions == doc.text_actions
    assert restored.pixel_wait_actions == doc.pixel_wait_actions
    assert restored.call_macro_actions == doc.call_macro_actions
    assert restored.markers == doc.markers
    assert restored.notes == doc.notes
    assert restored.locked is True
    assert restored.sub_loops == doc.sub_loops
    assert restored.wait_actions == doc.wait_actions
    assert restored.total_duration_ms == 900
    assert restored.is_empty is False


def test_legacy_macro_document_retrocompat_and_clean_to_dict() -> None:
    legacy_missing = {
        "version": "2.0",
        "name": "Macro Legada",
        "keyboard_actions": [
            {"vk_code": 0x42, "scan_code": 0x30, "key_name": "B", "start_ms": 0, "duration_ms": 50}
        ],
        "mouse_events": [],
    }
    doc = MacroDocument.from_dict(legacy_missing)
    assert doc.text_actions == []
    assert doc.pixel_wait_actions == []
    assert doc.call_macro_actions == []
    assert doc.markers == []
    assert doc.notes == ""
    assert doc.locked is False
    assert doc.sub_loops == []
    assert doc.wait_actions == []

    emitted = doc.to_dict()
    for omitted in (
        "tags",
        "text_actions",
        "pixel_wait_actions",
        "call_macro_actions",
        "markers",
        "notes",
        "locked",
        "sub_loops",
        "wait_actions",
    ):
        assert omitted not in emitted

    legacy_nulls = {
        "version": "3.6",
        "name": "Macro com Nulls",
        "keyboard_actions": None,
        "mouse_events": None,
        "text_actions": None,
        "pixel_wait_actions": None,
        "call_macro_actions": None,
        "markers": None,
        "notes": None,
        "locked": None,
        "sub_loops": None,
        "wait_actions": None,
    }
    doc_nulls = MacroDocument.from_dict(legacy_nulls)
    assert doc_nulls.is_empty is True
    assert doc_nulls.markers == []
    assert doc_nulls.notes == ""
    assert doc_nulls.locked is False
    assert doc_nulls.sub_loops == []
    assert doc_nulls.wait_actions == []

    wait_only = MacroDocument(wait_actions=[WaitAction(start_ms=10, duration_ms=120)])
    assert wait_only.is_empty is False
    assert wait_only.total_duration_ms == 130


@pytest.mark.parametrize(
    "bad_color",
    ["", "3B82F6", "#FFF", "#12345G", "#12345678", "blue", None, 123],
)
def test_timeline_marker_color_validation(bad_color: object) -> None:
    with pytest.raises(ValueError):
        TimelineMarker(time_ms=0, label="Teste", color=bad_color)  # type: ignore[arg-type]


def test_length_and_range_validations() -> None:
    max_label = "x" * MAX_MARKER_LABEL_LENGTH
    assert TimelineMarker(time_ms=0, label=max_label).label == max_label
    assert WaitAction(start_ms=0, duration_ms=10, label=max_label).label == max_label
    assert SubLoopBlock(start_ms=0, end_ms=10, label=max_label).label == max_label

    too_long_label = "x" * (MAX_MARKER_LABEL_LENGTH + 1)
    with pytest.raises(ValueError):
        TimelineMarker(time_ms=0, label=too_long_label)
    with pytest.raises(ValueError):
        TimelineMarker(time_ms=0, label="   ")
    with pytest.raises(ValueError):
        WaitAction(start_ms=0, duration_ms=10, label=too_long_label)
    with pytest.raises(ValueError):
        SubLoopBlock(start_ms=0, end_ms=10, label=too_long_label)

    with pytest.raises(ValueError):
        WaitAction(start_ms=0, duration_ms=0)
    with pytest.raises(ValueError):
        WaitAction(start_ms=0, duration_ms=10, jitter_ms=-1)
    with pytest.raises(ValueError):
        WaitAction(start_ms=0, duration_ms=10, jitter_ms=60_001)
    with pytest.raises(ValueError):
        WaitAction(start_ms=MAX_EVENT_TIME_MS + 1, duration_ms=10)

    max_notes = "n" * MAX_NOTES_LENGTH
    assert MacroDocument(notes=max_notes).notes == max_notes
    with pytest.raises(ValueError):
        MacroDocument(notes="n" * (MAX_NOTES_LENGTH + 1))
    with pytest.raises(ValueError):
        MacroDocument(notes=123)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        MacroDocument(locked="true")  # type: ignore[arg-type]

    assert SubLoopBlock(start_ms=0, end_ms=10, repeats=1).repeats == 1
    assert SubLoopBlock(start_ms=0, end_ms=10, repeats=MAX_SUB_LOOP_REPEATS).repeats == MAX_SUB_LOOP_REPEATS
    for bad_repeats in (0, -1, MAX_SUB_LOOP_REPEATS + 1, True):
        with pytest.raises(ValueError):
            SubLoopBlock(start_ms=0, end_ms=10, repeats=bad_repeats)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        SubLoopBlock(start_ms=100, end_ms=100, repeats=2)
    with pytest.raises(ValueError):
        SubLoopBlock(start_ms=200, end_ms=100, repeats=2)
    with pytest.raises(ValueError):
        SubLoopBlock(start_ms=0, end_ms=MAX_EVENT_TIME_MS + 1, repeats=2)


def test_unified_id_dedup_across_all_eight_collections() -> None:
    dup_id = "shared-id"
    doc = MacroDocument(
        keyboard_actions=[
            KeyboardAction(id=dup_id, vk_code=0x41, scan_code=0x1E, key_name="A", start_ms=0, duration_ms=50)
        ],
        mouse_events=[
            MouseEvent(id=dup_id, event_type="move", timestamp_ms=10, x=10, y=20)
        ],
        text_actions=[
            TextAction(id=dup_id, text="hi", timestamp_ms=20)
        ],
        pixel_wait_actions=[
            PixelWaitAction(
                id=dup_id,
                condition=PixelCondition(x=1, y=2, color_hex="#112233"),
                timestamp_ms=30,
            )
        ],
        call_macro_actions=[
            CallMacroAction(id=dup_id, macro_path="helper.macker.json", timestamp_ms=40)
        ],
        markers=[
            TimelineMarker(id=dup_id, time_ms=50, label="M1")
        ],
        wait_actions=[
            WaitAction(id=dup_id, start_ms=60, duration_ms=40)
        ],
        sub_loops=[
            SubLoopBlock(id=dup_id, start_ms=0, end_ms=100, repeats=2)
        ],
    )
    all_ids = [
        doc.keyboard_actions[0].id,
        doc.mouse_events[0].id,
        doc.text_actions[0].id,
        doc.pixel_wait_actions[0].id,
        doc.call_macro_actions[0].id,
        doc.markers[0].id,
        doc.wait_actions[0].id,
        doc.sub_loops[0].id,
    ]
    assert len(set(all_ids)) == 8
    assert all(bool(item_id) for item_id in all_ids)


def test_mouse_event_editable_always_false() -> None:
    ev_direct = MouseEvent(
        event_type="down",
        timestamp_ms=10,
        x=50,
        y=60,
        button="left",
        editable=True,
    )
    assert ev_direct.editable is False
    assert ev_direct.to_dict()["editable"] is False

    ev_from_json = MouseEvent.from_dict(
        {
            "id": "ms-edit",
            "event_type": "move",
            "timestamp_ms": 20,
            "x": 100,
            "y": 200,
            "editable": True,
        }
    )
    assert ev_from_json.editable is False


def test_app_config_inspector_visible_roundtrip_and_default() -> None:
    default_cfg = AppConfig()
    assert default_cfg.inspector_visible is False
    assert default_cfg.to_dict()["inspector_visible"] is False

    missing_cfg = AppConfig.from_dict({"theme": "dark"})
    assert missing_cfg.inspector_visible is False

    null_cfg = AppConfig.from_dict({"inspector_visible": None})
    assert null_cfg.inspector_visible is False

    enabled_cfg = AppConfig(inspector_visible=True)
    restored = AppConfig.from_dict(enabled_cfg.to_dict())
    assert restored.inspector_visible is True
