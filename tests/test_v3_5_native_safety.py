"""Testes de segurança nativa v3.5.0: CursorLock, target status, watchdog, swallow, UIPI e panic."""

from __future__ import annotations

import atexit
import ctypes
import threading
from ctypes import wintypes
from types import SimpleNamespace

import pytest

from macker.models import TargetWindowConfig
from macker.native import win32_hooks, win32_input
from macker.native.win32_hooks import WM_MACKER_REINSTALL_HOOKS, Win32HookManager
from macker.native.win32_input import (
    CursorLockManager,
    Win32InputSimulator,
    panic_unstick_all,
)
from macker.native.win32_types import (
    ERROR_ACCESS_DENIED,
    KBDLLHOOKSTRUCT,
    LLKHF_INJECTED,
    LLMHF_INJECTED,
    MACKER_EXTRA_INFO,
    MSLLHOOKSTRUCT,
    WM_KEYDOWN,
    WM_KEYUP,
    WM_MOUSEMOVE,
    WM_MOUSEWHEEL,
    WM_XBUTTONDOWN,
    WM_XBUTTONUP,
)
from macker.native.win32_window import WindowInfo, inspect_target_window_status


def _kbdll(vk: int, scan: int = 0, *, flags: int = 0, extra: int = 0) -> KBDLLHOOKSTRUCT:
    info = KBDLLHOOKSTRUCT()
    info.vkCode = vk
    info.scanCode = scan
    info.flags = flags
    info.dwExtraInfo = extra
    return info


def _msll(
    x: int = 10,
    y: int = 20,
    *,
    mouse_data: int = 0,
    flags: int = 0,
    extra: int = 0,
) -> MSLLHOOKSTRUCT:
    info = MSLLHOOKSTRUCT()
    info.pt.x = x
    info.pt.y = y
    info.mouseData = mouse_data
    info.flags = flags
    info.dwExtraInfo = extra
    return info


def test_cursor_lock_manager_rect_atexit_idempotent_unlock_and_context_manager(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registered: list[object] = []
    rects: list[tuple[int, int, int, int]] = []
    unclip_calls = {"n": 0}
    suppress_flags: list[bool] = []

    monkeypatch.setattr(atexit, "register", lambda fn: registered.append(fn))

    def fake_unclip() -> None:
        unclip_calls["n"] += 1
        if unclip_calls["n"] == 2:
            raise RuntimeError("unclip failure")

    mgr = CursorLockManager(
        clip_fn=lambda r: (rects.append((r.left, r.top, r.right, r.bottom)) or True),
        unclip_fn=fake_unclip,
        get_cursor_fn=lambda: (400, 300),
        hook_move_suppress_fn=suppress_flags.append,
    )

    assert mgr.lock_at(123, 456) is True
    assert rects == [(123, 456, 124, 457)]
    assert mgr.is_locked is True
    assert mgr.lock_pos == (123, 456)
    assert len(registered) == 1
    assert suppress_flags == [True]

    # unlock é idempotente
    mgr.unlock()
    mgr.unlock()
    assert mgr.is_locked is False
    assert unclip_calls["n"] == 1
    assert suppress_flags == [True, False]

    # 2º lock não re-registra atexit; exceção no contexto chama unlock sem propagar erro do unclip
    with pytest.raises(ValueError, match="inner"):
        with mgr.locked() as ok:
            assert ok is True
            assert rects[-1] == (400, 300, 401, 301)
            raise ValueError("inner")
    assert len(registered) == 1
    assert unclip_calls["n"] == 2
    assert mgr.is_locked is False


def test_inspect_target_window_status_all_states_and_anti_recycling() -> None:
    any_target = TargetWindowConfig(mode="any")
    assert inspect_target_window_status(any_target, None) == "any"

    target = TargetWindowConfig(
        mode="window",
        hwnd=1001,
        process_name="game.exe",
        window_title="My Game",
    )
    fg_match = WindowInfo(hwnd=1001, title="My Game", process_name="game.exe", pid=10)
    fg_other = WindowInfo(hwnd=2002, title="Browser", process_name="chrome.exe", pid=20)
    fg_new_hwnd = WindowInfo(hwnd=3003, title="My Game", process_name="game.exe", pid=30)

    # focused
    assert (
        inspect_target_window_status(
            target,
            fg_match,
            hwnd_exists_fn=lambda h: h == 1001,
            hwnd_minimized_fn=lambda _h: False,
            hwnd_process_fn=lambda _h: "game.exe",
            owner_hwnd_fn=lambda _h: 0,
            hwnd_visible_fn=lambda _h: True,
        )
        == "focused"
    )

    # minimized (mesmo se fg bater)
    assert (
        inspect_target_window_status(
            target,
            fg_match,
            hwnd_exists_fn=lambda h: h == 1001,
            hwnd_minimized_fn=lambda h: h == 1001,
            hwnd_process_fn=lambda _h: "game.exe",
            owner_hwnd_fn=lambda _h: 0,
            hwnd_visible_fn=lambda _h: True,
        )
        == "minimized"
    )

    # unfocused
    assert (
        inspect_target_window_status(
            target,
            fg_other,
            hwnd_exists_fn=lambda h: h == 1001,
            hwnd_minimized_fn=lambda _h: False,
            hwnd_process_fn=lambda _h: "game.exe",
            owner_hwnd_fn=lambda _h: 0,
            hwnd_visible_fn=lambda _h: True,
        )
        == "unfocused"
    )

    # Anti-reciclagem: HWND 1001 agora pertence a notepad.exe, mas find_hwnd_fn acha 3003 minimizado
    assert (
        inspect_target_window_status(
            target,
            fg_other,
            hwnd_exists_fn=lambda h: h == 1001,
            hwnd_minimized_fn=lambda h: h == 3003,
            hwnd_process_fn=lambda _h: "notepad.exe",
            find_hwnd_fn=lambda _t: 3003,
            owner_hwnd_fn=lambda _h: 0,
            hwnd_visible_fn=lambda _h: True,
        )
        == "minimized"
    )

    # Anti-reciclagem: HWND 1001 pertence a outro processo e fg é a nova instância do game.exe
    assert (
        inspect_target_window_status(
            target,
            fg_new_hwnd,
            hwnd_exists_fn=lambda h: h == 1001,
            hwnd_minimized_fn=lambda _h: False,
            hwnd_process_fn=lambda _h: "notepad.exe",
            find_hwnd_fn=lambda _t: 0,
            owner_hwnd_fn=lambda _h: 0,
            hwnd_visible_fn=lambda _h: True,
        )
        == "focused"
    )

    # closed quando HWND não existe e find_hwnd_fn retorna 0
    assert (
        inspect_target_window_status(
            target,
            fg_other,
            hwnd_exists_fn=lambda _h: False,
            hwnd_minimized_fn=lambda _h: False,
            find_hwnd_fn=lambda _t: 0,
            owner_hwnd_fn=lambda _h: 0,
        )
        == "closed"
    )


def test_hook_manager_watchdog_health_and_reinstall(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mgr = Win32HookManager()
    idle_health = mgr.get_health_status()
    assert idle_health.running is False
    assert idle_health.hook_thread_alive is False
    assert idle_health.kb_hook_installed is False
    assert idle_health.last_event_age_s is None
    assert mgr.reinstall_hooks() is False

    # Caso 1: thread viva -> posta WM_MACKER_REINSTALL_HOOKS
    posted: list[tuple[int, int, int, int]] = []
    monkeypatch.setattr(
        win32_hooks,
        "user32",
        SimpleNamespace(
            PostThreadMessageW=lambda tid, msg, wp, lp: (
                posted.append((tid, msg, wp, lp))
                or mgr._reinstall_done_event.set()
                or True
            )
        ),
    )

    alive_event = threading.Event()
    alive_thread = threading.Thread(target=alive_event.wait, daemon=True)
    alive_thread.start()
    try:
        mgr._running = True
        mgr._hook_thread = alive_thread
        mgr._hook_thread_id = 4242
        mgr._kb_hook_installed = True
        assert mgr.reinstall_hooks() is True
        assert posted == [(4242, WM_MACKER_REINSTALL_HOOKS, 0, 0)]
        health = mgr.get_health_status()
        assert health.running is True
        assert health.hook_thread_alive is True
        assert health.kb_hook_installed is True
    finally:
        alive_event.set()
        alive_thread.join(timeout=1.0)

    # Caso 2: thread morta com _running=True -> reinicia preservando listeners e swallow
    dead_thread = threading.Thread(target=lambda: None)
    dead_thread.start()
    dead_thread.join(timeout=1.0)

    def kb_listener(_ev) -> None:
        pass

    mgr._keyboard_listeners = [kb_listener]
    mgr.set_swallow_rules(kb_rules=[(0x70, 1)])
    mgr._running = True
    mgr._hook_thread = dead_thread
    mgr._hook_thread_id = 0

    stop_called = {"n": 0}
    start_called = {"n": 0}
    monkeypatch.setattr(mgr, "stop", lambda: stop_called.__setitem__("n", stop_called["n"] + 1))
    monkeypatch.setattr(mgr, "start", lambda: (start_called.__setitem__("n", start_called["n"] + 1) or True))

    assert mgr.reinstall_hooks() is True
    assert stop_called["n"] == 1
    assert start_called["n"] == 1
    assert mgr._reinstall_count == 1
    assert kb_listener in mgr._keyboard_listeners
    assert (0x70, 1) in mgr._swallow_snapshot[0]


def test_lock_free_swallow_keyboard_mouse_wheel_and_move(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    next_hook_calls: list[int] = []
    monkeypatch.setattr(
        win32_hooks,
        "user32",
        SimpleNamespace(
            CallNextHookEx=lambda _h, _n, wp, _lp: (next_hook_calls.append(wp) or 77),
            PostThreadMessageW=lambda *_args: True,
        ),
    )

    mgr = Win32HookManager()
    # Regra: Ctrl+F1 (mod=1), mouse X1 sem mod (mod=0), wheel_up com Ctrl (mod=1), wheel_down sem mod (mod=0)
    mgr.set_swallow_rules(
        kb_rules=[(0x70, 1)],
        mouse_x_rules=[(0x05, 0)],
        wheel_up_mods=[1],
        wheel_down_mods=[0],
        suppress_physical_mouse_move=True,
    )

    # 1) F1 sem Ctrl -> NÃO swallow (retorna 77)
    f1 = _kbdll(0x70, 0x3B)
    assert mgr._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(f1)) == 77

    # 2) Ctrl+F1 físico -> swallow KeyDown (1); solta Ctrl ANTES do F1 KeyUp -> KeyUp ainda swallow (1)!
    lctrl_down = _kbdll(0xA2, 0x1D)
    lctrl_up = _kbdll(0xA2, 0x1D)
    assert mgr._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(lctrl_down)) == 77
    assert mgr._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(f1)) == 1
    # wheel_up com Ctrl físico -> swallow (1)
    w_up = _msll(mouse_data=(120 & 0xFFFF) << 16)
    assert mgr._mouse_callback(0, WM_MOUSEWHEEL, ctypes.addressof(w_up)) == 1
    # Solta Ctrl antes de soltar F1
    assert mgr._keyboard_callback(0, WM_KEYUP, ctypes.addressof(lctrl_up)) == 77
    assert mgr._keyboard_callback(0, WM_KEYUP, ctypes.addressof(f1)) == 1

    # 3) Eventos injetados / MACKER_EXTRA_INFO nunca são swallowed
    f1_inj = _kbdll(0x70, 0x3B, flags=LLKHF_INJECTED)
    f1_macker = _kbdll(0x70, 0x3B, extra=MACKER_EXTRA_INFO)
    assert mgr._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(lctrl_down)) == 77
    assert mgr._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(f1_inj)) == 77
    assert mgr._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(f1_macker)) == 77
    assert mgr._keyboard_callback(0, WM_KEYUP, ctypes.addressof(lctrl_up)) == 77

    # 4) wheel_down sem modificadores físico -> swallow (1); com MACKER_EXTRA_INFO -> 77
    w_down = _msll(mouse_data=(-120 & 0xFFFF) << 16)
    w_down_macker = _msll(mouse_data=(-120 & 0xFFFF) << 16, extra=MACKER_EXTRA_INFO)
    assert mgr._mouse_callback(0, WM_MOUSEWHEEL, ctypes.addressof(w_down)) == 1
    assert mgr._mouse_callback(0, WM_MOUSEWHEEL, ctypes.addressof(w_down_macker)) == 77

    # 5) Mouse X1 físico -> swallow down e up; X1 injetado -> não swallow
    x1_down = _msll(mouse_data=1 << 16)
    x1_inj = _msll(mouse_data=1 << 16, flags=LLMHF_INJECTED)
    assert mgr._mouse_callback(0, WM_XBUTTONDOWN, ctypes.addressof(x1_down)) == 1
    assert mgr._mouse_callback(0, WM_XBUTTONUP, ctypes.addressof(x1_down)) == 1
    assert mgr._mouse_callback(0, WM_XBUTTONDOWN, ctypes.addressof(x1_inj)) == 77

    # 6) Movimento físico suprimido (1); movimento MACKER_EXTRA_INFO ou injetado passa (77)
    mv_phys = _msll(10, 20)
    mv_inj = _msll(10, 20, flags=LLMHF_INJECTED)
    mv_macker = _msll(10, 20, extra=MACKER_EXTRA_INFO)
    assert mgr._mouse_callback(0, WM_MOUSEMOVE, ctypes.addressof(mv_phys)) == 1
    assert mgr._mouse_callback(0, WM_MOUSEMOVE, ctypes.addressof(mv_inj)) == 77
    assert mgr._mouse_callback(0, WM_MOUSEMOVE, ctypes.addressof(mv_macker)) == 77
    assert len(next_hook_calls) >= 8


def test_win32_input_simulator_uipi_stats(monkeypatch: pytest.MonkeyPatch) -> None:
    blocked_events: list[tuple[int, int]] = []
    sim = Win32InputSimulator(
        clock=lambda: 10.0,
        on_input_blocked=lambda missed, err: blocked_events.append((missed, err)),
    )

    monkeypatch.setattr(ctypes, "get_last_error", lambda: ERROR_ACCESS_DENIED)
    sim._record_send_result(0, 2)
    stats = sim.get_uipi_stats()
    assert stats == {
        "blocked_send_count": 2,
        "uipi_denied_count": 2,
        "last_send_error": ERROR_ACCESS_DENIED,
    }
    assert blocked_events == [(2, ERROR_ACCESS_DENIED)]

    # Outro erro (não ERROR_ACCESS_DENIED) não incrementa uipi_denied_count
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 87)
    sim._record_send_result(0, 1)
    assert sim.get_uipi_stats() == {
        "blocked_send_count": 3,
        "uipi_denied_count": 2,
        "last_send_error": 87,
    }

    sim.reset_uipi_stats()
    assert sim.get_uipi_stats() == {
        "blocked_send_count": 0,
        "uipi_denied_count": 0,
        "last_send_error": 0,
    }


def test_panic_unstick_all_releases_pressed_keys_buttons_and_unclips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    released_keys: list[int] = []
    released_buttons: list[str] = []
    unclipped = {"n": 0}

    class _PanicBackend:
        def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
            pass

        def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
            released_keys.append(vk_code)
            if vk_code == 0x57:
                raise RuntimeError("key_up error")

        def mouse_move(self, x: int, y: int) -> None:
            pass

        def mouse_down(self, button: str, x: int | None = None, y: int | None = None) -> None:
            pass

        def mouse_up(self, button: str, x: int | None = None, y: int | None = None) -> None:
            released_buttons.append(button)
            if button == "left":
                raise RuntimeError("mouse_up error")

        def mouse_click(self, button: str, x: int | None = None, y: int | None = None) -> None:
            pass

        def mouse_wheel(self, delta: int, x: int | None = None, y: int | None = None) -> None:
            pass

        def refresh_virtual_desktop_metrics(self) -> tuple[int, int, int, int]:
            return (0, 0, 1920, 1080)

    monkeypatch.setattr(win32_input, "vk_to_scan_code", lambda _vk: 0)
    monkeypatch.setattr(win32_input, "is_extended_vk", lambda _vk: False)

    pressed = {0x57, 0xA0, 0xA2}  # W + LShift + LCtrl
    report = panic_unstick_all(
        input_backend=_PanicBackend(),
        key_state_fn=lambda vk: vk in pressed,
        unclip_fn=lambda: unclipped.__setitem__("n", unclipped["n"] + 1),
        tracked_vks=[0x57, 0x41],
        tracked_buttons=["left", "x2"],
    )

    assert set(released_keys) == {0x57, 0xA0, 0xA2}
    # 0x57 lançou exceção, então não entra em report.released_vks, mas 0xA0 e 0xA2 entram
    assert set(report.released_vks) == {0xA0, 0xA2}
    assert set(released_buttons) == {"left", "right", "middle", "x1", "x2"}
    assert "left" not in report.released_buttons
    assert report.cursor_unclipped is True
    assert unclipped["n"] == 1
    assert isinstance(wintypes.RECT(0, 0, 1, 1), wintypes.RECT)
