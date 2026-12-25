"""Modelo puro de temas personalizados e motor de contraste WCAG 2.1 (sem PySide6)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CUSTOM_THEME_PREFIX = "custom:"
MAX_CUSTOM_THEME_FILE_BYTES = 65_536
MAX_CUSTOM_THEME_NAME_LEN = 48
MAX_CUSTOM_THEME_SLUG_LEN = 48
WCAG_AA_NORMAL_TEXT = 4.5
WCAG_LINEAR_THRESHOLD = 0.04045
DARK_LUMINANCE_THRESHOLD = 0.179

BUILTIN_THEME_IDS: frozenset[str] = frozenset(
    {
        "dark",
        "light",
        "midnight",
        "amethyst",
        "emerald",
        "rose",
        "obsidian_amber",
        "nord",
    }
)

REQUIRED_THEME_TOKEN_KEYS: frozenset[str] = frozenset(
    {
        "bg_app",
        "bg_rail",
        "bg_surface",
        "bg_elevated",
        "bg_input",
        "bg_hover",
        "bg_pressed",
        "border",
        "border_strong",
        "text",
        "text_muted",
        "text_disabled",
        "accent",
        "accent_hover",
        "accent_soft",
        "accent_fg",
        "danger",
        "danger_hover",
        "success",
        "success_hover",
        "warning",
        "warning_hover",
        "table_alt",
        "table_sel",
        "bar_kb",
        "bar_live",
        "bar_mouse",
        "scrollbar",
        "scrollbar_hover",
    }
)

_DOS_RESERVED_NAMES: frozenset[str] = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

_CUSTOM_ID_RE = re.compile(r"\Acustom:[a-z0-9][a-z0-9_-]{0,47}\Z")
_HEX_COLOR_RE = re.compile(r"\A#[0-9A-Fa-f]{6}\Z")
_SLUG_NON_ALNUM_RE = re.compile(r"[^a-z0-9_-]+")
_MULTI_DASH_RE = re.compile(r"-{2,}")


def is_valid_custom_theme_id(theme_id: object) -> bool:
    """Valida se ``theme_id`` segue ``custom:<slug>`` sem colisões ou nomes reservados DOS."""
    if not isinstance(theme_id, str):
        return False
    if theme_id in BUILTIN_THEME_IDS:
        return False
    if not _CUSTOM_ID_RE.fullmatch(theme_id):
        return False
    slug = theme_id[len(CUSTOM_THEME_PREFIX) :]
    if slug.upper() in _DOS_RESERVED_NAMES:
        return False
    if slug in BUILTIN_THEME_IDS:
        return False
    return True


def slugify_custom_theme_id(name: str, existing_ids: Iterable[str] = ()) -> str:
    """Gera um ID ``custom:<slug>`` único, válido e seguro para filesystem."""
    cleaned = str(name or "").strip()
    normalized = unicodedata.normalize("NFKD", cleaned)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    raw_slug = _SLUG_NON_ALNUM_RE.sub("-", ascii_text)
    raw_slug = _MULTI_DASH_RE.sub("-", raw_slug).strip("-_")

    if not raw_slug or not raw_slug[0].isalnum():
        stripped = raw_slug.lstrip("-_")
        if stripped:
            raw_slug = stripped
        elif cleaned:
            digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:6]
            raw_slug = f"tema-{digest}"
        else:
            raw_slug = "tema"

    base = raw_slug[:MAX_CUSTOM_THEME_SLUG_LEN].rstrip("-_")
    if not base:
        base = "tema"

    if base.upper() in _DOS_RESERVED_NAMES or base in BUILTIN_THEME_IDS:
        suffix = "-theme"
        base = f"{base[: MAX_CUSTOM_THEME_SLUG_LEN - len(suffix)].rstrip('-_')}{suffix}"

    existing = {str(item) for item in existing_ids}
    candidate = f"{CUSTOM_THEME_PREFIX}{base}"
    if candidate not in existing and is_valid_custom_theme_id(candidate):
        return candidate

    counter = 2
    while True:
        suffix = f"-{counter}"
        trimmed = base[: MAX_CUSTOM_THEME_SLUG_LEN - len(suffix)].rstrip("-_") or "t"
        candidate = f"{CUSTOM_THEME_PREFIX}{trimmed}{suffix}"
        if candidate not in existing and is_valid_custom_theme_id(candidate):
            return candidate
        counter += 1


def validate_hex_color(value: object) -> str:
    """Valida cor hexadecimal estrita ``#RRGGBB`` e retorna em maiúsculas."""
    if not isinstance(value, str):
        raise ValueError(f"Cor inválida (esperada string #RRGGBB): {type(value).__name__}")
    if not _HEX_COLOR_RE.fullmatch(value):
        raise ValueError(f"Cor hexadecimal inválida (use #RRGGBB): {value!r}")
    return value.upper()


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    clean = validate_hex_color(hex_color)
    return int(clean[1:3], 16), int(clean[3:5], 16), int(clean[5:7], 16)


def _mix_hex(color_a: str, color_b: str, weight_b: float) -> str:
    t = max(0.0, min(1.0, weight_b))
    r1, g1, b1 = _hex_to_rgb(color_a)
    r2, g2, b2 = _hex_to_rgb(color_b)
    r = round(r1 + (r2 - r1) * t)
    g = round(g1 + (g2 - g1) * t)
    b = round(b1 + (b2 - b1) * t)
    return f"#{max(0, min(255, r)):02X}{max(0, min(255, g)):02X}{max(0, min(255, b)):02X}"


def relative_luminance(hex_color: str) -> float:
    """Calcula a luminância relativa WCAG 2.1 (limiar linear ``0.04045``)."""
    r8, g8, b8 = _hex_to_rgb(hex_color)

    def _linearize(channel: int) -> float:
        c = channel / 255.0
        if c <= WCAG_LINEAR_THRESHOLD:
            return c / 12.92
        return float(((c + 0.055) / 1.055) ** 2.4)

    return 0.2126 * _linearize(r8) + 0.7152 * _linearize(g8) + 0.0722 * _linearize(b8)


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Calcula a razão de contraste WCAG 2.1 entre duas cores ``#RRGGBB``."""
    lum_fg = relative_luminance(fg_hex)
    lum_bg = relative_luminance(bg_hex)
    lighter = max(lum_fg, lum_bg)
    darker = min(lum_fg, lum_bg)
    return (lighter + 0.05) / (darker + 0.05)


def pick_accessible_accent_fg(accent_hex: str) -> str:
    """Escolhe ``#FFFFFF`` ou ``#111113`` conforme maior contraste WCAG 2.1 contra ``accent_hex``."""
    clean = validate_hex_color(accent_hex)
    ratio_white = contrast_ratio("#FFFFFF", clean)
    ratio_dark = contrast_ratio("#111113", clean)
    return "#FFFFFF" if ratio_white >= ratio_dark else "#111113"


def infer_is_dark(bg_app_hex: str) -> bool:
    """Determina se a paleta é escura a partir da luminância de ``bg_app`` (< ``0.179``)."""
    return relative_luminance(bg_app_hex) < DARK_LUMINANCE_THRESHOLD


def check_theme_contrast(tokens: Mapping[str, str]) -> list[str]:
    """Verifica os pares essenciais de contraste (>= 4.5:1) e retorna avisos encontrados."""
    pairs = (
        ("text", "bg_surface"),
        ("text", "bg_app"),
        ("accent_fg", "accent"),
    )
    warnings: list[str] = []
    for fg_key, bg_key in pairs:
        if fg_key not in tokens or bg_key not in tokens:
            warnings.append(f"Token ausente para checagem de contraste: {fg_key}/{bg_key}")
            continue
        ratio = contrast_ratio(tokens[fg_key], tokens[bg_key])
        if ratio < WCAG_AA_NORMAL_TEXT:
            warnings.append(
                f"Contraste baixo em {fg_key}/{bg_key}: {ratio:.2f}:1 (mínimo 4.5:1)"
            )
    return warnings


def _validate_tokens_dict(
    tokens: object,
    *,
    fallback_tokens: Mapping[str, str] | None = None,
    auto_accent_fg_if_missing: bool = False,
) -> dict[str, str]:
    if not isinstance(tokens, Mapping):
        raise ValueError("tokens deve ser um dicionário de chaves de cor.")

    extra_keys = sorted(set(tokens.keys()) - REQUIRED_THEME_TOKEN_KEYS)
    if extra_keys:
        raise ValueError(f"Chaves de token desconhecidas: {', '.join(str(k) for k in extra_keys)}")

    merged: dict[str, str] = {}
    missing_keys: list[str] = []
    for key in sorted(REQUIRED_THEME_TOKEN_KEYS):
        if key in tokens:
            merged[key] = validate_hex_color(tokens[key])
        elif fallback_tokens is not None and key in fallback_tokens:
            if key == "accent_fg" and auto_accent_fg_if_missing and "accent" in tokens:
                merged[key] = pick_accessible_accent_fg(str(tokens["accent"]))
            else:
                merged[key] = validate_hex_color(fallback_tokens[key])
        else:
            missing_keys.append(key)

    if missing_keys:
        raise ValueError(f"Tokens obrigatórios ausentes: {', '.join(missing_keys)}")
    return merged


def _validate_theme_name(name: object) -> str:
    if not isinstance(name, str):
        raise ValueError("Nome do tema deve ser uma string.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise ValueError("Nome do tema contém caracteres de controle inválidos.")
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("Nome do tema não pode ser vazio.")
    if len(cleaned) > MAX_CUSTOM_THEME_NAME_LEN:
        raise ValueError(
            f"Nome do tema excede o limite de {MAX_CUSTOM_THEME_NAME_LEN} caracteres."
        )
    return cleaned


def derive_secondary_tokens(
    base_tokens: Mapping[str, str],
    overrides: Mapping[str, str],
) -> dict[str, str]:
    """Deriva com segurança os tokens secundários a partir de ``base_tokens`` e ``overrides``."""
    base_clean = _validate_tokens_dict(base_tokens)
    extra_keys = sorted(set(overrides.keys()) - REQUIRED_THEME_TOKEN_KEYS)
    if extra_keys:
        raise ValueError(f"Chaves de override desconhecidas: {', '.join(str(k) for k in extra_keys)}")

    result = dict(base_clean)
    overridden: set[str] = set()
    for key, value in overrides.items():
        result[key] = validate_hex_color(value)
        overridden.add(key)

    dark = infer_is_dark(result["bg_app"])
    lift_target = "#FFFFFF" if dark else "#000000"

    if "bg_hover" not in overridden and overridden & {"bg_elevated", "bg_surface"}:
        result["bg_hover"] = _mix_hex(result["bg_elevated"], lift_target, 0.08)
    if "bg_pressed" not in overridden and overridden & {"bg_elevated", "bg_surface"}:
        result["bg_pressed"] = _mix_hex(result["bg_elevated"], lift_target, 0.14)
    if "border_strong" not in overridden and "border" in overridden:
        result["border_strong"] = _mix_hex(result["border"], lift_target, 0.16)
    if "text_disabled" not in overridden and overridden & {"text_muted", "bg_surface"}:
        result["text_disabled"] = _mix_hex(result["text_muted"], result["bg_surface"], 0.45)
    if "accent_hover" not in overridden and "accent" in overridden:
        result["accent_hover"] = _mix_hex(result["accent"], "#000000", 0.18)
    if "accent_soft" not in overridden and overridden & {"accent", "bg_surface"}:
        result["accent_soft"] = _mix_hex(
            result["bg_surface"], result["accent"], 0.20 if dark else 0.16
        )
    if "accent_fg" not in overridden and "accent" in overridden:
        result["accent_fg"] = pick_accessible_accent_fg(result["accent"])
    if "danger_hover" not in overridden and "danger" in overridden:
        result["danger_hover"] = _mix_hex(result["danger"], "#000000", 0.18)
    if "success_hover" not in overridden and "success" in overridden:
        result["success_hover"] = _mix_hex(result["success"], "#000000", 0.18)
    if "warning_hover" not in overridden and "warning" in overridden:
        result["warning_hover"] = _mix_hex(result["warning"], "#000000", 0.18)
    if "table_alt" not in overridden and overridden & {"bg_app", "bg_surface"}:
        result["table_alt"] = _mix_hex(result["bg_app"], result["bg_surface"], 0.50)
    if "table_sel" not in overridden and overridden & {"accent", "bg_surface"}:
        result["table_sel"] = _mix_hex(
            result["bg_surface"], result["accent"], 0.26 if dark else 0.18
        )
    if "scrollbar" not in overridden and overridden & {"border", "bg_surface"}:
        result["scrollbar"] = _mix_hex(result["border"], lift_target, 0.08)
    if "scrollbar_hover" not in overridden and overridden & {"border", "bg_surface"}:
        result["scrollbar_hover"] = _mix_hex(result["border"], lift_target, 0.22)

    return _validate_tokens_dict(result)


@dataclass
class CustomThemeSpec:
    """Especificação validada de um tema personalizado."""

    id: str
    name: str
    is_dark: bool
    tokens: dict[str, str]

    def __post_init__(self) -> None:
        if not is_valid_custom_theme_id(self.id):
            raise ValueError(f"ID de tema personalizado inválido: {self.id!r}")
        self.name = _validate_theme_name(self.name)
        if not isinstance(self.is_dark, bool):
            raise ValueError("is_dark deve ser um booleano.")
        self.tokens = _validate_tokens_dict(self.tokens)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "id": self.id,
            "name": self.name,
            "is_dark": self.is_dark,
            "tokens": {key: self.tokens[key] for key in sorted(REQUIRED_THEME_TOKEN_KEYS)},
        }

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        *,
        fallback_tokens: Mapping[str, str] | None = None,
    ) -> CustomThemeSpec:
        if not isinstance(data, Mapping):
            raise ValueError("Dados do tema devem ser um objeto JSON.")

        raw_id = data.get("id")
        if not is_valid_custom_theme_id(raw_id):
            raise ValueError(f"ID de tema personalizado inválido: {raw_id!r}")

        name = _validate_theme_name(data.get("name"))
        raw_tokens = data.get("tokens")
        tokens = _validate_tokens_dict(
            raw_tokens,
            fallback_tokens=fallback_tokens,
            auto_accent_fg_if_missing=fallback_tokens is not None,
        )

        raw_is_dark = data.get("is_dark")
        if raw_is_dark is None:
            is_dark = infer_is_dark(tokens["bg_app"])
        elif isinstance(raw_is_dark, bool):
            is_dark = raw_is_dark
        else:
            raise ValueError("is_dark deve ser booleano.")

        return cls(id=str(raw_id), name=name, is_dark=is_dark, tokens=tokens)


def export_theme_json(spec: CustomThemeSpec, path: Path) -> Path:
    """Exporta um tema personalizado de forma atômica (``.tmp`` + ``fsync`` + ``os.replace``)."""
    target = Path(path)
    payload_bytes = (
        json.dumps(spec.to_dict(), indent=2, ensure_ascii=False) + "\n"
    ).encode("utf-8")
    if len(payload_bytes) > MAX_CUSTOM_THEME_FILE_BYTES:
        raise ValueError(
            f"Arquivo de tema excede o limite de {MAX_CUSTOM_THEME_FILE_BYTES} bytes."
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
    try:
        with open(tmp_path, "wb") as handle:
            handle.write(payload_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
    return target


def import_theme_json(path: Path, *, base_tokens: Mapping[str, str]) -> CustomThemeSpec:
    """Importa e valida estritamente um tema personalizado de arquivo JSON (<= 64 KB)."""
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"Arquivo de tema não encontrado: {target}")
    if not target.is_file():
        raise ValueError(f"Caminho não é um arquivo regular: {target}")

    stat_size = target.stat().st_size
    if stat_size > MAX_CUSTOM_THEME_FILE_BYTES:
        raise ValueError(
            f"Arquivo de tema excede o limite de {MAX_CUSTOM_THEME_FILE_BYTES} bytes."
        )

    with open(target, "rb") as handle:
        raw = handle.read(MAX_CUSTOM_THEME_FILE_BYTES + 1)
    if len(raw) > MAX_CUSTOM_THEME_FILE_BYTES:
        raise ValueError(
            f"Arquivo de tema excede o limite de {MAX_CUSTOM_THEME_FILE_BYTES} bytes."
        )

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Arquivo de tema não está em UTF-8 válido.") from exc

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON de tema inválido: {exc.msg}") from exc

    if not isinstance(parsed, dict):
        raise ValueError("Raiz do arquivo JSON de tema deve ser um objeto.")

    allowed_top_keys = {"schema_version", "id", "name", "is_dark", "tokens"}
    extra_top = sorted(set(parsed.keys()) - allowed_top_keys)
    if extra_top:
        raise ValueError(f"Campos inesperados no tema JSON: {', '.join(extra_top)}")

    return CustomThemeSpec.from_dict(parsed, fallback_tokens=base_tokens)


__all__ = [
    "BUILTIN_THEME_IDS",
    "CUSTOM_THEME_PREFIX",
    "CustomThemeSpec",
    "DARK_LUMINANCE_THRESHOLD",
    "MAX_CUSTOM_THEME_FILE_BYTES",
    "MAX_CUSTOM_THEME_NAME_LEN",
    "MAX_CUSTOM_THEME_SLUG_LEN",
    "REQUIRED_THEME_TOKEN_KEYS",
    "WCAG_AA_NORMAL_TEXT",
    "WCAG_LINEAR_THRESHOLD",
    "check_theme_contrast",
    "contrast_ratio",
    "derive_secondary_tokens",
    "export_theme_json",
    "import_theme_json",
    "infer_is_dark",
    "is_valid_custom_theme_id",
    "pick_accessible_accent_fg",
    "relative_luminance",
    "slugify_custom_theme_id",
    "validate_hex_color",
]
