"""Testes de geometria multi-monitor, correspondência de janela alvo e timer cancelável."""

from __future__ import annotations

import threading
import time

from macker.models import TargetWindowConfig
from macker.native.high_res_timer import HighResolutionTimer, wait_until
from macker.native.win32_input import Win32InputSimulator
from macker.native.win32_types import (
    SM_CXVIRTUALSCREEN,
    SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN,
    SM_YVIRTUALSCREEN,
)
from macker.native.win32_window import WindowInfo, matches_target_window


def test_normalize_virtual_desktop_with_negative_left_monitor(monkeypatch) -> None:
    metrics = {
        SM_XVIRTUALSCREEN: -1920,
        SM_YVIRTUALSCREEN: 0,
        SM_CXVIRTUALSCREEN: 3840,
        SM_CYVIRTUALSCREEN: 1080,
    }
    monkeypatch.setattr(
        "macker.native.win32_input.user32.GetSystemMetrics",
        lambda idx: metrics[idx],
    )

    # Canto extremo esquerdo (-1920, 0) -> (0, 0)
    assert Win32InputSimulator._normalize_virtual_desktop(-1920, 0) == (0, 0)
    # Canto extremo direito (1919, 1079) -> (65535, 65535)
    assert Win32InputSimulator._normalize_virtual_desktop(1919, 1079) == (65535, 65535)
    # Origem do monitor primário (0, 540) fica na metade horizontal (~32776)
    nx, ny = Win32InputSimulator._normalize_virtual_desktop(0, 540)
    assert 32700 <= nx <= 32850
    assert 32700 <= ny <= 32850


def test_matches_target_window_exact_hwnd_and_restarted_process_fallback() -> None:
    any_cfg = TargetWindowConfig(mode="any")
    assert matches_target_window(any_cfg, None) is True

    roblox_cfg = TargetWindowConfig(
        mode="window",
        hwnd=1001,
        process_name="RobloxPlayerBeta.exe",
        window_title="Roblox",
    )
    fg_roblox = WindowInfo(
        hwnd=1001, title="Roblox", process_name="RobloxPlayerBeta.exe", pid=42
    )
    fg_browser = WindowInfo(
        hwnd=2002, title="Chrome", process_name="chrome.exe", pid=99
    )

    # HWND ainda existe: exige match exato
    assert matches_target_window(roblox_cfg, fg_roblox, hwnd_exists_fn=lambda _: True) is True
    assert matches_target_window(roblox_cfg, fg_browser, hwnd_exists_fn=lambda _: True) is False

    # Jogo reiniciado (HWND 1001 não existe mais, novo HWND 3003 com mesmo processo)
    fg_roblox_restarted = WindowInfo(
        hwnd=3003, title="Roblox", process_name="RobloxPlayerBeta.exe", pid=88
    )
    assert (
        matches_target_window(
            roblox_cfg, fg_roblox_restarted, hwnd_exists_fn=lambda _: False
        )
        is True
    )


def test_high_res_timer_and_cancellable_wait_until() -> None:
    stop = threading.Event()
    with HighResolutionTimer():
        target = time.perf_counter() + 2.0

        def cancel_soon() -> None:
            time.sleep(0.025)
            stop.set()

        t = threading.Thread(target=cancel_soon, daemon=True)
        t.start()
        started = time.perf_counter()
        completed = wait_until(target, stop_event=stop)
        elapsed = time.perf_counter() - started
        t.join(timeout=1.0)

    assert completed is False
    assert elapsed < 0.3


def test_virtual_desktop_metrics_cache_avoids_repeated_syscalls(monkeypatch) -> None:
    calls = 0
    metrics = {
        SM_XVIRTUALSCREEN: 0,
        SM_YVIRTUALSCREEN: 0,
        SM_CXVIRTUALSCREEN: 1920,
        SM_CYVIRTUALSCREEN: 1080,
    }

    def counted_metrics(idx: int) -> int:
        nonlocal calls
        calls += 1
        return metrics[idx]

    monkeypatch.setattr(
        "macker.native.win32_input.user32.GetSystemMetrics", counted_metrics
    )
    monkeypatch.setattr(
        "macker.native.win32_input.Win32InputSimulator._send",
        staticmethod(lambda inp: None),
    )

    sim = Win32InputSimulator()
    sim.refresh_virtual_desktop_metrics()
    assert calls == 4

    # 10 movimentos seguidos devem reutilizar o cache (zero novas chamadas GetSystemMetrics)
    for x in range(100, 110):
        sim.mouse_move(x, 200)
    assert calls == 4

    # Novo refresh consulta novamente
    sim.refresh_virtual_desktop_metrics()
    assert calls == 8


def test_wait_until_kernel_mode_zero_spin_window_completes_and_cancels() -> None:
    stop = threading.Event()
    target = time.perf_counter() + 0.015
    assert wait_until(target, stop_event=stop, spin_window_s=0.0) is True

    stop_cancel = threading.Event()
    long_target = time.perf_counter() + 2.0

    def cancel_soon() -> None:
        time.sleep(0.020)
        stop_cancel.set()

    t = threading.Thread(target=cancel_soon, daemon=True)
    t.start()
    started = time.perf_counter()
    completed = wait_until(long_target, stop_event=stop_cancel, spin_window_s=0.0)
    elapsed = time.perf_counter() - started
    t.join(timeout=1.0)

    assert completed is False
    assert elapsed < 0.3
