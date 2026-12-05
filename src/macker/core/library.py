"""Gerenciamento da pasta dedicada macros/ nos arquivos do app + migração legada."""

from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from macker.core.storage import load_macro, save_macro
from macker.models import MacroDocument

_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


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
        probe = folder / f".macker_write_probe_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def get_default_macros_dir() -> Path:
    """Retorna <app_dir>/macros (com fallback para %APPDATA%\\Macker\\macros se somente leitura)."""
    primary = get_app_base_dir() / "macros"
    if _is_dir_writable(primary):
        return primary
    return get_legacy_macros_dir()


def ensure_macros_dir(directory: str | Path | None = None) -> Path:
    """Garante que a pasta macros/ exista e retorna o caminho resolvido."""
    folder = Path(directory) if directory is not None else get_default_macros_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def migrate_legacy_macros(
    *,
    target_dir: str | Path | None = None,
    legacy_dir: str | Path | None = None,
) -> list[Path]:
    """Copia macros legadas (.macker.json / .json) de %APPDATA%\\Macker\\macros para macros/ sem sobrescrever."""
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
        if lname == "config.json":
            continue
        if not (lname.endswith(".macker.json") or lname.endswith(".json")):
            continue
        target_file = dest / file_path.name
        if target_file.exists():
            continue
        shutil.copy2(file_path, target_file)
        migrated.append(target_file)

    return migrated


def sanitize_macro_filename(name: str) -> str:
    cleaned = _INVALID_CHARS_RE.sub("_", (name or "").strip()).strip("._ ")
    return cleaned or "Nova_Macro"


def list_library_macros(
    directory: str | Path | None = None,
) -> list[LibraryMacroEntry]:
    """Lista todas as macros (.macker.json / .json) salvas na pasta macros/."""
    folder = Path(directory) if directory is not None else get_default_macros_dir()
    if not folder.exists():
        return []

    entries: list[LibraryMacroEntry] = []
    for file_path in folder.iterdir():
        if not file_path.is_file():
            continue
        lname = file_path.name.lower()
        if lname == "config.json":
            continue
        if lname.endswith(".macker.json"):
            display = file_path.name[: -len(".macker.json")]
        elif lname.endswith(".json"):
            display = file_path.stem
        else:
            continue
        entries.append(LibraryMacroEntry(name=display, path=file_path))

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

    base_name = (doc.name or "").strip()
    if not base_name:
        fname = src_path.name
        if fname.lower().endswith(".macker.json"):
            base_name = fname[: -len(".macker.json")]
        else:
            base_name = src_path.stem

    idx = 1
    while True:
        candidate = f"{base_name} (Cópia)" if idx == 1 else f"{base_name} (Cópia {idx})"
        target_path = folder / f"{sanitize_macro_filename(candidate)}.macker.json"
        if not target_path.exists():
            break
        idx += 1

    doc.name = candidate
    return save_macro(doc, target_path)
