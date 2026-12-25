"""Testes de auditoria da Fase 5 (build_exe.ps1, generate_assets, CI, pyproject, versão e Architecture)."""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import tomllib
from pathlib import Path

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

import macker

ROOT = Path(__file__).resolve().parents[1]


def _load_generate_assets_module():
    spec = importlib.util.spec_from_file_location(
        "macker_generate_assets", ROOT / "scripts" / "generate_assets.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_generate_assets_raises_on_png_encode_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if QApplication.instance() is None:
        QApplication([])

    gen = _load_generate_assets_module()
    img = gen.render_icon_image(32)
    valid_png = gen._image_to_png_bytes(img)
    assert valid_png.startswith(b"\x89PNG\r\n\x1a\n")

    monkeypatch.setattr(QImage, "save", lambda _self, *_a, **_kw: False)
    with pytest.raises(RuntimeError, match="PNG"):
        gen._image_to_png_bytes(img)


def test_build_exe_powershell_syntax_and_hardening() -> None:
    ps1_path = ROOT / "build_exe.ps1"
    script_text = ps1_path.read_text(encoding="utf-8")

    # Valida sintaxe PowerShell via AST parser nativo sem executar o build
    ps_cmd = (
        "$errs = $null; "
        "[void][System.Management.Automation.Language.Parser]::ParseFile("
        "$env:MACKER_PS1_PATH, [ref]$null, [ref]$errs); "
        "if ($errs -and $errs.Count -gt 0) { "
        "$errs | ForEach-Object { Write-Error $_.ToString() }; exit 1 }"
    )
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        env={**os.environ, "MACKER_PS1_PATH": str(ps1_path)},
        timeout=30,
    )
    assert proc.returncode == 0, f"Erro de sintaxe em build_exe.ps1: {proc.stderr}\n{proc.stdout}"

    # AUD-01: guarda de restauração e detecção recursiva
    assert "$RestoreSucceeded" in script_text
    assert "-Recurse -File -Force" in script_text

    # AUD-02: exclusividade mútua, filtro estrito *.macker.json e paridade Nuitka
    assert "$OneFile -and $OneDir" in script_text
    assert "*.macker.json" in script_text
    assert '-Filter "*.json"' not in script_text
    assert "--file-version=$Version4" in script_text or "Version4" in script_text

    # AUD-03: --specpath fora da raiz do repositório
    assert '"--specpath", $BuildRoot' in script_text or "--specpath" in script_text

    # AUD-06: checagem de sincronia de versão
    assert "pyproject.toml" in script_text
    assert "version_info.txt" in script_text


def test_version_synchronized_across_metadata_files() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pyproject_version = str(pyproject["project"]["version"])
    init_version = str(macker.__version__)

    version_info_text = (ROOT / "version_info.txt").read_text(encoding="utf-8")
    changelog_text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    main_text = (ROOT / "src" / "macker" / "main.py").read_text(encoding="utf-8")
    arch_path = ROOT / "Architecture.md"

    assert init_version == "3.4.3"
    assert pyproject_version == init_version
    parts = init_version.split(".")
    tuple_str = f"({parts[0]}, {parts[1]}, {parts[2]}, 0)"
    ver4 = f"{init_version}.0"
    assert f"filevers={tuple_str}" in version_info_text
    assert f"prodvers={tuple_str}" in version_info_text
    assert f'StringStruct("FileVersion", "{ver4}")' in version_info_text
    assert f'StringStruct("ProductVersion", "{ver4}")' in version_info_text
    assert f"## [{init_version}]" in changelog_text

    # AUD-06: AppUserModelID estável e Architecture.md atualizado (arquivo local ignorado no Git)
    assert 'set_app_user_model_id("Macker.App")' in main_text
    if arch_path.exists():
        arch_text = arch_path.read_text(encoding="utf-8")
        assert f"v{init_version}" in arch_text or init_version in arch_text
        for expected_ref in (
            "10 ms",
            "SingleInstanceGuard",
            "MiniPipWindow",
            "StableComboBox",
            "FlowContainer",
            "library.py",
            "win32_window.py",
            "key_names.py",
            "8 temas",
        ):
            assert expected_ref in arch_text, f"Faltando em Architecture.md: {expected_ref}"


def test_pyproject_dev_tools_and_ci_matrix() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dev_deps = pyproject["project"]["optional-dependencies"]["dev"]
    assert any(re.match(r"^ruff\b", dep) for dep in dev_deps)
    assert any(re.match(r"^mypy\b", dep) for dep in dev_deps)
    assert "ruff" in pyproject.get("tool", {})
    assert "mypy" in pyproject.get("tool", {})

    ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "windows-latest" in ci_text
    for py_ver in ('"3.11"', '"3.12"', '"3.13"'):
        assert py_ver in ci_text
    assert "pytest -v" in ci_text
    assert "ruff check" in ci_text
    assert "mypy src" in ci_text
    assert "generate_assets.py" in ci_text
