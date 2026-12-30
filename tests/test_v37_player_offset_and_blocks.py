"""Testes unitarios de start_offset_ms, SubLoopBlock e WaitAction no MacroPlayerService."""

from __future__ import annotations

import random
import threading
from typing import Any

import pytest

from macker.core.player import MAX_SCHEDULED_EVENTS, MacroPlayerService, build_schedule
from macker.models import KeyboardAction, MacroDocument, MouseEvent, SubLoopBlock, WaitAction


class _FakeInputBackend:
    def __init__(self) -> None:
        self.events: list[tuple[Any, ...]] = []

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.events.append(("key_down", vk_code, scan_code, extended))

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.events.append(("key_up", vk_code, scan_code, extended))

    def mouse_move(self, x: int, y: int) -> None:
        self.events.append(("mouse_move", x, y))

    def mouse_down(self, button: str, x: int | None = None, y: int | None = None) -> None:
        self.events.append(("mouse_down", button, x, y))

    def mouse_up(self, button: str, x: int | None = None, y: int | None = None) -> None:
        self.events.append(("mouse_up", button, x, y))

    def mouse_wheel(self, delta: int, x: int | None = None, y: int | None = None) -> None:
        self.events.append(("mouse_wheel", delta, x, y))


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.wait_targets: list[float] = []

    def __call__(self) -> float:
        return self.now

    def wait(self, target: float, stop_event: threading.Event | None) -> bool:
        if stop_event is not None and stop_event.is_set():
            return False
        self.wait_targets.append(target)
        if target > self.now:
            self.now = target
        return True


def test_start_offset_ms_suppresses_orphans_rebases_timing_and_preserves_progress() -> None:
    doc = MacroDocument(
        keyboard_actions=[
            # Comeca antes do offset (100) e termina depois (300) -> key_up orfao deve sumir
            KeyboardAction(vk_code=0x41, scan_code=0x1E, key_name="A", start_ms=100, duration_ms=200),
            # Totalmente apos o offset (250) -> key_down e key_up preservados
            KeyboardAction(vk_code=0x42, scan_code=0x30, key_name="B", start_ms=400, duration_ms=100),
        ],
        mouse_events=[
            # down antes do offset, up depois -> mouse_up orfao deve sumir
            MouseEvent(event_type="down", timestamp_ms=150, x=10, y=20, button="left"),
            MouseEvent(event_type="up", timestamp_ms=350, x=10, y=20, button="left"),
            # Par completo apos o offset -> preservado (550 ms >= 30 ms apos 500 ms para nao ser throttled)
            MouseEvent(event_type="down", timestamp_ms=450, x=30, y=40, button="right"),
            MouseEvent(event_type="up", timestamp_ms=550, x=30, y=40, button="right"),
        ],
    )
    backend = _FakeInputBackend()
    clock = _FakeClock()
    progress_calls: list[int | None] = []
    player = MacroPlayerService(
        backend,
        clock=clock,
        wait_fn=clock.wait,
        use_high_res_timer=False,
        on_progress_ms=progress_calls.append,
    )

    player.play_blocking(doc, repeat=1, speed=1.0, start_offset_ms=250)

    # Sem key_up de A (0x41) e sem mouse_up de left
    assert ("key_up", 0x41, 0x1E, False) not in backend.events
    assert ("mouse_up", "left", 10, 20) not in backend.events

    # Eventos completos apos offset executados na ordem esperada
    assert backend.events == [
        ("key_down", 0x42, 0x30, False),
        ("mouse_down", "right", 30, 40),
        ("key_up", 0x42, 0x30, False),
        ("mouse_up", "right", 30, 40),
    ]

    # Wait timing rebased: 400 ms - 250 ms = 0.15 s; 550 ms - 250 ms = 0.30 s
    assert clock.wait_targets[0] == pytest.approx(0.15, abs=1e-6)
    assert clock.wait_targets[-1] == pytest.approx(0.30, abs=1e-6)

    # Progresso reporta tempo absoluto e encerra com None
    assert progress_calls == [250, 400, 450, 500, 550, None]


@pytest.mark.parametrize("bad_offset", [-1, -100, True, 1.5])
def test_start_offset_ms_validation(bad_offset: object) -> None:
    player = MacroPlayerService(_FakeInputBackend(), use_high_res_timer=False)
    doc = MacroDocument(
        keyboard_actions=[
            KeyboardAction(vk_code=0x41, scan_code=0x1E, key_name="A", start_ms=0, duration_ms=50)
        ]
    )
    with pytest.raises(ValueError):
        player.play(doc, start_offset_ms=bad_offset)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        player.play_blocking(doc, start_offset_ms=bad_offset)  # type: ignore[arg-type]


def test_sub_loop_expansion_and_subsequent_shift() -> None:
    doc = MacroDocument(
        keyboard_actions=[
            KeyboardAction(vk_code=0x41, scan_code=0x1E, key_name="A", start_ms=0, duration_ms=50),
            KeyboardAction(vk_code=0x42, scan_code=0x30, key_name="B", start_ms=100, duration_ms=50),
            KeyboardAction(vk_code=0x43, scan_code=0x2E, key_name="C", start_ms=300, duration_ms=50),
        ],
        # [100, 200) repetido 3x -> adiciona +200 ms aos eventos >= 200
        sub_loops=[SubLoopBlock(start_ms=100, end_ms=200, repeats=3, label="Triplo")],
    )
    schedule = build_schedule(doc)
    key_downs = [(item.vk_code, item.time_ms) for item in schedule if item.kind == "key_down"]
    assert key_downs == [
        (0x41, 0),
        (0x42, 100),
        (0x42, 200),
        (0x42, 300),
        (0x43, 500),
    ]


def test_sub_loop_rejects_malformed_and_overlapping_blocks() -> None:
    doc_overlap = MacroDocument(
        keyboard_actions=[
            KeyboardAction(vk_code=0x41, scan_code=0x1E, key_name="A", start_ms=100, duration_ms=20)
        ],
        sub_loops=[
            SubLoopBlock(start_ms=0, end_ms=200, repeats=2),
            SubLoopBlock(start_ms=150, end_ms=300, repeats=2),
        ],
    )
    with pytest.raises(ValueError, match="sobrepostos"):
        build_schedule(doc_overlap)

    # Objeto malformado criado/mutado com end_ms <= start_ms
    bad_loop = SubLoopBlock(start_ms=100, end_ms=200, repeats=2)
    bad_loop.end_ms = 100
    doc_malformed = MacroDocument(sub_loops=[bad_loop])
    with pytest.raises(ValueError, match="malformado"):
        build_schedule(doc_malformed)


def test_sub_loop_max_scheduled_events_guard() -> None:
    # 300 acoes = 600 eventos dentro de [0, 10_000); 1_000 repeticoes = 600_000 > MAX_SCHEDULED_EVENTS
    actions = [
        KeyboardAction(vk_code=0x41, scan_code=0x1E, key_name="A", start_ms=i * 10, duration_ms=5)
        for i in range(300)
    ]
    assert len(actions) * 2 * 1000 > MAX_SCHEDULED_EVENTS
    doc = MacroDocument(
        keyboard_actions=actions,
        sub_loops=[SubLoopBlock(start_ms=0, end_ms=10_000, repeats=1_000)],
    )
    with pytest.raises(ValueError, match="MAX_SCHEDULED_EVENTS|limite m"):
        build_schedule(doc)


class _TrackingRandom(random.Random):
    def __init__(self, seed: int) -> None:
        super().__init__(seed)
        self.calls = 0

    def randint(self, a: int, b: int) -> int:
        self.calls += 1
        return super().randint(a, b)


def test_wait_action_execution_advances_cycle_start_and_jitter_determinism() -> None:
    # Sem jitter: zero consumo de RNG
    det_doc = MacroDocument(
        wait_actions=[WaitAction(start_ms=100, duration_ms=200, jitter_ms=0, label="Fixa")],
        keyboard_actions=[
            KeyboardAction(vk_code=0x41, scan_code=0x1E, key_name="A", start_ms=150, duration_ms=50)
        ],
    )
    rng_det = _TrackingRandom(42)
    det_schedule = build_schedule(det_doc, rng=rng_det)
    assert rng_det.calls == 0
    wait_entries = [ev for ev in det_schedule if ev.kind == "wait"]
    assert len(wait_entries) == 1
    assert wait_entries[0].wait_duration_ms == 200

    # Execucao cooperativa avanca cycle_start em 200 ms durante o WaitAction
    clock = _FakeClock()
    backend = _FakeInputBackend()
    progress: list[int | None] = []
    player = MacroPlayerService(
        backend,
        clock=clock,
        wait_fn=clock.wait,
        use_high_res_timer=False,
        on_progress_ms=progress.append,
    )
    player.play_blocking(det_doc, repeat=1, speed=1.0)
    # 0.10 (chegada na espera) -> +0.20 (fim da espera) -> 0.35 (key_down A em 150 + 200) -> 0.40 (key_up A)
    assert clock.now == pytest.approx(0.40, abs=1e-6)
    assert progress[0] == 0
    assert 300 in progress
    assert progress[-1] is None

    # Com jitter: RNG deterministico produz mesmas duracoes para mesma seed
    jit_doc = MacroDocument(
        wait_actions=[WaitAction(start_ms=0, duration_ms=200, jitter_ms=50, label="Aleatoria")]
    )
    s1 = build_schedule(jit_doc, rng=random.Random(12345))
    s2 = build_schedule(jit_doc, rng=random.Random(12345))
    assert s1 == s2
    assert 150 <= s1[0].wait_duration_ms <= 250
