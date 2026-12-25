"""Validação pura de atalhos globais: duplicatas, atalhos perigosos e avisos."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from macker.models import HotkeyBinding, HotkeyConfig
from macker.models.key_names import MODIFIER_VKS, MOUSE_TRIGGER_VKS

HotkeySeverity = Literal["ok", "warning", "error", "duplicate"]

SLOT_LABELS: dict[str, str] = {
    "record_toggle": "Gravar / Parar",
    "play_toggle": "Reproduzir / Parar",
    "autoclicker_toggle": "Auto Clicker",
    "emergency_stop": "Parada de Emergência",
}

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
            "Escolha uma tecla principal além do modificador.",
        )

    if vk in MOUSE_TRIGGER_VKS:
        # Ainda verifica duplicatas abaixo, mas nunca alerta como tecla de digitação.
        pass

    # Combinações bloqueadas de alto risco no Windows
    if vk in (0x5B, 0x5C):
        return HotkeyValidationResult(
            "error",
            "win_key",
            "Tecla Windows não pode ser usada como atalho global.",
        )
    if vk == 0x2E and binding.ctrl and binding.alt:
        return HotkeyValidationResult(
            "error",
            "ctrl_alt_del",
            "Ctrl+Alt+Delete é reservado pelo Windows.",
        )
    if vk == 0x73 and binding.alt and not binding.ctrl and not binding.shift:
        return HotkeyValidationResult(
            "error",
            "alt_f4",
            "Alt+F4 fecha a janela ativa e não é permitido como atalho.",
        )
    if vk == 0x09 and binding.alt:
        return HotkeyValidationResult(
            "error",
            "alt_tab",
            "Alt+Tab é reservado para alternar janelas no Windows.",
        )
    if vk == 0x1B and binding.alt:
        return HotkeyValidationResult(
            "error",
            "alt_esc",
            "Alt+Esc é reservado pelo sistema operacional.",
        )
    if vk == 0x1B and binding.ctrl:
        return HotkeyValidationResult(
            "error",
            "ctrl_esc",
            "Ctrl+Esc abre o Menu Iniciar e é reservado pelo Windows.",
        )

    # Duplicata interna com outro slot
    new_sig = binding.signature()
    for other_slot in SLOT_LABELS:
        if other_slot == slot_name:
            continue
        other_binding = getattr(current_config, other_slot, None)
        if other_binding is not None and other_binding.signature() == new_sig:
            other_label = SLOT_LABELS.get(other_slot, other_slot)
            return HotkeyValidationResult(
                "duplicate",
                "duplicate_slot",
                f"Já está em uso por '{other_label}'.",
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
            "Esc puro pode interferir em jogos/diálogos fora da Parada de Emergência.",
        )

    if binding.ctrl and not binding.alt and not binding.shift and vk in _COMMON_SHORTCUT_VKS:
        return HotkeyValidationResult(
            "warning",
            "common_shortcut",
            "Atalho comum do Windows; pode conflitar com outros programas.",
        )

    if not has_mods and vk in _COMMON_SINGLE_VKS:
        return HotkeyValidationResult(
            "warning",
            "common_key",
            "Tecla frequentemente usada por navegadores/Windows.",
        )

    if not has_mods and vk in _PLAIN_TYPING_VKS:
        return HotkeyValidationResult(
            "warning",
            "plain_typing_key",
            "Tecla de digitação sem modificador pode disparar enquanto você digita.",
        )

    return HotkeyValidationResult("ok", "ok", "")
