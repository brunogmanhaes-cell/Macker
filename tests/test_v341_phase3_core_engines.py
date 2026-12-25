"""Testes de regressão da Fase 3 (v3.4.1): Hotkeys, Recorder, Guard, Player, Editor e Updater."""

from __future__ import annotations

import hashlib
import os
import random
import threading
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from macker.core.editor import MacroEditorService
from macker.core.hotkeys import GlobalHotkeyManager
from macker.core.player import MacroPlayerService, build_schedule
from macker.core.recorder import MacroRecorderService
from macker.core.updater import ReleaseAsset, UpdateService, _CancelledError
from macker.core.user_input_guard import UserInputGuard
from macker.models import (
    CaptureFilters,
    HotkeyBinding,
    HotkeyConfig,
    HumanizationConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    TargetWindowConfig,
)
from macker.native.win32_hooks import RawKeyboardEvent, RawMouseEvent, Win32HookManager
from macker.native.win32_types import VK_XBUTTON1
from macker.ui.main_window import MainWindow


class _FakeHookManager:
    """Fake sem set_mouse_capture_callback para testar compatibilidade retroativa."""

    def __init__(self) -> None:
        self.kb_listeners: list[Any] = []
        self.ms_listeners: list[Any] = []
        self.key_capture_cb: Any = None
        self.mouse_sources: dict[str, tuple[bool, bool, int]] = {}

    def add_keyboard_listener(self, cb: Any) -> None:
        if cb not in self.kb_listeners:
            self.kb_listeners.append(cb)

    def remove_keyboard_listener(self, cb: Any) -> None:
        if cb in self.kb_listeners:
            self.kb_listeners.remove(cb)

    def add_mouse_listener(self, cb: Any) -> None:
        if cb not in self.ms_listeners:
            self.ms_listeners.append(cb)

    def remove_mouse_listener(self, cb: Any) -> None:
        if cb in self.ms_listeners:
            self.ms_listeners.remove(cb)

    def set_key_capture_callback(self, cb: Any) -> None:
        self.key_capture_cb = cb

    def set_mouse_capture_source(
        self, source: str, *, buttons: bool, movement: bool, throttle_ms: int = 10
    ) -> None:
        self.mouse_sources[source] = (buttons, movement, throttle_ms)

    def set_mouse_requirement(
        self, owner: str, *, buttons: bool = False, movement: bool = False, throttle_ms: int = 10
    ) -> None:
        self.mouse_sources[owner] = (buttons, movement, throttle_ms)

    def clear_mouse_requirement(self, owner: str) -> None:
        self.mouse_sources.pop(owner, None)

    def configure_mouse_capture(
        self, *, buttons: bool, movement: bool, throttle_ms: int = 10
    ) -> None:
        self.mouse_sources["default"] = (buttons, movement, throttle_ms)

    def emit_key(self, is_down: bool, vk: int, sc: int = 0, ext: bool = False, t: float = 1.0) -> None:
        ev = RawKeyboardEvent(is_down=is_down, vk_code=vk, scan_code=sc, extended=ext, perf_time=t)
        if self.key_capture_cb is not None:
            self.key_capture_cb(ev)
            if is_down:
                return
        for cb in list(self.kb_listeners):
            cb(ev)

    def emit_mouse(
        self, event_type: str, x: int = 10, y: int = 10, button: str | None = None, t: float = 1.0
    ) -> None:
        ev = RawMouseEvent(event_type=event_type, x=x, y=y, perf_time=t, button=button)
        for cb in list(self.ms_listeners):
            cb(ev)


class _MouseCaptureFakeHook(_FakeHookManager):
    def __init__(self) -> None:
        super().__init__()
        self._mouse_capture_callback: Any = None

    def set_mouse_capture_callback(self, cb: Any) -> None:
        self._mouse_capture_callback = cb

    def emit_mouse(
        self, event_type: str, x: int = 10, y: int = 10, button: str | None = None, t: float = 1.0
    ) -> None:
        ev = RawMouseEvent(event_type=event_type, x=x, y=y, perf_time=t, button=button)
        if self._mouse_capture_callback is not None and event_type == "down" and button in ("x1", "x2"):
            self._mouse_capture_callback(ev)
            return
        for cb in list(self.ms_listeners):
            cb(ev)


class _RecordingBackend:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def key_down(self, vk: int, sc: int, ext: bool) -> None:
        self.calls.append(("key_down", vk, sc, ext))

    def key_up(self, vk: int, sc: int, ext: bool) -> None:
        self.calls.append(("key_up", vk, sc, ext))

    def mouse_move(self, x: int | None, y: int | None) -> None:
        self.calls.append(("mouse_move", x, y))

    def mouse_down(self, button: str, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_down", button, x, y))

    def mouse_up(self, button: str, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_up", button, x, y))

    def mouse_wheel(self, delta: int, x: int | None = None, y: int | None = None) -> None:
        self.calls.append(("mouse_wheel", delta, x, y))


def test_hold_to_run_fires_hold_stop_on_pause_set_config_mode_change_capture_and_close() -> None:
    def _make_hk() -> tuple[_FakeHookManager, GlobalHotkeyManager, list[str]]:
        hooks = _FakeHookManager()
        events: list[str] = []
        hk = GlobalHotkeyManager(
            hooks,  # type: ignore[arg-type]
            config=HotkeyConfig(
                play_toggle=HotkeyBinding(vk_code=0x77),  # F8
                autoclicker_toggle=HotkeyBinding(vk_code=VK_XBUTTON1),
            ),
        )
        hk.set_autoclicker_activation_mode("hold")
        hk.set_playback_activation_mode("hold")

        def _stop_cb(name: str) -> None:
            # Garante que não há deadlock: callback pode chamar métodos protegidos por _lock
            _ = hk.config
            _ = hk.is_capturing
            events.append(name)

        hk.set_callbacks(
            on_autoclicker_hold_start=lambda: events.append("ac_start"),
            on_autoclicker_hold_stop=lambda: _stop_cb("ac_stop"),
            on_play_hold_start=lambda: events.append("play_start"),
            on_play_hold_stop=lambda: _stop_cb("play_stop"),
        )
        return hooks, hk, events

    # 1) pause(keep_emergency_stop=True)
    hooks, hk, events = _make_hk()
    hooks.emit_mouse("down", button="x1")
    hooks.emit_key(True, 0x77)
    hk.pause(keep_emergency_stop=True)
    assert events == ["ac_start", "play_start", "ac_stop", "play_stop"]

    # 2) set_config
    hooks, hk, events = _make_hk()
    hooks.emit_mouse("down", button="x1")
    hk.set_config(HotkeyConfig())
    assert events == ["ac_start", "ac_stop"]

    # 3) troca de modo para toggle
    hooks, hk, events = _make_hk()
    hooks.emit_mouse("down", button="x1")
    hooks.emit_key(True, 0x77)
    hk.set_autoclicker_activation_mode("toggle")
    hk.set_playback_activation_mode("toggle")
    assert events == ["ac_start", "play_start", "ac_stop", "play_stop"]

    # 4) start_binding_capture e start_single_key_capture
    hooks, hk, events = _make_hk()
    hooks.emit_mouse("down", button="x1")
    hk.start_binding_capture(lambda _b: None)
    assert events == ["ac_start", "ac_stop"]

    hooks, hk, events = _make_hk()
    hooks.emit_key(True, 0x77)
    hk.start_single_key_capture(lambda _e: None)
    assert events == ["play_start", "play_stop"]

    # 5) close()
    hooks, hk, events = _make_hk()
    hooks.emit_mouse("down", button="x1")
    hooks.emit_key(True, 0x77)
    hk.close()
    assert events == ["ac_start", "play_start", "ac_stop", "play_stop"]

    # 6) reset_hold_states() permanece puro (não dispara callbacks)
    hooks, hk, events = _make_hk()
    hooks.emit_mouse("down", button="x1")
    hk.reset_hold_states()
    assert events == ["ac_start"]


def test_single_key_capture_clears_previous_binding_mouse_capture_callback() -> None:
    hooks = _MouseCaptureFakeHook()
    hk = GlobalHotkeyManager(hooks)  # type: ignore[arg-type]
    seen_mouse: list[str] = []
    hooks.add_mouse_listener(lambda ev: seen_mouse.append(f"{ev.event_type}:{ev.button}"))

    _ = hk.start_binding_capture(lambda _b: None)
    assert hooks._mouse_capture_callback is not None
    assert hooks.mouse_sources.get("hotkey_capture") == (True, False, 10)

    single_sid = hk.start_single_key_capture(lambda _e: None)
    assert hooks._mouse_capture_callback is None
    assert hooks.mouse_sources.get("hotkey_capture") == (False, False, 10)

    hooks.emit_key(True, 0x41, sc=30)
    assert hk.is_capturing is False
    # Sessão antiga não pode cancelar nada após conclusão
    assert hk.cancel_capture(single_sid) is False

    # X1/X2 continuam chegando aos listeners normais
    hooks.emit_mouse("down", button="x1")
    assert seen_mouse == ["down:x1"]

    # Compatibilidade com FakeHookManager sem set_mouse_capture_callback
    plain = _FakeHookManager()
    hk_plain = GlobalHotkeyManager(plain)  # type: ignore[arg-type]
    sid = hk_plain.start_binding_capture(lambda _b: None)
    hk_plain.start_single_key_capture(lambda _e: None)
    assert hk_plain.cancel_capture(sid) is False


def test_recorder_ctrl_x1_preserves_plain_x1_discards_lctrl_and_handles_partial_filters() -> None:
    now = [1.0]
    hooks = _FakeHookManager()
    rec = MacroRecorderService(
        hook_manager=hooks,  # type: ignore[arg-type]
        clock=lambda: now[0],
        point_in_pid_fn=lambda _x, _y, _pid: False,
    )
    ignored = [HotkeyBinding(vk_code=VK_XBUTTON1, ctrl=True)]
    rec.start(
        CaptureFilters(record_keyboard=True, record_mouse_buttons=True, record_mouse_movement=False),
        ignored_bindings=ignored,
    )

    # Clique simples X1 (sem Ctrl) DEVE ser gravado
    now[0] = 1.1
    rec.handle_mouse_event(RawMouseEvent("down", 10, 20, 1.1, button="x1"))
    now[0] = 1.15
    rec.handle_mouse_event(RawMouseEvent("up", 10, 20, 1.15, button="x1"))

    # X1 segurado + Ctrl + soltar X1 -> up do botão rastreado NÃO pode ser suprimido
    now[0] = 1.2
    rec.handle_mouse_event(RawMouseEvent("down", 10, 20, 1.2, button="x1"))
    now[0] = 1.25
    rec.handle_keyboard_event(RawKeyboardEvent(True, 0xA2, 29, False, 1.25))
    now[0] = 1.3
    rec.handle_mouse_event(RawMouseEvent("up", 10, 20, 1.3, button="x1"))
    now[0] = 1.32
    rec.handle_keyboard_event(RawKeyboardEvent(False, 0xA2, 29, False, 1.32))

    # Ctrl+X1 (atalho) deve suprimir X1 E descartar LCtrl pendente
    now[0] = 1.5
    rec.handle_keyboard_event(RawKeyboardEvent(True, 0xA2, 29, False, 1.5))
    now[0] = 1.55
    rec.handle_mouse_event(RawMouseEvent("down", 10, 20, 1.55, button="x1"))
    now[0] = 1.6
    rec.handle_mouse_event(RawMouseEvent("up", 10, 20, 1.6, button="x1"))
    now[0] = 1.65
    rec.handle_keyboard_event(RawKeyboardEvent(False, 0xA2, 29, False, 1.65))

    doc = rec.stop()
    assert [(m.event_type, m.button) for m in doc.mouse_events] == [
        ("down", "x1"),
        ("up", "x1"),
        ("down", "x1"),
        ("up", "x1"),
    ]
    assert len(doc.keyboard_actions) == 1  # Apenas o primeiro LCtrl (não do atalho Ctrl+X1)

    # Filtro parcial só-teclado com Ctrl+X1 ainda descarta LCtrl pendente
    now[0] = 2.0
    hooks_kb = _FakeHookManager()
    rec_kb = MacroRecorderService(
        hook_manager=hooks_kb,  # type: ignore[arg-type]
        clock=lambda: now[0],
        point_in_pid_fn=lambda _x, _y, _pid: False,
    )
    rec_kb.start(
        CaptureFilters(record_keyboard=True, record_mouse_buttons=False, record_mouse_movement=False),
        ignored_bindings=ignored,
    )
    assert len(hooks_kb.ms_listeners) == 1
    assert hooks_kb.mouse_sources["recorder"] == (False, False, 10)
    rec_kb.handle_keyboard_event(RawKeyboardEvent(True, 0xA2, 29, False, 2.05))
    rec_kb.handle_mouse_event(RawMouseEvent("down", 10, 20, 2.1, button="x1"))
    doc_kb = rec_kb.stop()
    assert doc_kb.keyboard_actions == []
    assert doc_kb.mouse_events == []

    # Filtro parcial só-mouse usa key_state_fn para suprimir Ctrl+X1 mas manter X1 simples
    ctrl_down = [False]
    now[0] = 3.0
    rec_ms = MacroRecorderService(
        hook_manager=_FakeHookManager(),  # type: ignore[arg-type]
        clock=lambda: now[0],
        point_in_pid_fn=lambda _x, _y, _pid: False,
        key_state_fn=lambda vk: ctrl_down[0] if vk == 0xA2 else False,
    )
    rec_ms.start(
        CaptureFilters(record_keyboard=False, record_mouse_buttons=True, record_mouse_movement=False),
        ignored_bindings=ignored,
    )
    ctrl_down[0] = True
    rec_ms.handle_mouse_event(RawMouseEvent("down", 5, 5, 3.05, button="x1"))
    ctrl_down[0] = False
    rec_ms.handle_mouse_event(RawMouseEvent("down", 5, 5, 3.15, button="x1"))
    rec_ms.handle_mouse_event(RawMouseEvent("up", 5, 5, 3.2, button="x1"))
    doc_ms = rec_ms.stop()
    assert [(m.event_type, m.button) for m in doc_ms.mouse_events] == [
        ("down", "x1"),
        ("up", "x1"),
    ]


def test_user_input_guard_reconciles_modifiers_via_key_state_fn_only_when_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    triggers: list[tuple[str, str]] = []
    phys_ctrl = [True]
    now = [0.0]
    hooks = _FakeHookManager()
    guard = UserInputGuard(
        hooks,  # type: ignore[arg-type]
        on_trigger=lambda a, r: triggers.append((a, r)),
        cursor_pos_fn=lambda: (0, 0),
        clock=lambda: now[0],
        grace_ms=0,
        key_state_fn=lambda vk: phys_ctrl[0] if vk == 0xA2 else False,
    )
    hk = HotkeyConfig(emergency_stop=HotkeyBinding(vk_code=0x70, ctrl=True))  # Ctrl+F1

    # Ctrl já segurado fisicamente antes de arm() -> F1 casa com Ctrl+F1 (não dispara)
    guard.arm(action="stop", threshold_px=40, hotkeys=hk)
    now[0] = 0.5
    hooks.emit_key(True, 0x70, t=0.5)
    assert triggers == []

    # Ctrl solto fisicamente (key-up perdido) -> F1 NÃO casa com Ctrl+F1 (dispara!)
    phys_ctrl[0] = False
    hooks.emit_key(True, 0x70, t=0.6)
    assert triggers == [("stop", "keyboard")]

    # Win32HookManager parado e key_state_fn=None NÃO pode consultar is_vk_physically_down
    import macker.core.user_input_guard as uig_mod

    called: list[int] = []
    monkeypatch.setattr(
        uig_mod,
        "is_vk_physically_down",
        lambda vk: (called.append(vk), False)[1],
        raising=False,
    )
    stopped_mgr = Win32HookManager()
    assert stopped_mgr.is_running is False
    g2 = UserInputGuard(
        stopped_mgr,
        on_trigger=lambda a, r: None,
        cursor_pos_fn=lambda: (0, 0),
        clock=lambda: 0.0,
        grace_ms=0,
    )
    g2.arm(action="stop", threshold_px=40, hotkeys=hk)
    g2._on_keyboard_event(RawKeyboardEvent(True, 0x70, 59, False, 1.0))
    assert called == []


def test_bezier_curves_after_mouse_wheel_never_teleport_backward() -> None:
    doc = MacroDocument(
        name="WheelBezier",
        humanization=HumanizationConfig(smooth_mouse_curves=True, curve_steps=8),
        mouse_events=[
            MouseEvent(event_type="down", timestamp_ms=600, x=800, y=800, button="left"),
            MouseEvent(event_type="move", timestamp_ms=0, x=0, y=0),
            MouseEvent(event_type="wheel", timestamp_ms=500, x=800, y=800, wheel_delta=120),
        ],
    )
    schedule = build_schedule(doc, rng=random.Random(42))
    after_wheel = [it for it in schedule if it.time_ms >= 500 and it.kind == "mouse_move"]
    assert all(it.x is not None and it.x >= 750 for it in after_wheel)
    assert all(it.y is not None and it.y >= 750 for it in after_wheel)
    # E antes do wheel houve curva de (0, 0) até (800, 800)
    before_wheel = [it for it in schedule if 0 < it.time_ms < 500 and it.kind == "mouse_move"]
    assert len(before_wheel) == 8


def test_player_resume_restores_mouse_down_at_last_pos_and_preserves_held_across_pause_transition() -> None:
    backend = _RecordingBackend()
    moves_notified: list[tuple[int, int]] = []
    clock_t = [0.0]
    focus_ok = [True]

    player = MacroPlayerService(
        input_backend=backend,  # type: ignore[arg-type]
        clock=lambda: clock_t[0],
        wait_fn=lambda target, stop: (clock_t.__setitem__(0, target), not stop.is_set())[1],
        focus_checker=lambda _tw: focus_ok[0],
        use_high_res_timer=False,
        on_app_mouse_move=lambda x, y: moves_notified.append((x, y)),
    )

    stop_ev = threading.Event()
    active_keys = [(0x57, 17, False)]
    active_btns = {"left"}
    last_pos: list[tuple[int, int] | None] = [(300, 400)]

    # Simula transição paused_user -> paused_focus -> resume
    states: list[str] = []
    player._on_state_changed = states.append
    player._user_pause_event.set()
    player._run_id = 1

    steps = [0]

    def _fake_wait(target: float, stop: threading.Event) -> bool:
        steps[0] += 1
        clock_t[0] = target
        if steps[0] == 1:
            # Enquanto em paused_user, foco é perdido e usuário despausa
            focus_ok[0] = False
            player._user_pause_event.clear()
        elif steps[0] == 2:
            # Enquanto em paused_focus, foco volta
            focus_ok[0] = True
        return not stop.is_set()

    player._wait_fn = _fake_wait
    target = TargetWindowConfig(mode="window", hwnd=1, process_name="game.exe", resume_delay_ms=0)
    ok, _ = player._wait_for_focus(1, stop_ev, target, active_keys, active_btns, last_pos)  # type: ignore[call-arg]
    assert ok is True
    assert "paused_user" in states and "paused_focus" in states
    # _safety_release mantém mouse_up sem coordenadas
    assert ("mouse_up", "left", None, None) in backend.calls
    # Retomada restaura tecla W e botão left na última posição (300, 400)
    assert ("key_down", 0x57, 17, False) in backend.calls
    assert ("mouse_down", "left", 300, 400) in backend.calls
    assert moves_notified[-1] == (300, 400)


def test_editor_replace_undoable_preserves_tags_and_restores_all_metadata_on_undo_redo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    orig_doc = MacroDocument(
        name="Original",
        playback_repeat=5,
        infinite_repeat=False,
        playback_speed=2.5,
        cycle_delay_ms=300,
        playback_activation_mode="hold",
        capture_filters=CaptureFilters(record_mouse_movement=False),
        humanization=HumanizationConfig(speed_variance_pct=10.0),
        tags=["rpg", "farm"],
        keyboard_actions=[
            KeyboardAction(id="kb-1", vk_code=0x57, scan_code=17, key_name="W", start_ms=0, duration_ms=100)
        ],
    )
    editor = MacroEditorService(orig_doc)
    doc_id = id(editor.document)

    new_doc = MacroDocument(
        name="NovaGrav",
        playback_repeat=1,
        infinite_repeat=True,
        playback_speed=1.0,
        cycle_delay_ms=0,
        playback_activation_mode="toggle",
        capture_filters=CaptureFilters(record_mouse_movement=True),
        humanization=HumanizationConfig(),
        tags=["novo"],
        keyboard_actions=[
            KeyboardAction(id="kb-2", vk_code=0x20, scan_code=57, key_name="Space", start_ms=0, duration_ms=50)
        ],
    )
    editor.replace_document_undoable(new_doc)
    assert id(editor.document) == doc_id
    assert editor.document.name == "NovaGrav"
    assert editor.document.tags == ["novo"]

    assert editor.undo() is True
    assert id(editor.document) == doc_id
    assert editor.document.name == "Original"
    assert editor.document.playback_repeat == 5
    assert editor.document.infinite_repeat is False
    assert editor.document.playback_speed == 2.5
    assert editor.document.cycle_delay_ms == 300
    assert editor.document.playback_activation_mode == "hold"
    assert editor.document.capture_filters.record_mouse_movement is False
    assert editor.document.humanization.speed_variance_pct == 10.0
    assert editor.document.tags == ["rpg", "farm"]

    assert editor.redo() is True
    assert editor.document.name == "NovaGrav"
    assert editor.document.tags == ["novo"]

    # MainWindow._stop_recording preserva tags e MacroTab._on_undo resincroniza widgets
    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    from macker.core.library import clear_default_macros_dir_cache

    cfg_file = tmp_path / "config.json"
    legacy_dir = tmp_path / "legacy"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: legacy_dir)
    clear_default_macros_dir_cache()

    win = MainWindow(enable_hooks=False)
    try:
        win._macro_tab.load_document_into_ui(
            MacroDocument(
                name="AntesRec",
                playback_speed=2.0,
                playback_repeat=7,
                tags=["favorita", "boss"],
                humanization=HumanizationConfig(key_duration_jitter_ms=15),
                keyboard_actions=[
                    KeyboardAction(id="kb-a", vk_code=0x41, scan_code=30, key_name="A", start_ms=0, duration_ms=80)
                ],
            ),
            dirty=False,
        )
        rec_doc = MacroDocument(
            name="Gravada",
            keyboard_actions=[
                KeyboardAction(id="kb-b", vk_code=0x42, scan_code=48, key_name="B", start_ms=0, duration_ms=80)
            ],
        )
        def _fake_stop() -> MacroDocument:
            win._recorder._is_recording = False
            return rec_doc

        monkeypatch.setattr(win._recorder, "stop", _fake_stop)
        monkeypatch.setattr(win._recorder, "_is_recording", True)
        win._stop_recording()
        assert win._editor.document.tags == ["favorita", "boss"]
        assert win._editor.document.name == "Gravada"
        assert win._editor.document.humanization.key_duration_jitter_ms == 15
        assert win._macro_tab._name_edit.text() == "Gravada"

        win._macro_tab._on_undo()
        assert win._editor.document.name == "AntesRec"
        assert win._macro_tab._name_edit.text() == "AntesRec"
        assert win._macro_tab._speed_spin.value() == 2.0
        assert win._macro_tab._repeat_spin.value() == 7

        win._macro_tab._on_redo()
        assert win._editor.document.name == "Gravada"
        assert win._macro_tab._name_edit.text() == "Gravada"
    finally:
        win._force_quit = True
        win.shutdown()
        clear_default_macros_dir_cache()


def test_updater_retries_os_replace_on_transient_defender_permission_error_and_respects_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"MackerFakeInstallerBytes"
    digest = hashlib.sha256(payload).hexdigest()
    asset_name = "Macker-Setup-v3.4.1-win64.exe"
    asset = ReleaseAsset(
        name=asset_name,
        download_url=f"https://github.com/brunogmanhaes-cell/Macker/releases/download/v3.4.1/{asset_name}",
        size=len(payload),
    )
    sha_asset = ReleaseAsset(
        name=f"{asset_name}.sha256",
        download_url=f"https://github.com/brunogmanhaes-cell/Macker/releases/download/v3.4.1/{asset_name}.sha256",
        size=len(digest) + 2,
    )

    class _FakeResp:
        def __init__(self, data: bytes) -> None:
            self._data = data
            self._sent = False
            self.headers = {"Content-Length": str(len(data))}

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: object) -> None:
            pass

        def read(self, _n: int = -1) -> bytes:
            if self._sent:
                return b""
            self._sent = True
            return self._data

    def _fake_open(req: Any, **_kw: Any) -> _FakeResp:
        if str(req.full_url).endswith(".sha256"):
            return _FakeResp(f"{digest}  {asset_name}\n".encode("utf-8"))
        return _FakeResp(payload)

    svc = UpdateService(urlopen_fn=_fake_open)

    # 1) 2 PermissionError transitórios (ex.: Defender) -> sucesso na 3ª tentativa
    attempts = [0]
    real_replace = os.replace

    def _flaky_replace(src: Any, dst: Any) -> None:
        attempts[0] += 1
        if attempts[0] < 3:
            raise PermissionError(5, "Access denied")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _flaky_replace)
    out = svc.download_and_verify_asset(asset, sha_asset, tmp_path / "dl1")
    assert out.read_bytes() == payload
    assert attempts[0] == 3

    # 2) Cancelamento durante backoff aborta limpo e remove .part
    cancel_ev = threading.Event()
    dl2 = tmp_path / "dl2"

    def _always_locked(_src: Any, _dst: Any) -> None:
        cancel_ev.set()
        raise PermissionError(5, "Locked")

    monkeypatch.setattr(os, "replace", _always_locked)
    with pytest.raises(_CancelledError):
        svc.download_and_verify_asset(asset, sha_asset, dl2, cancel_event=cancel_ev)
    assert list(dl2.glob("*.part")) == []
