"""Testes das Fases 3–5 (v3.0.0): assets do instalador, macker.iss e build_exe.ps1."""

from __future__ import annotations

import importlib.util
import os
import struct
import subprocess
from pathlib import Path

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]


def _load_generate_assets_module():
    spec = importlib.util.spec_from_file_location(
        "macker_generate_assets_v3", ROOT / "scripts" / "generate_assets.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_installer_assets_generation_and_dimensions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if QApplication.instance() is None:
        QApplication([])

    gen = _load_generate_assets_module()
    outputs = gen.build_all_assets(tmp_path)

    for fname in ("macker.ico", "macker_doc.ico"):
        ico_data = outputs[fname].read_bytes()
        assert ico_data[:4] == b"\x00\x00\x01\x00"
        assert len(ico_data) > 1000

    sidebar_path = outputs["installer_sidebar.bmp"]
    header_path = outputs["installer_header.bmp"]
    sidebar_data = sidebar_path.read_bytes()
    header_data = header_path.read_bytes()
    assert sidebar_data[:2] == b"BM"
    assert header_data[:2] == b"BM"
    # Verifica biBitCount real no cabeçalho DIB (offset 28) — Qt expande RGB24 para RGB32 em memória
    assert struct.unpack_from("<H", sidebar_data, 28)[0] == 24
    assert struct.unpack_from("<H", header_data, 28)[0] == 24

    sidebar_img = QImage(str(sidebar_path))
    header_img = QImage(str(header_path))
    assert (sidebar_img.width(), sidebar_img.height()) == (164, 314)
    assert (header_img.width(), header_img.height()) == (55, 58)

    # Falha ao salvar BMP deve levantar RuntimeError
    monkeypatch.setattr(QImage, "save", lambda _self, *_a, **_kw: False)
    with pytest.raises(RuntimeError, match="BMP"):
        gen._save_bmp_rgb24(sidebar_img, tmp_path / "fail.bmp")


def test_inno_setup_script_security_and_dual_scope_contracts() -> None:
    iss_path = ROOT / "installer" / "macker.iss"
    raw = iss_path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "macker.iss deve ser UTF-8 com BOM"
    text = raw.decode("utf-8-sig")

    for required in (
        "AppMutex=Local\\MackerSingleInstanceMutex",
        "PrivilegesRequired=lowest",
        "PrivilegesRequiredOverridesAllowed=dialog",
        "DefaultDirName={autopf}\\Macker",
        "Root: HKA;",
        "Software\\Classes\\.macker",
        "Macker.MacroFile",
        "SystemFileAssociations\\.json\\shell\\OpenWithMacker",
        "installed.manifest",
        "MB_YESNO or MB_DEFBUTTON2",
        "/PURGEDATA",
        "BrazilianPortuguese.isl",
        "macker_doc.ico",
    ):
        assert required in text, f"Faltando em installer/macker.iss: {required}"

    # PROIBIDO sequestrar a associação padrão de .json!
    assert 'Subkey: "Software\\Classes\\.json"' not in text
    assert 'Root: HKLM;' not in text


def test_build_exe_v3_switches_syntax_and_qtnetwork_exclusion() -> None:
    ps1_path = ROOT / "build_exe.ps1"
    script_text = ps1_path.read_text(encoding="utf-8")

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

    for required in (
        "[switch]$Installer",
        "[switch]$Portable",
        "[switch]$ReleaseAll",
        "portable.flag",
        "macker_doc.ico",
        "installer_sidebar.bmp",
        "installer_header.bmp",
        "Macker-Setup-v$Version-win64.exe",
        "Macker-Portable-v$Version-win64.zip",
        "Assert-NoPersonalMacrosInStage",
        '"--exclude-module", "PySide6.QtNetwork"',
        "winget install JRSoftware.InnoSetup",
    ):
        assert required in script_text, f"Faltando em build_exe.ps1: {required}"


def test_legal_files_exist_and_referenced_in_installer_and_build_script() -> None:
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    notices_text = (ROOT / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
    assert "GNU GENERAL PUBLIC LICENSE" in license_text
    assert "Version 3" in license_text
    assert "PySide6" in notices_text
    assert "LGPL-3.0" in notices_text
    assert "GPL-3.0" in notices_text

    iss_raw = (ROOT / "installer" / "macker.iss").read_bytes()
    assert iss_raw.startswith(b"\xef\xbb\xbf")
    iss_text = iss_raw.decode("utf-8-sig")
    for token in (
        "#ifndef RootDir",
        "LicenseFile={#RootDir}\\LICENSE",
        'Source: "{#RootDir}\\LICENSE"; DestDir: "{app}"',
        'Source: "{#RootDir}\\THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"',
    ):
        assert token in iss_text, f"Faltando em installer/macker.iss: {token}"

    ps1_text = (ROOT / "build_exe.ps1").read_text(encoding="utf-8")
    for token in (
        "[string]$PythonPath",
        "Copy-LegalFilesToStage",
        "/DRootDir=$ProjectRoot",
        '"LICENSE"',
        '"THIRD_PARTY_NOTICES.txt"',
    ):
        assert token in ps1_text, f"Faltando em build_exe.ps1: {token}"


def test_build_exe_stage_guard_blocks_personal_macros_and_user_config() -> None:
    ps1_text = (ROOT / "build_exe.ps1").read_text(encoding="utf-8")
    for token in (
        '.EndsWith(".macker.json")',
        '.EndsWith(".macker")',
        '-eq "config.json"',
        '.EndsWith(".log")',
        '-eq ".macker_initialized"',
    ):
        assert token in ps1_text, f"Assert-NoPersonalMacrosInStage deve checar {token}"


def test_release_workflow_contracts_tag_sync_quality_gates_and_zip_audit() -> None:
    wf_path = ROOT / ".github" / "workflows" / "release.yml"
    assert wf_path.is_file(), "release.yml deve existir"
    text = wf_path.read_text(encoding="utf-8")
    for token in (
        '"v*"',
        "workflow_dispatch",
        "contents: write",
        "windows-latest",
        "pyproject.toml",
        "version_info.txt",
        "installer/macker.iss",
        "ruff.exe check src tests",
        "mypy.exe src",
        "pytest.exe -v",
        "build_exe.ps1 -ReleaseAll",
        "sha256",
        "license",
        "third_party_notices.txt",
        ".macker",
        ".macker.json",
        "Qt6Network.dll",
        "softprops/action-gh-release@v2",
    ):
        assert token in text, f"Faltando em .github/workflows/release.yml: {token}"


def test_defender_submission_doc_exists_with_portal_and_powershell_snippet() -> None:
    doc_path = ROOT / "docs" / "DEFENDER_SUBMISSION.md"
    assert doc_path.is_file(), "docs/DEFENDER_SUBMISSION.md deve existir"
    text = doc_path.read_text(encoding="utf-8")
    for token in (
        "https://www.microsoft.com/en-us/wdsi/filesubmission",
        "Get-FileHash",
        "SHA256",
        "Macker-Setup",
        "Macker.exe",
        "MpCmdRun.exe",
        "-SignatureUpdate",
    ):
        assert token in text, f"Faltando em docs/DEFENDER_SUBMISSION.md: {token}"
