"""Módulo folha puro de idioma para evitar dependência circular models -> core."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

LanguageCode = Literal["pt_BR", "en_US"]

DEFAULT_LANGUAGE: LanguageCode = "pt_BR"
VALID_LANGUAGES: tuple[LanguageCode, ...] = ("pt_BR", "en_US")

_FALLBACK_PT_BR: dict[str, str] = {
    "header.target_any": "Qualquer janela",
    "header.target_none": "Nenhuma janela selecionada",
    "keypresser.prefix": "Tecla {key}",
    "clicker.summary_hold": "{prefix} • Segurar",
    "clicker.summary_clamped": "{prefix} • {ms} ms (mín.)",
    "clicker.summary_normal": "{prefix} • {ms} ms",
    "mouse.move": "Mover ({x}, {y})",
    "mouse.down": "{button} Down ({x}, {y})",
    "mouse.up": "{button} Up ({x}, {y})",
    "mouse.scroll_zero": "Scroll (0)",
    "mouse.scroll_dir": "Scroll {direction} ({delta})",
    "mouse.dir_up": "Cima",
    "mouse.dir_down": "Baixo",
    "humanize.off": "Desligada",
    "humanize.speed": "±{pct:.0f}% vel",
    "humanize.key_jitter": "±{ms} ms",
    "humanize.delay_jitter": "±{ms} ms pausa",
    "humanize.curves": "Curvas",
    "humanize.pos_jitter": "±{px} px pos",
    "humanize.action_pause": "{min_ms}–{max_ms} ms/ação",
}

_FALLBACK_EN_US: dict[str, str] = {
    "header.target_any": "Any window",
    "header.target_none": "No window selected",
    "keypresser.prefix": "Key {key}",
    "clicker.summary_hold": "{prefix} • Hold",
    "clicker.summary_clamped": "{prefix} • {ms} ms (min.)",
    "clicker.summary_normal": "{prefix} • {ms} ms",
    "mouse.move": "Move ({x}, {y})",
    "mouse.down": "{button} Down ({x}, {y})",
    "mouse.up": "{button} Up ({x}, {y})",
    "mouse.scroll_zero": "Scroll (0)",
    "mouse.scroll_dir": "Scroll {direction} ({delta})",
    "mouse.dir_up": "Up",
    "mouse.dir_down": "Down",
    "humanize.off": "Off",
    "humanize.speed": "±{pct:.0f}% speed",
    "humanize.key_jitter": "±{ms} ms",
    "humanize.delay_jitter": "±{ms} ms delay",
    "humanize.curves": "Curves",
    "humanize.pos_jitter": "±{px} px pos",
    "humanize.action_pause": "{min_ms}–{max_ms} ms/action",
}

_FALLBACK_CATALOGS: dict[LanguageCode, dict[str, str]] = {
    "pt_BR": _FALLBACK_PT_BR,
    "en_US": _FALLBACK_EN_US,
}

_translator: Callable[..., str] | None = None


def normalize_language(value: object) -> LanguageCode:
    """Normaliza código de idioma com fallback seguro para ``pt_BR``."""
    if not isinstance(value, str):
        return DEFAULT_LANGUAGE
    cleaned = value.strip().replace("-", "_")
    low = cleaned.lower()
    if low in ("en", "en_us"):
        return "en_US"
    if low in ("pt", "pt_br"):
        return "pt_BR"
    return DEFAULT_LANGUAGE


def register_translator(fn: Callable[..., str] | None) -> None:
    """Registra a função ``tr`` real da camada ``macker.core.i18n``."""
    global _translator
    _translator = fn


def translate_model_text(
    key: str,
    /,
    *,
    language: LanguageCode | None = None,
    **kwargs: object,
) -> str:
    """Traduz chaves usadas por ``macker.models`` sem importar ``macker.core``."""
    if _translator is not None:
        return _translator(key, language=language, **kwargs)
    code = DEFAULT_LANGUAGE if language is None else normalize_language(language)
    template = _FALLBACK_CATALOGS[code].get(key)
    if template is None:
        template = _FALLBACK_PT_BR.get(key, key)
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except (KeyError, ValueError, IndexError):
        return template
