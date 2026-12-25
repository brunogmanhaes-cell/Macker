"""Índice leve de metadados da biblioteca (favoritos & tags) fora da pasta macros/."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from macker.core.storage import get_default_library_meta_path, write_json_atomic

logger = logging.getLogger(__name__)
LIBRARY_META_VERSION = 1


def normalize_relative_macro_key(rel_path: str | Path) -> str:
    """Normaliza chave relativa POSIX (sem leading '/', sem '..' ou caminho absoluto)."""
    raw = str(rel_path).strip().replace("\\", "/")
    if not raw:
        raise ValueError("Caminho relativo de macro vazio.")
    if raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
        raise ValueError(f"Caminho absoluto não permitido em library_meta: {rel_path!r}")
    pure = PurePosixPath(raw)
    parts: list[str] = []
    for part in pure.parts:
        if part in ("", "."):
            continue
        if part == "..":
            raise ValueError(f"Path traversal não permitido em library_meta: {rel_path!r}")
        parts.append(part)
    if not parts:
        raise ValueError(f"Caminho relativo inválido: {rel_path!r}")
    return "/".join(parts)


def clean_tags(tags: Iterable[str] | None) -> tuple[str, ...]:
    """Remove espaços, vazios e duplicatas case-insensitive preservando ordem."""
    if not tags:
        return ()
    out: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        if not isinstance(raw, str):
            continue
        tag = raw.strip()
        if not tag:
            continue
        key = tag.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(tag)
    return tuple(out)


@dataclass(frozen=True, slots=True)
class MacroMetaEntry:
    """Metadados persistidos por macro (favorito e tags)."""

    favorite: bool = False
    tags: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        return (not self.favorite) and (not self.tags)


class LibraryMetadata:
    """Mapa case-insensitive (Windows) de metadados da biblioteca de macros."""

    def __init__(self, entries: dict[str, MacroMetaEntry] | None = None) -> None:
        # map: lower_key -> (canonical_posix_key, MacroMetaEntry)
        self._entries: dict[str, tuple[str, MacroMetaEntry]] = {}
        if entries:
            for key, entry in entries.items():
                try:
                    norm = normalize_relative_macro_key(key)
                except ValueError:
                    continue
                if not entry.is_empty:
                    self._entries[norm.lower()] = (norm, entry)

    def get_entry(self, rel_key: str | Path) -> MacroMetaEntry:
        try:
            norm = normalize_relative_macro_key(rel_key)
        except ValueError:
            return MacroMetaEntry()
        found = self._entries.get(norm.lower())
        return found[1] if found is not None else MacroMetaEntry()

    def set_favorite(self, rel_key: str | Path, favorite: bool) -> None:
        norm = normalize_relative_macro_key(rel_key)
        cur = self.get_entry(norm)
        updated = MacroMetaEntry(favorite=bool(favorite), tags=cur.tags)
        if updated.is_empty:
            self._entries.pop(norm.lower(), None)
        else:
            self._entries[norm.lower()] = (norm, updated)

    def set_tags(self, rel_key: str | Path, tags: Iterable[str]) -> None:
        norm = normalize_relative_macro_key(rel_key)
        cur = self.get_entry(norm)
        cleaned = clean_tags(tags)
        updated = MacroMetaEntry(favorite=cur.favorite, tags=cleaned)
        if updated.is_empty:
            self._entries.pop(norm.lower(), None)
        else:
            self._entries[norm.lower()] = (norm, updated)

    def rename_key(self, old_rel_key: str | Path, new_rel_key: str | Path) -> bool:
        old_norm = normalize_relative_macro_key(old_rel_key)
        new_norm = normalize_relative_macro_key(new_rel_key)
        found = self._entries.pop(old_norm.lower(), None)
        if found is None:
            return False
        self._entries[new_norm.lower()] = (new_norm, found[1])
        return True

    def remove_key(self, rel_key: str | Path) -> bool:
        try:
            norm = normalize_relative_macro_key(rel_key)
        except ValueError:
            return False
        return self._entries.pop(norm.lower(), None) is not None

    def prune_orphans(self, existing_rel_keys: Iterable[str | Path]) -> int:
        valid_lower: set[str] = set()
        for k in existing_rel_keys:
            try:
                valid_lower.add(normalize_relative_macro_key(k).lower())
            except ValueError:
                continue
        orphans = [k for k in self._entries if k not in valid_lower]
        for k in orphans:
            self._entries.pop(k, None)
        return len(orphans)

    def all_keys(self) -> list[str]:
        return sorted(canon for canon, _ in self._entries.values())

    def to_dict(self) -> dict[str, Any]:
        payload_entries: dict[str, dict[str, Any]] = {}
        for _, (canon, entry) in sorted(self._entries.items(), key=lambda kv: kv[0]):
            if entry.is_empty:
                continue
            payload_entries[canon] = {
                "favorite": bool(entry.favorite),
                "tags": list(entry.tags),
            }
        return {
            "version": LIBRARY_META_VERSION,
            "entries": payload_entries,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> LibraryMetadata:
        if not isinstance(data, dict):
            return cls()
        raw_entries = data.get("entries")
        if not isinstance(raw_entries, dict):
            return cls()
        parsed: dict[str, MacroMetaEntry] = {}
        for raw_key, raw_val in raw_entries.items():
            if not isinstance(raw_key, str) or not isinstance(raw_val, dict):
                continue
            try:
                norm_key = normalize_relative_macro_key(raw_key)
            except ValueError:
                continue
            fav = bool(raw_val.get("favorite", False))
            raw_tags = raw_val.get("tags")
            tags = clean_tags(raw_tags) if isinstance(raw_tags, list) else ()
            entry = MacroMetaEntry(favorite=fav, tags=tags)
            if not entry.is_empty:
                parsed[norm_key] = entry
        return cls(parsed)


def load_library_meta(path: Path | None = None) -> LibraryMetadata:
    """Lê library_meta.json em modo 100% read-only (tolerante a ausência/corrupção)."""
    target = Path(path) if path is not None else get_default_library_meta_path()
    if not target.exists():
        return LibraryMetadata()
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("Raiz de library_meta.json deve ser um objeto JSON.")
        return LibraryMetadata.from_dict(raw)
    except Exception as exc:
        logger.warning("Falha ao ler %s, usando metadados vazios: %s", target, exc)
        return LibraryMetadata()


def save_library_meta(meta: LibraryMetadata, path: Path | None = None) -> Path:
    """Persiste library_meta.json de forma atômica."""
    target = Path(path) if path is not None else get_default_library_meta_path()
    return write_json_atomic(target, meta.to_dict())
