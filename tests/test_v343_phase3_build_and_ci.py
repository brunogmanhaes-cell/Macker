"""Testes de regressão da Fase 3 (v3.4.3): build_exe.ps1, CI/CD e passagem segura de caminhos."""

from __future__ import annotations

import os
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_build_script_handles_recursive_consolidation_blocks_library_meta_and_routes_nuitka(
    tmp_path: Path,
) -> None:
    ps1_path = ROOT / "build_exe.ps1"
    script_text = ps1_path.read_text(encoding="utf-8")

    # Sem interpolação insegura entre aspas simples em Python inline
    assert "r'$PyProjectPath'" not in script_text
    assert "sys.argv[1]" in script_text
    # Roteamento correto de -Mode nuitka dentro de -Installer / -Portable
    assert "Invoke-AppBundleBuild" in script_text
    assert "Invoke-NuitkaBuild" in script_text
    # Sem [IO.Path]::GetRelativePath (incompatível com PS 5.1)
    assert "GetRelativePath" not in script_text

    # Testa Invoke-MacroConsolidation recursivo real em PS 5.1 usando env vars (zero interpolação ')
    proj = tmp_path / "proj"
    src_macros = proj / "macros"
    (src_macros / "RPG").mkdir(parents=True)
    (src_macros / "RPG" / "deep.macker.json").write_text("{}", encoding="utf-8")
    (src_macros / "RPG" / "combo.macker").write_text("{}", encoding="utf-8")
    (src_macros / "notes.json").write_text("{}", encoding="utf-8")
    (src_macros / "library_meta.json").write_text("{}", encoding="utf-8")
    dst_macros = tmp_path / "target_macros"

    env = {
        **os.environ,
        "MACKER_PS1_PATH": str(ps1_path),
        "MACKER_TEST_DST": str(dst_macros),
        "MACKER_TEST_PROJ": str(proj),
    }
    ps_cmd = (
        "$tokens = $null; $errs = $null; "
        "$ast = [System.Management.Automation.Language.Parser]::ParseFile("
        "$env:MACKER_PS1_PATH, [ref]$tokens, [ref]$errs); "
        "if ($errs -and $errs.Count -gt 0) { throw 'AST parse error' }; "
        "$fn = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Invoke-MacroConsolidation' }, $true); "
        "Invoke-Expression $fn.Extent.Text; "
        "$n = Invoke-MacroConsolidation -TargetMacrosDir $env:MACKER_TEST_DST -ProjectRootDir $env:MACKER_TEST_PROJ -IncludeAppDataLegacy $false -WriteInitMarker $true; "
        "Write-Output \"COUNT=$n\""
    )
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"{proc.stderr}\n{proc.stdout}"
    assert "COUNT=2" in proc.stdout
    assert (dst_macros / "RPG" / "deep.macker.json").is_file()
    assert (dst_macros / "RPG" / "combo.macker").is_file()
    assert not (dst_macros / "notes.json").exists()
    assert not (dst_macros / "library_meta.json").exists()

    # Testa Assert-NoPersonalMacrosInStage bloqueando library_meta.json
    stage = tmp_path / "stage_leak"
    stage.mkdir()
    (stage / "library_meta.json").write_text("{}", encoding="utf-8")
    env_leak = {
        **os.environ,
        "MACKER_PS1_PATH": str(ps1_path),
        "MACKER_TEST_STAGE": str(stage),
    }
    ps_leak = (
        "$tokens = $null; $errs = $null; "
        "$ast = [System.Management.Automation.Language.Parser]::ParseFile("
        "$env:MACKER_PS1_PATH, [ref]$tokens, [ref]$errs); "
        "$fn = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Assert-NoPersonalMacrosInStage' }, $true); "
        "Invoke-Expression $fn.Extent.Text; "
        "Assert-NoPersonalMacrosInStage -StageDir $env:MACKER_TEST_STAGE"
    )
    proc_leak = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_leak],
        capture_output=True,
        text=True,
        env=env_leak,
        timeout=30,
        check=False,
    )
    assert proc_leak.returncode != 0
    assert "library_meta.json" in (proc_leak.stderr + proc_leak.stdout)


def test_release_and_ci_workflows_define_concurrency_make_latest_scripts_lint_winget_check_and_no_quote_interpolation() -> None:
    release_text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "concurrency:" in release_text
    assert "cancel-in-progress: false" in release_text
    assert "ruff.exe check src tests scripts" in release_text
    assert "library_meta.json" in release_text
    assert 'Path("build/dist_onedir/Macker").is_dir()' in release_text or "onedir_dir.is_dir()" in release_text
    assert "generate_winget_manifests.py" in release_text
    assert "make_latest:" in release_text
    assert "prerelease:" in release_text
    assert "steps.release_meta.outputs.release_title" in release_text
    # Sem `import re` morto no passo Verify tag and version parity
    verify_block = release_text.split("Verify tag and version parity", 1)[1].split("Lint with ruff", 1)[0]
    assert "\n          import re\n" not in verify_block

    ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "ruff check src tests scripts" in ci_text
    assert "r'$tmpIco'" not in ci_text
    assert "sys.argv[1]" in ci_text

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["tool"]["ruff"]["src"] == ["src", "tests", "scripts"]

    # Zero interpolação insegura de caminho entre aspas simples nos 3 arquivos de teste
    for rel in (
        "tests/test_v3_installer_assets.py",
        "tests/test_build_optimization.py",
        "tests/test_phase5_audit.py",
    ):
        txt = (ROOT / rel).read_text(encoding="utf-8")
        assert "f\"'{ps1_path}'\"" not in txt, f"Interpolação insegura em {rel}"
        assert "'{macker_dir}'" not in txt, f"Interpolação insegura em {rel}"
