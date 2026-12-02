"""Biblioteca rápida de macros salvas em %APPDATA%\\Macker\\macros."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from macker.core.storage import load_macro, save_macro
from macker.models import MacroDocument

_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


@dataclass(frozen=True, slots=True)
class LibraryMacroEntry:
    """Entrada resumida de uma macro disponível na biblioteca rápida."""

    name: str
    path: Path


def get_default_macros_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Macker" / "macros"
    return Path.home() / ".macker" / "macros"


def sanitize_macro_filename(name: str) -> str:
    cleaned = _INVALID_CHARS_RE.sub("_", (name or "").strip()).strip("._ ")
    return cleaned or "Nova_Macro"


def list_library_macros(
    directory: str | Path | None = None,
) -> list[LibraryMacroEntry]:
    """Lista todas as macros (.macker.json / .json) salvas na biblioteca."""
    folder = Path(directory) if directory is not None else get_default_macros_dir()
    if not folder.exists():
        return []

    entries: list[LibraryMacroEntry] = []
    for file_path in folder.iterdir():
        if not file_path.is_file():
            continue
        lname = file_path.name.lower()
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
    """Salva uma macro na biblioteca rápida com escrita atômica."""
    folder = Path(directory) if directory is not None else get_default_macros_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target_name = sanitize_macro_filename(name or document.name)
    target_path = folder / f"{target_name}.macker.json"
    return save_macro(document, target_path)


def load_macro_from_library(path: str | Path) -> MacroDocument:
    return load_macro(path)


def delete_library_macro(path: str | Path) -> bool:
    target = Path(path)
    if target.exists() and target.is_file():
        target.unlink()
        return True
    return False
