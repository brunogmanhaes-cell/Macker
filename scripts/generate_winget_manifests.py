"""Pure-stdlib generator and validator for WinGet 1.6.0+ manifests.

Generates the four official YAML manifests accepted by `microsoft/winget-pkgs`:
- `Macker.Macker.yaml` (version)
- `Macker.Macker.installer.yaml` (installer)
- `Macker.Macker.locale.en-US.yaml` (defaultLocale)
- `Macker.Macker.locale.pt-BR.yaml` (locale)

Uses 100% Python standard library (zero PyYAML or third-party dependencies).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PACKAGE_ID = "Macker.Macker"
PUBLISHER = "Macker"
REPO_URL = "https://github.com/brunogmanhaes-cell/Macker"
# Inno Setup 6 escapes only '{' as '{{' (not '}'), so AppId={{...}} writes '...}}_is1'.
PRODUCT_CODE = "{8F4C2A9E-7B31-4E6D-A512-9C7D1E4F8301}}_is1"
MANIFEST_VERSION = "1.6.0"
DEFAULT_LOCALE = "en-US"
LICENSE_ID = "GPL-3.0"
LICENSE_URL = f"{REPO_URL}/blob/main/LICENSE"
ISSUES_URL = f"{REPO_URL}/issues"

VERSION_MANIFEST_FILENAME = f"{PACKAGE_ID}.yaml"
INSTALLER_MANIFEST_FILENAME = f"{PACKAGE_ID}.installer.yaml"
DEFAULT_LOCALE_FILENAME = f"{PACKAGE_ID}.locale.en-US.yaml"
PT_BR_LOCALE_FILENAME = f"{PACKAGE_ID}.locale.pt-BR.yaml"

MANIFEST_FILENAMES: tuple[str, ...] = (
    VERSION_MANIFEST_FILENAME,
    INSTALLER_MANIFEST_FILENAME,
    DEFAULT_LOCALE_FILENAME,
    PT_BR_LOCALE_FILENAME,
)

_SCHEMA_HEADERS: dict[str, str] = {
    VERSION_MANIFEST_FILENAME: (
        f"# yaml-language-server: $schema="
        f"https://aka.ms/winget-manifest.version.{MANIFEST_VERSION}.schema.json"
    ),
    INSTALLER_MANIFEST_FILENAME: (
        f"# yaml-language-server: $schema="
        f"https://aka.ms/winget-manifest.installer.{MANIFEST_VERSION}.schema.json"
    ),
    DEFAULT_LOCALE_FILENAME: (
        f"# yaml-language-server: $schema="
        f"https://aka.ms/winget-manifest.defaultLocale.{MANIFEST_VERSION}.schema.json"
    ),
    PT_BR_LOCALE_FILENAME: (
        f"# yaml-language-server: $schema="
        f"https://aka.ms/winget-manifest.locale.{MANIFEST_VERSION}.schema.json"
    ),
}

_EXPECTED_MANIFEST_TYPES: dict[str, str] = {
    VERSION_MANIFEST_FILENAME: "version",
    INSTALLER_MANIFEST_FILENAME: "installer",
    DEFAULT_LOCALE_FILENAME: "defaultLocale",
    PT_BR_LOCALE_FILENAME: "locale",
}

_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:\.\d+)?$")
_SHA256_UPPER_RE = re.compile(r"^[0-9A-F]{64}$")
_SIDECAR_LINE_RE = re.compile(r"^([0-9A-Fa-f]{64})(?:[ \t]+\*?(.+))?$")
_INIT_VERSION_RE = re.compile(r"""^__version__\s*=\s*["']([^"']+)["']""", re.MULTILINE)


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _read_default_version(repo_root: Path | None = None) -> str:
    root = repo_root if repo_root is not None else _repo_root()
    init_file = root / "src" / "macker" / "__init__.py"
    if not init_file.is_file():
        raise FileNotFoundError(f"Could not find version file: {init_file}")
    text = init_file.read_text(encoding="utf-8")
    match = _INIT_VERSION_RE.search(text)
    if not match:
        raise ValueError(f"Could not parse __version__ from {init_file}")
    return _validate_version(match.group(1))


def _validate_version(version: str) -> str:
    cleaned = version.strip()
    if cleaned.startswith("v") and _SEMVER_RE.match(cleaned[1:]):
        cleaned = cleaned[1:]
    if not _SEMVER_RE.match(cleaned):
        raise ValueError(f"Invalid version format '{version}'. Expected X.Y.Z (or X.Y.Z.W).")
    return cleaned


def _normalize_sha256(sha256: str) -> str:
    cleaned = sha256.strip().upper()
    if not _SHA256_UPPER_RE.match(cleaned):
        raise ValueError(
            f"Invalid SHA-256 digest '{sha256}'. Expected exactly 64 hexadecimal characters."
        )
    return cleaned


def _strip_yaml_quotes(value: str) -> str:
    stripped = value.strip()
    if len(stripped) >= 2 and (
        (stripped.startswith("'") and stripped.endswith("'"))
        or (stripped.startswith('"') and stripped.endswith('"'))
    ):
        return stripped[1:-1]
    return stripped


def _extract_top_level_fields(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in text.split("\n"):
        if not line or line.startswith("#") or line.startswith(" ") or line.startswith("-"):
            continue
        if ":" not in line:
            continue
        key, raw_val = line.split(":", 1)
        fields[key.strip()] = raw_val.strip()
    return fields


def _extract_all_key_values(text: str, key: str) -> list[str]:
    pattern = re.compile(rf"^[ \t-]*(?:{re.escape(key)}):[ \t]*(.*)$")
    values: list[str] = []
    for line in text.split("\n"):
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        match = pattern.match(line)
        if match:
            values.append(_strip_yaml_quotes(match.group(1)))
    return values


def _expected_installer_url(version: str) -> str:
    return f"{REPO_URL}/releases/download/v{version}/Macker-Setup-v{version}-win64.exe"


def _expected_release_notes_url(version: str) -> str:
    return f"{REPO_URL}/releases/tag/v{version}"


def parse_sha256_sidecar(path: Path) -> str:
    """Read a `.sha256` sidecar file produced by `build_exe.ps1` and return uppercase 64-hex."""
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    non_empty_lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not non_empty_lines:
        raise ValueError(f"SHA-256 sidecar file is empty: {path}")
    if len(non_empty_lines) > 1:
        raise ValueError(
            f"SHA-256 sidecar file must contain exactly one entry, found {len(non_empty_lines)}: {path}"
        )
    match = _SIDECAR_LINE_RE.match(non_empty_lines[0])
    if not match:
        raise ValueError(f"Invalid SHA-256 sidecar format in {path}: {non_empty_lines[0]!r}")
    return match.group(1).upper()


def render_manifests(version: str, sha256: str) -> dict[str, str]:
    """Render the four WinGet 1.6.0 YAML manifest contents keyed by filename.

    All contents use LF line endings, UTF-8 (no BOM on write), and spaces only (no tabs).
    """
    ver = _validate_version(version)
    digest = _normalize_sha256(sha256)
    installer_url = _expected_installer_url(ver)
    release_notes_url = _expected_release_notes_url(ver)

    version_yaml = "\n".join(
        [
            _SCHEMA_HEADERS[VERSION_MANIFEST_FILENAME],
            "# Created by scripts/generate_winget_manifests.py",
            "",
            f"PackageIdentifier: {PACKAGE_ID}",
            f"PackageVersion: {ver}",
            f"DefaultLocale: {DEFAULT_LOCALE}",
            "ManifestType: version",
            f"ManifestVersion: {MANIFEST_VERSION}",
            "",
        ]
    )

    installer_yaml = "\n".join(
        [
            _SCHEMA_HEADERS[INSTALLER_MANIFEST_FILENAME],
            "# Created by scripts/generate_winget_manifests.py",
            "",
            f"PackageIdentifier: {PACKAGE_ID}",
            f"PackageVersion: {ver}",
            "InstallerType: inno",
            "UpgradeBehavior: install",
            "FileExtensions:",
            "- macker",
            "InstallerSwitches:",
            "  Silent: /VERYSILENT /SUPPRESSMSGBOXES /NORESTART",
            "  SilentWithProgress: /SILENT /SUPPRESSMSGBOXES /NORESTART",
            "AppsAndFeaturesEntries:",
            f"- DisplayName: {PUBLISHER} {ver}",
            f"  Publisher: {PUBLISHER}",
            f"  ProductCode: '{PRODUCT_CODE}'",
            "  InstallerType: inno",
            "Installers:",
            "- Architecture: x64",
            "  Scope: user",
            f"  InstallerUrl: {installer_url}",
            f"  InstallerSha256: {digest}",
            "  InstallerSwitches:",
            "    Custom: /CURRENTUSER",
            "- Architecture: x64",
            "  Scope: machine",
            f"  InstallerUrl: {installer_url}",
            f"  InstallerSha256: {digest}",
            "  InstallerSwitches:",
            "    Custom: /ALLUSERS",
            "ManifestType: installer",
            f"ManifestVersion: {MANIFEST_VERSION}",
            "",
        ]
    )

    locale_en_us_yaml = "\n".join(
        [
            _SCHEMA_HEADERS[DEFAULT_LOCALE_FILENAME],
            "# Created by scripts/generate_winget_manifests.py",
            "",
            f"PackageIdentifier: {PACKAGE_ID}",
            f"PackageVersion: {ver}",
            "PackageLocale: en-US",
            f"Publisher: {PUBLISHER}",
            f"PublisherUrl: {REPO_URL}",
            f"PublisherSupportUrl: {ISSUES_URL}",
            f"PackageName: {PUBLISHER}",
            f"PackageUrl: {REPO_URL}",
            f"License: {LICENSE_ID}",
            f"LicenseUrl: {LICENSE_URL}",
            f"Copyright: Copyright (c) {PUBLISHER} contributors",
            "ShortDescription: Free open-source Windows macro recorder, timeline editor, and auto clicker.",
            "Description: |-",
            "  Macker is a free, open-source macro recorder, visual timeline editor, and auto clicker",
            "  for Windows 10/11 (x64). Built with Python, PySide6, and user-mode Win32 SendInput,",
            "  Macker runs completely offline with zero telemetry and no kernel drivers.",
            "  Features include simultaneous key recording and playback, focus-safe target window mode,",
            "  high-resolution timer, auto key presser, customizable WCAG-checked themes, command",
            "  palette (Ctrl+K), configuration profiles, and bilingual UI (EN-US / PT-BR).",
            f"ReleaseNotesUrl: {release_notes_url}",
            "Tags:",
            "- macro",
            "- macro-recorder",
            "- auto-clicker",
            "- automation",
            "- keyboard",
            "- mouse",
            "- windows",
            "- open-source",
            "ManifestType: defaultLocale",
            f"ManifestVersion: {MANIFEST_VERSION}",
            "",
        ]
    )

    locale_pt_br_yaml = "\n".join(
        [
            _SCHEMA_HEADERS[PT_BR_LOCALE_FILENAME],
            "# Created by scripts/generate_winget_manifests.py",
            "",
            f"PackageIdentifier: {PACKAGE_ID}",
            f"PackageVersion: {ver}",
            "PackageLocale: pt-BR",
            f"Publisher: {PUBLISHER}",
            f"PublisherUrl: {REPO_URL}",
            f"PublisherSupportUrl: {ISSUES_URL}",
            f"PackageName: {PUBLISHER}",
            f"PackageUrl: {REPO_URL}",
            f"License: {LICENSE_ID}",
            f"LicenseUrl: {LICENSE_URL}",
            f"Copyright: Copyright (c) {PUBLISHER} contributors",
            "ShortDescription: Gravador de macros, editor em timeline e auto clicker gratuito e open-source para Windows.",
            "Description: |-",
            "  Macker é um gravador de macros, editor visual em timeline e auto clicker gratuito e",
            "  open-source para Windows 10/11 (x64). Construído com Python, PySide6 e Win32 SendInput",
            "  em modo usuário, opera 100% offline, sem telemetria e sem drivers de kernel.",
            "  Inclui gravação e reprodução de teclas simultâneas, modo foco seguro por janela-alvo,",
            "  temporizador de alta resolução, auto key presser, temas personalizáveis com validação",
            "  WCAG, paleta de comandos (Ctrl+K), perfis de configuração e interface bilíngue (PT-BR / EN-US).",
            f"ReleaseNotesUrl: {release_notes_url}",
            "Tags:",
            "- macro",
            "- gravador-de-macros",
            "- auto-clicker",
            "- automacao",
            "- teclado",
            "- mouse",
            "- windows",
            "- codigo-aberto",
            "ManifestType: locale",
            f"ManifestVersion: {MANIFEST_VERSION}",
            "",
        ]
    )

    return {
        VERSION_MANIFEST_FILENAME: version_yaml,
        INSTALLER_MANIFEST_FILENAME: installer_yaml,
        DEFAULT_LOCALE_FILENAME: locale_en_us_yaml,
        PT_BR_LOCALE_FILENAME: locale_pt_br_yaml,
    }


def generate_winget_manifests(version: str, sha256: str, output_dir: Path) -> list[Path]:
    """Write the four WinGet 1.6.0 manifests (UTF-8 no BOM, LF) to `output_dir`."""
    rendered = render_manifests(version, sha256)
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for filename, content in rendered.items():
        if "\r" in content or "\t" in content:
            raise ValueError(f"Generated manifest {filename} contains forbidden CR or TAB.")
        dest = output_dir / filename
        with dest.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        written.append(dest)
    return written


def _validate_single_file_hygiene(
    path: Path,
    filename: str,
    errors: list[str],
) -> str | None:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        errors.append(f"{filename}: file must be UTF-8 without BOM.")
    if b"\r" in raw:
        errors.append(f"{filename}: file must use LF line endings only (found CR).")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        errors.append(f"{filename}: invalid UTF-8 encoding: {exc}")
        return None
    if "\t" in text:
        errors.append(f"{filename}: file must not contain tab characters.")
    if not text.endswith("\n"):
        errors.append(f"{filename}: file should end with a trailing LF newline.")
    lines = text.split("\n")
    expected_header = _SCHEMA_HEADERS[filename]
    if not lines or lines[0] != expected_header:
        errors.append(
            f"{filename}: missing or invalid $schema header (expected {expected_header!r})."
        )
    return text


def validate_winget_manifests(
    manifest_dir: Path,
    *,
    expected_version: str | None = None,
) -> list[str]:
    """Validate a directory containing the 4 WinGet 1.6.0 manifests.

    Returns a list of human-readable error strings (empty list means valid).
    """
    errors: list[str] = []
    if not manifest_dir.is_dir():
        return [f"Manifest directory does not exist: {manifest_dir}"]

    normalized_expected_ver: str | None = None
    if expected_version is not None:
        try:
            normalized_expected_ver = _validate_version(expected_version)
        except ValueError as exc:
            errors.append(str(exc))
            return errors

    contents: dict[str, str] = {}
    for filename in MANIFEST_FILENAMES:
        path = manifest_dir / filename
        if not path.is_file():
            errors.append(f"Missing required manifest file: {filename}")
            continue
        text = _validate_single_file_hygiene(path, filename, errors)
        if text is not None:
            contents[filename] = text

    observed_versions: dict[str, str] = {}
    for filename, text in contents.items():
        fields = _extract_top_level_fields(text)
        pkg_id = _strip_yaml_quotes(fields.get("PackageIdentifier", ""))
        if pkg_id != PACKAGE_ID:
            errors.append(
                f"{filename}: PackageIdentifier must be {PACKAGE_ID!r}, got {pkg_id!r}."
            )
        pkg_ver = _strip_yaml_quotes(fields.get("PackageVersion", ""))
        if not pkg_ver or not _SEMVER_RE.match(pkg_ver):
            errors.append(f"{filename}: invalid or missing PackageVersion: {pkg_ver!r}.")
        else:
            observed_versions[filename] = pkg_ver
            if normalized_expected_ver is not None and pkg_ver != normalized_expected_ver:
                errors.append(
                    f"{filename}: PackageVersion {pkg_ver!r} does not match expected "
                    f"{normalized_expected_ver!r}."
                )
        manifest_type = _strip_yaml_quotes(fields.get("ManifestType", ""))
        expected_type = _EXPECTED_MANIFEST_TYPES[filename]
        if manifest_type != expected_type:
            errors.append(
                f"{filename}: ManifestType must be {expected_type!r}, got {manifest_type!r}."
            )
        manifest_ver = _strip_yaml_quotes(fields.get("ManifestVersion", ""))
        if manifest_ver != MANIFEST_VERSION:
            errors.append(
                f"{filename}: ManifestVersion must be {MANIFEST_VERSION!r}, got {manifest_ver!r}."
            )

    if len(set(observed_versions.values())) > 1:
        errors.append(
            f"PackageVersion mismatch across manifests: {observed_versions}"
        )

    effective_ver = normalized_expected_ver
    if effective_ver is None and len(set(observed_versions.values())) == 1:
        effective_ver = next(iter(observed_versions.values()))

    version_text = contents.get(VERSION_MANIFEST_FILENAME)
    if version_text is not None:
        v_fields = _extract_top_level_fields(version_text)
        default_locale = _strip_yaml_quotes(v_fields.get("DefaultLocale", ""))
        if default_locale != DEFAULT_LOCALE:
            errors.append(
                f"{VERSION_MANIFEST_FILENAME}: DefaultLocale must be {DEFAULT_LOCALE!r}, "
                f"got {default_locale!r}."
            )

    installer_text = contents.get(INSTALLER_MANIFEST_FILENAME)
    if installer_text is not None:
        _validate_installer_manifest(installer_text, effective_ver, errors)

    for locale_file, expected_locale in (
        (DEFAULT_LOCALE_FILENAME, "en-US"),
        (PT_BR_LOCALE_FILENAME, "pt-BR"),
    ):
        locale_text = contents.get(locale_file)
        if locale_text is not None:
            _validate_locale_manifest(locale_file, locale_text, expected_locale, effective_ver, errors)

    return errors


def _parse_installer_blocks(text: str) -> list[dict[str, str]]:
    """Extrai cada bloco `- Architecture:` da seção `Installers:` como dicionário chave->valor."""
    match = re.search(r"^Installers:\n(.*?)(?=^[A-Za-z]|\Z)", text, re.MULTILINE | re.DOTALL)
    if match is None:
        return []
    blocks: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for raw_line in match.group(1).split("\n"):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if raw_line.startswith("- Architecture:"):
            if current is not None:
                blocks.append(current)
            current = {"Architecture": _strip_yaml_quotes(raw_line.split(":", 1)[1])}
            continue
        if current is not None and ":" in stripped:
            key, val = stripped.split(":", 1)
            current[key.strip()] = _strip_yaml_quotes(val)
    if current is not None:
        blocks.append(current)
    return blocks


def _validate_installer_manifest(
    text: str,
    effective_ver: str | None,
    errors: list[str],
) -> None:
    fname = INSTALLER_MANIFEST_FILENAME
    fields = _extract_top_level_fields(text)

    installer_type = _strip_yaml_quotes(fields.get("InstallerType", ""))
    if installer_type != "inno":
        errors.append(f"{fname}: InstallerType must be 'inno', got {installer_type!r}.")

    upgrade_behavior = _strip_yaml_quotes(fields.get("UpgradeBehavior", ""))
    if upgrade_behavior != "install":
        errors.append(f"{fname}: UpgradeBehavior must be 'install', got {upgrade_behavior!r}.")

    product_codes = _extract_all_key_values(text, "ProductCode")
    if PRODUCT_CODE not in product_codes:
        errors.append(
            f"{fname}: ProductCode {PRODUCT_CODE!r} missing (found {product_codes!r})."
        )

    if effective_ver is not None:
        expected_display_name = f"{PUBLISHER} {effective_ver}"
        display_names = _extract_all_key_values(text, "DisplayName")
        if expected_display_name not in display_names:
            errors.append(
                f"{fname}: DisplayName {expected_display_name!r} missing "
                f"(found {display_names!r})."
            )

    silent_switches = _extract_all_key_values(text, "Silent")
    if not silent_switches or not all(silent_switches):
        errors.append(f"{fname}: missing InstallerSwitches.Silent.")

    silent_progress = _extract_all_key_values(text, "SilentWithProgress")
    if not silent_progress or not all(silent_progress):
        errors.append(f"{fname}: missing InstallerSwitches.SilentWithProgress.")

    blocks = _parse_installer_blocks(text)
    if not blocks:
        errors.append(f"{fname}: missing Installers entries.")
        return

    observed_pairs: set[tuple[str, str]] = set()
    url_pattern = re.compile(
        rf"^{re.escape(REPO_URL)}/releases/download/v\d+\.\d+\.\d+(?:\.\d+)?/"
        r"Macker-Setup-v\d+\.\d+\.\d+(?:\.\d+)?-win64\.exe$"
    )
    for idx, block in enumerate(blocks):
        arch = block.get("Architecture", "")
        if arch != "x64":
            errors.append(
                f"{fname}: Installers[{idx}].Architecture must be 'x64', got {arch!r}."
            )
        scope = block.get("Scope", "")
        custom = block.get("Custom", "")
        observed_pairs.add((scope, custom))

        url = block.get("InstallerUrl", "")
        if not url:
            errors.append(f"{fname}: Installers[{idx}] missing InstallerUrl.")
        elif not url.startswith("https://"):
            errors.append(
                f"{fname}: Installers[{idx}].InstallerUrl must use HTTPS: {url!r}."
            )
        elif effective_ver is not None:
            expected_url = _expected_installer_url(effective_ver)
            if url != expected_url:
                errors.append(
                    f"{fname}: Installers[{idx}].InstallerUrl {url!r} does not match "
                    f"expected {expected_url!r}."
                )
        elif not url_pattern.match(url):
            errors.append(
                f"{fname}: Installers[{idx}].InstallerUrl format is invalid: {url!r}."
            )

        sha = block.get("InstallerSha256", "")
        if not sha:
            errors.append(f"{fname}: Installers[{idx}] missing InstallerSha256.")
        elif not _SHA256_UPPER_RE.match(sha):
            errors.append(
                f"{fname}: Installers[{idx}].InstallerSha256 must be 64 uppercase hex chars, "
                f"got {sha!r}."
            )

    expected_pairs = {("user", "/CURRENTUSER"), ("machine", "/ALLUSERS")}
    if observed_pairs != expected_pairs or len(blocks) != 2:
        errors.append(
            f"{fname}: Installers (Scope, Custom) pairs must be exactly "
            f"{sorted(expected_pairs)!r}, got {sorted(observed_pairs)!r}."
        )


def _validate_locale_manifest(
    filename: str,
    text: str,
    expected_locale: str,
    effective_ver: str | None,
    errors: list[str],
) -> None:
    fields = _extract_top_level_fields(text)

    locale = _strip_yaml_quotes(fields.get("PackageLocale", ""))
    if locale != expected_locale:
        errors.append(
            f"{filename}: PackageLocale must be {expected_locale!r}, got {locale!r}."
        )

    license_id = _strip_yaml_quotes(fields.get("License", ""))
    if license_id != LICENSE_ID:
        errors.append(f"{filename}: License must be {LICENSE_ID!r}, got {license_id!r}.")

    license_url = _strip_yaml_quotes(fields.get("LicenseUrl", ""))
    if not license_url.startswith("https://"):
        errors.append(f"{filename}: LicenseUrl must use HTTPS, got {license_url!r}.")

    release_notes_url = _strip_yaml_quotes(fields.get("ReleaseNotesUrl", ""))
    if not release_notes_url.startswith("https://"):
        errors.append(f"{filename}: ReleaseNotesUrl must use HTTPS, got {release_notes_url!r}.")
    elif effective_ver is not None:
        expected_rn = _expected_release_notes_url(effective_ver)
        if release_notes_url != expected_rn:
            errors.append(
                f"{filename}: ReleaseNotesUrl {release_notes_url!r} does not match "
                f"expected {expected_rn!r}."
            )

    short_desc = _strip_yaml_quotes(fields.get("ShortDescription", ""))
    if not short_desc:
        errors.append(f"{filename}: ShortDescription must be non-empty.")

    if "Description" not in fields:
        errors.append(f"{filename}: missing Description field.")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate and validate WinGet 1.6.0+ manifests for Macker."
    )
    parser.add_argument(
        "--version",
        default=None,
        help="Package version X.Y.Z (defaults to src/macker/__init__.py).",
    )
    sha_group = parser.add_mutually_exclusive_group()
    sha_group.add_argument(
        "--sha256",
        default=None,
        help="SHA-256 hex digest of Macker-Setup-v<ver>-win64.exe.",
    )
    sha_group.add_argument(
        "--sha256-file",
        type=Path,
        default=None,
        help="Path to the .sha256 sidecar file generated by build_exe.ps1.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output directory (defaults to dist/winget/manifests/m/Macker/Macker/<ver>).",
    )
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Validate the manifests in --output-dir (after generating if SHA-256 is provided).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    generating = args.sha256 is not None or args.sha256_file is not None
    if not generating and not args.validate:
        parser.error("Provide --sha256 / --sha256-file to generate, or --validate to check existing manifests.")

    try:
        version_for_default = _validate_version(args.version) if args.version else _read_default_version()
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    output_dir: Path = (
        args.output_dir
        if args.output_dir is not None
        else _repo_root() / "dist" / "winget" / "manifests" / "m" / "Macker" / "Macker" / version_for_default
    )

    if generating:
        try:
            sha256 = (
                parse_sha256_sidecar(args.sha256_file)
                if args.sha256_file is not None
                else _normalize_sha256(str(args.sha256))
            )
            written = generate_winget_manifests(version_for_default, sha256, output_dir)
        except (OSError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        for path in written:
            print(f"Wrote {path}")

    if args.validate:
        expected_ver = version_for_default if (generating or args.version is not None) else None
        errors = validate_winget_manifests(output_dir, expected_version=expected_ver)
        if errors:
            for err in errors:
                print(f"Validation error: {err}", file=sys.stderr)
            return 1
        print(f"Validation OK: {output_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
