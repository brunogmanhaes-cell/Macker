"""Mapa puro de Virtual Key codes do Windows (sem dependências Win32/ctypes)."""

from __future__ import annotations

VK_NAMES: dict[int, str] = {
    0x05: "Mouse X1",
    0x06: "Mouse X2",
    0x08: "Backspace",
    0x09: "Tab",
    0x0D: "Enter",
    0x10: "Shift",
    0x11: "Ctrl",
    0x12: "Alt",
    0x13: "Pause",
    0x14: "CapsLock",
    0x1B: "Esc",
    0x20: "Space",
    0x21: "PageUp",
    0x22: "PageDown",
    0x23: "End",
    0x24: "Home",
    0x25: "Left",
    0x26: "Up",
    0x27: "Right",
    0x28: "Down",
    0x2C: "PrintScreen",
    0x2D: "Insert",
    0x2E: "Delete",
    0x5B: "LWin",
    0x5C: "RWin",
    0x5D: "Apps",
    0x6A: "Num*",
    0x6B: "Num+",
    0x6D: "Num-",
    0x6E: "Num.",
    0x6F: "Num/",
    0x90: "NumLock",
    0x91: "ScrollLock",
    0xA0: "LShift",
    0xA1: "RShift",
    0xA2: "LCtrl",
    0xA3: "RCtrl",
    0xA4: "LAlt",
    0xA5: "RAlt",
    0xBA: ";",
    0xBB: "=",
    0xBC: ",",
    0xBD: "-",
    0xBE: ".",
    0xBF: "/",
    0xC0: "`",
    0xDB: "[",
    0xDC: "\\",
    0xDD: "]",
    0xDE: "'",
}

for _digit in range(10):
    VK_NAMES[0x30 + _digit] = str(_digit)
    VK_NAMES[0x60 + _digit] = f"Num{_digit}"

for _letter in range(26):
    VK_NAMES[0x41 + _letter] = chr(ord("A") + _letter)

for _fn in range(1, 25):
    VK_NAMES[0x6F + _fn] = f"F{_fn}"

CTRL_VKS: frozenset[int] = frozenset({0x11, 0xA2, 0xA3})
SHIFT_VKS: frozenset[int] = frozenset({0x10, 0xA0, 0xA1})
ALT_VKS: frozenset[int] = frozenset({0x12, 0xA4, 0xA5})
MODIFIER_VKS: frozenset[int] = CTRL_VKS | SHIFT_VKS | ALT_VKS
MOUSE_TRIGGER_VKS: frozenset[int] = frozenset({0x05, 0x06})


def get_static_key_name(vk_code: int, extended: bool = False) -> str | None:
    """Retorna nome legível estático de um VK code sem consultar DLLs Win32."""
    vk = int(vk_code)
    if vk == 0x0D and extended:
        return "NumEnter"
    return VK_NAMES.get(vk)


def format_static_key_name(vk_code: int, extended: bool = False) -> str:
    """Retorna nome legível estático ou fallback hexadecimal `VK_0x..`."""
    vk = int(vk_code)
    return get_static_key_name(vk, extended=extended) or f"VK_{vk:#04x}"


def format_trigger_name(
    trigger_kind: str,
    vk_code: int,
    *,
    extended: bool = False,
) -> str:
    """Retorna nome legível para qualquer gatilho suportado (tecla, mouse X ou scroll)."""
    if trigger_kind == "wheel_up":
        return "Wheel Up"
    if trigger_kind == "wheel_down":
        return "Wheel Down"
    return format_static_key_name(vk_code, extended=extended)
