"""Testes unitários diretos para Win32HookManager, logging_setup, sound_feedback e PositionPickerOverlay (AUD-73)."""

from __future__ import annotations

import ctypes
import logging
import os
import queue
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from macker.core import logging_setup, sound_feedback
from macker.native import win32_hooks
from macker.native.win32_hooks import (
    RawKeyboardEvent,
    RawMouseEvent,
    Win32HookManager,
)
from macker.native.win32_types import (
    KBDLLHOOKSTRUCT,
    LLKHF_EXTENDED,
    LLKHF_INJECTED,
    LLMHF_INJECTED,
    MACKER_EXTRA_INFO,
    MSLLHOOKSTRUCT,
    WM_KEYDOWN,
    WM_KEYUP,
    WM_LBUTTONDOWN,
    WM_LBUTTONUP,
    WM_MBUTTONDOWN,
    WM_MBUTTONUP,
    WM_MOUSEMOVE,
    WM_MOUSEWHEEL,
    WM_RBUTTONDOWN,
    WM_RBUTTONUP,
    WM_SYSKEYDOWN,
    WM_SYSKEYUP,
    WM_XBUTTONDOWN,
    WM_XBUTTONUP,
)
from macker.ui.position_picker_overlay import PositionPickerOverlay


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _msll(x: int = 10, y: int = 20, *, mouse_data: int = 0, flags: int = 0, extra: int = 0) -> MSLLHOOKSTRUCT:
    info = MSLLHOOKSTRUCT()
    info.pt.x = x
    info.pt.y = y
    info.mouseData = mouse_data
    info.flags = flags
    info.dwExtraInfo = extra
    return info


def _kbdll(
    vk: int,
    scan: int,
    *,
    flags: int = 0,
    extra: int = 0,
) -> KBDLLHOOKSTRUCT:
    info = KBDLLHOOKSTRUCT()
    info.vkCode = vk
    info.scanCode = scan
    info.flags = flags
    info.dwExtraInfo = extra
    return info


def test_parse_mouse_button_event_all_buttons_and_rejects_unknown_xbutton() -> None:
    cases = [
        (WM_LBUTTONDOWN, 0, "down", "left", 0),
        (WM_LBUTTONUP, 0, "up", "left", 0),
        (WM_RBUTTONDOWN, 0, "down", "right", 0),
        (WM_RBUTTONUP, 0, "up", "right", 0),
        (WM_MBUTTONDOWN, 0, "down", "middle", 0),
        (WM_MBUTTONUP, 0, "up", "middle", 0),
        (WM_XBUTTONDOWN, 1 << 16, "down", "x1", 0),
        (WM_XBUTTONUP, 2 << 16, "up", "x2", 0),
        (WM_MOUSEWHEEL, (120 & 0xFFFF) << 16, "wheel", None, 120),
        (WM_MOUSEWHEEL, (-120 & 0xFFFF) << 16, "wheel", None, -120),
    ]
    for w_param, mouse_data, exp_type, exp_btn, exp_delta in cases:
        ev = Win32HookManager._parse_mouse_button_event(
            w_param, _msll(100, 200, mouse_data=mouse_data)
        )
        assert ev is not None
        assert ev.event_type == exp_type
        assert ev.button == exp_btn
        assert ev.wheel_delta == exp_delta
        assert (ev.x, ev.y) == (100, 200)

    # XButtons desconhecidos (0, 3) e mensagens desconhecidas retornam None (AUD-22)
    assert Win32HookManager._parse_mouse_button_event(WM_XBUTTONDOWN, _msll(mouse_data=0)) is None
    assert Win32HookManager._parse_mouse_button_event(WM_XBUTTONDOWN, _msll(mouse_data=3 << 16)) is None
    assert Win32HookManager._parse_mouse_button_event(0x9999, _msll()) is None


def test_keyboard_callback_filters_injected_and_enqueues_valid_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_user32 = SimpleNamespace(
        CallNextHookEx=lambda _h, n_code, w_param, l_param: 42,
    )
    monkeypatch.setattr(win32_hooks, "user32", fake_user32)

    mgr_default = Win32HookManager(ignore_external_injected=False)

    # n_code < 0 nunca enfileira
    ev_normal = _kbdll(0x57, 17)
    assert mgr_default._keyboard_callback(-1, WM_KEYDOWN, ctypes.addressof(ev_normal)) == 42
    assert mgr_default._event_queue.empty()

    # Normal KeyDown + SysKeyUp extended
    mgr_default._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(ev_normal))
    ev_ext_up = _kbdll(0x26, 72, flags=LLKHF_EXTENDED)
    mgr_default._keyboard_callback(0, WM_SYSKEYUP, ctypes.addressof(ev_ext_up))

    # MACKER_EXTRA_INFO sempre ignorado
    ev_self = _kbdll(0x57, 17, flags=LLKHF_INJECTED, extra=MACKER_EXTRA_INFO)
    mgr_default._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(ev_self))

    # Injetado externo (ex.: remapeador) aceito por padrão (AUD-23)
    ev_external = _kbdll(0x41, 30, flags=LLKHF_INJECTED, extra=0x1234)
    mgr_default._keyboard_callback(0, WM_SYSKEYDOWN, ctypes.addressof(ev_external))

    events: list[RawKeyboardEvent] = []
    while not mgr_default._event_queue.empty():
        item = mgr_default._event_queue.get_nowait()
        assert isinstance(item, RawKeyboardEvent)
        events.append(item)

    assert [(e.is_down, e.vk_code, e.scan_code, e.extended) for e in events] == [
        (True, 0x57, 17, False),
        (False, 0x26, 72, True),
        (True, 0x41, 30, False),
    ]

    # Com ignore_external_injected=True bloqueia externos também
    mgr_strict = Win32HookManager(ignore_external_injected=True)
    mgr_strict._keyboard_callback(0, WM_KEYDOWN, ctypes.addressof(ev_external))
    assert mgr_strict._event_queue.empty()


def test_mouse_callback_throttling_and_filters(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_user32 = SimpleNamespace(
        CallNextHookEx=lambda _h, n_code, w_param, l_param: 77,
    )
    monkeypatch.setattr(win32_hooks, "user32", fake_user32)

    clock_t = 10.0
    monkeypatch.setattr(win32_hooks.time, "perf_counter", lambda: clock_t)

    mgr = Win32HookManager()
    mgr.configure_mouse_capture(buttons=False, movement=True, throttle_ms=20)

    move1 = _msll(10, 10)
    move2 = _msll(15, 15)
    move3 = _msll(25, 25)
    click_l = _msll(30, 30)

    assert mgr._mouse_callback(0, WM_MOUSEMOVE, ctypes.addressof(move1)) == 77
    clock_t = 10.005  # < 20ms -> throttled
    mgr._mouse_callback(0, WM_MOUSEMOVE, ctypes.addressof(move2))
    # Botão ignorado porque buttons=False
    mgr._mouse_callback(0, WM_LBUTTONDOWN, ctypes.addressof(click_l))
    clock_t = 10.025  # >= 20ms -> aceito
    mgr._mouse_callback(0, WM_MOUSEMOVE, ctypes.addressof(move3))

    # Agora só botões, sem movimento, ignorando MACKER_EXTRA_INFO
    mgr.configure_mouse_capture(buttons=True, movement=False, throttle_ms=0)
    mgr._mouse_callback(0, WM_MOUSEMOVE, ctypes.addressof(move1))
    injected_l = _msll(40, 40, flags=LLMHF_INJECTED, extra=MACKER_EXTRA_INFO)
    right_d = _msll(50, 60)
    mgr._mouse_callback(0, WM_LBUTTONDOWN, ctypes.addressof(injected_l))
    mgr._mouse_callback(0, WM_RBUTTONDOWN, ctypes.addressof(right_d))

    queued: list[RawMouseEvent] = []
    while not mgr._event_queue.empty():
        item = mgr._event_queue.get_nowait()
        assert isinstance(item, RawMouseEvent)
        queued.append(item)

    assert [(e.event_type, e.x, e.y, e.button) for e in queued] == [
        ("move", 10, 10, None),
        ("move", 25, 25, None),
        ("down", 50, 60, "right"),
    ]


def test_dispatch_loop_normal_and_capture_callback_forwards_keyup() -> None:
    mgr = Win32HookManager()
    kb_seen: list[tuple[bool, int]] = []
    ms_seen: list[str] = []
    cap_seen: list[tuple[bool, int]] = []

    def broken_kb(_ev: RawKeyboardEvent) -> None:
        raise RuntimeError("falha simulada no listener")

    mgr.add_keyboard_listener(broken_kb)
    mgr.add_keyboard_listener(lambda ev: kb_seen.append((ev.is_down, ev.vk_code)))
    mgr.add_mouse_listener(lambda ev: ms_seen.append(ev.event_type))

    # Fase 1: Modo normal
    mgr._event_queue.put(RawKeyboardEvent(True, 0x41, 30, False, 1.0))
    mgr._event_queue.put(RawMouseEvent("down", 1, 2, 1.5, button="left"))
    mgr._event_queue.put(None)
    mgr._dispatch_loop()

    # Fase 2: Modo captura exclusivo: KeyDown só vai para capture_cb; KeyUp também vai para listeners (AUD-24)
    mgr.set_key_capture_callback(lambda ev: cap_seen.append((ev.is_down, ev.vk_code)))
    mgr._event_queue.put(RawKeyboardEvent(True, 0x42, 48, False, 2.0))
    mgr._event_queue.put(RawKeyboardEvent(False, 0x42, 48, False, 2.1))
    mgr._event_queue.put(None)
    mgr._dispatch_loop()

    assert cap_seen == [(True, 0x42), (False, 0x42)]
    assert kb_seen == [(True, 0x41), (False, 0x42)]
    assert ms_seen == ["down"]


def test_start_returns_false_and_sets_last_error_when_setwindowshook_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_user32 = SimpleNamespace(
        PeekMessageW=lambda *_a: 0,
        SetWindowsHookExW=lambda *_a: 0,
        UnhookWindowsHookEx=lambda *_a: 1,
        PostThreadMessageW=lambda *_a: 1,
    )
    fake_kernel32 = SimpleNamespace(GetCurrentThreadId=lambda: 98765)
    monkeypatch.setattr(win32_hooks, "user32", fake_user32)
    monkeypatch.setattr(win32_hooks, "kernel32", fake_kernel32)
    monkeypatch.setattr(win32_hooks.ctypes, "get_last_error", lambda: 5)

    mgr = Win32HookManager()
    ok = mgr.start()

    assert ok is False
    assert mgr.is_running is False
    assert "5" in mgr.last_error


def test_logging_setup_writes_file_handles_oserror_and_thread_excepthook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root_logger = logging.getLogger("macker")
    orig_handlers = list(root_logger.handlers)
    orig_level = root_logger.level
    orig_sys_hook = sys.excepthook
    orig_thread_hook = threading.excepthook

    for h in orig_handlers:
        root_logger.removeHandler(h)

    created_handlers: list[logging.Handler] = []
    try:
        log_file = tmp_path / "logs" / "macker.log"
        logger = logging_setup.setup_logging(log_file, level=logging.INFO)
        for h in logger.handlers:
            if isinstance(h, RotatingFileHandler):
                created_handlers.append(h)

        logger.info("linha_de_teste_phase5")
        try:
            raise ValueError("crash_thread_teste")
        except ValueError as exc:
            threading.excepthook(
                threading.ExceptHookArgs(
                    (ValueError, exc, exc.__traceback__, threading.current_thread())
                )
            )

        for h in created_handlers:
            h.flush()
            h.close()
            logger.removeHandler(h)
        created_handlers.clear()

        content = log_file.read_text(encoding="utf-8")
        assert "linha_de_teste_phase5" in content
        assert "crash_thread_teste" in content

        # Fallback para NullHandler quando RotatingFileHandler falha com OSError
        def raise_oserror(*_args, **_kwargs):
            raise OSError("disco somente leitura")

        monkeypatch.setattr(logging_setup, "RotatingFileHandler", raise_oserror)
        fallback_logger = logging_setup.setup_logging(tmp_path / "blocked" / "x.log")
        assert any(isinstance(h, logging.NullHandler) for h in fallback_logger.handlers)
    finally:
        for h in list(root_logger.handlers):
            root_logger.removeHandler(h)
            if h not in orig_handlers:
                h.close()
        for h in orig_handlers:
            root_logger.addHandler(h)
        root_logger.setLevel(orig_level)
        sys.excepthook = orig_sys_hook
        threading.excepthook = orig_thread_hook


def test_sound_feedback_disabled_unknown_and_bounded_queue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted: list[tuple[int, int]] = []
    gate = threading.Event()

    def fake_emit(freq: int, duration_ms: int) -> None:
        gate.wait(timeout=1.0)
        emitted.append((freq, duration_ms))

    monkeypatch.setattr(sound_feedback, "_emit_beep", fake_emit)

    # Limpa fila antes
    while True:
        try:
            sound_feedback._sound_queue.get_nowait()
            sound_feedback._sound_queue.task_done()
        except queue.Empty:
            break

    sound_feedback.play_feedback_tone("record_start", enabled=False)
    sound_feedback.play_feedback_tone("inexistente", enabled=True)  # type: ignore[arg-type]
    assert sound_feedback._sound_queue.qsize() == 0

    for ev in ("record_start", "record_stop", "play_start", "play_stop"):
        sound_feedback.play_feedback_tone(ev, enabled=True)  # type: ignore[arg-type]
    assert sound_feedback._sound_queue.qsize() <= 2

    gate.set()
    sound_feedback._sound_queue.join()
    assert len(emitted) >= 1


def test_position_picker_overlay_pick_right_click_escape_and_paint(
    qt_app, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "macker.ui.position_picker_overlay.get_cursor_pos",
        lambda: (321, 654),
    )

    overlay = PositionPickerOverlay()
    picked: list[tuple[int, int]] = []
    cancelled_count = 0

    def on_cancel() -> None:
        nonlocal cancelled_count
        cancelled_count += 1

    overlay.position_picked.connect(lambda x, y: picked.append((x, y)))
    overlay.cancelled.connect(on_cancel)

    try:
        overlay.open_fullscreen()
        qt_app.processEvents()
        overlay.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(24, 36),
                QPointF(24, 36),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        overlay.repaint()

        # Left click fixa coordenada física e fecha sem cancelar
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(24, 36),
                QPointF(24, 36),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        qt_app.processEvents()
        assert picked == [(321, 654)]
        assert cancelled_count == 0

        # Right click cancela
        overlay.open_fullscreen()
        qt_app.processEvents()
        overlay.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(10, 10),
                QPointF(10, 10),
                Qt.MouseButton.RightButton,
                Qt.MouseButton.RightButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        qt_app.processEvents()
        assert cancelled_count == 1

        # Escape cancela
        overlay.open_fullscreen()
        qt_app.processEvents()
        overlay.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, int(Qt.Key.Key_Escape), Qt.KeyboardModifier.NoModifier)
        )
        qt_app.processEvents()
        assert cancelled_count == 2
    finally:
        overlay._finish_close()
        overlay.close()
