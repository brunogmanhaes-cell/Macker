"""Codec compacto e seguro para compartilhamento de macros via clipboard (MACKER1:)."""

from __future__ import annotations

import base64
import binascii
import json
import zlib

from macker.models import MacroDocument

SHARE_PREFIX = "MACKER1:"
MAX_SHARE_ENCODED_CHARS = 3 * 1024 * 1024
MAX_SHARE_DECOMPRESSED_BYTES = 2 * 1024 * 1024

_VALID_MACRO_ACTION_KEYS: frozenset[str] = frozenset(
    {
        "keyboard_actions",
        "mouse_events",
        "text_actions",
        "pixel_wait_actions",
        "call_macro_actions",
        "wait_actions",
    }
)


class ShareCodecError(ValueError):
    """Erro de formato, integridade ou limite de segurança no codec MACKER1."""


def encode_macro_share_code(document: MacroDocument) -> str:
    """Codifica um MacroDocument no formato compacto ``MACKER1:<base64(zlib(json))>``."""
    if not isinstance(document, MacroDocument):
        raise ShareCodecError("Documento inválido para codificação de compartilhamento.")

    payload_json = json.dumps(
        document.to_dict(),
        separators=(",", ":"),
        ensure_ascii=False,
    )
    raw_bytes = payload_json.encode("utf-8")
    if len(raw_bytes) > MAX_SHARE_DECOMPRESSED_BYTES:
        raise ShareCodecError(
            "A macro excede o limite de segurança de 2 MB antes da compressão."
        )

    compressed = zlib.compress(raw_bytes, level=9)
    encoded_body = base64.b64encode(compressed).decode("ascii")
    code = f"{SHARE_PREFIX}{encoded_body}"
    if len(code) > MAX_SHARE_ENCODED_CHARS:
        raise ShareCodecError(
            "Código de compartilhamento excede o limite máximo permitido."
        )
    return code


def decode_macro_share_code(code: str) -> MacroDocument:
    """Decodifica e valida estritamente um código ``MACKER1:`` (anti-zip-bomb <= 2 MB)."""
    if not isinstance(code, str):
        raise ShareCodecError("Código de compartilhamento deve ser uma string.")

    cleaned = code.strip()
    if not cleaned.startswith(SHARE_PREFIX):
        raise ShareCodecError(
            f"Prefixo inválido: esperado '{SHARE_PREFIX}' no início do código."
        )
    if len(cleaned) > MAX_SHARE_ENCODED_CHARS:
        raise ShareCodecError(
            "Código de compartilhamento excede o tamanho máximo permitido."
        )

    body = cleaned[len(SHARE_PREFIX) :]
    if not body:
        raise ShareCodecError("Código de compartilhamento vazio após o prefixo.")

    try:
        compressed = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ShareCodecError("Conteúdo Base64 inválido ou corrompido.") from exc

    if not compressed:
        raise ShareCodecError("Conteúdo comprimido vazio.")

    decomp = zlib.decompressobj()
    try:
        data = decomp.decompress(compressed, MAX_SHARE_DECOMPRESSED_BYTES + 1)
    except zlib.error as exc:
        raise ShareCodecError(f"Dados comprimidos inválidos: {exc}") from exc

    if len(data) > MAX_SHARE_DECOMPRESSED_BYTES or decomp.unconsumed_tail:
        raise ShareCodecError(
            "Código excede o limite de segurança de 2 MB (possível zip-bomb)."
        )

    try:
        trailing = decomp.flush(1)
    except zlib.error as exc:
        raise ShareCodecError(f"Fluxo comprimido corrompido: {exc}") from exc

    if len(trailing) > 0:
        raise ShareCodecError(
            "Código excede o limite de segurança de 2 MB (possível zip-bomb)."
        )
    if not decomp.eof:
        raise ShareCodecError("Fluxo comprimido truncado ou incompleto.")
    if decomp.unused_data:
        raise ShareCodecError("Dados extras inesperados após o fim do fluxo comprimido.")

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ShareCodecError("Payload descomprimido não está em UTF-8 válido.") from exc

    try:
        obj = json.loads(text)
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ShareCodecError("JSON inválido no código de compartilhamento.") from exc

    if not isinstance(obj, dict):
        raise ShareCodecError("Raiz do payload JSON deve ser um objeto.")

    if not any(key in obj for key in _VALID_MACRO_ACTION_KEYS):
        raise ShareCodecError(
            "Payload não contém nenhuma lista válida de ações de macro."
        )

    try:
        return MacroDocument.from_dict(obj)
    except (ValueError, TypeError, KeyError) as exc:
        raise ShareCodecError(f"Documento de macro inválido: {exc}") from exc


__all__ = [
    "MAX_SHARE_DECOMPRESSED_BYTES",
    "MAX_SHARE_ENCODED_CHARS",
    "SHARE_PREFIX",
    "ShareCodecError",
    "decode_macro_share_code",
    "encode_macro_share_code",
]
