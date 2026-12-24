"""Gerenciamento da pasta dedicada de macros (.macker, .macker.json e .json legados)."""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from macker.core.app_paths import (
    RuntimeMode,
    detect_runtime_mode,
    get_app_base_dir as _app_paths_get_app_base_dir,
    get_default_macros_dir_for_mode,
    get_roaming_data_dir,
    is_dir_writable,
)
from macker.core.storage import load_macro, save_macro
from macker.models import MacroDocument

MACRO_FILE_EXTENSIONS: tuple[str, ...] = (".macker", ".macker.json")

_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_DOS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_MAX_MACRO_FILENAME_LEN = 120
_DEFAULT_MACROS_DIR_CACHE: tuple[tuple[RuntimeMode, Path, Path], Path] | None = None


@dataclass(frozen=True, slots=True)
class LibraryMacroEntry:
    """Entrada resumida de uma macro disponível na pasta macros/."""

    name: str
    path: Path


def get_app_base_dir() -> Path:
    """Retorna o diretório base do executável empacotado ou a raiz do projeto em dev."""
    return _app_paths_get_app_base_dir()


def get_legacy_macros_dir() -> Path:
    """Diretório de macros em %APPDATA%\\Macker\\macros (modo instalado e fallback)."""
    return get_roaming_data_dir() / "macros"


def _is_dir_writable(folder: Path) -> bool:
    return is_dir_writable(folder)


def clear_default_macros_dir_cache() -> None:
    """Limpa o cache de resolução do diretório padrão de macros."""
    global _DEFAULT_MACROS_DIR_CACHE
    _DEFAULT_MACROS_DIR_CACHE = None


def get_default_macros_dir() -> Path:
    """Resolve a pasta padrão de macros conforme o modo (Instalado/Portátil/Dev)."""
    global _DEFAULT_MACROS_DIR_CACHE
    base = get_app_base_dir()
    legacy = get_legacy_macros_dir()
    mode = detect_runtime_mode(base)
    cache_key = (mode, base / "macros", legacy)
    if _DEFAULT_MACROS_DIR_CACHE is not None and _DEFAULT_MACROS_DIR_CACHE[0] == cache_key:
        return _DEFAULT_MACROS_DIR_CACHE[1]

    resolved = get_default_macros_dir_for_mode(
        base_dir=base,
        legacy_dir=legacy,
        writability_checker=_is_dir_writable,
    )
    _DEFAULT_MACROS_DIR_CACHE = (cache_key, resolved)
    return resolved


def ensure_macros_dir(directory: str | Path | None = None) -> Path:
    """Garante que a pasta macros/ exista e retorna o caminho resolvido."""
    folder = Path(directory) if directory is not None else get_default_macros_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def is_supported_macro_file(path: Path) -> bool:
    """Indica se o nome de arquivo usa uma extensão de macro reconhecida."""
    lname = path.name.lower()
    if lname == "config.json" or lname.startswith("."):
        return False
    return lname.endswith(".macker") or lname.endswith(".macker.json") or lname.endswith(".json")


def _extension_for_existing_path(path: Path) -> str:
    return ".macker" if path.name.lower().endswith(".macker") else ".macker.json"


def _normalize_extension(extension: str | None, *, default: str = ".macker.json") -> str:
    if not extension:
        return default
    ext = extension.strip().lower()
    if not ext.startswith("."):
        ext = f".{ext}"
    return ".macker" if ext == ".macker" else ".macker.json"


def _is_valid_legacy_json_macro(path: Path) -> bool:
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return False
    return isinstance(raw, dict) and (
        "keyboard_actions" in raw or "mouse_events" in raw
    )


def _display_name_from_path(path: Path) -> str:
    fname = path.name
    lname = fname.lower()
    if lname.endswith(".macker.json"):
        return fname[: -len(".macker.json")]
    if lname.endswith(".macker"):
        return fname[: -len(".macker")]
    if lname.endswith(".json"):
        return path.stem
    return path.stem


def migrate_legacy_macros(
    *,
    target_dir: str | Path | None = None,
    legacy_dir: str | Path | None = None,
) -> list[Path]:
    """Copia macros legadas (.macker, .macker.json e .json válidas) sem sobrescrever."""
    dest = ensure_macros_dir(target_dir)
    src = Path(legacy_dir) if legacy_dir is not None else get_legacy_macros_dir()
    try:
        if not src.exists():
            return []
        try:
            if src.resolve() == dest.resolve():
                return []
        except OSError:
            pass
        entries = sorted(src.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []

    migrated: list[Path] = []
    for file_path in entries:
        if not file_path.is_file():
            continue
        if not is_supported_macro_file(file_path):
            continue
        lname = file_path.name.lower()
        if lname.endswith(".json") and not lname.endswith(".macker.json"):
            if not _is_valid_legacy_json_macro(file_path):
                continue

        target_file = dest / file_path.name
        if target_file.exists():
            continue
        shutil.copy2(file_path, target_file)
        migrated.append(target_file)

    return migrated


def sanitize_macro_filename(name: str) -> str:
    cleaned = _INVALID_CHARS_RE.sub("_", (name or "").strip()).strip("._ ")
    if len(cleaned) > _MAX_MACRO_FILENAME_LEN:
        cleaned = cleaned[:_MAX_MACRO_FILENAME_LEN].rstrip("._ ")
    if not cleaned:
        return "Nova_Macro"
    radical = cleaned.split(".", 1)[0].upper()
    if radical in _DOS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
        if len(cleaned) > _MAX_MACRO_FILENAME_LEN:
            cleaned = cleaned[:_MAX_MACRO_FILENAME_LEN].rstrip("._ ")
    return cleaned or "Nova_Macro"


def list_library_macros(
    directory: str | Path | None = None,
) -> list[LibraryMacroEntry]:
    """Lista todas as macros (.macker, .macker.json e .json válidas) da pasta macros/."""
    folder = Path(directory) if directory is not None else get_default_macros_dir()
    if not folder.exists():
        return []

    native_entries: list[tuple[str, Path]] = []
    macker_json_entries: list[tuple[str, Path]] = []
    legacy_entries: list[tuple[str, Path]] = []
    native_names_lower: set[str] = set()
    all_primary_lower: set[str] = set()

    for file_path in folder.iterdir():
        if not file_path.is_file() or not is_supported_macro_file(file_path):
            continue
        lname = file_path.name.lower()
        if lname.endswith(".macker"):
            display = file_path.name[: -len(".macker")]
            native_entries.append((display, file_path))
            native_names_lower.add(display.lower())
            all_primary_lower.add(display.lower())
        elif lname.endswith(".macker.json"):
            display = file_path.name[: -len(".macker.json")]
            macker_json_entries.append((display, file_path))
            all_primary_lower.add(display.lower())
        elif lname.endswith(".json"):
            if not _is_valid_legacy_json_macro(file_path):
                continue
            display = file_path.stem
            legacy_entries.append((display, file_path))

    entries: list[LibraryMacroEntry] = [
        LibraryMacroEntry(name=display, path=path) for display, path in native_entries
    ]
    for display, path in macker_json_entries:
        label = (
            f"{display} (macker.json)"
            if display.lower() in native_names_lower
            else display
        )
        entries.append(LibraryMacroEntry(name=label, path=path))
    for display, path in legacy_entries:
        label = f"{display} (json)" if display.lower() in all_primary_lower else display
        entries.append(LibraryMacroEntry(name=label, path=path))

    entries.sort(key=lambda item: item.name.lower())
    return entries


def save_macro_to_library(
    document: MacroDocument,
    *,
    name: str | None = None,
    directory: str | Path | None = None,
    extension: str = ".macker.json",
) -> Path:
    """Salva uma macro na pasta macros/ com escrita atômica usando o nome da macro."""
    folder = ensure_macros_dir(directory)
    if name is not None and name.strip():
        document.name = name.strip()
    target_name = sanitize_macro_filename(name or document.name)
    ext = _normalize_extension(extension, default=".macker.json")
    target_path = folder / f"{target_name}{ext}"
    return save_macro(document, target_path)


def rename_library_macro(
    path: str | Path,
    new_name: str,
    *,
    directory: str | Path | None = None,
    extension: str | None = None,
) -> Path:
    """Renomeia o arquivo e o nome interno preservando a extensão (.macker / .macker.json)."""
    old_path = Path(path)
    if not old_path.exists() or not old_path.is_file():
        raise FileNotFoundError(f"Macro não encontrada: {old_path}")

    cleaned_label = (new_name or "").strip()
    if not cleaned_label:
        raise ValueError("Informe um nome válido para a macro.")

    doc = load_macro(old_path)
    doc.name = cleaned_label

    folder = ensure_macros_dir(directory) if directory is not None else old_path.parent
    ext = _normalize_extension(extension, default=_extension_for_existing_path(old_path))
    new_path = folder / f"{sanitize_macro_filename(cleaned_label)}{ext}"

    same_file = old_path.resolve() == new_path.resolve()
    if not same_file and new_path.exists():
        raise FileExistsError(f"Já existe uma macro chamada '{cleaned_label}'.")

    saved = save_macro(doc, new_path)
    if not same_file and old_path.exists():
        old_path.unlink()
    return saved


def load_macro_from_library(path: str | Path) -> MacroDocument:
    return load_macro(path)


def delete_library_macro(path: str | Path) -> bool:
    target = Path(path)
    if target.exists() and target.is_file():
        target.unlink()
        return True
    return False


def duplicate_library_macro(
    path: str | Path,
    *,
    directory: str | Path | None = None,
) -> Path:
    """Cria uma cópia imediata da macro na pasta macros/ preservando a extensão."""
    src_path = Path(path)
    if not src_path.exists() or not src_path.is_file():
        raise FileNotFoundError(f"Macro não encontrada: {src_path}")

    doc = load_macro(src_path)
    folder = ensure_macros_dir(directory) if directory is not None else src_path.parent

    base_name = _display_name_from_path(src_path).strip() or (doc.name or "").strip() or "Macro"
    ext = _extension_for_existing_path(src_path)

    idx = 1
    while True:
        candidate = f"{base_name} (Cópia)" if idx == 1 else f"{base_name} (Cópia {idx})"
        target_path = folder / f"{sanitize_macro_filename(candidate)}{ext}"
        if not target_path.exists():
            break
        idx += 1

    doc.name = candidate
    return save_macro(doc, target_path)
