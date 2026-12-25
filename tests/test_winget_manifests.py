"""Tests for the pure-stdlib WinGet 1.6.0 manifest generator and validator."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "generate_winget_manifests.py"
ISS_PATH = REPO_ROOT / "installer" / "macker.iss"

SAMPLE_SHA_LOWER = "a1b2c3d4" * 8
SAMPLE_SHA_UPPER = SAMPLE_SHA_LOWER.upper()


def _load_generator_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_winget_manifests", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _extract_iss_app_id(iss_path: Path) -> str:
    content = iss_path.read_bytes().decode("utf-8-sig")
    match = re.search(r"^\s*AppId\s*=\s*(.+?)\s*$", content, re.MULTILINE)
    assert match is not None, f"AppId not found in {iss_path}"
    raw_app_id = match.group(1).strip()
    # Inno Setup escapes only literal '{' as '{{' (NOT '}').
    if raw_app_id.startswith("{{"):
        return "{" + raw_app_id[2:]
    return raw_app_id


def test_winget_generator_produces_valid_1_6_0_four_file_manifests(tmp_path: Path) -> None:
    mod = _load_generator_module()
    version = "3.4.0"
    out_dir = tmp_path / "manifests" / "m" / "Macker" / "Macker" / version

    written = mod.generate_winget_manifests(version, SAMPLE_SHA_LOWER, out_dir)
    expected_names = {
        "Macker.Macker.yaml",
        "Macker.Macker.installer.yaml",
        "Macker.Macker.locale.en-US.yaml",
        "Macker.Macker.locale.pt-BR.yaml",
    }
    assert {p.name for p in written} == expected_names
    assert all(p.is_file() for p in written)

    errors = mod.validate_winget_manifests(out_dir, expected_version=version)
    assert errors == []

    version_text = (out_dir / "Macker.Macker.yaml").read_text(encoding="utf-8")
    assert "ManifestType: version" in version_text
    assert "DefaultLocale: en-US" in version_text
    assert "ManifestVersion: 1.6.0" in version_text
    assert "winget-manifest.version.1.6.0.schema.json" in version_text

    installer_text = (out_dir / "Macker.Macker.installer.yaml").read_text(encoding="utf-8")
    expected_url = (
        f"https://github.com/brunogmanhaes-cell/Macker/releases/download/v{version}/"
        f"Macker-Setup-v{version}-win64.exe"
    )
    assert "ManifestType: installer" in installer_text
    assert "InstallerType: inno" in installer_text
    assert "UpgradeBehavior: install" in installer_text
    assert "Silent: /VERYSILENT /SUPPRESSMSGBOXES /NORESTART" in installer_text
    assert "SilentWithProgress: /SILENT /SUPPRESSMSGBOXES /NORESTART" in installer_text
    assert "Scope: user" in installer_text
    assert "Custom: /CURRENTUSER" in installer_text
    assert "Scope: machine" in installer_text
    assert "Custom: /ALLUSERS" in installer_text
    assert installer_text.count(f"InstallerUrl: {expected_url}") == 2
    assert installer_text.count(f"InstallerSha256: {SAMPLE_SHA_UPPER}") == 2

    en_text = (out_dir / "Macker.Macker.locale.en-US.yaml").read_text(encoding="utf-8")
    assert "ManifestType: defaultLocale" in en_text
    assert "PackageLocale: en-US" in en_text
    assert "License: GPL-3.0" in en_text
    assert f"ReleaseNotesUrl: https://github.com/brunogmanhaes-cell/Macker/releases/tag/v{version}" in en_text

    pt_text = (out_dir / "Macker.Macker.locale.pt-BR.yaml").read_text(encoding="utf-8")
    assert "ManifestType: locale" in pt_text
    assert "PackageLocale: pt-BR" in pt_text
    assert "License: GPL-3.0" in pt_text
    assert "Gravador de macros" in pt_text


def test_winget_validator_rejects_invalid_sha256_mismatched_version_and_wrong_url(
    tmp_path: Path,
) -> None:
    mod = _load_generator_module()
    version = "3.4.0"

    # Case 1: lowercase / invalid SHA-256
    bad_sha_dir = tmp_path / "bad_sha"
    mod.generate_winget_manifests(version, SAMPLE_SHA_UPPER, bad_sha_dir)
    inst_path = bad_sha_dir / "Macker.Macker.installer.yaml"
    inst_path.write_text(
        inst_path.read_text(encoding="utf-8").replace(SAMPLE_SHA_UPPER, "deadbeef"),
        encoding="utf-8",
        newline="\n",
    )
    sha_errors = mod.validate_winget_manifests(bad_sha_dir, expected_version=version)
    assert any("InstallerSha256" in err for err in sha_errors)

    # Case 2: mismatched version across manifests
    bad_ver_dir = tmp_path / "bad_ver"
    mod.generate_winget_manifests(version, SAMPLE_SHA_UPPER, bad_ver_dir)
    ver_path = bad_ver_dir / "Macker.Macker.locale.pt-BR.yaml"
    ver_path.write_text(
        ver_path.read_text(encoding="utf-8").replace(
            f"PackageVersion: {version}", "PackageVersion: 9.9.9"
        ),
        encoding="utf-8",
        newline="\n",
    )
    ver_errors = mod.validate_winget_manifests(bad_ver_dir, expected_version=version)
    assert any("PackageVersion" in err for err in ver_errors)

    # Case 3: wrong / non-HTTPS InstallerUrl
    bad_url_dir = tmp_path / "bad_url"
    mod.generate_winget_manifests(version, SAMPLE_SHA_UPPER, bad_url_dir)
    url_path = bad_url_dir / "Macker.Macker.installer.yaml"
    url_path.write_text(
        url_path.read_text(encoding="utf-8").replace(
            "https://github.com/brunogmanhaes-cell/Macker/releases/download/",
            "http://example.invalid/downloads/",
        ),
        encoding="utf-8",
        newline="\n",
    )
    url_errors = mod.validate_winget_manifests(bad_url_dir, expected_version=version)
    assert any("InstallerUrl" in err for err in url_errors)

    # Case 4: missing file + wrong License + CRLF + BOM + tab
    bad_hygiene_dir = tmp_path / "bad_hygiene"
    mod.generate_winget_manifests(version, SAMPLE_SHA_UPPER, bad_hygiene_dir)
    (bad_hygiene_dir / "Macker.Macker.locale.pt-BR.yaml").unlink()
    en_path = bad_hygiene_dir / "Macker.Macker.locale.en-US.yaml"
    raw_en = en_path.read_bytes().replace(b"GPL-3.0", b"MIT").replace(b"\n", b"\r\n")
    en_path.write_bytes(b"\xef\xbb\xbf" + raw_en + b"\t")
    hygiene_errors = mod.validate_winget_manifests(bad_hygiene_dir, expected_version=version)
    assert any("Missing required manifest file" in err for err in hygiene_errors)
    assert any("BOM" in err for err in hygiene_errors)
    assert any("LF" in err for err in hygiene_errors)
    assert any("tab" in err.lower() for err in hygiene_errors)
    assert any("License" in err for err in hygiene_errors)

    # Case 5: swapped (Scope, Custom) pair must be rejected
    bad_pair_dir = tmp_path / "bad_pair"
    mod.generate_winget_manifests(version, SAMPLE_SHA_UPPER, bad_pair_dir)
    pair_path = bad_pair_dir / "Macker.Macker.installer.yaml"
    pair_text = (
        pair_path.read_text(encoding="utf-8")
        .replace("Custom: /CURRENTUSER", "Custom: __SWAP__")
        .replace("Custom: /ALLUSERS", "Custom: /CURRENTUSER")
        .replace("Custom: __SWAP__", "Custom: /ALLUSERS")
    )
    pair_path.write_text(pair_text, encoding="utf-8", newline="\n")
    pair_errors = mod.validate_winget_manifests(bad_pair_dir, expected_version=version)
    assert any("Scope" in err or "Custom" in err for err in pair_errors)


def test_winget_manifests_utf8_no_bom_lf_no_tabs_and_inno_product_code_matches_iss(
    tmp_path: Path,
) -> None:
    mod = _load_generator_module()
    app_id = _extract_iss_app_id(ISS_PATH)
    expected_product_code = f"{app_id}_is1"
    assert mod.PRODUCT_CODE == expected_product_code

    out_dir = tmp_path / "out"
    written = mod.generate_winget_manifests("3.4.0", SAMPLE_SHA_UPPER, out_dir)
    for manifest_path in written:
        raw = manifest_path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"Unexpected BOM in {manifest_path.name}"
        assert b"\r" not in raw, f"Unexpected CR in {manifest_path.name}"
        text = raw.decode("utf-8")
        assert "\t" not in text, f"Unexpected TAB in {manifest_path.name}"
        assert text.endswith("\n")

    installer_text = (out_dir / "Macker.Macker.installer.yaml").read_text(encoding="utf-8")
    assert f"ProductCode: '{expected_product_code}'" in installer_text

    # Also verify installer.iss OutputBaseFilename and AppPublisher remain aligned.
    iss_text = ISS_PATH.read_text(encoding="utf-8")
    assert "OutputBaseFilename=Macker-Setup-v{#AppVersion}-win64" in iss_text
    assert f"AppPublisher={mod.PUBLISHER}" in iss_text
    assert f"AppPublisherURL={mod.REPO_URL}" in iss_text


def test_winget_generator_reads_sidecar_sha256_file_generated_by_build_ps1(
    tmp_path: Path,
) -> None:
    mod = _load_generator_module()

    # Exact format emitted by Write-Sha256Sidecar in build_exe.ps1:
    # "$hash  $fileName" | Set-Content -Path $shaPath -Encoding ascii
    sidecar = tmp_path / "Macker-Setup-v3.4.0-win64.exe.sha256"
    sidecar.write_bytes(f"{SAMPLE_SHA_LOWER}  Macker-Setup-v3.4.0-win64.exe\r\n".encode("ascii"))

    parsed = mod.parse_sha256_sidecar(sidecar)
    assert parsed == SAMPLE_SHA_UPPER

    # Invalid sidecars must raise ValueError.
    empty_sidecar = tmp_path / "empty.sha256"
    empty_sidecar.write_text("\n", encoding="utf-8")
    with pytest.raises(ValueError):
        mod.parse_sha256_sidecar(empty_sidecar)

    invalid_sidecar = tmp_path / "invalid.sha256"
    invalid_sidecar.write_text("not-a-hash  Macker-Setup-v3.4.0-win64.exe\n", encoding="utf-8")
    with pytest.raises(ValueError):
        mod.parse_sha256_sidecar(invalid_sidecar)

    # End-to-end CLI invocation with --sha256-file and --validate.
    out_dir = tmp_path / "cli_out"
    exit_code = mod.main(
        [
            "--version",
            "3.4.0",
            "--sha256-file",
            str(sidecar),
            "--output-dir",
            str(out_dir),
            "--validate",
        ]
    )
    assert exit_code == 0
    assert mod.validate_winget_manifests(out_dir, expected_version="3.4.0") == []
    assert f"InstallerSha256: {SAMPLE_SHA_UPPER}" in (
        out_dir / "Macker.Macker.installer.yaml"
    ).read_text(encoding="utf-8")
