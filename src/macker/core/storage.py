"""Persistência atômica em JSON de macros (.macker.json) e configurações."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from macker.core.app_paths import get_user_data_dir
from macker.models import AppConfig, MacroDocument, MacroPlaylist

logger = logging.getLogger(__name__)
MAX_MACRO_FILE_BYTES = 16 * 1024 * 1024
_VALID_MACRO_ROOT_KEYS: tuple[str, ...] = (
    "keyboard_actions",
    "mouse_events",
    "wait_actions",
    "text_actions",
    "pixel_wait_actions",
    "call_macro_actions",
)


def get_default_config_path() -> Path:
    """Retorna o caminho padrão de config.json (roaming ou data/ portátil)."""
    return get_user_data_dir() / "config.json"


def get_default_library_meta_path() -> Path:
    """Retorna o caminho de library_meta.json FORA de macros/ (zero loop no watcher)."""
    return get_default_config_path().parent / "library_meta.json"


def write_json_atomic(target: Path, payload: dict[str, Any]) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.{uuid4().hex[:6]}.tmp")
    content = json.dumps(payload, indent=2, ensure_ascii=False)
    try:
        with tmp_path.open("w", encoding="utf-8") as fh:
            fh.write(content)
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


_write_json_atomic = write_json_atomic


def save_macro(
    document: MacroDocument,
    path: str | Path,
    *,
    create_backup: bool = True,
) -> Path:
    """Salva uma macro em formato .macker / .macker.json de forma atômica."""
    target = Path(path)
    if create_backup and target.is_file():
        try:
            from macker.core.backup_manager import create_backup as create_macro_backup

            create_macro_backup(target)
        except OSError as exc:
            logger.warning("Falha ao criar backup de %s antes de salvar: %s", target, exc)
    return _write_json_atomic(target, document.to_dict())


def load_macro(path: str | Path) -> MacroDocument:
    """Carrega e valida um arquivo .macker / .macker.json (v1 ou v2), inclusive UTF-8 BOM."""
    source = Path(path)
    if source.stat().st_size > MAX_MACRO_FILE_BYTES:
        raise ValueError(
            f"Arquivo de macro excede o limite máximo de 16 MB ({MAX_MACRO_FILE_BYTES} bytes)."
        )
    raw = json.loads(source.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("Arquivo de macro inválido: raiz JSON deve ser um objeto.")
    if not any(key in raw for key in _VALID_MACRO_ROOT_KEYS):
        raise ValueError(
            "Arquivo de macro inválido: esperado ao menos uma seção de ações válida "
            "('keyboard_actions', 'mouse_events', 'wait_actions', 'text_actions', "
            "'pixel_wait_actions' ou 'call_macro_actions')."
        )
    return MacroDocument.from_dict(raw)


def save_playlist(playlist: MacroPlaylist, path: str | Path) -> Path:
    """Salva uma playlist (.mackerlist.json) de forma atômica."""
    return _write_json_atomic(Path(path), playlist.to_dict())


def load_playlist(path: str | Path) -> MacroPlaylist:
    """Carrega e valida um arquivo .mackerlist.json (inclusive UTF-8 BOM)."""
    source = Path(path)
    if source.stat().st_size > MAX_MACRO_FILE_BYTES:
        raise ValueError(
            f"Arquivo de playlist excede o limite máximo de 16 MB ({MAX_MACRO_FILE_BYTES} bytes)."
        )
    raw = json.loads(source.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("Arquivo de playlist inválido: raiz JSON deve ser um objeto.")
    if "steps" not in raw:
        raise ValueError("Arquivo de playlist inválido: esperado campo 'steps'.")
    return MacroPlaylist.from_dict(raw)


def save_config(config: AppConfig, path: str | Path | None = None) -> Path:
    """Persiste as configurações do Macker de forma atômica."""
    target = Path(path) if path is not None else get_default_config_path()
    return _write_json_atomic(target, config.to_dict())


def _backup_corrupt_config(source: Path) -> None:
    if not source.exists() or not source.is_file():
        return
    backup = source.with_name(f"{source.name}.corrupt.bak")
    with contextlib.suppress(OSError):
        shutil.copy2(source, backup)


def load_config(path: str | Path | None = None) -> AppConfig:
    """Carrega config.json (com suporte a UTF-8 BOM e backup em caso de corrupção)."""
    source = Path(path) if path is not None else get_default_config_path()
    if not source.exists():
        return AppConfig()
    try:
        raw = json.loads(source.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("Raiz de config.json deve ser um objeto JSON.")
        return AppConfig.from_dict(raw)
    except Exception as exc:
        logger.warning("Falha ao ler %s, criando backup e usando padrão: %s", source, exc)
        _backup_corrupt_config(source)
    return AppConfig()
