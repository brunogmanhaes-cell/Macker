"""Verificador e downloader de atualizações do Macker (stdlib pura, sem QtNetwork)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import macker
from macker.core.app_paths import RuntimeMode, detect_runtime_mode

DEFAULT_GITHUB_REPO = "brunogmanhaes-cell/Macker"
GITHUB_API_LATEST_TEMPLATE = "https://api.github.com/repos/{repo}/releases/latest"
ALLOWED_UPDATE_HOSTS: frozenset[str] = frozenset(
    {
        "api.github.com",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
MAX_SIDECAR_BYTES = 64 * 1024
_DOWNLOAD_CHUNK_BYTES = 64 * 1024

ASSET_NAME_RE = re.compile(
    r"^Macker-(Setup|Portable)-v[0-9A-Za-z._-]+-win64\.(exe|zip)$"
)
_SEMVER_RE = re.compile(
    r"^[vV]?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z.-]+)?$"
)
_SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})(?:[ \t]+\*?(.+))?$")

SemVerTuple = tuple[int, int, int, tuple[int | str, ...] | None]
UpdateStatus = Literal["up_to_date", "update_available", "error"]


def parse_semver(version: str) -> SemVerTuple | None:
    """Converte string SemVer 2.0.0 (com prefixo v/V opcional) em tupla comparável."""
    if not isinstance(version, str):
        return None
    text = version.strip()
    match = _SEMVER_RE.match(text)
    if match is None:
        return None
    major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))
    pre_raw = match.group(4)
    if pre_raw is None:
        return (major, minor, patch, None)
    pre_parts: list[int | str] = []
    for part in pre_raw.split("."):
        if part.isdigit():
            if len(part) > 1 and part.startswith("0"):
                return None
            pre_parts.append(int(part))
        else:
            pre_parts.append(part)
    return (major, minor, patch, tuple(pre_parts))


def _compare_prerelease(
    cur_pre: tuple[int | str, ...] | None,
    cand_pre: tuple[int | str, ...] | None,
) -> int:
    """Retorna -1 se cur < cand, 0 se igual, 1 se cur > cand (SemVer 2.0.0)."""
    if cur_pre is None and cand_pre is None:
        return 0
    if cur_pre is None:
        return 1
    if cand_pre is None:
        return -1

    for a, b in zip(cur_pre, cand_pre):
        if a == b:
            continue
        if isinstance(a, int) and isinstance(b, int):
            return -1 if a < b else 1
        if isinstance(a, int):
            return -1
        if isinstance(b, int):
            return 1
        return -1 if a < b else 1

    if len(cur_pre) == len(cand_pre):
        return 0
    return -1 if len(cur_pre) < len(cand_pre) else 1


def is_newer_version(current: str, candidate: str) -> bool:
    """Retorna True se ``candidate`` for estritamente mais recente que ``current``."""
    cur = parse_semver(current)
    cand = parse_semver(candidate)
    if cur is None or cand is None:
        return False
    cur_core = cur[:3]
    cand_core = cand[:3]
    if cand_core != cur_core:
        return cand_core > cur_core
    return _compare_prerelease(cur[3], cand[3]) < 0


def validate_https_url(
    url: str,
    *,
    allowed_hosts: frozenset[str] = ALLOWED_UPDATE_HOSTS,
) -> str:
    """Garante HTTPS estrito, host na allowlist, sem credenciais embutidas e porta padrão."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("URL de atualização vazia ou inválida.")
    cleaned = url.strip()
    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Esquema não permitido em URL de atualização: {parsed.scheme!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URL de atualização não pode conter credenciais embutidas.")
    hostname = (parsed.hostname or "").lower()
    allowed_lower = {h.lower() for h in allowed_hosts}
    if not hostname or hostname not in allowed_lower:
        raise ValueError(f"Host não autorizado para atualização: {hostname!r}")
    if parsed.port is not None and parsed.port != 443:
        raise ValueError(f"Porta não permitida em URL de atualização: {parsed.port!r}")
    return cleaned


def _validate_asset_name(name: str) -> str:
    if (
        not isinstance(name, str)
        or not name
        or "/" in name
        or "\\" in name
        or ".." in name
        or ASSET_NAME_RE.match(name) is None
    ):
        raise ValueError(f"Nome de asset inválido ou inseguro: {name!r}")
    return name


def parse_sha256_sidecar(
    text: str,
    *,
    expected_filename: str | None = None,
) -> str:
    """Extrai hash SHA-256 (64 hex minúsculos) de um arquivo sidecar ``.sha256``."""
    if not isinstance(text, str):
        raise ValueError("Conteúdo SHA-256 inválido.")
    first_line = ""
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if stripped:
            first_line = stripped
            break
    if not first_line:
        raise ValueError("Arquivo .sha256 vazio.")

    match = _SHA256_LINE_RE.match(first_line)
    if match is None:
        raise ValueError("Formato inválido no arquivo .sha256.")

    digest = match.group(1).lower()
    fname = match.group(2)
    if fname is not None:
        fname_clean = fname.strip()
        if "/" in fname_clean or "\\" in fname_clean or ".." in fname_clean:
            raise ValueError(f"Nome de arquivo inseguro no .sha256: {fname_clean!r}")
        if expected_filename is not None and fname_clean.lower() != expected_filename.lower():
            raise ValueError(
                f"Arquivo .sha256 refere-se a '{fname_clean}', esperado '{expected_filename}'."
            )
    return digest


def compute_file_sha256(path: Path) -> str:
    """Calcula SHA-256 em streaming (chunks de 64 KiB)."""
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while True:
            chunk = fh.read(_DOWNLOAD_CHUNK_BYTES)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def verify_file_sha256(path: Path, expected_hex: str) -> bool:
    """Compara o SHA-256 de ``path`` com ``expected_hex`` em tempo constante."""
    if not isinstance(expected_hex, str) or len(expected_hex.strip()) != 64:
        return False
    expected = expected_hex.strip().lower()
    if any(ch not in "0123456789abcdef" for ch in expected):
        return False
    try:
        actual = compute_file_sha256(path)
    except OSError:
        return False
    return hmac.compare_digest(actual, expected)


@dataclass(frozen=True)
class ReleaseAsset:
    """Asset publicado em uma GitHub Release."""

    name: str
    download_url: str
    size: int = 0


@dataclass(frozen=True)
class UpdateCheckResult:
    """Resultado imutável de uma verificação de atualização."""

    status: UpdateStatus
    current_version: str
    latest_version: str = ""
    release_url: str = ""
    release_notes: str = ""
    runtime_mode: RuntimeMode = "dev"
    installer_asset: ReleaseAsset | None = None
    installer_sha256_asset: ReleaseAsset | None = None
    portable_asset: ReleaseAsset | None = None
    portable_sha256_asset: ReleaseAsset | None = None
    error_message: str = ""


class _SafeHttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Bloqueia qualquer redirect fora de HTTPS + allowlist de hosts do GitHub."""

    def __init__(self, allowed_hosts: frozenset[str] = ALLOWED_UPDATE_HOSTS) -> None:
        super().__init__()
        self._allowed_hosts = allowed_hosts

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        validate_https_url(resolved, allowed_hosts=self._allowed_hosts)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


class _CancelledError(RuntimeError):
    """Exceção interna para cancelamento cooperativo de download."""


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


class UpdateService:
    """Serviço offline-testável de consulta e download verificado no GitHub Releases."""

    def __init__(
        self,
        *,
        current_version: str = macker.__version__,
        repo: str = DEFAULT_GITHUB_REPO,
        runtime_mode_fn: Callable[[], RuntimeMode] = detect_runtime_mode,
        urlopen_fn: Callable[..., Any] | None = None,
        timeout_s: float = 5.0,
        max_download_bytes: int = MAX_DOWNLOAD_BYTES,
    ) -> None:
        self._current_version = str(current_version)
        self._repo = repo
        self._runtime_mode_fn = runtime_mode_fn
        self._urlopen_fn = urlopen_fn
        self._timeout_s = float(timeout_s)
        self._max_download_bytes = int(max_download_bytes)
        self._opener = (
            urllib.request.build_opener(
                urllib.request.HTTPSHandler(context=ssl.create_default_context()),
                _SafeHttpsRedirectHandler(ALLOWED_UPDATE_HOSTS),
            )
            if urlopen_fn is None
            else None
        )

    def _build_request(self, url: str, *, accept: str) -> urllib.request.Request:
        validated = validate_https_url(url, allowed_hosts=ALLOWED_UPDATE_HOSTS)
        return urllib.request.Request(
            validated,
            headers={
                "User-Agent": f"Macker/{self._current_version}",
                "Accept": accept,
            },
            method="GET",
        )

    def _open(self, request: urllib.request.Request) -> Any:
        validate_https_url(request.full_url, allowed_hosts=ALLOWED_UPDATE_HOSTS)
        if self._urlopen_fn is not None:
            return self._urlopen_fn(request, timeout=self._timeout_s)
        assert self._opener is not None
        return self._opener.open(request, timeout=self._timeout_s)

    def _select_assets(
        self, raw_assets: Any
    ) -> tuple[
        ReleaseAsset | None,
        ReleaseAsset | None,
        ReleaseAsset | None,
        ReleaseAsset | None,
    ]:
        if not isinstance(raw_assets, list):
            return (None, None, None, None)

        by_name: dict[str, ReleaseAsset] = {}
        for item in raw_assets:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            url_raw = str(item.get("browser_download_url", "")).strip()
            if not name or not url_raw:
                continue
            try:
                validated_url = validate_https_url(url_raw)
            except ValueError:
                continue
            size_raw = item.get("size", 0)
            size = int(size_raw) if isinstance(size_raw, int) and size_raw >= 0 else 0
            by_name[name] = ReleaseAsset(name=name, download_url=validated_url, size=size)

        inst_asset: ReleaseAsset | None = None
        inst_sha: ReleaseAsset | None = None
        port_asset: ReleaseAsset | None = None
        port_sha: ReleaseAsset | None = None

        for name, asset in by_name.items():
            match = ASSET_NAME_RE.match(name)
            if match is None:
                continue
            kind = match.group(1)
            sha_asset = by_name.get(f"{name}.sha256")
            if kind == "Setup" and inst_asset is None:
                inst_asset = asset
                inst_sha = sha_asset
            elif kind == "Portable" and port_asset is None:
                port_asset = asset
                port_sha = sha_asset

        return (inst_asset, inst_sha, port_asset, port_sha)

    def check_for_updates(
        self, *, cancel_event: threading.Event | None = None
    ) -> UpdateCheckResult:
        """Consulta a última release estável no GitHub sem levantar exceções de rede."""
        runtime_mode = self._runtime_mode_fn()
        if cancel_event is not None and cancel_event.is_set():
            return UpdateCheckResult(
                status="error",
                current_version=self._current_version,
                runtime_mode=runtime_mode,
                error_message="Verificação cancelada.",
            )

        url = GITHUB_API_LATEST_TEMPLATE.format(repo=self._repo)
        try:
            req = self._build_request(url, accept="application/vnd.github+json")
            with self._open(req) as resp:
                raw_bytes = resp.read(2 * 1024 * 1024)
            payload = json.loads(raw_bytes.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                msg = "Limite de requisições da API do GitHub atingido. Tente mais tarde."
            else:
                msg = f"Erro HTTP {exc.code} ao verificar atualizações."
            return UpdateCheckResult(
                status="error",
                current_version=self._current_version,
                runtime_mode=runtime_mode,
                error_message=msg,
            )
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            return UpdateCheckResult(
                status="error",
                current_version=self._current_version,
                runtime_mode=runtime_mode,
                error_message=f"Não foi possível verificar atualizações: {exc}",
            )

        if not isinstance(payload, dict):
            return UpdateCheckResult(
                status="error",
                current_version=self._current_version,
                runtime_mode=runtime_mode,
                error_message="Resposta inválida do servidor de atualizações.",
            )

        if payload.get("draft") or payload.get("prerelease"):
            return UpdateCheckResult(
                status="up_to_date",
                current_version=self._current_version,
                runtime_mode=runtime_mode,
            )

        tag_name = str(payload.get("tag_name", "")).strip()
        if not tag_name or parse_semver(tag_name) is None:
            return UpdateCheckResult(
                status="error",
                current_version=self._current_version,
                runtime_mode=runtime_mode,
                error_message="Tag de versão inválida na release.",
            )

        latest_version = tag_name.lstrip("vV")
        release_url = ""
        html_url = str(payload.get("html_url", "")).strip()
        if html_url:
            try:
                release_url = validate_https_url(html_url)
            except ValueError:
                release_url = ""

        if not is_newer_version(self._current_version, tag_name):
            return UpdateCheckResult(
                status="up_to_date",
                current_version=self._current_version,
                latest_version=latest_version,
                release_url=release_url,
                runtime_mode=runtime_mode,
            )

        release_notes = str(payload.get("body") or "").strip()
        inst_asset, inst_sha, port_asset, port_sha = self._select_assets(
            payload.get("assets")
        )
        return UpdateCheckResult(
            status="update_available",
            current_version=self._current_version,
            latest_version=latest_version,
            release_url=release_url,
            release_notes=release_notes,
            runtime_mode=runtime_mode,
            installer_asset=inst_asset,
            installer_sha256_asset=inst_sha,
            portable_asset=port_asset,
            portable_sha256_asset=port_sha,
        )

    def download_and_verify_asset(
        self,
        asset: ReleaseAsset,
        sha256_asset: ReleaseAsset | None,
        dest_dir: Path,
        *,
        on_progress: Callable[[int, int], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        """Baixa asset + sidecar ``.sha256`` e garante integridade antes de publicar o arquivo."""
        safe_name = _validate_asset_name(asset.name)
        if sha256_asset is None:
            raise ValueError(
                f"Checksum SHA-256 obrigatório ausente para '{safe_name}'."
            )
        if asset.size > self._max_download_bytes:
            raise ValueError(
                f"Asset excede o limite máximo permitido ({self._max_download_bytes} bytes)."
            )

        asset_url = validate_https_url(asset.download_url)
        sha_url = validate_https_url(sha256_asset.download_url)

        if cancel_event is not None and cancel_event.is_set():
            raise _CancelledError("Download cancelado.")

        # 1. Baixa e valida o sidecar .sha256 primeiro
        sha_req = self._build_request(sha_url, accept="application/octet-stream")
        with self._open(sha_req) as sha_resp:
            sha_bytes = sha_resp.read(MAX_SIDECAR_BYTES + 1)
        if len(sha_bytes) > MAX_SIDECAR_BYTES:
            raise ValueError("Arquivo .sha256 excede o tamanho máximo permitido.")
        expected_hash = parse_sha256_sidecar(
            sha_bytes.decode("utf-8", errors="strict"),
            expected_filename=safe_name,
        )

        if cancel_event is not None and cancel_event.is_set():
            raise _CancelledError("Download cancelado.")

        # 2. Baixa o binário em arquivo temporário dentro de dest_dir
        dest_root = Path(dest_dir)
        dest_root.mkdir(parents=True, exist_ok=True)
        final_path = dest_root / safe_name
        temp_path = dest_root / f".{safe_name}.{os.getpid()}.{uuid4().hex[:8]}.part"

        hasher = hashlib.sha256()
        downloaded = 0
        total_hint = asset.size if asset.size > 0 else 0

        try:
            bin_req = self._build_request(asset_url, accept="application/octet-stream")
            with self._open(bin_req) as resp, temp_path.open("wb") as fh:
                if total_hint == 0:
                    headers = getattr(resp, "headers", None)
                    if headers is not None:
                        cl = headers.get("Content-Length")
                        if cl and str(cl).isdigit():
                            total_hint = int(cl)
                if total_hint > self._max_download_bytes:
                    raise ValueError(
                        f"Download excede o limite máximo permitido ({self._max_download_bytes} bytes)."
                    )
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise _CancelledError("Download cancelado.")
                    chunk = resp.read(_DOWNLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    downloaded += len(chunk)
                    if downloaded > self._max_download_bytes:
                        raise ValueError(
                            f"Download excedeu o limite máximo permitido ({self._max_download_bytes} bytes)."
                        )
                    hasher.update(chunk)
                    fh.write(chunk)
                    if on_progress is not None:
                        on_progress(downloaded, total_hint)
                fh.flush()
                os.fsync(fh.fileno())

            actual_hash = hasher.hexdigest().lower()
            if not hmac.compare_digest(actual_hash, expected_hash):
                raise ValueError(
                    "Falha na verificação SHA-256: o arquivo baixado está corrompido ou adulterado."
                )

            if cancel_event is not None and cancel_event.is_set():
                raise _CancelledError("Download cancelado.")

            retry_delays = (0.05, 0.10, 0.15, 0.20, 0.25, 0.30)
            for attempt in range(len(retry_delays) + 1):
                try:
                    os.replace(temp_path, final_path)
                    break
                except PermissionError:
                    if attempt >= len(retry_delays):
                        raise
                    delay = retry_delays[attempt]
                    if cancel_event is not None:
                        if cancel_event.wait(delay):
                            raise _CancelledError("Download cancelado.") from None
                    else:
                        time.sleep(delay)
            return final_path
        except BaseException:
            _safe_unlink(temp_path)
            raise
