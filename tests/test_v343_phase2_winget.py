"""Testes de regressão da Fase 2 (v3.4.3): WinGet sem Commands, pareamento Scope/Custom e ProductCode real."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "scripts" / "generate_winget_manifests.py"
ISS_PATH = ROOT / "installer" / "macker.iss"
SAMPLE_SHA = "A1B2C3D4" * 8


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_winget_v343", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _real_inno_app_id(iss_path: Path) -> str:
    text = iss_path.read_bytes().decode("utf-8-sig")
    match = re.search(r"^\s*AppId\s*=\s*(.+?)\s*$", text, re.MULTILINE)
    assert match is not None
    raw = match.group(1).strip()
    # Inno Setup escapa apenas '{' como '{{' (não escapa '}').
    if raw.startswith("{{"):
        return "{" + raw[2:]
    return raw


def test_winget_manifests_omit_commands_pair_scope_custom_per_entry_and_match_real_inno_product_code(
    tmp_path: Path,
) -> None:
    mod = _load_generator()
    expected_product_code = f"{_real_inno_app_id(ISS_PATH)}_is1"
    assert expected_product_code == "{8F4C2A9E-7B31-4E6D-A512-9C7D1E4F8301}}_is1"
    assert mod.PRODUCT_CODE == expected_product_code

    version = "3.4.3"
    out_dir = tmp_path / "manifests"
    mod.generate_winget_manifests(version, SAMPLE_SHA, out_dir)
    assert mod.validate_winget_manifests(out_dir, expected_version=version) == []

    inst_path = out_dir / "Macker.Macker.installer.yaml"
    inst_text = inst_path.read_text(encoding="utf-8")
    assert "Commands:" not in inst_text
    assert "FileExtensions:\n- macker\n" in inst_text
    assert inst_text.count("- macker") == 1
    assert f"ProductCode: '{expected_product_code}'" in inst_text

    # Inverter /CURRENTUSER <-> /ALLUSERS entre user e machine DEVE falhar
    swapped = (
        inst_text.replace("Custom: /CURRENTUSER", "Custom: __TMP__")
        .replace("Custom: /ALLUSERS", "Custom: /CURRENTUSER")
        .replace("Custom: __TMP__", "Custom: /ALLUSERS")
    )
    swapped_dir = tmp_path / "swapped"
    mod.generate_winget_manifests(version, SAMPLE_SHA, swapped_dir)
    (swapped_dir / "Macker.Macker.installer.yaml").write_text(
        swapped, encoding="utf-8", newline="\n"
    )
    swap_errs = mod.validate_winget_manifests(swapped_dir, expected_version=version)
    assert any("Scope" in e or "Custom" in e or "pair" in e.lower() for e in swap_errs), swap_errs

    # Architecture errada dentro de um bloco DEVE falhar
    bad_arch_dir = tmp_path / "bad_arch"
    mod.generate_winget_manifests(version, SAMPLE_SHA, bad_arch_dir)
    (bad_arch_dir / "Macker.Macker.installer.yaml").write_text(
        inst_text.replace("- Architecture: x64", "- Architecture: arm64", 1),
        encoding="utf-8",
        newline="\n",
    )
    arch_errs = mod.validate_winget_manifests(bad_arch_dir, expected_version=version)
    assert any("Architecture" in e for e in arch_errs), arch_errs

    # DisplayName divergente DEVE falhar
    bad_disp_dir = tmp_path / "bad_disp"
    mod.generate_winget_manifests(version, SAMPLE_SHA, bad_disp_dir)
    (bad_disp_dir / "Macker.Macker.installer.yaml").write_text(
        inst_text.replace(f"DisplayName: Macker {version}", "DisplayName: Other App"),
        encoding="utf-8",
        newline="\n",
    )
    disp_errs = mod.validate_winget_manifests(bad_disp_dir, expected_version=version)
    assert any("DisplayName" in e for e in disp_errs), disp_errs
