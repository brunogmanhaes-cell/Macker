"""Testes TDD de otimização de build, portabilidade Nuitka e scripts/measure_build.py (item 4.7)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from macker.core import app_paths
from macker.ui import theme

ROOT = Path(__file__).resolve().parents[1]


def _load_measure_build_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "macker_measure_build_script", ROOT / "scripts" / "measure_build.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_resolve_asset_path_works_in_dev_pyinstaller_and_nuitka_onefile_layout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rel = "assets/macker.ico"

    # 1. Dev layout
    dev_asset = theme.resolve_asset_path(rel)
    assert dev_asset is not None and dev_asset.exists()

    # 2. PyInstaller layout (_MEIPASS)
    mei_dir = tmp_path / "meipass"
    mei_ico = mei_dir / rel
    mei_ico.parent.mkdir(parents=True, exist_ok=True)
    mei_ico.write_bytes(b"pyi-ico")
    monkeypatch.setattr(sys, "_MEIPASS", str(mei_dir), raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert theme.resolve_asset_path(rel) == mei_ico

    # 3. Nuitka onefile/standalone layout (sem _MEIPASS; assets em parents[2])
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    nuitka_root = tmp_path / "nuitka_onefile"
    fake_theme_file = nuitka_root / "macker" / "ui" / "theme.py"
    fake_theme_file.parent.mkdir(parents=True, exist_ok=True)
    fake_theme_file.write_text("", encoding="utf-8")
    nuitka_ico = nuitka_root / rel
    nuitka_ico.parent.mkdir(parents=True, exist_ok=True)
    nuitka_ico.write_bytes(b"nuitka-ico")
    monkeypatch.setattr(theme, "__file__", str(fake_theme_file))
    monkeypatch.setattr(sys, "executable", str(tmp_path / "other" / "Macker.exe"))
    monkeypatch.chdir(tmp_path)
    assert theme.resolve_asset_path(rel) == nuitka_ico


def test_is_frozen_app_detects_pyinstaller_and_nuitka_markers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.delitem(app_paths.__dict__, "__compiled__", raising=False)
    main_mod = sys.modules.get("__main__")
    if main_mod is not None and "__compiled__" in vars(main_mod):
        monkeypatch.delattr(main_mod, "__compiled__", raising=False)
    assert app_paths.is_frozen_app() is False

    # PyInstaller
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert app_paths.is_frozen_app() is True

    # Nuitka marker no módulo app_paths
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setitem(app_paths.__dict__, "__compiled__", object())
    assert app_paths.is_frozen_app() is True

    # Nuitka marker em __main__
    monkeypatch.delitem(app_paths.__dict__, "__compiled__", raising=False)
    if main_mod is not None:
        monkeypatch.setitem(vars(main_mod), "__compiled__", object())
        assert app_paths.is_frozen_app() is True


def test_build_exe_ps1_nuitka_excludes_unused_qt_modules_keeps_critical_plugins_and_supports_installer_portable() -> None:
    ps1_path = ROOT / "build_exe.ps1"
    script_text = ps1_path.read_text(encoding="utf-8")

    # Validação AST nativa do PowerShell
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
        check=False,
    )
    assert proc.returncode == 0, f"Erro AST em build_exe.ps1: {proc.stderr}\n{proc.stdout}"

    # Invariantes obrigatórios de hardening e allowlist
    for required_token in (
        "--noupx",
        "Assert-NoPersonalMacrosInStage",
        "qwindows.dll",
        "qico.dll",
        "Qt6Core.dll",
        "Qt6Gui.dll",
        "Qt6Widgets.dll",
    ):
        assert required_token in script_text, f"Token obrigatório ausente: {required_token}"

    # Exclusões e plugins Nuitka
    assert "--nofollow-import-to=" in script_text
    assert "--include-qt-plugins=platforms,styles,imageformats" in script_text


def test_trim_qt_allowlist_never_deletes_critical_dlls_or_qwindows_or_qico(
    tmp_path: Path,
) -> None:
    ps1_path = ROOT / "build_exe.ps1"

    macker_dir = tmp_path / "Macker"
    qt_dir = macker_dir / "_internal" / "PySide6"
    platforms = qt_dir / "plugins" / "platforms"
    imageformats = qt_dir / "plugins" / "imageformats"
    styles = qt_dir / "plugins" / "styles"
    translations = qt_dir / "translations"
    unused_plugin_dir = qt_dir / "plugins" / "sqldrivers"

    for folder in (qt_dir, platforms, imageformats, styles, translations, unused_plugin_dir):
        folder.mkdir(parents=True, exist_ok=True)

    protected_files = [
        qt_dir / "Qt6Core.dll",
        qt_dir / "Qt6Gui.dll",
        qt_dir / "Qt6Widgets.dll",
        qt_dir / "pyside6.abi3.dll",
        qt_dir / "shiboken6.abi3.dll",
        qt_dir / "vcruntime140.dll",
        qt_dir / "msvcp140.dll",
        platforms / "qwindows.dll",
        imageformats / "qico.dll",
        styles / "qmodernwindowsstyle.dll",
        translations / "qtbase_pt_BR.qm",
        translations / "qtbase_en.qm",
    ]
    removable_files = [
        qt_dir / "opengl32sw.dll",
        qt_dir / "Qt6Network.dll",
        qt_dir / "Qt6Svg.dll",
        qt_dir / "Qt6Qml.dll",
        qt_dir / "Qt6Quick.dll",
        imageformats / "qjpeg.dll",
        imageformats / "qwebp.dll",
        platforms / "qminimal.dll",
        translations / "qtbase_fr.qm",
        unused_plugin_dir / "qsqlite.dll",
    ]
    for f in (*protected_files, *removable_files):
        f.write_bytes(b"dll")

    # Extrai e executa a função real Trim-QtOneDir do build_exe.ps1 via AST PowerShell
    ps_cmd = (
        "$tokens = $null; $errs = $null; "
        "$ast = [System.Management.Automation.Language.Parser]::ParseFile("
        "$env:MACKER_PS1_PATH, [ref]$tokens, [ref]$errs); "
        "if ($errs -and $errs.Count -gt 0) { throw 'AST parse error' }; "
        "$fn = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Trim-QtOneDir' }, $true); "
        "if (-not $fn) { throw 'Trim-QtOneDir not found' }; "
        "Invoke-Expression $fn.Extent.Text; "
        "Trim-QtOneDir -MackerDir $env:MACKER_TRIM_DIR"
    )
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "MACKER_PS1_PATH": str(ps1_path),
            "MACKER_TRIM_DIR": str(macker_dir),
        },
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"Trim-QtOneDir falhou: {proc.stderr}\n{proc.stdout}"

    for kept in protected_files:
        assert kept.is_file(), f"Arquivo protegido foi removido indevidamente: {kept}"
    assert not (qt_dir / "Qt6Network.dll").exists()
    assert not (qt_dir / "Qt6Svg.dll").exists()
    assert not (translations / "qtbase_fr.qm").exists()
    assert not unused_plugin_dir.exists()


def test_measure_build_dir_size_and_markdown_formatter(tmp_path: Path) -> None:
    mb = _load_measure_build_module()

    missing = tmp_path / "does_not_exist"
    assert mb.measure_dir_size_bytes(missing) == 0

    root_dir = tmp_path / "dist"
    sub_dir = root_dir / "Macker" / "_internal"
    sub_dir.mkdir(parents=True, exist_ok=True)
    (root_dir / "Macker" / "Macker.exe").write_bytes(b"a" * 1024)
    (sub_dir / "Qt6Core.dll").write_bytes(b"b" * 2048)
    assert mb.measure_dir_size_bytes(root_dir) == 3072

    report = {
        "schema_version": 1,
        "artifacts": {
            "onedir": {"path": str(root_dir / "Macker"), "bytes": 3072, "mb": 0.01},
            "setup_exe": {"path": str(root_dir / "Macker-Setup-v3.4.0-win64.exe"), "bytes": 4096, "mb": 0.01},
        },
        "startup": {
            "command": ["Macker.exe"],
            "runs": 5,
            "cold_ms": 620.5,
            "warm_median_ms": 310.25,
        },
    }
    md = mb.format_build_markdown(report)
    assert "## Medição de Build e Startup do Macker" in md
    assert "Cold boot" in md and "620.50 ms" in md
    assert "Warm boot" in md and "310.25 ms" in md
    assert "Instalador" in md
