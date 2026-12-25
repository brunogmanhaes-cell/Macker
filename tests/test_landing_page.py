from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = REPO_ROOT / "docs"
INDEX_HTML = DOCS_DIR / "index.html"
STYLES_CSS = DOCS_DIR / "styles.css"
APP_JS = DOCS_DIR / "app.js"
NOJEKYLL = DOCS_DIR / ".nojekyll"
PAGES_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "pages.yml"

EXPECTED_RELEASE_URL = "https://github.com/brunogmanhaes-cell/Macker/releases/latest"


class _HtmlInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.has_meta_charset = False
        self.has_meta_viewport = False
        self.tags: list[str] = []
        self.h1_count = 0
        self.ids: set[str] = set()
        self.imgs: list[dict[str, str | None]] = []
        self.links: list[dict[str, str | None]] = []
        self.anchors: list[dict[str, str | None]] = []
        self.scripts: list[dict[str, str | None]] = []
        self.lang_buttons: set[str] = set()
        self.i18n_keys: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map: dict[str, str | None] = {k.lower(): v for k, v in attrs}
        t = tag.lower()
        self.tags.append(t)

        el_id = attr_map.get("id")
        if el_id:
            self.ids.add(el_id)

        if t == "html":
            self.html_lang = attr_map.get("lang")
        elif t == "meta":
            if attr_map.get("charset"):
                self.has_meta_charset = True
            if (attr_map.get("name") or "").lower() == "viewport":
                self.has_meta_viewport = True
        elif t == "h1":
            self.h1_count += 1
        elif t == "img":
            self.imgs.append(attr_map)
        elif t == "link":
            self.links.append(attr_map)
        elif t == "a":
            self.anchors.append(attr_map)
        elif t == "script":
            self.scripts.append(attr_map)
        elif t == "button" and attr_map.get("data-lang-switch"):
            self.lang_buttons.add(str(attr_map["data-lang-switch"]))

        i18n_key = attr_map.get("data-i18n")
        if i18n_key:
            self.i18n_keys.append(i18n_key)
        i18n_alt = attr_map.get("data-i18n-alt")
        if i18n_alt:
            self.i18n_keys.append(i18n_alt)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


def _parse_index() -> _HtmlInspector:
    inspector = _HtmlInspector()
    inspector.feed(INDEX_HTML.read_text(encoding="utf-8"))
    return inspector


def _is_external_url(url: str) -> bool:
    return bool(re.match(r"^(https?:)?//", url, flags=re.IGNORECASE))


def _resolve_local_ref(url: str) -> Path | None:
    stripped = url.split("#", 1)[0].split("?", 1)[0]
    if not stripped or _is_external_url(stripped):
        return None
    if stripped.startswith(("mailto:", "tel:", "data:", "javascript:")):
        return None
    return (DOCS_DIR / stripped).resolve()


def test_docs_structure_nojekyll_and_no_broken_relative_asset_links() -> None:
    assert NOJEKYLL.exists(), "docs/.nojekyll must exist to disable Jekyll"
    assert NOJEKYLL.stat().st_size == 0, "docs/.nojekyll should be empty"

    for required_file in (
        INDEX_HTML,
        STYLES_CSS,
        APP_JS,
        DOCS_DIR / "assets" / "macker-logo.svg",
        DOCS_DIR / "assets" / "shot-timeline.svg",
        DOCS_DIR / "assets" / "shot-themes.svg",
        DOCS_DIR / "assets" / "shot-pip.svg",
        DOCS_DIR / "MEDIA_CAPTURE_GUIDE.md",
    ):
        assert required_file.is_file(), f"Missing required file: {required_file}"

    inspector = _parse_index()

    refs: list[str] = []
    for link in inspector.links:
        if link.get("href"):
            refs.append(str(link["href"]))
    for script in inspector.scripts:
        if script.get("src"):
            refs.append(str(script["src"]))
    for img in inspector.imgs:
        if img.get("src"):
            refs.append(str(img["src"]))
    for anchor in inspector.anchors:
        if anchor.get("href"):
            refs.append(str(anchor["href"]))

    for ref in refs:
        if ref.startswith("#"):
            target_id = ref[1:]
            assert target_id, "Empty fragment href='#' is forbidden"
            assert target_id in inspector.ids, f"Broken anchor target: {ref}"
            continue
        if _is_external_url(ref):
            continue
        assert not ref.startswith("/"), (
            f"Local path must be relative (./...), not root-relative: {ref}"
        )
        assert ref.startswith("./"), (
            f"Local path should start with './' for GitHub Pages subpath safety: {ref}"
        )
        resolved = _resolve_local_ref(ref)
        assert resolved is not None and resolved.exists(), (
            f"Broken relative asset/file link: {ref}"
        )


def test_docs_has_no_blocking_external_cdn_dependencies() -> None:
    inspector = _parse_index()

    for link in inspector.links:
        rel = (link.get("rel") or "").lower()
        href = link.get("href") or ""
        if "stylesheet" in rel or "preload" in rel or "icon" in rel:
            assert not _is_external_url(href), (
                f"External blocking <link> dependency forbidden: {href}"
            )

    for script in inspector.scripts:
        src = script.get("src") or ""
        assert not _is_external_url(src), (
            f"External blocking <script> dependency forbidden: {src}"
        )

    for img in inspector.imgs:
        src = img.get("src") or ""
        assert not _is_external_url(src), f"External <img> CDN forbidden: {src}"

    css_text = STYLES_CSS.read_text(encoding="utf-8")
    assert not re.search(r"@import\s", css_text, flags=re.IGNORECASE), (
        "External @import in CSS is forbidden"
    )
    assert not re.search(
        r"url\(\s*['\"]?(https?:)?//", css_text, flags=re.IGNORECASE
    ), "External url(http...) in CSS is forbidden"
    assert ":focus-visible" in css_text
    assert "prefers-reduced-motion" in css_text


def test_docs_html_accessibility_bilingual_controls_and_valid_release_fallback() -> None:
    inspector = _parse_index()

    assert inspector.html_lang == "pt-BR"
    assert inspector.has_meta_charset
    assert inspector.has_meta_viewport
    assert inspector.h1_count == 1, f"Expected single <h1>, got {inspector.h1_count}"

    for semantic_tag in ("header", "main", "footer"):
        assert semantic_tag in inspector.tags, f"Missing semantic <{semantic_tag}>"

    assert len(inspector.imgs) >= 4
    for img in inspector.imgs:
        alt = img.get("alt")
        assert alt is not None and alt.strip() != "", (
            f"Every <img> must have non-empty alt text: {img}"
        )

    assert inspector.lang_buttons == {"pt-BR", "en-US"}
    assert len(inspector.i18n_keys) > 40

    # No href="#" anywhere
    for anchor in inspector.anchors:
        href = (anchor.get("href") or "").strip()
        assert href != "#", f"Placeholder href='#' is forbidden: {anchor}"

    # Static fallback download buttons must point to releases/latest
    anchor_by_id = {
        a["id"]: a.get("href") for a in inspector.anchors if a.get("id")
    }
    assert anchor_by_id.get("download-setup") == EXPECTED_RELEASE_URL
    assert anchor_by_id.get("download-portable") == EXPECTED_RELEASE_URL

    # Copyable winget command + benchmark placeholder IDs + required 10 sections
    html_text = INDEX_HTML.read_text(encoding="utf-8")
    assert "winget install Macker.Macker" in html_text
    assert "copy-winget" in inspector.ids

    for required_section_id in (
        "hero",
        "simultaneous-keys",
        "safe-focus",
        "autoclicker",
        "timeline-themes",
        "pip-profiles",
        "comparison",
        "benchmarks",
        "gallery",
        "transparency",
    ):
        assert required_section_id in inspector.ids, (
            f"Missing required section id='{required_section_id}'"
        )

    for bench_id in (
        "bench-timer-kernel-p99",
        "bench-timer-hybrid-p99",
        "bench-autoclicker-cps",
        "bench-autoclicker-cpu",
        "bench-scale-10k-schedule",
        "bench-scale-10k-ui",
    ):
        assert bench_id in inspector.ids, f"Missing benchmark placeholder id='{bench_id}'"

    # Every data-i18n key used in HTML must exist in both pt-BR and en-US dicts
    js_text = APP_JS.read_text(encoding="utf-8")
    pt_block = js_text.split('"pt-BR": {', 1)[1].split('"en-US": {', 1)[0]
    en_block = js_text.split('"en-US": {', 1)[1].split("};", 1)[0]
    for key in set(inspector.i18n_keys):
        assert f'"{key}"' in pt_block, f"Missing pt-BR translation for key '{key}'"
        assert f'"{key}"' in en_block, f"Missing en-US translation for key '{key}'"


def test_docs_js_handles_github_api_403_rate_limit_validates_https_and_avoids_innerhtml_xss() -> None:
    js_text = APP_JS.read_text(encoding="utf-8")

    # Zero unsafe DOM sinks
    assert "innerHTML" not in js_text, "innerHTML is forbidden in docs/app.js"
    assert "outerHTML" not in js_text, "outerHTML is forbidden in docs/app.js"
    assert "document.write" not in js_text, "document.write is forbidden in docs/app.js"
    assert "eval(" not in js_text, "eval() is forbidden in docs/app.js"

    # GitHub Releases API + timeout + abort + caching + fallback handling
    assert (
        "https://api.github.com/repos/brunogmanhaes-cell/Macker/releases/latest"
        in js_text
    )
    assert "AbortController" in js_text
    assert "5000" in js_text
    assert "sessionStorage" in js_text
    assert "localStorage" in js_text
    assert "response.ok" in js_text
    assert ".catch(" in js_text
    assert "try {" in js_text

    # Asset patterns and strict HTTPS GitHub URL validation
    assert "Macker-Setup-v" in js_text
    assert "Macker-Portable-v" in js_text
    assert 'startsWith("https://github.com/brunogmanhaes-cell/Macker/")' in js_text
    assert "textContent" in js_text

    # Verify both language storage and release caching are guarded by try/catch
    try_count = len(re.findall(r"\btry\s*\{", js_text))
    catch_count = len(re.findall(r"\bcatch\s*\(", js_text))
    assert try_count >= 4 and catch_count >= 4


def _parse_workflow_lines(text: str) -> dict[str, Any]:
    return {
        "text": text,
        "has_push_main": bool(
            re.search(r"push:\s*\n\s+branches:\s*\n\s+-\s*main\b", text)
        ),
        "has_docs_path": bool(re.search(r'-\s*"?docs/\*\*"?', text)),
        "has_workflow_path": bool(
            re.search(r'-\s*"?\.github/workflows/pages\.yml"?', text)
        ),
        "has_dispatch": "workflow_dispatch:" in text,
    }


def test_pages_workflow_yaml_targets_docs_and_minimal_permissions() -> None:
    assert PAGES_WORKFLOW.is_file(), "Missing .github/workflows/pages.yml"
    raw = PAGES_WORKFLOW.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "Workflow YAML must be UTF-8 without BOM"
    assert b"\t" not in raw, "Workflow YAML must not contain tab characters"

    text = raw.decode("utf-8")
    parsed = _parse_workflow_lines(text)
    assert parsed["has_push_main"]
    assert parsed["has_docs_path"]
    assert parsed["has_workflow_path"]
    assert parsed["has_dispatch"]

    # Minimal permissions only
    assert re.search(r"contents:\s*read\b", text)
    assert re.search(r"pages:\s*write\b", text)
    assert re.search(r"id-token:\s*write\b", text)
    assert not re.search(r"contents:\s*write\b", text)
    assert not re.search(r"permissions:\s*write-all\b", text)

    # Concurrency guard
    assert re.search(r"concurrency:\s*\n\s+group:\s*pages\b", text)
    assert re.search(r"cancel-in-progress:\s*false\b", text)

    # Official GitHub Pages actions targeting docs/
    for action in (
        "actions/checkout@v4",
        "actions/configure-pages@v5",
        "actions/upload-pages-artifact@v3",
        "actions/deploy-pages@v4",
    ):
        assert action in text, f"Missing expected action: {action}"

    assert re.search(r"path:\s*docs\b", text), (
        "upload-pages-artifact must target 'path: docs'"
    )
