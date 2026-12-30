"""Testes da Fase 3 (v3.1.0): hooks multi-owner, UserInputGuard e pause/resume com Safety Release."""

from __future__ import annotations

import threading
import time

from macker.core.autoclicker import AutoClickerService
from macker.core.player import MacroPlayerService
from macker.core.user_input_guard import GUARD_MOUSE_OWNER, UserInputGuard
from macker.models import (
    AutoClickerConfig,
    HotkeyBinding,
    HotkeyConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
)
from macker.native.win32_hooks import (
    RawKeyboardEvent,
    RawMouseEvent,
    Win32HookManager,
)
from macker.native.win32_types import ALTGR_SYNTHETIC_LCTRL_SCANCODE


class _RecordingBackend:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def key_down(self, vk: int, sc: int = 0, ext: bool = False) -> None:
        self.calls.append(("key_down", vk, sc, ext))

    def key_up(self, vk: int, sc: int = 0, ext: bool = False) -> None:
        self.calls.append(("key_up", vk, sc, ext))

    def mouse_move(self, x: int, y: int) -> None:
        self.calls.append(("mouse_move", x, y))

    def mouse_down(self, btn: str, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_down", btn, x, y))

    def mouse_up(self, btn: str, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_up", btn, x, y))

    def mouse_click(self, btn: str, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_click", btn, x, y))

    def mouse_wheel(self, delta: int, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_wheel", delta, x, y))

    def refresh_virtual_desktop_metrics(self) -> None:
        pass


def test_win32_hook_manager_multi_owner_mouse_requirements_and_legacy_wrapper() -> None:
    mgr = Win32HookManager()
    assert mgr._want_mouse_hook is False

    mgr.configure_mouse_capture(buttons=True, movement=False, throttle_ms=20)
    mgr.set_mouse_requirement(GUARD_MOUSE_OWNER, buttons=True, movement=True, throttle_ms=15)
    mgr.set_mouse_requirement("hold_to_run", buttons=True, movement=False, throttle_ms=5)

    assert mgr._want_mouse_hook is True
    assert mgr._mouse_cfg == (True, True, False, 0.005)

    # Limpar um owner mantém os outros ativos
    mgr.clear_mouse_requirement(GUARD_MOUSE_OWNER)
    assert mgr._want_mouse_hook is True
    assert mgr._mouse_cfg == (True, False, False, 0.005)

    mgr.clear_mouse_requirement("hold_to_run")
    assert mgr._want_mouse_hook is True
    assert mgr._mouse_cfg == (True, False, False, 0.020)

    mgr.configure_mouse_capture(buttons=False, movement=False)
    assert mgr._want_mouse_hook is False


def test_guard_ignores_jitter_within_threshold_and_triggers_once_beyond_euclidean_distance() -> None:
    mgr = Win32HookManager()
    triggered: list[tuple[str, str]] = []
    clock_t = [1.0]
    guard = UserInputGuard(
        mgr,
        lambda action, reason: triggered.append((action, reason)),
        cursor_pos_fn=lambda: (100, 100),
        clock=lambda: clock_t[0],
        grace_ms=200,
    )
    guard.arm(action="stop", threshold_px=40, hotkeys=HotkeyConfig())

    # Dentro do threshold (30, 20 -> hypot ~36.05 < 40)
    guard._on_mouse_event(RawMouseEvent("move", 130, 120, 1.5))
    assert triggered == []
    assert guard.is_armed is True

    # Além do threshold (30, 30 -> hypot ~42.42 >= 40)
    guard._on_mouse_event(RawMouseEvent("move", 130, 130, 1.6))
    guard._on_mouse_event(RawMouseEvent("move", 500, 500, 1.7))
    assert triggered == [("stop", "mouse_move")]
    assert guard.is_armed is False
    assert mgr._want_mouse_hook is False


def test_guard_handles_negative_multimonitor_coordinates() -> None:
    mgr = Win32HookManager()
    triggered: list[tuple[str, str]] = []
    guard = UserInputGuard(
        mgr,
        lambda action, reason: triggered.append((action, reason)),
        cursor_pos_fn=lambda: (-1920, -400),
        clock=lambda: 0.0,
        grace_ms=0,
    )
    guard.arm(action="pause", threshold_px=40, hotkeys=HotkeyConfig())
    guard._on_mouse_event(RawMouseEvent("move", -1900, -400, 0.5))
    assert triggered == []
    guard._on_mouse_event(RawMouseEvent("move", -1870, -400, 0.6))
    assert triggered == [("pause", "mouse_move")]


def test_guard_resets_anchor_on_app_mouse_move_preventing_false_positive_after_sendinput() -> None:
    mgr = Win32HookManager()
    triggered: list[tuple[str, str]] = []
    guard = UserInputGuard(
        mgr,
        lambda action, reason: triggered.append((action, reason)),
        cursor_pos_fn=lambda: (100, 100),
        clock=lambda: 0.0,
        grace_ms=0,
    )
    guard.arm(action="stop", threshold_px=40, hotkeys=HotkeyConfig())

    # Macker move cursor para (800, 500) -> âncora atualizada
    guard.notify_app_mouse_move(800, 500)
    # Jitter físico de 1 px não dispara
    guard._on_mouse_event(RawMouseEvent("move", 801, 500, 0.5))
    assert triggered == []
    assert guard.is_armed is True


def test_guard_ignores_macker_extra_info_and_initial_grace_period() -> None:
    mgr = Win32HookManager()
    triggered: list[tuple[str, str]] = []
    guard = UserInputGuard(
        mgr,
        lambda action, reason: triggered.append((action, reason)),
        cursor_pos_fn=lambda: (100, 100),
        clock=lambda: 10.0,
        grace_ms=200,
    )
    guard.arm(action="stop", threshold_px=40, hotkeys=HotkeyConfig())

    # Dentro da janela de graça de 200ms
    guard._on_mouse_event(RawMouseEvent("move", 500, 500, 10.1))
    guard._on_keyboard_event(RawKeyboardEvent(True, 0x41, 30, False, 10.15))
    assert triggered == []

    # Fora da janela de graça dispara
    guard._on_keyboard_event(RawKeyboardEvent(True, 0x41, 30, False, 10.25))
    assert triggered == [("stop", "keyboard")]


def test_guard_ignores_configured_hotkeys_altgr_synthetic_ctrl_and_initial_keyup() -> None:
    mgr = Win32HookManager()
    triggered: list[tuple[str, str]] = []
    hk = HotkeyConfig(play_toggle=HotkeyBinding(vk_code=0x75, ctrl=True))  # Ctrl+F6
    guard = UserInputGuard(
        mgr,
        lambda action, reason: triggered.append((action, reason)),
        cursor_pos_fn=lambda: (0, 0),
        clock=lambda: 0.0,
        grace_ms=0,
    )
    guard.arm(
        action="stop",
        threshold_px=40,
        hotkeys=hk,
        initial_held_vks={0x57},  # W já segurada ao iniciar
    )

    # KeyUp inicial, AltGr LCtrl sintético, LCtrl e F6 (hotkey) são ignorados
    guard._on_keyboard_event(RawKeyboardEvent(False, 0x57, 17, False, 1.0))
    guard._on_keyboard_event(
        RawKeyboardEvent(True, 0xA2, ALTGR_SYNTHETIC_LCTRL_SCANCODE, False, 1.1)
    )
    guard._on_keyboard_event(RawKeyboardEvent(True, 0xA2, 29, False, 1.2))
    guard._on_keyboard_event(RawKeyboardEvent(True, 0x75, 64, False, 1.3))
    assert triggered == []

    # Tecla física comum dispara
    guard._on_keyboard_event(RawKeyboardEvent(True, 0x41, 30, False, 1.4))
    assert triggered == [("stop", "keyboard")]


def test_guard_disarms_on_paused_focus_and_rearms_anchor_on_resume() -> None:
    mgr = Win32HookManager()
    pos = [(100, 100)]
    triggered: list[tuple[str, str]] = []
    guard = UserInputGuard(
        mgr,
        lambda action, reason: triggered.append((action, reason)),
        cursor_pos_fn=lambda: pos[0],
        clock=lambda: 0.0,
        grace_ms=0,
    )
    guard.arm(action="pause", threshold_px=40, hotkeys=HotkeyConfig())
    guard.disarm()
    assert mgr._want_mouse_hook is False
    guard._on_mouse_event(RawMouseEvent("move", 900, 900, 1.0))
    assert triggered == []

    # Re-arma em nova posição ao retomar
    pos[0] = (900, 900)
    guard.arm(action="pause", threshold_px=40, hotkeys=HotkeyConfig())
    guard._on_mouse_event(RawMouseEvent("move", 910, 910, 2.0))
    assert triggered == []


def test_player_and_autoclicker_pause_and_stop_guarantee_safety_release() -> None:
    # 1. Player: segura W + mouse middle, entra em paused_user com Safety Release e retoma
    doc = MacroDocument(
        keyboard_actions=[
            KeyboardAction(id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=300)
        ],
        mouse_events=[
            MouseEvent(id="ms-1", event_type="down", timestamp_ms=0, x=200, y=300, button="middle"),
            MouseEvent(id="ms-2", event_type="up", timestamp_ms=300, x=200, y=300, button="middle"),
        ],
    )
    backend = _RecordingBackend()
    states: list[str] = []
    app_moves: list[tuple[int, int]] = []
    paused_event = threading.Event()

    def _on_player_state(st: str) -> None:
        states.append(st)
        if st == "paused_user":
            paused_event.set()

    player = MacroPlayerService(
        input_backend=backend,
        use_high_res_timer=False,
        on_state_changed=_on_player_state,
        on_app_mouse_move=lambda x, y: app_moves.append((x, y)),
    )
    assert player.play(doc) is True
    time.sleep(0.06)
    assert player.pause() is True
    assert paused_event.wait(timeout=1.0) is True
    assert player.is_paused_by_user is True
    # Safety release soltou W e middle ao entrar em paused_user
    assert ("key_up", 0x57, 17, False) in backend.calls
    assert ("mouse_up", "middle", None, None) in backend.calls
    assert (200, 300) in app_moves

    assert player.resume() is True
    deadline = time.perf_counter() + 2.0
    while player.is_playing and time.perf_counter() < deadline:
        time.sleep(0.02)
    assert player.state == "idle"
    assert "paused_user" in states

    # 2. AutoClicker hold: Safety Release imediato em pause() e stop()
    ac_backend = _RecordingBackend()
    ac_states: list[str] = []
    ac_paused = threading.Event()

    def _on_ac_state(st: str) -> None:
        ac_states.append(st)
        if st == "paused_user":
            ac_paused.set()

    ac = AutoClickerService(
        input_backend=ac_backend,
        use_high_res_timer=False,
        on_state_changed=_on_ac_state,
    )
    cfg = AutoClickerConfig(button="middle", click_type="hold")
    assert ac.start(cfg) is True
    time.sleep(0.05)
    assert ac.pause() is True
    assert ac_paused.wait(timeout=1.0) is True
    assert any(c[0] == "mouse_up" and c[1] == "middle" for c in ac_backend.calls)
    ac.stop(wait=True)
    assert ac.state == "idle"


def test_guard_cross_thread_dispatch_is_one_shot_and_releases_mouse_hook_on_idle() -> None:
    mgr = Win32HookManager()
    hits: list[tuple[str, str]] = []
    guard = UserInputGuard(
        mgr,
        lambda action, reason: hits.append((action, reason)),
        cursor_pos_fn=lambda: (0, 0),
        clock=lambda: 0.0,
        grace_ms=0,
    )
    guard.arm(action="stop", threshold_px=40, hotkeys=HotkeyConfig())

    threads = [
        threading.Thread(
            target=lambda: guard._on_mouse_event(RawMouseEvent("down", 10, 10, 1.0, button="left"))
        )
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=1.0)

    assert len(hits) == 1
    assert guard.is_armed is False
    assert mgr._want_mouse_hook is False
