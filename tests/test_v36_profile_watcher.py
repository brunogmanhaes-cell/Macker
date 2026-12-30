"""Testes v3.6.0 (Feature 5.1): ProfileWatcherService (prioridade, debounce, fallback e ciclo)."""

from __future__ import annotations

import threading
import time
from typing import Callable

from macker.core.profile_watcher import ProfileWatcherService
from macker.models import DEFAULT_PROFILE_ID, AppProfile, TargetWindowConfig
from macker.native.win32_window import WindowInfo


def _profile(
    pid: str,
    *,
    process_name: str = "",
    window_title: str = "",
    mode: str = "window",
) -> AppProfile:
    return AppProfile(
        id=pid,
        name=pid,
        target_window=TargetWindowConfig(
            mode=mode,  # type: ignore[arg-type]
            process_name=process_name,
            window_title=window_title,
        ),
    )


class _FakeHook:
    def __init__(self, on_fg: Callable[[int], None], *, start_ok: bool = True, raise_on_start: bool = False) -> None:
        self.on_fg = on_fg
        self._start_ok = start_ok
        self._raise_on_start = raise_on_start
        self.started = False
        self.stopped = 0

    def start(self) -> bool:
        if self._raise_on_start:
            raise RuntimeError("SetWinEventHook unavailable")
        self.started = self._start_ok
        return self._start_ok

    def stop(self) -> None:
        self.stopped += 1
        self.started = False


def test_priority_matching_skips_default_and_untargeted() -> None:
    profiles = [
        _profile(DEFAULT_PROFILE_ID, process_name="game.exe", window_title="Arena"),
        _profile("untargeted", process_name="game.exe", window_title="Arena", mode="any"),
        _profile("title_only", window_title="Arena"),
        _profile("proc_only", process_name="game.exe"),
        _profile("proc_and_title", process_name="game.exe", window_title="Arena"),
    ]
    now = [0.0]
    emitted: list[str] = []
    fg_state: list[WindowInfo | None] = [
        WindowInfo(hwnd=1, title="Arena Match", process_name="game.exe", pid=100)
    ]

    watcher = ProfileWatcherService(
        profiles_provider=lambda: profiles,
        active_profile_provider=lambda: DEFAULT_PROFILE_ID,
        can_switch_fn=lambda: True,
        on_profile_match=emitted.append,
        hook_factory=None,
        fg_info_fn=lambda: fg_state[0],
        clock=lambda: now[0],
        debounce_ms=250,
    )

    # process + title vence process-only, title-only, default e untargeted
    assert watcher.evaluate_now() is None
    now[0] = 0.26
    assert watcher.evaluate_now() == "proc_and_title"
    assert emitted == ["proc_and_title"]

    # Sem título "Arena", process-only vence title-only
    fg_state[0] = WindowInfo(hwnd=2, title="Lobby", process_name="game.exe", pid=100)
    assert watcher.evaluate_now() is None
    now[0] += 0.26
    assert watcher.evaluate_now() == "proc_only"

    # Outro processo com título "Arena" casa apenas com title_only
    fg_state[0] = WindowInfo(hwnd=3, title="Arena Guide", process_name="browser.exe", pid=200)
    assert watcher.evaluate_now() is None
    now[0] += 0.26
    assert watcher.evaluate_now() == "title_only"


def test_debounce_anti_flap_and_once_per_transition() -> None:
    profiles = [
        _profile("p1", process_name="app1.exe"),
        _profile("p2", process_name="app2.exe"),
    ]
    now = [0.0]
    emitted: list[str] = []
    active = [DEFAULT_PROFILE_ID]
    fg_state: list[WindowInfo | None] = [
        WindowInfo(hwnd=1, title="App1", process_name="app1.exe", pid=1)
    ]

    # debounce_ms menor que 250 é elevado internamente para 250 ms
    watcher = ProfileWatcherService(
        profiles_provider=lambda: profiles,
        active_profile_provider=lambda: active[0],
        can_switch_fn=lambda: True,
        on_profile_match=emitted.append,
        hook_factory=None,
        fg_info_fn=lambda: fg_state[0],
        clock=lambda: now[0],
        debounce_ms=50,
    )

    # Candidato inicial p1 em t=0.0
    assert watcher.evaluate_now() is None
    # Antes de 250 ms não dispara
    now[0] = 0.20
    assert watcher.evaluate_now() is None
    # Flap rápido para p2 zera o debounce
    fg_state[0] = WindowInfo(hwnd=2, title="App2", process_name="app2.exe", pid=2)
    assert watcher.evaluate_now() is None
    now[0] = 0.35  # 0.15s desde p2 < 0.25s
    assert watcher.evaluate_now() is None
    # Volta para p1 antes de confirmar p2
    fg_state[0] = WindowInfo(hwnd=1, title="App1", process_name="app1.exe", pid=1)
    assert watcher.evaluate_now() is None
    now[0] = 0.61  # 0.26s estável em p1
    assert watcher.evaluate_now() == "p1"
    # Permanece em p1 -> NÃO dispara novamente (once-per-transition)
    now[0] = 2.0
    assert watcher.evaluate_now() is None
    assert emitted == ["p1"]

    # Já ativo em p2 -> não dispara
    active[0] = "p2"
    fg_state[0] = WindowInfo(hwnd=2, title="App2", process_name="app2.exe", pid=2)
    assert watcher.evaluate_now() is None
    now[0] = 3.0
    assert watcher.evaluate_now() is None
    assert emitted == ["p1"]


def test_blocked_when_can_switch_returns_false_and_resets_candidate() -> None:
    profiles = [_profile("game", process_name="game.exe")]
    now = [0.0]
    can_switch = [True]
    emitted: list[str] = []

    watcher = ProfileWatcherService(
        profiles_provider=lambda: profiles,
        active_profile_provider=lambda: DEFAULT_PROFILE_ID,
        can_switch_fn=lambda: can_switch[0],
        on_profile_match=emitted.append,
        hook_factory=None,
        fg_info_fn=lambda: WindowInfo(hwnd=10, title="Game", process_name="game.exe", pid=9),
        clock=lambda: now[0],
        debounce_ms=250,
    )

    assert watcher.evaluate_now() is None
    # Fica ocupado -> bloqueia e reseta candidato
    can_switch[0] = False
    now[0] = 1.0
    assert watcher.evaluate_now() is None
    # Libera -> precisa aguardar debounce inteiro de novo
    can_switch[0] = True
    assert watcher.evaluate_now() is None
    now[0] = 1.20
    assert watcher.evaluate_now() is None
    now[0] = 1.26
    assert watcher.evaluate_now() == "game"
    assert emitted == ["game"]


def test_polling_fallback_when_hook_factory_fails_or_returns_none() -> None:
    profiles = [_profile("game", process_name="game.exe")]

    # 1) hook.start() retorna False -> chama hook.stop() e ativa polling fallback
    created_false: list[_FakeHook] = []

    def factory_false(cb: Callable[[int], None]) -> _FakeHook:
        h = _FakeHook(cb, start_ok=False)
        created_false.append(h)
        return h

    w_false = ProfileWatcherService(
        profiles_provider=lambda: profiles,
        active_profile_provider=lambda: DEFAULT_PROFILE_ID,
        can_switch_fn=lambda: True,
        on_profile_match=lambda _pid: None,
        hook_factory=factory_false,
        fg_info_fn=lambda: None,
        poll_interval_ms=150,
    )
    assert w_false.start() is True
    assert w_false.is_running is True
    assert w_false.using_poll_fallback is True
    assert created_false[0].stopped == 1
    w_false.stop(wait=True)
    assert w_false.is_running is False
    assert w_false.using_poll_fallback is False

    # 2) hook_factory lança exceção -> ativa polling fallback sem crash
    def factory_raises(_cb: Callable[[int], None]) -> _FakeHook:
        raise OSError("hook denied")

    w_exc = ProfileWatcherService(
        profiles_provider=lambda: profiles,
        active_profile_provider=lambda: DEFAULT_PROFILE_ID,
        can_switch_fn=lambda: True,
        on_profile_match=lambda _pid: None,
        hook_factory=factory_raises,
        fg_info_fn=lambda: None,
        poll_interval_ms=150,
    )
    assert w_exc.start() is True
    assert w_exc.using_poll_fallback is True
    w_exc.stop(wait=True)
    assert w_exc.is_running is False

    # 3) hook_factory retorna None -> ativa polling fallback
    w_none = ProfileWatcherService(
        profiles_provider=lambda: profiles,
        active_profile_provider=lambda: DEFAULT_PROFILE_ID,
        can_switch_fn=lambda: True,
        on_profile_match=lambda _pid: None,
        hook_factory=lambda _cb: None,
        fg_info_fn=lambda: None,
        poll_interval_ms=150,
    )
    assert w_none.start() is True
    assert w_none.using_poll_fallback is True
    w_none.stop(wait=True)
    assert w_none.is_running is False


def test_hook_lifecycle_start_stop_and_event_wakeup() -> None:
    profiles = [_profile("game", process_name="game.exe")]
    matched = threading.Event()
    emitted: list[str] = []
    hook_holder: list[_FakeHook] = []

    def factory(cb: Callable[[int], None]) -> _FakeHook:
        h = _FakeHook(cb, start_ok=True)
        hook_holder.append(h)
        return h

    watcher = ProfileWatcherService(
        profiles_provider=lambda: profiles,
        active_profile_provider=lambda: DEFAULT_PROFILE_ID,
        can_switch_fn=lambda: True,
        on_profile_match=lambda pid: (emitted.append(pid), matched.set()),
        hook_factory=factory,
        fg_info_fn=lambda: WindowInfo(hwnd=7, title="Game", process_name="game.exe", pid=77),
        clock=time.monotonic,
        debounce_ms=250,
    )

    assert watcher.start() is True
    # start() é idempotente
    assert watcher.start() is True
    assert watcher.is_running is True
    assert watcher.using_poll_fallback is False
    assert len(hook_holder) == 1

    # Notifica mudança de foco via hook fake e aguarda debounce real de 250 ms
    hook_holder[0].on_fg(7)
    assert matched.wait(timeout=2.0)
    assert emitted == ["game"]

    watcher.stop(wait=True)
    assert watcher.is_running is False
    assert hook_holder[0].stopped == 1
    # stop() é idempotente
    watcher.stop(wait=True)
    assert hook_holder[0].stopped == 1
