"""Gerenciamento da pasta dedicada de macros (.macker, .macker.json e .json legados)."""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from macker.core.app_paths import (
    RuntimeMode,
    detect_runtime_mode,
    get_app_base_dir as _app_paths_get_app_base_dir,
    get_benchmark_data_dir,
    get_default_macros_dir_for_mode,
    get_roaming_data_dir,
    is_dir_writable,
)
from macker.core.i18n import tr
from macker.core.library_meta import (
    LibraryMetadata,
    clean_tags,
    load_library_meta,
    save_library_meta,
)
from macker.core.storage import MAX_MACRO_FILE_BYTES, load_macro, save_macro
from macker.models import MacroDocument

MACRO_FILE_EXTENSIONS: tuple[str, ...] = (".macker", ".macker.json")

_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_DOS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_MAX_MACRO_FILENAME_LEN = 120
_DEFAULT_MACROS_DIR_CACHE: tuple[tuple[RuntimeMode, Path, Path], Path] | None = None
_DOC_TAGS_CACHE: dict[str, tuple[int, int, tuple[str, ...]]] = {}


@dataclass(frozen=True, slots=True)
class LibraryMacroEntry:
    """Entrada resumida de uma macro disponível na pasta macros/."""

    name: str
    path: Path
    category: str = ""
    favorite: bool = False
    tags: tuple[str, ...] = ()
    relative_path: str = ""


def get_app_base_dir() -> Path:
    """Retorna o diretório base do executável empacotado ou a raiz do projeto em dev."""
    return _app_paths_get_app_base_dir()


def get_legacy_macros_dir() -> Path:
    """Diretório de macros em %APPDATA%\\Macker\\macros (modo instalado e fallback)."""
    return get_roaming_data_dir() / "macros"


def _is_dir_writable(folder: Path) -> bool:
    return is_dir_writable(folder)


def clear_default_macros_dir_cache() -> None:
    """Limpa o cache de resolução do diretório padrão de macros."""
    global _DEFAULT_MACROS_DIR_CACHE
    _DEFAULT_MACROS_DIR_CACHE = None


def get_default_macros_dir() -> Path:
    """Resolve a pasta padrão de macros conforme o modo (Instalado/Portátil/Dev)."""
    global _DEFAULT_MACROS_DIR_CACHE
    bench_dir = get_benchmark_data_dir()
    if bench_dir is not None:
        return bench_dir / "macros"
    base = get_app_base_dir()
    legacy = get_legacy_macros_dir()
    mode = detect_runtime_mode(base)
    cache_key = (mode, base / "macros", legacy)
    if _DEFAULT_MACROS_DIR_CACHE is not None and _DEFAULT_MACROS_DIR_CACHE[0] == cache_key:
        return _DEFAULT_MACROS_DIR_CACHE[1]

    resolved = get_default_macros_dir_for_mode(
        base_dir=base,
        legacy_dir=legacy,
        writability_checker=_is_dir_writable,
    )
    _DEFAULT_MACROS_DIR_CACHE = (cache_key, resolved)
    return resolved


def ensure_macros_dir(directory: str | Path | None = None) -> Path:
    """Garante que a pasta macros/ exista e retorna o caminho resolvido."""
    folder = Path(directory) if directory is not None else get_default_macros_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def is_supported_macro_file(path: Path) -> bool:
    """Indica se o nome de arquivo usa uma extensão de macro reconhecida."""
    lname = path.name.lower()
    if lname in ("config.json", "library_meta.json") or lname.startswith("."):
        return False
    return lname.endswith(".macker") or lname.endswith(".macker.json") or lname.endswith(".json")


def _extension_for_existing_path(path: Path) -> str:
    return ".macker" if path.name.lower().endswith(".macker") else ".macker.json"


def _normalize_extension(extension: str | None, *, default: str = ".macker.json") -> str:
    if not extension:
        return default
    ext = extension.strip().lower()
    if not ext.startswith("."):
        ext = f".{ext}"
    return ".macker" if ext == ".macker" else ".macker.json"


def _is_valid_legacy_json_macro(path: Path) -> bool:
    try:
        if path.stat().st_size > MAX_MACRO_FILE_BYTES:
            return False
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return False
    return isinstance(raw, dict) and (
        "keyboard_actions" in raw or "mouse_events" in raw
    )


def _read_document_tags_cached(path: Path) -> tuple[str, ...]:
    """Lê tags embutidas no documento com cache por (mtime_ns, size), 100% read-only."""
    try:
        st = path.stat()
    except OSError:
        return ()
    if st.st_size > MAX_MACRO_FILE_BYTES:
        return ()
    key = str(path)
    cached = _DOC_TAGS_CACHE.get(key)
    if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        return cached[2]
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return ()
    if not isinstance(raw, dict):
        return ()
    raw_tags = raw.get("tags")
    tags = clean_tags(raw_tags) if isinstance(raw_tags, list) else ()
    _DOC_TAGS_CACHE[key] = (st.st_mtime_ns, st.st_size, tags)
    return tags


def display_name_from_path(path: Path) -> str:
    """Remove extensões .macker.json / .macker / .json preservando o nome de exibição."""
    fname = path.name
    lname = fname.lower()
    if lname.endswith(".macker.json"):
        return fname[: -len(".macker.json")]
    if lname.endswith(".macker"):
        return fname[: -len(".macker")]
    if lname.endswith(".json"):
        return path.stem
    return path.stem


_display_name_from_path = display_name_from_path


def migrate_legacy_macros(
    *,
    target_dir: str | Path | None = None,
    legacy_dir: str | Path | None = None,
) -> list[Path]:
    """Copia macros legadas recursivamente preservando subpastas sem sobrescrever."""
    dest = ensure_macros_dir(target_dir)
    src = Path(legacy_dir) if legacy_dir is not None else get_legacy_macros_dir()
    try:
        if not src.exists():
            return []
        try:
            if src.resolve() == dest.resolve():
                return []
        except OSError:
            pass
    except OSError:
        return []

    migrated: list[Path] = []
    try:
        for root, dirs, files in os.walk(src, followlinks=False):
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".") and not (Path(root) / d).is_symlink()
            )
            root_path = Path(root)
            try:
                rel_dir = root_path.relative_to(src)
            except ValueError:
                continue
            for fname in sorted(files, key=str.lower):
                file_path = root_path / fname
                if file_path.is_symlink() or not file_path.is_file():
                    continue
                if not is_supported_macro_file(file_path):
                    continue
                lname = file_path.name.lower()
                if lname.endswith(".json") and not lname.endswith(".macker.json"):
                    if not _is_valid_legacy_json_macro(file_path):
                        continue

                target_parent = dest if str(rel_dir) == "." else (dest / rel_dir)
                target_file = target_parent / file_path.name
                if target_file.exists():
                    continue
                target_parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file_path, target_file)
                migrated.append(target_file)
    except OSError:
        return migrated

    return migrated


def sanitize_macro_filename(name: str) -> str:
    cleaned = _INVALID_CHARS_RE.sub("_", (name or "").strip()).strip("._ ")
    if len(cleaned) > _MAX_MACRO_FILENAME_LEN:
        cleaned = cleaned[:_MAX_MACRO_FILENAME_LEN].rstrip("._ ")
    if not cleaned:
        return "Nova_Macro"
    radical = cleaned.split(".", 1)[0].upper()
    if radical in _DOS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
        if len(cleaned) > _MAX_MACRO_FILENAME_LEN:
            cleaned = cleaned[:_MAX_MACRO_FILENAME_LEN].rstrip("._ ")
    return cleaned or "Nova_Macro"


def _sanitize_category_path(category_name: str) -> str:
    raw = (category_name or "").replace("\\", "/").strip("/")
    if not raw:
        return ""
    parts: list[str] = []
    for part in raw.split("/"):
        cleaned = part.strip()
        if not cleaned or cleaned == ".":
            continue
        if cleaned == "..":
            raise ValueError(f"Categoria inválida: {category_name!r}")
        parts.append(sanitize_macro_filename(cleaned))
    return "/".join(parts)


def list_library_categories(directory: str | Path | None = None) -> list[str]:
    """Lista todas as subpastas/categorias não ocultas dentro de macros/."""
    folder = Path(directory) if directory is not None else get_default_macros_dir()
    if not folder.exists():
        return []
    categories: list[str] = []
    for root, dirs, _files in os.walk(folder, followlinks=False):
        dirs[:] = sorted(
            d for d in dirs if not d.startswith(".") and not (Path(root) / d).is_symlink()
        )
        root_path = Path(root)
        if root_path == folder:
            continue
        try:
            rel = root_path.relative_to(folder).as_posix()
        except ValueError:
            continue
        categories.append(rel)
    categories.sort(key=lambda c: c.lower())
    return categories


def create_library_category(
    category_name: str,
    *,
    directory: str | Path | None = None,
) -> Path:
    """Cria uma subpasta/categoria segura dentro de macros/."""
    cat = _sanitize_category_path(category_name)
    if not cat:
        raise ValueError("Informe um nome válido para a categoria.")
    folder = ensure_macros_dir(directory)
    target = folder / Path(*cat.split("/"))
    target.mkdir(parents=True, exist_ok=True)
    return target


def list_library_macros(
    directory: str | Path | None = None,
    *,
    recursive: bool = True,
    meta: LibraryMetadata | None = None,
    category: str | None = None,
    favorites_only: bool = False,
    tag: str | None = None,
    query: str = "",
    favorites_first: bool = False,
) -> list[LibraryMacroEntry]:
    """Lista macros (.macker, .macker.json e .json válidas) em modo 100% read-only."""
    folder = Path(directory) if directory is not None else get_default_macros_dir()
    if not folder.exists():
        return []

    raw_files: list[tuple[str, str, Path]] = []  # (cat_posix, rel_posix, file_path)
    if recursive:
        for root, dirs, files in os.walk(folder, followlinks=False):
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".") and not (Path(root) / d).is_symlink()
            )
            root_path = Path(root)
            cat = (
                ""
                if root_path == folder
                else root_path.relative_to(folder).as_posix()
            )
            for fname in files:
                fpath = root_path / fname
                if fpath.is_symlink() or not fpath.is_file():
                    continue
                if not is_supported_macro_file(fpath):
                    continue
                rel = f"{cat}/{fname}" if cat else fname
                raw_files.append((cat, rel, fpath))
    else:
        for fpath in folder.iterdir():
            if fpath.is_symlink() or not fpath.is_file():
                continue
            if not is_supported_macro_file(fpath):
                continue
            raw_files.append(("", fpath.name, fpath))

    # Desambiguação escopada por (categoria.lower(), stem.lower())
    native_per_cat: dict[str, set[str]] = {}
    primary_per_cat: dict[str, set[str]] = {}
    classified: list[tuple[str, str, str, str, Path]] = []  # (kind, cat, rel, display, path)

    for cat, rel, fpath in raw_files:
        cat_key = cat.lower()
        lname = fpath.name.lower()
        if lname.endswith(".macker"):
            display = fpath.name[: -len(".macker")]
            native_per_cat.setdefault(cat_key, set()).add(display.lower())
            primary_per_cat.setdefault(cat_key, set()).add(display.lower())
            classified.append(("native", cat, rel, display, fpath))
        elif lname.endswith(".macker.json"):
            display = fpath.name[: -len(".macker.json")]
            primary_per_cat.setdefault(cat_key, set()).add(display.lower())
            classified.append(("macker_json", cat, rel, display, fpath))
        elif lname.endswith(".json"):
            if not _is_valid_legacy_json_macro(fpath):
                continue
            classified.append(("legacy", cat, rel, fpath.stem, fpath))

    cat_filter = None if category is None else category.strip().replace("\\", "/").strip("/").lower()
    tag_filter = tag.strip().lower() if (tag and tag.strip()) else None
    q_filter = query.strip().lower()

    entries: list[LibraryMacroEntry] = []
    for kind, cat, rel, display, fpath in classified:
        cat_key = cat.lower()
        if kind == "macker_json" and display.lower() in native_per_cat.get(cat_key, set()):
            label = f"{display} (macker.json)"
        elif kind == "legacy" and display.lower() in primary_per_cat.get(cat_key, set()):
            label = f"{display} (json)"
        else:
            label = display

        m_entry = meta.get_entry(rel) if meta is not None else None
        is_fav = bool(m_entry.favorite) if m_entry is not None else False
        tags = m_entry.tags if (m_entry is not None and m_entry.tags) else _read_document_tags_cached(fpath)

        if cat_filter is not None and cat_key != cat_filter:
            continue
        if favorites_only and not is_fav:
            continue
        if tag_filter is not None and all(t.lower() != tag_filter for t in tags):
            continue
        if q_filter:
            haystack = (
                label.lower(),
                cat.lower(),
                *(t.lower() for t in tags),
            )
            if not any(q_filter in part for part in haystack):
                continue

        entries.append(
            LibraryMacroEntry(
                name=label,
                path=fpath,
                category=cat,
                favorite=is_fav,
                tags=tags,
                relative_path=rel,
            )
        )

    if favorites_first:
        entries.sort(key=lambda item: (not item.favorite, item.name.lower(), item.relative_path.lower()))
    else:
        entries.sort(key=lambda item: (item.name.lower(), item.relative_path.lower()))
    return entries


def _rel_key_for_path(path: Path, base_dir: Path | None) -> str | None:
    if base_dir is None:
        return None
    try:
        return path.resolve().relative_to(base_dir.resolve()).as_posix()
    except (OSError, ValueError):
        return None


def move_library_macro(
    path: str | Path,
    target_category: str,
    *,
    directory: str | Path | None = None,
    meta_path: Path | None = None,
) -> Path:
    """Move uma macro para outra categoria dentro de macros/ migrando metadados."""
    src_path = Path(path)
    if not src_path.exists() or not src_path.is_file():
        raise FileNotFoundError(f"Macro não encontrada: {src_path}")
    base = ensure_macros_dir(directory)
    cat = _sanitize_category_path(target_category)
    dest_dir = base / Path(*cat.split("/")) if cat else base
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / src_path.name

    same_file = src_path.resolve() == dest_path.resolve()
    if same_file:
        return src_path
    if dest_path.exists():
        raise FileExistsError(f"Já existe uma macro com o nome '{dest_path.name}' nesta categoria.")

    old_rel = _rel_key_for_path(src_path, base)
    shutil.move(str(src_path), str(dest_path))
    new_rel = _rel_key_for_path(dest_path, base)
    if meta_path is not None and old_rel and new_rel:
        meta = load_library_meta(meta_path)
        if meta.rename_key(old_rel, new_rel):
            save_library_meta(meta, meta_path)
    return dest_path


def save_macro_to_library(
    document: MacroDocument,
    *,
    name: str | None = None,
    directory: str | Path | None = None,
    category: str = "",
    extension: str = ".macker.json",
) -> Path:
    """Salva uma macro na pasta macros/ (ou subpasta `category`) com escrita atômica."""
    base = ensure_macros_dir(directory)
    cat = _sanitize_category_path(category)
    folder = base / Path(*cat.split("/")) if cat else base
    folder.mkdir(parents=True, exist_ok=True)
    if name is not None and name.strip():
        document.name = name.strip()
    target_name = sanitize_macro_filename(name or document.name)
    ext = _normalize_extension(extension, default=".macker.json")
    target_path = folder / f"{target_name}{ext}"
    return save_macro(document, target_path)


def rename_library_macro(
    path: str | Path,
    new_name: str,
    *,
    directory: str | Path | None = None,
    extension: str | None = None,
    meta_path: Path | None = None,
    base_dir: str | Path | None = None,
) -> Path:
    """Renomeia o arquivo preservando subpasta e extensão (.macker / .macker.json)."""
    old_path = Path(path)
    if not old_path.exists() or not old_path.is_file():
        raise FileNotFoundError(f"Macro não encontrada: {old_path}")

    cleaned_label = (new_name or "").strip()
    if not cleaned_label:
        raise ValueError("Informe um nome válido para a macro.")

    doc = load_macro(old_path)
    doc.name = cleaned_label

    folder = ensure_macros_dir(directory) if directory is not None else old_path.parent
    ext = _normalize_extension(extension, default=_extension_for_existing_path(old_path))
    new_path = folder / f"{sanitize_macro_filename(cleaned_label)}{ext}"

    same_file = old_path.resolve() == new_path.resolve()
    if not same_file and new_path.exists():
        raise FileExistsError(f"Já existe uma macro chamada '{cleaned_label}'.")

    saved = save_macro(doc, new_path)
    if not same_file and old_path.exists():
        old_path.unlink()

    if not same_file and meta_path is not None and base_dir is not None:
        base = Path(base_dir)
        old_rel = _rel_key_for_path(old_path, base)
        new_rel = _rel_key_for_path(saved, base)
        if old_rel and new_rel:
            meta = load_library_meta(meta_path)
            if meta.rename_key(old_rel, new_rel):
                save_library_meta(meta, meta_path)
    return saved


def load_macro_from_library(path: str | Path) -> MacroDocument:
    return load_macro(path)


def delete_library_macro(
    path: str | Path,
    *,
    meta_path: Path | None = None,
    base_dir: str | Path | None = None,
) -> bool:
    target = Path(path)
    if target.exists() and target.is_file():
        old_rel = _rel_key_for_path(target, Path(base_dir)) if (meta_path and base_dir) else None
        target.unlink()
        if meta_path is not None and old_rel:
            meta = load_library_meta(meta_path)
            if meta.remove_key(old_rel):
                save_library_meta(meta, meta_path)
        return True
    return False


def duplicate_library_macro(
    path: str | Path,
    *,
    directory: str | Path | None = None,
    meta_path: Path | None = None,
    base_dir: str | Path | None = None,
) -> Path:
    """Cria uma cópia imediata na mesma subpasta preservando extensão e tags."""
    src_path = Path(path)
    if not src_path.exists() or not src_path.is_file():
        raise FileNotFoundError(f"Macro não encontrada: {src_path}")

    doc = load_macro(src_path)
    folder = ensure_macros_dir(directory) if directory is not None else src_path.parent

    base_name = display_name_from_path(src_path).strip() or (doc.name or "").strip() or "Macro"
    ext = _extension_for_existing_path(src_path)

    idx = 1
    while True:
        candidate = (
            f"{base_name}{tr('library.copy_suffix')}"
            if idx == 1
            else f"{base_name}{tr('library.copy_suffix_n', n=idx)}"
        )
        target_path = folder / f"{sanitize_macro_filename(candidate)}{ext}"
        if not target_path.exists():
            break
        idx += 1

    doc.name = candidate
    saved = save_macro(doc, target_path)
    if meta_path is not None and base_dir is not None:
        base = Path(base_dir)
        old_rel = _rel_key_for_path(src_path, base)
        new_rel = _rel_key_for_path(saved, base)
        if old_rel and new_rel:
            meta = load_library_meta(meta_path)
            entry = meta.get_entry(old_rel)
            if entry.tags:
                meta.set_tags(new_rel, entry.tags)
                save_library_meta(meta, meta_path)
    return saved
