"""Testes de regressão da Fase 2 (Auditoria v2.3.1): camada nativa Win32 (hooks, input, janelas e timer)."""

from __future__ import annotations

import ctypes
import logging
from pathlib import Path

import pytest

from macker.core.storage import load_config, save_config
from macker.models import AppConfig, TargetWindowConfig
from macker.native.high_res_timer import wait_until
from macker.native.win32_hooks import (
    RawKeyboardEvent,
    Win32HookManager,
)
from macker.native.win32_input import InputBackend, Win32InputSimulator
from macker.native.win32_types import (
    INPUT,
    KEYEVENTF_SCANCODE,
    LLKHF_INJECTED,
    LLMHF_INJECTED,
    MACKER_EXTRA_INFO,
    MSLLHOOKSTRUCT,
    SM_CXVIRTUALSCREEN,
    SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN,
    SM_YVIRTUALSCREEN,
    WM_KEYDOWN,
    WM_LBUTTONDOWN,
    WM_XBUTTONDOWN,
    get_key_name,
    restart_as_admin,
)
from macker.native.win32_window import (
    WindowInfo,
    focus_target_window,
    list_visible_windows,
    matches_target_window,
)


def test_restart_as_admin_handles_null_hinstance_without_type_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import macker.native.win32_types as wt

    monkeypatch.setattr(wt.shell32, "ShellExecuteW", lambda *a: None)
    assert restart_as_admin() is False

    monkeypatch.setattr(wt.shell32, "ShellExecuteW", lambda *a: 0)
    assert restart_as_admin() is False

    captured: list[tuple] = []

    def _ok_exec(*args):
        captured.append(args)
        return 42

    monkeypatch.setattr(wt.shell32, "ShellExecuteW", _ok_exec)
    assert restart_as_admin(extra_args=("--restarting",)) is True
    assert len(captured) == 1
    assert "--restarting" in captured[0][3]


def test_key_name_numpad_enter_and_vk_only_send_for_pause_and_media(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert get_key_name(0x0D, 0x1C, False) == "Enter"
    assert get_key_name(0x0D, 0x1C, True) == "NumEnter"

    sent: list[INPUT] = []
    monkeypatch.setattr(
        "macker.native.win32_input.Win32InputSimulator._send",
        staticmethod(lambda inp: sent.append(inp)),
    )

    sim = Win32InputSimulator()
    sim.key_down(0x13, 0x45)  # VK_PAUSE
    sim.key_down(0xAD, 0x20)  # VK_VOLUME_MUTE

    assert len(sent) == 2
    assert sent[0].union.ki.wVk == 0x13
    assert sent[0].union.ki.wScan == 0
    assert (sent[0].union.ki.dwFlags & KEYEVENTF_SCANCODE) == 0

    assert sent[1].union.ki.wVk == 0xAD
    assert sent[1].union.ki.wScan == 0
    assert (sent[1].union.ki.dwFlags & KEYEVENTF_SCANCODE) == 0


def test_hook_manager_xbutton_validation_keyup_during_capture_and_injected_filter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # AUD-22: XButton desconhecido retorna None; WM_MOUSEHWHEEL retorna None
    ms_x1 = MSLLHOOKSTRUCT(mouseData=(1 << 16))
    ms_x2 = MSLLHOOKSTRUCT(mouseData=(2 << 16))
    ms_x3 = MSLLHOOKSTRUCT(mouseData=(3 << 16))
    assert Win32HookManager._parse_mouse_button_event(WM_XBUTTONDOWN, ms_x1).button == "x1"  # type: ignore[union-attr]
    assert Win32HookManager._parse_mouse_button_event(WM_XBUTTONDOWN, ms_x2).button == "x2"  # type: ignore[union-attr]
    assert Win32HookManager._parse_mouse_button_event(WM_XBUTTONDOWN, ms_x3) is None
    assert Win32HookManager._parse_mouse_button_event(0x020E, ms_x1) is None

    # AUD-23: MACKER_EXTRA_INFO sempre descartado; injeção externa respeita flag
    import macker.native.win32_hooks as wh
    from macker.native.win32_types import KBDLLHOOKSTRUCT

    monkeypatch.setattr(wh.user32, "CallNextHookEx", lambda *a: 0)

    mgr_default = Win32HookManager()
    mgr_default._mouse_cfg = (True, False, False, 0.010)
    kb_mack = KBDLLHOOKSTRUCT(vkCode=0x41, scanCode=30, flags=LLKHF_INJECTED, dwExtraInfo=MACKER_EXTRA_INFO)
    kb_ext = KBDLLHOOKSTRUCT(vkCode=0x42, scanCode=48, flags=LLKHF_INJECTED, dwExtraInfo=0)
    mgr_default._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(kb_mack))
    mgr_default._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(kb_ext))
    assert mgr_default._event_queue.qsize() == 1
    assert mgr_default._event_queue.get_nowait().vk_code == 0x42  # type: ignore[union-attr]

    ms_mack = MSLLHOOKSTRUCT(flags=LLMHF_INJECTED, dwExtraInfo=MACKER_EXTRA_INFO)
    ms_ext = MSLLHOOKSTRUCT(flags=LLMHF_INJECTED, dwExtraInfo=0)
    mgr_default._mouse_callback(0, WM_LBUTTONDOWN, ctypes.addressof(ms_mack))
    mgr_default._mouse_callback(0, WM_LBUTTONDOWN, ctypes.addressof(ms_ext))
    assert mgr_default._event_queue.qsize() == 1

    mgr_strict = Win32HookManager(ignore_external_injected=True)
    mgr_strict._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(kb_ext))
    assert mgr_strict._event_queue.qsize() == 0

    # AUD-24: KeyUp chega aos listeners mesmo com capture_cb ativo
    captured: list[RawKeyboardEvent] = []
    listened: list[RawKeyboardEvent] = []
    mgr_default.add_keyboard_listener(listened.append)
    mgr_default.set_key_capture_callback(captured.append)

    down_ev = RawKeyboardEvent(is_down=True, vk_code=0x70, scan_code=59, extended=False, perf_time=1.0)
    up_ev = RawKeyboardEvent(is_down=False, vk_code=0x70, scan_code=59, extended=False, perf_time=1.1)
    mgr_default._event_queue.put_nowait(down_ev)
    mgr_default._event_queue.put_nowait(up_ev)
    mgr_default._event_queue.put_nowait(None)
    mgr_default._dispatch_loop()

    assert [e.is_down for e in captured] == [True, False]
    assert [e.is_down for e in listened] == [False]


def test_hook_manager_start_fails_cleanly_when_setwindowshook_returns_null_and_mouse_cfg_atomic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import macker.native.win32_hooks as wh

    monkeypatch.setattr(wh.user32, "SetWindowsHookExW", lambda *a: None)
    mgr = Win32HookManager()
    try:
        started = mgr.start()
        assert started is False
        assert mgr.is_running is False
        assert mgr.last_error
    finally:
        mgr.stop()

    mgr.configure_mouse_capture(buttons=True, movement=True, throttle_ms=25)
    assert mgr._mouse_cfg == (True, True, False, 0.025)


def test_input_simulator_logs_blocked_sendinput_validates_xy_pair_and_expires_desktop_cache(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import macker.native.win32_input as wi

    assert isinstance(Win32InputSimulator(), InputBackend)

    now = 10.0
    metrics = {
        SM_XVIRTUALSCREEN: 0,
        SM_YVIRTUALSCREEN: 0,
        SM_CXVIRTUALSCREEN: 1920,
        SM_CYVIRTUALSCREEN: 1080,
    }
    metric_calls = 0

    def _counted_metrics(idx: int) -> int:
        nonlocal metric_calls
        metric_calls += 1
        return metrics[idx]

    monkeypatch.setattr(wi.user32, "GetSystemMetrics", _counted_metrics)
    monkeypatch.setattr(wi.user32, "SendInput", lambda *a: 0)

    blocked_events: list[tuple[int, int]] = []
    sim = Win32InputSimulator(
        clock=lambda: now,
        on_input_blocked=lambda missed, err: blocked_events.append((missed, err)),
        metrics_ttl_s=2.0,
    )

    with pytest.raises(ValueError):
        sim.mouse_down("left", 100, None)
    with pytest.raises(ValueError):
        sim.mouse_up("left", None, 200)
    with pytest.raises(ValueError):
        sim.mouse_click("left", 10, None)
    with pytest.raises(ValueError):
        sim.mouse_wheel(120, 10, None)

    with caplog.at_level(logging.WARNING, logger="macker.native.win32_input"):
        sim.mouse_move(10, 10)
        assert metric_calls == 4
        assert sim.blocked_send_count == 1
        assert len(blocked_events) == 1

        now = 11.0
        sim.mouse_move(20, 20)
        assert metric_calls == 4
        assert sim.blocked_send_count == 2

        now = 12.5
        sim.mouse_move(30, 30)
        assert metric_calls == 8
        assert sim.blocked_send_count == 3

    assert len([r for r in caplog.records if "SendInput" in r.message]) == 1


def test_matches_target_window_rejects_recycled_hwnd_and_respects_title_fallback(
    tmp_path: Path,
) -> None:
    # AUD-29: config salva e carregada nunca persiste hwnd antigo
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig(
        target_window=TargetWindowConfig(
            mode="window",
            hwnd=999,
            process_name="RobloxPlayerBeta.exe",
            window_title="Roblox",
        )
    )
    save_config(cfg, cfg_path)
    loaded = load_config(cfg_path)
    assert loaded.target_window.hwnd == 0
    assert loaded.target_window.process_name == "RobloxPlayerBeta.exe"
    assert loaded.target_window.window_title == "Roblox"

    # AUD-29: HWND reciclado para outro processo nunca dá falso match
    target = TargetWindowConfig(
        mode="window",
        hwnd=1001,
        process_name="RobloxPlayerBeta.exe",
        window_title="Roblox",
    )
    recycled_fg = WindowInfo(
        hwnd=1001, title="Discord", process_name="Discord.exe", pid=55
    )
    assert (
        matches_target_window(
            target,
            recycled_fg,
            hwnd_exists_fn=lambda _: True,
            hwnd_process_fn=lambda _: "Discord.exe",
        )
        is False
    )

    real_roblox_new_hwnd = WindowInfo(
        hwnd=2002, title="Roblox", process_name="RobloxPlayerBeta.exe", pid=77
    )
    assert (
        matches_target_window(
            target,
            real_roblox_new_hwnd,
            hwnd_exists_fn=lambda _: True,
            hwnd_process_fn=lambda _: "Discord.exe",
        )
        is True
    )

    # AUD-30: desambiguação por título quando há múltiplas janelas do mesmo processo + janela filha
    chrome_target = TargetWindowConfig(
        mode="window",
        hwnd=0,
        process_name="chrome.exe",
        window_title="GitHub",
    )
    fg_gh = WindowInfo(hwnd=301, title="GitHub - Pull Requests", process_name="chrome.exe", pid=10)
    fg_yt = WindowInfo(hwnd=302, title="YouTube", process_name="chrome.exe", pid=10)
    assert matches_target_window(chrome_target, fg_gh, owner_hwnd_fn=lambda _: 0) is True
    assert matches_target_window(chrome_target, fg_yt, owner_hwnd_fn=lambda _: 0) is False

    # Janela filha/owned de target.hwnd continua casando
    owned_target = TargetWindowConfig(
        mode="window", hwnd=500, process_name="RobloxPlayerBeta.exe", window_title="Roblox"
    )
    child_dialog = WindowInfo(
        hwnd=501, title="Configurações", process_name="RobloxPlayerBeta.exe", pid=12
    )
    assert (
        matches_target_window(
            owned_target,
            child_dialog,
            hwnd_exists_fn=lambda h: h == 500,
            hwnd_process_fn=lambda _: "RobloxPlayerBeta.exe",
            owner_hwnd_fn=lambda h: 500 if h == 501 else 0,
        )
        is True
    )


def test_list_visible_windows_filters_dwm_cloaked_and_focus_avoids_vk_menu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import macker.native.win32_window as ww

    monkeypatch.setattr(ww.user32, "IsWindowVisible", lambda h: True)
    monkeypatch.setattr(ww.user32, "GetWindow", lambda h, cmd: 0)
    monkeypatch.setattr(
        ww,
        "_get_window_title",
        lambda h: "CloakedUWP" if h == 101 else "JanelaVisivel",
    )
    monkeypatch.setattr(ww, "_get_window_pid", lambda h: 1000 + int(h))
    monkeypatch.setattr(ww, "_get_process_name", lambda pid: "app.exe")
    monkeypatch.setattr(ww, "is_window_cloaked", lambda h: h == 101)
    monkeypatch.setattr(
        ww.user32,
        "EnumWindows",
        lambda cb, lp: (cb(101, lp), cb(102, lp), 1)[-1],
    )

    wins = list_visible_windows(exclude_pid=0)
    assert [w.hwnd for w in wins] == [102]
    assert wins[0].title == "JanelaVisivel"

    # focus_target_window usa AttachThreadInput em fallback e nunca injeta VK_MENU
    attach_calls: list[tuple[int, int, bool]] = []
    fg_attempts = 0

    def _fake_set_fg(_hwnd: int) -> bool:
        nonlocal fg_attempts
        fg_attempts += 1
        return fg_attempts >= 2

    def _fake_attach(id_attach: int, id_attach_to: int, f_attach: bool) -> bool:
        attach_calls.append((int(id_attach), int(id_attach_to), bool(f_attach)))
        return True

    monkeypatch.setattr(ww, "find_target_hwnd", lambda _t: 777)
    monkeypatch.setattr(ww.user32, "IsIconic", lambda _h: False)
    monkeypatch.setattr(ww.user32, "BringWindowToTop", lambda _h: True)
    monkeypatch.setattr(ww.user32, "SetForegroundWindow", _fake_set_fg)
    monkeypatch.setattr(ww.user32, "GetForegroundWindow", lambda: 888)
    monkeypatch.setattr(
        ww.user32,
        "GetWindowThreadProcessId",
        lambda h, _p=None: 222 if h == 888 else 333,
    )
    monkeypatch.setattr(ww.kernel32, "GetCurrentThreadId", lambda: 111)
    monkeypatch.setattr(ww.user32, "AttachThreadInput", _fake_attach)
    monkeypatch.setattr(
        ww.user32,
        "SendInput",
        lambda *a: (_ for _ in ()).throw(AssertionError("Não deve injetar input em focus_target_window")),
    )

    ok = focus_target_window(TargetWindowConfig(mode="window", hwnd=777, process_name="app.exe"))
    assert ok is True
    assert attach_calls == [(111, 222, True), (111, 222, False)]


def test_wait_until_clamps_spin_window_and_avoids_sub_ms_kernel_sleep() -> None:
    now = 0.0
    wait_calls: list[float] = []

    class _FakeStop:
        def is_set(self) -> bool:
            return False

        def wait(self, timeout: float) -> bool:
            nonlocal now
            wait_calls.append(timeout)
            now += timeout
            return False

    ticks = 0

    def _fake_clock() -> float:
        nonlocal now, ticks
        ticks += 1
        if (wait_calls and (0.020 - now) <= 0.005) or ticks > 50:
            now = max(now, 0.020)
        return now

    # spin_window_s=0.5 deve ser clampado para 0.005 -> remaining=0.020 dorme ~0.015 (não faz spin de 500 ms)
    assert wait_until(0.020, stop_event=_FakeStop(), clock=_fake_clock, spin_window_s=0.5) is True  # type: ignore[arg-type]
    assert len(wait_calls) == 1
    assert 0.014 <= wait_calls[0] <= 0.016

    # Gap < 1.5 ms antes da janela de spin (remaining=0.004, spin_window=0.003 -> chunk=0.001 < 0.0015) não chama wait()
    now2 = 0.0
    sub_ms_waits: list[float] = []

    class _SpinStop:
        def is_set(self) -> bool:
            return False

        def wait(self, timeout: float) -> bool:
            sub_ms_waits.append(timeout)
            return False

    def _spin_clock() -> float:
        nonlocal now2
        cur = now2
        now2 += 0.001
        return cur

    assert wait_until(0.004, stop_event=_SpinStop(), clock=_spin_clock, spin_window_s=0.003) is True  # type: ignore[arg-type]
    assert sub_ms_waits == []
