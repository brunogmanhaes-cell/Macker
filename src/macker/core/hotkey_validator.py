"""Validação pura de atalhos globais: duplicatas, atalhos perigosos e avisos."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from macker.core.i18n import tr
from macker.models import HotkeyBinding, HotkeyConfig
from macker.models.key_names import MODIFIER_VKS, MOUSE_TRIGGER_VKS

HotkeySeverity = Literal["ok", "warning", "error", "duplicate"]

SLOT_LABEL_KEYS: dict[str, str] = {
    "record_toggle": "settings.slot_record",
    "play_toggle": "settings.slot_play",
    "autoclicker_toggle": "settings.slot_clicker",
    "emergency_stop": "settings.slot_emergency",
}

SLOT_LABELS: dict[str, str] = {
    "record_toggle": "Gravar / Parar",
    "play_toggle": "Reproduzir / Parar",
    "autoclicker_toggle": "Auto Clicker",
    "emergency_stop": "Parada de Emergência",
}


def get_slot_label(slot_name: str) -> str:
    """Retorna o rótulo traduzido do slot de atalho global."""
    key = SLOT_LABEL_KEYS.get(slot_name)
    return tr(key) if key is not None else slot_name

_COMMON_SHORTCUT_VKS: frozenset[int] = frozenset(
    {
        ord("C"),
        ord("V"),
        ord("X"),
        ord("Z"),
        ord("Y"),
        ord("A"),
        ord("S"),
    }
)

_COMMON_SINGLE_VKS: frozenset[int] = frozenset(
    {
        0x74,  # F5
        0x7A,  # F11
        0x2C,  # PrintScreen
    }
)

_PLAIN_TYPING_VKS: frozenset[int] = frozenset(
    {
        *range(0x30, 0x3A),  # 0-9
        *range(0x41, 0x5B),  # A-Z
        0x20,  # Space
        0x0D,  # Enter
        0x08,  # Backspace
        0x09,  # Tab
    }
)


@dataclass(frozen=True, slots=True)
class HotkeyValidationResult:
    """Resultado estruturado da validação de um atalho global."""

    severity: HotkeySeverity
    code: str
    message: str
    conflicting_slot: str | None = None


def normalize_hotkey_text(text: str) -> str:
    """Normaliza uma string de atalho para ordem canônica `Ctrl+Shift+Alt+<Key>`."""
    parts = [p.strip() for p in (text or "").split("+") if p.strip()]
    if not parts:
        return ""

    ctrl = False
    shift = False
    alt = False
    main_key = ""

    for part in parts:
        low = part.lower()
        if low in ("ctrl", "control"):
            ctrl = True
        elif low == "shift":
            shift = True
        elif low == "alt":
            alt = True
        else:
            main_key = part.upper() if len(part) == 1 else part

    out: list[str] = []
    if ctrl:
        out.append("Ctrl")
    if shift:
        out.append("Shift")
    if alt:
        out.append("Alt")
    if main_key:
        out.append(main_key)
    return "+".join(out)


def validate_hotkey_binding(
    slot_name: str,
    binding: HotkeyBinding | None,
    current_config: HotkeyConfig,
) -> HotkeyValidationResult:
    """Valida conflitos internos, combinações de risco do sistema e teclas comuns."""
    if binding is None:
        return HotkeyValidationResult("ok", "empty", "")

    vk = int(binding.vk_code)
    if vk in MODIFIER_VKS:
        return HotkeyValidationResult(
            "error",
            "modifier_only",
            tr("hotkey.err_modifier_only"),
        )

    if vk in MOUSE_TRIGGER_VKS:
        # Ainda verifica duplicatas abaixo, mas nunca alerta como tecla de digitação.
        pass

    # Combinações bloqueadas de alto risco no Windows
    if vk in (0x5B, 0x5C):
        return HotkeyValidationResult(
            "error",
            "win_key",
            tr("hotkey.err_win_key"),
        )
    if vk == 0x2E and binding.ctrl and binding.alt:
        return HotkeyValidationResult(
            "error",
            "ctrl_alt_del",
            tr("hotkey.err_ctrl_alt_del"),
        )
    if vk == 0x73 and binding.alt and not binding.ctrl and not binding.shift:
        return HotkeyValidationResult(
            "error",
            "alt_f4",
            tr("hotkey.err_alt_f4"),
        )
    if vk == 0x09 and binding.alt:
        return HotkeyValidationResult(
            "error",
            "alt_tab",
            tr("hotkey.err_alt_tab"),
        )
    if vk == 0x1B and binding.alt:
        return HotkeyValidationResult(
            "error",
            "alt_esc",
            tr("hotkey.err_alt_esc"),
        )
    if vk == 0x1B and binding.ctrl:
        return HotkeyValidationResult(
            "error",
            "ctrl_esc",
            tr("hotkey.err_ctrl_esc"),
        )

    # Duplicata interna com outro slot
    new_sig = binding.signature()
    for other_slot in SLOT_LABEL_KEYS:
        if other_slot == slot_name:
            continue
        other_binding = getattr(current_config, other_slot, None)
        if other_binding is not None and other_binding.signature() == new_sig:
            other_label = get_slot_label(other_slot)
            return HotkeyValidationResult(
                "duplicate",
                "duplicate_slot",
                tr("hotkey.err_duplicate", slot=other_label),
                conflicting_slot=other_slot,
            )

    # Avisos (permitidos, mas exibidos inline)
    has_mods = binding.ctrl or binding.shift or binding.alt
    if vk == 0x1B and not has_mods:
        if slot_name == "emergency_stop":
            return HotkeyValidationResult("ok", "ok", "")
        return HotkeyValidationResult(
            "warning",
            "esc_non_emergency",
            tr("hotkey.warn_esc_non_emergency"),
        )

    if binding.ctrl and not binding.alt and not binding.shift and vk in _COMMON_SHORTCUT_VKS:
        return HotkeyValidationResult(
            "warning",
            "common_shortcut",
            tr("hotkey.warn_common_shortcut"),
        )

    if not has_mods and vk in _COMMON_SINGLE_VKS:
        return HotkeyValidationResult(
            "warning",
            "common_key",
            tr("hotkey.warn_common_key"),
        )

    if not has_mods and vk in _PLAIN_TYPING_VKS:
        return HotkeyValidationResult(
            "warning",
            "plain_typing_key",
            tr("hotkey.warn_plain_typing"),
        )

    return HotkeyValidationResult("ok", "ok", "")
