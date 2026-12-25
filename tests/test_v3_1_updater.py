"""Testes da Fase 5 (v3.1.0): Updater stdlib pura, HTTPS allowlist, SHA-256 e zero QtNetwork."""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from macker.core.library import clear_default_macros_dir_cache
from macker.core.updater import (
    ALLOWED_UPDATE_HOSTS,
    ReleaseAsset,
    UpdateCheckResult,
    UpdateService,
    _SafeHttpsRedirectHandler,
    is_newer_version,
    parse_semver,
    parse_sha256_sidecar,
    validate_https_url,
    verify_file_sha256,
)
from macker.models import AppConfig
from macker.ui.main_window import MainWindow

SRC_DIR = Path(__file__).resolve().parents[1] / "src" / "macker"


class _FakeResponse:
    def __init__(self, data: bytes, headers: dict[str, str] | None = None) -> None:
        self._buf = io.BytesIO(data)
        self.headers = headers or {"Content-Length": str(len(data))}

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *_args: Any) -> None:
        return None


def _sample_release_payload(
    tag: str = "v3.2.0", *, draft: bool = False, prerelease: bool = False
) -> dict[str, Any]:
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "html_url": f"https://github.com/brunogmanhaes-cell/Macker/releases/tag/{tag}",
        "body": "Novidades da versão.",
        "assets": [
            {
                "name": f"Macker-Setup-{tag}-win64.exe",
                "browser_download_url": f"https://github.com/brunogmanhaes-cell/Macker/releases/download/{tag}/Macker-Setup-{tag}-win64.exe",
                "size": 1024,
            },
            {
                "name": f"Macker-Setup-{tag}-win64.exe.sha256",
                "browser_download_url": f"https://github.com/brunogmanhaes-cell/Macker/releases/download/{tag}/Macker-Setup-{tag}-win64.exe.sha256",
                "size": 96,
            },
            {
                "name": f"Macker-Portable-{tag}-win64.zip",
                "browser_download_url": f"https://objects.githubusercontent.com/releases/{tag}/Macker-Portable-{tag}-win64.zip",
                "size": 2048,
            },
            {
                "name": f"Macker-Portable-{tag}-win64.zip.sha256",
                "browser_download_url": f"https://release-assets.githubusercontent.com/releases/{tag}/Macker-Portable-{tag}-win64.zip.sha256",
                "size": 96,
            },
        ],
    }


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_semver_parser_and_comparison_edge_cases() -> None:
    assert parse_semver("v3.1.0") == (3, 1, 0, None)
    assert parse_semver("V3.1.0+abc123") == (3, 1, 0, None)
    assert parse_semver("3.1.0-rc.1") == (3, 1, 0, ("rc", 1))
    assert parse_semver("invalid") is None
    assert parse_semver("3.1") is None
    assert parse_semver("3.1.0-01") is None

    assert is_newer_version("3.2.0", "3.10.0") is True
    assert is_newer_version("3.10.0", "3.2.0") is False
    assert is_newer_version("3.1.0-rc.1", "3.1.0") is True
    assert is_newer_version("3.1.0", "3.1.0-rc.1") is False
    assert is_newer_version("3.1.0-rc.1", "3.1.0-rc.2") is True
    assert is_newer_version("3.1.0", "v3.1.0") is False
    assert is_newer_version("3.1.0", "not-a-version") is False

    # Ignora draft e prerelease
    for flag in ("draft", "prerelease"):
        payload = _sample_release_payload("v9.0.0", **{flag: True})
        svc = UpdateService(
            current_version="3.1.0",
            runtime_mode_fn=lambda: "installed",
            urlopen_fn=lambda _req, timeout=5.0, p=payload: _FakeResponse(
                json.dumps(p).encode("utf-8")
            ),
        )
        res = svc.check_for_updates()
        assert res.status == "up_to_date"


def test_updater_enforces_https_and_github_host_allowlist_including_redirects() -> None:
    for ok_host in ALLOWED_UPDATE_HOSTS:
        url = f"https://{ok_host}/path"
        assert validate_https_url(url) == url

    for bad_url in (
        "",
        "http://api.github.com/repos/a/b",
        "https://evil.example.com/Macker.exe",
        "https://user:pass@github.com/a/b",
        "https://github.com:8443/a/b",
        "file:///C:/Windows/System32/cmd.exe",
    ):
        with pytest.raises(ValueError):
            validate_https_url(bad_url)

    handler = _SafeHttpsRedirectHandler(ALLOWED_UPDATE_HOSTS)
    req = urllib.request.Request("https://github.com/brunogmanhaes-cell/Macker/releases/latest")
    with pytest.raises(ValueError):
        handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example.com/payload.exe")
    with pytest.raises(ValueError):
        handler.redirect_request(req, None, 302, "Found", {}, "http://github.com/downgrade")
    redirected = handler.redirect_request(
        req, None, 302, "Found", {}, "https://objects.githubusercontent.com/asset.exe"
    )
    assert redirected is not None
    assert redirected.full_url == "https://objects.githubusercontent.com/asset.exe"


def test_updater_selects_correct_assets_for_installed_portable_and_dev_modes() -> None:
    payload = _sample_release_payload("v3.2.0")
    for mode in ("installed", "portable", "dev"):
        svc = UpdateService(
            current_version="3.1.0",
            runtime_mode_fn=lambda m=mode: m,  # type: ignore[misc]
            urlopen_fn=lambda _req, timeout=5.0: _FakeResponse(
                json.dumps(payload).encode("utf-8")
            ),
        )
        res = svc.check_for_updates()
        assert res.status == "update_available"
        assert res.runtime_mode == mode
        assert res.latest_version == "3.2.0"
        assert res.installer_asset is not None
        assert res.installer_asset.name == "Macker-Setup-v3.2.0-win64.exe"
        assert res.installer_sha256_asset is not None
        assert res.portable_asset is not None
        assert res.portable_asset.name == "Macker-Portable-v3.2.0-win64.zip"
        assert res.portable_sha256_asset is not None


def test_updater_download_verifies_sha256_and_deletes_file_on_mismatch_missing_sidecar_or_bad_filename(
    tmp_path: Path,
) -> None:
    payload_bytes = b"MZ-fake-installer-content-" * 100
    good_hash = hashlib.sha256(payload_bytes).hexdigest()
    asset_name = "Macker-Setup-v3.2.0-win64.exe"
    asset = ReleaseAsset(
        name=asset_name,
        download_url=f"https://github.com/brunogmanhaes-cell/Macker/releases/download/v3.2.0/{asset_name}",
        size=len(payload_bytes),
    )
    sha_asset = ReleaseAsset(
        name=f"{asset_name}.sha256",
        download_url=f"https://github.com/brunogmanhaes-cell/Macker/releases/download/v3.2.0/{asset_name}.sha256",
        size=100,
    )

    # 1. Caminho feliz
    responses_ok = {
        sha_asset.download_url: f"{good_hash}  {asset_name}\n".encode("utf-8"),
        asset.download_url: payload_bytes,
    }
    svc = UpdateService(
        current_version="3.1.0",
        runtime_mode_fn=lambda: "installed",
        urlopen_fn=lambda req, timeout=5.0: _FakeResponse(responses_ok[req.full_url]),
    )
    saved = svc.download_and_verify_asset(asset, sha_asset, tmp_path / "ok")
    assert saved.is_file()
    assert verify_file_sha256(saved, good_hash) is True

    # 2. Sem sidecar .sha256
    with pytest.raises(ValueError, match="SHA-256 obrigatório"):
        svc.download_and_verify_asset(asset, None, tmp_path / "nosha")

    # 3. Path traversal / nome inválido
    bad_asset = ReleaseAsset(
        name="../evil.exe",
        download_url="https://github.com/brunogmanhaes-cell/Macker/releases/download/v3.2.0/evil.exe",
        size=10,
    )
    with pytest.raises(ValueError, match="inválido"):
        svc.download_and_verify_asset(bad_asset, sha_asset, tmp_path / "badname")

    # 4. Sidecar com nome divergente
    with pytest.raises(ValueError, match="esperado"):
        parse_sha256_sidecar(f"{good_hash}  other.exe\n", expected_filename=asset_name)

    # 5. Hash divergente apaga arquivo temporário imediatamente
    wrong_hash = "0" * 64
    responses_bad = {
        sha_asset.download_url: f"{wrong_hash}  {asset_name}\n".encode("utf-8"),
        asset.download_url: payload_bytes,
    }
    svc_bad = UpdateService(
        current_version="3.1.0",
        runtime_mode_fn=lambda: "installed",
        urlopen_fn=lambda req, timeout=5.0: _FakeResponse(responses_bad[req.full_url]),
    )
    mismatch_dir = tmp_path / "mismatch"
    with pytest.raises(ValueError, match="SHA-256"):
        svc_bad.download_and_verify_asset(asset, sha_asset, mismatch_dir)
    assert list(mismatch_dir.iterdir()) == []

    # 6. Limite de tamanho excedido apaga arquivo temporário
    svc_small = UpdateService(
        current_version="3.1.0",
        runtime_mode_fn=lambda: "installed",
        max_download_bytes=128,
        urlopen_fn=lambda req, timeout=5.0: _FakeResponse(responses_ok[req.full_url]),
    )
    with pytest.raises(ValueError, match="limite"):
        svc_small.download_and_verify_asset(
            ReleaseAsset(name=asset.name, download_url=asset.download_url, size=0),
            sha_asset,
            tmp_path / "toolarge",
        )
    if (tmp_path / "toolarge").exists():
        assert list((tmp_path / "toolarge").iterdir()) == []


def test_updater_handles_network_errors_timeouts_and_rate_limit_silently_on_boot_and_gracefully_on_manual(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _raise_403(req, timeout=5.0):
        raise urllib.error.HTTPError(req.full_url, 403, "rate limit", None, None)

    def _raise_timeout(_req, timeout=5.0):
        raise TimeoutError("timed out")

    r_403 = UpdateService(
        current_version="3.1.0", runtime_mode_fn=lambda: "dev", urlopen_fn=_raise_403
    ).check_for_updates()
    assert r_403.status == "error"
    assert "Limite" in r_403.error_message

    r_to = UpdateService(
        current_version="3.1.0", runtime_mode_fn=lambda: "dev", urlopen_fn=_raise_timeout
    ).check_for_updates()
    assert r_to.status == "error"

    cfg_file = tmp_path / "config.json"
    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: tmp_path / "legacy")
    clear_default_macros_dir_cache()

    popups: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda _p, title, text: popups.append(f"{title}:{text}"))

    win = MainWindow(enable_hooks=False)
    try:
        # Boot automático: 100% silencioso em erro e em up_to_date
        win._on_update_check_finished(r_403, False)
        win._on_update_check_finished(
            UpdateCheckResult(status="up_to_date", current_version="3.1.0"), False
        )
        assert popups == []

        # Manual: feedback amigável
        win._on_update_check_finished(r_403, True)
        assert len(popups) == 1
        assert "Limite" in popups[0]
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()


def test_no_qtnetwork_imported_anywhere_in_src() -> None:
    for py_file in SRC_DIR.rglob("*.py"):
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        is_updater = py_file.name == "updater.py"
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "QtNetwork" not in alias.name, f"QtNetwork proibido em {py_file}"
                    if is_updater:
                        assert not alias.name.startswith("PySide6"), (
                            f"updater.py deve ser stdlib pura: {alias.name}"
                        )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert "QtNetwork" not in mod, f"QtNetwork proibido em {py_file}"
                if is_updater:
                    assert not mod.startswith("PySide6"), (
                        f"updater.py deve ser stdlib pura: {mod}"
                    )


def test_main_window_never_calls_network_in_offscreen_or_hooks_disabled(
    qt_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "config.json"
    cfg = AppConfig(check_updates_on_startup=True, onboarding_completed=True)
    cfg_file.write_text(json.dumps(cfg.to_dict()), encoding="utf-8")

    monkeypatch.setattr("macker.core.storage.get_default_config_path", lambda: cfg_file)
    monkeypatch.setattr("macker.core.library.get_app_base_dir", lambda: tmp_path)
    monkeypatch.setattr("macker.core.library.get_legacy_macros_dir", lambda: tmp_path / "legacy")
    clear_default_macros_dir_cache()

    def _forbid(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Tráfego de rede proibido em offscreen / enable_hooks=False!")

    monkeypatch.setattr(urllib.request, "urlopen", _forbid)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", _forbid)

    win = MainWindow(enable_hooks=False)
    try:
        win.show()
        qt_app.processEvents()
    finally:
        win._force_quit = True
        win.shutdown()
        win.close()
        clear_default_macros_dir_cache()
