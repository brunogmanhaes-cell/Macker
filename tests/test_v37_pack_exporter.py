"""Testes de exportação, inspeção, restauração e segurança de pacotes .mackerpack.zip."""

from __future__ import annotations

import hashlib
import json
import stat
import zipfile
from pathlib import Path

import pytest

from macker import __version__
from macker.core import pack_exporter
from macker.core.pack_exporter import (
    PACK_FORMAT,
    PACK_FORMAT_VERSION,
    PackSecurityError,
    export_pack,
    inspect_pack,
    restore_pack,
    validate_archive_member_path,
)
from macker.core.storage import load_macro, save_macro
from macker.models import KeyboardAction, MacroDocument


def _make_sample_doc(name: str, key_name: str = "A") -> MacroDocument:
    return MacroDocument(
        name=name,
        keyboard_actions=[
            KeyboardAction(
                vk_code=0x41,
                scan_code=0x1E,
                key_name=key_name,
                start_ms=0,
                duration_ms=80,
            )
        ],
        notes=f"Nota de {name}",
    )


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _manifest_bytes(entries: list[dict[str, object]]) -> bytes:
    payload = {
        "format": PACK_FORMAT,
        "format_version": PACK_FORMAT_VERSION,
        "app_version": __version__,
        "created_at": "2026-12-30T00:00:00Z",
        "entries": entries,
    }
    return json.dumps(payload, indent=2).encode("utf-8")


def _write_manifest_zip(
    zip_path: Path,
    members: list[tuple[str | zipfile.ZipInfo, bytes]],
    manifest_entries: list[dict[str, object]] | None = None,
) -> Path:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if manifest_entries is not None:
            zf.writestr("manifest.json", _manifest_bytes(manifest_entries))
        for name_or_info, data in members:
            zf.writestr(name_or_info, data)
    return zip_path


def _assert_nothing_written(dest_dir: Path, outside_dir: Path) -> None:
    assert list(dest_dir.rglob("*")) == []
    assert list(outside_dir.rglob("*")) == []


def test_export_inspect_and_selective_restore_with_overwrite_control(tmp_path: Path) -> None:
    src_macros = tmp_path / "src_macros"
    macro_a = src_macros / "alpha.macker.json"
    macro_b = src_macros / "sub" / "beta.macker.json"
    save_macro(_make_sample_doc("Alpha", "A"), macro_a, create_backup=False)
    save_macro(_make_sample_doc("Beta", "B"), macro_b, create_backup=False)

    cfg_src = tmp_path / "src_config.json"
    cfg_src.write_text(json.dumps({"theme": "light"}), encoding="utf-8")
    meta_src = tmp_path / "src_library_meta.json"
    meta_src.write_text(json.dumps({"favorites": ["alpha.macker.json"]}), encoding="utf-8")

    pack_path = tmp_path / "bundle.mackerpack.zip"
    exported = export_pack(
        pack_path,
        macro_files=[macro_a, macro_b],
        macros_root=src_macros,
        config_path=cfg_src,
        library_meta_path=meta_src,
    )
    assert pack_path.is_file()
    assert exported.format == PACK_FORMAT
    assert exported.format_version == PACK_FORMAT_VERSION
    assert exported.app_version == __version__
    assert {entry.arcname for entry in exported.entries} == {
        "macros/alpha.macker.json",
        "macros/sub/beta.macker.json",
        "config.json",
        "library_meta.json",
    }
    for entry in exported.entries:
        if entry.arcname == "config.json":
            assert entry.sha256 == _sha256_hex(cfg_src.read_bytes())
        elif entry.arcname == "library_meta.json":
            assert entry.sha256 == _sha256_hex(meta_src.read_bytes())

    inspected = inspect_pack(pack_path)
    assert inspected == exported

    # Restauração seletiva com overwrite=False preserva arquivos existentes.
    dest_macros = tmp_path / "dest_macros"
    dest_cfg = tmp_path / "dest_config.json"
    dest_meta = tmp_path / "dest_library_meta.json"
    existing_a = dest_macros / "alpha.macker.json"
    save_macro(_make_sample_doc("Existing Alpha", "Z"), existing_a, create_backup=False)
    existing_bytes = existing_a.read_bytes()

    res_skip = restore_pack(
        pack_path,
        macros_dir=dest_macros,
        config_path=dest_cfg,
        library_meta_path=dest_meta,
        selected_arcnames={
            "macros/alpha.macker.json",
            "macros/sub/beta.macker.json",
            "config.json",
        },
        overwrite=False,
    )
    assert res_skip.skipped_files == (existing_a.resolve(),)
    assert set(res_skip.restored_files) == {
        (dest_macros / "sub" / "beta.macker.json").resolve(),
        dest_cfg.resolve(),
    }
    assert res_skip.warnings == ()
    assert existing_a.read_bytes() == existing_bytes
    assert not dest_meta.exists()
    assert load_macro(dest_macros / "sub" / "beta.macker.json").name == "Beta"
    assert json.loads(dest_cfg.read_text(encoding="utf-8")) == {"theme": "light"}

    # overwrite=True substitui o arquivo existente.
    res_overwrite = restore_pack(
        pack_path,
        macros_dir=dest_macros,
        config_path=dest_cfg,
        library_meta_path=dest_meta,
        selected_arcnames={"macros/alpha.macker.json", "library_meta.json"},
        overwrite=True,
    )
    assert res_overwrite.skipped_files == ()
    assert set(res_overwrite.restored_files) == {
        existing_a.resolve(),
        dest_meta.resolve(),
    }
    assert load_macro(existing_a).name == "Alpha"
    assert json.loads(dest_meta.read_text(encoding="utf-8")) == {
        "favorites": ["alpha.macker.json"]
    }


@pytest.mark.parametrize(
    "bad_arcname",
    [
        "../evil.txt",
        r"..\..\evil.txt",
        "/abs/path",
        r"C:\evil.txt",
        "a\x00b.txt",
        "",
        "macros/./a.macker.json",
        "macros/dir/",
    ],
)
def test_validate_archive_member_path_rejects_unsafe_paths(
    tmp_path: Path,
    bad_arcname: str,
) -> None:
    dest = tmp_path / "dest"
    dest.mkdir()
    with pytest.raises(PackSecurityError):
        validate_archive_member_path(bad_arcname, dest)


@pytest.mark.parametrize(
    "evil_name",
    [
        "../evil.txt",
        r"..\..\evil.txt",
        "/abs/path",
        r"C:\evil.txt",
        "a\x00b.txt",
    ],
)
def test_anti_zip_slip_members_rejected_without_writing_anything(
    tmp_path: Path,
    evil_name: str,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    dest_macros = tmp_path / "dest_macros"
    dest_macros.mkdir()

    payload = b'{"keyboard_actions": []}'
    pack_path = _write_manifest_zip(
        tmp_path / "evil.mackerpack.zip",
        members=[(evil_name, payload)],
        manifest_entries=[
            {
                "arcname": evil_name,
                "kind": "macro",
                "sha256": _sha256_hex(payload),
                "size_bytes": len(payload),
            }
        ],
    )

    with pytest.raises(PackSecurityError):
        inspect_pack(pack_path)
    with pytest.raises(PackSecurityError):
        restore_pack(pack_path, macros_dir=dest_macros)

    _assert_nothing_written(dest_macros, outside)
    assert not (tmp_path / "evil.txt").exists()


def test_posix_symlink_member_rejected_without_writing_anything(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    dest_macros = tmp_path / "dest_macros"
    dest_macros.mkdir()

    target = b"/etc/passwd"
    symlink_info = zipfile.ZipInfo("macros/link.macker.json")
    symlink_info.create_system = 3  # UNIX
    symlink_info.external_attr = (stat.S_IFLNK | 0o777) << 16

    pack_path = _write_manifest_zip(
        tmp_path / "symlink.mackerpack.zip",
        members=[(symlink_info, target)],
        manifest_entries=[
            {
                "arcname": "macros/link.macker.json",
                "kind": "macro",
                "sha256": _sha256_hex(target),
                "size_bytes": len(target),
            }
        ],
    )

    with pytest.raises(PackSecurityError):
        inspect_pack(pack_path)
    with pytest.raises(PackSecurityError):
        restore_pack(pack_path, macros_dir=dest_macros)

    _assert_nothing_written(dest_macros, outside)


def test_case_insensitive_duplicate_entries_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    dest_macros = tmp_path / "dest_macros"
    dest_macros.mkdir()

    data_a = b'{"name": "upper", "keyboard_actions": []}'
    data_b = b'{"name": "lower", "keyboard_actions": []}'
    pack_path = _write_manifest_zip(
        tmp_path / "dup_case.mackerpack.zip",
        members=[
            ("macros/A.macker.json", data_a),
            ("macros/a.macker.json", data_b),
        ],
        manifest_entries=[
            {
                "arcname": "macros/A.macker.json",
                "kind": "macro",
                "sha256": _sha256_hex(data_a),
                "size_bytes": len(data_a),
            },
            {
                "arcname": "macros/a.macker.json",
                "kind": "macro",
                "sha256": _sha256_hex(data_b),
                "size_bytes": len(data_b),
            },
        ],
    )

    with pytest.raises(PackSecurityError):
        inspect_pack(pack_path)
    with pytest.raises(PackSecurityError):
        restore_pack(pack_path, macros_dir=dest_macros)

    _assert_nothing_written(dest_macros, outside)


def test_streamed_decompression_bomb_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    dest_macros = tmp_path / "dest_macros"
    dest_macros.mkdir()

    big_payload = b"A" * 200_000
    pack_path = _write_manifest_zip(
        tmp_path / "bomb.mackerpack.zip",
        members=[("macros/bomb.macker.json", big_payload)],
        manifest_entries=[
            {
                "arcname": "macros/bomb.macker.json",
                "kind": "macro",
                "sha256": _sha256_hex(big_payload),
                "size_bytes": len(big_payload),
            }
        ],
    )

    # Mesmo com manifesto apontando tamanho menor/forjado, leitura em stream bloqueia.
    monkeypatch.setattr(pack_exporter, "MAX_PACK_ENTRY_BYTES", 4_096)
    with pytest.raises(PackSecurityError):
        inspect_pack(pack_path)
    with pytest.raises(PackSecurityError):
        restore_pack(pack_path, macros_dir=dest_macros)

    _assert_nothing_written(dest_macros, outside)


def test_manifest_sha256_mismatch_writes_zero_files(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    dest_macros = tmp_path / "dest_macros"
    dest_macros.mkdir()

    good_data = b'{"name": "Good", "keyboard_actions": []}'
    bad_data = b'{"name": "Tampered", "keyboard_actions": []}'
    wrong_sha = "0" * 64

    pack_path = _write_manifest_zip(
        tmp_path / "bad_sha.mackerpack.zip",
        members=[
            ("macros/good.macker.json", good_data),
            ("macros/bad.macker.json", bad_data),
        ],
        manifest_entries=[
            {
                "arcname": "macros/good.macker.json",
                "kind": "macro",
                "sha256": _sha256_hex(good_data),
                "size_bytes": len(good_data),
            },
            {
                "arcname": "macros/bad.macker.json",
                "kind": "macro",
                "sha256": wrong_sha,
                "size_bytes": len(bad_data),
            },
        ],
    )

    with pytest.raises(PackSecurityError):
        inspect_pack(pack_path)
    with pytest.raises(PackSecurityError):
        restore_pack(pack_path, macros_dir=dest_macros)

    _assert_nothing_written(dest_macros, outside)


def test_missing_manifest_and_corrupt_zip_rejected(tmp_path: Path) -> None:
    no_manifest = tmp_path / "no_manifest.mackerpack.zip"
    with zipfile.ZipFile(no_manifest, "w") as zf:
        zf.writestr("macros/a.macker.json", b"{}")
    with pytest.raises(PackSecurityError):
        inspect_pack(no_manifest)

    corrupt = tmp_path / "corrupt.mackerpack.zip"
    corrupt.write_bytes(b"not-a-zip-archive")
    with pytest.raises(PackSecurityError):
        inspect_pack(corrupt)
