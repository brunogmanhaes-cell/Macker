"""Registro de inicialização automática com o Windows via HKCU Run (sem exigir UAC)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from macker.core.app_paths import detect_runtime_mode, is_frozen_app

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "Macker"

_winreg: Any | None = None
if sys.platform == "win32":
    import winreg as _winreg_mod

    _winreg = _winreg_mod


@runtime_checkable
class RegistryBackend(Protocol):
    """Protocolo de acesso ao Registro para permitir testes sem tocar no Registry real."""

    def get_value(self, name: str) -> str | None: ...

    def set_value(self, name: str, value: str) -> None: ...

    def delete_value(self, name: str) -> None: ...


class WinRegStartupBackend:
    """Implementação padrão sobre ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``."""

    def __init__(self, key_path: str = RUN_KEY_PATH) -> None:
        self._key_path = key_path

    def get_value(self, name: str) -> str | None:
        if _winreg is None:
            return None
        try:
            with _winreg.OpenKey(
                _winreg.HKEY_CURRENT_USER,
                self._key_path,
                0,
                _winreg.KEY_QUERY_VALUE,
            ) as key:
                value, _reg_type = _winreg.QueryValueEx(key, name)
                return str(value) if value is not None else None
        except FileNotFoundError:
            return None

    def set_value(self, name: str, value: str) -> None:
        if _winreg is None:
            return
        with _winreg.CreateKeyEx(
            _winreg.HKEY_CURRENT_USER,
            self._key_path,
            0,
            _winreg.KEY_SET_VALUE,
        ) as key:
            _winreg.SetValueEx(key, name, 0, _winreg.REG_SZ, str(value))

    def delete_value(self, name: str) -> None:
        if _winreg is None:
            return
        try:
            with _winreg.OpenKey(
                _winreg.HKEY_CURRENT_USER,
                self._key_path,
                0,
                _winreg.KEY_SET_VALUE,
            ) as key:
                _winreg.DeleteValue(key, name)
        except FileNotFoundError:
            return


def build_startup_command(
    *,
    minimized: bool = False,
    frozen: bool | None = None,
    executable: str | None = None,
) -> str:
    """Constrói a linha de comando segura (com quoting Windows) para inicialização."""
    is_frozen = is_frozen_app() if frozen is None else bool(frozen)
    exe_str = executable if executable is not None else sys.executable

    if is_frozen:
        argv = [exe_str]
    else:
        exe_path = Path(exe_str)
        pythonw = exe_path.with_name("pythonw.exe")
        if exe_path.name.lower() != "pythonw.exe" and pythonw.is_file():
            argv = [str(pythonw), "-m", "macker.main"]
        else:
            argv = [exe_str, "-m", "macker.main"]

    if minimized:
        argv.append("--minimized")

    return subprocess.list2cmdline(argv)


class StartupManager:
    """Gerencia o estado da entrada de inicialização automática do Macker."""

    def __init__(
        self,
        backend: RegistryBackend | None = None,
        *,
        value_name: str = RUN_VALUE_NAME,
    ) -> None:
        self._backend: RegistryBackend = (
            backend if backend is not None else WinRegStartupBackend()
        )
        self._value_name = value_name

    def is_enabled(self) -> bool:
        value = self._backend.get_value(self._value_name)
        return bool(value and value.strip())

    def enable(self, *, minimized: bool = False) -> None:
        cmd = build_startup_command(minimized=minimized)
        self._backend.set_value(self._value_name, cmd)

    def disable(self) -> None:
        self._backend.delete_value(self._value_name)

    def sync(self, enabled: bool, *, minimized: bool = False) -> bool:
        if enabled:
            self.enable(minimized=minimized)
            return True
        self.disable()
        return False


def should_warn_portable_startup() -> bool:
    """Indica se o app está em modo portátil (caminho pode quebrar ao mover o .exe)."""
    return detect_runtime_mode() == "portable"
