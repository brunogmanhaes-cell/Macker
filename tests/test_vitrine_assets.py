"""Testes dos assets de vitrine, README bilíngue, governança e OpenGraph."""

from __future__ import annotations

import re
import struct
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _read_app_version() -> str:
    content = (ROOT / "src" / "macker" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', content, re.MULTILINE)
    assert match is not None, "Não foi possível ler __version__ em src/macker/__init__.py"
    return match.group(1).strip()


def _extract_local_refs(markdown_text: str) -> list[str]:
    refs: list[str] = []
    # Ignora blocos de código cercados para evitar falsos positivos em snippets
    without_fences = re.sub(r"```.*?```", "", markdown_text, flags=re.DOTALL)

    # Links e imagens Markdown: [texto](alvo) e ![alt](alvo)
    for match in re.finditer(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)", without_fences):
        refs.append(match.group(1).strip("<>"))

    # Tags HTML <img src="...">
    for match in re.finditer(r'<img\s+[^>]*src=["\']([^"\']+)["\']', without_fences, re.IGNORECASE):
        refs.append(match.group(1).strip())

    local_refs: list[str] = []
    for raw in refs:
        if raw.startswith(("http://", "https://", "mailto:", "tel:", "data:", "#")):
            continue
        cleaned = raw.split("#", 1)[0].split("?", 1)[0].strip()
        if cleaned:
            local_refs.append(cleaned)
    return local_refs


class _MetaCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta_by_property: dict[str, str] = {}
        self.meta_by_name: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "meta":
            return
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        prop = attr_map.get("property", "").strip().lower()
        name = attr_map.get("name", "").strip().lower()
        content = attr_map.get("content", "")
        if prop:
            self.meta_by_property[prop] = content
        if name:
            self.meta_by_name[name] = content

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


def test_social_preview_png_exists_and_is_1280x640() -> None:
    png_path = ROOT / "docs" / "assets" / "social-preview.png"
    assert png_path.is_file(), f"Social preview ausente: {png_path}"
    raw = png_path.read_bytes()
    assert len(raw) > 20_000, f"Social preview pequeno demais: {len(raw)} bytes"
    assert raw[:8] == PNG_SIGNATURE, "Assinatura PNG inválida em social-preview.png"
    width, height = struct.unpack(">II", raw[16:24])
    assert (width, height) == (1280, 640), f"Esperado 1280x640, obtido {width}x{height}"


def test_readme_and_readme_en_have_no_broken_local_links_and_match_version() -> None:
    version = _read_app_version()
    expected_tag = f"v{version}"

    readme_pt = ROOT / "README.md"
    readme_en = ROOT / "README.en.md"
    assert readme_pt.is_file(), "README.md ausente"
    assert readme_en.is_file(), "README.en.md ausente"

    pt_text = readme_pt.read_text(encoding="utf-8")
    en_text = readme_en.read_text(encoding="utf-8")

    # Cross-links PT <-> EN
    assert "README.en.md" in pt_text, "README.md deve apontar para README.en.md"
    assert "README.md" in en_text, "README.en.md deve apontar para README.md"

    for doc_path, text in ((readme_pt, pt_text), (readme_en, en_text)):
        assert expected_tag in text, f"{doc_path.name} deve mencionar {expected_tag}"
        for stale in ("v3.4.0", "98+ testes", "98+ tests"):
            assert stale not in text, f"{doc_path.name} contém texto obsoleto: {stale}"

        for ref in _extract_local_refs(text):
            target = (doc_path.parent / ref).resolve()
            assert target.exists(), f"Link local quebrado em {doc_path.name}: {ref}"


def test_github_templates_and_governance_docs_are_valid() -> None:
    files = (
        ROOT / ".github" / "ISSUE_TEMPLATE" / "bug_report.yml",
        ROOT / ".github" / "ISSUE_TEMPLATE" / "feature_request.yml",
        ROOT / ".github" / "ISSUE_TEMPLATE" / "config.yml",
        ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md",
        ROOT / "SECURITY.md",
        ROOT / "CONTRIBUTING.md",
    )

    texts: dict[str, str] = {}
    for path in files:
        assert path.is_file(), f"Arquivo de governança ausente: {path}"
        raw = path.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM proibido em {path}"
        assert b"\r\n" not in raw, f"CRLF proibido em {path}"
        assert b"\t" not in raw, f"Tabulação proibida em {path}"
        text = raw.decode("utf-8")
        assert len(text.strip()) > 0, f"Arquivo vazio: {path}"
        texts[path.name] = text

    for form_name in ("bug_report.yml", "feature_request.yml"):
        assert "name:" in texts[form_name], f"{form_name} sem chave name:"
        assert "body:" in texts[form_name], f"{form_name} sem chave body:"

    assert "blank_issues_enabled: false" in texts["config.yml"]
    assert "contact_links:" in texts["config.yml"]


def test_docs_index_has_opengraph_and_twitter_meta_tags() -> None:
    html_path = ROOT / "docs" / "index.html"
    collector = _MetaCollector()
    collector.feed(html_path.read_text(encoding="utf-8"))

    og = collector.meta_by_property
    tw = collector.meta_by_name

    assert og.get("og:type") == "website"
    assert og.get("og:url") == "https://brunogmanhaes-cell.github.io/Macker/"
    assert og.get("og:title", "").strip() != ""
    assert og.get("og:description", "").strip() != ""
    assert og.get("og:image", "").endswith("/assets/social-preview.png")
    assert og.get("og:image:type") == "image/png"
    assert og.get("og:image:width") == "1280"
    assert og.get("og:image:height") == "640"

    assert tw.get("twitter:card") == "summary_large_image"
    assert tw.get("twitter:title", "").strip() != ""
    assert tw.get("twitter:description", "").strip() != ""
    assert tw.get("twitter:image", "").endswith("/assets/social-preview.png")


def test_generate_social_preview_uses_no_pillow() -> None:
    script_path = ROOT / "scripts" / "generate_social_preview.py"
    assert script_path.is_file(), f"Script ausente: {script_path}"
    source = script_path.read_text(encoding="utf-8")
    assert "import PIL" not in source, "Pillow não é permitido em generate_social_preview.py"
    assert "from PIL" not in source, "Pillow não é permitido em generate_social_preview.py"
