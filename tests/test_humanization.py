"""Testes da Fase 3 (v3.2.0): Humanização Avançada Opt-In (1.9)."""

from __future__ import annotations

import math
import random

import pytest

from macker.core.editor import MacroEditorService
from macker.core.player import MacroPlayerService, build_schedule
from macker.models import (
    HumanizationConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    TargetWindowConfig,
)


class _RecordingBackend:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def key_down(self, vk: int, sc: int, ext: bool = False) -> None:
        self.calls.append(("key_down", vk, sc, ext))

    def key_up(self, vk: int, sc: int, ext: bool = False) -> None:
        self.calls.append(("key_up", vk, sc, ext))

    def mouse_move(self, x: int, y: int) -> None:
        self.calls.append(("mouse_move", x, y))

    def mouse_down(self, btn: str, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_down", btn, x, y))

    def mouse_up(self, btn: str, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_up", btn, x, y))

    def mouse_wheel(self, delta: int, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_wheel", delta, x, y))


def _sample_doc(*, humanization: HumanizationConfig | None = None) -> MacroDocument:
    return MacroDocument(
        name="HumTest",
        keyboard_actions=[
            KeyboardAction(id="k1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100)
        ],
        mouse_events=[
            MouseEvent(id="m1", event_type="move", timestamp_ms=0, x=100, y=100),
            MouseEvent(id="m2", event_type="down", timestamp_ms=200, x=500, y=300, button="left"),
            MouseEvent(id="m3", event_type="up", timestamp_ms=250, x=500, y=300, button="left"),
        ],
        humanization=humanization or HumanizationConfig(),
    )


def test_humanization_defaults_bit_for_bit_identical_to_deterministic_player() -> None:
    doc = _sample_doc()
    assert doc.humanization.is_active is False

    s1 = build_schedule(doc)
    s2 = build_schedule(doc, rng=random.Random(999))
    assert s1 == s2

    b1 = _RecordingBackend()
    b2 = _RecordingBackend()
    MacroPlayerService(b1, clock=lambda: 0.0, wait_fn=lambda _t, _e: True, use_high_res_timer=False).play_blocking(doc)
    MacroPlayerService(
        b2, clock=lambda: 0.0, wait_fn=lambda _t, _e: True, use_high_res_timer=False, rng=random.Random(42)
    ).play_blocking(doc)
    assert b1.calls == b2.calls


def test_humanization_config_clamps_and_rejects_invalid_types() -> None:
    cfg = HumanizationConfig(
        speed_variance_pct=99.0,
        key_duration_jitter_ms=500,
        cycle_delay_jitter_ms=99999,
        smooth_mouse_curves=True,
        curve_steps=1,
    )
    assert cfg.speed_variance_pct == 30.0
    assert cfg.key_duration_jitter_ms == 100
    assert cfg.cycle_delay_jitter_ms == 5000
    assert cfg.curve_steps == 2
    assert cfg.is_active is True

    with pytest.raises(ValueError):
        HumanizationConfig(speed_variance_pct=float("nan"))
    with pytest.raises(ValueError):
        HumanizationConfig(key_duration_jitter_ms=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        HumanizationConfig(smooth_mouse_curves="yes")  # type: ignore[arg-type]


def test_macro_document_legacy_json_without_humanization_loads_cleanly() -> None:
    legacy = {
        "name": "Legacy",
        "version": "2.0",
        "keyboard_actions": [],
        "mouse_events": [],
    }
    doc = MacroDocument.from_dict(legacy)
    assert doc.humanization == HumanizationConfig()
    assert doc.humanization.is_active is False


def test_key_duration_jitter_never_produces_nonpositive_duration_or_broken_key_pairs() -> None:
    doc = MacroDocument(
        name="ShortKey",
        keyboard_actions=[
            KeyboardAction(id="k1", vk_code=0x41, scan_code=30, key_name="A", start_ms=0, duration_ms=1),
            KeyboardAction(id="k2", vk_code=0x41, scan_code=30, key_name="A", start_ms=50, duration_ms=5),
        ],
        humanization=HumanizationConfig(key_duration_jitter_ms=100),
    )
    rng = random.Random(123)
    for _ in range(50):
        sched = build_schedule(doc, rng=rng)
        downs = [s for s in sched if s.kind == "key_down"]
        ups = [s for s in sched if s.kind == "key_up"]
        assert len(downs) == len(ups)
        for d, u in zip(downs, ups):
            assert u.time_ms >= d.time_ms + 1


def test_speed_variance_and_cycle_delay_jitter_deterministic_with_seeded_rng() -> None:
    doc = MacroDocument(
        name="VarTest",
        playback_repeat=3,
        cycle_delay_ms=100,
        keyboard_actions=[
            KeyboardAction(id="k1", vk_code=0x41, scan_code=30, key_name="A", start_ms=0, duration_ms=100)
        ],
        humanization=HumanizationConfig(speed_variance_pct=20.0, cycle_delay_jitter_ms=50),
    )
    waits_a: list[float] = []
    waits_b: list[float] = []
    MacroPlayerService(
        _RecordingBackend(),
        clock=lambda: 0.0,
        wait_fn=lambda t, _e: (waits_a.append(t), True)[1],
        use_high_res_timer=False,
        rng=random.Random(7),
    ).play_blocking(doc)
    MacroPlayerService(
        _RecordingBackend(),
        clock=lambda: 0.0,
        wait_fn=lambda t, _e: (waits_b.append(t), True)[1],
        use_high_res_timer=False,
        rng=random.Random(7),
    ).play_blocking(doc)
    assert waits_a == waits_b
    # Deve ter variado entre os ciclos
    assert len(set(round(w, 6) for w in waits_a)) > 2


def test_bezier_curve_only_for_jumps_over_40px_and_hits_exact_endpoint() -> None:
    # Salto exato de 40.0 px NÃO deve gerar curva
    doc_40 = MacroDocument(
        name="Exact40",
        mouse_events=[
            MouseEvent(id="m1", event_type="move", timestamp_ms=0, x=-100, y=-100),
            MouseEvent(id="m2", event_type="move", timestamp_ms=100, x=-60, y=-100),
        ],
        humanization=HumanizationConfig(smooth_mouse_curves=True, curve_steps=10),
    )
    assert len(build_schedule(doc_40, rng=random.Random(1))) == 2

    # Salto > 40 px em coordenadas negativas gera 10 pontos intermediários + destino exato
    doc_far = MacroDocument(
        name="FarNeg",
        mouse_events=[
            MouseEvent(id="m1", event_type="move", timestamp_ms=0, x=-1920, y=-400),
            MouseEvent(id="m2", event_type="down", timestamp_ms=200, x=-1200, y=-100, button="left"),
        ],
        humanization=HumanizationConfig(smooth_mouse_curves=True, curve_steps=10),
    )
    assert math.hypot(-1200 - (-1920), -100 - (-400)) > 40.0
    sched = build_schedule(doc_far, rng=random.Random(5))
    assert len(sched) == 12
    assert sched[-1].kind == "mouse_down"
    assert (sched[-1].x, sched[-1].y) == (-1200, -100)
    # Timestamps monotônicos
    times = [s.time_ms for s in sched]
    assert times == sorted(times)


def test_bezier_curve_respects_time_budget_stop_event_and_safe_focus_per_substep() -> None:
    doc = _sample_doc(
        humanization=HumanizationConfig(smooth_mouse_curves=True, curve_steps=8)
    )
    backend = _RecordingBackend()
    focus_checks = 0

    def _focus(_tgt):
        nonlocal focus_checks
        focus_checks += 1
        return focus_checks <= 3

    waits = 0

    def _wait(_t, stop_ev):
        nonlocal waits
        waits += 1
        if waits >= 4:
            stop_ev.set()
            return False
        return True

    svc = MacroPlayerService(
        backend,
        clock=lambda: 0.0,
        wait_fn=_wait,
        focus_checker=_focus,
        use_high_res_timer=False,
        rng=random.Random(3),
    )
    svc.play_blocking(
        doc,
        target_window=TargetWindowConfig(mode="window", process_name="app.exe", resume_delay_ms=0),
    )
    # Não deve ter chegado a disparar o mouse_down final pois perdeu foco/parou
    assert not any(c[0] == "mouse_down" for c in backend.calls)


def test_editor_replace_document_and_rerecord_preserve_humanization_config() -> None:
    hum = HumanizationConfig(speed_variance_pct=12.5, smooth_mouse_curves=True, curve_steps=8)
    ed = MacroEditorService(
        MacroDocument(
            name="Base",
            playback_activation_mode="hold",
            humanization=hum,
        )
    )
    ed.replace_document_undoable(
        MacroDocument(
            name="Regravada",
            playback_activation_mode="hold",
            humanization=hum,
            keyboard_actions=[
                KeyboardAction(id="k1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=50)
            ],
        )
    )
    assert ed.document.humanization == hum
    assert ed.document.playback_activation_mode == "hold"
