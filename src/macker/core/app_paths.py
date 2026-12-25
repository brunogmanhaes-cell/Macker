"""Resolução determinística de caminhos em modo dual (Instalado, Portátil e Dev)."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Literal
from uuid import uuid4

RuntimeMode = Literal["installed", "portable", "dev"]

INSTALLED_MANIFEST_NAME = "installed.manifest"
PORTABLE_FLAG_NAME = "portable.flag"
BENCHMARK_DATA_DIR_ENV = "MACKER_BENCHMARK_DATA_DIR"


def get_benchmark_data_dir() -> Path | None:
    """Retorna diretório isolado opcional quando ``MACKER_BENCHMARK_DATA_DIR`` está definido."""
    raw = os.environ.get(BENCHMARK_DATA_DIR_ENV, "").strip()
    if not raw:
        return None
    return Path(raw)

_MODE_LABELS: dict[RuntimeMode, str] = {
    "installed": "Instalado",
    "portable": "Portátil",
    "dev": "Desenvolvimento",
}


def is_frozen_app() -> bool:
    """Detecta executável empacotado via PyInstaller (sys.frozen) ou Nuitka (__compiled__)."""
    if getattr(sys, "frozen", False):
        return True
    if "__compiled__" in globals():
        return True
    main_mod = sys.modules.get("__main__")
    return bool(main_mod is not None and "__compiled__" in vars(main_mod))


def get_app_base_dir() -> Path:
    """Retorna o diretório base do executável empacotado ou a raiz do projeto em dev."""
    if is_frozen_app():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3]


def is_dir_writable(folder: Path) -> bool:
    """Testa permissão de escrita em `folder` usando arquivo temporário único."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f".macker_write_probe_{os.getpid()}_{uuid4().hex[:8]}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def detect_runtime_mode(
    base_dir: Path | None = None,
    *,
    is_frozen: bool | None = None,
) -> RuntimeMode:
    """Detecta o modo de execução evitando split-brain ao elevar UAC.

    - ``dev``: executando do código-fonte (não empacotado).
    - ``installed``: empacotado com ``installed.manifest`` ao lado do ``.exe``.
    - ``portable``: empacotado sem manifesto (com ou sem ``portable.flag``).
    """
    frozen = is_frozen_app() if is_frozen is None else bool(is_frozen)
    if not frozen:
        return "dev"
    base = get_app_base_dir() if base_dir is None else Path(base_dir)
    if (base / INSTALLED_MANIFEST_NAME).is_file():
        return "installed"
    return "portable"


def is_self_contained_portable(
    base_dir: Path | None = None,
    *,
    is_frozen: bool | None = None,
) -> bool:
    """True quando empacotado em modo portátil com ``portable.flag`` ao lado do ``.exe``."""
    base = get_app_base_dir() if base_dir is None else Path(base_dir)
    if detect_runtime_mode(base, is_frozen=is_frozen) != "portable":
        return False
    return (base / PORTABLE_FLAG_NAME).is_file()


def get_roaming_data_dir() -> Path:
    """Retorna %APPDATA%\\Macker (ou ~/.macker como fallback multiplataforma)."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Macker"
    return Path.home() / ".macker"


def get_user_data_dir(
    base_dir: Path | None = None,
    *,
    is_frozen: bool | None = None,
) -> Path:
    """Retorna o diretório de dados do usuário (config.json, macker.log, cache)."""
    if base_dir is None:
        bench_dir = get_benchmark_data_dir()
        if bench_dir is not None:
            return bench_dir
    base = get_app_base_dir() if base_dir is None else Path(base_dir)
    if is_self_contained_portable(base, is_frozen=is_frozen):
        portable_data = base / "data"
        if is_dir_writable(portable_data):
            return portable_data
    return get_roaming_data_dir()


def get_default_macros_dir_for_mode(
    base_dir: Path | None = None,
    *,
    is_frozen: bool | None = None,
    legacy_dir: Path | None = None,
    writability_checker: Callable[[Path], bool] | None = None,
) -> Path:
    """Resolve a pasta padrão de macros garantindo zero split-brain no modo instalado."""
    if base_dir is None:
        bench_dir = get_benchmark_data_dir()
        if bench_dir is not None:
            return bench_dir / "macros"
    base = get_app_base_dir() if base_dir is None else Path(base_dir)
    roaming_macros = (
        Path(legacy_dir) if legacy_dir is not None else get_roaming_data_dir() / "macros"
    )
    mode = detect_runtime_mode(base, is_frozen=is_frozen)
    if mode == "installed":
        return roaming_macros

    checker = is_dir_writable if writability_checker is None else writability_checker
    primary = base / "macros"
    return primary if checker(primary) else roaming_macros


def get_runtime_summary() -> dict[str, str]:
    """Resumo legível do ambiente atual para exibição na aba Configurações."""
    from macker.core.i18n import tr
    from macker.core.library import get_default_macros_dir

    mode = detect_runtime_mode()
    return {
        "mode": mode,
        "mode_label": tr(f"system.mode.{mode}"),
        "macros_dir": str(get_default_macros_dir()),
        "config_dir": str(get_user_data_dir()),
    }
