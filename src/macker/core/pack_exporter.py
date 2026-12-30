"""Exportação e restauração segura de pacotes .mackerpack.zip (anti-zip-slip e anti-zip-bomb)."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import stat
import time
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from macker import __version__

PACK_EXTENSION = ".mackerpack.zip"
PACK_FORMAT = "mackerpack"
PACK_FORMAT_VERSION = 1
MAX_PACK_ENTRY_BYTES = 16 * 1024 * 1024
MAX_PACK_TOTAL_BYTES = 64 * 1024 * 1024
MAX_PACK_ENTRIES = 1_000

_MANIFEST_NAME = "manifest.json"
_CHUNK_SIZE = 65_536
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_POSIX_SYMLINK_MODE = 0o120000
_POSIX_FILE_TYPE_MASK = 0o170000


class PackSecurityError(ValueError):
    """Violação de segurança ou integridade ao inspecionar/restaurar um pacote .mackerpack.zip."""


@dataclass(frozen=True, slots=True)
class PackEntryInfo:
    """Metadados de um arquivo contido no manifesto do pacote."""

    arcname: str
    kind: str
    sha256: str
    size_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "arcname": self.arcname,
            "kind": self.kind,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PackEntryInfo:
        if not isinstance(raw, dict):
            raise PackSecurityError("Entrada inválida no manifest.json: esperado objeto JSON.")
        arcname = raw.get("arcname")
        kind = raw.get("kind")
        sha256 = raw.get("sha256")
        size_bytes = raw.get("size_bytes")

        if not isinstance(arcname, str) or not arcname:
            raise PackSecurityError("Entrada do manifest.json com 'arcname' inválido.")
        if arcname.lower() == _MANIFEST_NAME:
            raise PackSecurityError("manifest.json não pode referenciar a si mesmo em 'entries'.")
        if not isinstance(kind, str) or not kind.strip():
            raise PackSecurityError(f"Entrada '{arcname}' com 'kind' inválido.")
        if not isinstance(sha256, str):
            raise PackSecurityError(f"Entrada '{arcname}' com 'sha256' inválido.")
        sha_norm = sha256.strip().lower()
        if _SHA256_RE.fullmatch(sha_norm) is None:
            raise PackSecurityError(f"Entrada '{arcname}' com digest SHA-256 malformado.")
        if isinstance(size_bytes, bool) or not isinstance(size_bytes, int):
            raise PackSecurityError(f"Entrada '{arcname}' com 'size_bytes' inválido.")
        if size_bytes < 0 or size_bytes > MAX_PACK_ENTRY_BYTES:
            raise PackSecurityError(
                f"Entrada '{arcname}' excede o limite de tamanho ({size_bytes} bytes)."
            )
        return cls(
            arcname=arcname,
            kind=kind.strip(),
            sha256=sha_norm,
            size_bytes=size_bytes,
        )


@dataclass(frozen=True, slots=True)
class PackManifest:
    """Manifesto versionado embutido em manifest.json de um pacote .mackerpack.zip."""

    format: str
    format_version: int
    app_version: str
    created_at: str
    entries: tuple[PackEntryInfo, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": self.format,
            "format_version": self.format_version,
            "app_version": self.app_version,
            "created_at": self.created_at,
            "entries": [entry.to_dict() for entry in self.entries],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PackManifest:
        if not isinstance(raw, dict):
            raise PackSecurityError("manifest.json inválido: raiz deve ser um objeto JSON.")
        fmt = raw.get("format")
        fmt_ver = raw.get("format_version")
        app_version = raw.get("app_version")
        created_at = raw.get("created_at")
        raw_entries = raw.get("entries")

        if fmt != PACK_FORMAT:
            raise PackSecurityError(f"Formato de pacote não suportado: {fmt!r}.")
        if isinstance(fmt_ver, bool) or fmt_ver != PACK_FORMAT_VERSION:
            raise PackSecurityError(f"Versão de formato não suportada: {fmt_ver!r}.")
        if not isinstance(app_version, str) or not app_version.strip():
            raise PackSecurityError("manifest.json com 'app_version' inválido.")
        if not isinstance(created_at, str) or not created_at.strip():
            raise PackSecurityError("manifest.json com 'created_at' inválido.")
        if not isinstance(raw_entries, list):
            raise PackSecurityError("manifest.json com 'entries' inválido: esperado lista.")
        if len(raw_entries) > MAX_PACK_ENTRIES:
            raise PackSecurityError(
                f"Manifesto excede o limite de {MAX_PACK_ENTRIES} entradas."
            )

        entries: list[PackEntryInfo] = []
        seen_lower: set[str] = set()
        total_size = 0
        for item in raw_entries:
            entry = PackEntryInfo.from_dict(item)
            key = entry.arcname.lower()
            if key in seen_lower:
                raise PackSecurityError(
                    f"Manifesto contém entrada duplicada (case-insensitive): {entry.arcname!r}."
                )
            seen_lower.add(key)
            total_size += entry.size_bytes
            if total_size > MAX_PACK_TOTAL_BYTES:
                raise PackSecurityError(
                    f"Tamanho total declarado no manifesto excede {MAX_PACK_TOTAL_BYTES} bytes."
                )
            entries.append(entry)

        return cls(
            format=PACK_FORMAT,
            format_version=PACK_FORMAT_VERSION,
            app_version=app_version.strip(),
            created_at=created_at.strip(),
            entries=tuple(entries),
        )


@dataclass(frozen=True, slots=True)
class RestoreResult:
    """Resultado da restauração de um pacote .mackerpack.zip."""

    restored_files: tuple[Path, ...]
    skipped_files: tuple[Path, ...]
    warnings: tuple[str, ...]


def validate_archive_member_path(arcname: str, dest_root: Path) -> Path:
    """Valida um caminho de membro ZIP contra zip-slip e retorna o destino resolvido."""
    if not isinstance(arcname, str) or not arcname:
        raise PackSecurityError("Nome de membro de arquivo vazio ou inválido.")
    if "\0" in arcname:
        raise PackSecurityError(f"Membro de arquivo contém byte nulo: {arcname!r}.")
    if "\\" in arcname:
        raise PackSecurityError(f"Membro de arquivo contém barra invertida proibida: {arcname!r}.")
    if arcname.startswith("/"):
        raise PackSecurityError(f"Membro de arquivo com caminho absoluto proibido: {arcname!r}.")
    if arcname.endswith("/"):
        raise PackSecurityError(f"Membro de arquivo com barra final proibida: {arcname!r}.")
    if _DRIVE_PREFIX_RE.match(arcname) is not None:
        raise PackSecurityError(
            f"Membro de arquivo com letra de unidade Windows proibida: {arcname!r}."
        )

    parts = arcname.split("/")
    for segment in parts:
        if segment in ("", ".", ".."):
            raise PackSecurityError(
                f"Membro de arquivo contém segmento de caminho proibido ({segment!r}): {arcname!r}."
            )

    root_resolved = Path(dest_root).resolve()
    target = (root_resolved / arcname).resolve()
    if target == root_resolved or not target.is_relative_to(root_resolved):
        raise PackSecurityError(
            f"Membro de arquivo escapa do diretório de destino: {arcname!r}."
        )
    return target


def _is_symlink_info(info: zipfile.ZipInfo) -> bool:
    unix_mode = (info.external_attr >> 16) & 0xFFFF
    return stat.S_ISLNK(unix_mode) or (unix_mode & _POSIX_FILE_TYPE_MASK) == _POSIX_SYMLINK_MODE


def _read_member_bounded(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    entry_limit: int,
    remaining_total: int,
) -> bytes:
    """Lê um membro do ZIP em stream contando bytes reais descomprimidos."""
    if _is_symlink_info(info):
        raise PackSecurityError(f"Membro symlink não permitido no pacote: {info.filename!r}.")
    if entry_limit < 0 or remaining_total < 0:
        raise PackSecurityError("Limite de bytes descomprimidos inválido.")

    allowed = min(entry_limit, remaining_total)
    chunks: list[bytes] = []
    read_total = 0

    with zf.open(info, "r") as stream:
        while True:
            to_read = min(_CHUNK_SIZE, allowed - read_total + 1)
            chunk = stream.read(to_read)
            if not chunk:
                break
            read_total += len(chunk)
            if read_total > entry_limit:
                raise PackSecurityError(
                    f"Membro '{info.filename}' excede o limite de {entry_limit} bytes."
                )
            if read_total > remaining_total:
                raise PackSecurityError(
                    "Pacote excede o limite total de bytes descomprimidos."
                )
            chunks.append(chunk)

    return b"".join(chunks)


def _atomic_write_bytes(target: Path, data: bytes) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.{uuid4().hex[:6]}.tmp")
    try:
        with tmp_path.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(3):
            try:
                os.replace(tmp_path, target)
                break
            except PermissionError:
                if attempt == 2:
                    raise
                time.sleep(0.015)
    except Exception:
        if tmp_path.exists():
            with contextlib.suppress(OSError):
                tmp_path.unlink()
        raise
    return target


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate_and_load_archive(
    zip_path: Path,
) -> tuple[PackManifest, dict[str, bytes]]:
    """Valida todos os membros do ZIP e devolve (manifesto, payloads validados)."""
    source = Path(zip_path)
    check_root = source.resolve().parent / "__mackerpack_check__"
    payloads: dict[str, bytes] = {}
    seen_lower: set[str] = set()
    remaining_total = MAX_PACK_TOTAL_BYTES

    try:
        with zipfile.ZipFile(source, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_PACK_ENTRIES:
                raise PackSecurityError(
                    f"Pacote excede o limite máximo de {MAX_PACK_ENTRIES} entradas ({len(infos)})."
                )

            for info in infos:
                norm_name = info.filename.lower()
                if norm_name in seen_lower:
                    raise PackSecurityError(
                        f"Pacote contém entrada duplicada (case-insensitive): {info.filename!r}."
                    )
                seen_lower.add(norm_name)

                if _is_symlink_info(info):
                    raise PackSecurityError(
                        f"Membro symlink não permitido no pacote: {info.filename!r}."
                    )
                validate_archive_member_path(info.filename, check_root)

                data = _read_member_bounded(
                    zf,
                    info,
                    entry_limit=MAX_PACK_ENTRY_BYTES,
                    remaining_total=remaining_total,
                )
                remaining_total -= len(data)
                payloads[info.filename] = data
    except PackSecurityError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, NotImplementedError) as exc:
        raise PackSecurityError(f"Arquivo de pacote inválido ou corrompido: {exc}") from exc

    manifest_bytes = payloads.get(_MANIFEST_NAME)
    if manifest_bytes is None:
        raise PackSecurityError("Pacote inválido: manifest.json ausente.")
    try:
        manifest_raw = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PackSecurityError(f"manifest.json inválido ou corrompido: {exc}") from exc

    manifest = PackManifest.from_dict(manifest_raw)

    for entry in manifest.entries:
        validate_archive_member_path(entry.arcname, check_root)
        entry_bytes = payloads.get(entry.arcname)
        if entry_bytes is None:
            raise PackSecurityError(
                f"Entrada declarada no manifesto ausente no pacote: {entry.arcname!r}."
            )
        if len(entry_bytes) != entry.size_bytes:
            raise PackSecurityError(
                f"Tamanho divergente para '{entry.arcname}': "
                f"esperado {entry.size_bytes}, obtido {len(entry_bytes)}."
            )
        actual_sha = _sha256_hex(entry_bytes)
        if actual_sha != entry.sha256:
            raise PackSecurityError(
                f"Checksum SHA-256 inválido para '{entry.arcname}'."
            )

    return manifest, payloads


def export_pack(
    output_path: Path,
    *,
    macro_files: Sequence[Path] = (),
    macros_root: Path | None = None,
    config_path: Path | None = None,
    library_meta_path: Path | None = None,
) -> PackManifest:
    """Exporta macros e arquivos opcionais para um pacote .mackerpack.zip escrito atomicamente."""
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    check_root = out_path.resolve().parent / "__mackerpack_export_check__"
    macros_root_resolved = Path(macros_root).resolve() if macros_root is not None else None

    staged: list[tuple[str, str, bytes]] = []
    seen_lower: set[str] = set()
    total_bytes = 0

    def _stage_file(arcname: str, kind: str, src: Path) -> None:
        nonlocal total_bytes
        if not src.is_file():
            raise FileNotFoundError(f"Arquivo não encontrado para exportação: {src}")
        validate_archive_member_path(arcname, check_root)
        norm = arcname.lower()
        if norm in seen_lower:
            raise PackSecurityError(
                f"Conflito de nome ao montar pacote (case-insensitive): {arcname!r}."
            )
        data = src.read_bytes()
        if len(data) > MAX_PACK_ENTRY_BYTES:
            raise PackSecurityError(
                f"Arquivo '{src}' excede o limite de {MAX_PACK_ENTRY_BYTES} bytes."
            )
        total_bytes += len(data)
        if total_bytes > MAX_PACK_TOTAL_BYTES:
            raise PackSecurityError(
                f"Tamanho total do pacote excede {MAX_PACK_TOTAL_BYTES} bytes."
            )
        seen_lower.add(norm)
        staged.append((arcname, kind, data))

    for raw_macro in macro_files:
        macro_path = Path(raw_macro)
        resolved_macro = macro_path.resolve()
        if macros_root_resolved is not None and resolved_macro.is_relative_to(macros_root_resolved):
            rel_posix = resolved_macro.relative_to(macros_root_resolved).as_posix()
        else:
            rel_posix = macro_path.name
        _stage_file(f"macros/{rel_posix}", "macro", macro_path)

    if config_path is not None:
        _stage_file("config.json", "config", Path(config_path))
    if library_meta_path is not None:
        _stage_file("library_meta.json", "library_meta", Path(library_meta_path))

    if len(staged) + 1 > MAX_PACK_ENTRIES:
        raise PackSecurityError(
            f"Pacote excede o limite máximo de {MAX_PACK_ENTRIES} entradas."
        )

    entries = tuple(
        PackEntryInfo(
            arcname=arcname,
            kind=kind,
            sha256=_sha256_hex(data),
            size_bytes=len(data),
        )
        for arcname, kind, data in staged
    )
    created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    manifest = PackManifest(
        format=PACK_FORMAT,
        format_version=PACK_FORMAT_VERSION,
        app_version=__version__,
        created_at=created_at,
        entries=entries,
    )
    manifest_bytes = json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False).encode("utf-8")
    if len(manifest_bytes) > MAX_PACK_ENTRY_BYTES:
        raise PackSecurityError("manifest.json excede o limite máximo por entrada.")
    if total_bytes + len(manifest_bytes) > MAX_PACK_TOTAL_BYTES:
        raise PackSecurityError("Pacote excede o limite total de bytes descomprimidos.")

    tmp_path = out_path.with_name(f".{out_path.name}.{uuid4().hex[:6]}.tmp")
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(_MANIFEST_NAME, manifest_bytes)
            for arcname, _kind, data in staged:
                zf.writestr(arcname, data)
        for attempt in range(3):
            try:
                os.replace(tmp_path, out_path)
                break
            except PermissionError:
                if attempt == 2:
                    raise
                time.sleep(0.015)
    except Exception:
        if tmp_path.exists():
            with contextlib.suppress(OSError):
                tmp_path.unlink()
        raise

    return manifest


def inspect_pack(zip_path: Path) -> PackManifest:
    """Inspeciona e valida integralmente um pacote .mackerpack.zip sem extrair arquivos."""
    manifest, _payloads = _validate_and_load_archive(Path(zip_path))
    return manifest


def restore_pack(
    zip_path: Path,
    *,
    macros_dir: Path,
    config_path: Path | None = None,
    library_meta_path: Path | None = None,
    selected_arcnames: set[str] | None = None,
    overwrite: bool = False,
) -> RestoreResult:
    """Valida todo o pacote antes de escrever qualquer arquivo e restaura itens selecionados."""
    manifest, payloads = _validate_and_load_archive(Path(zip_path))
    macros_root = Path(macros_dir)
    planned: list[tuple[Path, bytes]] = []
    skipped: list[Path] = []
    warnings: list[str] = []

    for entry in manifest.entries:
        if selected_arcnames is not None and entry.arcname not in selected_arcnames:
            continue

        if entry.arcname.startswith("macros/"):
            rel_path = entry.arcname[len("macros/") :]
            target = validate_archive_member_path(rel_path, macros_root)
        elif entry.arcname == "config.json":
            if config_path is None:
                warnings.append("Entrada 'config.json' ignorada: caminho de destino não informado.")
                continue
            target = Path(config_path).resolve()
        elif entry.arcname == "library_meta.json":
            if library_meta_path is None:
                warnings.append(
                    "Entrada 'library_meta.json' ignorada: caminho de destino não informado."
                )
                continue
            target = Path(library_meta_path).resolve()
        else:
            warnings.append(f"Entrada desconhecida ignorada: '{entry.arcname}'.")
            continue

        planned.append((target, payloads[entry.arcname]))

    restored: list[Path] = []
    for target, data in planned:
        if target.exists() and not overwrite:
            skipped.append(target)
            continue
        _atomic_write_bytes(target, data)
        restored.append(target)

    return RestoreResult(
        restored_files=tuple(restored),
        skipped_files=tuple(skipped),
        warnings=tuple(warnings),
    )
