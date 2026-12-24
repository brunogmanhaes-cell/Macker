"""Logging rotativo em arquivo para diagnóstico do Macker em modo --windowed."""

from __future__ import annotations

import logging
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from macker.core.app_paths import get_user_data_dir


def get_default_log_path() -> Path:
    return get_user_data_dir() / "macker.log"


def setup_logging(
    log_path: str | Path | None = None,
    *,
    level: int = logging.INFO,
) -> logging.Logger:
    """Configura logger rotativo idempotente sob o namespace 'macker'."""
    logger = logging.getLogger("macker")
    logger.setLevel(level)

    def _handle_uncaught(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        logger.critical(
            "Exceção não tratada", exc_info=(exc_type, exc_value, exc_tb)
        )

    def _handle_thread_uncaught(args: threading.ExceptHookArgs) -> None:
        if issubclass(args.exc_type, SystemExit):
            return
        thread_name = args.thread.name if args.thread is not None else "?"
        exc_info = (
            (args.exc_type, args.exc_value, args.exc_traceback)
            if args.exc_value is not None
            else None
        )
        logger.critical(
            "Exceção não tratada na thread %s",
            thread_name,
            exc_info=exc_info,
        )

    if not any(isinstance(h, RotatingFileHandler) for h in logger.handlers):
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

    sys.excepthook = _handle_uncaught
    threading.excepthook = _handle_thread_uncaught
    return logger
