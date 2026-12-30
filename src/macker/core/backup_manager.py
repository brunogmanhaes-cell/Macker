"""Backup automático versionado de arquivos de macro (fora de macros/)."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from macker.core.app_paths import get_user_data_dir

if TYPE_CHECKING:
    from macker.models import MacroDocument

MAX_BACKUPS_PER_FILE = 10

_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._-]+")
_TIMESTAMP_NAME_RE = re.compile(
    r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})_(\d{3})Z(?:_\d+)?\.macker\.json$"
)
_COUNT_KEYS: tuple[str, ...] = (
    "keyboard_actions",
    "mouse_events",
    "wait_actions",
    "text_actions",
    "pixel_wait_actions",
    "call_macro_actions",
)


@dataclass(frozen=True, slots=True)
class BackupEntry:
    """Metadados de uma cópia de backup listada para um arquivo de macro."""

    path: Path
    source_name: str
    created_iso: str
    size_bytes: int
    event_count: int


def get_backups_dir() -> Path:
    """Retorna o diretório base de backups (estritamente fora de macros/)."""
    return get_user_data_dir() / "backups"


def _sanitize_stem(source_path: Path) -> str:
    name = source_path.name
    lower = name.lower()
    if lower.endswith(".macker.json"):
        stem = name[:-12]
    elif lower.endswith(".macker"):
        stem = name[:-7]
    else:
        stem = source_path.stem
    sanitized = _SAFE_STEM_RE.sub("_", stem).strip("._-")
    if not sanitized:
        sanitized = "macro"
    return sanitized[:64]


def _backup_folder_for(source_path: Path, root: Path) -> Path:
    resolved_root = root.resolve()
    digest = hashlib.sha1(str(source_path.resolve()).encode("utf-8")).hexdigest()[:8]
    folder_name = f"{_sanitize_stem(source_path)}__{digest}"
    folder = (resolved_root / folder_name).resolve()
    if folder == resolved_root or not folder.is_relative_to(resolved_root):
        raise ValueError(f"Diretório de backup inválido fora da raiz permitida: {folder_name!r}")
    return folder


def _next_backup_path(folder: Path, now: datetime) -> Path:
    ms = now.microsecond // 1000
    base = f"{now.strftime('%Y%m%dT%H%M%S')}_{ms:03d}Z"
    candidate = folder / f"{base}.macker.json"
    if not candidate.exists():
        return candidate
    for idx in range(1, 10_000):
        candidate = folder / f"{base}_{idx:04d}.macker.json"
        if not candidate.exists():
            return candidate
    raise OSError(f"Não foi possível alocar nome único de backup em {folder}.")


def _atomic_write_bytes(target: Path, data: bytes) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.{uuid4().hex[:6]}.tmp")
    try:
        with tmp_path.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(3):
            try:
                os.replace(tmp_path, target)
                break
            except PermissionError:
                if attempt == 2:
                    raise
                time.sleep(0.015)
    except Exception:
        if tmp_path.exists():
            with contextlib.suppress(OSError):
                tmp_path.unlink()
        raise
    return target


def _list_backup_files_newest_first(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(
        (
            entry
            for entry in folder.iterdir()
            if entry.is_file() and entry.name.lower().endswith(".macker.json")
        ),
        key=lambda p: p.name,
        reverse=True,
    )


def _parse_created_iso(backup_path: Path) -> str:
    match = _TIMESTAMP_NAME_RE.match(backup_path.name)
    if match is not None:
        year, month, day, hour, minute, second, ms = match.groups()
        return f"{year}-{month}-{day}T{hour}:{minute}:{second}.{ms}Z"
    with contextlib.suppress(OSError):
        ts = backup_path.stat().st_mtime
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    return ""


def _read_event_count(backup_path: Path) -> int:
    try:
        from macker.core.storage import MAX_MACRO_FILE_BYTES

        if backup_path.stat().st_size > MAX_MACRO_FILE_BYTES:
            return 0
        raw = json.loads(backup_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return 0
    if not isinstance(raw, dict):
        return 0
    total = 0
    for key in _COUNT_KEYS:
        items = raw.get(key)
        if isinstance(items, list):
            total += len(items)
    return total


def create_backup(
    source_path: Path,
    *,
    backups_dir: Path | None = None,
    max_copies: int = MAX_BACKUPS_PER_FILE,
) -> Path | None:
    """Cria cópia versionada atômica antes de sobrescrever ``source_path`` e poda excedentes."""
    source = Path(source_path)
    if not source.is_file():
        return None
    if isinstance(max_copies, bool) or max_copies < 1:
        raise ValueError(f"max_copies deve ser inteiro >= 1: {max_copies!r}")

    root = get_backups_dir() if backups_dir is None else Path(backups_dir)
    folder = _backup_folder_for(source, root)
    folder.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    target = _next_backup_path(folder, now)
    data = source.read_bytes()
    _atomic_write_bytes(target, data)

    existing = _list_backup_files_newest_first(folder)
    for old_path in existing[max_copies:]:
        with contextlib.suppress(OSError):
            old_path.unlink()

    return target


def list_backups(
    source_path: Path,
    *,
    backups_dir: Path | None = None,
) -> list[BackupEntry]:
    """Lista os backups de ``source_path`` ordenados do mais recente ao mais antigo."""
    source = Path(source_path)
    root = get_backups_dir() if backups_dir is None else Path(backups_dir)
    folder = _backup_folder_for(source, root)
    entries: list[BackupEntry] = []

    for backup_path in _list_backup_files_newest_first(folder):
        try:
            size_bytes = backup_path.stat().st_size
        except OSError:
            continue
        entries.append(
            BackupEntry(
                path=backup_path,
                source_name=source.name,
                created_iso=_parse_created_iso(backup_path),
                size_bytes=size_bytes,
                event_count=_read_event_count(backup_path),
            )
        )
    return entries


def restore_backup(
    backup_path: Path,
    *,
    backups_dir: Path | None = None,
) -> MacroDocument:
    """Valida que ``backup_path`` está dentro de ``backups/`` e carrega o ``MacroDocument``."""
    root = (get_backups_dir() if backups_dir is None else Path(backups_dir)).resolve()
    resolved = Path(backup_path).resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise ValueError(
            f"Caminho de backup fora do diretório permitido de backups: {backup_path!r}"
        )
    from macker.core.storage import load_macro

    return load_macro(resolved)
