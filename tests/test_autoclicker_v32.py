"""Testes da Fase 1 (v3.2.0): botões laterais X1/X2 (1.5) e Auto Key Presser (1.2)."""

from __future__ import annotations

import os
import random
from pathlib import Path
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from macker.core.autoclicker import AutoClickerService
from macker.core.library import clear_default_macros_dir_cache
from macker.models import AutoClickerConfig, AutoClickerPreset, TargetWindowConfig
from macker.native.win32_input import Win32InputSimulator
from macker.native.win32_types import (
    MOUSEEVENTF_XDOWN,
    MOUSEEVENTF_XUP,
    XBUTTON1,
    XBUTTON2,
)
from macker.ui.main_window import MainWindow


class _RecordingBackend:
    def __init__(self, *, support_key_tap: bool = True) -> None:
        self.calls: list[tuple] = []
        self._support_key_tap = support_key_tap
        if support_key_tap:
            self.key_tap = self._key_tap_impl  # type: ignore[assignment]

    def key_down(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.calls.append(("key_down", vk_code, scan_code, extended))

    def key_up(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.calls.append(("key_up", vk_code, scan_code, extended))

    def _key_tap_impl(self, vk_code: int, scan_code: int, extended: bool = False) -> None:
        self.calls.append(("key_tap", vk_code, scan_code, extended))

    def mouse_move(self, x: int, y: int) -> None:
        self.calls.append(("mouse_move", x, y))

    def mouse_down(self, button: str, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_down", button, x, y))

    def mouse_up(self, button: str, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_up", button, x, y))

    def mouse_click(self, button: str, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_click", button, x, y))

    def mouse_wheel(self, delta: int, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_wheel", delta, x, y))


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_autoclicker_config_accepts_x1_x2_and_rejects_hwheel_and_invalid_buttons() -> None:
    for ok_btn in ("left", "middle", "right", "x1", "x2"):
        cfg = AutoClickerConfig(button=ok_btn)  # type: ignore[arg-type]
        assert cfg.button == ok_btn
        assert AutoClickerConfig.from_dict(cfg.to_dict()).button == ok_btn

    for bad_btn in ("hwheel", "wheel_left", "wheel_right", "extra", ""):
        with pytest.raises(ValueError):
            AutoClickerConfig(button=bad_btn)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        AutoClickerConfig(target_kind="keyboard", key_vk_code=0, key_scan_code=0)


def test_win32_input_x1_x2_send_batch_and_down_up_flags_and_mousedata() -> None:
    sim = Win32InputSimulator(clock=lambda: 0.0)
    sent_batches: list[list] = []
    sent_singles: list = []

    with (
        patch.object(sim, "_dispatch_send_batch", side_effect=lambda b: sent_batches.append(list(b))),
        patch.object(sim, "_dispatch_send", side_effect=lambda i: sent_singles.append(i)),
        patch.object(sim, "_get_cached_metrics", return_value=(0, 0, 1920, 1080)),
    ):
        sim.mouse_click("x1", 100, 200)
        sim.mouse_click("x2")
        sim.mouse_down("x1")
        sim.mouse_up("x2")
        sim.key_tap(0x41, 30, False)

    # mouse_click("x1", 100, 200): [move, down, up]
    assert len(sent_batches[0]) == 3
    assert sent_batches[0][1].union.mi.dwFlags == MOUSEEVENTF_XDOWN
    assert sent_batches[0][1].union.mi.mouseData == XBUTTON1
    assert sent_batches[0][2].union.mi.dwFlags == MOUSEEVENTF_XUP
    assert sent_batches[0][2].union.mi.mouseData == XBUTTON1

    # mouse_click("x2"): [down, up]
    assert len(sent_batches[1]) == 2
    assert sent_batches[1][0].union.mi.dwFlags == MOUSEEVENTF_XDOWN
    assert sent_batches[1][0].union.mi.mouseData == XBUTTON2
    assert sent_batches[1][1].union.mi.dwFlags == MOUSEEVENTF_XUP
    assert sent_batches[1][1].union.mi.mouseData == XBUTTON2

    # key_tap: [down, up] em lote único
    assert len(sent_batches[2]) == 2
    assert sent_singles[0].union.mi.dwFlags == MOUSEEVENTF_XDOWN
    assert sent_singles[0].union.mi.mouseData == XBUTTON1
    assert sent_singles[1].union.mi.dwFlags == MOUSEEVENTF_XUP
    assert sent_singles[1].union.mi.mouseData == XBUTTON2


def test_autoclicker_x1_x2_single_double_hold_safe_focus_and_safety_release() -> None:
    backend = _RecordingBackend()
    for btn in ("x1", "x2"):
        backend.calls.clear()
        cfg = AutoClickerConfig(
            button=btn,  # type: ignore[arg-type]
            click_type="single",
            click_hold_ms=0,
            repeat_mode="count",
            repeat_count=1,
        )
        svc = AutoClickerService(
            backend,
            clock=lambda: 0.0,
            wait_fn=lambda _t, _ev: True,
            use_high_res_timer=False,
        )
        assert svc.run_blocking(cfg) == 1
        assert ("mouse_click", btn, None, None) in backend.calls

    # Double
    backend.calls.clear()
    cfg_dbl = AutoClickerConfig(
        button="x1",
        click_type="double",
        click_hold_ms=10,
        milliseconds=100,
        repeat_mode="count",
        repeat_count=1,
    )
    svc_dbl = AutoClickerService(
        backend,
        clock=lambda: 0.0,
        wait_fn=lambda _t, _ev: True,
        use_high_res_timer=False,
    )
    assert svc_dbl.run_blocking(cfg_dbl) == 1
    assert sum(1 for c in backend.calls if c[0] == "mouse_down" and c[1] == "x1") == 2
    assert sum(1 for c in backend.calls if c[0] == "mouse_up" and c[1] == "x1") == 2

    # Hold com perda de foco -> release -> reengaje -> stop release
    backend.calls.clear()
    focus_seq = iter([True, False, True, True])
    waits = 0

    def _wait_hold(_t, stop_ev):
        nonlocal waits
        waits += 1
        if waits >= 4:
            stop_ev.set()
            return False
        return True

    states: list[str] = []
    svc_hold = AutoClickerService(
        backend,
        clock=lambda: 0.0,
        wait_fn=_wait_hold,
        focus_checker=lambda _tgt: next(focus_seq, True),
        use_high_res_timer=False,
        on_state_changed=states.append,
    )
    cfg_hold = AutoClickerConfig(button="x2", click_type="hold")
    count = svc_hold.run_blocking(cfg_hold, target_window=TargetWindowConfig(mode="window", process_name="app.exe", resume_delay_ms=0))
    assert count >= 2
    assert "paused_focus" in states
    assert states[-1] == "idle"
    assert backend.calls[-1] == ("mouse_up", "x2", None, None)


def test_autoclicker_keyboard_mode_10ms_floor_clamps_raw_and_jitter() -> None:
    cfg = AutoClickerConfig(
        target_kind="keyboard",
        key_vk_code=0x20,
        key_name="Space",
        milliseconds=0,
        jitter_ms=50,
    )
    assert cfg.is_interval_clamped is True
    assert cfg.base_interval_ms == 10
    assert "(mín.)" in cfg.summary_label()
    assert cfg.summary_label().startswith("Tecla Space")

    backend = _RecordingBackend()
    svc = AutoClickerService(backend, rng=random.Random(1), use_high_res_timer=False)
    for _ in range(50):
        assert svc._next_interval_seconds(cfg) >= 0.010


def test_autoclicker_keyboard_single_double_hold_and_hold_ms_exceeding_interval() -> None:
    backend = _RecordingBackend(support_key_tap=True)
    # Single com key_hold_ms=0 usa key_tap em lote
    cfg_tap = AutoClickerConfig(
        target_kind="keyboard",
        key_vk_code=0x41,
        key_scan_code=30,
        key_name="A",
        key_hold_ms=0,
        position_mode="fixed",
        fixed_x=500,
        fixed_y=500,
        repeat_mode="count",
        repeat_count=2,
    )
    svc = AutoClickerService(
        backend, clock=lambda: 0.0, wait_fn=lambda _t, _ev: True, use_high_res_timer=False
    )
    assert svc.run_blocking(cfg_tap) == 2
    assert not any(c[0].startswith("mouse_") for c in backend.calls)
    assert backend.calls == [
        ("key_tap", 0x41, 30, False),
        ("key_tap", 0x41, 30, False),
    ]

    # Single sem key_tap faz fallback para key_down + key_up
    backend_no_tap = _RecordingBackend(support_key_tap=False)
    cfg_fallback = AutoClickerConfig(
        target_kind="keyboard",
        key_vk_code=0x42,
        key_scan_code=48,
        key_name="B",
        key_hold_ms=500,  # > intervalo de 10 ms, deve ser clampado
        milliseconds=10,
        repeat_mode="count",
        repeat_count=1,
    )
    targets: list[float] = []
    svc_fb = AutoClickerService(
        backend_no_tap,
        clock=lambda: 0.0,
        wait_fn=lambda t, _ev: (targets.append(t), True)[1],
        use_high_res_timer=False,
    )
    assert svc_fb.run_blocking(cfg_fallback) == 1
    assert targets[0] == pytest.approx(0.008)
    assert backend_no_tap.calls == [
        ("key_down", 0x42, 48, False),
        ("key_up", 0x42, 48, False),
    ]

    # Double
    backend_dbl = _RecordingBackend()
    cfg_dbl = AutoClickerConfig(
        target_kind="keyboard",
        key_vk_code=0x43,
        key_scan_code=46,
        key_name="C",
        click_type="double",
        key_hold_ms=10,
        milliseconds=100,
        repeat_mode="count",
        repeat_count=1,
    )
    svc_dbl = AutoClickerService(
        backend_dbl, clock=lambda: 0.0, wait_fn=lambda _t, _ev: True, use_high_res_timer=False
    )
    assert svc_dbl.run_blocking(cfg_dbl) == 1
    assert sum(1 for c in backend_dbl.calls if c[0] == "key_down") == 2
    assert sum(1 for c in backend_dbl.calls if c[0] == "key_up") == 2


def test_autoclicker_keyboard_extended_keys_and_vk_only_keys() -> None:
    backend = _RecordingBackend(support_key_tap=True)
    # Tecla estendida (Seta Direita)
    cfg_ext = AutoClickerConfig(
        target_kind="keyboard",
        key_vk_code=0x27,
        key_scan_code=0x4D,
        key_extended=True,
        key_name="Right",
        key_hold_ms=0,
        repeat_mode="count",
        repeat_count=1,
    )
    svc = AutoClickerService(
        backend, clock=lambda: 0.0, wait_fn=lambda _t, _ev: True, use_high_res_timer=False
    )
    svc.run_blocking(cfg_ext)
    assert backend.calls == [("key_tap", 0x27, 0x4D, True)]

    # Tecla vk-only (Pause)
    backend.calls.clear()
    cfg_vk = AutoClickerConfig(
        target_kind="keyboard",
        key_vk_code=0x13,
        key_scan_code=0,
        key_extended=False,
        key_name="Pause",
        key_hold_ms=10,
        repeat_mode="count",
        repeat_count=1,
    )
    svc.run_blocking(cfg_vk)
    assert backend.calls == [("key_down", 0x13, 0, False), ("key_up", 0x13, 0, False)]


def test_autoclicker_keyboard_safe_focus_releases_key_on_focus_loss_and_stop() -> None:
    backend = _RecordingBackend()
    focus_seq = iter([True, False, True])
    waits = 0

    def _wait(_t, stop_ev):
        nonlocal waits
        waits += 1
        if waits >= 3:
            stop_ev.set()
            return False
        return True

    states: list[str] = []
    svc = AutoClickerService(
        backend,
        clock=lambda: 0.0,
        wait_fn=_wait,
        focus_checker=lambda _tgt: next(focus_seq, True),
        use_high_res_timer=False,
        on_state_changed=states.append,
    )
    cfg = AutoClickerConfig(
        target_kind="keyboard",
        click_type="hold",
        key_vk_code=0x57,
        key_scan_code=17,
        key_name="W",
    )
    clicks = svc.run_blocking(
        cfg,
        target_window=TargetWindowConfig(
            mode="window", process_name="game.exe", resume_delay_ms=0
        ),
    )
    assert clicks >= 2
    assert "paused_focus" in states
    assert states[-1] == "idle"
    assert backend.calls[-1] == ("key_up", 0x57, 17, False)


def test_autoclicker_legacy_preset_without_target_kind_defaults_to_mouse() -> None:
    legacy_payload = {
        "name": "Antigo",
        "config": {
            "button": "right",
            "click_type": "single",
            "milliseconds": 50,
        },
    }
    preset = AutoClickerPreset.from_dict(legacy_payload)
    assert preset.config.target_kind == "mouse"
    assert preset.config.button == "right"
    assert preset.config.activation_mode == "toggle"


def test_v32_autoclicker_x1_x2_keyboard_mode_pip_sync_and_680x480_geometry(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.json"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: tmp_path / "legacy")
    clear_default_macros_dir_cache()

    win = MainWindow(enable_hooks=False)
    try:
        win.resize(680, 480)
        win._switch_page(1)
        win.show()
        qt_app.processEvents()

        tab = win._clicker_tab
        assert tab._button_combo.findData("x1") >= 0
        assert tab._button_combo.findData("x2") >= 0

        # Alterna para Teclado e valida UI + PiP + largura
        kb_cfg = AutoClickerConfig(
            target_kind="keyboard",
            key_vk_code=0x2C,
            key_name="PrintScreen",
            milliseconds=0,
        )
        tab.set_config(kb_cfg)
        qt_app.processEvents()
        assert tab._pos_card.isVisible() is False
        assert tab._key_row_widget.isVisible() is True
        assert tab._clicks_label.text().startswith("Teclas:")
        assert tab._effective_label.property("clamped") == "true"

        win._pip.set_clicker_state(
            state="idle",
            config=kb_cfg,
            clicks=0,
            target_label="Qualquer",
        )
        win._pip.show()
        qt_app.processEvents()
        assert "Teclado" in win._pip._clicker_meta.text()
        assert win._pip.width() <= 372
        assert win._pip._preset_combo.width() >= 90
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()
