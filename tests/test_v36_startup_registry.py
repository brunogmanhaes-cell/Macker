"""Testes v3.6.0 (Feature 6.1): StartupManager com FakeRegistryBackend (zero winreg real)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from macker.native.win32_startup import (
    RUN_VALUE_NAME,
    RegistryBackend,
    StartupManager,
    build_startup_command,
    should_warn_portable_startup,
)


class FakeRegistryBackend:
    """Backend em memória estrito — nunca toca no Registro real do Windows."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.calls: list[tuple[str, ...]] = []

    def get_value(self, name: str) -> str | None:
        self.calls.append(("get", name))
        return self.values.get(name)

    def set_value(self, name: str, value: str) -> None:
        self.calls.append(("set", name, value))
        self.values[name] = value

    def delete_value(self, name: str) -> None:
        self.calls.append(("delete", name))
        self.values.pop(name, None)


def test_fake_backend_satisfies_registry_protocol() -> None:
    backend = FakeRegistryBackend()
    assert isinstance(backend, RegistryBackend)


def test_build_startup_command_frozen_quotes_spaces_and_apostrophes() -> None:
    exe = r"C:\Program Files\O'Brien's Apps\Macker\Macker.exe"

    cmd = build_startup_command(minimized=False, frozen=True, executable=exe)
    assert cmd == subprocess.list2cmdline([exe])
    assert "--minimized" not in cmd

    cmd_min = build_startup_command(minimized=True, frozen=True, executable=exe)
    assert cmd_min == subprocess.list2cmdline([exe, "--minimized"])
    assert cmd_min.startswith(f'"{exe}"')
    assert cmd_min.endswith("--minimized")


def test_build_startup_command_dev_prefers_pythonw_and_falls_back_to_python(
    tmp_path: Path,
) -> None:
    dev_dir = tmp_path / "my venv's dir"
    dev_dir.mkdir()
    python_exe = dev_dir / "python.exe"
    python_exe.write_bytes(b"")

    # Sem pythonw.exe ao lado -> usa python.exe
    cmd_py = build_startup_command(
        minimized=True, frozen=False, executable=str(python_exe)
    )
    assert cmd_py == subprocess.list2cmdline(
        [str(python_exe), "-m", "macker.main", "--minimized"]
    )

    # Com pythonw.exe ao lado -> prefere pythonw.exe
    pythonw_exe = dev_dir / "pythonw.exe"
    pythonw_exe.write_bytes(b"")
    cmd_pyw = build_startup_command(
        minimized=False, frozen=False, executable=str(python_exe)
    )
    assert cmd_pyw == subprocess.list2cmdline(
        [str(pythonw_exe), "-m", "macker.main"]
    )
    assert "--minimized" not in cmd_pyw

    # Se já foi passado pythonw.exe -> mantém pythonw.exe
    cmd_pyw_direct = build_startup_command(
        minimized=True, frozen=False, executable=str(pythonw_exe)
    )
    assert cmd_pyw_direct == subprocess.list2cmdline(
        [str(pythonw_exe), "-m", "macker.main", "--minimized"]
    )


def test_startup_manager_enable_disable_is_enabled_and_sync() -> None:
    fake = FakeRegistryBackend()
    mgr = StartupManager(backend=fake)

    assert mgr.is_enabled() is False

    mgr.enable(minimized=False)
    assert mgr.is_enabled() is True
    assert RUN_VALUE_NAME in fake.values
    assert "--minimized" not in fake.values[RUN_VALUE_NAME]

    assert mgr.sync(True, minimized=True) is True
    assert mgr.is_enabled() is True
    assert "--minimized" in fake.values[RUN_VALUE_NAME]

    assert mgr.sync(False, minimized=True) is False
    assert mgr.is_enabled() is False
    assert RUN_VALUE_NAME not in fake.values

    # disable() quando já ausente é idempotente
    mgr.disable()
    assert mgr.is_enabled() is False

    # Valor em branco conta como desativado
    fake.values[RUN_VALUE_NAME] = "   "
    assert mgr.is_enabled() is False


@pytest.mark.parametrize(
    ("runtime_mode", "expected"),
    [
        ("portable", True),
        ("installed", False),
        ("dev", False),
    ],
)
def test_should_warn_portable_startup(
    monkeypatch: pytest.MonkeyPatch, runtime_mode: str, expected: bool
) -> None:
    monkeypatch.setattr(
        "macker.native.win32_startup.detect_runtime_mode",
        lambda: runtime_mode,
    )
    assert should_warn_portable_startup() is expected
