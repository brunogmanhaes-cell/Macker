"""Testes unitários de modelos e migração v3.5.0 (UTF-8 / LF / offline)."""

from __future__ import annotations

import math

from macker.models import (
    DEFAULT_DOUBLE_TAP_WINDOW_MS,
    DEFAULT_TARGET_LOST_TIMEOUT_S,
    MAX_AUTO_REPRESS_MS,
    MAX_KEY_HOLDER_SLOTS,
    MAX_KEY_SEQUENCE_STEPS,
    MIN_AUTO_REPRESS_MS,
    MIN_AUTOCLICKER_INTERVAL_MS,
    AppConfig,
    AutoClickerConfig,
    DynamicHotkeyBinding,
    HotkeyBinding,
    HotkeyConfig,
    KeyHolderConfig,
    KeyHolderSlot,
    KeySequenceStep,
    TargetWindowConfig,
)


def test_constants_and_default_hotkey_slots() -> None:
    assert MIN_AUTOCLICKER_INTERVAL_MS == 10
    assert MIN_AUTO_REPRESS_MS == 50
    assert MAX_AUTO_REPRESS_MS == 60_000
    assert MAX_KEY_HOLDER_SLOTS == 32
    assert MAX_KEY_SEQUENCE_STEPS == 32

    hk = HotkeyConfig()
    assert hk.record_toggle is None
    assert hk.play_toggle is None
    assert hk.autoclicker_toggle is None
    assert hk.emergency_stop is None
    assert hk.all_bindings() == []
    assert hk.all_vks() == set()


def test_hotkey_binding_round_trip_variants() -> None:
    cases = [
        HotkeyBinding(
            vk_code=0x70,
            ctrl=True,
            shift=False,
            alt=True,
            trigger_kind="key",
            double_tap=True,
            double_tap_window_ms=350,
            swallow=True,
        ),
        HotkeyBinding(
            vk_code=0x05,
            ctrl=True,
            trigger_kind="mouse_x",
            double_tap=False,
            swallow=True,
        ),
        HotkeyBinding(
            vk_code=0x06,
            shift=True,
            trigger_kind="key",  # auto-promovido para mouse_x
        ),
        HotkeyBinding(
            vk_code=99,  # normalizado para 0 em wheel
            ctrl=True,
            trigger_kind="wheel_up",
            double_tap=True,
            double_tap_window_ms=250,
            swallow=True,
        ),
        HotkeyBinding(
            vk_code=0,
            alt=True,
            trigger_kind="wheel_down",
            swallow=False,
        ),
    ]

    for binding in cases:
        raw = binding.to_dict()
        restored = HotkeyBinding.from_dict(raw)
        assert restored is not None
        assert restored.trigger_signature() == binding.trigger_signature()
        assert restored.swallow == binding.swallow
        assert restored.double_tap_window_ms == binding.double_tap_window_ms

    # Auto-promoção de VK mouse lateral e vk_code=0 para wheel
    x2_restored = HotkeyBinding.from_dict(cases[2].to_dict())
    assert x2_restored is not None
    assert x2_restored.trigger_kind == "mouse_x"
    assert x2_restored.is_mouse_button is True
    assert x2_restored.mouse_button_name == "x2"

    wheel_up = HotkeyBinding.from_dict(cases[3].to_dict())
    assert wheel_up is not None
    assert wheel_up.vk_code == 0
    assert wheel_up.is_wheel_trigger is True
    assert wheel_up.matches(0, ctrl=True) is False
    assert wheel_up.matches_trigger("wheel_up", 0, ctrl=True) is True
    assert wheel_up.matches_trigger("wheel_down", 0, ctrl=True) is False
    assert "(2\u00d7)" in wheel_up.format_label()


def test_hotkey_config_dedup_by_trigger_signature_and_all_vks_excludes_zero() -> None:
    single_f1 = HotkeyBinding(vk_code=0x70, ctrl=True)
    dup_f1 = HotkeyBinding(vk_code=0x70, ctrl=True, swallow=True)
    double_f1 = HotkeyBinding(vk_code=0x70, ctrl=True, double_tap=True)
    wheel = HotkeyBinding(vk_code=0, ctrl=True, trigger_kind="wheel_up")

    hk = HotkeyConfig(
        record_toggle=single_f1,
        play_toggle=dup_f1,  # mesma trigger_signature -> descartado
        autoclicker_toggle=double_f1,  # double_tap diferente -> mantido
        emergency_stop=wheel,  # vk_code == 0 -> excluído de all_vks()
    )

    assert hk.record_toggle is not None
    assert hk.play_toggle is None
    assert hk.autoclicker_toggle is not None
    assert hk.emergency_stop is not None
    assert hk.all_vks() == {0x70}
    assert 0 not in hk.all_vks()

    # Wheel duplicado com mesmos modificadores também é descartado
    hk_wheel_dup = HotkeyConfig(
        record_toggle=HotkeyBinding(trigger_kind="wheel_down", shift=True),
        play_toggle=HotkeyBinding(trigger_kind="wheel_down", shift=True),
    )
    assert hk_wheel_dup.record_toggle is not None
    assert hk_wheel_dup.play_toggle is None

    restored = HotkeyConfig.from_dict(hk.to_dict())
    assert restored.record_toggle is not None
    assert restored.play_toggle is None
    assert restored.autoclicker_toggle is not None
    assert restored.emergency_stop is not None
    assert restored.all_vks() == {0x70}


def test_dynamic_hotkey_binding_round_trip_and_sanitization() -> None:
    dhk = DynamicHotkeyBinding(
        id="dhk_slot_w",
        target_kind="keyholder_slot",
        target_ref="slot_w",
        binding=HotkeyBinding(vk_code=0x57, alt=True, swallow=True),
        enabled=False,
        label="Segurar W",
    )
    restored = DynamicHotkeyBinding.from_dict(dhk.to_dict())
    assert restored is not None
    assert restored == dhk

    assert DynamicHotkeyBinding.from_dict(None) is None
    assert DynamicHotkeyBinding.from_dict("bad") is None  # type: ignore[arg-type]
    assert DynamicHotkeyBinding.from_dict({"id": "", "target_kind": "macro", "target_ref": "a.json", "binding": {"vk_code": 0x41}}) is None
    assert DynamicHotkeyBinding.from_dict({"id": "x", "target_kind": "invalid", "target_ref": "a.json", "binding": {"vk_code": 0x41}}) is None
    assert DynamicHotkeyBinding.from_dict({"id": "x", "target_kind": "macro", "target_ref": " ", "binding": {"vk_code": 0x41}}) is None
    assert DynamicHotkeyBinding.from_dict({"id": "x", "target_kind": "macro", "target_ref": "a.json", "binding": {"vk_code": 0}}) is None


def test_key_holder_slot_and_config_round_trip_and_sanitization() -> None:
    slot_kb = KeyHolderSlot(
        id="s1",
        label="Andar",
        enabled=True,
        target_kind="keyboard",
        vk_code=0x57,
        scan_code=0x11,
        extended=False,
        key_name="W",
        activation_mode="toggle",
        auto_repress_ms=250,
        press_to_release_vks=[0x10, 0x10, 0, 999, True, 0x11],
        respect_target_window=True,
    )
    slot_ms = KeyHolderSlot(
        id="s2",
        label="Minerar",
        enabled=False,
        target_kind="mouse",
        mouse_button="x2",
        activation_mode="hold",
        auto_repress_ms=30,  # abaixo de 50 -> clamped para 50
        press_to_release_vks=[],
        respect_target_window=False,
    )
    cfg = KeyHolderConfig(
        slots=[slot_kb, slot_ms],
        global_pause_vks=[0x0D, 0x0D, -1, 0x1B, float("nan")],  # type: ignore[list-item]
    )
    restored = KeyHolderConfig.from_dict(cfg.to_dict())
    assert len(restored.slots) == 2
    assert restored.slots[0].press_to_release_vks == [0x10, 0x11]
    assert restored.slots[0].auto_repress_ms == 250
    assert restored.slots[1].target_kind == "mouse"
    assert restored.slots[1].mouse_button == "x2"
    assert restored.slots[1].activation_mode == "hold"
    assert restored.slots[1].auto_repress_ms == MIN_AUTO_REPRESS_MS
    assert restored.global_pause_vks == [0x0D, 0x1B]

    # Sanitização: bad enums, duplicados case-insensitive, >32 slots, floats não-finitos
    corrupt_slots: list[object] = [
        None,
        "not-a-dict",
        {"id": "  "},
        {
            "id": "DUP",
            "target_kind": "gamepad",
            "mouse_button": "invalid",
            "activation_mode": "turbo",
            "vk_code": float("inf"),
            "scan_code": float("nan"),
            "auto_repress_ms": 999_999,
            "press_to_release_vks": list(range(1, 30)),
        },
        {"id": "dup", "vk_code": 0x41},  # duplicado case-insensitive
    ]
    for idx in range(MAX_KEY_HOLDER_SLOTS + 10):
        corrupt_slots.append({"id": f"slot_{idx}", "vk_code": 0x41})

    sanitized = KeyHolderConfig.from_dict(
        {
            "slots": corrupt_slots,
            "global_pause_vks": [0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x29],
        }
    )
    assert len(sanitized.slots) == MAX_KEY_HOLDER_SLOTS
    first = sanitized.slots[0]
    assert first.id == "DUP"
    assert first.target_kind == "keyboard"
    assert first.mouse_button == "left"
    assert first.activation_mode == "toggle"
    assert first.vk_code == 0x57
    assert first.scan_code == 0
    assert first.auto_repress_ms == MAX_AUTO_REPRESS_MS
    assert len(first.press_to_release_vks) == 8
    assert len(sanitized.global_pause_vks) == 8

    # auto_repress_ms <= 0 permanece 0 (desligado)
    assert KeyHolderSlot(id="off", auto_repress_ms=0).auto_repress_ms == 0
    assert KeyHolderSlot(id="neg", auto_repress_ms=-50).auto_repress_ms == 0


def test_key_sequence_step_and_autoclicker_v35_round_trip_and_limits() -> None:
    step_a = KeySequenceStep(vk_code=0x31, scan_code=2, extended=False, key_name="1", hold_ms=20)
    step_b = KeySequenceStep(vk_code=0x32, scan_code=3, extended=False, key_name="2", hold_ms=50)
    assert KeySequenceStep.from_dict(step_a.to_dict()) == step_a
    assert KeySequenceStep.from_dict(None) is None
    assert KeySequenceStep.from_dict({"vk_code": 0, "scan_code": 0}) is None
    assert KeySequenceStep.from_dict({"vk_code": float("nan")}) is None
    assert KeySequenceStep.from_dict({"vk_code": True}) is None

    ac = AutoClickerConfig(
        target_kind="keyboard",
        key_vk_code=0x31,
        key_name="1",
        burst_enabled=True,
        burst_count=4,
        burst_pause_ms=300,
        key_sequence=[step_a, step_b],
        cursor_lock_enabled=True,
    )
    restored = AutoClickerConfig.from_dict(ac.to_dict())
    assert restored.burst_enabled is True
    assert restored.burst_count == 4
    assert restored.burst_pause_ms == 300
    assert restored.key_sequence == [step_a, step_b]
    assert restored.cursor_lock_enabled is True

    # Limite de 32 steps e clamp de burst_count / burst_pause_ms / hold_ms
    many_steps = [
        {"vk_code": 0x41 + (i % 20), "hold_ms": 5000 if i == 0 else -10}
        for i in range(MAX_KEY_SEQUENCE_STEPS + 15)
    ]
    many_steps.insert(0, {"vk_code": 0, "scan_code": 0})  # inválido, descartado
    sanitized = AutoClickerConfig.from_dict(
        {
            "target_kind": "keyboard",
            "key_vk_code": 0x41,
            "burst_enabled": True,
            "burst_count": 9999,
            "burst_pause_ms": -25,
            "key_sequence": many_steps,
            "cursor_lock_enabled": 1,
        }
    )
    assert sanitized.burst_count == 1000
    assert sanitized.burst_pause_ms == 0
    assert len(sanitized.key_sequence) == MAX_KEY_SEQUENCE_STEPS
    assert sanitized.key_sequence[0].hold_ms == 1000
    assert sanitized.key_sequence[1].hold_ms == 0
    assert sanitized.cursor_lock_enabled is True


def test_target_window_config_v35_round_trip_and_sanitization() -> None:
    tw = TargetWindowConfig(
        mode="window",
        hwnd=12345,
        process_name="game.exe",
        window_title="My Game",
        resume_delay_ms=150,
        on_target_lost_action="alert",
        target_lost_timeout_s=45,
    )
    restored = TargetWindowConfig.from_dict(tw.to_dict())
    assert restored == tw

    # Ação inválida, timeout fora da faixa e float não-finito
    bad = TargetWindowConfig.from_dict(
        {
            "mode": "window",
            "process_name": "x.exe",
            "on_target_lost_action": "explode",
            "target_lost_timeout_s": 999,
            "resume_delay_ms": math.nan,
        }
    )
    assert bad.on_target_lost_action == "pause"
    assert bad.target_lost_timeout_s == 300
    assert bad.resume_delay_ms == 200

    neg = TargetWindowConfig.from_dict({"target_lost_timeout_s": -5})
    assert neg.target_lost_timeout_s == 0


def test_app_config_v35_round_trip_and_legacy_migration() -> None:
    cfg = AppConfig(
        pip_last_mode="keyholder",
        key_holder=KeyHolderConfig(
            slots=[KeyHolderSlot(id="s1", vk_code=0x57, key_name="W")],
            global_pause_vks=[0x0D],
        ),
        dynamic_hotkeys=[
            DynamicHotkeyBinding(
                id="dhk1",
                target_kind="keyholder_slot",
                target_ref="s1",
                binding=HotkeyBinding(vk_code=0x74, swallow=True),
            ),
            DynamicHotkeyBinding(
                id="DHK1",  # duplicado case-insensitive -> descartado
                target_kind="macro",
                target_ref="a.json",
                binding=HotkeyBinding(vk_code=0x75),
            ),
        ],
    )
    assert len(cfg.dynamic_hotkeys) == 1
    restored = AppConfig.from_dict(cfg.to_dict())
    assert restored.pip_last_mode == "keyholder"
    assert len(restored.key_holder.slots) == 1
    assert restored.key_holder.slots[0].id == "s1"
    assert restored.key_holder.global_pause_vks == [0x0D]
    assert len(restored.dynamic_hotkeys) == 1
    assert restored.dynamic_hotkeys[0].id == "dhk1"

    # Migração de JSON legado v2.x - v3.4.3 sem campos v3.5.0
    legacy_dict = {
        "config_version": 2,
        "theme": "dark",
        "language": "pt_BR",
        "hotkeys": {
            "record_toggle": {"vk_code": 0},  # legado inválido -> None
            "play_toggle": {"vk_code": 0x71, "ctrl": True, "shift": False, "alt": False},
            "autoclicker_toggle": None,
            "emergency_stop_vk": 0x1B,  # legado v1
        },
        "autoclicker": {
            "button": "left",
            "click_type": "single",
            "milliseconds": 50,
        },
        "target_window": {
            "mode": "window",
            "process_name": "app.exe",
            "window_title": "App",
        },
        "pip_last_mode": "macro",
    }
    migrated = AppConfig.from_dict(legacy_dict)
    assert migrated.hotkeys.record_toggle is None
    assert migrated.hotkeys.play_toggle is not None
    assert migrated.hotkeys.play_toggle.vk_code == 0x71
    assert migrated.hotkeys.play_toggle.trigger_kind == "key"
    assert migrated.hotkeys.play_toggle.swallow is False
    assert migrated.hotkeys.play_toggle.double_tap_window_ms == DEFAULT_DOUBLE_TAP_WINDOW_MS
    assert migrated.hotkeys.emergency_stop is not None
    assert migrated.hotkeys.emergency_stop.vk_code == 0x1B
    assert migrated.autoclicker.burst_enabled is False
    assert migrated.autoclicker.key_sequence == []
    assert migrated.autoclicker.cursor_lock_enabled is False
    assert migrated.target_window.on_target_lost_action == "pause"
    assert migrated.target_window.target_lost_timeout_s == DEFAULT_TARGET_LOST_TIMEOUT_S
    assert migrated.key_holder.slots == []
    assert migrated.key_holder.global_pause_vks == []
    assert migrated.dynamic_hotkeys == []


def test_legacy_hotkey_zero_and_corrupt_inputs_return_none() -> None:
    assert HotkeyBinding.from_dict({"vk_code": 0}) is None
    assert HotkeyBinding.from_dict({"vk_code": -1}) is None
    assert HotkeyBinding.from_dict({"vk_code": 256}) is None
    assert HotkeyBinding.from_dict({"vk_code": True}) is None
    assert HotkeyBinding.from_dict({"vk_code": float("nan")}) is None
    assert HotkeyBinding.from_dict({"vk_code": float("inf")}) is None
    assert HotkeyBinding.from_dict({"vk_code": 0x41, "trigger_kind": "invalid"}) is None
    assert HotkeyBinding.from_dict({"vk_code": 0x41, "double_tap_window_ms": 1}).double_tap_window_ms == 100  # type: ignore[union-attr]
    assert HotkeyBinding.from_dict({"vk_code": 0x41, "double_tap_window_ms": 9999}).double_tap_window_ms == 1000  # type: ignore[union-attr]
    assert HotkeyBinding.from_dict(None) is None
    assert HotkeyBinding.from_dict({}) is None
