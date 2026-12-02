"""Testes de atalhos globais compostos (Ctrl+F1), padrão em branco e captura Win32."""

from __future__ import annotations

from macker.core.hotkeys import GlobalHotkeyManager
from macker.models import HotkeyBinding, HotkeyConfig
from macker.native.win32_hooks import RawKeyboardEvent


class FakeHookManager:
    def __init__(self) -> None:
        self.listeners = []
        self.capture_cb = None

    def add_keyboard_listener(self, cb) -> None:
        self.listeners.append(cb)

    def remove_keyboard_listener(self, cb) -> None:
        if cb in self.listeners:
            self.listeners.remove(cb)

    def set_key_capture_callback(self, cb) -> None:
        self.capture_cb = cb

    def emit(self, event: RawKeyboardEvent) -> None:
        if self.capture_cb is not None:
            self.capture_cb(event)
            return
        for cb in list(self.listeners):
            cb(event)


def test_default_hotkeys_are_all_blank() -> None:
    cfg = HotkeyConfig()
    assert cfg.record_toggle is None
    assert cfg.play_toggle is None
    assert cfg.autoclicker_toggle is None
    assert cfg.emergency_stop is None
    assert cfg.all_bindings() == []


def test_combo_hotkey_ctrl_f1_only_fires_with_modifier() -> None:
    hooks = FakeHookManager()
    fired: list[str] = []

    cfg = HotkeyConfig(
        record_toggle=HotkeyBinding(vk_code=0x70, ctrl=True),  # Ctrl+F1
        emergency_stop=HotkeyBinding(vk_code=0x1B, shift=False),  # Esc
    )
    active = [False]
    mgr = GlobalHotkeyManager(hooks, cfg)
    mgr.set_callbacks(
        on_record_toggle=lambda: fired.append("record"),
        on_emergency_stop=lambda: fired.append("emergency"),
        is_operation_active=lambda: active[0],
    )

    # F1 sozinho NÃO deve disparar Ctrl+F1
    hooks.emit(RawKeyboardEvent(True, 0x70, 59, False, 1.0))
    hooks.emit(RawKeyboardEvent(False, 0x70, 59, False, 1.1))
    assert fired == []

    # Ctrl + F1 deve disparar exatamente uma vez (auto-repeat ignorado)
    hooks.emit(RawKeyboardEvent(True, 0xA2, 29, False, 1.2))
    hooks.emit(RawKeyboardEvent(True, 0x70, 59, False, 1.21))
    hooks.emit(RawKeyboardEvent(True, 0x70, 59, False, 1.25))
    hooks.emit(RawKeyboardEvent(False, 0x70, 59, False, 1.30))
    hooks.emit(RawKeyboardEvent(False, 0xA2, 29, False, 1.32))
    assert fired == ["record"]

    # Esc com operação ociosa NÃO dispara emergency_stop
    hooks.emit(RawKeyboardEvent(True, 0x1B, 1, False, 1.4))
    hooks.emit(RawKeyboardEvent(False, 0x1B, 1, False, 1.45))
    assert fired == ["record"]

    # Esc com operação ativa dispara emergency_stop
    active[0] = True
    hooks.emit(RawKeyboardEvent(True, 0x1B, 1, False, 1.5))
    hooks.emit(RawKeyboardEvent(False, 0x1B, 1, False, 1.55))
    assert fired == ["record", "emergency"]


def test_binding_capture_and_single_key_capture_via_hook() -> None:
    hooks = FakeHookManager()
    mgr = GlobalHotkeyManager(hooks)

    captured_bindings: list[HotkeyBinding] = []
    mgr.start_binding_capture(captured_bindings.append)

    # Pressionar Ctrl + Shift sozinhos aguarda a tecla principal
    hooks.emit(RawKeyboardEvent(True, 0xA2, 29, False, 2.0))
    hooks.emit(RawKeyboardEvent(True, 0xA0, 42, False, 2.01))
    assert captured_bindings == []

    # Pressionar F1 fecha a captura como Ctrl+Shift+F1
    hooks.emit(RawKeyboardEvent(True, 0x70, 59, False, 2.02))
    assert len(captured_bindings) == 1
    b = captured_bindings[0]
    assert (b.vk_code, b.ctrl, b.shift, b.alt) == (0x70, True, True, False)
    assert b.format_label() == "Ctrl+Shift+F1"
    assert hooks.capture_cb is None

    # Captura de tecla única preserva LShift exato (0xA0)
    captured_keys: list[RawKeyboardEvent] = []
    mgr.start_single_key_capture(captured_keys.append)
    hooks.emit(RawKeyboardEvent(True, 0xA0, 42, False, 3.0))
    assert len(captured_keys) == 1
    assert captured_keys[0].vk_code == 0xA0
    assert captured_keys[0].scan_code == 42
