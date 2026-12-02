"""Persistência atômica em JSON de macros (.macker.json) e configurações."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from macker.models import AppConfig, MacroDocument

logger = logging.getLogger(__name__)


def get_default_config_path() -> Path:
    """Retorna o caminho padrão de config.json em %APPDATA%\\Macker."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Macker" / "config.json"
    return Path.home() / ".macker" / "config.json"


def _write_json_atomic(target: Path, payload: dict[str, Any]) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.{uuid4().hex[:6]}.tmp")
    content = json.dumps(payload, indent=2, ensure_ascii=False)
    try:
        tmp_path.write_text(content, encoding="utf-8")
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
    return target


def save_macro(document: MacroDocument, path: str | Path) -> Path:
    """Salva uma macro em formato .macker.json de forma atômica."""
    return _write_json_atomic(Path(path), document.to_dict())


def load_macro(path: str | Path) -> MacroDocument:
    """Carrega e valida um arquivo .macker.json (v1 ou v2)."""
    source = Path(path)
    raw = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Arquivo de macro inválido: raiz JSON deve ser um objeto.")
    if "keyboard_actions" not in raw and "mouse_events" not in raw:
        raise ValueError(
            "Arquivo de macro inválido: esperado 'keyboard_actions' ou 'mouse_events'."
        )
    return MacroDocument.from_dict(raw)


def save_config(config: AppConfig, path: str | Path | None = None) -> Path:
    """Persiste as configurações do Macker de forma atômica."""
    target = Path(path) if path is not None else get_default_config_path()
    return _write_json_atomic(target, config.to_dict())


def load_config(path: str | Path | None = None) -> AppConfig:
    """Carrega config.json (migrando v1 se existir) ou retorna AppConfig padrão."""
    source = Path(path) if path is not None else get_default_config_path()
    if not source.exists():
        return AppConfig()
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return AppConfig.from_dict(raw)
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("Falha ao ler %s, usando configuração padrão: %s", source, exc)
    return AppConfig()
