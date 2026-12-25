"""Testes de regressão da Fase 1 (v3.4.3): LICENSE ASCII, NOTICE_ENUS e macker.iss bilíngue."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_license_is_pure_ascii_for_inno_setup_and_macker_iss_cleans_app_dir_and_supports_en_us() -> None:
    # 1. LICENSE em ASCII puro (LF, sem BOM) compatível com Inno Setup 6
    lic_raw = (ROOT / "LICENSE").read_bytes()
    assert not lic_raw.startswith(b"\xef\xbb\xbf"), "LICENSE não deve ter UTF-8 BOM"
    assert b"\r" not in lic_raw, "LICENSE deve usar LF puro"
    lic_text = lic_raw.decode("ascii")
    assert "GNU GENERAL PUBLIC LICENSE" in lic_text
    assert "Version 3" in lic_text

    # 2. installer/NOTICE_ENUS.txt com UTF-8 BOM
    notice_en = ROOT / "installer" / "NOTICE_ENUS.txt"
    assert notice_en.is_file(), "installer/NOTICE_ENUS.txt deve existir"
    notice_raw = notice_en.read_bytes()
    assert notice_raw.startswith(b"\xef\xbb\xbf"), "NOTICE_ENUS.txt deve ser UTF-8 com BOM"
    notice_text = notice_raw.decode("utf-8-sig")
    assert "Macker" in notice_text and "SendInput" in notice_text

    # 3. installer/macker.iss com UTF-8 BOM, limpeza de {app}, idiomas e [CustomMessages]
    iss_path = ROOT / "installer" / "macker.iss"
    iss_raw = iss_path.read_bytes()
    assert iss_raw.startswith(b"\xef\xbb\xbf"), "macker.iss deve ser UTF-8 com BOM"
    iss_text = iss_raw.decode("utf-8-sig")

    assert "[UninstallDelete]" in iss_text
    assert 'Type: files; Name: "{app}\\installed.manifest"' in iss_text
    assert "RemoveDir(ExpandConstant('{app}'))" in iss_text
    assert "IsAdminInstallMode()" in iss_text
    assert "CustomMessage('UninstallPurgePrompt')" in iss_text
    assert "CustomMessage('UninstallAdminNote')" in iss_text

    # Sem InfoBeforeFile global em [Setup]; vinculado por idioma em [Languages]
    setup_match = re.search(r"\[Setup\](.*?)(?=^\[|\Z)", iss_text, re.DOTALL | re.MULTILINE)
    assert setup_match is not None
    assert "InfoBeforeFile=" not in setup_match.group(1)

    langs_match = re.search(r"\[Languages\](.*?)(?=^\[|\Z)", iss_text, re.DOTALL | re.MULTILINE)
    assert langs_match is not None
    langs_block = langs_match.group(1)
    assert 'Name: "brazilianportuguese"' in langs_block and 'InfoBeforeFile: "NOTICE_PTBR.txt"' in langs_block
    assert 'Name: "english"' in langs_block and 'InfoBeforeFile: "NOTICE_ENUS.txt"' in langs_block

    # Paridade 100% de chaves em [CustomMessages]
    cm_match = re.search(r"\[CustomMessages\](.*?)(?=^\[|\Z)", iss_text, re.DOTALL | re.MULTILINE)
    assert cm_match is not None, "[CustomMessages] deve existir em macker.iss"
    pt_keys: set[str] = set()
    en_keys: set[str] = set()
    for line in cm_match.group(1).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        if stripped.startswith("brazilianportuguese."):
            pt_keys.add(stripped.split("=", 1)[0].split(".", 1)[1].strip())
        elif stripped.startswith("english."):
            en_keys.add(stripped.split("=", 1)[0].split(".", 1)[1].strip())
    assert pt_keys == en_keys, f"Chaves divergentes em [CustomMessages]: {pt_keys ^ en_keys}"
    for expected in (
        "TaskDesktopIcon",
        "GroupAdditionalIcons",
        "TaskAssocMacker",
        "GroupWindowsIntegration",
        "TaskContextJson",
        "IconUninstall",
        "MacroFileType",
        "ContextOpenWithMacker",
        "RunLaunchMacker",
        "UninstallPurgePrompt",
        "UninstallAdminNote",
    ):
        assert expected in pt_keys, f"Chave ausente em [CustomMessages]: {expected}"

    # {cm:...} usado nas seções localizáveis
    for token in (
        "{cm:TaskDesktopIcon}",
        "{cm:GroupAdditionalIcons}",
        "{cm:TaskAssocMacker}",
        "{cm:GroupWindowsIntegration}",
        "{cm:TaskContextJson}",
        "{cm:IconUninstall}",
        "{cm:MacroFileType}",
        "{cm:ContextOpenWithMacker}",
        "{cm:RunLaunchMacker}",
    ):
        assert token in iss_text, f"Token {token} não utilizado em macker.iss"
