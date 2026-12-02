"""Logging rotativo em arquivo para diagnóstico do Macker em modo --windowed."""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


def get_default_log_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Macker" / "macker.log"
    return Path.home() / ".macker" / "macker.log"


def setup_logging(
    log_path: str | Path | None = None,
    *,
    level: int = logging.INFO,
) -> logging.Logger:
    """Configura logger rotativo idempotente sob o namespace 'macker'."""
    logger = logging.getLogger("macker")
    logger.setLevel(level)

    if any(isinstance(h, RotatingFileHandler) for h in logger.handlers):
        return logger

    target = Path(log_path) if log_path is not None else get_default_log_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            target,
            maxBytes=1_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        logger.addHandler(handler)
    except OSError:
        # Não impede o aplicativo de abrir caso o diretório de log não seja gravável
        logger.addHandler(logging.NullHandler())

    def _handle_uncaught(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        logger.critical(
            "Exceção não tratada", exc_info=(exc_type, exc_value, exc_tb)
        )

    sys.excepthook = _handle_uncaught
    return logger
