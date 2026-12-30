"""Testes unitarios de seguranca e round-trip do codec MACKER1 (share_codec.py)."""

from __future__ import annotations

import base64
import json
import zlib

import pytest

from macker.core.share_codec import (
    MAX_SHARE_DECOMPRESSED_BYTES,
    MAX_SHARE_ENCODED_CHARS,
    SHARE_PREFIX,
    ShareCodecError,
    decode_macro_share_code,
    encode_macro_share_code,
)
from macker.models import (
    CallMacroAction,
    HumanizationConfig,
    KeyboardAction,
    MacroDocument,
    MouseEvent,
    PixelCondition,
    PixelWaitAction,
    SubLoopBlock,
    TextAction,
    TimelineMarker,
    WaitAction,
)


def _wrap_raw_bytes(raw: bytes, *, level: int = 9) -> str:
    compressed = zlib.compress(raw, level=level)
    return SHARE_PREFIX + base64.b64encode(compressed).decode("ascii")


def test_share_codec_full_roundtrip_preserves_v36_and_v37_fields() -> None:
    doc = MacroDocument(
        name="Macro Compartilhada — Café",
        version="3.7",
        playback_repeat=4,
        infinite_repeat=False,
        playback_speed=1.25,
        cycle_delay_ms=120,
        playback_activation_mode="hold",
        humanization=HumanizationConfig(
            speed_variance_pct=4.0,
            key_duration_jitter_ms=8,
            smooth_mouse_curves=True,
            curve_steps=6,
        ),
        tags=["share", "v37"],
        keyboard_actions=[
            KeyboardAction(
                id="kb-1",
                vk_code=0x41,
                scan_code=0x1E,
                extended=False,
                key_name="A",
                start_ms=10,
                duration_ms=50,
            )
        ],
        mouse_events=[
            MouseEvent(
                id="ms-1",
                event_type="down",
                timestamp_ms=80,
                x=100,
                y=200,
                button="left",
                coord_mode="window_relative",
                rel_x=12,
                rel_y=34,
            )
        ],
        text_actions=[
            TextAction(
                id="tx-1",
                text="Olá, mundo! 日本語",
                timestamp_ms=120,
                char_delay_ms=15,
                char_jitter_ms=2,
                press_enter_after=True,
            )
        ],
        pixel_wait_actions=[
            PixelWaitAction(
                id="px-1",
                condition=PixelCondition(x=50, y=60, color_hex="#33AAFF", tolerance=5),
                timestamp_ms=200,
                timeout_ms=2000,
                poll_interval_ms=25,
                on_timeout="continue",
            )
        ],
        call_macro_actions=[
            CallMacroAction(
                id="cm-1",
                macro_path="helpers/buff.macker.json",
                timestamp_ms=300,
                repeat=2,
                speed=0.9,
            )
        ],
        markers=[TimelineMarker(id="mk-1", time_ms=0, label="Início", color="#10B981")],
        notes="Descrição com acentuação e\nquebra de linha.",
        locked=True,
        sub_loops=[SubLoopBlock(id="sl-1", start_ms=0, end_ms=150, repeats=3, label="Ciclo")],
        wait_actions=[WaitAction(id="wt-1", start_ms=160, duration_ms=100, jitter_ms=15, label="Pausa")],
    )

    code = encode_macro_share_code(doc)
    assert code.startswith(SHARE_PREFIX)
    restored = decode_macro_share_code(f"  {code}\n")

    assert restored.to_dict() == doc.to_dict()


def test_share_codec_rejects_zip_bomb_over_2mb() -> None:
    bomb_raw = b" " * (5 * 1024 * 1024)
    compressed = zlib.compress(bomb_raw, level=9)
    # Confirma alta razao de compressao (poucos KB virando 5 MB)
    assert len(compressed) < 20_000
    bomb_code = SHARE_PREFIX + base64.b64encode(compressed).decode("ascii")

    with pytest.raises(ShareCodecError, match="2 MB|zip-bomb"):
        decode_macro_share_code(bomb_code)


def test_share_codec_rejects_exact_over_limit_bytes() -> None:
    payload = b"0" * (MAX_SHARE_DECOMPRESSED_BYTES + 1)
    code = _wrap_raw_bytes(payload)
    with pytest.raises(ShareCodecError, match="2 MB|zip-bomb"):
        decode_macro_share_code(code)


def test_share_codec_rejects_invalid_formats_and_payloads() -> None:
    # Nao-string
    with pytest.raises(ShareCodecError):
        decode_macro_share_code(123)  # type: ignore[arg-type]

    # Prefixo errado / ausente / vazio apos prefixo
    with pytest.raises(ShareCodecError, match="Prefixo"):
        decode_macro_share_code("WRONG1:eJyLVkpJLElUsgIABuUBzQ==")
    with pytest.raises(ShareCodecError, match="vazio"):
        decode_macro_share_code(SHARE_PREFIX)

    # Base64 invalido
    with pytest.raises(ShareCodecError, match="Base64"):
        decode_macro_share_code(SHARE_PREFIX + "!!!not-base64!!!")

    # Conteudo vazio apos b64decode? (ja coberto por vazio, testar zlib corrompido)
    with pytest.raises(ShareCodecError, match="comprimidos"):
        decode_macro_share_code(SHARE_PREFIX + base64.b64encode(b"not-zlib").decode("ascii"))

    # Fluxo zlib truncado (sem EOF)
    valid_json = json.dumps({"keyboard_actions": []}).encode("utf-8")
    valid_compressed = zlib.compress(valid_json, level=9)
    truncated_code = SHARE_PREFIX + base64.b64encode(valid_compressed[:-3]).decode("ascii")
    with pytest.raises(ShareCodecError, match="truncado|comprimidos"):
        decode_macro_share_code(truncated_code)

    # Lixo ao final da string codificada (base64 invalido)
    valid_code = SHARE_PREFIX + base64.b64encode(valid_compressed).decode("ascii")
    with pytest.raises(ShareCodecError, match="Base64"):
        decode_macro_share_code(valid_code + "garbage!")

    # UTF-8 invalido
    with pytest.raises(ShareCodecError, match="UTF-8"):
        decode_macro_share_code(_wrap_raw_bytes(b"\xff\xfe\xfd"))

    # JSON invalido
    with pytest.raises(ShareCodecError, match="JSON"):
        decode_macro_share_code(_wrap_raw_bytes(b"{not valid json"))

    # JSON nao-objeto
    for non_dict in (b"[]", b'"str"', b"123", b"null"):
        with pytest.raises(ShareCodecError, match="objeto"):
            decode_macro_share_code(_wrap_raw_bytes(non_dict))

    # Sem nenhuma lista valida de acoes de macro
    with pytest.raises(ShareCodecError, match="nenhuma lista"):
        decode_macro_share_code(_wrap_raw_bytes(json.dumps({"name": "sem acoes"}).encode("utf-8")))

    # Documento invalido (schema quebrado)
    bad_doc = json.dumps({"keyboard_actions": [{"vk_code": 9999, "start_ms": 0, "duration_ms": 10}]})
    with pytest.raises(ShareCodecError, match="Documento"):
        decode_macro_share_code(_wrap_raw_bytes(bad_doc.encode("utf-8")))

    # String codificada acima do limite MAX_SHARE_ENCODED_CHARS
    oversized = SHARE_PREFIX + ("A" * (MAX_SHARE_ENCODED_CHARS + 1))
    with pytest.raises(ShareCodecError, match="tamanho"):
        decode_macro_share_code(oversized)


def test_encode_rejects_invalid_document_and_oversized_raw() -> None:
    with pytest.raises(ShareCodecError):
        encode_macro_share_code("nao-e-doc")  # type: ignore[arg-type]

    huge_doc = MacroDocument(
        text_actions=[
            TextAction(text="x" * 10_000, timestamp_ms=i) for i in range(220)
        ]
    )
    with pytest.raises(ShareCodecError, match="2 MB"):
        encode_macro_share_code(huge_doc)
