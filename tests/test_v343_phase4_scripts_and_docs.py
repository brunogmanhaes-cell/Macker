"""Testes de regressão da Fase 4 (v3.4.3): measure_build SemVer, isolamento benchmark e docs/."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from macker.core.app_paths import get_default_macros_dir_for_mode, get_user_data_dir
from macker.core.library import clear_default_macros_dir_cache, get_default_macros_dir

ROOT = Path(__file__).resolve().parents[1]


def _load_measure_build() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "measure_build_v343", ROOT / "scripts" / "measure_build.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_measure_build_sorts_semver_numerically_and_isolates_benchmark_data_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mb = _load_measure_build()

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "Macker-Setup-v3.4.0-win64.exe").write_bytes(b"0" * 10)
    (dist / "Macker-Setup-v3.10.0-win64.exe").write_bytes(b"1" * 20)
    (dist / "Macker-Portable-v3.4.0-win64.zip").write_bytes(b"2" * 30)
    (dist / "Macker-Portable-v3.10.0-win64.zip").write_bytes(b"3" * 40)

    artifacts = mb._discover_dist_artifacts(dist, preferred_version="9.9.9")
    assert Path(artifacts["setup_exe"]["path"]).name == "Macker-Setup-v3.10.0-win64.exe"
    assert artifacts["setup_exe"]["bytes"] == 20
    assert Path(artifacts["portable_zip"]["path"]).name == "Macker-Portable-v3.10.0-win64.zip"
    assert artifacts["portable_zip"]["bytes"] == 40
    assert artifacts["dist_total"]["bytes"] == 60
    assert artifacts["dist_total"]["all_files_bytes"] == 100

    # Help deve apontar para python -m macker.main
    help_text = " ".join(mb._build_parser().format_help().split())
    assert "python -m macker.main" in help_text

    # Isolamento via MACKER_BENCHMARK_DATA_DIR
    iso_dir = tmp_path / "bench_iso"
    monkeypatch.setenv("MACKER_BENCHMARK_DATA_DIR", str(iso_dir))
    clear_default_macros_dir_cache()
    try:
        assert get_user_data_dir() == iso_dir
        assert get_default_macros_dir_for_mode() == iso_dir / "macros"
        assert get_default_macros_dir() == iso_dir / "macros"
    finally:
        clear_default_macros_dir_cache()


def test_landing_page_media_link_bench_note_aria_i18n_and_strict_repo_allowlist() -> None:
    import struct

    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "docs" / "app.js").read_text(encoding="utf-8")
    assets = ROOT / "docs" / "assets"

    # Logo original (sem barra azul inferior)
    logo_svg = (assets / "macker-logo.svg").read_text(encoding="utf-8")
    assert "#18181B" in logo_svg
    assert "#EF4444" in logo_svg
    assert "#3B82F6" not in logo_svg

    # Título H1 solicitado
    assert "Melhor Macro &amp; Auto Clicker disponível" in html

    # Sem link relativo quebrado para o guia interno e usando screenshots bilíngues HiDPI 16:9
    assert 'href="./MEDIA_CAPTURE_GUIDE.md"' not in html
    for stem in ("preview-timeline", "preview-clicker", "preview-themes"):
        for lang in ("pt", "en"):
            png_path = assets / f"{stem}-{lang}.png"
            assert png_path.is_file(), f"Screenshot ausente: {png_path}"
            raw = png_path.read_bytes()
            assert raw[:8] == b"\x89PNG\r\n\x1a\n"
            w, h = struct.unpack(">II", raw[16:24])
            assert w >= 1920 and h >= 1080 and w * 9 == h * 16, (
                f"{png_path.name} deve ser >=1920x1080 (16:9), obtido {w}x{h}"
            )
    for stem in ("preview-pip", "preview-pip-clicker-normal", "preview-pip-clicker-fast"):
        for lang in ("pt", "en"):
            png_path = assets / f"{stem}-{lang}.png"
            assert png_path.is_file(), f"Screenshot PiP ausente: {png_path}"
            raw = png_path.read_bytes()
            assert raw[:8] == b"\x89PNG\r\n\x1a\n"
            w, _ = struct.unpack(">II", raw[16:24])
            assert w >= 1000, f"{png_path.name} deve ter largura >=1000, obtido {w}"
    for lang in ("pt", "en"):
        png_path = assets / f"preview-palette-{lang}.png"
        assert png_path.is_file(), f"Screenshot palette ausente: {png_path}"
        raw = png_path.read_bytes()
        assert raw[:8] == b"\x89PNG\r\n\x1a\n"
        w, _ = struct.unpack(">II", raw[16:24])
        assert w >= 1400, f"{png_path.name} deve ter largura >=1400, obtido {w}"

    # Troca dinâmica PT/EN das imagens e do PiP por ritmo
    assert "data-src-pt" in html and "data-src-en" in html
    assert "data-src-normal-pt" in html and "data-src-fast-en" in html
    assert "img[data-src-pt][data-src-en]" in js
    assert 'getElementById("demo-pip-img")' in js

    # Zero textos de slop/jargão interno na página pública
    for forbidden in (
        "100% desenvolvido com IA",
        "100% AI-built",
        "auditoria técnica",
        "technical audits",
        "GPL-3.0 auditável",
        "Mockups vetoriais",
        "non---quick",
        "Valores marcados como —",
        "1920x1080",
        "1920×1080",
        "2560x1440",
        "2880x1620",
        "QHD",
        "4K",
        "alta qualidade",
        "Capturas reais da versão atual",
    ):
        assert forbidden not in html, f"Texto proibido em index.html: {forbidden}"
        assert forbidden not in js, f"Texto proibido em app.js: {forbidden}"

    # i18n de alt do logotipo e aria-label do nav
    assert 'data-i18n-alt="brand.logo.alt"' in html
    assert 'data-i18n-aria-label="nav.main.aria"' in html
    assert "data-i18n-aria-label" in js
    pt_block = js.split('"pt-BR": {', 1)[1].split('"en-US": {', 1)[0]
    en_block = js.split('"en-US": {', 1)[1].split("};", 1)[0]
    for key in ("brand.logo.alt", "nav.main.aria"):
        assert f'"{key}"' in pt_block
        assert f'"{key}"' in en_block

    # Allowlist estrita do repositório e atualização dinâmica do comando Get-FileHash
    assert 'startsWith("https://github.com/brunogmanhaes-cell/Macker/")' in js
    assert 'id="sha256-cmd"' in html
    assert 'getElementById("sha256-cmd")' in js
    # Não sobrescreve metadata com string vazia
    assert "if (setupText)" in js or "if (setupMetaText)" in js

    # Prévia visual interativa de Macro (WASD + mouse) e Auto Clicker
    for token in (
        'id="interactive-demo"',
        'id="demo-macro-toggle"',
        'id="demo-clicker-toggle"',
        'id="demo-key-w"',
        'id="demo-key-a"',
        'id="demo-key-s"',
        'id="demo-key-d"',
        'id="demo-macro-cursor"',
        'id="demo-clicker-cursor"',
    ):
        assert token in html, f"Token de demo ausente em index.html: {token}"
    css = (ROOT / "docs" / "styles.css").read_text(encoding="utf-8")
    assert ".keycap.is-pressed" in css
    assert "@keyframes clickRipple" in css

    # Lightbox de imagem em tela cheia e seletor de ritmo estilizado em azul Macker
    for token in (
        'id="image-lightbox"',
        'id="lightbox-img"',
        'id="lightbox-close"',
        'data-zoomable="true"',
    ):
        assert token in html, f"Token de lightbox ausente em index.html: {token}"
    assert "initLightbox" in js
    assert ".speed-btn[aria-pressed=\"true\"]" in css
    assert "#3B82F6" in css
    assert "flex-direction: column;" in css
