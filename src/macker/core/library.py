"""Gerenciamento da pasta dedicada macros/ nos arquivos do app + migração legada."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from macker.core.storage import load_macro, save_macro
from macker.models import MacroDocument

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
_DEFAULT_MACROS_DIR_CACHE: tuple[Path, Path] | None = None


@dataclass(frozen=True, slots=True)
class LibraryMacroEntry:
    """Entrada resumida de uma macro disponível na pasta macros/."""

    name: str
    path: Path


def get_app_base_dir() -> Path:
    """Retorna o diretório base do executável empacotado ou a raiz do projeto em dev."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3]


def get_legacy_macros_dir() -> Path:
    """Diretório legado (%APPDATA%\\Macker\\macros) usado até a v2.1 e como fallback."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Macker" / "macros"
    return Path.home() / ".macker" / "macros"


def _is_dir_writable(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f".macker_write_probe_{os.getpid()}_{uuid4().hex[:8]}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def clear_default_macros_dir_cache() -> None:
    """Limpa o cache de resolução do diretório padrão de macros."""
    global _DEFAULT_MACROS_DIR_CACHE
    _DEFAULT_MACROS_DIR_CACHE = None


def get_default_macros_dir() -> Path:
    """Retorna <app_dir>/macros (com cache e fallback para %APPDATA%\\Macker\\macros)."""
    global _DEFAULT_MACROS_DIR_CACHE
    primary = get_app_base_dir() / "macros"
    if _DEFAULT_MACROS_DIR_CACHE is not None and _DEFAULT_MACROS_DIR_CACHE[0] == primary:
        return _DEFAULT_MACROS_DIR_CACHE[1]

    resolved = primary if _is_dir_writable(primary) else get_legacy_macros_dir()
    _DEFAULT_MACROS_DIR_CACHE = (primary, resolved)
    return resolved


def ensure_macros_dir(directory: str | Path | None = None) -> Path:
    """Garante que a pasta macros/ exista e retorna o caminho resolvido."""
    folder = Path(directory) if directory is not None else get_default_macros_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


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
    if fname.lower().endswith(".macker.json"):
        return fname[: -len(".macker.json")]
    if fname.lower().endswith(".json"):
        return path.stem
    return path.stem


def migrate_legacy_macros(
    *,
    target_dir: str | Path | None = None,
    legacy_dir: str | Path | None = None,
) -> list[Path]:
    """Copia macros legadas (.macker.json / .json válidas) para macros/ sem sobrescrever."""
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
        lname = file_path.name.lower()
        if lname == "config.json" or lname.startswith("."):
            continue
        if lname.endswith(".macker.json"):
            pass
        elif lname.endswith(".json"):
            if not _is_valid_legacy_json_macro(file_path):
                continue
        else:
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
    """Lista todas as macros (.macker.json / .json válidas) salvas na pasta macros/."""
    folder = Path(directory) if directory is not None else get_default_macros_dir()
    if not folder.exists():
        return []

    macker_entries: list[tuple[str, Path]] = []
    legacy_entries: list[tuple[str, Path]] = []
    macker_names_lower: set[str] = set()

    for file_path in folder.iterdir():
        if not file_path.is_file():
            continue
        lname = file_path.name.lower()
        if lname == "config.json" or lname.startswith("."):
            continue
        if lname.endswith(".macker.json"):
            display = file_path.name[: -len(".macker.json")]
            macker_entries.append((display, file_path))
            macker_names_lower.add(display.lower())
        elif lname.endswith(".json"):
            if not _is_valid_legacy_json_macro(file_path):
                continue
            display = file_path.stem
            legacy_entries.append((display, file_path))

    entries: list[LibraryMacroEntry] = [
        LibraryMacroEntry(name=display, path=path) for display, path in macker_entries
    ]
    for display, path in legacy_entries:
        label = f"{display} (json)" if display.lower() in macker_names_lower else display
        entries.append(LibraryMacroEntry(name=label, path=path))

    entries.sort(key=lambda item: item.name.lower())
    return entries


def save_macro_to_library(
    document: MacroDocument,
    *,
    name: str | None = None,
    directory: str | Path | None = None,
) -> Path:
    """Salva uma macro na pasta macros/ com escrita atômica usando o nome da macro."""
    folder = ensure_macros_dir(directory)
    if name is not None and name.strip():
        document.name = name.strip()
    target_name = sanitize_macro_filename(name or document.name)
    target_path = folder / f"{target_name}.macker.json"
    return save_macro(document, target_path)


def rename_library_macro(
    path: str | Path,
    new_name: str,
    *,
    directory: str | Path | None = None,
) -> Path:
    """Renomeia o arquivo e o nome interno de uma macro salva na pasta macros/."""
    old_path = Path(path)
    if not old_path.exists() or not old_path.is_file():
        raise FileNotFoundError(f"Macro não encontrada: {old_path}")

    cleaned_label = (new_name or "").strip()
    if not cleaned_label:
        raise ValueError("Informe um nome válido para a macro.")

    doc = load_macro(old_path)
    doc.name = cleaned_label

    folder = ensure_macros_dir(directory) if directory is not None else old_path.parent
    new_path = folder / f"{sanitize_macro_filename(cleaned_label)}.macker.json"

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
    """Cria uma cópia imediata da macro na pasta macros/ sem sobrescrever a original."""
    src_path = Path(path)
    if not src_path.exists() or not src_path.is_file():
        raise FileNotFoundError(f"Macro não encontrada: {src_path}")

    doc = load_macro(src_path)
    folder = ensure_macros_dir(directory) if directory is not None else src_path.parent

    base_name = _display_name_from_path(src_path).strip() or (doc.name or "").strip() or "Macro"

    idx = 1
    while True:
        candidate = f"{base_name} (Cópia)" if idx == 1 else f"{base_name} (Cópia {idx})"
        target_path = folder / f"{sanitize_macro_filename(candidate)}.macker.json"
        if not target_path.exists():
            break
        idx += 1

    doc.name = candidate
    return save_macro(doc, target_path)
